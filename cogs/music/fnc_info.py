import asyncio
import datetime
import discord
import requests
from discord.ext import commands
import urllib.parse

from cogs.music.fnc_nowplaying import NowPlayingFunctions as fnc_np
from cogs.music.utl_metallum   import MetallumUtils       as utl_ma
from cogs.music.utl_music      import MusicUtils          as utl_m
from cogs.utils.utl_defaults   import BROWSER_HEADERS     as WEB_HEADERS
from cogs.utils.utl_discord    import DiscordUtils        as utl_d
from cogs.utils.utl_general    import GeneralUtils        as utl_g
from cogs.utils.utl_geo        import GeoUtils            as utl_geo
from cogs.utils.utl_geo        import ISO3166
from cogs.utils.utl_pages      import PageUtils           as utl_p
from cogs.utils.utl_simple     import SimpleUtils         as utl_s
from cogs.utils.utl_trans      import TransformationUtils as utl_t

try:
    from bs4 import BeautifulSoup
    bs4_enabled = True
except ImportError:
    bs4_enabled = False



MA_URL         = "https://www.metal-archives.com"
MA_COLOUR      = 0x1b0000
MA_DEFAULT_PIC = "https://i.imgur.com/LzLSFCG.png"
MA_SIMILAR_MAX = 10
MA_TYPE_NAMES  = {"full-length": "Full-length", "ep": "EP", "live album": "Live album", "unknown type": "Unknown type"} # (saved release types are lower case: MA's spelling)
PAGE_TEXT_LIMIT = 2000 # characters per page of search results / discographies
RYM_URL        = "https://rateyourmusic.com"
RYM_COLOUR     = 0x1C6FB6

BROWSER_HEADERS = dict(WEB_HEADERS, **{"Upgrade-Insecure-Requests": "1"})
AJAX_HEADERS    = {"User-Agent": BROWSER_HEADERS["User-Agent"], "Accept": "application/json, text/javascript, */*; q=0.01", "X-Requested-With": "XMLHttpRequest",
                   "Accept-Language": "en-US;q=0.8,en;q=0.7"}

ARTICLES = ["the", "a", "an", "le", "la", "un", "une", "der", "die", "das", "ein", "eine", "o", "as", "os", "of", "ov"]



class InfoFunctions():

    #########################################################################################################
    ##                                            utility                                                  ##
    #########################################################################################################


    def article_filter(s: str) -> str:
        """lowercase alphanumeric words without articles"""
        words = ''.join(c for c in str(s) if c.isalnum() or c == " ").lower().split()
        return ' '.join(w for w in words if w not in ARTICLES).strip()



    def name_variants(s: str) -> list[str]:
        s = str(s).lower().strip()
        return [x for x in [s, utl_s.alphanum(s), InfoFunctions.article_filter(s)] if x]



    def country_code(country: str) -> str:
        """2-letter code of a country name as used by MA/RYM ('INT' for international, '??' if unknown)"""
        name = str(country or "").strip()
        if name.lower() == "international":
            return "INT"
        code = utl_geo.isocode(name) if name and name.lower() != "unknown" else "ERROR"
        return code if len(code) == 2 else "??"



    def country_display(country: str) -> str:
        flag = utl_geo.flag(country) or ("🇺🇳" if str(country).lower() == "international" else "❓")
        return f"{InfoFunctions.country_code(country)} {flag}"



    async def get(session, url: str, headers: dict, params: dict = None):
        return await asyncio.to_thread(session.get, url, headers=headers, params=params, timeout=20)



    def is_blocked(response) -> bool:
        """whether the response is a Cloudflare challenge/block page instead of actual content"""
        return response.status_code in [403, 503] and (response.headers.get("cf-mitigated") is not None or "cloudflare" in response.headers.get("server", "").lower())



    async def now_playing_search(ctx, with_album: bool) -> str:
        """'artist' or 'artist - album' of what the user is currently/last listening to, empty string if nothing found"""
        try:
            data = await fnc_np.current_track(ctx)
        except Exception as e:
            utl_s.debug(f"Error while trying to fetch current track for info search: {e}")
            return ""
        artist = data["artist"]
        album  = data["album"]
        if with_album and album:
            if album.endswith(")") and "(" in album and album.split("(")[0].strip():
                album = album.split("(")[0].strip() # remove e.g. (Remastered)
            return f"{artist} - {album}"
        return artist



    #########################################################################################################
    ##                                          metal archives                                             ##
    #########################################################################################################


    async def metal_archives(ctx, args: str) -> None:
        if not bs4_enabled:
            await ctx.send("Error: Module bs4 (BeautifulSoup) is not installed.")
            return

        if ";" in args:
            search, specification = [x.strip() for x in args.split(";", 1)]
        else:
            search, specification = args.strip(), ""

        if not search:
            async with ctx.typing():
                search = await InfoFunctions.now_playing_search(ctx, False)
        if not search:
            await ctx.send(f"Need a proper searchterm to look up on Metal Archives. {utl_g.emoji('load')}")
            return

        # host setting 'metallum scraping' off: only the saved data (the command check lets it through if there is some)
        use_saved = utl_ma.data_enabled() and await asyncio.to_thread(utl_ma.has_bands)
        if not ctx.bot.webinfo_import["ma"]:
            await InfoFunctions.ma_saved_search(ctx, search, specification, "")
            return

        if not await utl_d.cooldown_check(ctx, "metallum"):
            return

        session = requests.session()
        async with ctx.typing():
            try:
                params   = {"field": "name", "query": search, "sEcho": "1", "iColumns": "3", "sColumns": "", "iDisplayStart": "0", "iDisplayLength": "200",
                            "mDataProp_0": "0", "mDataProp_1": "1", "mDataProp_2": "2"}
                response = await InfoFunctions.get(session, f"{MA_URL}/search/ajax-band-search/", AJAX_HEADERS, params)
                if InfoFunctions.is_blocked(response):
                    if use_saved:
                        await InfoFunctions.ma_saved_search(ctx, search, specification, "Metal Archives didn't answer. ")
                        return
                    await InfoFunctions.ma_send_blocked(ctx, search)
                    return
                rjson    = response.json()
            except Exception as e:
                if use_saved:
                    await InfoFunctions.ma_saved_search(ctx, search, specification, "Metal Archives didn't answer. ")
                    return
                if "Expecting value" in str(e):
                    await ctx.send("Error: Request was probably blocked by the Metal Archives.")
                else:
                    await ctx.send(f"Error while searching term: {e}")
                return

            bands = InfoFunctions.ma_parse_search(rjson.get("aaData", []))
            total = str(rjson.get("iTotalRecords", len(bands)))

            if len(bands) == 0:
                await ctx.send(f"Could not find band with such a name ({utl_t.clean_text(search)}) on the Metal Archives. {utl_g.emoji('shy')}")
                return

            band = bands[0] if len(bands) == 1 else await InfoFunctions.ma_choose_band(ctx, bands, search, specification, total)
            if band is None:
                return

        await InfoFunctions.ma_band_info(ctx, session, band)



    def check_enabled(ctx) -> bool:
        """-ma: with 'metallum scraping' on, or off but with saved data to show ('metallum data' on and bands imported or saved)"""
        if ctx.bot.webinfo_import["ma"] or (utl_ma.data_enabled() and utl_ma.has_bands()):
            return True
        raise commands.CheckFailure("Error: MA scraper disabled")



    async def ma_saved_search(ctx, search: str, specification: str, reason: str) -> None:
        """-ma from the saved bands only (site not answering, or scraping off): the same choice of band as with the site's search results"""
        bands = await asyncio.to_thread(utl_ma.saved_search, search)
        if not bands:
            await ctx.send(f"{reason}No saved band with this name ({utl_t.clean_text(search)}). {utl_g.emoji('shy')}"
                           + (f"\nYou can look it up in your browser: <{MA_URL}/search?searchString={urllib.parse.quote_plus(search)}&type=band_name>" if reason else ""))
            return
        band = bands[0] if len(bands) == 1 else await InfoFunctions.ma_choose_band(ctx, bands, search, specification, f"{len(bands)} saved")
        if band is None:
            return
        saved = await asyncio.to_thread(InfoFunctions.ma_saved, band)
        if saved is None:
            await ctx.send(f"{reason}No saved data of this band.")
            return
        await InfoFunctions.ma_send_saved(ctx, saved, InfoFunctions.ma_saved_note(saved, reason))



    async def ma_send_blocked(ctx, search: str, link: str = "") -> None:
        """error message for requests blocked by Cloudflare, with a link to open in the browser instead"""
        if not link:
            link = f"{MA_URL}/search?searchString={urllib.parse.quote_plus(search)}&type=band_name"
        await ctx.send(f"Error: Metal Archives is blocking automated requests (Cloudflare bot protection). {utl_g.emoji('disappointed')}\nYou can look it up in your browser instead: <{link}>")



    def ma_parse_search(items: list) -> list[dict]:
        """band dicts (link, name, akas, genre, country) from the search json"""
        bands = []
        for item in items:
            try:
                soup = BeautifulSoup(str(item[0]), "html.parser")
                a    = soup.find('a', href=True)
                text = soup.get_text()
                akas = []
                if "a.k.a." in text:
                    akas = [x.strip() for x in text.split("a.k.a.", 1)[1].split(")", 1)[0].split(",") if x.strip()]
                bands.append({"link": a['href'], "name": a.text.strip(), "akas": akas, "genre": str(item[1]).strip(), "country": str(item[2]).strip()})
            except Exception as e:
                utl_s.debug(f"Error while parsing MA search result: {e}")
        return bands



    def ma_matches(bands: list[dict], search: str) -> list[dict]:
        """bands whose name or alias is (more or less) the search term"""
        variants = InfoFunctions.name_variants(search)
        result = []
        for band in bands:
            aliases = []
            for name in [band["name"]] + band["akas"]:
                aliases += InfoFunctions.name_variants(name)
            if any(v in aliases for v in variants):
                result.append(band)
        return result



    def ma_by_country(bands: list[dict], specification: str) -> list[dict]:
        """bands from the given country (name, code or other spelling like 'usa')"""
        target = utl_s.alphanum(specification)
        code   = InfoFunctions.country_code(specification)
        def matches(band) -> bool:
            band_code = InfoFunctions.country_code(band["country"])
            return target in [utl_s.alphanum(band["country"]), band_code.lower()] or (code not in ["??", "INT"] and code == band_code)
        return [b for b in bands if matches(b)]



    async def ma_choose_band(ctx, bands: list[dict], search: str, specification: str, total: str):
        """unique band from the search results, or sends the list of results and returns None"""
        sl  = search.lower().strip()
        slf = utl_s.alphanum(sl)

        # unique match: exact name > exact alias > alphanumeric name > alphanumeric alias
        strategies = [lambda b: b["name"].lower() == sl,
                      lambda b: any(a.lower() == sl for a in b["akas"]),
                      lambda b: utl_s.alphanum(b["name"]) == slf,
                      lambda b: any(utl_s.alphanum(a) == slf for a in b["akas"])]
        if not specification:
            for strategy in strategies:
                found = [b for b in bands if strategy(b)]
                if len(found) == 1:
                    return found[0]
                if len(found) > 1:
                    break

        candidates = bands
        if len(bands) > 20:
            candidates = InfoFunctions.ma_matches(bands, search) or bands

        if not specification:
            await InfoFunctions.ma_send_bandlist(ctx, candidates, search, total)
            return None

        if specification.isdecimal():
            index = int(specification)
            if 1 <= index <= len(candidates):
                return candidates[index-1]
            await ctx.send(f"Invalid index, giving out list. {utl_g.emoji('derpy_playful')}")
            await InfoFunctions.ma_send_bandlist(ctx, candidates, search, total)
            return None

        if not utl_s.alphanum(specification):
            await ctx.send(f"Is that a country specification..? {utl_g.emoji('think_sceptic')}\nMe no recognise... {utl_g.emoji('derpy')}")
            await InfoFunctions.ma_send_bandlist(ctx, candidates, search, total)
            return None

        found = InfoFunctions.ma_by_country(candidates, specification)
        if len(found) == 1:
            return found[0]
        if len(found) == 0:
            await ctx.send(f"Either I did not recognise that country, or a band with this name originating from that country is not on the Metal Archives... {utl_g.emoji('cover_eyes')}")
            return None

        # name + country not unique: try only (more or less) exact name matches
        found = InfoFunctions.ma_by_country(InfoFunctions.ma_matches(bands, search), specification)
        if len(found) == 1:
            return found[0]
        await ctx.send(f"Searchterm + country not unique.. {utl_g.emoji('think')}")
        await InfoFunctions.ma_send_bandlist(ctx, candidates, search, total)
        return None



    async def ma_send_bandlist(ctx, bands: list[dict], search: str, total: str) -> None:
        lines = []
        for i, band in enumerate(bands, start=1):
            aka = f" (a.k.a. {', '.join(band['akas'])})" if band["akas"] else ""
            lines.append(f"{i}. [{band['name']}]({band['link']}){aka} {InfoFunctions.country_display(band['country'])} `{band['genre']}`")
        footer = f"{total} search results on MA - use {ctx.bot.prfx}ma {search}; <index or country> to pick one"
        title  = f"Search results: {utl_t.clean_text(search)}"[:256]
        pages  = [discord.Embed(title=title, description=text, color=MA_COLOUR).set_footer(text=footer[:1900]) for text in utl_d.chunk_text(lines, PAGE_TEXT_LIMIT)]
        await utl_p.send(ctx, "metal archives search", pages, numbered=True)



    def ma_parse_band_page(html_text: str, band: dict) -> dict:
        soup = BeautifulSoup(html_text, "html.parser")

        def field(label: str) -> str:
            try:
                dt = soup.find("dt", string=label)
                return dt.find_next("dd").get_text(" ", strip=True) or "?"
            except Exception:
                return "?"

        info = {"country": field("Country of origin:"), "location": field("Location:"), "status": field("Status:"), "formed": field("Formed in:"),
                "genre": field("Genre:"), "themes": field("Themes:") if soup.find("dt", string="Themes:") else field("Lyrical themes:"),
                "label": field("Current label:") if soup.find("dt", string="Current label:") else field("Last label:"), "years": field("Years active:")}

        h1 = soup.find("h1", class_="band_name")
        info["name"] = h1.get_text(strip=True) if h1 else band["name"]

        band_id = band["link"].rstrip("/").split("/")[-1]
        if not band_id.isdecimal():
            band_id = ""
            for script in soup.find_all("script"):
                text = script.get_text()
                if "var bandId = " in text:
                    band_id = text.split("var bandId = ", 1)[1].split(";", 1)[0].strip().strip('"')
                    break
        info["id"] = band_id

        picture = ""
        for anchor_id in ["photo", "logo"]:
            a = soup.find("a", id=anchor_id, href=True)
            if a is not None:
                picture = a["href"]
                break
        info["photo"]   = picture # (saved as it is; "picture" is what the pages show, see ma_picture)
        info["picture"] = picture or MA_DEFAULT_PIC

        # members
        lineup = soup.find("div", id="band_tab_members_current")
        if "Current lineup" in html_text:
            info["lineup_status"] = "Current "
        elif "Last known lineup" in html_text:
            info["lineup_status"] = "Last known "
        else:
            info["lineup_status"] = ""
        members = []
        if lineup is not None:
            for tr in lineup.find_all("tr"):
                classes = tr.get("class") or []
                tds     = tr.find_all("td")
                if "lineupRow" in classes and tds:
                    name = tds[0].get_text(" ", strip=True)
                    role = tds[1].get_text(" ", strip=True) if len(tds) > 1 else "?"
                    members.append([name, role, ""])
                elif "lineupBandsRow" in classes and members:
                    members[-1][2] = ', '.join(a.get_text(strip=True) for a in tr.find_all("a"))
        info["members"] = members
        info["lineup"]  = InfoFunctions.ma_parse_lineup(soup, info["lineup_status"])
        return info



    def ma_parse_lineup(soup, status: str = "") -> dict:
        """the complete lineup of a band page (saved for -ma and the member timeline): {'status', 'members': [{'name', 'id' (MA artist ID), 'section'
        ('current', 'past', 'current (live)', 'past (live)', 'last known', ...), 'roles' (the row's text), 'see_also', 'stints' (see utl_metallum.role_stints)}]}
        from the 'Complete lineup' tab, without it (bands without past members) from the current, past and live tabs"""
        complete = soup.find("div", id="band_tab_members_all")
        sources  = [(complete, "current")] if complete is not None else \
                   [(soup.find("div", id=f"band_tab_members_{tab}"), section) for tab, section in [("current", "current"), ("past", "past"), ("live", "current (live)")]]
        members  = []
        for div, section in sources:
            if div is None:
                continue
            for tr in div.find_all("tr"):
                classes = tr.get("class") or []
                tds     = tr.find_all("td")
                if "lineupHeaders" in classes:
                    section = ' '.join(tr.get_text(" ", strip=True).lower().split()) or section
                elif "lineupRow" in classes and tds:
                    a     = tds[0].find("a", href=True)
                    roles = tds[1].get_text(" ", strip=True) if len(tds) > 1 else ""
                    members.append({"name": (a or tds[0]).get_text(" ", strip=True), "id": utl_ma.link_id(a["href"], "artists") if a else None, "section": section,
                                    "roles": roles, "see_also": "", "stints": utl_ma.role_stints(roles, "live" in section)})
                elif "lineupBandsRow" in classes and members:
                    members[-1]["see_also"] = ', '.join(x.get_text(strip=True) for x in tr.find_all("a"))
        return {"status": status, "members": members}



    def ma_parse_discography(html_text: str) -> list[dict]:
        soup = BeautifulSoup(html_text, "html.parser")
        releases = []
        for tr in soup.find_all("tr"):
            tds = tr.find_all("td")
            if len(tds) < 3:
                continue
            a = tds[0].find("a", href=True)
            releases.append({"name": tds[0].get_text(strip=True), "link": a["href"] if a else "", "type": tds[1].get_text(strip=True), "year": tds[2].get_text(strip=True),
                             "reviews": tds[3].get_text(" ", strip=True) if len(tds) > 3 else ""})
        return releases



    def ma_parse_similar(html_text: str) -> list[dict]:
        soup = BeautifulSoup(html_text, "html.parser")
        similar = []
        for tr in soup.find_all("tr", id=True):
            tds = tr.find_all("td")
            a   = tr.find("a", href=True)
            if len(tds) < 3 or a is None:
                continue
            similar.append({"name": tds[0].get_text(strip=True), "country": tds[1].get_text(strip=True), "genre": tds[2].get_text(strip=True),
                            "score": tds[3].get_text(strip=True) if len(tds) > 3 else "", "link": a["href"], "ma_id": utl_ma.link_id(a["href"], "bands")})
        return similar



    def ma_info_embed(info: dict, band: dict) -> discord.Embed:
        akas = [a for a in band["akas"] if a != info["name"]]
        embed = discord.Embed(title=info["name"], description=f"(a.k.a. {', '.join(akas)})" if akas else "", url=band["link"], color=MA_COLOUR)
        embed.set_thumbnail(url=info["picture"])
        flag = utl_geo.flag(info["country"])
        embed.add_field(name="Geography:", value=f"country of origin: {info['country']} {flag}\nlocation: {info['location']}"[:1024], inline=False)
        embed.add_field(name="Genre:", value=info["genre"][:1024], inline=False)
        embed.add_field(name="Themes:", value=info["themes"][:1024], inline=False)
        if info["label"] != "?":
            embed.add_field(name="Label:", value=info["label"][:1024], inline=False)
        footer = f"{info['years']}, current status: {info['status']}" + (f"\n{info['note']}" if info.get("note") else "")
        embed.set_footer(text=footer[:2048])
        return embed



    def ma_discography_embed(info: dict, band: dict, releases: list[dict]) -> discord.Embed:
        if releases is None:
            return discord.Embed(title=info["name"], description="Error while trying to fetch discography.", url=band["link"], color=MA_COLOUR)
        if len(releases) == 0:
            return discord.Embed(title=info["name"], description="There are no releases.", url=band["link"], color=MA_COLOUR)

        groups = {"full-length": [], "ep": [], "demo": [], "split": [], "single": [], "other": []}
        for release in releases:
            kind = release["type"].lower()
            key  = kind if kind in groups else "other"
            name = f"[{release['name']}]({release['link']})" if release["link"] else release["name"]
            line = f"{name} ({release['year']})" if key != "other" else f"{name} {release['type']} ({release['year']})"
            groups[key].append(line)

        text  = {k: '\n'.join(v) for k, v in groups.items()}
        count = {k: len(v) for k, v in groups.items()}

        if count["full-length"] > 0 and len(text["full-length"]) <= 4000:
            embed = discord.Embed(title=info["name"], description="**Main discography:**\n" + text["full-length"], url=band["link"], color=MA_COLOUR)
        elif count["full-length"] > 0:
            embed = discord.Embed(title=info["name"], description=f"{count['full-length']} full-length album(s)", url=band["link"], color=MA_COLOUR)
        else:
            embed = discord.Embed(title=info["name"], url=band["link"], color=MA_COLOUR)
        embed.set_thumbnail(url=info["picture"])

        # smaller release types are only listed when there are few bigger releases
        show = {
            "ep":     count["full-length"] < 10 and count["ep"] < 10,
            "demo":   count["full-length"] == 0 and count["ep"] < 3 and count["demo"] < 6 and len(text["ep"]) <= 3000,
            "split":  count["full-length"] == 0 and count["ep"] < 3 and count["demo"] < 5 and count["split"] < 6 and len(text["ep"]) + len(text["demo"]) <= 3000,
            "single": count["full-length"] == 0 and count["ep"] == 0 and count["demo"] == 0 and count["single"] < 6,
            "other":  count["full-length"] == 0 and count["ep"] == 0 and count["demo"] == 0 and count["single"] == 0 and count["split"] == 0 and count["other"] < 6,
        }
        labels   = {"ep": ("EPs:", "EP(s)"), "demo": ("Demos:", "Demo(s)"), "split": ("Splits:", "Split(s)"), "single": ("Singles:", "Single(s)"), "other": ("Misc Releases:", "other release(s)")}
        unlisted = []
        for key, (field_name, footer_name) in labels.items():
            if count[key] == 0:
                continue
            if show[key] and len(text[key]) <= 1024:
                embed.add_field(name=field_name, value=text[key], inline=False)
            else:
                unlisted.append(f"{count[key]} {footer_name}")
        if unlisted:
            embed.set_footer(text=', '.join(unlisted))
        return embed



    def ma_members_embed(info: dict, band: dict) -> discord.Embed:
        embed = discord.Embed(title=info["name"], description=f"**{info['lineup_status']}Line-Up:**", url=band["link"], color=MA_COLOUR)
        embed.set_thumbnail(url=info["picture"])
        length = len(embed.title) + len(embed.description)
        shown  = 0
        for name, role, other_bands in info["members"][:10]:
            value = f"{role}\n> {other_bands}" if other_bands else role
            value = utl_s.shorten(value, 1024)
            name  = name[:256]
            length += len(name) + len(value)
            if length > 5900:
                break
            embed.add_field(name=name, value=value or "?", inline=False)
            shown += 1
        if not info["members"]:
            embed.description += "\nno members listed"
        elif len(info["members"]) > shown:
            embed.set_footer(text=f"{len(info['members']) - shown} members omitted")
        return embed



    def ma_similar_embed(info: dict, band: dict, similar: list[dict]) -> discord.Embed:
        if similar is None:
            text = "Error while trying to fetch similar artists."
        elif len(similar) == 0:
            text = "No similar artists mentioned on the Metal Archives."
        else:
            text = "**Similar Artists:**\n" + '\n'.join(f"[{s['name']}]({s['link']}) - {InfoFunctions.country_display(s['country'])}\n{s['genre']} `({s['score']})`" for s in similar[:MA_SIMILAR_MAX])
        embed = discord.Embed(title=info["name"], description=text[:4096], url=band["link"], color=MA_COLOUR)
        embed.set_thumbnail(url=info["picture"])
        return embed



    def ma_saved(band: dict):
        """the saved data of a band (by the ID of its link), None if there is none or the host setting 'metallum data' is off"""
        ma_id = utl_ma.ma_id_of_link(band.get("link")) or band.get("ma_id")
        if not ma_id or not utl_ma.data_enabled():
            return None
        return utl_ma.saved_band(ma_id)



    def ma_fresh(saved) -> bool:
        """whether a saved band was scraped within 'music info days' (then -ma shows it without asking the site)"""
        return saved is not None and saved.get("source") == "page" and utl_s.force_integer(saved.get("band_updated")) >= utl_s.utcnow() - utl_m.info_max_age()



    def ma_saved_note(saved: dict, reason: str = "") -> str:
        if saved.get("source") != "page":
            return f"{reason}From a Metal Archives data dump (date unknown)"
        return f"{reason}Saved {datetime.datetime.fromtimestamp(utl_s.force_integer(saved.get('band_updated')), datetime.timezone.utc):%Y-%m-%d} from the Metal Archives"



    def ma_picture(ma_id, name: str, photo: str = "") -> str:
        """picture of -ma: the Metal Archives photo, else the artist's custom image, else its saved Spotify or last.fm picture (stored_artist_info), else the default
        (the artists are the ones matched to this MA band, then the artist of the band's name)"""
        photo = "" if photo == MA_DEFAULT_PIC else str(photo or "")
        if photo:
            return photo
        try:
            keys = []
            if utl_s.force_integer(ma_id):
                conFm = utl_m.fm_connection()
                keys  = [str(k) for (k,) in conFm.execute("SELECT artist_key FROM info_artists WHERE ma_id = ?", (utl_s.force_integer(ma_id),)).fetchall() if k]
            if name:
                keys.append(utl_m.artist_key(name))
            for key in dict.fromkeys(keys):
                image = utl_m.stored_artist_info(key)[0]
                if image:
                    return image
        except Exception as e:
            utl_s.debug(f"Error while looking up the picture of {name}: {e}")
        return photo or MA_DEFAULT_PIC



    def ma_saved_pages(saved: dict, note: str, picture: str = "") -> list[discord.Embed]:
        """the four pages of -ma from saved data (as from a scraped page)"""
        def text(key: str) -> str:
            return str(saved.get(key) or "").strip() or "?"
        lineup  = saved.get("lineup") or {}
        members = [[m.get("name", "?"), m.get("roles", "?"), m.get("see_also", "")] for m in lineup.get("members", [])
                   if "live" not in m.get("section", "") and (m.get("section", "").startswith("current") or m.get("section", "").startswith("last known"))]
        band = {"link": saved.get("link") or utl_ma.band_link(saved.get("name", ""), saved["ma_id"]), "name": saved.get("name", ""),
                "akas": [a.strip() for a in str(saved.get("aka") or "").split(";") if a.strip()]}
        info = {"name": saved.get("name") or "?", "id": str(saved["ma_id"]), "country": text("country"), "location": text("location"), "status": text("status"),
                "formed": text("formed"), "genre": text("genre"), "themes": text("themes"), "label": text("label"), "years": text("years_active"),
                "picture": picture or saved.get("photo_url") or MA_DEFAULT_PIC, "lineup_status": lineup.get("status", "") if lineup else "", "members": members, "note": note}
        releases = [{"name": r["name"], "link": r.get("link") or "", "type": MA_TYPE_NAMES.get(r.get("type") or "", str(r.get("type") or "").capitalize()),
                     "year": str(r["year"]) if r.get("year") else "?"} for r in saved.get("releases", [])]
        pages = [InfoFunctions.ma_info_embed(info, band), InfoFunctions.ma_discography_embed(info, band, releases), InfoFunctions.ma_members_embed(info, band),
                 InfoFunctions.ma_similar_embed(info, band, saved.get("similar") if saved.get("similar") is not None else [])]
        if not saved.get("lineup"): # (data dump rows: the dump has no members)
            pages[2].description = "Members aren't saved for this band."
        if saved.get("similar") is None:
            pages[3].description = "Similar artists aren't saved for this band."
        for page in pages[1:]:
            page.set_footer(text=(f"{page.footer.text}\n" if page.footer and page.footer.text else "") + note)
        return pages



    async def ma_send_saved(ctx, saved: dict, note: str) -> None:
        picture = await asyncio.to_thread(InfoFunctions.ma_picture, saved["ma_id"], saved.get("name", ""), saved.get("photo_url") or "")
        await utl_p.send(ctx, "metal archives band", InfoFunctions.ma_saved_pages(saved, note, picture), chapters=[1, 2, 3, 4])



    async def ma_band_info(ctx, session, band: dict) -> None:
        # saved data: shown without request if it was scraped within 'music info days', otherwise only if the site doesn't answer
        saved = await asyncio.to_thread(InfoFunctions.ma_saved, band)
        if InfoFunctions.ma_fresh(saved):
            await InfoFunctions.ma_send_saved(ctx, saved, InfoFunctions.ma_saved_note(saved))
            return
        async with ctx.typing():
            try:
                response = await InfoFunctions.get(session, band["link"], BROWSER_HEADERS)
                if InfoFunctions.is_blocked(response):
                    if saved is not None:
                        await InfoFunctions.ma_send_saved(ctx, saved, InfoFunctions.ma_saved_note(saved, "Metal Archives didn't answer. "))
                        return
                    await InfoFunctions.ma_send_blocked(ctx, band["name"], band["link"])
                    return
                info     = InfoFunctions.ma_parse_band_page(response.text, band)
                info["picture"] = await asyncio.to_thread(InfoFunctions.ma_picture, info["id"], info["name"], info["photo"])
            except Exception as e:
                if saved is not None:
                    await InfoFunctions.ma_send_saved(ctx, saved, InfoFunctions.ma_saved_note(saved, "Metal Archives didn't answer. "))
                    return
                await ctx.send(f"Error while trying to fetch band page: {e}")
                return
            pages   = [InfoFunctions.ma_info_embed(info, band)]
            message = await ctx.send(embed=pages[0])

        loading = utl_g.emoji("load")
        try:
            await message.add_reaction(loading)
        except Exception:
            pass

        # without band ID both stay None, so the pages show an error instead of 'no releases'
        headers  = dict(AJAX_HEADERS, Referer=band["link"])
        releases = similar = None
        if info["id"]:
            try:
                response = await InfoFunctions.get(session, f"{MA_URL}/band/discography/id/{info['id']}/tab/all", headers)
                releases = InfoFunctions.ma_parse_discography(response.text)
            except Exception as e:
                utl_s.debug(f"Error while trying to fetch MA discography: {e}")
            try:
                response = await InfoFunctions.get(session, f"{MA_URL}/band/ajax-recommendations/id/{info['id']}", headers)
                similar  = InfoFunctions.ma_parse_similar(response.text)
            except Exception as e:
                utl_s.debug(f"Error while trying to fetch MA similar artists: {e}")

        pages += [InfoFunctions.ma_discography_embed(info, band, releases), InfoFunctions.ma_members_embed(info, band), InfoFunctions.ma_similar_embed(info, band, similar)]
        # saved (also without 'metallum data': the switch only decides whether saved data is used), with the complete lineup
        try:
            await asyncio.to_thread(utl_ma.save_scraped, info, band, releases, similar)
        except Exception as e:
            utl_s.debug(f"Error while saving the Metal Archives page of {band.get('name')}: {e}")
        try:
            await message.remove_reaction(loading, ctx.bot.user)
        except Exception:
            pass
        # one page per chapter: ℹ️ info, 💽 discography, 👥 members, ♻️ similar artists (stored in the database, so the buttons keep working)
        await utl_p.send(ctx, "metal archives band", pages, chapters=[1, 2, 3, 4], message=message)



    #########################################################################################################
    ##                                          rate your music                                            ##
    #########################################################################################################


    async def rate_your_music(ctx, args: str) -> None:
        """decides whether to fetch artist, album or genre"""
        if not bs4_enabled:
            await ctx.send("Error: Module bs4 (BeautifulSoup) is not installed.")
            return

        arguments = args.strip()
        if arguments == "":
            async with ctx.typing():
                arguments = await InfoFunctions.now_playing_search(ctx, True)
            if " - " not in arguments or not all(x.strip() for x in arguments.split(" - ", 1)):
                await ctx.send("You need to provide an artist or a hyphen-separated `artist - album` pair.\nOr start with argument `genre:` to search for a genre." + (f"\n(Could not find an album for: {utl_t.clean_text(arguments)})" if arguments else ""))
                return

        if not await utl_d.cooldown_check(ctx, "rym"):
            return

        session = requests.session()
        async with ctx.typing():
            try:
                if arguments.lower().startswith("genre:"):
                    genre = '-'.join(arguments.split(":", 1)[1].lower().split())
                    await InfoFunctions.rym_genre(ctx, session, genre)
                elif " - " in arguments:
                    await InfoFunctions.rym_album(ctx, session, arguments)
                else:
                    artist, extra = [x.strip() for x in arguments.split(";", 1)] if ";" in arguments else (arguments, "")
                    await InfoFunctions.rym_artist(ctx, session, artist, extra)
            except Exception as e:
                utl_s.debug(f"Error with RYM request: {e}")
                await ctx.send(f"Error while trying to fetch information from RateYourMusic. {utl_g.emoji('disappointed')}")



    async def rym_artist(ctx, session, artist: str, extra: str) -> None:
        """searches the artist (filtered by country/genre if given after a semicolon) and shows their discography"""
        response = await InfoFunctions.get(session, f"{RYM_URL}/search", BROWSER_HEADERS, {"searchterm": artist, "searchtype": "a"})
        soup     = BeautifulSoup(response.text, "html.parser")

        if len(extra) == 2 and extra.upper() in ISO3166: # country code -> name as on RYM (e.g. 'Korea, Republic of' -> 'Korea')
            extra = ISO3166[extra.upper()].split(",")[0].split(" of ")[0]
        extra_key = utl_s.alphanum(extra)

        artist_url = ""
        for tr in soup.find_all("tr", class_="infobox"):
            a = tr.find("a", href=lambda h: h and h.startswith("/artist/"))
            if a is None:
                continue
            if extra_key and extra_key not in utl_s.alphanum(tr.get_text(" ")):
                continue
            artist_url = RYM_URL + a["href"]
            break

        if not artist_url:
            await ctx.send(f"Could not find artist. {utl_g.emoji('disappointed')}")
            return

        response = await InfoFunctions.get(session, artist_url, BROWSER_HEADERS)
        soup     = BeautifulSoup(response.text, "html.parser")

        h1       = soup.find("h1", class_="artist_name_hdr")
        name     = h1.get_text(" ", strip=True) if h1 else ""
        location = [a.get_text(strip=True) for a in soup.select("div.info_content a.location")]
        genres   = [a.get_text(strip=True) for a in soup.select("div.info_content a.genre")]

        albums = []
        live   = False
        for div in soup.find_all("div", class_=True):
            div_class = div["class"][0]
            if div_class == "disco_header_top":
                header = div.get_text(" ", strip=True)
                if header == "Appears On":
                    break
                live = "Live Album" in header
            elif div_class.startswith("disco_release"):
                albums.append({"rating": "", "ratings": "", "title": "", "url": "", "type": "", "year": ""})
            elif not albums:
                continue
            elif div_class.startswith("disco_avg_rating"):
                albums[-1]["rating"] = div.get_text(strip=True)
            elif div_class == "disco_ratings":
                albums[-1]["ratings"] = div.get_text(strip=True)
            elif div_class == "disco_mainline":
                a = div.find("a", href=True)
                if a is not None:
                    albums[-1]["title"] = a.get_text(strip=True)
                    albums[-1]["url"]   = a["href"]
                    kind = a["href"].split("/release/")[1].split("/")[0] if "/release/" in a["href"] else ""
                    albums[-1]["type"]  = "live album" if live and kind == "album" else kind
            elif div_class == "disco_subline":
                span = div.find("span")
                albums[-1]["year"] = span.get_text(strip=True) if span else ""

        if not name and not albums:
            await ctx.send(f"Error while trying to fetch artist information. {utl_g.emoji('disappointed')}")
            return

        header = f"**{name}**" if name else f"`{artist.lower()}`"
        if location:
            header += "\nLocation: " + ', '.join(location)
        if genres:
            header += "\nGenres: " + ', '.join(genres)
        lines = [header, ""]

        release_count = {}
        previous_type = ""
        shown = 0
        for album in albums:
            kind = album["type"]
            release_count[kind] = release_count.get(kind, 0) + 1
            if kind.lower() in ["single", "musicvideo", "live album", "comp", "unauth"]:
                continue
            if kind != previous_type:
                lines.append(f"**{kind.upper() if kind == 'ep' else kind.capitalize()}(s):**")
            # (a link text is parsed on its own: its underscores only escaped if they can format, elsewhere all)
            title = utl_t.escape_link_text(album["title"]) if album["url"] else utl_t.clean_text_escape_markdown(album["title"])
            title = f"**{title}**" if kind.lower() == "album" else title
            if album["url"]:
                title = f"[{title}]({RYM_URL}{album['url']})"
            lines.append(f"{title} {album['year']} : `{album['rating'] or '?'}` ({album['ratings']})")
            previous_type = kind
            shown += 1
        if albums and shown == 0:
            lines.append("*no Albums or EPs found*")

        # the discography is split into pages (stored in the database, so the buttons keep working)
        footer = ', '.join(f"{n} {k or 'other'}(s)" for k, n in release_count.items())[:1900]
        pages  = []
        for text in utl_d.chunk_text(lines, PAGE_TEXT_LIMIT):
            page = discord.Embed(title="RateYourMusic Artist Info", description=text, url=artist_url, color=RYM_COLOUR)
            if footer:
                page.set_footer(text=footer)
            pages.append(page)
        await utl_p.send(ctx, "rym artist", pages, numbered=True)



    async def rym_album(ctx, session, arguments: str) -> None:
        """searches the release, then fetches the release page"""
        response = await InfoFunctions.get(session, f"{RYM_URL}/search", BROWSER_HEADERS, {"searchterm": arguments, "searchtype": "l"})
        soup     = BeautifulSoup(response.text, "html.parser")
        link     = soup.find("a", class_="searchpage", href=True)
        if link is None:
            await ctx.send("Could not find release on RateYourMusic.")
            return

        album_url = RYM_URL + link["href"]
        response  = await InfoFunctions.get(session, album_url, BROWSER_HEADERS)
        soup      = BeautifulSoup(response.text, "html.parser")

        artist, album = "???", "???"
        container = soup.find("div", id=lambda i: i and i.startswith("media_link_button_container"))
        if container is not None:
            artist = str(container.get("data-artists") or "???").strip()
            album  = str(container.get("data-albums") or "???").strip()

        def meta(prop: str) -> str:
            tag = soup.find("meta", itemprop=prop)
            return str(tag.get("content")).strip() if tag is not None and tag.get("content") else ""

        if album == "???":
            album = meta("name") or album
        rating = meta("ratingValue") or "?"
        count  = meta("ratingCount") or "?"

        cover = ""
        for img in soup.find_all("img"):
            for link in str(img.get("src") or img.get("srcset") or "").split(","):
                link = link.strip().split(" ")[0]
                if link.endswith((".jpg", ".png", ".webp")):
                    cover = link
                    break
            if cover:
                break

        date_span   = soup.find("span", class_=lambda c: c and c.startswith("issue_year"))
        date        = str(date_span.get("title") or "").strip() if date_span else ""
        primary     = [a.get_text(strip=True) for a in soup.select("span.release_pri_genres a")]
        secondary   = [a.get_text(strip=True) for a in soup.select("span.release_sec_genres a")]
        descriptors = [d.strip() for span in soup.select("span.release_pri_descriptors") for d in span.get_text().split(",") if d.strip()]

        description  = f"**{album}**\nby {artist}\n{date}\n\n"
        description += f"**Primary genres:**\n{', '.join(primary)}\n" if primary else "(no primary genre given)\n"
        description += f"**Secondary genres:**\n{', '.join(secondary)}\n" if secondary else "(no secondary genre given)\n"
        if descriptors:
            description += "\n**Descriptors:** " + ', '.join(descriptors) + "\n"
        description += f"\n**Rating Avg.:** `{rating}` (rated by {count})"

        embed = discord.Embed(title="RateYourMusic Album Info", description=description[:4096], url=album_url, color=RYM_COLOUR)
        cover = utl_m.thumbnail_cover(artist, album, cover) # covers marked as NSFW are left out (thumbnails can't be spoilered)
        if cover:
            embed.set_thumbnail(url=cover if cover.startswith("http") else f"https:{cover}")
        await ctx.send(embed=embed)



    async def rym_genre(ctx, session, genre: str) -> None:
        genre_url = f"{RYM_URL}/genre/{urllib.parse.quote(genre)}/"
        response  = await InfoFunctions.get(session, genre_url, BROWSER_HEADERS)
        soup      = BeautifulSoup(response.text, "html.parser")

        detail_text = ""
        span = soup.find("span", class_="rendered_text")
        if span is not None:
            detail_text = BeautifulSoup(str(span).split("<br", 1)[0], "html.parser").get_text().strip()

        top_releases = []
        for div in soup.find_all("div", class_="page_section_charts_carousel_title"):
            release = div.find("a", class_="release", href=True)
            artist  = div.find("a", class_="artist")
            if release is not None and artist is not None and release.get_text(strip=True) and artist.get_text(strip=True):
                top_releases.append(f"`{len(top_releases)+1}.` {artist.get_text(strip=True)} - [{release.get_text(strip=True)}]({RYM_URL}{release['href']})")

        if not top_releases and not detail_text:
            await ctx.send(f"Error: could not find genre. {utl_g.emoji('disappointed')}")
            return

        top_text = ("**Top Releases:**\n" + '\n'.join(top_releases)) if top_releases else ""
        detail_text = utl_s.shorten(detail_text, 4090 - len(top_text))
        description = '\n\n'.join(x for x in [detail_text, top_text] if x)

        embed = discord.Embed(title="RateYourMusic Genre Info", description=description[:4096], url=genre_url, color=RYM_COLOUR)
        await ctx.send(embed=embed)

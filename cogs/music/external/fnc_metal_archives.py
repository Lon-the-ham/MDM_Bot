import asyncio
import datetime
import discord
import requests
import urllib.parse

from discord.ext import commands
from cogs.music.core.utl_music              import MusicUtils          as utl_m
from cogs.music.external.utl_metallum       import MetallumUtils       as utl_ma
from cogs.music.external.utl_metallum_pages import MetallumPageUtils   as utl_mp
from cogs.music.external.utl_metallum_pages import MA_DEFAULT_PIC, bs4_enabled
from cogs.music.external.utl_webpages       import WebpageUtils        as utl_web
from cogs.music.external.utl_webpages       import PAGE_TEXT_LIMIT, BROWSER_HEADERS
from cogs.utils.utl_discord                 import DiscordUtils        as utl_d
from cogs.utils.utl_general                 import GeneralUtils        as utl_g
from cogs.utils.utl_geo                     import GeoUtils            as utl_geo
from cogs.utils.utl_pages                   import PageUtils           as utl_p
from cogs.utils.utl_simple                  import SimpleUtils         as utl_s
from cogs.utils.utl_trans                   import TransformationUtils as utl_t

# METAL ARCHIVES COMMAND: info about a band from the website or the saved data

MA_URL         = "https://www.metal-archives.com"
MA_COLOUR      = 0x1b0000
MA_SIMILAR_MAX = 10
MA_TYPE_NAMES  = {"full-length": "Full-length", "ep": "EP", "live album": "Live album", "unknown type": "Unknown type"} # (saved release types are lower case: MA's spelling)
AJAX_HEADERS   = {"User-Agent": BROWSER_HEADERS["User-Agent"], "Accept": "application/json, text/javascript, */*; q=0.01", "X-Requested-With": "XMLHttpRequest",
                  "Accept-Language": "en-US;q=0.8,en;q=0.7"}
ARTICLES       = ["the", "a", "an", "le", "la", "un", "une", "der", "die", "das", "ein", "eine", "o", "as", "os", "of", "ov"]



class MetalArchivesFunctions():

    #########################################################################################################
    ##                                         names and countries                                         ##
    #########################################################################################################


    def article_filter(s: str) -> str:
        """lowercase alphanumeric words without articles"""
        words = ''.join(c for c in str(s) if c.isalnum() or c == " ").lower().split()
        return ' '.join(w for w in words if w not in ARTICLES).strip()



    def name_variants(s: str) -> list[str]:
        s = str(s).lower().strip()
        return [x for x in [s, utl_s.alphanum(s), MetalArchivesFunctions.article_filter(s)] if x]



    def country_code(country: str) -> str:
        """2-letter code of a country name as used by MA/RYM ('INT' for international, '??' if unknown)"""
        name = str(country or "").strip()
        if name.lower() == "international":
            return "INT"
        code = utl_geo.isocode(name) if name and name.lower() != "unknown" else "ERROR"
        return code if len(code) == 2 else "??"



    def country_display(country: str) -> str:
        flag = utl_geo.flag(country) or ("🇺🇳" if str(country).lower() == "international" else "❓")
        return f"{MetalArchivesFunctions.country_code(country)} {flag}"



    #########################################################################################################
    ##                                               command                                               ##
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
                search = await utl_web.now_playing_search(ctx, False)
        if not search:
            await ctx.send(f"Need a proper searchterm to look up on Metal Archives. {utl_g.emoji('load')}")
            return

        # host setting 'metallum scraping' off: only the saved data (the command check lets it through if there is some)
        use_saved = utl_ma.data_enabled() and await asyncio.to_thread(utl_ma.has_bands)
        if not ctx.bot.webinfo_import["ma"]:
            await MetalArchivesFunctions.ma_saved_search(ctx, search, specification, "")
            return

        if not await utl_d.cooldown_check(ctx, "metallum"):
            return

        session = requests.session()
        async with ctx.typing():
            try:
                params   = {"field": "name", "query": search, "sEcho": "1", "iColumns": "3", "sColumns": "", "iDisplayStart": "0", "iDisplayLength": "200",
                            "mDataProp_0": "0", "mDataProp_1": "1", "mDataProp_2": "2"}
                response = await utl_web.get(session, f"{MA_URL}/search/ajax-band-search/", AJAX_HEADERS, params)
                if utl_web.is_blocked(response):
                    if use_saved:
                        await MetalArchivesFunctions.ma_saved_search(ctx, search, specification, "Metal Archives didn't answer. ")
                        return
                    await MetalArchivesFunctions.ma_send_blocked(ctx, search)
                    return
                rjson    = response.json()
            except Exception as e:
                if use_saved:
                    await MetalArchivesFunctions.ma_saved_search(ctx, search, specification, "Metal Archives didn't answer. ")
                    return
                if "Expecting value" in str(e):
                    await ctx.send("Error: Request was probably blocked by the Metal Archives.")
                else:
                    await ctx.send(f"Error while searching term: {e}")
                return

            bands = utl_mp.ma_parse_search(rjson.get("aaData", []))
            total = str(rjson.get("iTotalRecords", len(bands)))

            if len(bands) == 0:
                await ctx.send(f"Could not find band with such a name ({utl_t.clean_text(search)}) on the Metal Archives. {utl_g.emoji('shy')}")
                return

            band = bands[0] if len(bands) == 1 else await MetalArchivesFunctions.ma_choose_band(ctx, bands, search, specification, total)
            if band is None:
                return

        await MetalArchivesFunctions.ma_band_info(ctx, session, band)



    def check_enabled(ctx) -> bool:
        """-ma: with 'metallum scraping' on, or off but with saved data to show ('metallum data' on and bands imported or saved)"""
        if ctx.bot.webinfo_import["ma"] or (utl_ma.data_enabled() and utl_ma.has_bands()):
            return True
        raise commands.CheckFailure("Error: MA scraper disabled")



    async def ma_send_blocked(ctx, search: str, link: str = "") -> None:
        """error message for requests blocked by Cloudflare, with a link to open in the browser instead"""
        if not link:
            link = f"{MA_URL}/search?searchString={urllib.parse.quote_plus(search)}&type=band_name"
        await ctx.send(f"Error: Metal Archives is blocking automated requests (Cloudflare bot protection). {utl_g.emoji('disappointed')}\nYou can look it up in your browser instead: <{link}>")



    async def ma_band_info(ctx, session, band: dict) -> None:
        # saved data: shown without request if it was scraped within 'music info days', otherwise only if the site doesn't answer
        saved = await asyncio.to_thread(MetalArchivesFunctions.ma_saved, band)
        if MetalArchivesFunctions.ma_fresh(saved):
            await MetalArchivesFunctions.ma_send_saved(ctx, saved, MetalArchivesFunctions.ma_saved_note(saved))
            return
        async with ctx.typing():
            try:
                response = await utl_web.get(session, band["link"], BROWSER_HEADERS)
                if utl_web.is_blocked(response):
                    if saved is not None:
                        await MetalArchivesFunctions.ma_send_saved(ctx, saved, MetalArchivesFunctions.ma_saved_note(saved, "Metal Archives didn't answer. "))
                        return
                    await MetalArchivesFunctions.ma_send_blocked(ctx, band["name"], band["link"])
                    return
                info     = utl_mp.ma_parse_band_page(response.text, band)
                info["picture"] = await asyncio.to_thread(MetalArchivesFunctions.ma_picture, info["id"], info["name"], info["photo"])
            except Exception as e:
                if saved is not None:
                    await MetalArchivesFunctions.ma_send_saved(ctx, saved, MetalArchivesFunctions.ma_saved_note(saved, "Metal Archives didn't answer. "))
                    return
                await ctx.send(f"Error while trying to fetch band page: {e}")
                return
            pages   = [MetalArchivesFunctions.ma_info_embed(info, band)]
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
                response = await utl_web.get(session, f"{MA_URL}/band/discography/id/{info['id']}/tab/all", headers)
                releases = utl_mp.ma_parse_discography(response.text)
            except Exception as e:
                utl_s.debug(f"Error while trying to fetch MA discography: {e}")
            try:
                response = await utl_web.get(session, f"{MA_URL}/band/ajax-recommendations/id/{info['id']}", headers)
                similar  = utl_mp.ma_parse_similar(response.text)
            except Exception as e:
                utl_s.debug(f"Error while trying to fetch MA similar artists: {e}")

        pages += [MetalArchivesFunctions.ma_discography_embed(info, band, releases), MetalArchivesFunctions.ma_members_embed(info, band), MetalArchivesFunctions.ma_similar_embed(info, band, similar)]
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
    ##                                           choosing a band                                           ##
    #########################################################################################################


    def ma_matches(bands: list[dict], search: str) -> list[dict]:
        """bands whose name or alias is (more or less) the search term"""
        variants = MetalArchivesFunctions.name_variants(search)
        result = []
        for band in bands:
            aliases = []
            for name in [band["name"]] + band["akas"]:
                aliases += MetalArchivesFunctions.name_variants(name)
            if any(v in aliases for v in variants):
                result.append(band)
        return result



    def ma_by_country(bands: list[dict], specification: str) -> list[dict]:
        """bands from the given country (name, code or other spelling like 'usa')"""
        target = utl_s.alphanum(specification)
        code   = MetalArchivesFunctions.country_code(specification)
        def matches(band) -> bool:
            band_code = MetalArchivesFunctions.country_code(band["country"])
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
            candidates = MetalArchivesFunctions.ma_matches(bands, search) or bands

        if not specification:
            await MetalArchivesFunctions.ma_send_bandlist(ctx, candidates, search, total)
            return None

        if specification.isdecimal():
            index = int(specification)
            if 1 <= index <= len(candidates):
                return candidates[index-1]
            await ctx.send(f"Invalid index, giving out list. {utl_g.emoji('derpy_playful')}")
            await MetalArchivesFunctions.ma_send_bandlist(ctx, candidates, search, total)
            return None

        if not utl_s.alphanum(specification):
            await ctx.send(f"Is that a country specification..? {utl_g.emoji('think_sceptic')}\nMe no recognise... {utl_g.emoji('derpy')}")
            await MetalArchivesFunctions.ma_send_bandlist(ctx, candidates, search, total)
            return None

        found = MetalArchivesFunctions.ma_by_country(candidates, specification)
        if len(found) == 1:
            return found[0]
        if len(found) == 0:
            await ctx.send(f"Either I did not recognise that country, or a band with this name originating from that country is not on the Metal Archives... {utl_g.emoji('cover_eyes')}")
            return None

        # name + country not unique: try only (more or less) exact name matches
        found = MetalArchivesFunctions.ma_by_country(MetalArchivesFunctions.ma_matches(bands, search), specification)
        if len(found) == 1:
            return found[0]
        await ctx.send(f"Searchterm + country not unique.. {utl_g.emoji('think')}")
        await MetalArchivesFunctions.ma_send_bandlist(ctx, candidates, search, total)
        return None



    async def ma_send_bandlist(ctx, bands: list[dict], search: str, total: str) -> None:
        lines = []
        for i, band in enumerate(bands, start=1):
            aka = f" (a.k.a. {', '.join(band['akas'])})" if band["akas"] else ""
            lines.append(f"{i}. [{utl_t.escape_link_text(band['name'])}]({band['link']}){aka} {MetalArchivesFunctions.country_display(band['country'])} `{band['genre']}`")
        footer = f"{total} search results on MA - use {ctx.bot.prfx}ma {search}; <index or country> to pick one"
        title  = f"Search results: {utl_t.clean_text(search)}"[:256]
        pages  = [discord.Embed(title=title, description=text, color=MA_COLOUR).set_footer(text=footer[:1900]) for text in utl_d.chunk_text(lines, PAGE_TEXT_LIMIT)]
        await utl_p.send(ctx, "metal archives search", pages, numbered=True)



    #########################################################################################################
    ##                                                embeds                                               ##
    #########################################################################################################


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
            name = f"[{utl_t.escape_link_text(release['name'])}]({release['link']})" if release["link"] else utl_t.clean_text_escape_markdown(release["name"])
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
            text = "**Similar Artists:**\n" + '\n'.join(f"[{utl_t.escape_link_text(s['name'])}]({s['link']}) - {MetalArchivesFunctions.country_display(s['country'])}\n{s['genre']} `({s['score']})`" for s in similar[:MA_SIMILAR_MAX])
        embed = discord.Embed(title=info["name"], description=text[:4096], url=band["link"], color=MA_COLOUR)
        embed.set_thumbnail(url=info["picture"])
        return embed



    #########################################################################################################
    ##                                              saved data                                             ##
    #########################################################################################################


    async def ma_saved_search(ctx, search: str, specification: str, reason: str) -> None:
        """-ma from the saved bands only (site not answering, or scraping off): the same choice of band as with the site's search results"""
        bands = await asyncio.to_thread(utl_ma.saved_search, search)
        if not bands:
            await ctx.send(f"{reason}No saved band with this name ({utl_t.clean_text(search)}). {utl_g.emoji('shy')}"
                           + (f"\nYou can look it up in your browser: <{MA_URL}/search?searchString={urllib.parse.quote_plus(search)}&type=band_name>" if reason else ""))
            return
        band = bands[0] if len(bands) == 1 else await MetalArchivesFunctions.ma_choose_band(ctx, bands, search, specification, f"{len(bands)} saved")
        if band is None:
            return
        saved = await asyncio.to_thread(MetalArchivesFunctions.ma_saved, band)
        if saved is None:
            await ctx.send(f"{reason}No saved data of this band.")
            return
        await MetalArchivesFunctions.ma_send_saved(ctx, saved, MetalArchivesFunctions.ma_saved_note(saved, reason))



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
        return MA_DEFAULT_PIC



    def ma_saved_pages(saved: dict, note: str, picture: str = "") -> list[discord.Embed]:
        """the four pages of -ma from saved data (as from a scraped page)"""
        def text(key: str) -> str:
            return str(saved.get(key) or "").strip() or "?"
        # the saved row in the form of a parsed page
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

        pages = [MetalArchivesFunctions.ma_info_embed(info, band), MetalArchivesFunctions.ma_discography_embed(info, band, releases), MetalArchivesFunctions.ma_members_embed(info, band),
                 MetalArchivesFunctions.ma_similar_embed(info, band, saved.get("similar") if saved.get("similar") is not None else [])]
        if not saved.get("lineup"): # (data dump rows: the dump has no members)
            pages[2].description = "Members aren't saved for this band."
        if saved.get("similar") is None:
            pages[3].description = "Similar artists aren't saved for this band."
        for page in pages[1:]:
            page.set_footer(text=(f"{page.footer.text}\n" if page.footer and page.footer.text else "") + note)
        return pages



    async def ma_send_saved(ctx, saved: dict, note: str) -> None:
        picture = await asyncio.to_thread(MetalArchivesFunctions.ma_picture, saved["ma_id"], saved.get("name", ""), saved.get("photo_url") or "")
        await utl_p.send(ctx, "metal archives band", MetalArchivesFunctions.ma_saved_pages(saved, note, picture), chapters=[1, 2, 3, 4])

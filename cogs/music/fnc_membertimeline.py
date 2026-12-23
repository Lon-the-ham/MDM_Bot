import asyncio
import datetime
import discord
import html
import io
import json
import os
import re
import requests
import urllib.parse

from discord.ext                   import commands
from cogs.music.utl_easytimeline   import EasyTimeline        as utl_et
from cogs.music.utl_metallum       import MetallumUtils       as utl_ma
from cogs.music.utl_metallum_pages import MetallumPageUtils   as utl_mp
from cogs.music.utl_music          import MusicUtils          as utl_m
from cogs.music.utl_music_info     import MusicInfoUtils      as utl_mi
from cogs.music.utl_music_info     import MB_GROUP_TYPES, MB_MEMBER_TYPES, MB_PAGE_INC
from cogs.music.utl_timeline_image import TimelineImage       as utl_ti
from cogs.music.utl_timeline_image import Member, Release, Stint, Timeline, image_enabled, normalise_role, sort_roles
from cogs.music.utl_webpages       import WebpageUtils        as utl_web
from cogs.music.utl_webpages       import BROWSER_HEADERS
from cogs.utils.utl_discord        import DiscordUtils        as utl_d
from cogs.utils.utl_general        import GeneralUtils        as utl_g
from cogs.utils.utl_geo            import GeoUtils            as utl_geo
from cogs.utils.utl_pages          import PageUtils           as utl_p
from cogs.utils.utl_simple         import SimpleUtils         as utl_s
from cogs.utils.utl_trans          import TransformationUtils as utl_t

# MEMBER TIMELINE: a band's lineup history as an image (one row per member, coloured by role, lines for the releases)
# sources in this order (plan: other/plans/membertimeline_plan.md): Wikipedia timeline, Metal Archives (saved line-ups, see utl_metallum), MusicBrainz
# the band is always looked up on MusicBrainz first: its page also links the band's Wikidata item and Metal Archives page for the other sources,
# so the Wikipedia article is the right band's (no guessing by name)

MB_SITE        = "https://musicbrainz.org"
MB_COLOUR      = 0xba478f
SEARCH_LIMIT   = 25   # search results (all exact matches are listed when the name isn't unique)
LIST_LIMIT     = 10   # top results listed when no band has exactly this name
SCORE_LEAD     = 5    # search score lead that picks a band among several with the same name
MB_PAUSE       = 1.1  # seconds between MusicBrainz requests (about one per second allowed)

FLAG_ATTRIBUTES = {"original", "additional", "guest", "minor", "solo"} # relation attributes that are no roles

WP_SITE        = "https://en.wikipedia.org"
WP_PAGE_HTML   = "https://en.wikipedia.org/w/rest.php/v1/page/{}/html" # Parsoid HTML: has the timeline markup even when it comes from a template
WIKIDATA_API   = "https://www.wikidata.org/w/api.php"
WP_PAUSE       = 0.5
TIMELINE_DATA  = re.compile(r"""data-mw=(?:"([^"]*)"|'([^']*)')""")          # JSON of an extension tag (single-quoted in the REST HTML)
TIMELINE_PNG   = re.compile(r"""src=["']([^"']*/timeline/[^"']+\.png)["']""") # Wikipedia's own image of a timeline
MEMBER_LIST    = re.compile(r"""href=(?:"\./(List_of_[^"#?]+)"|'\./(List_of_[^'#?]+)')""") # (each quote on its own: "./List_of_Guns_N'_Roses_members")

NO_RELEASES_NOTE = "No {} lines: MusicBrainz didn't answer" # (the timeline is drawn without them)

SOURCE_ALIASES = {"wp": "wp", "wiki": "wp", "wikipedia": "wp", "ma": "ma", "metal": "ma", "metallum": "ma", "metalarchives": "ma", "mb": "mb", "musicbrainz": "mb"}



class MemberTimelineFunctions():

    def check_enabled(ctx) -> bool:
        if not image_enabled:
            raise commands.CheckFailure("This functionality is turned off (Pillow module not installed).")
        return True



    #########################################################################################################
    ##                                            arguments                                                ##
    #########################################################################################################


    def parse_args(args: str) -> dict:
        """search, specification (after ';': index or country), flags --live, --eps, --source <wp|ma|mb> (or --wp, --ma, --mb)
        'source' is None without --source, '?' for an unknown one"""
        options = {"live": False, "eps": False, "source": None}
        words, rest = str(args).replace(";", " ; ").split(), [] # (';' apart, so that 'ghost --live; 2' finds the flag)
        i = 0
        while i < len(words):
            word = words[i].lower()
            if word in ["--live", "-live", "--touring"]:
                options["live"] = True
            elif word in ["--eps", "-eps", "--ep"]:
                options["eps"] = True
            elif word in ["--source", "-source"]:
                options["source"] = SOURCE_ALIASES.get(words[i+1].lower(), "?") if i + 1 < len(words) else "?"
                i += 1
            elif word.startswith("--source="):
                options["source"] = SOURCE_ALIASES.get(word.split("=", 1)[1], "?")
            elif word.startswith("--") and word[2:] in SOURCE_ALIASES:
                options["source"] = SOURCE_ALIASES[word[2:]]
            else:
                rest.append(words[i])
            i += 1
        text = ' '.join(rest)
        if ";" in text:
            search, specification = [x.strip() for x in text.split(";", 1)]
        else:
            search, specification = text.strip(), ""
        options.update({"search": search, "specification": specification})
        return options



    #########################################################################################################
    ##                                       MusicBrainz parsing                                           ##
    #########################################################################################################


    def mb_date(text, position: str):
        """date of a MusicBrainz date ('YYYY', 'YYYY-MM' or 'YYYY-MM-DD'), None if empty
        position: where an incomplete date lies in its year/month: 'start', 'end' or 'middle'"""
        parts = str(text or "").split("-")
        year  = utl_s.force_integer(parts[0]) if parts[0].isdecimal() else 0
        if not 1 <= year <= 9999:
            return None
        month = utl_s.force_integer(parts[1]) if len(parts) > 1 and parts[1].isdecimal() else 0
        day   = utl_s.force_integer(parts[2]) if len(parts) > 2 and parts[2].isdecimal() else 0
        if not 1 <= month <= 12:
            return {"start": datetime.date(year, 1, 1), "middle": datetime.date(year, 7, 1)}.get(position, datetime.date(year, 12, 31))
        if day:
            try:
                return datetime.date(year, month, day)
            except ValueError:
                pass # (invalid day: like a date without day)
        if position == "start":
            return datetime.date(year, month, 1)
        if position == "middle":
            return datetime.date(year, month, 15)
        if month == 12:
            return datetime.date(year, 12, 31)
        return datetime.date(year, month + 1, 1) - datetime.timedelta(days=1)



    def mb_roles(relation: dict) -> list[str]:
        """normalised roles of a member relation (flags like 'original' left out)"""
        roles = [normalise_role(a) for a in relation.get("attributes", []) if str(a).lower() not in FLAG_ATTRIBUTES]
        if not any(roles) and relation.get("type") == "vocal supporting musician":
            roles = ["vocals"]
        return sort_roles(roles)



    def mb_release_kind(group: dict, mbid: str, eps: bool):
        """'album' or 'ep' (with eps) for a studio album or EP of the artist alone, else None: no live albums, compilations etc. (secondary types), no splits or collaborations"""
        kind = {"Album": "album", "EP": "ep"}.get(group.get("primary-type"))
        if kind is None or (kind == "ep" and not eps) or group.get("secondary-types"):
            return None
        credits = [c for c in group.get("artist-credit", []) if isinstance(c, dict)]
        if credits and (len(credits) != 1 or (credits[0].get("artist") or {}).get("id") != mbid):
            return None
        return kind



    def mb_releases(groups: list[dict], mbid: str, eps: bool) -> list[Release]:
        """studio albums (and EPs) of the artist alone (see mb_release_kind), by date"""
        releases = []
        for group in groups:
            kind = MemberTimelineFunctions.mb_release_kind(group, mbid, eps)
            date = MemberTimelineFunctions.mb_date(group.get("first-release-date"), "middle")
            if kind is not None and date is not None:
                releases.append(Release(date, str(group.get("title", "")), kind))
        return sorted(releases, key=lambda r: r.date)



    def mb_timeline(page: dict, groups: list[dict], today: datetime.date, live: bool, eps: bool) -> Timeline:
        """timeline of a MusicBrainz artist page (with artist-rels) and its release groups"""
        mbid     = str(page.get("id", ""))
        releases = MemberTimelineFunctions.mb_releases(groups, mbid, eps)

        # member relations, the same person and period merged (MusicBrainz often has one relation per instrument)
        people = {} # person id -> {"name", "stints": {(begin, end, ended, live): {"roles", "original"}}}
        for relation in page.get("relations", []):
            if relation.get("target-type") != "artist" or relation.get("direction") != "backward" or relation.get("type") not in MB_MEMBER_TYPES:
                continue
            is_live = MB_MEMBER_TYPES[relation["type"]]
            if is_live and not live:
                continue
            artist = relation.get("artist") or {}
            person = artist.get("id") or artist.get("name")
            if not person:
                continue
            name   = str(artist.get("name") or relation.get("target-credit") or "?") # (the main name: 'credited as' names are rarer and sometimes misspelt)
            entry  = people.setdefault(person, {"name": name, "stints": {}})
            key    = (relation.get("begin"), relation.get("end"), bool(relation.get("ended")), is_live)
            stint  = entry["stints"].setdefault(key, {"roles": [], "original": False})
            stint["roles"]    = sort_roles(stint["roles"] + MemberTimelineFunctions.mb_roles(relation))
            stint["original"] = stint["original"] or "original" in [str(a).lower() for a in relation.get("attributes", [])]

        # period of the band: its own dates, else the earliest/latest known date
        # a member's start or a release only moves the band's start if it is clearly earlier ('1981' doesn't move 1981-10-28 to 1981-01-01, the member is clamped instead)
        span       = page.get("life-span") or {}
        dates      = [(MemberTimelineFunctions.mb_date(k[0], "start"), MemberTimelineFunctions.mb_date(k[0], "end")) for p in people.values() for k in p["stints"]]
        dates     += [(MemberTimelineFunctions.mb_date(g.get("first-release-date"), "middle"), MemberTimelineFunctions.mb_date(g.get("first-release-date"), "end"))
                      for g in groups if MemberTimelineFunctions.mb_release_kind(g, mbid, eps)]
        band_start = MemberTimelineFunctions.mb_date(span.get("begin"), "start")
        known      = [shown for shown, latest in dates if shown is not None and (band_start is None or latest < band_start)]
        founded    = band_start # (members without start date are counted from here: original ones for sure, others marked as uncertain)
        band_start = min([band_start] + known if band_start is not None else known, default=None)
        ended      = bool(span.get("ended"))
        band_end   = MemberTimelineFunctions.mb_date(span.get("end"), "end") if ended else None
        if ended and band_end is None:
            ends     = [MemberTimelineFunctions.mb_date(k[1], "end") for p in people.values() for k in p["stints"]] + [r.date for r in releases]
            band_end = max([d for d in ends if d is not None], default=today)
        period_end = min(band_end or today, today)
        if band_start is None or band_start > period_end:
            band_start = min(known + [period_end - datetime.timedelta(days=365)])

        members = []
        for entry in people.values():
            stints = []
            for (begin, end, left, is_live), data in entry["stints"].items():
                start           = MemberTimelineFunctions.mb_date(begin, "start")
                uncertain_start = start is None and not data["original"]
                start           = start or founded or band_start
                if start > period_end:
                    continue # (joins later: an announced member)
                stop            = MemberTimelineFunctions.mb_date(end, "end")
                uncertain_end   = stop is None and left
                if stop is None:
                    stop = start + datetime.timedelta(days=365) if left else period_end
                start = min(max(start, band_start), period_end)
                stop  = min(max(stop, start), period_end)
                stints.append(Stint(start, stop, data["roles"], is_live, uncertain_start, uncertain_end))
            if stints:
                members.append(Member(entry["name"], stints))

        return Timeline(band=str(page.get("name", "?")), source="MusicBrainz", source_url=f"musicbrainz.org/artist/{mbid}", start=band_start, end=period_end,
                        active=band_end is None or band_end >= today, members=members, releases=[r for r in releases if r.date <= period_end])



    def mb_named(artist: dict, search: str) -> bool:
        """whether the artist is named (or also known as) the search term"""
        names = [artist.get("name", "")] + [alias.get("name", "") for alias in artist.get("aliases") or []]
        return any(utl_mi.same_name(name, search) for name in names)



    def mb_choices(artists: list[dict], search: str) -> list[dict]:
        """the artists named (or also known as) the search term, else the top results"""
        exact = [a for a in artists if MemberTimelineFunctions.mb_named(a, search)]
        return exact or artists[:LIST_LIMIT]



    def mb_pick(choices: list[dict], search: str, specification: str):
        """(the chosen artist or None, the artists to list instead, message)
        the list is always all choices, so that its numbers work with '; <index>'"""
        exact = [a for a in choices if MemberTimelineFunctions.mb_named(a, search)]
        if not specification:
            # groups first; of several with this name the clearly best match (MusicBrainz scores well-known artists higher: Iron Maiden 100, the 60s band 69)
            candidates = sorted([a for a in exact if a.get("type") in MB_GROUP_TYPES] or exact, key=lambda a: -utl_s.force_integer(a.get("score")))
            if len(candidates) == 1 or (len(candidates) > 1 and utl_s.force_integer(candidates[0].get("score")) - utl_s.force_integer(candidates[1].get("score")) >= SCORE_LEAD):
                return candidates[0], [], ""
            return None, choices, ""
        if specification.isdecimal():
            index = int(specification)
            if 1 <= index <= len(choices):
                return choices[index-1], [], ""
            return None, choices, "Invalid index, giving out list."
        code  = utl_geo.isocode(specification)
        found = [a for a in choices if (len(code) == 2 and a.get("country") == code)
                 or utl_s.alphanum((a.get("area") or {}).get("name", "")) == utl_s.alphanum(specification)]
        if len(found) == 1:
            return found[0], [], ""
        if not found:
            return None, choices, "No band with this name from there, giving out list."
        return None, choices, "Name + country not unique, giving out list."



    #########################################################################################################
    ##                                       MusicBrainz requests                                          ##
    #########################################################################################################


    def fresh(updated: int) -> bool:
        """whether something saved at this time is within the info max age (host setting 'music info days')"""
        return updated >= utl_s.utcnow() - utl_m.info_max_age()



    async def mb_page(bot, mbid: str, saved) -> dict:
        """the band's page: the saved one within the info max age, else fetched (and saved), else an older saved one; raises if there is none"""
        if saved is not None and saved["page"] is not None and MemberTimelineFunctions.fresh(saved["page_updated"]):
            return saved["page"]
        try:
            await asyncio.sleep(MB_PAUSE)
            rjson = await utl_mi.musicbrainz_get(bot, f"artist/{mbid}", {"inc": MB_PAGE_INC}, retry=True)
        except Exception:
            if saved is not None and saved["page"] is not None:
                return saved["page"]
            raise
        page = utl_mi.band_page(rjson)
        if page is None:
            return rjson # (no band: not saved, the command says so)
        await asyncio.to_thread(utl_mi.save_band, mbid, page=page)
        return page



    async def mb_release_groups(bot, mbid: str, saved) -> list[dict]:
        """the band's studio albums and EPs: the saved ones within the info max age, else fetched (and saved), else older saved ones; raises if there are none"""
        if saved is not None and saved["releases"] is not None and MemberTimelineFunctions.fresh(saved["releases_updated"]):
            return saved["releases"]
        try:
            await asyncio.sleep(MB_PAUSE)
            return await utl_mi.musicbrainz_release_groups(bot, mbid, retry=True)
        except Exception:
            if saved is not None and saved["releases"] is not None:
                return saved["releases"]
            raise



    async def send_bandlist(ctx, artists: list[dict], search: str, message: str) -> None:
        """the artists numbered for '; <index>' (pages if they don't fit in one)"""
        lines = []
        for i, artist in enumerate(artists, start=1):
            span    = artist.get("life-span") or {}
            years   = ""
            if span.get("begin"):
                years = f"{str(span['begin'])[:4]}–" + (str(span.get("end") or "?")[:4] if span.get("ended") else "")
            details = ' '.join(x for x in [utl_geo.flag(artist.get("country") or "") or "", f"`{artist.get('type') or '?'}`", years] if x)
            extra   = f" ({utl_t.clean_text(artist['disambiguation'])})" if artist.get("disambiguation") else ""
            lines.append(f"{i}. [{utl_t.escape_link_text(artist.get('name', '?'))}]({MB_SITE}/artist/{artist.get('id')}){extra} {details}")
        footer = f"use {ctx.bot.prfx}mtl {search}; <index or country> to pick one"
        pages  = [discord.Embed(title=f"MusicBrainz search: {utl_t.clean_text(search)}"[:256], description=text, color=MB_COLOUR).set_footer(text=footer[:2048])
                  for text in utl_d.chunk_text(lines, 2000)]
        if message:
            await ctx.send(message)
        await utl_p.send(ctx, "member timeline search", pages, numbered=True)



    #########################################################################################################
    ##                                         other sources                                               ##
    #########################################################################################################


    def wp_headers(bot, token: bool = True) -> dict:
        """bot name, version and contact address (as the Wikimedia user agent policy asks), the optional token for higher rate limits"""
        headers = utl_mi.musicbrainz_headers(bot)
        key     = (os.getenv("wikipedia_token") or "").strip()
        if token and key:
            headers["Authorization"] = f"Bearer {key}"
        return headers



    async def wp_get(bot, url: str, params: dict = None):
        """response (redirects followed): repeated without the token if the token is refused,
        and once more after a short wait if Wikipedia asks to slow down (429, it does so after bursts of requests)"""
        headers = MemberTimelineFunctions.wp_headers(bot)
        for attempt in range(2):
            response = await utl_m.web_get(url, headers, params)
            if response.status_code in [401, 403] and "Authorization" in headers:
                utl_s.debug(f"Wikipedia token refused ({response.status_code}), retrying without token")
                headers  = MemberTimelineFunctions.wp_headers(bot, False)
                response = await utl_m.web_get(url, headers, params)
            if response.status_code != 429 or attempt:
                break
            await asyncio.sleep(min(max(utl_s.force_integer(response.headers.get("retry-after")), 2), 5))
        return response



    def wp_link_targets(links: list[str]) -> tuple:
        """(English Wikipedia title, Wikidata item) from the band's MusicBrainz links, None for each that isn't there"""
        title, item = None, None
        for link in links:
            wiki = re.match(r"https?://en\.(?:m\.)?wikipedia\.org/wiki/([^?#]+)", link)
            data = re.search(r"wikidata\.org/wiki/(Q\d+)", link)
            if wiki and title is None:
                title = urllib.parse.unquote(wiki.group(1)).replace(" ", "_")
            if data and item is None:
                item = data.group(1)
        return title, item



    def wp_timelines(page: str) -> list[tuple]:
        """(markup, url of Wikipedia's PNG or None) of every timeline in an article's Parsoid HTML, in page order"""
        found = []
        for match in TIMELINE_DATA.finditer(page):
            raw = match.group(1) if match.group(1) is not None else match.group(2)
            if "timeline" not in raw:
                continue
            try:
                data = json.loads(html.unescape(raw))
            except ValueError:
                continue
            if not isinstance(data, dict) or data.get("name") != "timeline" or not (data.get("body") or {}).get("extsrc"):
                continue
            image = TIMELINE_PNG.search(page, match.end(), match.end() + 5000)
            png   = html.unescape(image.group(1)) if image else None
            if png and png.startswith("//"):
                png = "https:" + png
            found.append((str(data["body"]["extsrc"]), png))
        return found



    def wp_member_list(page: str, names: list[str]):
        """title of the 'List of <band> (band) members' article linked in the band's article (some bands keep their timeline there), else None"""
        wanted = set()
        for name in names:
            wanted.update([utl_s.alphanum(f"List of {name} members"), utl_s.alphanum(f"List of {name} band members")])
        for match in MEMBER_LIST.finditer(page):
            title = html.unescape(urllib.parse.unquote(match.group(1) or match.group(2)))
            if utl_s.alphanum(title) in wanted:
                return title
        return None



    def wp_url(title: str) -> str:
        path = urllib.parse.quote(title.replace(" ", "_"), safe="(),:!'")
        return f"{WP_SITE}/wiki/{path}"



    async def wp_title(bot, links: list[str]):
        """title of the band's English Wikipedia article: the MusicBrainz link, else the sitelink of its Wikidata item; None if there is none"""
        title, item = MemberTimelineFunctions.wp_link_targets(links)
        if title or not item:
            return title
        response = await MemberTimelineFunctions.wp_get(bot, WIKIDATA_API, {"action": "wbgetentities", "ids": item, "props": "sitelinks", "sitefilter": "enwiki", "format": "json"})
        if response.status_code != 200:
            raise ValueError(f"Wikidata error {response.status_code}")
        entity = (response.json().get("entities") or {}).get(item) or {}
        return ((entity.get("sitelinks") or {}).get("enwiki") or {}).get("title")



    async def wp_article(bot, title: str):
        """(title after redirects, Parsoid HTML) of an article, None if it doesn't exist"""
        response = await MemberTimelineFunctions.wp_get(bot, WP_PAGE_HTML.format(urllib.parse.quote(title.replace(" ", "_"), safe="")))
        if response.status_code == 404:
            return None
        if response.status_code != 200:
            raise ValueError(f"Wikipedia error {response.status_code}")
        if "/page/" in str(response.url) and "/html" in str(response.url):
            title = urllib.parse.unquote(str(response.url).split("/page/", 1)[1].split("/html", 1)[0])
        return title, response.text



    async def wp_fetch(bot, band: dict) -> dict:
        """{'title': article title (None: no article), 'timelines': [[markup, url of Wikipedia's image or None], ...]} of the band's Wikipedia article,
        or of its 'List of … members' article if the article has none (what is saved in info_bands: read again with each command, as the drawing depends on its options and the date)"""
        title = await MemberTimelineFunctions.wp_title(bot, band["links"])
        if not title:
            return {"title": None, "timelines": []}
        article = await MemberTimelineFunctions.wp_article(bot, title)
        if article is None:
            return {"title": None, "timelines": []}
        title, page = article
        timelines   = MemberTimelineFunctions.wp_timelines(page)
        if not timelines:
            listed = MemberTimelineFunctions.wp_member_list(page, [band["name"], re.sub(r"_\(.*\)$", "", title).replace("_", " ")])
            if listed:
                await asyncio.sleep(WP_PAUSE)
                article = await MemberTimelineFunctions.wp_article(bot, listed)
                found   = MemberTimelineFunctions.wp_timelines(article[1]) if article is not None else []
                if found:
                    title, timelines = article[0], found
        return {"title": title, "timelines": [list(t) for t in timelines]}



    async def wikipedia_data(ctx, band: dict, notify: bool):
        """the band's Wikipedia timelines (see wp_fetch): the saved ones within the info max age, else fetched (with the 'wikipedia' cooldown) and saved,
        else (Wikipedia not answering, cooldown) older saved ones; None on cooldown without saved ones, raises on an error without saved ones"""
        saved = band.get("saved") or {}
        old   = saved.get("wikipedia")
        if old is not None and MemberTimelineFunctions.fresh(saved.get("wikipedia_updated", 0)):
            return old
        if not await utl_d.cooldown_check(ctx, "wikipedia", notify=notify and old is None):
            return old
        try:
            data = await MemberTimelineFunctions.wp_fetch(ctx.bot, band)
        except Exception as e:
            if old is not None:
                utl_s.debug(f"Error while fetching the Wikipedia timeline of {band['name']}, using the saved one: {e}")
                return old
            raise
        await asyncio.to_thread(utl_mi.save_band, band["mbid"], wikipedia=data)
        return data



    def wikipedia_timeline(band: dict, options: dict, data: dict):
        """the first of the Wikipedia timelines (see wp_fetch) that can be read
        sets band['wikipedia'] = {'url', 'timelines' (number found), 'png' (Wikipedia's image of one that couldn't be read)} if there is an article"""
        if not data.get("title"):
            return None
        title, timelines  = data["title"], data.get("timelines") or []
        url               = MemberTimelineFunctions.wp_url(title)
        band["wikipedia"] = {"url": url, "timelines": len(timelines), "png": None}
        today = datetime.datetime.now(datetime.timezone.utc).date()
        span  = band["page"].get("life-span") or {}
        ended = MemberTimelineFunctions.mb_date(span.get("end"), "end") if span.get("ended") else None # (an end without date doesn't count: Slayer has one, despite the reunion of 2024)
        for markup, png in timelines:
            try:
                timeline = utl_et.timeline(markup, band["name"], url.split("://", 1)[1], today, options["live"], options["eps"], ended)
            except Exception as e:
                utl_s.debug(f"Error while reading a Wikipedia timeline ({title}): {e}")
                timeline = None
            if timeline is not None:
                return timeline
            band["wikipedia"]["png"] = band["wikipedia"]["png"] or png
        return None



    async def add_mb_releases(ctx, band: dict, timeline: Timeline, eps: bool) -> None:
        """release lines from MusicBrainz where the Wikipedia timeline has none (of that kind)"""
        kinds   = set(r.kind for r in timeline.releases)
        missing = [kind for kind in (["album", "ep"] if eps else ["album"]) if kind not in kinds]
        if not missing:
            return
        try:
            if band.get("groups") is None:
                band["groups"] = await MemberTimelineFunctions.mb_release_groups(ctx.bot, band["mbid"], band.get("saved"))
        except Exception as e:
            utl_s.debug(f"Error while fetching releases from MusicBrainz: {e}")
            timeline.notes.append(NO_RELEASES_NOTE.format(' and '.join({"album": "album", "ep": "EP"}[kind] for kind in missing)))
            return
        added = [r for r in MemberTimelineFunctions.mb_releases(band["groups"], band["mbid"], eps) if r.kind in missing and timeline.start <= r.date <= timeline.end]
        if added:
            timeline.releases = sorted(timeline.releases + added, key=lambda r: r.date)
            names             = [name for kind, name in [("album", "Album"), ("ep", "EP")] if any(r.kind == kind for r in added)]
            timeline.notes.append(f"{' and '.join(names)} lines from MusicBrainz")



    def ma_year_date(year: int, position: str) -> datetime.date:
        """MA's years only: 'start' 1 January, 'end' 31 December, 'middle' 1 July (release lines, like MusicBrainz's year-only dates)"""
        return {"start": datetime.date(year, 1, 1), "middle": datetime.date(year, 7, 1)}.get(position, datetime.date(year, 12, 31))



    def ma_timeline(saved: dict, today: datetime.date, live: bool, eps: bool):
        """timeline of a saved MA band (see utl_metallum.saved_band: the complete lineup of a scraped page, its releases), None without members with years
        members: one row per person (by MA artist ID, else name: also over the sections current/past/live), years from 1 January to 31 December, 'present' until today;
        album lines from the full-lengths (and EPs), drawn mid-year"""
        people = {}
        for member in (saved.get("lineup") or {}).get("members", []):
            key   = member.get("id") or member.get("name")
            entry = people.setdefault(key, {"name": member.get("name") or "?", "stints": []})
            for stint in member.get("stints", []):
                if stint.get("live") and not live:
                    continue
                roles = sort_roles([role for role in (normalise_role(r) for r in stint.get("roles", [])) if role])
                for start, end in stint.get("years", []):
                    if not start:
                        continue
                    entry["stints"].append((start, end, roles, bool(stint.get("live"))))
        people = {key: entry for key, entry in people.items() if entry["stints"]}
        if not people:
            return None

        status   = str(saved.get("status") or "").lower()
        ongoing  = any(end is None for entry in people.values() for _, end, _, _ in entry["stints"])
        active   = ongoing or status in ["active", "on hold"]
        kinds    = {"full-length": "album", "ep": "ep"} if eps else {"full-length": "album"}
        releases = [Release(MemberTimelineFunctions.ma_year_date(r["year"], "middle"), str(r.get("name") or ""), kinds[r.get("type")])
                    for r in saved.get("releases") or [] if r.get("type") in kinds and r.get("year")]
        years    = [y for entry in people.values() for start, end, _, _ in entry["stints"] for y in [start, end] if y]
        band_end = today if active else min(today, MemberTimelineFunctions.ma_year_date(max(years + [r.date.year for r in releases]), "end"))
        starts   = [MemberTimelineFunctions.ma_year_date(start, "start") for entry in people.values() for start, _, _, _ in entry["stints"]] + [r.date for r in releases]
        band_start = min(starts)

        members = []
        for entry in people.values():
            stints = []
            for start, end, roles, is_live in sorted(entry["stints"]):
                first = min(max(MemberTimelineFunctions.ma_year_date(start, "start"), band_start), band_end)
                last  = band_end if end is None else min(max(MemberTimelineFunctions.ma_year_date(end, "end"), first), band_end)
                stints.append(Stint(first, last, roles, is_live))
            members.append(Member(entry["name"], stints))
        link = saved.get("link") or utl_ma.band_link(saved.get("name", ""), saved.get("ma_id"))
        return Timeline(band=str(saved.get("name") or "?"), source="Metal Archives", source_url=link.split("://", 1)[-1], start=band_start, end=band_end,
                        active=active, members=members, releases=[r for r in releases if band_start <= r.date <= band_end])



    def ma_band_id(band: dict):
        """MA band ID of a band: the link on its MusicBrainz page, else the MA band matched to the artist of that name (see utl_metallum.match_artists)"""
        for url in band.get("links", []):
            ma_id = utl_ma.ma_id_of_link(url)
            if ma_id is not None:
                return ma_id
        try:
            found = utl_m.fm_connection().execute("SELECT ma_id FROM info_artists WHERE artist_key = ? AND ma_id IS NOT NULL LIMIT 1", (utl_m.artist_key(band.get("name", "")),)).fetchone()
        except Exception:
            found = None
        return int(found[0]) if found else None



    async def ma_scrape(ctx, ma_id: int, saved) -> dict:
        """the band page scraped and saved (with the complete lineup), returns the saved band again, None if it couldn't be fetched
        (host setting 'metallum scraping' off, cooldown, blocked by the site, error)"""
        if not ctx.bot.webinfo_import.get("ma") or not await utl_d.cooldown_check(ctx, "metallum", notify=False):
            return None
        link = (saved or {}).get("link") or utl_ma.band_link((saved or {}).get("name") or "band", ma_id)
        try:
            response = await utl_web.get(requests.session(), link, BROWSER_HEADERS)
            if utl_web.is_blocked(response) or response.status_code != 200:
                return None
            band = {"link": link, "name": (saved or {}).get("name", ""), "akas": [a.strip() for a in str((saved or {}).get("aka") or "").split(";") if a.strip()]}
            info = utl_mp.ma_parse_band_page(response.text, band)
            if str(info.get("id")) != str(ma_id):
                info["id"] = str(ma_id) # (the page has its own ID; the link is the band's)
            await asyncio.to_thread(utl_ma.save_scraped, info, band, None, None) # (releases and similar artists: the saved ones stay)
        except Exception as e:
            utl_s.debug(f"Error while fetching the Metal Archives page of band {ma_id}: {e}")
            return None
        return await asyncio.to_thread(utl_ma.saved_band, ma_id)



    async def metallum_timeline(ctx, band: dict, options: dict):
        """Metal Archives lineup of the band (found by the link on its MusicBrainz page): the saved complete lineup (saved by -ma or here), scraped if there is none
        or it's older than 'music info days' and the site answers (then the older one is used); None without MA band, lineup or members with years
        sets band['metallum'] = {'ma_id', 'link'} if the band has an MA page"""
        if not utl_ma.data_enabled():
            return None
        ma_id = await asyncio.to_thread(MemberTimelineFunctions.ma_band_id, band)
        if ma_id is None:
            return None
        saved = await asyncio.to_thread(utl_ma.saved_band, ma_id)
        band["metallum"] = {"ma_id": ma_id, "link": (saved or {}).get("link") or utl_ma.band_link((saved or {}).get("name") or band.get("name", ""), ma_id)}
        has_lineup = bool(saved and saved.get("lineup"))
        if not has_lineup or not MemberTimelineFunctions.fresh(utl_s.force_integer(saved.get("lineup_updated"))):
            scraped = await MemberTimelineFunctions.ma_scrape(ctx, ma_id, saved)
            if scraped is not None and scraped.get("lineup"):
                saved = scraped
                band["metallum"]["link"] = saved.get("link") or band["metallum"]["link"]
        if not saved or not saved.get("lineup"):
            return None
        today    = datetime.datetime.now(datetime.timezone.utc).date()
        timeline = MemberTimelineFunctions.ma_timeline(saved, today, options["live"], options["eps"])
        if timeline is not None and not MemberTimelineFunctions.fresh(utl_s.force_integer(saved.get("lineup_updated"))):
            timeline.notes.append(f"Line-up saved {datetime.datetime.fromtimestamp(utl_s.force_integer(saved.get('lineup_updated')), datetime.timezone.utc):%Y-%m-%d} (Metal Archives didn't answer)")
        return timeline



    #########################################################################################################
    ##                                             command                                                 ##
    #########################################################################################################


    async def member_timeline(ctx, args: str) -> None:
        options = MemberTimelineFunctions.parse_args(args)
        if options["source"] == "?":
            await ctx.send(f"Unknown source. Use `--source wp`, `--source ma` or `--source mb` (Wikipedia, Metal Archives, MusicBrainz). {utl_g.emoji('hmm')}")
            return

        search = options["search"]
        if not search:
            async with ctx.typing():
                search = await utl_web.now_playing_search(ctx, False)
        if not search:
            await ctx.send(f"Need a band name to look up. {utl_g.emoji('load')}")
            return
        if not await utl_d.cooldown_check(ctx, "musicbrainz"):
            return

        async with ctx.typing():
            try:
                # the name as a phrase (letters only would miss e.g. "Dawn Ray’d"), else the words in any field
                phrase = ' '.join(search.replace("\\", " ").replace('"', " ").split())
                rjson  = await utl_mi.musicbrainz_get(ctx.bot, "artist", {"query": f'artist:"{phrase}" OR alias:"{phrase}"', "limit": SEARCH_LIMIT}, retry=True) if phrase else {}
                words  = utl_mi.musicbrainz_query_text(search)
                if not rjson.get("artists") and words:
                    await asyncio.sleep(MB_PAUSE)
                    rjson = await utl_mi.musicbrainz_get(ctx.bot, "artist", {"query": words, "limit": SEARCH_LIMIT}, retry=True)
                choices = MemberTimelineFunctions.mb_choices(rjson.get("artists", []), search)
                offline = ""
            except Exception as e:
                # search not answered: the saved bands of this name instead
                choices = await asyncio.to_thread(utl_mi.saved_bands_named, search)
                offline = "MusicBrainz search isn't answering, showing saved bands only."
                if not choices:
                    await ctx.send(f"Error while searching on MusicBrainz: {e}")
                    return
            if not choices:
                await ctx.send(f"Could not find a band with such a name ({utl_t.clean_text(search)}) on MusicBrainz. {utl_g.emoji('shy')}")
                return
            artist, listed, message = MemberTimelineFunctions.mb_pick(choices, search, options["specification"])
            if artist is None:
                await MemberTimelineFunctions.send_bandlist(ctx, listed, search, ' '.join(x for x in [offline, message] if x))
                return

            mbid  = artist["id"]
            link  = f"{MB_SITE}/artist/{mbid}"
            saved = await asyncio.to_thread(utl_mi.saved_band, mbid)
            try:
                page = await MemberTimelineFunctions.mb_page(ctx.bot, mbid, saved)
            except Exception as e:
                await ctx.send(f"Error while fetching the band from MusicBrainz: {e}")
                return
            band = {"mbid": mbid, "name": page.get("name", artist.get("name", "")), "page": page, "groups": None, "saved": saved,
                    "links": [str((r.get("url") or {}).get("resource", "")) for r in page.get("relations", []) if r.get("target-type") == "url"]}
            name = utl_t.clean_text(band["name"])

            # Wikipedia, else Metal Archives, else MusicBrainz
            timeline = None
            if options["source"] in [None, "wp"]:
                try:
                    data = await MemberTimelineFunctions.wikipedia_data(ctx, band, notify=options["source"] == "wp")
                except Exception as e:
                    utl_s.debug(f"Error while fetching the Wikipedia timeline of {band['name']}: {e}")
                    if options["source"] == "wp":
                        await ctx.send(f"Error while fetching the timeline from Wikipedia: {e}")
                        return
                    data = None
                if data is not None:
                    timeline = MemberTimelineFunctions.wikipedia_timeline(band, options, data)
                elif options["source"] == "wp":
                    return # (cooldown: the message is sent)
            if timeline is None and options["source"] in [None, "ma"]:
                try:
                    timeline = await MemberTimelineFunctions.metallum_timeline(ctx, band, options)
                except Exception as e:
                    utl_s.debug(f"Error with the Metal Archives timeline of {band['name']}: {e}")
                if timeline is None and options["source"] == "ma":
                    metallum = band.get("metallum")
                    if not utl_ma.data_enabled():
                        await ctx.send(f"Metal Archives data is switched off on this bot. {utl_g.emoji('shy')}")
                    elif metallum is None:
                        await ctx.send(f"Found no Metal Archives page of **{name}** (looked up through its MusicBrainz page). {utl_g.emoji('shy')}\n<{link}>")
                    else:
                        await ctx.send(f"No Metal Archives line-up of **{name}** is saved, and the site didn't answer (or members have no years). {utl_g.emoji('shy')}\n<{metallum['link']}>")
                    return

            wikipedia = band.get("wikipedia") or {}
            if timeline is not None:
                link = band["metallum"]["link"] if timeline.source == "Metal Archives" else wikipedia.get("url", link)
                await MemberTimelineFunctions.add_mb_releases(ctx, band, timeline, options["eps"])
            elif options["source"] == "wp":
                if wikipedia.get("png"):
                    await utl_d.safe_reply(ctx, f"Couldn't read the timeline of **{name}** on Wikipedia, here is Wikipedia's own image. {utl_g.emoji('shy')}\n"
                                                f"Source: <{wikipedia['url']}>\n{wikipedia['png']}")
                elif wikipedia.get("timelines"):
                    await ctx.send(f"Couldn't read the timeline in the Wikipedia article on **{name}**. {utl_g.emoji('shy')}\n<{wikipedia['url']}>")
                elif wikipedia:
                    await ctx.send(f"The Wikipedia article on **{name}** has no member timeline. {utl_g.emoji('shy')}\n<{wikipedia['url']}>")
                else:
                    await ctx.send(f"Found no Wikipedia article on **{name}** (looked up through its MusicBrainz page). {utl_g.emoji('shy')}\n<{link}>")
                return
            else:
                no_releases = False
                try:
                    if band["groups"] is None:
                        band["groups"] = await MemberTimelineFunctions.mb_release_groups(ctx.bot, mbid, saved)
                except Exception as e:
                    utl_s.debug(f"Error while fetching the releases of {band['name']} from MusicBrainz: {e}")
                    band["groups"], no_releases = [], True # (the timeline without album lines)
                timeline = MemberTimelineFunctions.mb_timeline(page, band["groups"], datetime.datetime.now(datetime.timezone.utc).date(), options["live"], options["eps"])
                if no_releases:
                    timeline.notes.append(NO_RELEASES_NOTE.format("album and EP" if options["eps"] else "album"))

            if not timeline.members:
                musicians = [r for r in page.get("relations", []) if r.get("direction") == "backward" and r.get("type") in MB_MEMBER_TYPES]
                if page.get("type") == "Person":
                    await ctx.send(f"**{name}** is a person on MusicBrainz, not a band. {utl_g.emoji('think')}\n<{link}>")
                elif wikipedia.get("png"):
                    # last resort: Wikipedia's own image of a timeline the bot couldn't read
                    await utl_d.safe_reply(ctx, f"Couldn't read the Wikipedia timeline of **{name}**, and MusicBrainz has no members. Here is Wikipedia's own image:\n"
                                                f"Source: <{wikipedia['url']}>\n{wikipedia['png']}")
                elif musicians and not options["live"]:
                    # (with members there would be a timeline: these are all live musicians)
                    await ctx.send(f"MusicBrainz only lists live musicians of **{name}**, use `--live` to see them. {utl_g.emoji('shy')}\n<{link}>")
                else:
                    await ctx.send(f"MusicBrainz has no members of **{name}** yet. {utl_g.emoji('disappointed')}\nThey can be added there: <{link}>")
                return

            try:
                picture = await asyncio.to_thread(utl_ti.render, timeline)
            except Exception as e:
                utl_s.debug(f"Error while rendering member timeline: {e}")
                await utl_d.safe_reply(ctx, f"Error while creating the timeline image: {e}")
                return

        filename = f"member_timeline_{utl_s.alphanum(band['name'])[:40] or 'band'}.png"
        await utl_d.safe_reply(ctx, f"Source: <{link}>", file=discord.File(io.BytesIO(picture), filename=filename))

import asyncio
import discord
import io
import itertools
import math
import re

from cogs.music.charts.utl_chart_layouts       import ChartLayoutUtils  as utl_cl
from cogs.music.charts.utl_chart_layouts       import DEFAULT_LAYOUT, LAYOUTS, MAX_COLUMNS, MAX_ENTRIES
from cogs.music.charts.utl_charts              import ChartUtils        as utl_ch
from cogs.music.charts.utl_charts              import FILLER_WORDS, MAX_SIZE, USER_ERROR
from cogs.music.core.utl_music                 import MusicUtils        as utl_m
from cogs.music.core.utl_scrobbles             import MIN_VALID_TIME
from cogs.music.core.utl_scrobbles             import ScrobbleUtils     as utl_sc
from cogs.music.maintenance.utl_image_requests import ImageRequestUtils as utl_ir
from cogs.utils.utl_discord                    import DiscordUtils      as utl_d
from cogs.utils.utl_simple                     import SimpleUtils       as utl_s
from cogs.utils.utl_time                       import TimeUtils         as utl_tm
from cogs.utils.utl_time                       import DAY

# IMAGE CHARTS (collage of album covers / artist images) OF A USER OR SERVER, from the last.fm API or the local scrobble database

DEFAULT_SIZE     = (3, 3)
DEFAULT_TOP      = 10       # of the layouts without size
SKIP_EXTRA       = (2, 10)  # with 'skip': candidates fetched = top * factor + extra, to fill the places of skipped entries
API_PAGES_MAX    = 6        # 50 entries per page
API_PERIODS      = [(6, 8, "7day"), (28, 33, "1month"), (85, 95, "3month"), (175, 185, "6month"), (360, 370, "12month")] # (min days, max days, last.fm period)
RELEASED         = re.compile(r"(?<!\w)(?:r|released?(?:\s*(?:years?|in(?:\s+the)?))?)[\s:=]*([0-9]+s?(?:\s*[-–]\s*[0-9]+s?)?)(?!\w)", re.IGNORECASE) # `r2025`, `release: 2015-2017`, `released in the 90s`
# release year of an info_releases row: Metal Archives first (matched by band), then MusicBrainz, but its singles, live albums, reissues etc. only after RYM
# (they often only share the name with the album)
RELEASE_YEAR     = "COALESCE(NULLIF(ma_year, 0), CASE WHEN mb_release_type = 'album' THEN NULLIF(mb_year, 0) END, NULLIF(rym_year, 0), NULLIF(mb_year, 0))"



class ChartFunctions():

    #########################################################################################################
    ##                                            arguments                                                ##
    #########################################################################################################


    def parse_args(text: str, charttype: str = "albums") -> dict:
        """size `3x3` or `top 16`, layout (`sidebar` etc.) or `export`, time (`day` ... `alltime`, `time: 2023`), scope (`server` or mention), `font: 120`, source `local`/`api`,
        `num` (show the play counts), `skip` (leave out entries without image), `r2025`/`release: 2015-2017`/`r90s` (albums released in these years),
        `new`/`discoveries` (frame the entries first played in the timeframe, darken the others), `newonly`/`discoveriesonly` (leave the others out)
        "error": message for the user if arguments are unknown or don't fit together, then the others may be incomplete"""
        now      = utl_s.utcnow()
        released = RELEASED.search(text)
        args     = {"released": None} # (first, last year)
        if len(RELEASED.findall(text)) > 1:
            args["error"] = "There can only be one release year or range, e.g. `r2015-2017`."
        elif released:
            try:
                args["released"] = utl_tm.release_years(released.group(1))
            except ValueError as e:
                args["error"] = str(e)
        text = re.sub(r"\b(top|font)\s+(?=\d{1,3}\b)", r"\1:", RELEASED.sub(" ", text), flags=re.IGNORECASE) # (`top 16` is `top: 16`)
        only = False
        for raw in utl_ch.split_args(text):
            arg     = utl_s.alphanum(raw)
            user_id = utl_s.user_id(raw)
            size    = utl_ch.parse_size(arg)
            if not arg or arg in FILLER_WORDS or arg in [charttype, charttype[:-1]]:
                continue
            if arg in ["album", "albums", "artist", "artists"]:
                args.setdefault("error", "The command `chart` is for albums, `top` for artists.")
                continue
            if user_id is not None:
                utl_ch.add_once(args, "scope", user_id, "user (or `server`)")
            elif size is not None:
                utl_ch.add_once(args, "size", size, "size")
            elif arg in LAYOUTS:
                utl_ch.add_once(args, "layout", LAYOUTS[arg], "layout or `export`")
            elif re.match("top(?![a-z])", raw, re.IGNORECASE): # (`top:16`, but not `topster`)
                top = utl_s.bounded_integer(arg[3:], 1, MAX_SIZE * MAX_SIZE)
                if top is None:
                    args.setdefault("error", "`top` needs a number, e.g. `top 16`.")
                utl_ch.add_once(args, "top", top, "number of entries")
            elif arg in ["server", "guild"]:
                utl_ch.add_once(args, "scope", "server", "user (or `server`)")
            elif arg.startswith(("scope", "user")):
                found = {}
                utl_ch.parse_scope(arg, found)
                if not found:
                    args.setdefault("error", USER_ERROR)
                utl_ch.add_once(args, "scope", found.get("scope"), "user (or `server`)")
            elif utl_ch.is_time(raw):
                utl_ch.add_time(args, raw, now)
            elif arg.startswith("font"):
                value = utl_s.force_integer(arg.removeprefix("fontfactor").removeprefix("fontsize").removeprefix("font"))
                if value <= 0:
                    args.setdefault("error", "`font` needs a size in percent, e.g. `font: 150`.")
                utl_ch.add_once(args, "fontfactor", min(value, 500), "font size")
            elif arg.removeprefix("source") in ["loc", "local", "db", "database"]:
                utl_ch.add_once(args, "source", "local", "source (`local` or `api`)")
            elif arg.removeprefix("source") in ["lastfm", "lfm", "api"]:
                utl_ch.add_once(args, "source", "api", "source (`local` or `api`)")
            elif arg in ["num", "numbered"]:
                args["numbered"] = True
            elif arg == "skip":
                args["skip"] = True
            elif arg in ["new", "discoveries"]:
                args.setdefault("discoveries", "highlight")
            elif arg in ["newonly", "discoveriesonly"]:
                args["discoveries"] = "only"
            elif arg == "only": # (of `new only`)
                only = True
            else:
                args.setdefault("error", utl_ch.unknown_argument(raw))

        args.setdefault("numbered", False)
        args.setdefault("skip", False)
        args.setdefault("discoveries", None)
        args.setdefault("layout", DEFAULT_LAYOUT)
        args.setdefault("timecut", 0 if args["released"] else now - 7*DAY)
        args.setdefault("timeend", now + 1)
        args.setdefault("timedisplay", "")
        args.setdefault("scope", "user")
        args.setdefault("fontfactor", 100)
        if only:
            if args["discoveries"] is None:
                args.setdefault("error", "`only` needs `new`: `new only` shows only the entries first played in the timeframe.")
            args["discoveries"] = "only"
        try:
            args["top"], args["size"] = ChartFunctions.places(args["layout"], args.get("size"), args.get("top"))
        except ValueError as e:
            args.setdefault("error", str(e))
        utl_cl.check_export(args)
        ChartFunctions.check_times(args, now)
        # the last.fm API only knows fixed periods up to now (no specific years, no single days or fortnights), no release years and no first plays
        if args["released"] or args["discoveries"] or args["scope"] == "server" or args["timedisplay"] or ChartFunctions.api_period(args) is None:
            if args.get("source") == "api":
                args.setdefault("error", "`api` only works for charts of one user and `week`, `month`, `quarter`, `half`, `year` or `alltime`, without release years and `new`. Leave it out to use the bot's database.")
            args["source"] = "local"
        args.setdefault("source", "api")
        return args



    def places(layout: str, size, top) -> tuple:
        """(number of entries, (columns, rows) or None for layouts without) for the size and top arguments (None if not given), raises ValueError with a message for the user"""
        if size:
            utl_cl.check_size(layout, size, " Use e.g. `top 20` instead.")
        if size and top:
            raise ValueError("Use either a size like `5x5` or a number like `top 16`, not both.")
        if layout in MAX_ENTRIES:
            most = MAX_ENTRIES[layout]
            if top and top > most:
                raise ValueError(f"The layout `{layout}` has at most {most} entries.")
            return top or DEFAULT_TOP, None
        most = MAX_COLUMNS[layout]
        if top:
            width = min(utl_ch.grid_size(top)[0], most)
            size  = width, math.ceil(top / width)
            if size[1] > MAX_SIZE:
                raise ValueError(f"The layout `{layout}` has at most {most * MAX_SIZE} entries.")
        size = size or DEFAULT_SIZE
        return top or size[0] * size[1], size



    def check_times(args: dict, now: int) -> None:
        """errors for discoveries without timeframe and albums released after it"""
        if args["discoveries"] and args["timecut"] < MIN_VALID_TIME:
            args.setdefault("error", "To find new discoveries the chart needs a timeframe, e.g. `month` or `2025` (all time everything is a discovery).")
        if args["released"] and args["released"][0] > utl_tm.year_of(min(args["timeend"] - 1, now)):
            args.setdefault("error", f"Albums released in {args['released'][0]} or later can't have been played in this timeframe yet.")



    #########################################################################################################
    ##                                             images                                                  ##
    #########################################################################################################


    def shown_names(artist: str, album: str) -> list[str]:
        """[artist, album] or [artist] without additions like ' - Topic' and '(Deluxe Edition)'"""
        return [utl_m.addendum_filter(artist, "artist").strip()] + ([utl_m.addendum_filter(album, "album").strip()] if album else [])



    async def entry_item(ctx, entry: tuple, args: dict, charttype: str, lfm_names: list[str], from_api: bool, limit: asyncio.Semaphore, own: dict):
        """(caption, image links, corner label, new, spoiler) of one chart entry (artist, album or '', plays, last.fm image, new)
        new: whether it is a discovery, None if discoveries aren't highlighted
        own: images the user requested, they come first (see utl_ir.own_images)
        limit: how many lookups run at the same time (the last.fm and spotify lookups of a chart run in parallel)"""
        artist, album, plays, lfm_image, new = entry
        async with limit:
            caption  = "\n".join(ChartFunctions.shown_names(artist, album))
            numbered = args["numbered"] and plays > 0
            label    = str(plays) if numbered and args["layout"] in MAX_COLUMNS else ""
            if charttype == "artists":
                image = utl_ir.own_image(own, artist) or await utl_ch.artist_image(artist)
                album = "" # (the album whose cover stands in for a missing artist image: its NSFW mark counts)
                if not image:
                    album = await asyncio.to_thread(ChartFunctions.top_album_of_artist, lfm_names, artist)
                    image = utl_ir.own_image(own, artist, album) or await utl_ch.album_image(ctx, artist, album) if album else ""
            else:
                # with 'skip' and last.fm data: no extra last.fm request if the top albums list already had no cover
                image = utl_ir.own_image(own, artist, album) or await utl_ch.album_image(ctx, artist, album, lfm_image, lookup=not (args["skip"] and from_api))
            if args["layout"] == "list" or (numbered and args["layout"] == "pyramid"): # (there the corner shows the place)
                caption += f"\n{plays} play{'' if plays == 1 else 's'}"
            links, spoiler = await asyncio.to_thread(utl_ch.image_links, ctx.guild, artist, album, image)
            return caption, links, label, new, spoiler



    #########################################################################################################
    ##                                              data                                                   ##
    #########################################################################################################


    def candidate_count(args: dict) -> int:
        """number of entries to fetch: more with 'skip', to fill the places of entries without image"""
        if not args["skip"]:
            return args["top"]
        factor, extra = SKIP_EXTRA
        return args["top"] * factor + extra



    def local_top(lfm_names: list[str], args: dict, charttype: str) -> list[tuple]:
        """(artist, album or '', plays, new) of the top artists/albums in the timeframe, most common spellings
        with `released`: only albums of these release years, with `discoveries`: the ones played before are left out or have new = False, the others True (None without highlighting)"""
        keys  = "artist_key" if charttype == "artists" else "artist_key, album_key"
        conFm = utl_m.fm_connection()
        curFm = conFm.cursor()
        placeholders = ','.join('?' for _ in lfm_names)
        empty_album  = "" if charttype == "artists" else " AND album_key != ''"
        wanted = ChartFunctions.candidate_count(args)
        rows   = curFm.execute(f"SELECT {keys}, COUNT(*) FROM scrobbles WHERE lfm_name IN ({placeholders}) AND utc_time >= ? AND utc_time < ? AND artist_key != ''{empty_album} GROUP BY {keys} ORDER BY COUNT(*) DESC LIMIT ?",
                               list(lfm_names) + [args["timecut"], args["timeend"], -1 if args["released"] or args["discoveries"] == "only" else wanted]) # (-1: no limit)
        if args["released"]: # (not as part of the query above: for a whole server sqlite then takes much longer)
            releases = set(conFm.execute(f"SELECT artist_key, album_key FROM info_releases WHERE {RELEASE_YEAR} BETWEEN ? AND ?", args["released"]))
            rows     = (row for row in rows if row[:2] in releases)
        known = lambda row: ChartFunctions.played_before(conFm, lfm_names, args["timecut"], *row[:-1])
        if args["discoveries"] == "only":
            rows = (row for row in rows if not known(row))
        rows = list(itertools.islice(rows, wanted))
        # spellings: the most scrobbled ones of these users (as in the other lists)
        artists = utl_m.artist_spellings([row[0] for row in rows], lfm_names)
        result  = []
        for row in rows:
            album = ChartFunctions.album_spelling(curFm, lfm_names, row[0], row[1]) if charttype == "albums" else ""
            new   = not known(row) if args["discoveries"] == "highlight" else None
            result.append((artists.get(row[0], str(row[0])), album, utl_s.force_integer(row[-1]), new))
        return result



    def played_before(con, lfm_names: list[str], start: int, artist_key: str, album_key: str = None) -> bool:
        """whether one of these users has played the artist or album before this time (scrobbles without a valid date don't count)"""
        placeholders = ','.join('?' for _ in lfm_names)
        album        = "" if album_key is None else " AND album_key = ?"
        return con.execute(f"SELECT 1 FROM scrobbles WHERE lfm_name IN ({placeholders}) AND artist_key = ?{album} AND utc_time >= ? AND utc_time < ? LIMIT 1",
                           [*lfm_names, artist_key] + ([] if album_key is None else [album_key]) + [MIN_VALID_TIME, start]).fetchone() is not None



    def album_spelling(cur, lfm_names: list[str], artist_key: str, album_key: str) -> str:
        """most scrobbled spelling of an album among these users"""
        placeholders = ','.join('?' for _ in lfm_names)
        found = cur.execute(f"SELECT album_full FROM scrobbles WHERE artist_key = ? AND album_key = ? AND lfm_name IN ({placeholders}) GROUP BY album_full ORDER BY COUNT(*) DESC, album_full LIMIT 1",
                            [artist_key, album_key] + list(lfm_names)).fetchone()
        return str(found[0] or album_key) if found else str(album_key)



    def top_album_of_artist(lfm_names: list[str], artist: str) -> str:
        conFm = utl_m.fm_connection()
        curFm = conFm.cursor()
        placeholders = ','.join('?' for _ in lfm_names)
        artist_key   = utl_m.artist_key(artist)
        found = curFm.execute(f"SELECT album_key, COUNT(*) FROM scrobbles WHERE artist_key = ? AND lfm_name IN ({placeholders}) AND album_key != '' GROUP BY album_key ORDER BY COUNT(*) DESC, album_key LIMIT 1",
                              [artist_key] + list(lfm_names)).fetchone()
        return ChartFunctions.album_spelling(curFm, lfm_names, artist_key, found[0]) if found else "" # (not album_full of the GROUP BY: any spelling of the album)



    def api_period(args: dict):
        """last.fm period matching the timeframe, None if last.fm has none (e.g. day, fortnight): then the local database is used"""
        if args["timecut"] < MIN_VALID_TIME:
            return "overall"
        days = (utl_s.utcnow() - args["timecut"]) / DAY
        return next((p for min_days, max_days, p in API_PERIODS if min_days <= days <= max_days), None)



    async def api_top(ctx, lfm_name: str, args: dict, charttype: str) -> list[tuple]:
        """(artist, album or '', plays, last.fm image) of the user's top artists/albums from last.fm, raises ValueError if the API fails"""
        period = ChartFunctions.api_period(args)
        if period is None:
            raise ValueError("no last.fm period for this timeframe")
        method = 'user.getTopArtists' if charttype == "artists" else 'user.getTopAlbums'
        wanted = ChartFunctions.candidate_count(args)
        result, seen = [], set()
        for page in range(1, API_PAGES_MAX + 1):
            rjson   = await utl_m.lfm_get(ctx, {'method': method, 'user': lfm_name, 'period': period, 'limit': "50", 'page': str(page)}, page == 1, notify=False)
            entries = utl_m.as_list(rjson['topartists']['artist'] if charttype == "artists" else rjson['topalbums']['album'])
            for entry in entries:
                plays = utl_s.force_integer(entry.get('playcount'))
                if charttype == "artists":
                    item = (str(entry['name']), "", plays, "")
                else:
                    image = entry['image'][-1]['#text'] if entry.get('image') else ""
                    item  = (str(entry['artist']['name']), str(entry['name']), plays, str(image or ""))
                if item[:2] not in seen:
                    seen.add(item[:2])
                    result.append(item)
            joined = await asyncio.to_thread(ChartFunctions.join_aliases, result)
            if len(joined) >= wanted or len(entries) < 50:
                break
        return joined[:wanted]



    def join_aliases(entries: list[tuple]) -> list[tuple]:
        """last.fm knows no aliases: entries (artist, album or '', plays, image) of aliases joined under the name with more plays, sorted by plays
        (other spellings and editions stay apart as on last.fm)"""
        aliases       = utl_sc.artist_alias_dict()
        album_aliases = utl_m.album_alias_dict(aliases)
        joined, found = [], {} # (found: official keys and edition -> [(index in joined, own keys of the names in this entry)])
        for artist, album, plays, image in entries:
            own_artist, own_album = own = (utl_m.compact_name(artist, "artist"), utl_m.album_key(album))
            artist_key = aliases.get(own_artist, own_artist)
            same       = found.setdefault((artist_key, album_aliases.get((artist_key, own_album), own_album), utl_m.album_extra(album)), [])
            i, names   = next(((i, names) for i, names in same if own not in names), (None, None))
            if i is None:
                same.append((len(joined), {own}))
                joined.append((artist, album, plays, image))
            else:
                names.add(own)
                joined[i] = (*joined[i][:2], joined[i][2] + plays, joined[i][3] or image)
        return sorted(joined, key=lambda entry: -entry[2])



    #########################################################################################################
    ##                                             command                                                 ##
    #########################################################################################################


    def title(args: dict, name: str, charttype: str, count: int, released: str, from_api: bool) -> str:
        """text of the reply, e.g. `Name's top 9 album chart from 2025 [from local database]`"""
        if args["timedisplay"]:
            timestring = f"`{args['timedisplay']}`"
        else:
            timestring = "`all time`" if args["timecut"] < MIN_VALID_TIME else f"<t:{args['timecut']}:R> **up to now**"
        source   = "`[from last.fm api]`" if from_api else "`[from local database]`"
        kind     = "artist" if charttype == "artists" else "album"
        releases = f" of {released} releases" if released else ""
        newly    = "newly discovered " if args["discoveries"] == "only" else ""
        return f"**{discord.utils.escape_markdown(name)}'s top {count} {newly}{kind} chart{releases} from** {timestring} {source}"



    async def chart(ctx, text: str, charttype: str) -> None:
        """charttype 'albums' or 'artists'"""
        args = ChartFunctions.parse_args(text, charttype)
        if "error" in args:
            await ctx.send(args["error"])
            return
        if args["released"] and charttype == "artists":
            await ctx.send(f"The release year only works for album charts, see `{ctx.bot.prfx}chart`.")
            return
        released = "-".join(str(year) for year in dict.fromkeys(args["released"] or [])) # ('2025' or '2015-2017')
        async with ctx.typing():
            try:
                lfm_names, name = utl_ch.resolve_scope(ctx, args)
            except ValueError as e:
                await ctx.send(str(e))
                return

            entries, from_api = None, False
            if args["source"] == "api":
                try:
                    entries  = [(*entry, None) for entry in await ChartFunctions.api_top(ctx, lfm_names[0], args, charttype)]
                    from_api = True
                except Exception as e:
                    utl_s.debug(f"last.fm API error while fetching chart data, using database instead: {e}")
            if entries is None:
                # the scrobble database is only kept up to date with the host setting 'scrobbling' on
                if not ctx.bot.webinfo_import.get("lfm"):
                    reason = "the last.fm API couldn't be reached" if args["source"] == "api" else "this chart (server scope, specific year, release year, discoveries, day/fortnight or `local`) needs the scrobble database"
                    await utl_d.safe_reply(ctx, f"Error: {reason}, but scrobbling is disabled on this bot.")
                    return
                rows    = await asyncio.to_thread(ChartFunctions.local_top, lfm_names, args, charttype)
                entries = [(artist, album, plays, "", new) for artist, album, plays, new in rows]
            if not entries:
                missing = "new discoveries" if args["discoveries"] == "only" else "scrobbles"
                await utl_d.safe_reply(ctx, f"No {missing} of albums released in {released} found. :(" if released else f"No {missing} found in this timeframe. :(")
                return

            if args["layout"] == "export":
                names = [" - ".join(ChartFunctions.shown_names(artist, album)) + (f" ({plays})" if args["numbered"] and plays > 0 else "") for artist, album, plays, *_ in entries]
                file  = utl_cl.export_file(names, "chart")
                await utl_d.safe_reply(ctx, ChartFunctions.title(args, name, charttype, len(entries), released, from_api), file=file)
                return

            own    = await asyncio.to_thread(utl_ir.own_images, ctx.author.id) if args["scope"] in ["user", ctx.author.id] else {} # (only in the users' charts of themselves)
            lookup = lambda entry, limit: ChartFunctions.entry_item(ctx, entry, args, charttype, lfm_names, from_api, limit, own)
            items, spoiler, skipped = await utl_ch.fill_places(entries, args["top"], args["skip"], lookup)
            if not items:
                await utl_d.safe_reply(ctx, "No entries with an image found in this timeframe. :(")
                return

            try:
                items, failed = await asyncio.to_thread(utl_ch.load_images, items)
                picture       = await asyncio.to_thread(utl_cl.render, items, args["layout"], args["size"], args["fontfactor"])
            except Exception as e:
                utl_s.debug(f"Error while rendering chart: {e}")
                await utl_d.safe_reply(ctx, f"Error while creating the chart image: {e}")
                return

        filename = ("SPOILER_" if spoiler else "") + "chart.jpg"
        extra    = f" `[{skipped} without image skipped]`" if skipped else ""
        if failed:
            extra += f" `[{failed}]`"
        if args["discoveries"] == "highlight":
            count  = sum(new for *_, new in items)
            extra += f" `[{count} new {'discovery' if count == 1 else 'discoveries'} highlighted]`"
        await utl_d.safe_reply(ctx, ChartFunctions.title(args, name, charttype, len(items), released, from_api) + extra, file=discord.File(io.BytesIO(picture), filename=filename))

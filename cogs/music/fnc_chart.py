import asyncio
import concurrent.futures
import discord
import io
import math
import requests

from discord.ext             import commands
from cogs.music.fnc_whoknows  import WhoKnowsFunctions as fnc_wk
from cogs.music.utl_music_info import MusicInfoUtils    as utl_mi
from cogs.music.utl_music     import MusicUtils        as utl_m
from cogs.music.utl_scrobbles import MIN_VALID_TIME
from cogs.music.utl_scrobbles import ScrobbleUtils     as utl_sc
from cogs.utils.utl_defaults  import BROWSER_HEADERS
from cogs.utils.utl_discord   import DiscordUtils      as utl_d
from cogs.utils.utl_fonts     import FontStack
from cogs.utils.utl_simple    import SimpleUtils       as utl_s
from cogs.utils.utl_time      import TimeUtils         as utl_tm
from cogs.utils.utl_time      import DAY, TIMEFRAMES
try:
    from PIL import Image, ImageDraw
    image_charts_enabled = True
except ImportError:
    image_charts_enabled = False

# IMAGE CHARTS (collage of album covers / artist images) OF A USER OR SERVER, from the last.fm API or the local scrobble database

DEFAULT_COVER    = "other/resources/lastfm_default.jpg"
MIN_SIZE, MAX_SIZE = 1, 12
CHART_PIXELS     = 1200
MAX_CELL_PIXELS  = 300
CAPTION_MAX      = 60
OVERLAY_OPACITY  = int(255 * 0.6)
DOWNLOAD_THREADS = 8
LOOKUP_PARALLEL  = 4        # image url lookups (database, last.fm album.getInfo, spotify search) at the same time
SKIP_EXTRA       = (2, 10)  # with 'skip': candidates fetched = top * factor + extra, to fill the places of skipped entries
API_PAGES_MAX    = 6        # 50 entries per page
API_PERIODS      = [(6, 8, "7day"), (28, 33, "1month"), (85, 95, "3month"), (175, 185, "6month"), (360, 370, "12month")] # (min days, max days, last.fm period)



class ChartFunctions():

    def check_image_charts_enabled(ctx) -> bool:
        if not image_charts_enabled:
            raise commands.CheckFailure("This functionality is turned off (Pillow module not installed).")
        return True



    #########################################################################################################
    ##                                            arguments                                                ##
    #########################################################################################################


    def timeframe_start(now: int, word: str):
        """start time of a timeframe word (0 for all time), None if no timeframe"""
        if word not in TIMEFRAMES:
            return None
        return now - TIMEFRAMES[word] if TIMEFRAMES[word] is not None else 0



    def parse_scope(arg: str, args: dict) -> None:
        """`scope: server` or `user: <id>` (alphanumeric argument) into args["scope"]"""
        value = arg[5:] if arg.startswith("scope") else arg[4:]
        if value in ["server", "guild"]:
            args["scope"] = "server"
        elif utl_s.user_id(value) is not None:
            args["scope"] = int(value)



    def parse_time(raw: str, value: str, now: int, args: dict, timestamps: bool = False) -> None:
        """`time: 2023` (that year), `time: <timeframe>` or `time: <time period>` (e.g. 2 months) into args timecut/timeend/timedisplay
        raw: the argument as written, value: its alphanumeric part after the argument name, timestamps: also accept a UNIX timestamp as start"""
        if len(value) == 4 and value.isdecimal():
            year = utl_sc.calendar_year(value)
            if year is None:
                args["error"] = utl_sc.year_error(value)
                return
            since, until = utl_tm.year_bounds(year, now)
            args["timecut"]     = since + 1 # (charts count from timecut up to before timeend)
            args["timeend"]     = until + 1
            args["timedisplay"] = str(year)
        elif timestamps and value.isdecimal() and 0 < int(value) <= now - DAY:
            args["timecut"] = int(value)
        elif ChartFunctions.timeframe_start(now, value) is not None:
            args["timecut"] = ChartFunctions.timeframe_start(now, value)
        else:
            seconds, _, _ = utl_tm.timeparse(raw.split(":", 1)[-1] if ":" in raw else raw[4:])
            if seconds is not None and seconds >= DAY:
                args["timecut"] = max(now - int(seconds), 0)



    def parse_args(text: str) -> dict:
        """size `3x3`, `top 16`, time (`day` ... `alltime`, `time: 2023`), scope (`server` or mention), `font: 120`, source `local`/`api`,
        `num` (play counts in the corner), `skip` (leave out entries without image)"""
        now  = utl_s.utcnow()
        args = {}
        if any(sep in text for sep in [": ", ",", ";", "="]) or "user" in text or "scope" in text:
            parts = text.replace(";", ",").split(",")
        else:
            parts = text.split()

        for raw in parts:
            raw = raw.strip()
            user_id = utl_s.user_id(raw, plain=False)
            if user_id is not None and "scope" not in args:
                args["scope"] = user_id
                continue
            arg = utl_s.alphanum(raw)
            if not arg:
                continue

            size = arg.removeprefix("size")
            if "x" in size and all(p.isdecimal() for p in size.split("x", 1)) and "width" not in args:
                width, height = [min(max(int(p), MIN_SIZE), MAX_SIZE) for p in size.split("x", 1)]
                args.update({"width": width, "height": height, "top": width * height})
            elif arg.startswith("top") and len(arg) > 3 and "top" not in args:
                top = utl_s.bounded_integer(arg[3:], 1, MAX_SIZE * MAX_SIZE)
                if top is not None:
                    side = math.ceil(math.sqrt(top))
                    args.update({"top": top, "width": side, "height": math.ceil(top / side)})
            elif arg.startswith(("scope", "user")) and "scope" not in args:
                ChartFunctions.parse_scope(arg, args)
            elif arg in ["server", "guild"] and "scope" not in args:
                args["scope"] = "server"
            elif arg.startswith("time") and len(arg) > 4 and "timecut" not in args:
                ChartFunctions.parse_time(raw, arg[4:], now, args)
            elif "timecut" not in args and ChartFunctions.timeframe_start(now, arg) is not None:
                args["timecut"] = ChartFunctions.timeframe_start(now, arg)
            elif "timecut" not in args and len(arg) == 4 and arg.isdecimal():
                ChartFunctions.parse_time(raw, arg, now, args) # a year without argument name
            elif arg.startswith("font") and len(arg) > 4:
                value = utl_s.force_integer(arg.removeprefix("fontfactor").removeprefix("fontsize").removeprefix("font"))
                if value > 0:
                    args["fontfactor"] = min(value, 500)
            elif arg.startswith("source") and len(arg) > 6:
                value = arg[6:]
                if value in ["loc", "local", "db", "database"]:
                    args["source"] = "local"
                elif value in ["lastfm", "lfm", "api"]:
                    args["source"] = "api"
            elif arg in ["local", "api"]:
                args["source"] = arg
            elif arg in ["num", "numbered"]:
                args["numbered"] = True
            elif arg == "skip":
                args["skip"] = True

        args.setdefault("numbered", False)
        args.setdefault("skip", False)
        args.setdefault("timecut", now - 7*DAY)
        args.setdefault("timeend", now + 1)
        args.setdefault("timedisplay", "")
        args.setdefault("width", 3)
        args.setdefault("height", 3)
        args.setdefault("top", args["width"] * args["height"])
        args.setdefault("scope", "user")
        args.setdefault("source", "api")
        args.setdefault("fontfactor", 100)
        # the last.fm API only knows fixed periods up to now (no specific years, no single days or fortnights)
        if args["scope"] == "server" or args["timedisplay"] or args["timeend"] <= now or ChartFunctions.api_period(args) is None:
            args["source"] = "local"
        return args



    #########################################################################################################
    ##                                             images                                                  ##
    #########################################################################################################


    def stored_artist_image(artist_key: str) -> tuple[str, bool]:
        """(saved image or '', whether spotify should be searched): a custom image first (never searched), then spotify's, then last.fm's
        spotify is searched again once its last search (also one without result) is older than 'music cover days', as with the album covers"""
        conFm  = utl_m.fm_connection()
        curFm  = conFm.cursor()
        custom = curFm.execute("SELECT image_url FROM custom_images WHERE artist_key = ? AND album_key = ''", (artist_key,)).fetchone()
        if custom and custom[0]:
            return str(custom[0]), False
        found = curFm.execute("SELECT spotify_image, lfm_image, spotify_image_updated FROM info_artists WHERE artist_key = ?", (artist_key,)).fetchone()
        if found is None:
            return "", True
        image = next((str(x) for x in found[:2] if x and not utl_m.is_placeholder_image(str(x))), "")
        return image, utl_s.force_integer(found[2]) < utl_s.utcnow() - utl_m.cover_max_age()



    def spotify_artist_image(artist: str) -> str:
        """artist image via spotify search (saved to fm.db with the genres), empty string if not found"""
        try:
            match  = utl_mi.spotify_artist(artist)
            images = (match or {}).get('images') or []
            return images[0]['url'] if images else ""
        except Exception as e:
            utl_s.debug(f"Error while searching spotify artist image of {artist}: {e}")
            return ""



    async def artist_image(artist: str) -> str:
        """saved artist image, a new spotify search if the last one is too old (the saved image if it finds none), empty string if none"""
        image, search = await asyncio.to_thread(ChartFunctions.stored_artist_image, utl_m.artist_key(artist))
        if search:
            image = await asyncio.to_thread(ChartFunctions.spotify_artist_image, artist) or image
        return image



    async def album_image(ctx, artist: str, album: str, lfm_image: str = "", lookup: bool = True) -> str:
        """custom/recent database cover, the given last.fm image, a cover from the last.fm API (only with lookup), else an older saved cover"""
        cover = await asyncio.to_thread(utl_m.database_cover, artist, album)
        if cover:
            return cover
        if lfm_image and not utl_m.is_placeholder_image(lfm_image):
            return lfm_image
        if not lookup: # (an old saved cover is better than none: as when last.fm can't be asked)
            return await asyncio.to_thread(utl_m.database_cover, artist, album, True)
        cover, _ = await fnc_wk.album_cover(ctx, artist, album, cooldown=False, database_checked=True)
        return cover



    async def entry_item(ctx, entry: tuple, args: dict, charttype: str, lfm_names: list[str], from_api: bool, limit: asyncio.Semaphore):
        """(caption, image url or '', corner label, nsfw) of one chart entry (artist, album or '', plays, last.fm image)
        limit: how many lookups run at the same time (the last.fm and spotify lookups of a chart run in parallel)"""
        artist, album, plays, lfm_image = entry
        async with limit:
            artist_shown = utl_m.addendum_filter(artist, "artist").strip()
            label        = str(plays) if args["numbered"] and plays > 0 else ""
            if charttype == "artists":
                caption = artist_shown
                image   = await ChartFunctions.artist_image(artist)
                album   = "" # (the album whose cover stands in for a missing artist image: its NSFW mark counts)
                if not image:
                    album = await asyncio.to_thread(ChartFunctions.top_album_of_artist, lfm_names, artist)
                    image = await ChartFunctions.album_image(ctx, artist, album) if album else ""
            else:
                # with 'skip' and last.fm data: no extra last.fm request if the top albums list already had no cover
                caption = f"{artist_shown}\n{utl_m.addendum_filter(album, 'album').strip()}"
                image   = await ChartFunctions.album_image(ctx, artist, album, lfm_image, lookup=not (args["skip"] and from_api))
            # (no NSFW check for entries that 'skip' leaves out)
            nsfw = bool(album and image) and await asyncio.to_thread(utl_m.is_nsfw, artist, album)
            return caption, image, label, nsfw



    #########################################################################################################
    ##                                              data                                                   ##
    #########################################################################################################


    def resolve_scope(ctx, args: dict):
        """(lfm_names, display name), raises ValueError with a message for the user"""
        if args["scope"] == "server":
            if ctx.guild is None:
                raise ValueError("The server scope only works on a server.")
            members = utl_m.server_lfm_members(ctx.guild, ["wk_banned"])
            if not members:
                raise ValueError("No one on this server has a last.fm account set.")
            return list(members), ctx.guild.name
        user_id = ctx.author.id if args["scope"] == "user" else args["scope"]
        account = utl_m.lfm_account(user_id)
        if account is None:
            if args["scope"] == "user":
                raise ValueError(f"To use the chart commands you need to set your lastfm username via `{ctx.bot.prfx}setfm` and import your scrobbles via `{ctx.bot.prfx}u` first.")
            raise ValueError(f"Could not find a lastfm account of user with ID `{user_id}`.")
        if account[1].startswith("scrobble_banned"):
            raise ValueError("This user is scrobble banned.")
        return [account[0]], account[0]



    def candidate_count(args: dict) -> int:
        """number of entries to fetch: more with 'skip', to fill the places of entries without image"""
        if not args["skip"]:
            return args["top"]
        factor, extra = SKIP_EXTRA
        return args["top"] * factor + extra



    def local_top(lfm_names: list[str], args: dict, charttype: str) -> list[tuple]:
        """(artist, album or '', plays) of the top artists/albums in the timeframe, most common spellings"""
        keys  = "artist_key" if charttype == "artists" else "artist_key, album_key"
        conFm = utl_m.fm_connection()
        curFm = conFm.cursor()
        placeholders = ','.join('?' for _ in lfm_names)
        empty_album  = "" if charttype == "artists" else " AND album_key != ''"
        rows = curFm.execute(f"SELECT {keys}, COUNT(*) FROM scrobbles WHERE lfm_name IN ({placeholders}) AND utc_time >= ? AND utc_time < ? AND artist_key != ''{empty_album} GROUP BY {keys} ORDER BY COUNT(*) DESC LIMIT {int(ChartFunctions.candidate_count(args))}",
                             list(lfm_names) + [args["timecut"], args["timeend"]]).fetchall()
        # spellings: the most scrobbled ones of these users (as in the other lists)
        artists = utl_m.artist_spellings([row[0] for row in rows], lfm_names)
        result  = []
        for row in rows:
            album = ChartFunctions.album_spelling(curFm, lfm_names, row[0], row[1]) if charttype == "albums" else ""
            result.append((artists.get(row[0], str(row[0])), album, utl_s.force_integer(row[-1])))
        return result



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
            if len(result) >= wanted or len(entries) < 50:
                break
        return result[:wanted]



    #########################################################################################################
    ##                                            rendering                                                ##
    #########################################################################################################


    def download(url: str):
        if not url or not url.startswith("http"):
            return None
        try:
            response = requests.get(url, headers=BROWSER_HEADERS, timeout=10)
            return response.content if response.status_code == 200 else None
        except Exception as e:
            utl_s.debug(f"Error while downloading chart image {url}: {e}")
            return None



    def download_all(urls: list[str]) -> list:
        """contents of the urls in their order (None for failed ones), each address only downloaded once"""
        unique = list(dict.fromkeys(urls))
        with concurrent.futures.ThreadPoolExecutor(max_workers=DOWNLOAD_THREADS) as pool:
            found = dict(zip(unique, pool.map(ChartFunctions.download, unique)))
        return [found[url] for url in urls]



    def cell_image(content, img_size: int):
        """square cell with the image centered (default cover if missing or broken)"""
        try:
            img_cell = Image.open(io.BytesIO(content)).convert("RGB") if content else Image.open(DEFAULT_COVER).convert("RGB")
        except Exception:
            img_cell = Image.new("RGB", (img_size, img_size), (40, 40, 40))
        img_cell.thumbnail((img_size, img_size))
        w, h = img_cell.size
        if max(w, h) < img_size:
            img_cell = img_cell.resize((img_size, max(int(img_size * h / w), 1)) if w > h else (max(int(img_size * w / h), 1), img_size))
            w, h = img_cell.size
        img = Image.new('RGB', (img_size, img_size))
        img.paste(img_cell, ((img_size - w) // 2, (img_size - h) // 2))
        return img



    def render(items: list[tuple], width: int, height: int, font_factor: int) -> bytes:
        """items: (caption, image url, corner label or ''), the label (e.g. play count) is shown in the top right corner, returns jpg bytes"""
        img_size = min(round(CHART_PIXELS / max(width, height)), MAX_CELL_PIXELS)
        collage  = Image.new('RGB', (img_size * width, img_size * height))
        font     = FontStack(max(round(img_size / 10 * font_factor / 100), 6))

        contents = ChartFunctions.download_all([item[1] for item in items])

        _, _, _, line_height = font.bbox("Ff Gg Jj Pp Qq Yy Zz")
        padding = max(round(line_height * 0.2), 2)

        for n, ((caption, _, label), content) in enumerate(zip(items, contents)):
            img   = ChartFunctions.cell_image(content, img_size)
            lines = [utl_s.shorten(line, CAPTION_MAX) for line in caption.split("\n")]

            # semi-transparent boxes behind the caption and the corner label
            overlay = Image.new('RGBA', img.size, (0, 0, 0, 0))
            ImageDraw.Draw(overlay).rectangle(((0, img_size - line_height * len(lines) * 1.1), (img_size, img_size)), fill=(0, 0, 0, OVERLAY_OPACITY))
            if label:
                left, top, right, bottom = font.bbox(label)
                label_pos = (img_size - (right - left) - padding - left, padding - top)
                ImageDraw.Draw(overlay).rectangle(((img_size - (right - left) - 2 * padding, 0), (img_size, (bottom - top) + 2 * padding)), fill=(0, 0, 0, OVERLAY_OPACITY))
            img  = Image.alpha_composite(img.convert("RGBA"), overlay).convert("RGB")
            draw = ImageDraw.Draw(img)
            if label:
                font.draw(draw, label_pos, label, (255, 255, 255))

            for i, line in enumerate(lines):
                line, w = font.fit(line, img_size)
                row_from_bottom = len(lines) - i
                font.draw(draw, ((img_size - w) / 2, (img_size - line_height * row_from_bottom) * 0.99), line, (255, 255, 255))

            collage.paste(img, ((n % width) * img_size, (n // width) * img_size))

        output = io.BytesIO()
        collage.save(output, "JPEG")
        return output.getvalue()



    #########################################################################################################
    ##                                             command                                                 ##
    #########################################################################################################


    async def chart(ctx, text: str, charttype: str) -> None:
        """charttype 'albums' or 'artists'"""
        args = ChartFunctions.parse_args(text)
        if "error" in args:
            await ctx.send(args["error"])
            return
        async with ctx.typing():
            try:
                lfm_names, name = ChartFunctions.resolve_scope(ctx, args)
            except ValueError as e:
                await ctx.send(str(e))
                return

            entries, from_api = None, False
            if args["source"] == "api":
                try:
                    entries  = await ChartFunctions.api_top(ctx, lfm_names[0], args, charttype)
                    from_api = True
                except Exception as e:
                    utl_s.debug(f"last.fm API error while fetching chart data, using database instead: {e}")
            if entries is None:
                # the scrobble database is only kept up to date with the host setting 'scrobbling' on
                if not ctx.bot.webinfo_import.get("lfm"):
                    reason = "the last.fm API couldn't be reached" if args["source"] == "api" else "this chart (server scope, specific year, day/fortnight or `local`) needs the scrobble database"
                    await utl_d.safe_reply(ctx, f"Error: {reason}, but scrobbling is disabled on this bot.")
                    return
                rows    = await asyncio.to_thread(ChartFunctions.local_top, lfm_names, args, charttype)
                entries = [(artist, album, plays, "") for artist, album, plays in rows]
            if not entries:
                await utl_d.safe_reply(ctx, "No scrobbles found in this timeframe. :(")
                return

            # lookups in parallel, in rounds of as many entries as places are still free
            # (with 'skip' the later candidates are only looked up if earlier ones had no image)
            items, nsfw, skipped, position = [], False, 0, 0
            limit = asyncio.Semaphore(LOOKUP_PARALLEL)
            while len(items) < args["top"] and position < len(entries):
                batch     = entries[position:position + args["top"] - len(items)]
                position += len(batch)
                results   = await asyncio.gather(*(ChartFunctions.entry_item(ctx, entry, args, charttype, lfm_names, from_api, limit) for entry in batch))
                for caption, image, label, entry_nsfw in results:
                    if args["skip"] and not image:
                        skipped += 1
                        continue
                    nsfw = nsfw or entry_nsfw
                    items.append((caption, image, label))
            if not items:
                await utl_d.safe_reply(ctx, "No entries with an image found in this timeframe. :(")
                return

            try:
                picture = await asyncio.to_thread(ChartFunctions.render, items, args["width"], args["height"], args["fontfactor"])
            except Exception as e:
                utl_s.debug(f"Error while rendering chart: {e}")
                await utl_d.safe_reply(ctx, f"Error while creating the chart image: {e}")
                return

        if args["timedisplay"]:
            timestring = f"`{args['timedisplay']}`"
        else:
            timestring = "`all time`" if args["timecut"] < MIN_VALID_TIME else f"<t:{args['timecut']}:R> **up to now**"
        source   = "`[from last.fm api]`" if from_api else "`[from local database]`"
        kind     = "artist" if charttype == "artists" else "album"
        filename = ("SPOILER_" if nsfw else "") + "chart.jpg"
        extra    = f" `[{skipped} without image skipped]`" if skipped else ""
        await utl_d.safe_reply(ctx, f"**{discord.utils.escape_markdown(name)}'s top {len(items)} {kind} chart from** {timestring} {source}{extra}", file=discord.File(io.BytesIO(picture), filename=filename))

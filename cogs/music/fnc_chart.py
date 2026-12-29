import asyncio
import discord
import io
import math

from cogs.music.utl_charts         import ChartUtils        as utl_ch
from cogs.music.utl_charts         import LOOKUP_PARALLEL
from cogs.music.utl_image_requests import ImageRequestUtils as utl_ir
from cogs.music.utl_music          import MusicUtils        as utl_m
from cogs.music.utl_scrobbles      import MIN_VALID_TIME
from cogs.utils.utl_discord        import DiscordUtils      as utl_d
from cogs.utils.utl_fonts          import FontStack
from cogs.utils.utl_simple         import SimpleUtils       as utl_s
from cogs.utils.utl_time           import DAY
try:
    from PIL import Image, ImageDraw
except ImportError:
    pass # the commands are turned off via ChartUtils.check_image_charts_enabled

# IMAGE CHARTS (collage of album covers / artist images) OF A USER OR SERVER, from the last.fm API or the local scrobble database

MIN_SIZE, MAX_SIZE = 1, 12
CHART_PIXELS     = 1200
MAX_CELL_PIXELS  = 300
CAPTION_MAX      = 60
OVERLAY_OPACITY  = int(255 * 0.6)
SKIP_EXTRA       = (2, 10)  # with 'skip': candidates fetched = top * factor + extra, to fill the places of skipped entries
API_PAGES_MAX    = 6        # 50 entries per page
API_PERIODS      = [(6, 8, "7day"), (28, 33, "1month"), (85, 95, "3month"), (175, 185, "6month"), (360, 370, "12month")] # (min days, max days, last.fm period)



class ChartFunctions():

    #########################################################################################################
    ##                                            arguments                                                ##
    #########################################################################################################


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
                utl_ch.parse_scope(arg, args)
            elif arg in ["server", "guild"] and "scope" not in args:
                args["scope"] = "server"
            elif arg.startswith("time") and len(arg) > 4 and "timecut" not in args:
                utl_ch.parse_time(raw, arg[4:], now, args)
            elif "timecut" not in args and utl_ch.timeframe_start(now, arg) is not None:
                args["timecut"] = utl_ch.timeframe_start(now, arg)
            elif "timecut" not in args and len(arg) == 4 and arg.isdecimal():
                utl_ch.parse_time(raw, arg, now, args) # a year without argument name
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


    async def entry_item(ctx, entry: tuple, args: dict, charttype: str, lfm_names: list[str], from_api: bool, limit: asyncio.Semaphore, own: dict):
        """(caption, image url or '', corner label, spoiler) of one chart entry (artist, album or '', plays, last.fm image)
        own: images the user requested, they come first (see utl_ir.own_images)
        limit: how many lookups run at the same time (the last.fm and spotify lookups of a chart run in parallel)"""
        artist, album, plays, lfm_image = entry
        async with limit:
            artist_shown = utl_m.addendum_filter(artist, "artist").strip()
            label        = str(plays) if args["numbered"] and plays > 0 else ""
            if charttype == "artists":
                caption = artist_shown
                image   = utl_ir.own_image(own, artist) or await utl_ch.artist_image(artist)
                album   = "" # (the album whose cover stands in for a missing artist image: its NSFW mark counts)
                if not image:
                    album = await asyncio.to_thread(ChartFunctions.top_album_of_artist, lfm_names, artist)
                    image = utl_ir.own_image(own, artist, album) or await utl_ch.album_image(ctx, artist, album) if album else ""
            else:
                # with 'skip' and last.fm data: no extra last.fm request if the top albums list already had no cover
                caption = f"{artist_shown}\n{utl_m.addendum_filter(album, 'album').strip()}"
                image   = utl_ir.own_image(own, artist, album) or await utl_ch.album_image(ctx, artist, album, lfm_image, lookup=not (args["skip"] and from_api))
            image, spoiler = await asyncio.to_thread(utl_m.spoiler_cover, ctx.guild, artist, album, image)
            return caption, image, label, spoiler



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


    def render(items: list[tuple], width: int, height: int, font_factor: int) -> bytes:
        """items: (caption, image url, corner label or ''), the label (e.g. play count) is shown in the top right corner, returns jpg bytes"""
        img_size = min(round(CHART_PIXELS / max(width, height)), MAX_CELL_PIXELS)
        collage  = Image.new('RGB', (img_size * width, img_size * height))
        font     = FontStack(max(round(img_size / 10 * font_factor / 100), 6))

        contents = utl_ch.download_all([item[1] for item in items])

        _, _, _, line_height = font.bbox("Ff Gg Jj Pp Qq Yy Zz")
        padding = max(round(line_height * 0.2), 2)

        for n, ((caption, _, label), content) in enumerate(zip(items, contents)):
            img   = utl_ch.cell_image(content, img_size)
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
                lfm_names, name = utl_ch.resolve_scope(ctx, args)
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
            items, spoiler, skipped, position = [], False, 0, 0
            limit = asyncio.Semaphore(LOOKUP_PARALLEL)
            own   = await asyncio.to_thread(utl_ir.own_images, ctx.author.id) if args["scope"] in ["user", ctx.author.id] else {} # (only in the users' charts of themselves)
            while len(items) < args["top"] and position < len(entries):
                batch     = entries[position:position + args["top"] - len(items)]
                position += len(batch)
                results   = await asyncio.gather(*(ChartFunctions.entry_item(ctx, entry, args, charttype, lfm_names, from_api, limit, own) for entry in batch))
                for caption, image, label, entry_spoiler in results:
                    if args["skip"] and not image:
                        skipped += 1
                        continue
                    spoiler = spoiler or entry_spoiler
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
        filename = ("SPOILER_" if spoiler else "") + "chart.jpg"
        extra    = f" `[{skipped} without image skipped]`" if skipped else ""
        await utl_d.safe_reply(ctx, f"**{discord.utils.escape_markdown(name)}'s top {len(items)} {kind} chart from** {timestring} {source}{extra}", file=discord.File(io.BytesIO(picture), filename=filename))

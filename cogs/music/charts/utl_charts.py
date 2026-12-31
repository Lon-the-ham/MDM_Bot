import asyncio
import concurrent.futures
import io
import math
import re
import threading
import time

from discord.ext import commands
from cogs.music.charts.utl_visuals    import WHITE, GREY
from cogs.music.core.utl_genre_data   import GenreDataUtils as utl_gd
from cogs.music.core.utl_genre_data   import SOURCE_WORDS, MODE_WORDS
from cogs.music.core.utl_genres       import DEFAULT_ENTITY_MODE
from cogs.music.core.utl_music        import MusicUtils     as utl_m
from cogs.music.core.utl_music        import IMAGE_LOAD_SEC, NSFW_FILE, NSFW_IMAGE
from cogs.music.core.utl_music_info   import MusicInfoUtils as utl_mi
from cogs.music.core.utl_scrobbles    import ScrobbleUtils  as utl_sc
from cogs.music.core.utl_targets      import TargetUtils    as utl_tg
from cogs.music.external.utl_metallum import MetallumUtils  as utl_ma
from cogs.utils.utl_fonts             import FontStack
from cogs.utils.utl_simple            import SimpleUtils    as utl_s
from cogs.utils.utl_time              import TimeUtils      as utl_tm
from cogs.utils.utl_time              import DAY, TIMEFRAMES
try:
    from PIL import Image, ImageDraw
    image_charts_enabled = True
except ImportError:
    image_charts_enabled = False

# SHARED BY THE CHART COMMANDS (image and artist charts, bar chart race, noodles, genre wheel, listening clock, backlog charts): arguments and images

MIN_SIZE, MAX_SIZE = 1, 12  # columns/rows of the grids
CHART_PIXELS     = 1200
MAX_CELL_PIXELS  = 300
CAPTION_MAX      = 60
OVERLAY_OPACITY  = int(255 * 0.6)
DIM_OPACITY      = int(255 * 0.45) # darkened covers
DIM_BOX_OPACITY  = int(255 * 0.8)  # boxes behind the grey text on them (else hard to read on bright covers)
FRAME_COLOUR     = (255, 0, 0)     # frame of highlighted covers
DEFAULT_COVER    = "other/resources/lastfm_default.jpg"
DOWNLOAD_THREADS = 8
LOAD_PAUSE       = 5  # seconds without a newly loaded image until the other saved images are tried
LOAD_STOP        = 10 # ... until the chart is drawn without the missing ones
IMAGE_FORMATS    = ["JPEG", "PNG", "GIF", "WEBP"] # (Pillow's other formats are rarely used and riskier)
IMAGE_PIXELS     = 25_000_000 # (a small file can have so many pixels that it needs more memory than a Raspberry Pi has)
DRAW_LOCK        = threading.Lock() # image checks draw one image after another, to save memory
LOOKUP_PARALLEL  = 4        # image url lookups (database, last.fm album.getInfo, spotify search) at the same time
FILLER_WORDS     = ["chart", "charts", "clock", "for", "from", "in", "last", "my", "of", "past", "the", "this", "time", "timeframe", "user", "scope", "font", "size", "top"] # have no meaning on their own (`past month`, `user @name`)
USER_ERROR       = "To choose someone else mention them or use their user ID."
TEXT_WORDS       = ["text", "txt", "list", "debug"]
TIME_PERIOD      = re.compile(r"(?:\btime:|(?<![\w:+.-]))(?:\s*\d{1,3}(?:\.\d+)?\s*[dhwmy][a-z]*\b)+", re.IGNORECASE) # `3 months 2 weeks`, `time:3 months`



class ChartUtils():

    #########################################################################################################
    ##                                              arguments                                              ##
    #########################################################################################################


    def check_image_charts_enabled(ctx) -> bool:
        if not image_charts_enabled:
            raise commands.CheckFailure("This functionality is turned off (Pillow module not installed).")
        return True



    def split_args(text: str) -> list[str]:
        """arguments separated by spaces, commas or semicolons, 'name: value' and time periods (`3 months`) as one word"""
        text = re.sub(r"\s*[:=]\s*", ":", text)
        text = re.sub(r"\b(?:timeframe|from):", "time:", text, flags=re.IGNORECASE)
        text = re.sub(r"\ba\s+(?=(?:day|week|fortnight|month|quarter|half|year)\b)", "", text, flags=re.IGNORECASE) # (`a` alone is all time)
        text = re.sub(r"\bhalf\s+year\b", "halfyear", text, flags=re.IGNORECASE) # (else two timeframes)
        text = TIME_PERIOD.sub(lambda found: f" {''.join(found.group().split())} ", text)
        return re.split(r"[\s,;]+", text.replace("<", " <").replace(">", "> "))



    def add_once(args: dict, key: str, value, name: str) -> None:
        """sets the argument, an error if it already has another value"""
        if args.setdefault(key, value) != value:
            args.setdefault("error", f"There can only be one {name}.")



    def is_time(raw: str) -> bool:
        """whether the argument (of split_args) is meant as timeframe (also an unreadable one): `month`, `2023`, `3months` or `time:...`"""
        return utl_s.alphanum(raw) in TIMEFRAMES or raw[0].isdecimal() or raw.lower().startswith("time")



    def add_time(args: dict, raw: str, now: int) -> None:
        """timeframe argument (see is_time) into args like parse_time, an error if there already is one"""
        if "timecut" in args:
            args.setdefault("error", "There can only be one timeframe, e.g. `month`, `3 months` or `2023`.")
            return
        named = raw.lower().startswith("time")
        ChartUtils.parse_time(raw if named else f"time:{raw}", utl_s.alphanum(raw)[4 if named else 0:], now, args)



    def unknown_argument(raw: str) -> str:
        return f"Unknown argument `{utl_s.shorten(raw.replace('`', ''), 40)}`."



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
        error   = utl_m.account_error(ctx, account, user_id == ctx.author.id)
        if error:
            raise ValueError(error)
        return [account[0]], account[0]



    def parse_time(raw: str, value: str, now: int, args: dict, timestamps: bool = False) -> None:
        """`time: 2023` (that year), `time: <timeframe>` or `time: <time period>` (e.g. 2 months) into args timecut/timeend/timedisplay
        raw: the argument as written, value: its alphanumeric part after the argument name, timestamps: also accept a UNIX timestamp as start"""
        if len(value) == 4 and value.isdecimal():
            year = utl_sc.calendar_year(value)
            if year is None:
                args.setdefault("error", utl_sc.year_error(value))
                return
            since, until = utl_tm.year_bounds(year, now)
            args["timecut"]     = since + 1 # (charts count from timecut up to before timeend)
            args["timeend"]     = until + 1
            args["timedisplay"] = str(year)
        elif timestamps and value.isdecimal() and 0 < int(value) <= now - DAY:
            args["timecut"] = int(value)
        elif ChartUtils.timeframe_start(now, value) is not None:
            args["timecut"] = ChartUtils.timeframe_start(now, value)
        else:
            seconds, _, _ = utl_tm.timeparse(raw.split(":", 1)[-1] if ":" in raw else raw[4:])
            if seconds is not None and seconds >= DAY:
                args["timecut"] = max(now - int(seconds), 0)
            else:
                shown = utl_s.shorten((raw.split(":", 1)[-1] if ":" in raw else raw[4:]).strip().replace("`", ""), 40)
                args.setdefault("error", f"`{shown}` isn't a timeframe. Use e.g. `month`, `alltime`, a year like `2023` or `time: 3 months` (at least one day).")



    def number_in(text: str, low: int, high: int, name: str) -> int:
        """the number of an argument, raises ValueError if it isn't one or out of range"""
        if not text.isdecimal():
            raise ValueError(f"`{name}` needs a number, e.g. `{name}:{low}`.")
        value = int(text)
        if not low <= value <= high:
            raise ValueError(f"`{name}` has to be from {low} to {high}.")
        return value



    def parse_size(arg: str):
        """(width, height) of `4x5` or `size4x5` within the limits, None if it isn't a size"""
        size = arg.removeprefix("size").split("x", 1)
        if len(size) != 2 or not all(p.isdecimal() for p in size):
            return None
        width, height = [min(max(int(p), MIN_SIZE), MAX_SIZE) for p in size]
        return width, height



    def grid_size(count: int) -> tuple[int, int]:
        """(width, height) of the smallest almost square grid with this many places"""
        width = math.ceil(math.sqrt(count))
        return width, math.ceil(count / width)



    def parse_genre_args(text: str, server: bool, defaults: dict, named, word=None) -> dict:
        """arguments of the noodles and the genre wheel: `src:rym,mb`, `release`/`artist`/`mix`, `text` and (not for the server) a user mention/ID or last.fm name,
        and the command's own ones (defaults: their default values): named(key, value, raw) for `key:value` and word(word, raw) for single words
        return the args they set (None: not one of them); raises ValueError with a message for the user"""
        args = {**defaults, "sources": None, "mode": DEFAULT_ENTITY_MODE, "text": False, "user_id": None, "name": None}
        # 'name: value' as one word, arguments separated by spaces, commas or semicolons; words right after `src:` that are sources belong to it
        text       = re.sub(r"\s*([:=])\s*", ":", text.strip())
        in_sources = False
        for raw in [t for t in re.split(r"[\s,;]+", text) if t]:
            # the command's own arguments first, then the shared `name:value` ones, then single words (what's left is the user)
            name, colon, value = raw.partition(":")
            key = utl_s.alphanum(name)
            if in_sources and not colon and key in SOURCE_WORDS:
                args["sources"] |= utl_gd.parse_sources(raw)
                continue
            in_sources = False
            no_user    = not server and args["user_id"] is None and args["name"] is None
            found      = named(key, value, raw) if colon else word(raw.lower().removeprefix("--"), raw) if word and key else None
            if found is not None:
                args.update(found)
            elif colon and key in ["src", "source", "sources", "tags"]:
                args["sources"] = utl_gd.parse_sources(value)
                in_sources = True
            elif colon and not server and key in ["user", "u"] and utl_s.user_id(value) is not None:
                args["user_id"] = utl_s.user_id(value)
            elif colon and not server and key in ["user", "u", "fm", "lfm"] and value:
                args["name"] = value
            elif not key and not colon:
                continue
            elif not colon and key in MODE_WORDS:
                args["mode"] = MODE_WORDS[key]
            elif not colon and key in TEXT_WORDS:
                args["text"] = True
            elif not colon and no_user and utl_s.user_id(raw) is not None:
                args["user_id"] = utl_s.user_id(raw)
            elif not colon and no_user and not raw.startswith("--"):
                args["name"] = raw
            else:
                raise ValueError(ChartUtils.unknown_argument(raw))
        return args



    def find_account(ctx, args: dict):
        """(user_id or None, last.fm name, error message or None)"""
        if args["name"] is not None:
            found = utl_m.find_lfm_account(args["name"])
            if found is None:
                return None, None, f"Could not find a user with lastfm name `{utl_s.shorten(args['name'], 40)}`."
            user_id, account = found[0], found[1:]
        else:
            user_id = args["user_id"] or ctx.author.id
            account = utl_m.lfm_account(user_id)
        error = utl_m.account_error(ctx, account, user_id == ctx.author.id)
        if error:
            return None, None, error
        return user_id, account[0], None



    #########################################################################################################
    ##                                                images                                               ##
    #########################################################################################################


    def stored_artist_image(artist_key: str) -> tuple[str, bool]:
        """(saved image or '', whether spotify should be searched): a custom image first (never searched), then spotify's, then last.fm's,
        then the photo of its Metal Archives band (not searched either)
        spotify is searched again once its last search (also one without result) is older than 'music cover days', as with the album covers"""
        custom = utl_m.custom_image(artist_key)
        if custom:
            return custom, False
        found = utl_m.fm_connection().execute("SELECT spotify_image, lfm_image, spotify_image_updated FROM info_artists WHERE artist_key = ?", (artist_key,)).fetchone()
        if found is None:
            return "", True
        image = next((str(x) for x in found[:2] if x and not utl_m.is_placeholder_image(str(x))), "")
        photo = "" if image else utl_ma.band_photo(artist_key)
        if photo:
            return photo, False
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
        image, search = await asyncio.to_thread(ChartUtils.stored_artist_image, utl_m.artist_key(artist))
        if search:
            image = await asyncio.to_thread(ChartUtils.spotify_artist_image, artist) or image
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
        cover, _, _ = await utl_tg.album_cover(ctx, artist, album, cooldown=False, database_checked=True)
        return cover



    def saved_artist_images(artist_key: str) -> list[str]:
        """all saved images of an artist, in the order of stored_artist_image"""
        found = utl_m.fm_connection().execute("SELECT spotify_image, lfm_image FROM info_artists WHERE artist_key = ?", (artist_key,)).fetchone()
        links = [utl_m.custom_image(artist_key), *(found or ()), utl_ma.band_photo(artist_key)]
        return [str(link) for link in links if link and not utl_m.is_placeholder_image(str(link))]



    def image_links(server, artist: str, album: str, image: str) -> tuple[list[str], bool]:
        """(links for download_all, whether to spoiler it) of the image chosen for an album (album '': for an artist): the image, then the other saved ones,
        in case it can't be loaded; no links without image, only the NSFW picture if it's replaced on this server"""
        image, spoiler = utl_m.spoiler_cover(server, artist, album, image)
        if not image or image == NSFW_IMAGE:
            return [image] if image else [], spoiler
        saved = utl_m.saved_covers(artist, album, True) if album else ChartUtils.saved_artist_images(utl_m.artist_key(artist))
        return list(dict.fromkeys([image, *saved])), spoiler



    async def fill_places(entries: list, places: int, skip: bool, lookup) -> tuple[list[tuple], bool, int]:
        """(items for load_images, whether one needs a spoiler, number of skipped entries without image) of the first entries
        lookup(entry, limit): (*item, spoiler), item: (caption, image links, corner label, ...), limit: how many lookups run at the same time
        in parallel, in rounds of as many entries as places are still free (with 'skip' later entries are only looked up if earlier ones had no image)"""
        items, spoiler, skipped, position = [], False, 0, 0
        limit = asyncio.Semaphore(LOOKUP_PARALLEL)
        while len(items) < places and position < len(entries):
            batch     = entries[position:position + places - len(items)]
            position += len(batch)
            for *item, entry_spoiler in await asyncio.gather(*(lookup(entry, limit) for entry in batch)):
                if skip and not item[1]:
                    skipped += 1
                    continue
                spoiler = spoiler or entry_spoiler
                items.append(tuple(item))
        return items, spoiler, skipped



    def download(url: str):
        """content of the image, None if it can't be loaded or isn't an image"""
        if not url or not url.startswith("http"):
            return None
        try:
            if url == NSFW_IMAGE:
                with open(NSFW_FILE, "rb") as file:
                    return file.read()
            content = utl_m.download_image(url)[0]
            if content:
                ChartUtils.image_header(content)
            return content
        except Exception as e:
            utl_s.debug(f"Error while downloading chart image {url}: {e}")
            return None



    def download_all(images: list[list[str]]) -> list:
        """contents of the images in their order (None for failed ones), each address only downloaded once
        images: their links (see image_links), a further one is only downloaded if the ones before it failed or take too long (LOAD_PAUSE, LOAD_STOP)"""
        found, asked, waiting, pools = {}, set(), {}, []
        content = lambda links: next((found[url] for url in links if found.get(url)), None)
        rounds  = max([2, *map(len, images)]) # (at least 2: see queued)
        last    = time.monotonic() # (when the last image was loaded)
        for n in range(rounds):
            if time.monotonic() >= last + LOAD_STOP:
                break
            queued = [waiting.pop(future) for future in list(waiting) if future.cancel()] # (not started yet, as sites that don't answer keep all threads busy)
            urls   = [url for url in dict.fromkeys(links[n] for links in images if len(links) > n and content(links) is None) if url not in asked]
            pool   = concurrent.futures.ThreadPoolExecutor(max_workers=DOWNLOAD_THREADS) # (a new one: the threads of the last one may still wait for a site)
            start  = time.monotonic()
            pools.append(pool)
            asked.update(urls)
            waiting.update({pool.submit(ChartUtils.download, url): url for url in urls + queued})
            while True:
                missing = {url for links in images if content(links) is None for url in links}
                waiting = {future: url for future, url in waiting.items() if url in missing}
                stop    = last + LOAD_STOP
                if n + 1 < rounds:
                    stop = min(stop, max(last, start) + LOAD_PAUSE)
                done, _ = concurrent.futures.wait(waiting, max(stop - time.monotonic(), 0), concurrent.futures.FIRST_COMPLETED)
                if not done: # (nothing left to wait for or too slow)
                    break
                for future in done:
                    url        = waiting.pop(future)
                    found[url] = future.result()
                    if found[url]:
                        last = time.monotonic()
        for pool in pools:
            pool.shutdown(wait=False, cancel_futures=True)
        return [content(links) for links in images]



    def load_images(items: list[tuple]) -> tuple[list[tuple], str]:
        """(items with the content of their image instead of its links, note for the reply if some couldn't be loaded, else ''), item: (caption, image links, ...)"""
        contents = ChartUtils.download_all([item[1] for item in items])
        failed   = sum(1 for item, content in zip(items, contents) if item[1] and content is None) # (without links there is no image at all)
        note     = f"{failed} image{'s' if failed > 1 else ''} couldn't be loaded" if failed else ""
        return [(item[0], content, *item[2:]) for item, content in zip(items, contents)], note



    def image_header(content: bytes):
        """the image without reading its pixels yet, raises OverflowError if it has too many, other errors if it isn't an image"""
        image = Image.open(io.BytesIO(content), formats=IMAGE_FORMATS)
        if image.width * image.height > IMAGE_PIXELS:
            raise OverflowError("too many pixels")
        return image



    def open_image(content: bytes):
        """raises errors as image_header, also if the image is damaged"""
        return ChartUtils.image_header(content).convert("RGB")



    async def drawing_problem(url: str) -> str:
        """why the image can't be drawn into a chart: a problem of utl_m.download_image or 'no image' (also damaged or an unsupported format), '' if it can"""
        if not image_charts_enabled: # (without Pillow there are no charts: only what the site says)
            problem = await utl_m.image_problem(url)
            return {"unchecked": "no answer", "discord": ""}.get(problem, problem)
        try:
            content, problem = await asyncio.wait_for(asyncio.to_thread(utl_m.download_image, url), IMAGE_LOAD_SEC + 2) # (also covers what its own limit doesn't, e.g. slow name lookups)
        except asyncio.TimeoutError:
            return "no answer"
        return problem or await asyncio.to_thread(ChartUtils.content_problem, content)



    def content_problem(content: bytes) -> str:
        with DRAW_LOCK:
            try:
                ChartUtils.square_image(ChartUtils.open_image(content), 300)
                return ""
            except OverflowError:
                return "size"
            except Exception:
                return "no image"



    def cell_image(content, img_size: int):
        """square cell with the image centered (default cover if missing, grey if damaged)"""
        try:
            img_cell = ChartUtils.open_image(content) if content else Image.open(DEFAULT_COVER).convert("RGB")
        except Exception:
            img_cell = Image.new("RGB", (img_size, img_size), (40, 40, 40))
        return ChartUtils.square_image(img_cell, img_size)



    def square_image(img_cell, img_size: int):
        img_cell.thumbnail((img_size, img_size))
        w, h = img_cell.size
        if max(w, h) < img_size:
            img_cell = img_cell.resize((img_size, max(int(img_size * h / w), 1)) if w > h else (max(int(img_size * w / h), 1), img_size))
            w, h = img_cell.size
        img = Image.new('RGB', (img_size, img_size))
        img.paste(img_cell, ((img_size - w) // 2, (img_size - h) // 2))
        return img



    def jpg_bytes(picture) -> bytes:
        output = io.BytesIO()
        picture.save(output, "JPEG")
        return output.getvalue()



    def line_height(font) -> int:
        return font.bbox("Ff Gg Jj Pp Qq Yy Zz")[3]



    def text_colour(new: bool = None) -> tuple:
        """colour of the texts of an entry, see captioned_cell"""
        return GREY if new is False else WHITE



    def captioned_cell(content, img_size: int, font, caption: str, label: str, new: bool = None):
        """square cell with the image, the caption (several lines, '' for none) at the bottom and the label (e.g. play count, '' for none) in the top right corner
        new: True for a red frame, False for a darkened image with grey text, None for neither"""
        img         = ChartUtils.cell_image(content, img_size)
        lines       = [utl_s.shorten(line, CAPTION_MAX) for line in caption.split("\n")] if caption else []
        line_height = ChartUtils.line_height(font)
        padding     = max(round(line_height * 0.2), 2)
        dim         = new is False
        colour      = ChartUtils.text_colour(new)
        box         = (0, 0, 0, DIM_BOX_OPACITY if dim else OVERLAY_OPACITY)
        frame       = max(round(img_size / 50), 2) if new else 0 # (the texts are moved inside of it)

        # semi-transparent boxes behind the caption and the corner label
        overlay = Image.new('RGBA', img.size, (0, 0, 0, DIM_OPACITY if dim else 0))
        if lines:
            ImageDraw.Draw(overlay).rectangle(((0, img_size - frame - line_height * len(lines) * 1.1), (img_size, img_size)), fill=box)
        if label:
            left, top, right, bottom = font.bbox(label)
            label_pos = (img_size - frame - (right - left) - padding - left, frame + padding - top)
            ImageDraw.Draw(overlay).rectangle(((img_size - frame - (right - left) - 2 * padding, 0), (img_size, frame + (bottom - top) + 2 * padding)), fill=box)
        img  = Image.alpha_composite(img.convert("RGBA"), overlay).convert("RGB")
        draw = ImageDraw.Draw(img)
        if frame:
            draw.rectangle((0, 0, img_size - 1, img_size - 1), outline=FRAME_COLOUR, width=frame)
        if label:
            font.draw(draw, label_pos, label, colour)

        for i, line in enumerate(lines):
            line, w = font.fit(line, img_size - 2 * frame)
            row_from_bottom = len(lines) - i
            font.draw(draw, ((img_size - w) / 2, (img_size - line_height * row_from_bottom) * 0.99 - frame), line, colour)
        return img



    def render_grid(items: list[tuple], width: int, height: int, font_factor: int) -> bytes:
        """items: (caption, image content, corner label or '', optionally whether it is new, see captioned_cell), returns jpg bytes"""
        img_size = min(round(CHART_PIXELS / max(width, height)), MAX_CELL_PIXELS)
        collage  = Image.new('RGB', (img_size * width, img_size * height))
        font     = FontStack(max(round(img_size / 10 * font_factor / 100), 6))

        for n, (caption, content, label, *new) in enumerate(items):
            collage.paste(ChartUtils.captioned_cell(content, img_size, font, caption, label, *new), ((n % width) * img_size, (n // width) * img_size))
        return ChartUtils.jpg_bytes(collage)

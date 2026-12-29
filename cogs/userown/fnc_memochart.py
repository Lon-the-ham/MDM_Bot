import asyncio
import discord
import io
import math
import re

from cogs.music.charts.utl_charts              import ChartUtils          as utl_ch
from cogs.music.charts.utl_charts              import CHART_PIXELS, MAX_CELL_PIXELS, MAX_SIZE
from cogs.music.core.utl_music                 import MusicUtils          as utl_m
from cogs.music.maintenance.utl_image_requests import ImageRequestUtils   as utl_ir
from cogs.userown.fnc_memo                     import MemoFunctions       as fnc_m
from cogs.utils.utl_discord                    import DiscordUtils        as utl_d
from cogs.utils.utl_fonts                      import FontStack
from cogs.utils.utl_simple                     import SimpleUtils         as utl_s
from cogs.utils.utl_trans                      import TransformationUtils as utl_t
try:
    from PIL import Image, ImageDraw
except ImportError:
    pass # the commands are turned off via ChartUtils.check_image_charts_enabled

# CHARTS OF BACKLOG CATEGORIES: the covers of items like 'artist - album (optional info)'

LAYOUTS         = ["grid", "list", "ranked", "notes"]
MAX_COLUMNS     = {"grid": MAX_SIZE, "list": 6}  # layouts with a size argument
MAX_ALBUMS      = {"ranked": 50, "notes": 20}    # layouts without
MAX_LOOKUPS     = 300  # albums looked up at most (with `skip` more than there are places)
MAX_FONT_FACTOR = 500
MISSING_SHOWN   = 5  # albums without cover named in the reply
MISSING_LENGTH  = 60
ARGUMENTS       = re.compile(r"\[[^\]]*\]|font\s*[:=]\s*\d+%?(?![^\s,])|[^\s,]+", re.IGNORECASE) # a category in brackets, `font: 150`, or a single word

WHITE, GREY     = (255, 255, 255), (170, 170, 170)
TEXT_MAX        = 80   # characters of a name (FontStack.fit is slow for long texts)
INFO_MAX        = 200
MARGIN          = 12
LIST_COVER, LIST_TEXT_WIDTH, LIST_FONT = 160, 600, 18
RANKED_ROWS                            = [2, 3, 5] # albums per row, all further rows like the last one
NOTES_COVER, NOTES_WIDTH               = 120, 1000
NOTES_FONT, NOTES_INFO_FONT            = 24, 18



class MemoChartFunctions():

    #########################################################################################################
    ##                                       arguments and albums                                          ##
    #########################################################################################################


    def parse_args(words: list[str]) -> dict:
        """size `4x5` (None: fitting the number of albums), `font: 150`, `skip`, a layout, everything else (and everything in brackets) are categories"""
        args       = {"size": None, "fontfactor": 100, "skip": False, "layout": None}
        categories = []
        for raw in ARGUMENTS.findall(' '.join(words)):
            word = raw.lower()
            size = utl_ch.parse_size(word)
            if size is not None:
                args["size"] = args["size"] or size
            elif re.match(r"font\s*[:=]", word):
                args["fontfactor"] = min(max(utl_s.force_integer(re.split("[:=]", word)[1].strip("%")), 0), MAX_FONT_FACTOR) or 100
            elif word == "skip":
                args["skip"] = True
            elif word in LAYOUTS:
                args["layout"] = args["layout"] or word
            else:
                categories.append(raw)
        args["layout"]     = args["layout"] or LAYOUTS[0]
        args["categories"] = fnc_m.category_args(categories)
        return args



    def albums(memo: list[list], categories: list[str]) -> tuple[list[tuple], int]:
        """([(artist, album, info)] of the categories in the order of the memo, number of other items), separators left out"""
        items  = [entry[1] for entry in memo if fnc_m.selected(entry, categories, True) and not fnc_m.is_separator(entry[1])]
        result = [(artist, album, info) for artist, album, info in map(fnc_m.split_item, items) if artist and album]
        return result, len(items) - len(result)



    async def entry_item(ctx, entry: tuple, limit: asyncio.Semaphore, own: dict, with_info: bool) -> tuple:
        """(caption, image url or '', corner label, spoiler) of an album (see utl_ch.fill_places), own: images the user requested (see utl_ir.own_images)
        with_info: the optional info as 3rd line of the caption"""
        artist, album, info = entry
        async with limit:
            image = utl_ir.own_image(own, artist, album) or await utl_ch.album_image(ctx, artist, album)
            image, spoiler = await asyncio.to_thread(utl_m.spoiler_cover, ctx.guild, artist, album, image)
            return '\n'.join([artist, album] + ([info] if with_info else [])), image, "", spoiler



    def size(args: dict, count: int) -> tuple[int, int]:
        """(columns, rows) of the layouts grid and list: as given or fitting the number of albums, within the layout's limit"""
        most = MAX_COLUMNS[args["layout"]]
        if args["size"] is not None:
            return min(args["size"][0], most), args["size"][1]
        width = min(utl_ch.grid_size(count)[0], most)
        return width, min(math.ceil(count / width), MAX_SIZE)



    #########################################################################################################
    ##                                            layouts                                                  ##
    #########################################################################################################


    def font(size: int, font_factor: int) -> FontStack:
        return FontStack(max(round(size * font_factor / 100), 6))



    def wrap(font: FontStack, text: str, max_width: int) -> list[str]:
        """text in up to 2 lines, the 2nd one shortened if there is more"""
        cut = 1
        while cut < len(text) and font.length(text[:cut + 1]) <= max_width:
            cut += 1
        if cut < len(text) and " " in text[:cut + 1]: # (text without spaces, e.g. japanese, is cut anywhere)
            cut = text.rindex(" ", 0, cut + 1)
        return [font.fit(line, max_width)[0] for line in [text[:cut], text[cut:].strip()] if line]



    def render_list(items: list[tuple], width: int, height: int, font_factor: int) -> bytes:
        """covers without text, the names of each row next to it"""
        font        = MemoChartFunctions.font(LIST_FONT, font_factor)
        line_height = utl_ch.line_height(font)
        row_height  = max(LIST_COVER, line_height * width)
        names_left  = LIST_COVER * width + MARGIN
        picture     = Image.new("RGB", (names_left + LIST_TEXT_WIDTH + MARGIN, row_height * height))
        draw        = ImageDraw.Draw(picture)
        for n, ((caption, _, _), content) in enumerate(zip(items, utl_ch.download_all([item[1] for item in items]))):
            row, column = divmod(n, width)
            picture.paste(utl_ch.cell_image(content, LIST_COVER), (column * LIST_COVER, row * row_height))
            name, _ = font.fit(utl_s.shorten(caption.replace("\n", " - "), TEXT_MAX), LIST_TEXT_WIDTH)
            font.draw(draw, (names_left, row * row_height + column * line_height), name, WHITE)
        return utl_ch.jpg_bytes(picture)



    def ranked_rows(count: int) -> list[int]:
        """albums per row of the ranked layout"""
        rows = RANKED_ROWS[:]
        while sum(rows) < count:
            rows.append(RANKED_ROWS[-1])
        while sum(rows[:-1]) >= count:
            rows.pop()
        return rows



    def render_ranked(items: list[tuple], font_factor: int) -> bytes:
        """numbered covers, the first places larger"""
        rows     = MemoChartFunctions.ranked_rows(len(items))
        picture  = Image.new("RGB", (CHART_PIXELS, sum(CHART_PIXELS // row for row in rows)))
        numbered = iter(enumerate(zip(items, utl_ch.download_all([item[1] for item in items])), start=1))
        top      = 0
        for row in rows:
            cell = CHART_PIXELS // row
            font = MemoChartFunctions.font(min(cell, MAX_CELL_PIXELS) // 10, font_factor)
            for column, (place, ((caption, _, _), content)) in zip(range(row), numbered):
                picture.paste(utl_ch.captioned_cell(content, cell, font, caption, str(place)), (column * cell, top))
            top += cell
        return utl_ch.jpg_bytes(picture)



    def render_notes(items: list[tuple], font_factor: int) -> bytes:
        """one row per album: cover, name and below it the optional info"""
        font, info_font          = [MemoChartFunctions.font(size, font_factor) for size in [NOTES_FONT, NOTES_INFO_FONT]]
        name_height, info_height = utl_ch.line_height(font), utl_ch.line_height(info_font)
        row_height = max(NOTES_COVER, name_height + 2 * info_height)
        left       = NOTES_COVER + MARGIN
        text_width = NOTES_WIDTH - left - MARGIN
        picture    = Image.new("RGB", (NOTES_WIDTH, row_height * len(items)))
        draw       = ImageDraw.Draw(picture)
        for n, ((caption, _, _), content) in enumerate(zip(items, utl_ch.download_all([item[1] for item in items]))):
            artist, album, info = caption.split("\n")
            picture.paste(utl_ch.cell_image(content, NOTES_COVER), (0, n * row_height))
            name, _ = font.fit(utl_s.shorten(f"{artist} - {album}", TEXT_MAX), text_width)
            lines   = MemoChartFunctions.wrap(info_font, f"({utl_s.shorten(info, INFO_MAX)})", text_width) if info else []
            y       = n * row_height + (row_height - name_height - info_height * len(lines)) // 2
            font.draw(draw, (left, y), name, WHITE)
            for k, line in enumerate(lines):
                info_font.draw(draw, (left, y + name_height + k * info_height), line, GREY)
        return utl_ch.jpg_bytes(picture)



    def render(items: list[tuple], args: dict) -> bytes:
        if args["layout"] == "ranked":
            return MemoChartFunctions.render_ranked(items, args["fontfactor"])
        if args["layout"] == "notes":
            return MemoChartFunctions.render_notes(items, args["fontfactor"])
        draw = MemoChartFunctions.render_list if args["layout"] == "list" else utl_ch.render_grid
        return draw(items, *MemoChartFunctions.size(args, len(items)), args["fontfactor"])



    #########################################################################################################
    ##                                            command                                                  ##
    #########################################################################################################


    def reply_notes(others: int, skipped: int, left_out: int, missing: list[str]) -> list[str]:
        """lines below the title of the reply: what isn't in the chart and albums without cover"""
        counts = [f"{n} {text}" for n, text in [(others, "not in the form artist - album"), (skipped, "without cover skipped"), (left_out, "didn't fit")] if n > 0]
        lines  = [f"-# left out: {', '.join(counts)}"] if counts else []
        if missing:
            names = ', '.join(f"`{utl_s.shorten(utl_t.clean_text(name), MISSING_LENGTH)}`" for name in missing[:MISSING_SHOWN])
            more  = f" and {len(missing) - MISSING_SHOWN} more" if len(missing) > MISSING_SHOWN else ""
            lines.append(f"-# no cover found for: {names}{more}")
        return lines



    async def chart(ctx, words: list[str]) -> None:
        user, _, rest = utl_d.fetch_member_and_colour(ctx, words)
        args          = MemoChartFunctions.parse_args(rest)
        shown         = f"`[{utl_s.shorten('/'.join(args['categories']), 200)}]`"
        quiet         = {"allowed_mentions": discord.AllowedMentions.none()} # (the texts come from users)
        albums, others = MemoChartFunctions.albums(fnc_m.get_memo(user.id), args["categories"])
        if not albums:
            await utl_d.safe_reply(ctx, f"There are no items of the form `artist - album` in {shown}. Use `{ctx.bot.prfx}showcats` to see the categories.", **quiet)
            return

        async with ctx.typing():
            places = MAX_ALBUMS.get(args["layout"]) or math.prod(MemoChartFunctions.size(args, len(albums)))
            own    = await asyncio.to_thread(utl_ir.own_images, ctx.author.id) if user.id == ctx.author.id else {} # (no mod has seen them yet: only in the user's own charts)
            lookup = lambda entry, limit: MemoChartFunctions.entry_item(ctx, entry, limit, own, args["layout"] == "notes")
            items, spoiler, skipped = await utl_ch.fill_places(albums[:MAX_LOOKUPS], places, args["skip"], lookup)
            if not items:
                await utl_d.safe_reply(ctx, f"There is no album with a cover in {shown}.", **quiet)
                return
            try:
                picture = await asyncio.to_thread(MemoChartFunctions.render, items, args)
            except Exception as e:
                utl_s.debug(f"Error while rendering backlog chart: {e}")
                await utl_d.safe_reply(ctx, f"Error while creating the chart image: {e}")
                return

        missing  = [' - '.join(caption.split("\n")[:2]) for caption, image, _ in items if not image]
        title    = f"**{utl_t.clean_text_escape_markdown(user.display_name)}'s backlog chart** {shown}"
        text     = '\n'.join([title] + MemoChartFunctions.reply_notes(others, skipped, len(albums) - len(items) - skipped, missing))
        filename = ("SPOILER_" if spoiler else "") + "backlogchart.jpg"
        await utl_d.safe_reply(ctx, text, file=discord.File(io.BytesIO(picture), filename=filename), **quiet)

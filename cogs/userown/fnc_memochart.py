import asyncio
import discord
import io
import math
import re

from cogs.music.charts.utl_chart_layouts       import ChartLayoutUtils    as utl_cl
from cogs.music.charts.utl_chart_layouts       import DEFAULT_LAYOUT, LAYOUTS, MAX_COLUMNS, MAX_ENTRIES
from cogs.music.charts.utl_charts              import ChartUtils          as utl_ch
from cogs.music.charts.utl_charts              import MAX_SIZE
from cogs.music.maintenance.utl_image_requests import ImageRequestUtils   as utl_ir
from cogs.userown.fnc_memo                     import MemoFunctions       as fnc_m
from cogs.utils.utl_discord                    import DiscordUtils        as utl_d
from cogs.utils.utl_simple                     import SimpleUtils         as utl_s
from cogs.utils.utl_trans                      import TransformationUtils as utl_t

# CHARTS OF BACKLOG CATEGORIES: the covers of items like 'artist - album (optional info)'

MAX_LOOKUPS     = 300  # albums looked up at most (with `skip` more than there are places)
MAX_FONT_FACTOR = 500
MISSING_SHOWN   = 5  # albums without cover named in the reply
MISSING_LENGTH  = 60
ARGUMENTS       = re.compile(r"\[[^\]]*\]|font\s*[:=]\s*\d+%?(?![^\s,])|[^\s,]+", re.IGNORECASE) # a category in brackets, `font: 150`, or a single word



class MemoChartFunctions():

    #########################################################################################################
    ##                                       arguments and albums                                          ##
    #########################################################################################################


    def parse_args(words: list[str]) -> dict:
        """size `4x5` (None: fitting the number of albums), `font: 150`, `skip`, a layout or `export`, everything else (and everything in brackets) are categories
        "error": message for the user if arguments don't fit together"""
        args       = {"skip": False}
        categories = []
        for raw in ARGUMENTS.findall(' '.join(words)):
            word = raw.lower()
            size = utl_ch.parse_size(word)
            if size is not None:
                utl_ch.add_once(args, "size", size, "size")
            elif re.match(r"font\s*[:=]", word):
                font_factor = min(max(utl_s.force_integer(re.split("[:=]", word)[1].strip("%")), 0), MAX_FONT_FACTOR) or 100
                utl_ch.add_once(args, "fontfactor", font_factor, "font size")
            elif word == "skip":
                args["skip"] = True
            elif word in LAYOUTS:
                utl_ch.add_once(args, "layout", LAYOUTS[word], "layout or `export`")
            else:
                categories.append(raw)
        args.setdefault("size", None)
        args.setdefault("fontfactor", 100)
        args.setdefault("layout", DEFAULT_LAYOUT)
        if args["size"] is not None:
            try:
                utl_cl.check_size(args["layout"], args["size"])
            except ValueError as e:
                args.setdefault("error", str(e))
        utl_cl.check_export(args)
        args["categories"] = fnc_m.category_args(categories)
        return args



    def albums(memo: list[list], categories: list[str]) -> tuple[list[tuple], int]:
        """([(artist, album, info)] of the categories in the order of the memo, number of other items), separators left out"""
        items  = [entry[1] for entry in memo if fnc_m.selected(entry, categories, True) and not fnc_m.is_separator(entry[1])]
        result = [(artist, album, info) for artist, album, info in map(fnc_m.split_item, items) if artist and album]
        return result, len(items) - len(result)



    async def entry_item(ctx, entry: tuple, limit: asyncio.Semaphore, own: dict, with_info: bool) -> tuple:
        """(caption, image links, corner label, spoiler) of an album (see utl_ch.fill_places), own: images the user requested (see utl_ir.own_images)
        with_info: the optional info as 3rd line of the caption"""
        artist, album, info = entry
        async with limit:
            image = utl_ir.own_image(own, artist, album) or await utl_ch.album_image(ctx, artist, album)
            links, spoiler = await asyncio.to_thread(utl_ch.image_links, ctx.guild, artist, album, image)
            return '\n'.join([artist, album] + ([info] if with_info else [])), links, "", spoiler



    def size(args: dict, count: int) -> tuple[int, int]:
        """(columns, rows) of the layouts captions and sidebar: as given or fitting the number of albums, within the layout's limit"""
        if args["size"] is not None:
            return args["size"]
        width = min(utl_ch.grid_size(count)[0], MAX_COLUMNS[args["layout"]])
        return width, min(math.ceil(count / width), MAX_SIZE)



    #########################################################################################################
    ##                                            command                                                  ##
    #########################################################################################################


    def reply_notes(others: int, skipped: int, left_out: int, missing: list[str], failed: str) -> list[str]:
        """lines below the title of the reply: what isn't in the chart, albums without cover and failed: the note of utl_ch.load_images"""
        counts = [f"{n} {text}" for n, text in [(others, "not in the form artist - album"), (skipped, "without cover skipped"), (left_out, "didn't fit")] if n > 0]
        lines  = [f"-# left out: {', '.join(counts)}"] if counts else []
        if missing:
            names = ', '.join(f"`{utl_s.shorten(utl_t.clean_text(name), MISSING_LENGTH)}`" for name in missing[:MISSING_SHOWN])
            more  = f" and {len(missing) - MISSING_SHOWN} more" if len(missing) > MISSING_SHOWN else ""
            lines.append(f"-# no cover found for: {names}{more}")
        if failed:
            lines.append(f"-# {failed}")
        return lines



    async def chart(ctx, words: list[str]) -> None:
        user, _, rest = utl_d.fetch_member_and_colour(ctx, words)
        args          = MemoChartFunctions.parse_args(rest)
        shown         = f"`[{utl_s.shorten('/'.join(args['categories']), 200)}]`"
        quiet         = {"allowed_mentions": discord.AllowedMentions.none()} # (the texts come from users)
        if "error" in args:
            await utl_d.safe_reply(ctx, args["error"])
            return
        albums, others = MemoChartFunctions.albums(fnc_m.get_memo(user.id), args["categories"])
        if not albums:
            await utl_d.safe_reply(ctx, f"There are no items of the form `artist - album` in {shown}. Use `{ctx.bot.prfx}showcats` to see the categories.", **quiet)
            return

        title = f"**{utl_t.clean_text_escape_markdown(user.display_name)}'s backlog chart** {shown}"
        if args["layout"] == "export": # (without a size all albums)
            exported = albums[:math.prod(args["size"])] if args["size"] else albums
            text     = '\n'.join([title] + MemoChartFunctions.reply_notes(others, 0, len(albums) - len(exported), [], ""))
            await utl_d.safe_reply(ctx, text, file=utl_cl.export_file([f"{artist} - {album}" for artist, album, _ in exported], "backlogchart"), **quiet)
            return

        async with ctx.typing():
            places = MAX_ENTRIES.get(args["layout"]) or math.prod(MemoChartFunctions.size(args, len(albums)))
            own    = await asyncio.to_thread(utl_ir.own_images, ctx.author.id) if user.id == ctx.author.id else {} # (no mod has seen them yet: only in the user's own charts)
            lookup = lambda entry, limit: MemoChartFunctions.entry_item(ctx, entry, limit, own, args["layout"] == "list")
            items, spoiler, skipped = await utl_ch.fill_places(albums[:MAX_LOOKUPS], places, args["skip"], lookup)
            if not items:
                await utl_d.safe_reply(ctx, f"There is no album with a cover in {shown}.", **quiet)
                return
            try:
                loaded, failed = await asyncio.to_thread(utl_ch.load_images, items)
                size           = MemoChartFunctions.size(args, len(items)) if args["layout"] in MAX_COLUMNS else None
                picture        = await asyncio.to_thread(utl_cl.render, loaded, args["layout"], size, args["fontfactor"])
            except Exception as e:
                utl_s.debug(f"Error while rendering backlog chart: {e}")
                await utl_d.safe_reply(ctx, f"Error while creating the chart image: {e}")
                return

        missing  = [' - '.join(caption.split("\n")[:2]) for caption, links, _ in items if not links]
        text     = '\n'.join([title] + MemoChartFunctions.reply_notes(others, skipped, len(albums) - len(items) - skipped, missing, failed))
        filename = ("SPOILER_" if spoiler else "") + "backlogchart.jpg"
        await utl_d.safe_reply(ctx, text, file=discord.File(io.BytesIO(picture), filename=filename), **quiet)

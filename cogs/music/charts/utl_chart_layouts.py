from cogs.music.charts.utl_charts  import ChartUtils  as utl_ch
from cogs.music.charts.utl_charts  import CHART_PIXELS, MAX_CELL_PIXELS, MAX_SIZE
from cogs.music.charts.utl_visuals import GREY
from cogs.utils.utl_fonts          import FontStack
from cogs.utils.utl_simple         import SimpleUtils as utl_s
try:
    from PIL import Image, ImageDraw
except ImportError:
    pass # the commands are turned off via ChartUtils.check_image_charts_enabled

# LAYOUTS OF THE IMAGE CHARTS (chart, top, blchart): captions (see utl_ch.render_grid), sidebar, pyramid and list

DEFAULT_LAYOUT = "captions"
LAYOUTS        = {"captions": "captions", "grid": "captions", "sidebar": "sidebar", "side": "sidebar", "topsters": "sidebar", "pyramid": "pyramid", "list": "list"} # argument -> layout
MAX_COLUMNS    = {"captions": MAX_SIZE, "sidebar": 6} # layouts with a size argument
MAX_ENTRIES    = {"pyramid": 50, "list": 20}          # layouts without

TEXT_MAX       = 80   # characters of a name (FontStack.fit is slow for long texts)
INFO_MAX       = 200
MARGIN         = 12
SIDEBAR_COVER, SIDEBAR_TEXT_WIDTH, SIDEBAR_FONT = 160, 600, 18
PYRAMID_ROWS                                    = [2, 3, 5] # entries per row, all further rows like the last one
LIST_COVER, LIST_WIDTH                          = 120, 1000
LIST_FONT, LIST_INFO_FONT                       = 24, 18



class ChartLayoutUtils():

    def check_size(layout: str, size: tuple[int, int], instead: str = "") -> None:
        """raises ValueError with a message for the user if the layout can't have this size (columns, rows), instead: hint for layouts without size"""
        if layout == "list": # (was the name of the sidebar layout)
            instead += " The layout with the names next to the covers is `sidebar`."
        if layout in MAX_ENTRIES:
            raise ValueError(f"The layout `{layout}` has a fixed form, so it can't have a size like `{size[0]}x{size[1]}`.{instead}")
        most = MAX_COLUMNS[layout]
        if size[0] > most:
            raise ValueError(f"The layout `{layout}` has at most {most} columns, e.g. `{most}x{size[1]}`.")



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



    def render_sidebar(items: list[tuple], width: int, height: int, font_factor: int) -> bytes:
        """covers without names (but with corner labels), the names of each row next to it"""
        font        = ChartLayoutUtils.font(SIDEBAR_FONT, font_factor)
        line_height = utl_ch.line_height(font)
        row_height  = max(SIDEBAR_COVER, line_height * width)
        names_left  = SIDEBAR_COVER * width + MARGIN
        picture     = Image.new("RGB", (names_left + SIDEBAR_TEXT_WIDTH + MARGIN, row_height * height))
        draw        = ImageDraw.Draw(picture)
        for n, (caption, content, label, *new) in enumerate(items):
            row, column = divmod(n, width)
            picture.paste(utl_ch.captioned_cell(content, SIDEBAR_COVER, font, "", label, *new), (column * SIDEBAR_COVER, row * row_height))
            name, _ = font.fit(utl_s.shorten(caption.replace("\n", " - "), TEXT_MAX), SIDEBAR_TEXT_WIDTH)
            font.draw(draw, (names_left, row * row_height + column * line_height), name, utl_ch.text_colour(*new))
        return utl_ch.jpg_bytes(picture)



    def pyramid_rows(count: int) -> list[int]:
        """entries per row of the pyramid"""
        rows = PYRAMID_ROWS[:]
        while sum(rows) < count:
            rows.append(PYRAMID_ROWS[-1])
        while sum(rows[:-1]) >= count:
            rows.pop()
        return rows



    def render_pyramid(items: list[tuple], font_factor: int) -> bytes:
        """numbered covers (instead of the corner labels), the first places larger"""
        rows     = ChartLayoutUtils.pyramid_rows(len(items))
        picture  = Image.new("RGB", (CHART_PIXELS, sum(CHART_PIXELS // row for row in rows)))
        numbered = iter(enumerate(items, start=1))
        top      = 0
        for row in rows:
            cell = CHART_PIXELS // row
            font = ChartLayoutUtils.font(min(cell, MAX_CELL_PIXELS) // 10, font_factor)
            for column, (place, (caption, content, _, *new)) in zip(range(row), numbered):
                picture.paste(utl_ch.captioned_cell(content, cell, font, caption, str(place), *new), (column * cell, top))
            top += cell
        return utl_ch.jpg_bytes(picture)



    def render_list(items: list[tuple], font_factor: int) -> bytes:
        """one row per entry: cover, name and below it the optional info"""
        font, info_font          = [ChartLayoutUtils.font(size, font_factor) for size in [LIST_FONT, LIST_INFO_FONT]]
        name_height, info_height = utl_ch.line_height(font), utl_ch.line_height(info_font)
        row_height = max(LIST_COVER, name_height + 2 * info_height)
        left       = LIST_COVER + MARGIN
        text_width = LIST_WIDTH - left - MARGIN
        picture    = Image.new("RGB", (LIST_WIDTH, row_height * len(items)))
        draw       = ImageDraw.Draw(picture)
        for n, (caption, content, label, *new) in enumerate(items):
            *names, info = caption.split("\n")
            picture.paste(utl_ch.captioned_cell(content, LIST_COVER, info_font, "", label, *new), (0, n * row_height))
            name, _ = font.fit(utl_s.shorten(" - ".join(names), TEXT_MAX), text_width)
            lines   = ChartLayoutUtils.wrap(info_font, f"({utl_s.shorten(info, INFO_MAX)})", text_width) if info else []
            y       = n * row_height + (row_height - name_height - info_height * len(lines)) // 2
            font.draw(draw, (left, y), name, utl_ch.text_colour(*new))
            for k, line in enumerate(lines):
                info_font.draw(draw, (left, y + name_height + k * info_height), line, GREY)
        return utl_ch.jpg_bytes(picture)



    def render(items: list[tuple], layout: str, size: tuple[int, int], font_factor: int) -> bytes:
        """items: (caption, image content, corner label, optionally whether it is new, see utl_ch.captioned_cell), see utl_ch.load_images
        captions: names separated by line breaks, for the list the last line is the info; size: (columns, rows), only used by captions and sidebar"""
        if layout == "pyramid":
            return ChartLayoutUtils.render_pyramid(items, font_factor)
        if layout == "list":
            return ChartLayoutUtils.render_list(items, font_factor)
        draw = ChartLayoutUtils.render_sidebar if layout == "sidebar" else utl_ch.render_grid
        return draw(items, *size, font_factor)

import unicodedata

from pathlib import Path
from cogs.utils.utl_simple import SimpleUtils as utl_s

try:
    from PIL import ImageFont
except ImportError:
    ImageFont = None # image charts are turned off without Pillow

# right-to-left scripts (optional packages): arabic letters are replaced by their joined forms (arabic-reshaper),
# then the line is put into display order (python-bidi), which also handles lines mixing both directions
try:
    import arabic_reshaper
except ImportError:
    arabic_reshaper = None
try:
    from bidi import get_display        # python-bidi 0.5+
except ImportError:
    try:
        from bidi.algorithm import get_display # older python-bidi
    except ImportError:
        get_display = None

# TEXT WITH FONT FALLBACK FOR PILLOW (open source Noto fonts, SIL Open Font License, see other/resources/fonts/OFL.txt)
# Pillow draws a text with one font only, so a text is split into runs of characters that one font can display:
# Noto Sans (latin, greek, cyrillic) first, then CJK, arabic, hebrew, thai, devanagari and symbols
# the runs are drawn on a common baseline. characters no font has are drawn with Noto Sans (empty box)
#
# NotoSansCJK-Regular.ttc contains every chinese, japanese and korean character in each of its regional variants,
# which only differ in the shape of the han characters: japanese for lines with kana, korean for lines with hangul, otherwise simplified chinese
#
# arabic and hebrew are written right to left: with the optional packages arabic-reshaper and python-bidi each line is
# put into display order first (and arabic letters joined), then drawn left to right like any other text

FONT_DIR    = Path(__file__).resolve().parents[2] / "other" / "resources" / "fonts"
PRIMARY     = ("NotoSans-Regular.ttf", 0)
CJK_FILE    = "NotoSansCJK-Regular.ttc"
CJK_INDEX   = {"jp": 0, "kr": 1, "sc": 2} # face order in the collection: JP, KR, SC, TC, HK (+ mono variants)
FALLBACKS   = [("NotoSansArabic-Regular.ttf", 0), ("NotoSansHebrew-Regular.ttf", 0), ("NotoSansThai-Regular.ttf", 0),
               ("NotoSansDevanagari-Regular.ttf", 0), ("NotoSansSymbols2-Regular.ttf", 0)]
MISSING     = "\U0010FFFD" # private use character no font has: its glyph is the font's "missing glyph"



def is_rtl(ch: str) -> bool:
    """hebrew or arabic (incl. presentation forms)"""
    return "֐" <= ch <= "ࣿ" or "יִ" <= ch <= "﷿" or "ﹰ" <= ch <= "﻿"



def visual(text: str) -> str:
    """text in display order (left to right) with joined arabic letters, unchanged without right-to-left characters or the packages"""
    if not any(is_rtl(ch) for ch in text):
        return text
    try:
        if arabic_reshaper is not None:
            text = arabic_reshaper.reshape(text)
        if get_display is not None:
            text = get_display(text)
    except Exception as e:
        utl_s.debug(f"Error while preparing right-to-left text: {e}")
    return text



def cjk_variant(text: str) -> str:
    if any("぀" <= ch <= "ヿ" or "ㇰ" <= ch <= "ㇿ" for ch in text):
        return "jp"
    if any("가" <= ch <= "힯" or "ᄀ" <= ch <= "ᇿ" or "㄰" <= ch <= "㆏" for ch in text):
        return "kr"
    return "sc"



class FontStack():
    """a font size with fallback fonts, used instead of a single ImageFont:
    stack.bbox(text) instead of draw.textbbox((0, 0), text=text, font=font), stack.draw(draw, xy, text, fill) instead of draw.text(...)"""

    def __init__(self, size: int):
        self.size    = size
        self.fonts   = {}  # (file, index, basic layout) -> ImageFont, loaded when needed
        self.glyphs  = {}  # (file, index, character) -> bool
        self.missing = {}  # (file, index) -> mask of the missing glyph
        self.primary = self.font(PRIMARY) or ImageFont.load_default()
        self.ascent  = self.primary.getmetrics()[0] if hasattr(self.primary, "getmetrics") else 0



    def font(self, key: tuple, basic: bool = False):
        """the font, None if the file is missing
        basic: basic layout for text that is already in display order (see visual), raqm would reorder it a second time
        otherwise Pillow's default layout (raqm if installed), which is needed to shape e.g. devanagari and thai correctly"""
        font_key = (key[0], key[1], basic)
        if font_key not in self.fonts:
            try:
                options = {}
                if basic:
                    options["layout_engine"] = ImageFont.Layout.BASIC if hasattr(ImageFont, "Layout") else ImageFont.LAYOUT_BASIC # Pillow < 9.1
                self.fonts[font_key] = ImageFont.truetype(str(FONT_DIR / key[0]), self.size, index=key[1], **options)
            except Exception as e:
                utl_s.debug(f"Font {key[0]} could not be loaded: {e}")
                self.fonts[font_key] = None
        return self.fonts[font_key]



    def has_glyph(self, key: tuple, ch: str) -> bool:
        cache_key = (key[0], key[1], ch)
        if cache_key not in self.glyphs:
            font = self.font(key)
            if font is None:
                self.glyphs[cache_key] = False
            else:
                try:
                    if key not in self.missing:
                        mask = font.getmask(MISSING)
                        self.missing[key] = (mask.size, bytes(mask))
                    mask = font.getmask(ch)
                    self.glyphs[cache_key] = (mask.size, bytes(mask)) != self.missing[key]
                except Exception:
                    self.glyphs[cache_key] = False
        return self.glyphs[cache_key]



    def runs(self, text: str) -> list[tuple]:
        """(text part, font) with every part displayable by its font, in display order (right-to-left text reordered)"""
        shown  = visual(text)
        basic  = shown != text # reordered: drawn as it is (basic layout)
        order  = [PRIMARY, (CJK_FILE, CJK_INDEX[cjk_variant(shown)])] + FALLBACKS
        result = []
        for ch in shown:
            attached = ch.isspace() or unicodedata.category(ch)[0] == "M" or unicodedata.category(ch) == "Cf"
            if attached and result and self.has_glyph(result[-1][1], ch):
                key = result[-1][1] # spaces, combining marks and joiners stay in the current run (if its font has them)
            else:
                key = next((k for k in order if self.has_glyph(k, ch)), PRIMARY)
            if result and result[-1][1] == key:
                result[-1][0] += ch
            else:
                result.append([ch, key])
        return [(part, self.font(key, basic) or self.primary) for part, key in result]



    def length(self, text: str) -> float:
        return sum(font.getlength(part) for part, font in self.runs(text))



    def bbox(self, text: str) -> tuple:
        """like draw.textbbox((0, 0), text=text, font=font) with the default anchor (top of the primary font's ascender)"""
        if not text:
            return (0, 0, 0, 0)
        top, bottom = None, None
        for part, font in self.runs(text):
            _, t, _, b = font.getbbox(part, anchor="ls") # relative to the baseline
            top    = t if top is None else min(top, t)
            bottom = b if bottom is None else max(bottom, b)
        return (0, self.ascent + top, round(self.length(text)), self.ascent + bottom)



    def fit(self, text: str, max_width: int) -> tuple[str, int]:
        """text shortened with '...' until it fits into max_width pixels, and its width"""
        w = self.bbox(text)[2]
        if w <= max_width or len(text) <= 3:
            return text, w
        # binary search for the most characters that fit (one by one takes seconds for long texts)
        base      = text.removesuffix("...")
        low, high = 0, max(len(base) - 1, 0)
        while low < high:
            middle = (low + high + 1) // 2
            if self.bbox(base[:middle] + "...")[2] <= max_width:
                low = middle
            else:
                high = middle - 1
        text = base[:low] + "..."
        return text, self.bbox(text)[2]



    def draw(self, draw, xy: tuple, text: str, fill) -> None:
        """like draw.text(xy, text, font=font, fill=fill), xy is the top left corner"""
        x, y     = xy
        baseline = y + self.ascent
        for part, font in self.runs(text):
            draw.text((x, baseline), part, font=font, fill=fill, anchor="ls")
            x += font.getlength(part)

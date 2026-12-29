import datetime
import io
import re

from dataclasses                   import dataclass, field
from cogs.music.charts.utl_visuals import SURFACE, TEXT, TEXT_2
from cogs.utils.utl_fonts          import FontStack

try:
    from PIL import Image, ImageDraw
    image_enabled = True
except ImportError:
    image_enabled = False # the member timeline is turned off without Pillow

# MEMBER TIMELINE IMAGE: one row per band member with a bar for each period in the band (Wikipedia style), coloured by the main role,
# further roles as thin stripes inside the bar, vertical lines for the releases, legend and source below
# the data model is shared by all sources (MusicBrainz, Wikipedia, Metal Archives, see other/plans/membertimeline_plan.md)
#
# colours: the dark steps of the dataviz reference palette. guitar red, bass yellow and drums blue as in Guitar Pro,
# the other roles picked so that the most common stripes stand out from their bars: backing vocals (aqua) on guitar, bass and drums, guitar on vocals (violet)
# not every pair can be told apart with colour blindness (no 5 of these hues can; guitar/bass are close for red-green blindness),
# so each row also names the member's roles in text



#########################################################################################################
##                                            data model                                               ##
#########################################################################################################


@dataclass
class Stint:
    start: datetime.date
    end: datetime.date
    roles: list[str]                 # normalised role names (see normalise_role), main role first
    live: bool = False               # touring / session musician
    uncertain_start: bool = False    # start date unknown (the band's start is used)
    uncertain_end: bool = False      # left at an unknown time (drawn fading out)
    minor: bool = False              # limited role (session, stand-in, hiatus): Wikipedia's thin bars, drawn thin

@dataclass
class Member:
    name: str
    stints: list[Stint]

@dataclass
class Release:
    date: datetime.date
    title: str
    kind: str                        # "album" or "ep"

@dataclass
class Timeline:
    band: str
    source: str                      # "MusicBrainz", "Wikipedia (CC BY-SA 4.0)" or "Metal Archives"
    source_url: str
    start: datetime.date
    end: datetime.date
    active: bool                     # still active: the timeline ends today
    members: list[Member]
    releases: list[Release]
    notes: list[str] = field(default_factory=list) # extra footer lines
    keep_order: bool = False         # rows in the given order (Wikipedia's), else sorted by main role



#########################################################################################################
##                                              roles                                                  ##
#########################################################################################################


# role group -> (legend label, colour), in the order of the rows (a member's row is sorted by their main role) and the legend
ROLE_GROUPS = {
    "vocals":         ("Vocals",            (0x98, 0x87, 0xef)), # violet
    "guitar":         ("Guitar",            (0xeb, 0x62, 0x63)), # red
    "bass":           ("Bass",              (0xd2, 0x8e, 0x05)), # yellow
    "keyboards":      ("Keyboards",         (0xe2, 0x4d, 0x8b)), # magenta
    "drums":          ("Drums, percussion", (0x33, 0x8c, 0xed)), # blue
    "other":          ("Other instruments", (0xe7, 0x66, 0x24)), # orange
    "backing vocals": ("Backing vocals",    (0x00, 0xa8, 0x88)), # aqua (main role only if it is the only one)
    "unspecified":    ("Role unknown",      (0x8a, 0x8a, 0x8a)), # neutral gray
}
GROUP_ORDER  = list(ROLE_GROUPS)
LEGEND_ORDER = ["vocals", "backing vocals", "guitar", "bass", "keyboards", "drums", "other", "unspecified"]

KEYBOARD_WORDS = ["keyboard", "keys", "piano", "synth", "organ", "mellotron", "harpsichord", "clavinet", "keytar", "moog", "rhodes", "wurlitzer", "celesta", "harmonium", "clavichord"]
BASS_NAMES     = {"bass", "double bass", "upright bass", "electric upright bass", "fretless bass", "contrabass", "electric bass", "bass guitar"}
DRUM_NAMES     = {"drums", "drum", "drum set", "drum kit", "drumkit", "percussion", "drum machine"}
ROLE_MODIFIERS = {"lead", "rhythm", "backing", "background", "harmony", "co-lead", "acoustic", "electric", "slide", "additional", "occasional", "main", "and", "&"} # words that are no role on their own



def normalise_role(text: str) -> str:
    """common name of an instrument or vocal role, e.g. 'lead vocals' -> 'vocals', 'electric bass guitar' -> 'bass', 'drums (drum set)' -> 'drums'
    instruments outside the main groups keep their name ('violin')"""
    name = ' '.join(str(text).lower().replace("(", " ").replace(")", " ").split())
    if not name:
        return ""
    if "vocal" in name or name in ["voice", "singer", "lead singer", "spoken word"]:
        return "backing vocals" if any(w in name for w in ["background", "backing", "choir"]) else "vocals"
    if name in BASS_NAMES or ("bass" in name and "guitar" in name):
        return "bass"
    if "guitar" in name:
        return "guitar"
    if name.startswith("drums") or name in DRUM_NAMES or name.endswith(" drum"):
        return "percussion" if name == "percussion" else "drums"
    if any(w in name for w in KEYBOARD_WORDS):
        return "keyboards" if "keyboard" in name else name
    return name



def modifier_only(text: str) -> bool:
    """whether a part of a role names no instrument of its own: 'lead' in 'Lead/rhythm guitar', 'rhythm' in 'Rhythm and lead guitar'"""
    words = str(text).lower().split()
    return bool(words) and all(word in ROLE_MODIFIERS for word in words)



def role_group(role: str) -> str:
    """group (and colour) of a role: a normalised one, or a Wikipedia role as written ('lead guitar', 'lead vocals and guitar': grouped by its first part)
    a first part without instrument takes the word of the next one ('rhythm and lead guitar' -> rhythm guitar, 'lead and backing vocals' -> lead vocals)"""
    parts = [part.strip() for part in re.split(r",|;|/| and | & ", str(role))]
    role  = parts[0]
    if modifier_only(role):
        role = next((f"{role} {part.split()[-1]}" for part in parts[1:] if part and not modifier_only(part)), role)
    role = normalise_role(role)
    if not role:
        return "unspecified"
    if role in ["vocals", "backing vocals", "guitar", "bass"]:
        return role
    if role in ["drums", "percussion"]:
        return "drums"
    if role == "keyboards" or any(w in role for w in KEYBOARD_WORDS):
        return "keyboards"
    return "other"



def sort_roles(roles: list[str]) -> list[str]:
    """unique roles in group order (the first is the main role)"""
    unique = list(dict.fromkeys(r for r in roles if r))
    return sorted(unique, key=lambda r: GROUP_ORDER.index(role_group(r)))



def main_group(roles: list[str]) -> str:
    return role_group(sort_roles(roles)[0]) if any(roles) else "unspecified"



def drawn_groups(stint: Stint) -> list[str]:
    """role groups drawn for a stint: the bar's colour (its first role, '' or none: unspecified), then up to two stripes (none on the thin bar of a limited role)"""
    groups = list(dict.fromkeys(role_group(role) for role in stint.roles)) or ["unspecified"]
    return groups[:1] if stint.minor else groups[:3]



#########################################################################################################
##                                             layout                                                  ##
#########################################################################################################


WIDTH        = 1200
PAD          = 32
ROW_HEIGHT   = 46
BAR_HEIGHT   = 16
MINOR_HEIGHT = 6             # limited role (Stint.minor)
STRIPES      = {1: [(-2, 4)], 2: [(-4, 3), (1, 3)]} # secondary role stripes: (offset from the bar's centre, height) for one or two stripes
LABEL_MIN    = 140
LABEL_MAX    = 300
LABEL_GAP    = 18
FADE_PIXELS  = 36            # length of the fading part of an uncertain start/end
MIN_BAR      = 4             # shortest bar in pixels (e.g. a member for a few weeks)
MAX_ROWS     = 40
SWATCH       = 26            # width of a legend entry's mark
TICK_SPACING = 64            # min. pixels between year labels
YEAR_STEPS   = [1, 2, 5, 10, 20, 25, 50, 100]

ROW_SHADE    = (0x20, 0x20, 0x20)
GRID         = (0x2c, 0x2c, 0x2c)
ALBUM_LINE   = (0x96, 0x96, 0x96)
EP_LINE      = (0x6c, 0x6c, 0x6c)
LIVE_TINT    = 0.5           # live stints: role colour mixed half with the row background



class TimelineImage():

    def mix(colour: tuple, background: tuple, amount: float) -> tuple:
        """colour moved by amount (0..1) towards the background"""
        return tuple(round(c + (b - c) * amount) for c, b in zip(colour, background))



    def fonts() -> dict:
        return {"title": FontStack(30), "subtitle": FontStack(17), "name": FontStack(19), "role": FontStack(15), "axis": FontStack(15), "legend": FontStack(16), "footer": FontStack(14)}



    def role_text(member: Member) -> str:
        """the member's roles as text below the name (all stints), '(live)' if they only played live
        main roles (the first of a stint) before the others, each by the time they were played"""
        main, other = {}, {}
        for stint in sorted(member.stints, key=lambda s: s.start):
            days = (stint.end - stint.start).days + 1
            for k, role in enumerate(dict.fromkeys(r for r in stint.roles if r)):
                times = main if k == 0 and not stint.minor else other
                times[role] = times.get(role, 0) + days
        roles = sorted(main, key=lambda r: -main[r]) + sorted([r for r in other if r not in main], key=lambda r: -other[r])
        text  = ', '.join(roles) if roles else "role unknown"
        return text + (" (live)" if member.stints and all(s.live for s in member.stints) else "")



    def member_order(member: Member) -> tuple:
        """band members before live-only musicians, then by main role, then by first appearance"""
        roles = [r for stint in member.stints for r in stint.roles]
        live  = all(s.live for s in member.stints)
        start = min((s.start for s in member.stints), default=datetime.date.max)
        return (live, GROUP_ORDER.index(main_group(roles)), start, member.name.lower())



    def limit_members(members: list[Member], maximum: int = MAX_ROWS) -> tuple[list[Member], int]:
        """at most maximum members (the longest serving ones, order kept), and how many were left out"""
        if len(members) <= maximum:
            return members, 0
        days = lambda m: sum((s.end - s.start).days for s in m.stints if not s.live) * 2 + sum((s.end - s.start).days for s in m.stints if s.live)
        kept = set(id(m) for m in sorted(members, key=days, reverse=True)[:maximum])
        return [m for m in members if id(m) in kept], len(members) - maximum



    def year_step(start: datetime.date, end: datetime.date, width: int) -> int:
        """years between two axis labels, so that the labels don't collide"""
        years = max((end - start).days / 365.25, 1)
        return next((step for step in YEAR_STEPS if width / years * step >= TICK_SPACING), YEAR_STEPS[-1])



    def legend_entries(timeline: Timeline, members: list[Member]) -> list[tuple]:
        """(kind, colour, label) of every role group, line and marking that appears in the image"""
        stints  = [s for m in members for s in m.stints]
        groups  = set(group for stint in stints for group in drawn_groups(stint))
        entries = [("bar", ROLE_GROUPS[g][1], ROLE_GROUPS[g][0]) for g in LEGEND_ORDER if g in groups]
        kinds   = set(r.kind for r in timeline.releases)
        if "album" in kinds:
            entries.append(("line", ALBUM_LINE, "Studio album"))
        if "ep" in kinds:
            entries.append(("thin", EP_LINE, "EP"))
        if any(s.live for s in stints):
            entries.append(("live", TimelineImage.mix(TEXT_2, ROW_SHADE, LIVE_TINT), "Live / touring"))
        if any(s.minor for s in stints):
            entries.append(("minor", TEXT_2, "Limited role (session, stand-in, hiatus)"))
        if any(s.uncertain_start or s.uncertain_end for s in stints):
            entries.append(("fade", TEXT_2, "Date unknown"))
        return entries



    #########################################################################################################
    ##                                            drawing                                                  ##
    #########################################################################################################


    def draw_bar(image, draw, x0: float, x1: float, cy: int, stint: Stint, background: tuple, join_left: bool = False, join_right: bool = False) -> None:
        """one stint: bar in the main role's colour (the stint's first role), up to two stripes for further roles, faded ends if a date is unknown
        join_left/right: another stint of the member ends/starts there (a role change), so that end is square and without gap"""
        colours = [ROLE_GROUPS[g][1] for g in drawn_groups(stint)]
        if stint.live:
            colours = [TimelineImage.mix(c, background, LIVE_TINT) for c in colours]

        x0, x1 = round(x0) + (0 if join_left else 1), round(x1) - (0 if join_right else 1) # 2px surface gap between bars that touch
        if x1 - x0 < MIN_BAR:
            middle = (x0 + x1) // 2
            x0, x1 = middle - MIN_BAR // 2, middle + MIN_BAR // 2
        height      = MINOR_HEIGHT if stint.minor else BAR_HEIGHT
        top, bottom = cy - height // 2, cy - height // 2 + height
        radius      = min(4 if x1 - x0 >= 8 else 1, height // 2)
        draw.rounded_rectangle([x0, top, x1, bottom], radius=radius, fill=colours[0])
        if join_left:
            draw.rectangle([x0, top, x0 + radius, bottom], fill=colours[0])
        if join_right:
            draw.rectangle([x1 - radius, top, x1, bottom], fill=colours[0])

        stripes = colours[1:]
        if stripes and x1 - x0 > 8:
            for colour, (offset, size) in zip(stripes, STRIPES[len(stripes)]):
                draw.rectangle([x0 + (0 if join_left else 2), cy + offset, x1 - (0 if join_right else 2), cy + offset + size - 1], fill=colour)

        # unknown start/end: the bar fades in/out over its first/last pixels (redrawn column by column)
        fade = min(FADE_PIXELS, (x1 - x0) // 2)
        if fade >= 4:
            for k in range(fade):
                amount = 1 - k / fade
                for flag, x in [(stint.uncertain_start, x0 + k), (stint.uncertain_end, x1 - k)]:
                    if not flag:
                        continue
                    for y in range(top, bottom + 1):
                        pixel = image.getpixel((x, y))
                        if pixel != background:
                            image.putpixel((x, y), TimelineImage.mix(pixel, background, amount * 0.85))



    def legend_layout(font, entries: list[tuple]) -> list[list]:
        """legend entries wrapped into lines of (entry, width)"""
        lines, line, line_width = [], [], 0
        for entry in entries:
            width = SWATCH + 8 + font.bbox(entry[2])[2] + 28
            if line and line_width + width > WIDTH - 2 * PAD:
                lines.append(line)
                line, line_width = [], 0
            line.append((entry, width))
            line_width += width
        return lines + [line] if line else lines



    def draw_legend(draw, font, lines: list[list], top: int) -> None:
        for k, line in enumerate(lines):
            x, y = PAD, top + 28 * k
            for (kind, colour, label), width in line:
                cy = y + 11
                if kind in ["bar", "live"]:
                    draw.rounded_rectangle([x, cy - 6, x + SWATCH, cy + 6], radius=4, fill=colour)
                elif kind in ["line", "thin"]:
                    draw.line([x + SWATCH // 2, cy - 10, x + SWATCH // 2, cy + 10], fill=colour, width=2 if kind == "line" else 1)
                elif kind == "minor":
                    draw.rounded_rectangle([x, cy - MINOR_HEIGHT // 2, x + SWATCH, cy - MINOR_HEIGHT // 2 + MINOR_HEIGHT], radius=3, fill=colour)
                elif kind == "fade":
                    for dx in range(SWATCH + 1):
                        draw.line([x + dx, cy - 6, x + dx, cy + 6], fill=TimelineImage.mix(colour, SURFACE, 0.85 * (1 - dx / SWATCH)))
                font.draw(draw, (x + SWATCH + 8, y), label, TEXT)
                x += width



    def draw_member(image, draw, font: dict, member: Member, row_top: int, background: tuple, label_width: int, x_of) -> None:
        """a row: name and roles on the left, bars on the right"""
        name, _  = font["name"].fit(member.name, label_width)
        roles, _ = font["role"].fit(TimelineImage.role_text(member), label_width)
        font["name"].draw(draw, (PAD + 6, row_top + 4), name, TEXT)
        font["role"].draw(draw, (PAD + 6, row_top + 26), roles, TEXT_2)
        # stints without roles first, then longer before shorter: specific periods are drawn on top
        for stint in sorted(member.stints, key=lambda s: (bool(s.roles), -(s.end - s.start).days)):
            join_left  = any(other is not stint and other.end == stint.start for other in member.stints)
            join_right = any(other is not stint and other.start == stint.end for other in member.stints)
            TimelineImage.draw_bar(image, draw, x_of(stint.start), x_of(stint.end), row_top + ROW_HEIGHT // 2, stint, background, join_left, join_right)



    def render(timeline: Timeline) -> bytes:
        """PNG of the timeline"""
        font            = TimelineImage.fonts()
        ordered         = list(timeline.members) if timeline.keep_order else sorted(timeline.members, key=TimelineImage.member_order)
        members, hidden = TimelineImage.limit_members(ordered)
        notes           = list(timeline.notes)
        if hidden:
            notes.append(f"{hidden} more members not shown (only the {MAX_ROWS} longest serving ones fit)")

        # label column: names and roles, as wide as needed within limits
        label_width = LABEL_MIN
        for member in members:
            label_width = max(label_width, font["name"].bbox(member.name)[2], font["role"].bbox(TimelineImage.role_text(member))[2])
        label_width = min(label_width, LABEL_MAX)

        plot_left   = PAD + label_width + LABEL_GAP
        plot_right  = WIDTH - PAD - 12
        plot_top    = PAD + 36 + 26 + 18
        plot_bottom = plot_top + ROW_HEIGHT * max(len(members), 1)
        start, end  = timeline.start, max(timeline.end, timeline.start + datetime.timedelta(days=1))
        total_days  = (end - start).days

        def x_of(date: datetime.date) -> float:
            date = min(max(date, start), end)
            return plot_left + (date - start).days / total_days * (plot_right - plot_left)

        # legend and footer decide the height
        legend       = TimelineImage.legend_layout(font["legend"], TimelineImage.legend_entries(timeline, members))
        legend_top   = plot_bottom + 48
        footer_top   = legend_top + 28 * len(legend) + 12
        footer_lines = [f"Source: {timeline.source}" + (f" · {timeline.source_url}" if timeline.source_url else "")] + notes
        height       = footer_top + 20 * len(footer_lines) + PAD - 8

        image = Image.new("RGB", (WIDTH, height), SURFACE)
        draw  = ImageDraw.Draw(image)

        # title
        years = f"{timeline.start.year}–" + ("present" if timeline.active else str(timeline.end.year))
        font["title"].draw(draw, (PAD, PAD - 4), font["title"].fit(timeline.band, WIDTH - 2 * PAD)[0], TEXT)
        font["subtitle"].draw(draw, (PAD, PAD + 38), f"Member timeline · {years}", TEXT_2)

        # row shading, year grid and axis labels
        for i in range(0, len(members), 2):
            draw.rectangle([PAD, plot_top + i * ROW_HEIGHT, plot_right, plot_top + (i + 1) * ROW_HEIGHT - 1], fill=ROW_SHADE)
        step = TimelineImage.year_step(start, end, plot_right - plot_left)
        year = (start.year // step + (1 if datetime.date(start.year // step * step, 1, 1) < start else 0)) * step
        while datetime.date(year, 1, 1) <= end:
            x = round(x_of(datetime.date(year, 1, 1)))
            draw.line([x, plot_top, x, plot_bottom + 4], fill=GRID, width=1)
            label = str(year)
            w     = font["axis"].bbox(label)[2]
            if plot_left - LABEL_GAP <= x - w / 2 and x + w / 2 <= WIDTH - PAD:
                font["axis"].draw(draw, (x - w / 2, plot_bottom + 8), label, TEXT_2)
            year += step
        draw.line([plot_left, plot_bottom, plot_right, plot_bottom], fill=GRID, width=1)

        # release lines behind the bars (EPs first, so albums on the same day stay visible)
        for release in sorted(timeline.releases, key=lambda r: r.kind != "ep"):
            x             = round(x_of(release.date))
            colour, width = (EP_LINE, 1) if release.kind == "ep" else (ALBUM_LINE, 2)
            draw.line([x, plot_top, x, plot_bottom], fill=colour, width=width)

        for i, member in enumerate(members):
            TimelineImage.draw_member(image, draw, font, member, plot_top + i * ROW_HEIGHT, ROW_SHADE if i % 2 == 0 else SURFACE, label_width, x_of)
        TimelineImage.draw_legend(draw, font["legend"], legend, legend_top)
        for k, text in enumerate(footer_lines):
            font["footer"].draw(draw, (PAD, footer_top + 20 * k), font["footer"].fit(text, WIDTH - 2 * PAD)[0], TEXT_2)

        output = io.BytesIO()
        image.save(output, "PNG", optimize=True)
        return output.getvalue()

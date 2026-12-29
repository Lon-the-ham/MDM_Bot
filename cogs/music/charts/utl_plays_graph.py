import calendar
import io
import time

from cogs.music.charts.utl_visuals import SURFACE, TEXT, TEXT_2
from cogs.utils.utl_fonts          import FontStack
from cogs.utils.utl_time           import DAY, WEEKDAYS
from cogs.utils.utl_time           import TimeUtils as utl_tm

try:
    from PIL import Image, ImageDraw
    image_enabled = True
except ImportError:
    image_enabled = False # the plays commands send their text without graph

# PLAYS GRAPH: plays of an artist/album/track/genre per hour/day/week/month/year (ap, abp, atp, gp and their server versions sap, sabp, satp, sgp)
# the buckets are calendar units in UTC (weeks start on the day of the host setting 'week start'), the last one ends now
# a rolling timeframe is extended back to the start of its first unit (e.g. 'week' from 00:00 of the day 7 days ago)
# one user: one bar per bucket, a server: stacked bars of the top listeners (fixed colour order) and 'others' in grey
#
# colours: dark steps of the dataviz reference palette (categorical order validated for adjacent pairs, as in a stack)



#########################################################################################################
##                                              buckets                                                ##
#########################################################################################################


HOUR      = 60 * 60
WEEK      = 7 * DAY
MONDAY    = 4 * DAY      # 1970-01-01 was a thursday, the first monday 4 days later



def week_origin(weekday: int = 0) -> int:
    """a unix time on which a week starts (00:00 UTC of the weekday, 0 monday ... 6 sunday): week buckets start on the host setting's day"""
    return MONDAY + (weekday % 7) * DAY



# bucket size by the length of the graph: up to 1 day hours, up to 24 days days, up to 24 weeks weeks, up to 24 months months, longer years
UNIT_LIMITS = [(DAY, "hour"), (24 * DAY, "day"), (24 * WEEK, "week"), (731 * DAY, "month")] # (24 months: 2 years with a leap day)



def unit_for(timelength, span: int) -> str:
    """bucket size (see UNIT_LIMITS) by the timeframe, for all time (timelength None) by the time since the first scrobble"""
    length = timelength if timelength is not None else span
    return next((unit for limit, unit in UNIT_LIMITS if length <= limit), "year")



def unit_start(t: int, unit: str, origin: int = MONDAY) -> int:
    """start of the bucket containing t (UTC), origin: a week start (see week_origin)"""
    if unit == "hour":
        return t - t % HOUR
    if unit == "day":
        return t - t % DAY
    if unit == "week":
        return t - (t - origin) % WEEK
    tm = time.gmtime(t)
    return calendar.timegm((tm.tm_year, tm.tm_mon if unit == "month" else 1, 1, 0, 0, 0))



def next_start(start: int, unit: str) -> int:
    """start of the following bucket"""
    if unit in ["hour", "day", "week"]:
        return start + {"hour": HOUR, "day": DAY, "week": WEEK}[unit]
    tm = time.gmtime(start)
    if unit == "year":
        return calendar.timegm((tm.tm_year + 1, 1, 1, 0, 0, 0))
    year, month = (tm.tm_year + 1, 1) if tm.tm_mon == 12 else (tm.tm_year, tm.tm_mon + 1)
    return calendar.timegm((year, month, 1, 0, 0, 0))



def bucket_plan(timelength, now: int, first, origin: int = MONDAY) -> dict:
    """{unit, since, until, starts, extended, origin}: since (exclusive) is the start of the first bucket, one second before it (None for all time, counted from the first scrobble)
    starts: the start of each bucket, extended: the timeframe was extended back to the start of its first bucket (a whole unit), origin: a week start
    None if there is nothing to draw (all time without scrobbles)"""
    if timelength is None and first is None:
        return None
    since = now - timelength if timelength is not None else None
    begin = since if since is not None else min(first, now)
    unit  = unit_for(timelength, now - begin)
    starts = [unit_start(begin, unit, origin)]
    while next_start(starts[-1], unit) <= now:
        starts.append(next_start(starts[-1], unit))
    extended = since is not None and since > starts[0] - 1
    if since is not None:
        since = starts[0] - 1
    return {"unit": unit, "since": since, "until": now, "starts": starts, "extended": extended, "origin": origin}



def year_plan(year: int, now: int) -> dict:
    """bucket plan of a calendar year in months (the current one up to now), None for a year that hasn't started
    since is exclusive (one second before new year), until inclusive, as for the rolling timeframes"""
    since, until = utl_tm.year_bounds(year, now)
    start, end   = since + 1, calendar.timegm((year + 1, 1, 1, 0, 0, 0))
    if start > now:
        return None
    starts = [start]
    while next_start(starts[-1], "month") < min(end, now + 1):
        starts.append(next_start(starts[-1], "month"))
    return {"unit": "month", "since": since, "until": until, "starts": starts, "extended": False}



def period_plan(period, now: int, first, origin: int = MONDAY) -> dict:
    """bucket plan of a timeframe (seconds, None for all time) or a calendar year (('year', 2023)), origin: a week start (see week_origin)"""
    if isinstance(period, tuple):
        return year_plan(period[1], now)
    return bucket_plan(period, now, first, origin)



def group_sql(unit: str, origin: int = MONDAY) -> str:
    """SQL expression of the bucket of a scrobble, equal to bucket_key of the bucket's start"""
    if unit == "hour":
        return f"CAST(utc_time AS INTEGER) / {HOUR}"
    if unit == "day":
        return f"CAST(utc_time AS INTEGER) / {DAY}"
    if unit == "week":
        return f"(CAST(utc_time AS INTEGER) - {int(origin)}) / {WEEK}"
    return f"strftime('{'%Y-%m' if unit == 'month' else '%Y'}', CAST(utc_time AS INTEGER), 'unixepoch')"



def bucket_key(start: int, unit: str, origin: int = MONDAY):
    if unit == "hour":
        return start // HOUR
    if unit == "day":
        return start // DAY
    if unit == "week":
        return (start - origin) // WEEK
    return time.strftime("%Y-%m" if unit == "month" else "%Y", time.gmtime(start))



def counts_of(grouped: dict, plan: dict) -> list[int]:
    """plays per bucket from {bucket key: plays} (keys outside the plan are left out)"""
    return [grouped.get(bucket_key(start, plan["unit"], plan.get("origin", MONDAY)), 0) for start in plan["starts"]]



def graph_notes(plan: dict, totals: list[int]) -> list[str]:
    """the notes under a graph: the whole first bucket of an extended timeframe (if it has plays) and the time zone, for weeks their start day"""
    unit  = plan["unit"]
    notes = []
    if plan.get("extended") and totals and totals[0] > 0:
        notes.append(f"The first {unit} is shown whole (from {label(plan['starts'][0], unit)})")
    if unit in ["hour", "day", "week"]:
        weekday = WEEKDAYS[((plan.get("origin", MONDAY) - MONDAY) // DAY) % 7]
        notes.append("Times in UTC" + (f", weeks from {weekday}" if unit == "week" else ""))
    return notes



def label(start: int, unit: str) -> str:
    tm = time.gmtime(start)
    if unit == "hour":
        return f"{tm.tm_hour:02d}:00"
    if unit in ["day", "week"]:
        return f"{calendar.month_abbr[tm.tm_mon]} {tm.tm_mday}"
    if unit == "month":
        return f"{calendar.month_abbr[tm.tm_mon]} '{tm.tm_year % 100:02d}"
    return str(tm.tm_year)



def nice_step(maximum: int, ticks: int = 4) -> int:
    """axis step (1, 2, 5 times a power of ten, at least 1) for about this many ticks above zero"""
    raw  = max(maximum, 1) / ticks
    base = 1
    while True:
        for factor in [1, 2, 5]:
            if base * factor >= raw:
                return base * factor
        base *= 10



def stack_series(per_user: dict, names: dict, maximum: int = 8, noun: str = "users") -> tuple[list[tuple], bool]:
    """((name, counts) of the users with most plays (at most maximum, most plays first) and one 'others' series for the rest, whether there is one)
    per_user: lfm_name -> counts, names: lfm_name -> shown name (also other keys, e.g. albums with noun 'albums')"""
    ranked = sorted([u for u in per_user if sum(per_user[u]) > 0], key=lambda u: (-sum(per_user[u]), str(names.get(u, u)).lower()))
    if len(ranked) > maximum + 1: # one more user is shown instead of 'others (1 user)'
        shown, rest = ranked[:maximum], ranked[maximum:]
    else:
        shown, rest = ranked, []
    result = [(names.get(u, u), per_user[u]) for u in shown]
    if rest:
        length = len(per_user[rest[0]])
        result.append((f"Others ({len(rest)} {noun})", [sum(per_user[u][i] for u in rest) for i in range(length)]))
    return result, bool(rest)



#########################################################################################################
##                                              drawing                                                ##
#########################################################################################################


SCALE       = 2      # drawn at twice the size, then scaled down (smooth edges)
WIDTH       = 1000
PAD         = 32
PLOT_H      = 300
MAX_BAR     = 24
SEGMENT_GAP = 2
SWATCH      = 14 * SCALE # colour square of a legend entry

GRID       = (0x30, 0x30, 0x30)
BASELINE   = (0x47, 0x47, 0x47)
OTHERS     = (0x6e, 0x6e, 0x6e)
SERIES     = [(0x33, 0x8c, 0xed), (0xe7, 0x66, 0x24), (0x00, 0xa8, 0x88), (0xd2, 0x8e, 0x05),
              (0xe2, 0x4d, 0x8b), (0x0a, 0xac, 0x23), (0x98, 0x87, 0xef), (0xeb, 0x62, 0x63)]



def top_rounded(draw, box: list, radius: int, fill) -> None:
    """rectangle with rounded top corners, square at the bottom"""
    if radius < 1:
        draw.rectangle(box, fill=fill)
        return
    try:
        draw.rounded_rectangle(box, radius=radius, fill=fill, corners=(True, True, False, False))
    except TypeError: # Pillow < 9.3: round all corners, then square the bottom ones
        draw.rounded_rectangle(box, radius=radius, fill=fill)
        draw.rectangle([box[0], max(box[1], box[3] - radius), box[2], box[3]], fill=fill)



def legend_text(font, name: str, plays: int, max_width: int) -> tuple[str, int]:
    """'name · plays' of a legend entry and its width: only the name is shortened to fit into max_width, the plays always show"""
    suffix  = f" · {plays:,}"
    name, _ = font.fit(name, max(max_width - font.length(suffix), 0))
    return name + suffix, font.bbox(name + suffix)[2]



def legend_layout(font, series: list[tuple], colours: list[tuple], max_width: int) -> list[list]:
    """legend entries (colour, text, width) wrapped into lines"""
    lines, line, line_width = [], [], 0
    for (name, counts), colour in zip(series, colours):
        text, w = legend_text(font, name, sum(counts), 300 * SCALE)
        entry_w = SWATCH + 8 * SCALE + w + 26 * SCALE
        if line and line_width + entry_w > max_width:
            lines.append(line)
            line, line_width = [], 0
        line.append((colour, text, entry_w))
        line_width += entry_w
    return lines + [line] if line else lines



def draw_legend(draw, font, lines: list[list], top: int) -> None:
    for k, line in enumerate(lines):
        x, y = PAD * SCALE, top + 28 * SCALE * k
        for colour, text, entry_w in line:
            cy = y + 11 * SCALE
            draw.rounded_rectangle([x, cy - SWATCH // 2, x + SWATCH, cy + SWATCH // 2], radius=3 * SCALE, fill=colour)
            font.draw(draw, (x + SWATCH + 8 * SCALE, y), text, TEXT)
            x += entry_w



def draw_bar(draw, x0: int, width: int, segments: list[tuple], y_of) -> None:
    """one stacked bar: segments (value, colour) from the bottom, the top one rounded, a gap of the surface colour between them"""
    x1, bottom = x0 + width - 1, 0
    for k, (value, colour) in enumerate(segments):
        y0, y1 = round(y_of(bottom + value)), round(y_of(bottom))
        y0 = min(y0, y1 - SCALE) # at least one pixel
        if k == len(segments) - 1:
            # (Pillow fails on a radius of more than half the height)
            top_rounded(draw, [x0, y0, x1, y1], min(4 * SCALE, width // 2, (y1 - y0) // 2), colour)
        else:
            draw.rectangle([x0, y0, x1, y1], fill=colour)
        if k > 0 and y1 - y0 > SEGMENT_GAP * SCALE:
            draw.rectangle([x0, y1 - SEGMENT_GAP * SCALE + 1, x1, y1], fill=SURFACE)
        bottom += value



def render(title: str, subtitle: str, plan: dict, series: list[tuple], others: bool = False) -> bytes:
    """PNG of the plays per bucket, series: (name, counts), one series without legend, several stacked
    others: the last series is the rest of the users (grey)"""
    S       = SCALE
    width   = WIDTH * S
    pad     = PAD * S
    unit    = plan["unit"]
    starts  = plan["starts"]
    n       = len(starts)
    totals  = [sum(counts[i] for _, counts in series) for i in range(n)]
    colours = [OTHERS if others and k == len(series) - 1 else SERIES[k % len(SERIES)] for k in range(len(series))]

    font = {name: FontStack(size * S) for name, size in [("title", 26), ("subtitle", 16), ("axis", 13), ("value", 14), ("legend", 15), ("footer", 13)]}

    # y axis: nice steps, labels to the left
    step   = nice_step(max(totals, default=0))
    top    = step * max(1, -(-int(max(totals, default=0) * 1.1) // step)) # (room for the peak's value above its bar)
    ticks  = list(range(0, top + 1, step))
    y_lab  = max(font["axis"].bbox(f"{t:,}")[2] for t in ticks)

    plot_left   = pad + y_lab + 10 * S
    plot_right  = width - pad
    plot_top    = pad + 82 * S
    plot_bottom = plot_top + PLOT_H * S
    slot        = (plot_right - plot_left) / n
    bar_w       = max(S, min(MAX_BAR * S, round(slot * 0.7)))

    def y_of(value: float) -> float:
        return plot_bottom - value / top * (plot_bottom - plot_top)

    # legend and notes decide the height
    legend     = legend_layout(font["legend"], series, colours, width - 2 * pad) if len(series) > 1 else []
    notes      = graph_notes(plan, totals)
    legend_top = plot_bottom + 36 * S
    footer_top = legend_top + (28 * S * len(legend) + 8 * S if legend else 0)
    height     = footer_top + 20 * S * len(notes) + pad - 6 * S

    image = Image.new("RGB", (width, height), SURFACE)
    draw  = ImageDraw.Draw(image)

    # header
    font["title"].draw(draw, (pad, pad - 4 * S), font["title"].fit(title, width - 2 * pad)[0], TEXT)
    font["subtitle"].draw(draw, (pad, pad + 38 * S), font["subtitle"].fit(subtitle, width - 2 * pad)[0], TEXT_2)

    # grid and y labels
    for t in ticks:
        y = round(y_of(t))
        if t > 0:
            draw.line([plot_left, y, plot_right, y], fill=GRID, width=S)
        text = f"{t:,}"
        box  = font["axis"].bbox(text)
        font["axis"].draw(draw, (plot_left - 10 * S - box[2], y - (box[1] + box[3]) / 2), text, TEXT_2)

    # bars
    for i in range(n):
        segments = [(counts[i], colour) for (_, counts), colour in zip(series, colours) if counts[i] > 0]
        draw_bar(draw, round(plot_left + slot * i + (slot - bar_w) / 2), bar_w, segments, y_of)
    draw.line([plot_left, plot_bottom, plot_right, plot_bottom], fill=BASELINE, width=S)

    # peak: its value above the bar (the latest of equal peaks)
    if max(totals, default=0) > 0:
        peak = max(range(n), key=lambda i: (totals[i], i))
        text = f"{totals[peak]:,}"
        box  = font["value"].bbox(text)
        cx   = plot_left + slot * (peak + 0.5)
        x    = min(max(cx - box[2] / 2, plot_left), plot_right - box[2])
        y    = y_of(totals[peak]) - box[3] - 4 * S
        draw.rectangle([x - 4 * S, y + box[1] - 2 * S, x + box[2] + 4 * S, y + box[3] + 2 * S], fill=SURFACE) # (no gridline through the value)
        font["value"].draw(draw, (x, y), text, TEXT)

    # x labels: every k-th bucket, so that they don't collide
    labels = [label(start, unit) for start in starts]
    widest = max(font["axis"].bbox(text)[2] for text in labels) + 14 * S
    every  = max(1, -(-widest // max(slot, 1)))
    for i in range(0, n, int(every)):
        w  = font["axis"].bbox(labels[i])[2]
        cx = plot_left + slot * (i + 0.5)
        x  = min(max(cx - w / 2, plot_left - y_lab), plot_right - w)
        font["axis"].draw(draw, (x, plot_bottom + 8 * S), labels[i], TEXT_2)
        draw.line([round(cx), plot_bottom, round(cx), plot_bottom + 4 * S], fill=BASELINE, width=S)

    draw_legend(draw, font["legend"], legend, legend_top)
    for k, text in enumerate(notes):
        font["footer"].draw(draw, (pad, footer_top + 20 * S * k), text, TEXT_2)

    image  = image.resize((width // S, height // S), Image.LANCZOS)
    output = io.BytesIO()
    image.save(output, "PNG", optimize=True)
    return output.getvalue()

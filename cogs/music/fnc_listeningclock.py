import asyncio
import datetime
import discord
import io
import math
import pytz
import re
import sqlite3

from cogs.music.fnc_chart     import ChartFunctions    as fnc_ch
from cogs.music.fnc_scrobble_user import UserStatsFunctions as fnc_us
from cogs.music.fnc_scrobble_user import MINUTE_WORDS, UNKNOWN_LENGTH
from cogs.music.utl_music     import MusicUtils        as utl_m
from cogs.music.utl_scrobbles import MIN_VALID_TIME
from cogs.general.fnc_location import LocationFunctions as fnc_loc
from cogs.utils.utl_discord   import DiscordUtils      as utl_d
from cogs.utils.utl_fonts     import FontStack
from cogs.utils.utl_general   import GeneralUtils      as utl_g
from cogs.utils.utl_simple    import SimpleUtils       as utl_s
from cogs.utils.utl_time      import DAY
try:
    from PIL import Image, ImageDraw
except ImportError:
    Image = None # the command is turned off without Pillow (check of the image charts)
try:
    from timezonefinder import TimezoneFinder
except ImportError:
    TimezoneFinder = None

# LISTENING CLOCK: scrobbles per hour of the day (radial bar chart) of a user, from the local scrobble database
# the hours are local time of the user's saved location (weather command): with the optional package timezonefinder the
# location's time zone (incl. daylight saving time), otherwise the location's current UTC offset from OpenWeatherMap, else UTC
# `split`: two clocks, monday to friday and the weekend, `split4`: four clocks, monday to thursday, friday, saturday, sunday,
# all scaled by scrobbles per day so that they are comparable
# day start: scrobbles before this local hour count to the previous day for the split (listening until 2 am friday night is
# friday, not the weekend), they stay at their real hour on the clock
# `minutes`: weighted by listening time (track lengths, UNKNOWN_LENGTH if unknown) instead of scrobbles, a track that runs into the
# next hour is split: each hour gets the part played in it (a scrobble's time is the start of the track); a track lasts at most until
# the next scrobble (skipped tracks, scrobbles at the same time count only once)

DEFAULT_DAYS      = 28
DEFAULT_DAY_START = 4
MAX_DAY_START     = 12
SCALE             = 2    # drawn at twice the size, then scaled down (smooth edges)
BUCKET            = 900  # scrobbles are counted per 15 minutes (UTC offsets are multiples of 15 minutes)
SPLIT_WORDS       = ["split", "split2", "weekend", "weekends", "weekday", "weekdays", "workdays"]
SPLIT4_WORDS      = ["split4", "4split"]

# clocks per split: (title, weekdays with 0 = monday)
SPLITS = {1: [("", range(7))],
          2: [("Monday – Friday", range(0, 5)), ("Saturday & Sunday", range(5, 7))],
          4: [("Monday – Thursday", range(0, 4)), ("Friday", [4]), ("Saturday", [5]), ("Sunday", [6])]}

# time zone abbreviations: the summer and winter names of a region use the same zone (with its daylight saving time),
# ambiguous ones have their most common meaning: IST india, CST/CDT US central, AST/ADT atlantic, BST british summer time
ZONE_ABBREVIATIONS = {
    "CET": "CET", "CEST": "CET", "MET": "CET", "MEST": "CET", "EET": "EET", "EEST": "EET", "WET": "WET", "WEST": "WET",
    "BST": "Europe/London", "IST": "Asia/Kolkata", "MSK": "Europe/Moscow", "TRT": "Europe/Istanbul",
    "EST": "America/New_York", "EDT": "America/New_York", "CST": "America/Chicago", "CDT": "America/Chicago",
    "MST": "America/Denver", "MDT": "America/Denver", "PST": "America/Los_Angeles", "PDT": "America/Los_Angeles",
    "AKST": "America/Anchorage", "AKDT": "America/Anchorage", "HST": "Pacific/Honolulu", "AST": "America/Halifax", "ADT": "America/Halifax",
    "NST": "America/St_Johns", "NDT": "America/St_Johns", "BRT": "America/Sao_Paulo", "ART": "America/Argentina/Buenos_Aires",
    "JST": "Asia/Tokyo", "KST": "Asia/Seoul", "HKT": "Asia/Hong_Kong", "SGT": "Asia/Singapore", "PHT": "Asia/Manila",
    "WIB": "Asia/Jakarta", "ICT": "Asia/Bangkok", "PKT": "Asia/Karachi",
    "SAST": "Africa/Johannesburg", "CAT": "Africa/Maputo", "EAT": "Africa/Nairobi", "WAT": "Africa/Lagos",
    "AEST": "Australia/Sydney", "AEDT": "Australia/Sydney", "ACST": "Australia/Adelaide", "ACDT": "Australia/Adelaide",
    "AWST": "Australia/Perth", "NZST": "Pacific/Auckland", "NZDT": "Pacific/Auckland"}
UTC_WORDS = ["UTC", "GMT", "Z", "ZULU", "UCT"]

# `--tz CET`, `--daystart 6`, `--split 4` (also with `:` or `=`), taken out of the text before it is split into arguments
FLAG_PATTERN   = re.compile(r"--(tz|timezone|zone|daystart|day-start|day_start)(?:\s*[:=]\s*|\s+)([^\s,;]+)", re.IGNORECASE)
SPLIT_PATTERN  = re.compile(r"(?<![\w-])(?:--split|split)(?:\s*[:=]\s*|\s+)?([24])\b(?!\s*[a-z])|(?<![\w-])--split\b", re.IGNORECASE)
OFFSET_PATTERN = re.compile(r"(?:UTC|GMT)?\s*([+-])\s*(\d{1,2})(?::?(\d{2}))?", re.IGNORECASE)

# colours
BACKGROUND = (0, 0, 0)
WEDGE      = (30, 31, 35)
TEXT       = (255, 255, 255)
SUBTEXT    = (165, 168, 176)
RULE       = (60, 62, 68)
BAR_LOW    = (165, 28, 42)
BAR_HIGH   = (255, 122, 138)

TZ_FINDER = {} # the TimezoneFinder instance, created on first use



class ListeningClockFunctions():

    #########################################################################################################
    ##                                            arguments                                                ##
    #########################################################################################################


    def day_start(value: str):
        """hour 0-12 from e.g. `6`, `06:00`, `6am`, `6h`, None if invalid"""
        found = re.fullmatch(r"(\d{1,2})(?::00)?\s*(?:h|am)?", value.strip().lower())
        if found is None or int(found.group(1)) > MAX_DAY_START:
            return None
        return int(found.group(1))



    def take_flags(text: str, args: dict) -> str:
        """`--tz <zone>`, `--daystart <hour>` and `--split <2|4>` / `split: 4` into args, returns the rest of the text"""
        def flag(found):
            name, value = found.group(1).lower(), found.group(2)
            if name in ["tz", "timezone", "zone"]:
                args.setdefault("tz", "UTC" if value.lower() in ["utc", "gmt"] else value)
            elif "daystart" not in args:
                args["daystart"] = ListeningClockFunctions.day_start(value)
                if args["daystart"] is None:
                    args["error"] = f"The day start must be an hour from 0 to {MAX_DAY_START}, e.g. `--daystart 6` (0 = midnight)."
            return " "

        def split(found):
            args.setdefault("split", int(found.group(1) or 2))
            return " "

        text = FLAG_PATTERN.sub(flag, text)
        return SPLIT_PATTERN.sub(split, text)



    def parse_args(text: str) -> dict:
        """user mention/ID, time (like the charts: `month`, `time: 2023`, `time: 3 months`), `split` (2 clocks) or `split4` (4 clocks),
        time zone `tz: Europe/Berlin`, `--tz CET`, `--tz UTC+2` or `utc`, day start `--daystart 6` / `daystart: 0`, `minutes` (listening time)"""
        now  = utl_s.utcnow()
        args = {}
        text = ListeningClockFunctions.take_flags(text, args)
        if any(sep in text for sep in [": ", ",", ";", "="]):
            parts = text.replace(";", ",").split(",")
        else:
            parts = text.split()

        for raw in parts:
            raw = raw.strip()
            user_id = utl_s.user_id(raw)
            if user_id is not None and "user" not in args:
                args["user"] = user_id
                continue
            arg = utl_s.alphanum(raw)
            if not arg:
                continue

            unified = raw.replace("=", ":")
            name, _, value = unified.partition(":") if ":" in unified else unified.partition(" ")
            name = name.strip().lower().lstrip("-")
            if name in ["tz", "timezone", "zone"] and value.strip() and "tz" not in args:
                args["tz"] = value.strip()
            elif name in ["daystart", "day start", "day-start", "day_start"] and value.strip() and "daystart" not in args:
                args["daystart"] = ListeningClockFunctions.day_start(value)
                if args["daystart"] is None:
                    args["error"] = f"The day start must be an hour from 0 to {MAX_DAY_START}, e.g. `--daystart 6` (0 = midnight)."
            elif arg in ["utc", "gmt"] and "tz" not in args:
                args["tz"] = "UTC"
            elif re.fullmatch(r"(?:utc|gmt)[+-]\d{1,2}(?::?\d{2})?", raw.lower()) and "tz" not in args:
                args["tz"] = raw # e.g. `utc+2` without argument name
            elif arg.startswith("user") and utl_s.user_id(arg[4:]) is not None and "user" not in args:
                args["user"] = int(arg[4:])
            elif arg in MINUTE_WORDS:
                args["minutes"] = True
            elif arg in SPLIT_WORDS and "split" not in args:
                args["split"] = 2
            elif arg in SPLIT4_WORDS and "split" not in args:
                args["split"] = 4
            elif arg.startswith(("time", "from")) and len(arg) > 4 and "timecut" not in args:
                fnc_ch.parse_time(raw, arg[4:], now, args)
            elif "timecut" not in args and fnc_ch.timeframe_start(now, arg) is not None:
                args["timecut"] = fnc_ch.timeframe_start(now, arg)
            elif "timecut" not in args:
                fnc_ch.parse_time(f"time: {raw}", arg, now, args) # e.g. `3 months` without argument name

        if "timecut" not in args:
            args["timecut"]     = now - DEFAULT_DAYS * DAY
            args["timedisplay"] = "past 4 weeks"
        args.setdefault("timeend", now + 1)
        args.setdefault("timedisplay", "")
        args.setdefault("split", 1)
        args.setdefault("minutes", False)
        args.setdefault("tz", None)
        if args.get("daystart") is None:
            args["daystart"] = DEFAULT_DAY_START
        return args



    #########################################################################################################
    ##                                            time zone                                                ##
    #########################################################################################################


    def offset_string(seconds: int) -> str:
        sign = "+" if seconds >= 0 else "-"
        seconds = abs(int(seconds))
        return f"{sign}{seconds // 3600:02d}:{(seconds % 3600) // 60:02d}"



    def saved_coordinates(user_id: int):
        """(latitude, longitude) of the user's saved location (weather command), None if not set"""
        conU = sqlite3.connect('databases/userdata.db')
        try:
            found = conU.cursor().execute("SELECT latitude, longitude FROM location WHERE user_id = ?", (user_id,)).fetchone()
        except sqlite3.OperationalError:
            return None
        if found is None:
            return None
        try:
            return float(found[0]), float(found[1])
        except (TypeError, ValueError):
            return None



    def zone_by_coordinates(latitude: float, longitude: float):
        """pytz time zone at these coordinates (timezonefinder), None if not possible"""
        if TimezoneFinder is None:
            return None
        try:
            if "finder" not in TZ_FINDER:
                TZ_FINDER["finder"] = TimezoneFinder()
            name = TZ_FINDER["finder"].timezone_at(lng=longitude, lat=latitude)
            return pytz.timezone(name) if name else None
        except Exception as e:
            utl_s.debug(f"Error while finding the time zone of coordinates: {e}")
            return None



    async def offset_by_coordinates(ctx, latitude: float, longitude: float):
        """current UTC offset in seconds at these coordinates (OpenWeatherMap), None if not possible"""
        api_key = fnc_loc.api_key()
        if not api_key:
            return None
        try:
            rjson = await fnc_loc.api_get(ctx, 'https://api.openweathermap.org/data/2.5/weather', {'lat': latitude, 'lon': longitude, 'appid': api_key, 'format': 'json'})
            return int(rjson['timezone'])
        except Exception as e:
            utl_s.debug(f"Error while fetching the UTC offset of a location: {e}")
            return None



    def resolve_zone(requested: str):
        """(tzinfo, name for the image) of a time zone argument, raises ValueError if unknown
        abbreviations (CET, EST, ...), fixed offsets (UTC+2, GMT-5:30, +0530) or IANA names in any case (europe/berlin)"""
        text = requested.strip()
        upper = text.upper()
        if upper in UTC_WORDS:
            return pytz.UTC, "UTC"
        if upper in ZONE_ABBREVIATIONS:
            zone = pytz.timezone(ZONE_ABBREVIATIONS[upper])
            # e.g. 'EST · America/New_York', just 'CET' for CET/CEST (pytz zone with the EU rules)
            return zone, (f"{upper} · {zone.zone}" if "/" in zone.zone else zone.zone)

        found = OFFSET_PATTERN.fullmatch(text)
        if found is not None:
            sign, hours, minutes = found.group(1), int(found.group(2)), int(found.group(3) or 0)
            seconds = (hours * 3600 + minutes * 60) * (1 if sign == "+" else -1)
            if minutes < 60 and abs(seconds) <= 14 * 3600:
                if seconds == 0:
                    return pytz.UTC, "UTC"
                return datetime.timezone(datetime.timedelta(seconds=seconds)), f"UTC{ListeningClockFunctions.offset_string(seconds)}"

        try:
            zone = pytz.timezone(text.replace(" ", "_")) # pytz looks up the names regardless of case
        except (pytz.UnknownTimeZoneError, ValueError):
            raise ValueError(f"Unknown time zone `{utl_s.shorten(requested, 50)}`. Use e.g. `--tz Europe/Berlin`, `--tz CET` or `--tz UTC+2`.")
        return zone, ("UTC" if zone.zone in ["UTC", "Etc/UTC"] else zone.zone)



    async def user_timezone(ctx, user_id: int, requested: str):
        """(tzinfo, name for the image), raises ValueError for an unknown requested time zone
        requested: time zone argument (None: by the user's saved location)"""
        if requested:
            return ListeningClockFunctions.resolve_zone(requested)

        coordinates = await asyncio.to_thread(ListeningClockFunctions.saved_coordinates, user_id)
        if coordinates is None:
            return pytz.UTC, "UTC"
        zone = await asyncio.to_thread(ListeningClockFunctions.zone_by_coordinates, *coordinates)
        if zone is not None:
            return zone, zone.zone
        offset = await ListeningClockFunctions.offset_by_coordinates(ctx, *coordinates)
        if offset is not None:
            return datetime.timezone(datetime.timedelta(seconds=offset)), f"UTC{ListeningClockFunctions.offset_string(offset)}"
        return pytz.UTC, "UTC"



    def zone_label(tz, name: str, start: int, end: int) -> str:
        """e.g. 'Europe/Berlin (UTC+01:00)', 'Europe/Berlin (UTC+01:00/+02:00)' if daylight saving time changed in the timeframe"""
        if name.startswith("UTC"):
            return name
        offsets = []
        for t in [start, (start + end) // 2, end]:
            offset = int(datetime.datetime.fromtimestamp(t, tz).utcoffset().total_seconds())
            if offset not in offsets:
                offsets.append(offset)
        offsets.sort()
        return f"{name} (UTC{'/'.join(ListeningClockFunctions.offset_string(o) for o in offsets)})"



    #########################################################################################################
    ##                                             data                                                    ##
    #########################################################################################################


    def hour_grid(lfm_name: str, timecut: int, timeend: int, tz, day_start: int = DEFAULT_DAY_START):
        """(scrobbles per weekday (0 = monday) and local hour as 7x24 list, first and last scrobble time), None if no scrobbles
        scrobbles before the day start hour count to the previous weekday (at their real hour)"""
        conFm = utl_m.fm_connection()
        curFm = conFm.cursor()
        condition = f"lfm_name = ? AND utc_time >= ? AND utc_time < ? AND utc_time >= {MIN_VALID_TIME}"
        params    = [lfm_name, timecut, timeend]
        first, last = curFm.execute(f"SELECT MIN(utc_time), MAX(utc_time) FROM scrobbles WHERE {condition}", params).fetchone()
        if first is None:
            return None

        grid = [[0] * 24 for _ in range(7)]
        for bucket, count in curFm.execute(f"SELECT utc_time / {BUCKET}, COUNT(*) FROM scrobbles WHERE {condition} GROUP BY utc_time / {BUCKET}", params):
            local = datetime.datetime.fromtimestamp(int(bucket) * BUCKET, tz)
            grid[ListeningClockFunctions.weekday(local, day_start)][local.hour] += count
        return grid, int(first), int(last)



    def weekday(local: datetime.datetime, day_start: int) -> int:
        """weekday (0 = monday) of a local time, before the day start hour the day before"""
        return local.weekday() if local.hour >= day_start else (local.weekday() - 1) % 7



    def hour_parts(start: int, seconds: float, tz) -> list[tuple]:
        """[(local start time, seconds)] of a track played from start for seconds, split at the local hour boundaries"""
        parts = []
        while seconds > 0:
            local = datetime.datetime.fromtimestamp(start, tz)
            piece = min(seconds, 3600 - local.minute * 60 - local.second)
            parts.append((local, piece))
            start   += piece
            seconds -= piece
        return parts



    def minute_grid(lfm_name: str, timecut: int, timeend: int, tz, day_start: int = DEFAULT_DAY_START):
        """like hour_grid but minutes of listening time per weekday and local hour: (grid, first, last, scrobbles, scrobbles with known track length)
        each scrobble lasts its track length from its time (UNKNOWN_LENGTH if not known), at most until the user's next scrobble
        (skipped tracks, several scrobbled at the same second), split across the hours it runs into"""
        conFm = utl_m.fm_connection()
        curFm = conFm.cursor()
        rows  = curFm.execute(f"""SELECT utc_time, artist_key, album_key, track_key FROM scrobbles
                                  WHERE lfm_name = ? AND utc_time >= ? AND utc_time < ? AND utc_time >= {MIN_VALID_TIME}
                                  ORDER BY utc_time""", (lfm_name, timecut, timeend)).fetchall()
        if not rows:
            return None
        after   = curFm.execute("SELECT MIN(utc_time) FROM scrobbles WHERE lfm_name = ? AND utc_time >= ?", (lfm_name, max(timeend, MIN_VALID_TIME))).fetchone()[0]
        starts  = [int(row[0]) for row in rows] + ([int(after)] if after is not None else [])
        lengths = fnc_us.track_lengths(curFm, list({str(row[1] or "") for row in rows}))
        grid, known = [[0] * 24 for _ in range(7)], 0
        for i, (utc_time, artist_key, album_key, track_key) in enumerate(rows):
            seconds = fnc_us.length_of(lengths, artist_key, album_key, track_key)
            known  += 1 if seconds else 0
            played  = seconds or UNKNOWN_LENGTH
            if i + 1 < len(starts):
                played = min(played, starts[i + 1] - starts[i])
            for local, piece in ListeningClockFunctions.hour_parts(starts[i], played, tz):
                grid[ListeningClockFunctions.weekday(local, day_start)][local.hour] += piece / 60
        return grid, starts[0], starts[len(rows) - 1], len(rows), known



    def weekday_counts(start: int, end: int, tz, day_start: int = DEFAULT_DAY_START) -> list[int]:
        """number of each weekday (0 = monday) from the day of start to the day of end (both included)
        a day lasts from the day start hour to the next day's day start hour (local time)"""
        shift = datetime.timedelta(hours=day_start)
        day   = (datetime.datetime.fromtimestamp(start, tz) - shift).date()
        last  = (datetime.datetime.fromtimestamp(end, tz) - shift).date()
        total = (last - day).days + 1
        counts = [total // 7] * 7
        for k in range(total % 7):
            counts[(day.weekday() + k) % 7] += 1
        return counts



    def panels(grid: list, groups: list, days: list[int]) -> list[dict]:
        """per clock: title, scrobbles per hour, values for the bars (per day if more than one clock), total
        groups: (title, weekdays) per clock, e.g. SPLITS[2]"""
        split  = len(groups) > 1
        result = []
        for title, weekdays in groups:
            hours   = [sum(grid[d][h] for d in weekdays) for h in range(24)]
            n_days  = max(sum(days[d] for d in weekdays), 1)
            values  = [count / n_days for count in hours] if split else hours
            result.append({"title": title, "hours": hours, "values": values, "total": sum(hours), "days": n_days})
        return result



    #########################################################################################################
    ##                                             image                                                   ##
    #########################################################################################################


    def colour(fraction: float) -> tuple:
        fraction = min(max(fraction, 0), 1)
        return tuple(round(a + (b - a) * fraction) for a, b in zip(BAR_LOW, BAR_HIGH))



    def hour_text(hour: int) -> str:
        return f"{hour:02d}:00 – {(hour + 1) % 24:02d}:00"



    def draw_clock(draw, center: tuple, r_out: int, r_in: int, values: list, maximum: float, label_font) -> None:
        cx, cy = center
        S = SCALE
        box = lambda r: [cx - r, cy - r, cx + r, cy + r]
        # background wedges, then the bars (each hour a 15° wedge, 00 at the top, clockwise)
        draw.ellipse(box(r_out), fill=WEDGE)
        for hour, value in enumerate(values):
            if value <= 0 or maximum <= 0:
                continue
            fraction = value / maximum
            radius   = max(r_in + (r_out - r_in) * fraction, r_in + 3 * S)
            start    = -90 + hour * 15
            draw.pieslice(box(round(radius)), start, start + 15, fill=ListeningClockFunctions.colour(fraction))
        # gaps between the hours
        for hour in range(24):
            angle = math.radians(-90 + hour * 15)
            draw.line([(cx, cy), (cx + (r_out + 2) * math.cos(angle), cy + (r_out + 2) * math.sin(angle))], fill=BACKGROUND, width=2 * S)
        draw.ellipse(box(r_in), fill=BACKGROUND)
        # hour labels inside
        for hour, (dx, dy) in [(0, (0, -1)), (6, (1, 0)), (12, (0, 1)), (18, (-1, 0))]:
            r = r_in * 0.62
            draw.text((cx + dx * r, cy + dy * r), f"{hour:02d}", font=label_font, fill=SUBTEXT, anchor="mm")



    def amount_text(amount: float, minutes: bool) -> str:
        """scrobbles as number, minutes as '45 min' / '6.5 h'"""
        return fnc_us.listening_text(amount) if minutes else str(round(amount))



    def render(name: str, subtitle: str, zone: str, clocks: list[dict], note: str = "", minutes: bool = False) -> bytes:
        """one clock, two next to each other or four in a 2x2 grid; note: small lines (separated by newlines) under the time zone (e.g. the day start)
        minutes: the values are minutes of listening time"""
        S        = SCALE
        split    = len(clocks) > 1
        columns  = 2 if len(clocks) == 4 else len(clocks)
        rows     = math.ceil(len(clocks) / columns)
        margin   = 30 * S
        notes    = [line for line in note.split("\n") if line]
        header   = (125 + 24 * len(notes)) * S
        panel_w  = 720 * S
        title_h  = 50 * S if split else 0
        clock_h  = 380 * S
        gap      = 20 * S
        row_h    = title_h + clock_h
        width    = 2 * margin + columns * panel_w + (columns - 1) * gap
        height   = header + rows * row_h + (rows - 1) * gap + margin

        image = Image.new("RGB", (width, height), BACKGROUND)
        draw  = ImageDraw.Draw(image)
        title_font  = FontStack(30 * S)
        sub_font    = FontStack(17 * S)
        label_font  = FontStack(13 * S).primary
        stat_label  = FontStack(17 * S)
        stat_value  = FontStack(30 * S)
        panel_font  = FontStack(21 * S)

        # header: title, user and timeframe, time zone
        draw.text((margin, 22 * S), "LISTENING CLOCK", font=title_font.primary, fill=TEXT, stroke_width=S, stroke_fill=TEXT)
        line, _ = sub_font.fit(f"{name}  ·  {subtitle}", width - 2 * margin)
        sub_font.draw(draw, (margin, 66 * S), line, SUBTEXT)
        sub_font.draw(draw, (margin, 90 * S), f"Timezone: {zone}", SUBTEXT)
        note_font = FontStack(14 * S)
        for k, line in enumerate(notes):
            line, _ = note_font.fit(line, width - 2 * margin)
            note_font.draw(draw, (margin, (116 + 24 * k) * S), line, SUBTEXT)
        draw.line([(margin, header - 10 * S), (width - margin, header - 10 * S)], fill=RULE, width=S)

        # split: the same scale for all clocks (scrobbles per day)
        maximum = max(max(clock["values"]) for clock in clocks)
        for k, clock in enumerate(clocks):
            left = margin + (k % columns) * (panel_w + gap)
            top  = header + (k // columns) * (row_h + gap)
            if split:
                panel_font.draw(draw, (left, top + 8 * S), clock["title"], TEXT)
                top += title_h
            r_out  = 170 * S
            center = (left + r_out + 20 * S, top + clock_h // 2)
            ListeningClockFunctions.draw_clock(draw, center, r_out, 55 * S, clock["values"], maximum if split else max(clock["values"]), label_font)

            busiest = max(range(24), key=lambda h: clock["hours"][h])
            amount  = lambda value: ListeningClockFunctions.amount_text(value, minutes)
            what    = "Listening time" if minutes else "Scrobbles"
            stats   = [("Busiest hour", ListeningClockFunctions.hour_text(busiest) if clock["total"] else "–"),
                       (f"{what} in busiest hour", amount(clock["hours"][busiest])),
                       (f"{what} in total", amount(clock["total"]))]
            if split:
                per_day = amount(clock["values"][busiest]) if minutes else f"{clock['values'][busiest]:.1f}"
                stats[1] = (stats[1][0], f"{stats[1][1]}  ({per_day}/day)")
            x = center[0] + r_out + 45 * S
            y = center[1] - len(stats) * 72 * S // 2
            for label, value in stats:
                stat_label.draw(draw, (x, y), label, TEXT)
                draw.text((x, y + 24 * S), value, font=stat_value.primary, fill=TEXT, stroke_width=S // 2, stroke_fill=TEXT)
                y += 72 * S

        image = image.resize((width // S, height // S), Image.LANCZOS)
        output = io.BytesIO()
        image.save(output, "PNG")
        return output.getvalue()



    #########################################################################################################
    ##                                            command                                                  ##
    #########################################################################################################


    async def listening_clock(ctx, text: str) -> None:
        args    = ListeningClockFunctions.parse_args(text)
        user_id = args.get("user", ctx.author.id)
        account = utl_m.lfm_account(user_id)
        if account is None:
            if user_id == ctx.author.id:
                await ctx.send(f"You need to set your lastfm username via `{ctx.bot.prfx}setfm` and import your scrobbles via `{ctx.bot.prfx}u` first.")
            else:
                await ctx.send(f"Could not find a lastfm account of user with ID `{user_id}`.")
            return
        if account[1].startswith("scrobble_banned"):
            await ctx.send("This user is scrobble banned.")
            return
        lfm_name = account[0]
        if "error" in args:
            await ctx.send(args["error"])
            return

        async with ctx.typing():
            try:
                tz, zone_name = await ListeningClockFunctions.user_timezone(ctx, user_id, args["tz"])
            except ValueError as e:
                await ctx.send(str(e))
                return
            day_start = args["daystart"]
            grid_function = ListeningClockFunctions.minute_grid if args["minutes"] else ListeningClockFunctions.hour_grid
            found = await asyncio.to_thread(grid_function, lfm_name, args["timecut"], args["timeend"], tz, day_start)
            if found is None:
                await utl_d.safe_reply(ctx, f"No scrobbles found in this timeframe. {utl_g.emoji('disappointed')}")
                return
            grid, first, last = found[:3]

            # days of the timeframe: from its start (or the first scrobble, e.g. with all time) up to now
            now   = utl_s.utcnow()
            start = max(args["timecut"], first)
            end   = max(min(args["timeend"] - 1, now), last)
            days  = ListeningClockFunctions.weekday_counts(start, end, tz, day_start)
            clocks = ListeningClockFunctions.panels(grid, SPLITS[args["split"]], days)
            notes  = []
            if args["minutes"]:
                scrobbles, known = found[3:]
                notes.append(f"Listening time of {scrobbles:,} scrobbles, track lengths known for {known / scrobbles:.0%} (the others count {UNKNOWN_LENGTH // 60} min)")
            if args["split"] > 1 and day_start:
                notes.append(f"Days start at {day_start:02d}:00 (earlier scrobbles count to the day before)")
            note = "\n".join(notes)

            if args["timedisplay"]:
                subtitle = args["timedisplay"]
            elif args["timecut"] < MIN_VALID_TIME:
                subtitle = "all time"
            else:
                subtitle = f"since {datetime.datetime.fromtimestamp(args['timecut'], tz).strftime('%Y-%m-%d')}"
            if args["minutes"]:
                subtitle += ", listening time"
            zone = ListeningClockFunctions.zone_label(tz, zone_name, start, end)

            try:
                picture = await asyncio.to_thread(ListeningClockFunctions.render, lfm_name, subtitle, zone, clocks, note, args["minutes"])
            except Exception as e:
                utl_s.debug(f"Error while rendering listening clock: {e}")
                await utl_d.safe_reply(ctx, f"Error while creating the listening clock image: {e}")
                return

        await utl_d.safe_reply(ctx, f"**{discord.utils.escape_markdown(lfm_name)}'s listening clock** `[{subtitle}, {zone}]`", file=discord.File(io.BytesIO(picture), filename="listeningclock.png"))

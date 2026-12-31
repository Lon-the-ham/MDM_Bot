import math
import pytz
import re

from calendar import monthrange
from datetime import date, datetime, timedelta, timezone

from cogs.utils.utl_simple import SimpleUtils         as utl_s
from cogs.utils.utl_simple import is_emoji
from cogs.utils.utl_trans  import TransformationUtils as utl_t



DAY = 24*60*60

UNIT_SECONDS = {
    "s": 1, "sec": 1, "secs": 1, "second": 1, "seconds": 1,
    "m": 60, "min": 60, "mins": 60, "minute": 60, "minutes": 60,
    "h": 60*60, "hr": 60*60, "hrs": 60*60, "hour": 60*60, "hours": 60*60,
    "d": DAY, "day": DAY, "days": DAY,
    "w": 7*DAY, "week": 7*DAY, "weeks": 7*DAY,
    "fortnight": 14*DAY, "fortnights": 14*DAY,
    "moon": int(29.5*DAY), "moons": int(29.5*DAY),
    "naive_month": 30*DAY,
    "naive_year": 365*DAY,
}

WEEKDAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"] # index = date.weekday()

MONTH_UNITS = ["mon", "month", "months"]
YEAR_UNITS  = ["y", "year", "years"]
TIME_UNITS  = list(UNIT_SECONDS) + MONTH_UNITS + YEAR_UNITS # all units timeparse understands

# timeframe words of the scrobble commands and charts: seconds back from now, None for all time
TIMEFRAMES = {
    "d": DAY, "day": DAY, "daily": DAY,
    "w": 7*DAY, "week": 7*DAY, "weekly": 7*DAY,
    "f": 14*DAY, "fortnite": 14*DAY, "fortnight": 14*DAY, "fortnightly": 14*DAY, "b": 14*DAY, "biweek": 14*DAY, "biweekly": 14*DAY,
    "m": 30*DAY, "month": 30*DAY, "monthly": 30*DAY,
    "q": 90*DAY, "quarter": 90*DAY, "quarterly": 90*DAY,
    "h": 180*DAY, "half": 180*DAY, "halfyear": 180*DAY, "halfyearly": 180*DAY, "semester": 180*DAY, "semi": 180*DAY,
    "y": 365*DAY, "year": 365*DAY, "yearly": 365*DAY,
    "a": None, "at": None, "all": None, "alltime": None, "all-time": None,
}
# names of the TIMEFRAMES values, the same in every scrobble command (e.g. "Top artists of X (past week)")
TIMEFRAME_NAMES = {DAY: "past 24 hours", 7*DAY: "past week", 14*DAY: "past two weeks", 30*DAY: "past 30 days", 90*DAY: "past quarter",
                   180*DAY: "past half year", 365*DAY: "past year", None: "all time"}
MONTH_NAMES = ["january", "february", "march", "april", "may", "june", "july", "august", "september", "october", "november", "december"]

DECADE = re.compile(r"(\d{2}|\d{3}0)s", re.IGNORECASE)
YEARS  = re.compile(r"([0-9]{4})(?:\s*[-–]\s*([0-9]{4}))?") # 1994, 1990-1999



class TimeUtils():

    def year_bounds(year: int, now: int) -> tuple:
        """(since, until) of a calendar year in UTC: since exclusive (one second before new year), until inclusive (the year's last second, or now for the current year)"""
        start = int(datetime(year, 1, 1, tzinfo=timezone.utc).timestamp())
        end   = int(datetime(year + 1, 1, 1, tzinfo=timezone.utc).timestamp())
        return start - 1, min(end - 1, now)



    def year_of(timestamp: int) -> int:
        """calendar year in UTC"""
        return datetime.fromtimestamp(timestamp, timezone.utc).year



    def decade(word: str):
        """(first, last year) of '90s', '1990s' or '20s' (2020s), None for other words"""
        found = DECADE.fullmatch(word)
        if not found or not found.group(1).endswith("0"):
            return None
        start = int(found.group(1))
        if start < 100:
            start += 2000 if start <= 20 else 1900
        return start, start + 9



    def release_years(value: str) -> tuple[int, int]:
        """(first, last year) of '90s', '1994' or '1990-1999', raises ValueError with a message for the user"""
        found = TimeUtils.decade(value)
        if found:
            return found
        found = YEARS.fullmatch(value)
        if not found or int(found.group(2) or found.group(1)) < int(found.group(1)):
            raise ValueError("The release years need to be a year, a range or a decade, e.g. `1994`, `1990-1999` or `90s`.")
        return int(found.group(1)), int(found.group(2) or found.group(1))



    def clock_time(text: str):
        """(hour, minute) of '<hour>:<minute>' (24h), None if invalid"""
        hour, _, minute = str(text).partition(":")
        if utl_s.represents_integer(hour) and utl_s.represents_integer(minute) and 0 <= int(hour) <= 23 and 0 <= int(minute) <= 59:
            return int(hour), int(minute)
        return None



    def time_zone_name(text: str):
        """name of the time zone in its usual spelling (europe/berlin -> Europe/Berlin), None if unknown"""
        try:
            return pytz.timezone(text).zone
        except pytz.UnknownTimeZoneError:
            return None



    def weekday_number(word: str):
        """0 (monday) to 6 (sunday) of a weekday name or its start of at least 2 letters ('fri', 'thurs', 'su'), None if it isn't one"""
        word = str(word).strip().lower().rstrip(".")
        if len(word) < 2:
            return None
        found = [i for i, day in enumerate(WEEKDAYS) if day.startswith(word)]
        return found[0] if len(found) == 1 else None



    #########################################################################################################
    ##                                       date arithmetic                                               ##
    #########################################################################################################


    def reference_date(from_timestamp=None) -> date:
        if from_timestamp is not None and str(from_timestamp).strip() != "":
            return datetime.fromtimestamp(int(from_timestamp), timezone.utc).date()
        return datetime.now(timezone.utc).date()



    def strip_ordinal(s: str) -> str:
        s = str(s).lower().strip()
        if s.endswith(("st", "nd", "rd", "th")) and utl_s.represents_integer(s[:-2]):
            return s[:-2]
        return s



    def months_to_seconds(number_of_months: int, day_of_month=None, from_timestamp=None) -> int:
        """seconds until the date number_of_months later (on day_of_month: integer, 'last' or None for same day)"""
        today = TimeUtils.reference_date(from_timestamp)

        if day_of_month is None or str(day_of_month).strip() == "":
            day_of_month = today.day
        elif str(day_of_month).lower().strip() == "last":
            day_of_month = 31
        else:
            day_of_month = int(day_of_month)

        newyear  = today.year + ((today.month + int(number_of_months) - 1) // 12)
        newmonth = ((today.month + int(number_of_months) - 1) % 12) + 1
        newday   = min(day_of_month if 0 < day_of_month < 32 else today.day, monthrange(newyear, newmonth)[1])

        return (date(newyear, newmonth, newday) - today).days * DAY



    def years_to_seconds(amount_of_years: int, month_of_year=None, day_of_month=None, from_timestamp=None) -> int:
        """seconds until the date amount_of_years later (optionally on given month/day)"""
        today = TimeUtils.reference_date(from_timestamp)
        year  = today.year + int(amount_of_years)
        month = int(month_of_year) if month_of_year not in [None, ""] else today.month
        day   = int(day_of_month)  if day_of_month  not in [None, ""] else (today.day if month_of_year in [None, ""] else 1)
        day   = min(day, monthrange(year, month)[1]) # e.g. 29th of February

        return (date(year, month, day) - today).days * DAY



    def recurring_time_to_seconds(text: str, from_timestamp=None) -> int:
        """seconds to add to from_timestamp to arrive at next occurrence

        possible text parameters:
            > daily, weekly, fortnightly, biweekly
            > monthly, monthly on 17th, monthly on last
            > yearly, yearly march 5th, yearly on march 5th
            > every 2nd day, every 3 weeks, every 4th month, every 1st month on last
        """
        words = text.lower().strip().split()
        if len(words) == 0:
            raise ValueError("empty time interval")

        def day_of_month(word: str):
            """'last' or 1-31, otherwise ValueError (instead of silently using the day of the previous occurrence)"""
            day = TimeUtils.strip_ordinal(word)
            if day == "last" or (utl_s.represents_integer(day) and 1 <= int(day) <= 31):
                return day
            raise ValueError(f"invalid day of month: {word}")

        def months_on_day(amount: int, day_word: str) -> int:
            """seconds to the given day this month if it's still ahead (as with 'yearly on ...'), otherwise to that day amount months later"""
            day_arg = day_of_month(day_word)
            today   = TimeUtils.reference_date(from_timestamp)
            day     = min(31 if day_arg == "last" else int(day_arg), monthrange(today.year, today.month)[1])
            if day > today.day:
                return (day - today.day) * DAY
            return TimeUtils.months_to_seconds(amount, day_arg, from_timestamp)

        # single words
        if words == ["daily"]:
            return DAY
        if words == ["weekly"]:
            return 7*DAY
        if words in [["fortnightly"], ["biweekly"]]:
            return 14*DAY

        # 'monthly (on) <day>'
        if words[0] == "monthly":
            if len(words) == 1:
                return TimeUtils.months_to_seconds(1, None, from_timestamp)
            day_words = words[2:] if words[1] == "on" else words[1:]
            if len(day_words) == 1:
                return months_on_day(1, day_words[0])

        # 'yearly (on) <month> <day>'
        if words[0] == "yearly":
            if len(words) == 1:
                return TimeUtils.years_to_seconds(1, None, None, from_timestamp)

            date_words = words[2:] if words[1] == "on" else words[1:]
            if len(date_words) == 2 and date_words[0].replace("bre", "ber") in MONTH_NAMES:
                target_month = MONTH_NAMES.index(date_words[0].replace("bre", "ber")) + 1
                target_day   = day_of_month(date_words[1])
                if target_day == "last":
                    target_day = 31
                today        = TimeUtils.reference_date(from_timestamp)
                year         = today.year
                while True:
                    target = date(year, target_month, min(int(target_day), monthrange(year, target_month)[1]))
                    if target > today:
                        return (target - today).days * DAY
                    year += 1

        if words[0] == "every" and len(words) >= 3:
            amount_arg = TimeUtils.strip_ordinal(words[1])
            unit       = words[2].rstrip("s")

            if utl_s.represents_integer(amount_arg) and int(amount_arg) > 0 and unit in ["day", "week", "month"]:
                amount = int(amount_arg)
                if unit == "day" and len(words) == 3:
                    return amount*DAY
                if unit == "week" and len(words) == 3:
                    return amount*7*DAY

                # every x-th month, optionally "on <day>"/"on last"
                if unit == "month" and len(words) == 3:
                    return TimeUtils.months_to_seconds(amount, None, from_timestamp)
                if unit == "month" and len(words) == 5 and words[3] == "on":
                    return months_on_day(amount, words[4])

        raise ValueError(f"could not parse time interval: {text}")



    def anchored_interval(text: str, from_timestamp) -> str:
        """interval with the day (and month) of from_timestamp written out, e.g. 'monthly' -> 'monthly on 31st'
        without it every occurrence takes the day of the previous one, so a reminder on the 31st would drift to the 28th after february"""
        words = text.lower().strip().split()
        day   = TimeUtils.reference_date(from_timestamp)
        if words == ["monthly"] or (len(words) == 3 and words[0] == "every" and words[2].rstrip("s") == "month"):
            return f"{' '.join(words)} on {utl_s.ordinal(day.day)}"
        if words == ["yearly"]:
            return f"yearly on {MONTH_NAMES[day.month - 1]} {utl_s.ordinal(day.day)}"
        return text



    def seconds_to_readable_time(i: int, shortform: bool = False, from_timestamp=None) -> str:
        negative  = (i < 0)
        abs_value = abs(int(i))

        if from_timestamp is None:
            # naive: blocks of 4 years (with one leap day), then years of 365 and months of 30 days
            quadyears, rest = divmod(abs_value, 4 * UNIT_SECONDS["naive_year"] + DAY)
            amounts = []
            for unit in ["naive_year", "naive_month", "day", "hour", "minute"]:
                amount, rest = divmod(rest, UNIT_SECONDS[unit])
                amounts.append(amount)
            years, months, days, hours, minutes = amounts
            years  += 4 * quadyears
            seconds = rest

        else:
            # relative to calendar
            ts      = int(from_timestamp)
            delta   = timedelta(seconds = abs_value)
            hours   = delta.seconds // 3600
            minutes = (delta.seconds % 3600) // 60
            seconds = delta.seconds % 60

            old_date = datetime.fromtimestamp(ts, timezone.utc).date()
            new_date = old_date + timedelta(days = delta.days)

            def months_later(n: int) -> date:
                """old_date n months later, on the last day of the month if it is shorter (as with months_to_seconds)"""
                year, month = divmod(old_date.month - 1 + n, 12)
                year  += old_date.year
                month += 1
                return date(year, month, min(old_date.day, monthrange(year, month)[1]))

            # whole months that fit, the rest in days (e.g. Jan 31 -> Mar 2: 1 month 2 days)
            total_months = (new_date.year - old_date.year) * 12 + new_date.month - old_date.month
            if months_later(total_months) > new_date:
                total_months -= 1
            days          = (new_date - months_later(total_months)).days
            years, months = divmod(total_months, 12)

        # turning values into text: show the two largest units
        if shortform:
            parts = [(years, "y"), (months, "mon"), (days, "d"), (hours, "h"), (minutes, "min"), (seconds, "s")]
            def label(value, unit): return f"{value}{unit}"
        else:
            parts = [(years, " year"), (months, " month"), (days, " day"), (hours, " hour"), (minutes, " minute"), (seconds, " second")]
            def label(value, unit): return f"{value}{unit}" + ("s" if value != 1 else "")

        nonzero = [index for index, (value, unit) in enumerate(parts) if value > 0]
        if len(nonzero) == 0:
            timetext = label(0, parts[-1][1])
        else:
            first = nonzero[0]
            # years show months and days, everything else shows the next unit
            shown = [first, first+1, first+2] if first == 0 else [first, first+1]
            timetext = ' '.join(label(*parts[index]) for index in shown if index < len(parts) and (index == first or parts[index][0] > 0))

        if negative:
            timetext = ("-" if shortform else "negative ") + timetext

        return timetext



    #########################################################################################################
    ##                                         text parsing                                                ##
    #########################################################################################################


    def separate_num_alph_componentpreserving(s: str) -> list[str]:
        """splits numbers from letters (5hours -> 5 hours), preserves emoji, channels, roles, pings, timestamps and links"""
        final_list = []
        for word in s.strip().split():
            preserve = (
                (word.startswith(("<@", "<#")) and word.endswith(">"))                                  # ping, role, channel
                or (word.startswith("<t:") and word.endswith(">"))                                      # hammer time
                or (word.startswith(("<:", "<a:")) and word.endswith(">"))                             # custom emoji
                or is_emoji(word)                                                                       # default emoji
                or word.startswith(("https://", "<https://")) or (word.startswith("[") and "](https://" in word)  # URL
            )
            if preserve:
                final_list.append(word)
            else:
                final_list += [r.strip() for r in re.split(r'([-+]?\d+\.\d+)|([-+]?\d+)', word) if r is not None and r.strip() != '']

        return final_list



    def timeparse(text: str, from_timestamp=None) -> tuple:
        """parses a leading time period ("5 hours 3 min ...", "for 2 days ...") or end time ("until <unix timestamp> ...")
        returns (seconds or None if no time was found, readable time text, rest of the text)"""
        text = utl_t.remove_role_mentions(text.strip())

        if text == "":
            return None, "indefinite", ""

        # parsed as tokens (5hours -> 5, hours), each remembers its word: the rest of the text is returned as written (e.g. 'buy 2kg rice')
        words     = text.split()
        tokens    = [(token, index) for index, word in enumerate(words) for token in TimeUtils.separate_num_alph_componentpreserving(word)]
        word_list = [token for token, _ in tokens]

        def rest_from(i: int) -> str:
            if i >= len(tokens):
                return ""
            index   = tokens[i][1]
            partial = ''.join(token for token, word_index in tokens[i:] if word_index == index) # the whole word, or its unparsed end
            return ' '.join([partial] + words[index+1:])

        # until <timestamp>
        if word_list[0].lower() == "until":
            if len(word_list) < 2 or not utl_s.represents_integer(word_list[1]):
                return None, "indefinite", text

            now           = int(from_timestamp) if from_timestamp is not None else utl_s.utcnow()
            total_seconds = int(word_list[1]) - now
            return total_seconds, TimeUtils.seconds_to_readable_time(total_seconds, False, from_timestamp), rest_from(2)

        # <value> <unit> pairs

        def is_number(s): return re.fullmatch(r"[-+]?\d+(\.\d+)?", s, re.ASCII) is not None # integer or decimal, e.g. 1.5 hours

        def calendar_seconds(seconds_of, value: float) -> float:
            """seconds of whole months/years from the calendar, a decimal part as that share of the following month/year"""
            whole = math.floor(value)
            return seconds_of(whole) + (value - whole) * (seconds_of(whole + 1) - seconds_of(whole))

        i = 0
        if word_list[0].lower() == "for":
            if len(word_list) > 1 and is_number(word_list[1]):
                i = 1
            else:
                return None, "indefinite", text

        total_seconds = 0
        found_time    = False
        while i + 1 < len(word_list):
            value = word_list[i]
            unit  = word_list[i+1].lower()
            if not is_number(value):
                break
            value = float(value)
            if unit in UNIT_SECONDS:
                total_seconds += value * UNIT_SECONDS[unit]
            elif unit in MONTH_UNITS:
                total_seconds += calendar_seconds(lambda n: TimeUtils.months_to_seconds(n, None, from_timestamp), value)
            elif unit in YEAR_UNITS:
                total_seconds += calendar_seconds(lambda n: TimeUtils.years_to_seconds(n, None, None, from_timestamp), value)
            else:
                break
            found_time = True
            i += 2

        if not found_time:
            return None, "indefinite", text

        total_seconds = round(total_seconds)
        return total_seconds, TimeUtils.seconds_to_readable_time(total_seconds, False, from_timestamp), rest_from(i)



    #########################################################################################################
    ##                                         adaptive links                                              ##
    #########################################################################################################


    def adapt_time(s: str, week_day: int = 6) -> str:
        """parses e.g. month:last_week to the month number of last week

        syntax: arg1:arg2_arg3 with
        arg1: year or month
        arg2: last, this or next
        arg3: week or month
        a week counts as the month/year of its day week_day (0 monday to 6 sunday)
        """
        s = s.lower().strip().replace(" ","")
        date_unit, _, rest              = s.partition(":")
        order_specifier, _, time_frame  = rest.partition("_")
        if s.count(":") != 1 or "_" not in rest:
            raise ValueError("Bracket block in provided link contained invalid syntax.")

        today = TimeUtils.reference_date() # UTC, like the reminder times

        this_week_date = today + timedelta(days = week_day - today.weekday())
        week_dates = {
            "last": this_week_date - timedelta(days = 7),
            "this": this_week_date,
            "next": this_week_date + timedelta(days = 7),
        }
        month_dates = {
            "this": (today.year, today.month),
            "next": (today.year + (1 if today.month == 12 else 0), today.month % 12 + 1),
            "last": (today.year - (1 if today.month == 1 else 0), (today.month - 2) % 12 + 1),
        }

        try:
            if time_frame == "week":
                week_date = week_dates[order_specifier]
                return str({"month": week_date.month, "year": week_date.year}[date_unit])
            if time_frame == "month":
                year, month = month_dates[order_specifier]
                return str({"month": month, "year": year}[date_unit])
        except KeyError:
            pass
        raise ValueError("Issue with provided link: could not parse time")



    def adapt_link(text: str, week_day: int = 6) -> str:
        """replaces bracket blocks like [month:last_week] in a link (week_day: see adapt_time)"""
        new_link = re.sub(r"\[([^\[\]]*)\]", lambda match: TimeUtils.adapt_time(match.group(1), week_day), text)
        if "[" in new_link or "]" in new_link:
            raise ValueError("Provided link still contained left or right brackets after swapping bracket blocks.")

        return new_link

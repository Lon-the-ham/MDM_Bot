import datetime
import re

from dataclasses                            import dataclass
from cogs.music.external.utl_timeline_image import Member, Release, Stint, Timeline, modifier_only, role_group

# EASYTIMELINE: reads the band member timeline of a Wikipedia article (<timeline> markup, mediawiki.org/wiki/Extension:EasyTimeline)
# into the common data model of utl_timeline_image (plan: other/plans/membertimeline_plan.md, section 2.1)
# only what member timelines use: DateFormat, Period, Colors (legend = roles), BarData (names), PlotData (bars), LineData (release lines), Define
#
# a member's bars are cut at every date where something changes: the widest bar there is the main role, narrower ones are further roles (stripes),
# a part where the member only has narrow bars is a limited role (session, stand-in, hiatus)
# a legend with several roles ('Lead_vocals,_bass') gives several roles: the first one colours the bar, the others are stripes (Tom Araya: vocals bar, bass stripe)

FULL_SHARE    = 0.75  # bars at least this share of the widest bar in the timeline are full bars
AUTO_WIDTH    = 20    # bars without 'width:' are at least this wide (EasyTimeline computes their width from the plot area and the number of bars: about a row)
ACTIVE_DAYS   = 400   # a timeline that reaches this close to today, with members till the end, shows an active band
LIVE_WORDS    = re.compile(r"tour|live|session|concert")
RELEASE_WORDS = re.compile(r"album|release|single|compilation|demo|\beps?\b|extended play") # colours of release lines, not of roles
KEY           = re.compile(r"(?<!\S)([A-Za-z]+):")      # attribute name ('bar:', 'from:', ...) at the start or after a space
SECTION       = re.compile(r"^([A-Za-z]+)\s*=\s*(.*)$")  # command line ('PlotData =', 'Period = from:… till:…')
DEFINE        = re.compile(r"^\s*Define\s+(\$\w+)\s*=\s*(.*?)\s*$", re.IGNORECASE)



@dataclass
class Segment:
    bar: str                         # bar id (lower case)
    start: datetime.date
    end: datetime.date | None        # None: till:end
    roles: list[str]                 # roles of the colour's legend ([] if it has none)
    width: float | None              # None: not given (a full bar)
    live: bool
    order: int                       # position in PlotData (later bars are drawn on top)



class EasyTimeline():

    #########################################################################################################
    ##                                              markup                                                 ##
    #########################################################################################################


    def strip_comments(text: str) -> str:
        """without '# …' line comments and '#> … <#' block comments; a '#' inside quotes is text (Ghost: "Ghoul (Air Element) #2")"""
        result, i, quoted = [], 0, False
        while i < len(text):
            char = text[i]
            if char == "#" and not quoted:
                if text.startswith("#>", i):
                    close = text.find("<#", i + 2)
                    i     = len(text) if close < 0 else close + 2
                else:
                    newline = text.find("\n", i)
                    i       = len(text) if newline < 0 else newline
                continue
            if char == '"':
                quoted = not quoted
            elif char == "\n":
                quoted = False
            result.append(char)
            i += 1
        return ''.join(result)



    def sections(markup: str) -> dict[str, list[str]]:
        """lines of each command (lower case name): the rest of the command line, then the indented data lines below it
        '$name' variables of 'Define' lines are replaced (also in later Define lines)"""
        defines, result, current = {}, {}, None
        def replaced(text: str) -> str:
            for name in sorted(defines, key=len, reverse=True): # ('$end2' before '$end')
                text = text.replace(name, defines[name])
            return text
        for line in EasyTimeline.strip_comments(str(markup).replace("\r", "")).split("\n"):
            define = DEFINE.match(line)
            if define:
                defines[define.group(1)] = replaced(define.group(2))
                continue
            line = replaced(line)
            if not line.strip():
                continue
            command = SECTION.match(line) if not line[0].isspace() else None
            if command:
                current = result.setdefault(command.group(1).lower(), [])
                line    = command.group(2)
            if current is not None and line.strip():
                current.append(line.strip())
        return result



    def attributes(line: str) -> dict:
        """'bar:Burton text:"Cliff Burton"' -> {'bar': 'Burton', 'text': 'Cliff Burton'}
        names in lower case; values may contain spaces ('text:Tom Araya') and are unquoted"""
        quotes = [match.span() for match in re.finditer(r'"[^"]*"', line)]
        keys   = [match for match in KEY.finditer(line) if not any(a < match.start() < b for a, b in quotes)]
        result = {}
        for k, match in enumerate(keys):
            value = line[match.end():keys[k+1].start() if k + 1 < len(keys) else len(line)].strip()
            if len(value) >= 2 and value[0] == value[-1] == '"':
                value = value[1:-1]
            result[match.group(1).lower()] = value
        return result



    def text(value: str) -> str:
        """display text: '[[link|name]]' -> 'name', underscores and line/tab marks (~ ^) as spaces"""
        value = re.sub(r"\[\[(?:[^\]|]*\|)?([^\]]*)\]\]", r"\1", str(value))
        value = re.sub(r"\[https?://\S+\s*([^\]]*)\]", r"\1", value)
        return ' '.join(value.replace("_", " ").replace("~", " ").replace("^", " ").split())



    def date(value: str, date_format: str):
        """date of 'mm/dd/yyyy', 'dd/mm/yyyy', 'yyyy' or a decimal year ('1981.5'), None if it isn't one"""
        value = str(value).strip()
        try:
            if "/" in value:
                parts = [int(part) for part in value.split("/")]
                if len(parts) == 3:
                    first, second, year = parts
                    month, day          = (second, first) if date_format.startswith("dd") else (first, second)
                    return datetime.date(year, month, day)
                if len(parts) == 2:
                    return datetime.date(parts[1], parts[0], 1)
                return None
            number = float(value)
            year   = int(number)
            return datetime.date(year, 1, 1) + datetime.timedelta(days=round((number - year) * 365.25))
        except (ValueError, OverflowError):
            return None



    def legend_roles(legend: str) -> list[str]:
        """roles of a colour legend: 'Lead_vocals,_rhythm_guitar' -> ['lead vocals', 'rhythm guitar']
        split at commas (slashes, semicolons), at 'and'/'&' only if every part is a role of its own ('Guitars_and_backing_vocals', not 'Rhythm_and_lead_guitar')
        a part without instrument stays with the next one ('Lead/rhythm_guitar': one role, see role_group)"""
        tokens = re.split(r"([,;/])", EasyTimeline.text(legend).lower())
        parts  = [tokens[0]]
        for separator, token in zip(tokens[1::2], tokens[2::2]):
            if modifier_only(parts[-1]):
                parts[-1] += separator + token
            else:
                parts.append(token)
        roles  = []
        for part in parts:
            pieces = [piece.strip() for piece in re.split(r" and | & ", part) if piece.strip()]
            if len(pieces) > 1 and all(role_group(piece) not in ["other", "unspecified"] for piece in pieces):
                roles += pieces
            elif part.strip():
                roles.append(part.strip())
        return list(dict.fromkeys(roles))



    def line_kind(colour: str, legends: dict):
        """'album', 'ep' or None (skipped) for a release line of this colour
        a line without legend (Nightwish: 'color:black') counts as studio album, live albums and other releases are left out"""
        legend = legends.get(colour.lower())
        if not legend:
            return "album"
        if "studio" in legend:
            return "album"
        if re.search(r"\beps?\b|extended play", legend):
            return "ep"
        if re.search(r"live|compilation|single|other|demo|video|split|box|soundtrack|remix|cover", legend):
            return None
        return "album" if "album" in legend else None



    #########################################################################################################
    ##                                           member rows                                               ##
    #########################################################################################################


    def stints(segments: list[Segment], full_width: float, live: bool) -> list[Stint]:
        """a member's bars as stints: cut at every date where a bar starts or ends, the parts with the same roles joined again
        segments need resolved end dates here"""
        bounds = sorted(set([s.start for s in segments] + [s.end for s in segments]))
        parts  = []
        for start, end in zip(bounds, bounds[1:]):
            cover = [s for s in segments if s.start <= start and s.end >= end]
            if not cover:
                continue
            widest = max(s.width for s in cover)
            main   = [s for s in cover if s.width == widest][-1] # (drawn last: the one you see)
            if main.live and not live:
                continue
            others = sorted([s for s in cover if s is not main], key=lambda s: (-s.width, s.order))
            # the first role of each bar before the further roles of a legend, so that the two stripes show Wikipedia's own stripes first ('': no legend)
            roles  = list(dict.fromkeys((main.roles[:1] or [""]) + [s.roles[0] for s in others if s.roles] + main.roles[1:] + [role for s in others for role in s.roles[1:]]))
            minor  = widest < full_width * FULL_SHARE
            if parts and parts[-1]["end"] == start and (parts[-1]["roles"], parts[-1]["live"], parts[-1]["minor"]) == (roles, main.live, minor):
                parts[-1]["end"] = end
            else:
                parts.append({"start": start, "end": end, "roles": roles, "live": main.live, "minor": minor})
        return [Stint(p["start"], p["end"], p["roles"], live=p["live"], minor=p["minor"]) for p in parts]



    #########################################################################################################
    ##                                             timeline                                                ##
    #########################################################################################################


    def colours(sections: dict) -> tuple[dict, dict]:
        """(colour id -> legend in lower case, colour id -> its roles)"""
        legends, roles = {}, {}
        for line in sections.get("colors", []):
            entry = EasyTimeline.attributes(line)
            if entry.get("id"):
                legends[entry["id"].lower()] = EasyTimeline.text(entry.get("legend", "")).lower()
                roles[entry["id"].lower()]   = EasyTimeline.legend_roles(entry.get("legend", ""))
        return legends, roles



    def entries(lines: list[str], places: list[str]) -> list[dict]:
        """attributes of the lines that have one of the places ('from', 'till', 'at'), lines without set defaults for the following ones"""
        result, defaults = [], {}
        for line in lines:
            entry = EasyTimeline.attributes(line)
            if any(place in entry for place in places):
                result.append(dict(defaults, **entry))
            else:
                defaults.update(entry)
        return result



    def release_lines(sections: dict, legends: dict, date, eps: bool) -> tuple[set, set]:
        """({(date, kind)} of the release lines, their colours), see line_kind"""
        lines, colours = set(), set()
        for entry in EasyTimeline.entries(sections.get("linedata", []), ["at"]):
            colour = entry.get("color", "").lower()
            colours.add(colour)
            day    = date(entry["at"])
            kind   = EasyTimeline.line_kind(colour, legends)
            if day is not None and kind is not None and (kind == "album" or eps):
                lines.add((day, kind))
        return lines, colours



    def bar_names(sections: dict) -> dict:
        """bar id -> shown name, in row order"""
        names = {}
        for line in sections.get("bardata", []):
            entry = EasyTimeline.attributes(line)
            if entry.get("bar"):
                names[entry["bar"].lower()] = EasyTimeline.text(entry.get("text") or entry["bar"])
        return names



    def segments(sections: dict, names: dict, legends: dict, roles: dict, line_colours: set, date, first: datetime.date) -> list[Segment]:
        """the members' bars, bars without BarData line are added to names"""
        result = []
        for entry in EasyTimeline.entries(sections.get("plotdata", []), ["from", "till", "at"]):
            colour = entry.get("color", "").lower()
            legend = legends.get(colour, "")
            if "at" in entry or not entry.get("bar") or "from" not in entry or "till" not in entry:
                continue
            if colour in line_colours or RELEASE_WORDS.search(legend):
                continue # (Pink Floyd: rows for the band's names, in the colour of the album lines)
            start = first if entry["from"].lower() == "start" else date(entry["from"])
            end   = None if entry["till"].lower() == "end" else date(entry["till"])
            if start is None or (end is None and entry["till"].lower() != "end"):
                continue
            try:
                width = float(entry["width"]) if entry.get("width") else None
            except ValueError:
                width = None
            key = entry["bar"].lower()
            names.setdefault(key, EasyTimeline.text(entry["bar"]))
            result.append(Segment(key, start, end, roles.get(colour, []), width, bool(LIVE_WORDS.search(legend)), len(result)))
        return result



    def timeline(markup: str, band: str, url: str, today: datetime.date, live: bool = False, eps: bool = False, ended: datetime.date = None):
        """Timeline of the markup, None if it has no period or no member bars
        ended: the band's end date on MusicBrainz (None if it hasn't ended or the date is unknown): then the band isn't shown as active,
               unless its current line-up started after that (a reunion MusicBrainz doesn't know of yet)
        releases: the timeline's release lines (studio albums, EPs with eps), see line_kind"""
        sections    = EasyTimeline.sections(markup)
        date_format = ' '.join(sections.get("dateformat", [""])).strip().lower() or "x.y"
        date        = lambda value: EasyTimeline.date(value, date_format)
        period      = EasyTimeline.attributes(' '.join(sections.get("period", [])))
        first, last = date(period.get("from", "")), date(period.get("till", ""))
        if first is None or last is None or last <= first:
            return None

        legends, roles      = EasyTimeline.colours(sections)
        lines, line_colours = EasyTimeline.release_lines(sections, legends, date, eps)
        names    = EasyTimeline.bar_names(sections)
        segments = EasyTimeline.segments(sections, names, legends, roles, line_colours, date, first)
        segments = [s for s in segments if s.start <= today] # (members announced to join later)
        if not segments:
            return None

        # active band: members till the end of a timeline that reaches (nearly) today; then the bars of current members go on until today
        current = [s for s in segments if s.end is None or s.end >= last]
        reunion = ended is not None and bool(current) and max(s.start for s in current) > ended
        active  = bool(current) and (ended is None or reunion) and last >= today - datetime.timedelta(days=ACTIVE_DAYS)
        end     = today if active else min(last, today)
        for segment in segments:
            if segment.end is None or (active and segment.end >= last):
                segment.end = end
            segment.start = min(max(segment.start, first), end)
            segment.end   = min(max(segment.end, segment.start), end)
            if segment.end == segment.start:
                segment.end = segment.start + datetime.timedelta(days=1) # (one-day bars: Pink Floyd at Live 8)

        # bars without a width are full bars, as wide as a row (not 0 wide: next to 'width:3' bars they'd turn into limited roles)
        auto_width = max([s.width for s in segments if s.width is not None] + [AUTO_WIDTH])
        for segment in segments:
            segment.width = auto_width if segment.width is None else segment.width
        full_width = max(s.width for s in segments)

        members = []
        for key, name in names.items():
            stints = EasyTimeline.stints([s for s in segments if s.bar == key], full_width, live)
            if stints:
                members.append(Member(name, stints))
        if not members:
            return None
        releases = [Release(day, "", kind) for day, kind in sorted(lines) if first <= day <= end]
        return Timeline(band=band, source="Wikipedia (CC BY-SA 4.0)", source_url=url, start=first, end=end, active=active,
                        members=members, releases=releases, keep_order=True)

import asyncio
import colorsys
import datetime
import discord
import io
import pytz
import re
import sqlite3
import zlib

from cogs.music.fnc_scrobble_info import ScrobbleInfoFunctions as fnc_si
from cogs.music.fnc_whoknows      import WhoKnowsFunctions     as fnc_wk
from cogs.music.utl_genres        import GenreUtils            as utl_ge
from cogs.music.utl_genres        import DEFAULT_ENTITY_MODE, SOURCE_TRUST
from cogs.music.utl_music         import MusicUtils            as utl_m
from cogs.music.utl_scrobbles     import MIN_VALID_TIME
from cogs.utils.utl_discord       import DiscordUtils          as utl_d
from cogs.utils.utl_fonts         import FontStack
from cogs.utils.utl_general       import GeneralUtils          as utl_g
from cogs.utils.utl_simple        import SimpleUtils           as utl_s
try:
    from PIL import Image, ImageDraw
except ImportError:
    Image = None # the command is turned off without Pillow (check of the image charts)

# GENRE NOODLES: a user's top genres per week as a bump chart (one column per week, one row per rank, lines join a genre's weeks)
# plan: other/noodles_plan.md, genre math: utl_genres (each scrobble counts once, split across the genres of its release or artist)

WEEK_SHORT    = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"] # (weeks start at 00:00 of the host setting 'week start', utl_general.week_start)
DEFAULT_WEEKS = 8
WEEKS_RANGE   = (4, 16)
DEFAULT_TOP   = 8
TOP_RANGE     = (5, 12)
MIN_PLAYS     = 1.0 # genre plays a genre needs in a week to be drawn
LOW_COVERAGE  = 0.5 # below this share of scrobbles with genres the image notes that the background info fetch fills the gaps

# source names in arguments -> source keys of utl_genres, and their shown names
SOURCE_WORDS = {"rym": "rym", "rateyourmusic": "rym", "mb": "musicbrainz", "musicbrainz": "musicbrainz", "spotify": "spotify", "spoofy": "spotify", "sp": "spotify",
                "lfm": "lastfm", "lastfm": "lastfm", "fm": "lastfm", "ma": "metallum", "metallum": "metallum", "metalarchives": "metallum"}
SOURCE_LIST  = "`rym`, `mb`, `spotify`, `lfm` and/or `ma`" # (for the error messages)
# tag settings (-tagsettings) that switch a source on or off for a user's noodles: on unless set to 'off' (-1)
SOURCE_SETTINGS = {"rym": "rym_genretags", "musicbrainz": "musicbrainz_tags", "spotify": "spotify_genretags", "lastfm": "lastfm_tags", "metallum": "metallum_tags"}
MODE_WORDS   = {"release": "release", "releases": "release", "album": "release", "albums": "release",
                "artist": "artist", "artists": "artist", "mix": "mix", "mixed": "mix"}
TEXT_WORDS   = ["text", "txt", "list", "debug"]

# image (drawn at twice the size, then scaled down: smooth curves)
SCALE      = 2
COL_W      = 225 # width of a week column
ROW_H      = 72
SIDE       = 80  # rank circles left and right
HEADER     = 100
BOTTOM     = 105 # week labels and footer
STUB       = 35  # a node's circle is STUB left of the column middle, its stub ends STUB right of it
NODE_R     = 11
LINE_W     = 7
BACKGROUND = (0, 0, 0)
TEXT       = (255, 255, 255)
SUBTEXT    = (165, 168, 176)
RANK_FILL  = (40, 41, 46)



class NoodleFunctions():

    #########################################################################################################
    ##                                            arguments                                                ##
    #########################################################################################################


    def number_in(text: str, low: int, high: int, name: str) -> int:
        """the number of an argument, raises ValueError if it isn't one or out of range"""
        if not text.isdecimal():
            raise ValueError(f"`{name}` needs a number, e.g. `{name}:{low}`.")
        value = int(text)
        if not low <= value <= high:
            raise ValueError(f"`{name}` has to be from {low} to {high}.")
        return value



    def parse_sources(text: str) -> set:
        sources = set()
        for word in re.split(r"[,+/&\s]+", text):
            word = utl_s.alphanum(word)
            if not word:
                continue
            if word not in SOURCE_WORDS:
                raise ValueError(f"Unknown source `{utl_s.shorten(word, 30)}`. Use {SOURCE_LIST}, e.g. `src:rym,mb`.")
            sources.add(SOURCE_WORDS[word])
        if not sources:
            raise ValueError(f"`src` needs at least one source: {SOURCE_LIST}, e.g. `src:rym,mb`.")
        return sources



    def parse_args(text: str, server: bool = False) -> dict:
        """(not for the server) user (mention/ID or last.fm name), `weeks:8` (or `8 weeks`), `top:8`, `src:rym,mb`, `release`/`artist`/`mix`, `text`
        raises ValueError with a message for the user"""
        args = {"weeks": DEFAULT_WEEKS, "top": DEFAULT_TOP, "sources": None, "mode": DEFAULT_ENTITY_MODE, "text": False, "user_id": None, "name": None}
        # 'name: value' as one word, arguments separated by spaces, commas or semicolons; words right after `src:` that are sources belong to it
        text   = re.sub(r"\s*([:=])\s*", ":", text.strip())
        tokens = [t for t in re.split(r"[\s,;]+", text) if t]
        in_sources = False
        i = 0
        while i < len(tokens):
            raw  = tokens[i]
            i   += 1
            name, colon, value = raw.partition(":")
            key  = utl_s.alphanum(name)
            if in_sources and not colon and utl_s.alphanum(raw) in SOURCE_WORDS:
                args["sources"] |= NoodleFunctions.parse_sources(raw)
                continue
            in_sources = False
            if colon:
                if key in ["src", "source", "sources", "tags"]:
                    args["sources"] = NoodleFunctions.parse_sources(value)
                    in_sources = True
                elif key in ["weeks", "week", "w"]:
                    args["weeks"] = NoodleFunctions.number_in(value, *WEEKS_RANGE, "weeks")
                elif key in ["top", "rows", "genres", "n"]:
                    args["top"] = NoodleFunctions.number_in(value, *TOP_RANGE, "top")
                elif not server and key in ["user", "u"] and utl_s.user_id(value) is not None:
                    args["user_id"] = utl_s.user_id(value)
                elif not server and key in ["user", "u", "fm", "lfm"] and value:
                    args["name"] = value
                else:
                    raise ValueError(f"Unknown argument `{utl_s.shorten(raw, 40)}`.")
                continue
            # '8 weeks', '10 genres'
            if raw.isdecimal() and i < len(tokens) and utl_s.alphanum(tokens[i]) in ["weeks", "week", "w", "genres", "genre", "rows", "top"]:
                unit = utl_s.alphanum(tokens[i])
                i   += 1
                if unit.startswith("w"):
                    args["weeks"] = NoodleFunctions.number_in(raw, *WEEKS_RANGE, "weeks")
                else:
                    args["top"] = NoodleFunctions.number_in(raw, *TOP_RANGE, "top")
                continue
            lower = utl_s.alphanum(raw)
            if not lower:
                continue
            if lower in MODE_WORDS:
                args["mode"] = MODE_WORDS[lower]
            elif lower in TEXT_WORDS:
                args["text"] = True
            elif not server and utl_s.user_id(raw) is not None and args["user_id"] is None and args["name"] is None:
                args["user_id"] = utl_s.user_id(raw)
            elif not server and args["name"] is None and args["user_id"] is None:
                args["name"] = raw
            else:
                raise ValueError(f"Unknown argument `{utl_s.shorten(raw, 40)}`.")
        return args



    def user_sources(user_id: int) -> set:
        """sources of a user's own tag settings (-tagsettings): all except those set to 'off', all of them without own settings"""
        try:
            settings = utl_m.get_tag_settings(user_id, True)
        except sqlite3.Error:
            return set(SOURCE_TRUST)
        sources = {source for source, setting in SOURCE_SETTINGS.items() if settings.get(setting, 1) != -1}
        return sources or set(SOURCE_TRUST)



    #########################################################################################################
    ##                                              weeks                                                  ##
    #########################################################################################################


    def week_starts(now: int, weeks: int, weekday: int = 0, zone: str = "UTC") -> list[int]:
        """unix times of the week starts (00:00 of weekday in the time zone) of the last weeks, the last one is the current week
        (local midnights: with daylight saving time a week can have an hour more or less)"""
        tz    = pytz.timezone(zone)
        local = datetime.datetime.fromtimestamp(now, tz)
        first = local.date() - datetime.timedelta(days=(local.weekday() - weekday) % 7)
        starts = []
        for k in reversed(range(weeks)):
            day = datetime.datetime.combine(first - datetime.timedelta(weeks=k), datetime.time(0))
            starts.append(int(tz.localize(day, is_dst=False).timestamp())) # (is_dst: a midnight that doesn't exist or exists twice counts once)
        return starts



    def week_label(start: int, current: bool = False, zone: str = "UTC") -> str:
        day = datetime.datetime.fromtimestamp(start, pytz.timezone(zone))
        return f"{day.day} {day.strftime('%b')}" + ("*" if current else "")



    def week_text(weekday: int, zone: str, now: int = None) -> str:
        """e.g. 'weeks Fri–Thu Europe/Berlin', '' for the default (monday UTC)
        with now: the zone's short name at that time instead ('CET', else its city: 'Buenos Aires'), for the image"""
        if (weekday, zone) == (0, "UTC"):
            return ""
        shown = zone
        if now is not None and zone != "UTC":
            abbreviation = datetime.datetime.fromtimestamp(now, pytz.timezone(zone)).tzname() or ""
            shown = abbreviation if abbreviation.isalpha() else zone.split("/")[-1].replace("_", " ")
        return f"weeks {WEEK_SHORT[weekday]}–{WEEK_SHORT[(weekday + 6) % 7]} {shown}"



    #########################################################################################################
    ##                                              data                                                   ##
    #########################################################################################################


    def noodle_data(lfm_names: list[str], starts: list[int], end: int, sources: set, mode: str) -> tuple[list[dict], dict, int]:
        """(per week {"plays": genre key -> plays, "tagged", "total"} (see utl_genres.weekly_genre_plays), genre key -> shown name, users with scrobbles)
        of the scrobbles of all given users together (one user, or a server's members)"""
        conFm = utl_m.fm_connection()
        curFm = conFm.cursor()
        start = starts[0]
        week  = "CASE " + ' '.join(f"WHEN utc_time < {int(s)} THEN {k}" for k, s in enumerate(starts[1:])) + f" ELSE {len(starts) - 1} END" # (weeks of local time can differ in length)
        rows, listeners = [], set()
        for placeholders, chunk in fnc_wk.name_chunks(lfm_names):
            for *row, names in curFm.execute(f"SELECT {week}, artist_key, album_key, MAX(artist_full), COUNT(*), GROUP_CONCAT(DISTINCT lfm_name) FROM scrobbles "
                                             f"WHERE lfm_name IN ({placeholders}) AND utc_time >= ? AND utc_time < ? AND utc_time >= {MIN_VALID_TIME} GROUP BY 1, artist_key, album_key",
                                             chunk + [start, end]).fetchall():
                rows.append(row)
                listeners |= set(str(names or "").split(","))
        vectors, shown = NoodleFunctions.entity_vectors([row[1:] for row in rows], sources, mode)
        weekly = utl_ge.weekly_genre_plays([(int(week), (str(a or ""), str(b or "")), count) for week, a, b, _, count in rows], vectors, len(starts))
        return weekly, shown, len(listeners - {""})



    def entity_vectors(rows, sources: set, mode: str) -> tuple[dict, dict]:
        """(entity (artist_key, album_key) -> genre vector, genre key -> shown name) of rows (artist_key, album_key, artist name, plays)
        the genres of each release (or of its artist, see utl_genres.ENTITY modes) from the given sources, spellings weighted by the plays
        (also for the genre wheel)"""
        names    = {}
        entities = {}
        for artist_key, album_key, artist_full, count in rows:
            artist_key, album_key = str(artist_key or ""), str(album_key or "")
            names.setdefault(artist_key, str(artist_full or ""))
            entities[(artist_key, album_key)] = entities.get((artist_key, album_key), 0) + count

        artist_tags  = fnc_si.artist_genre_sources(list(names), names) # (own name of the last.fm rule: the stored name as in -g and -t, else the scrobbled one)
        release_tags = fnc_si.release_genre_sources(list(entities), names) if mode != "artist" else {}
        vectors   = {}
        spellings = {}
        for entity, plays in entities.items():
            release = utl_ge.only_sources(release_tags.get(entity) or {}, sources)
            artist  = utl_ge.only_sources(artist_tags.get(entity[0]) or {}, sources)
            vector  = utl_ge.entity_vector(release, artist, mode)
            if vector:
                vectors[entity] = vector
                utl_ge.add_spellings(spellings, {**{f"a_{s}": t for s, t in artist.items()}, **{f"r_{s}": t for s, t in release.items()}}, vector, plays)
        return vectors, utl_ge.shown_names(spellings)



    def coverage_text(weekly: list[dict]) -> str:
        tagged = sum(w["tagged"] for w in weekly)
        total  = sum(w["total"] for w in weekly)
        share  = tagged / total if total else 0
        text   = f"genre data for {share:.0%} of {total:,} scrobbles"
        if total and share < LOW_COVERAGE:
            text += " (more is looked up over time in the background)"
        return text



    def chunks(text: str, limit: int) -> list[str]:
        """the text in parts of at most limit characters, split between lines (empty lines between weeks are where parts may start)"""
        parts, current = [], ""
        for line in text.split("\n"):
            if current and len(current) + 1 + len(line) > limit:
                parts.append(current.strip("\n"))
                current = ""
            current = f"{current}\n{line}" if current else line[:limit]
        if current.strip():
            parts.append(current.strip("\n"))
        return parts



    def text_output(labels: list[str], weekly: list[dict], rankings: list[list], shown: dict) -> str:
        """the weekly rankings with genre plays (one decimal) and coverage per week, for checking the numbers"""
        lines = []
        for label, week, ranking in zip(labels, weekly, rankings):
            share = f"{week['tagged'] / week['total']:.0%}" if week["total"] else "–"
            lines.append(f"{label}: {week['total']} scrobbles, {share} with genres")
            for rank, (key, plays) in enumerate(ranking, 1):
                name = str(shown.get(key, key)).replace("`", "'") # (the text is sent in code blocks)
                lines.append(f"{rank:>3}. {utl_s.shorten(name, 32).ljust(32)} {plays:6.1f}")
            if not ranking:
                lines.append("     (no genre with at least 1 play)")
            lines.append("")
        return '\n'.join(lines).strip()



    #########################################################################################################
    ##                                             image                                                   ##
    #########################################################################################################


    def genre_colours(keys: list[str]) -> dict:
        """genre key -> colour: evenly spaced hues, ordered by a hash of the key (so a genre keeps its place in the colour wheel's order)"""
        ordered = sorted(set(keys), key=lambda k: (zlib.crc32(k.encode("utf-8")), k))
        colours = {}
        for i, key in enumerate(ordered):
            hue = (0.55 + i / max(len(ordered), 1)) % 1
            colours[key] = tuple(round(255 * c) for c in colorsys.hsv_to_rgb(hue, 0.72, 0.96))
        return colours



    def bezier(start: tuple, end: tuple, steps: int = 40) -> list[tuple]:
        """points of a cubic Bézier curve that leaves start and reaches end horizontally"""
        (x0, y0), (x3, y3) = start, end
        dx = (x3 - x0) / 2
        x1, y1, x2, y2 = x0 + dx, y0, x3 - dx, y3
        points = []
        for k in range(steps + 1):
            t = k / steps
            u = 1 - t
            points.append((u**3 * x0 + 3 * u * u * t * x1 + 3 * u * t * t * x2 + t**3 * x3,
                           u**3 * y0 + 3 * u * u * t * y1 + 3 * u * t * t * y2 + t**3 * y3))
        return points



    def render(name: str, subtitle: str, labels: list[str], rankings: list[list], shown: dict, top: int, footer: str) -> bytes:
        S      = SCALE
        weeks  = len(rankings)
        width  = (2 * SIDE + weeks * COL_W) * S
        height = (HEADER + top * ROW_H + BOTTOM) * S
        image  = Image.new("RGB", (width, height), BACKGROUND)
        draw   = ImageDraw.Draw(image)
        title_font = FontStack(30 * S)
        sub_font   = FontStack(17 * S)
        label_font = FontStack(15 * S)
        rank_font  = FontStack(19 * S)
        week_font  = FontStack(16 * S)

        middle = lambda week: (SIDE + week * COL_W + COL_W / 2) * S
        row_y  = lambda rank: (HEADER + rank * ROW_H + ROW_H * 0.62) * S
        node   = lambda week, rank: (middle(week) - STUB * S, row_y(rank))
        stub   = lambda week, rank: (middle(week) + STUB * S, row_y(rank))

        # header
        draw.text((SIDE * S, 22 * S), "GENRE NOODLES", font=title_font.primary, fill=TEXT, stroke_width=S, stroke_fill=TEXT)
        line, _ = sub_font.fit(f"{name}  ·  {subtitle}", width - 2 * SIDE * S)
        sub_font.draw(draw, (SIDE * S, 64 * S), line, SUBTEXT)

        # rank circles on both sides
        for rank in range(top):
            for x in [SIDE / 2 * S, width - SIDE / 2 * S]:
                y = row_y(rank)
                draw.ellipse([x - 20 * S, y - 20 * S, x + 20 * S, y + 20 * S], fill=RANK_FILL)
                draw.text((x, y), str(rank + 1), font=rank_font.primary, fill=SUBTEXT, anchor="mm")

        # lines first (stubs and curves), then the nodes, then the labels on top
        lines   = utl_ge.noodle_lines(rankings)
        colours = NoodleFunctions.genre_colours([key for key, _ in lines])
        for key, points in lines:
            colour = colours[key]
            for k, (week, rank) in enumerate(points):
                draw.line([node(week, rank), stub(week, rank)], fill=colour, width=LINE_W * S)
                if k + 1 < len(points):
                    curve = NoodleFunctions.bezier(stub(week, rank), node(*points[k + 1]))
                    draw.line(curve, fill=colour, width=LINE_W * S, joint="curve")
        for key, points in lines:
            for week, rank in points:
                x, y = node(week, rank)
                draw.ellipse([x - NODE_R * S, y - NODE_R * S, x + NODE_R * S, y + NODE_R * S], fill=colours[key])
        for week, ranking in enumerate(rankings):
            for rank, (key, _) in enumerate(ranking):
                x, y = node(week, rank)
                text, w = label_font.fit(shown.get(key, key), (COL_W - 14) * S)
                for dx, dy in [(-2, 0), (2, 0), (0, -2), (0, 2), (-1, -1), (1, -1), (-1, 1), (1, 1)]: # (dark outline: readable where curves cross)
                    label_font.draw(draw, (x - w / 2 + dx * S, y - 38 * S + dy * S), text, BACKGROUND)
                label_font.draw(draw, (x - w / 2, y - 38 * S), text, TEXT)

        # week labels and footer
        week_y = (HEADER + top * ROW_H + 22) * S
        for week, label in enumerate(labels):
            _, _, w, _ = week_font.bbox(label)
            week_font.draw(draw, (middle(week) - w / 2, week_y), label, SUBTEXT)
        line, _ = sub_font.fit(footer, width - 2 * SIDE * S)
        sub_font.draw(draw, (SIDE * S, height - 40 * S), line, SUBTEXT)

        image  = image.resize((width // S, height // S), Image.LANCZOS)
        output = io.BytesIO()
        image.save(output, "PNG")
        return output.getvalue()



    #########################################################################################################
    ##                                            command                                                  ##
    #########################################################################################################


    def find_account(ctx, args: dict):
        """(user_id or None, last.fm name, error message or None)"""
        if args["name"] is not None:
            found = utl_m.find_lfm_account(args["name"])
            if found is None:
                return None, None, f"Could not find a user with lastfm name `{utl_s.shorten(args['name'], 40)}`."
            user_id, lfm_name, status = found
        else:
            user_id = args["user_id"] or ctx.author.id
            account = utl_m.lfm_account(user_id)
            if account is None:
                if user_id == ctx.author.id:
                    return None, None, f"You need to set your lastfm username via `{ctx.bot.prfx}setfm` and import your scrobbles via `{ctx.bot.prfx}u` first."
                return None, None, f"Could not find a lastfm account of user with ID `{user_id}`."
            lfm_name, status = account
        if status.startswith("scrobble_banned"):
            return None, None, "This user is scrobble banned."
        return user_id, lfm_name, None



    async def noodles(ctx, text: str) -> None:
        try:
            args = NoodleFunctions.parse_args(text)
        except ValueError as e:
            await ctx.send(str(e))
            return
        user_id, lfm_name, error = NoodleFunctions.find_account(ctx, args)
        if error:
            await ctx.send(error)
            return

        async with ctx.typing():
            sources = args["sources"] or await asyncio.to_thread(NoodleFunctions.user_sources, user_id)
            await NoodleFunctions.send_noodles(ctx, lfm_name, args, [lfm_name], sources, False)



    async def server_noodles(ctx, text: str) -> None:
        """the noodles of the server's active members together (without scrobble/who knows bans and inactivity role), all sources unless `src:` is given"""
        try:
            args = NoodleFunctions.parse_args(text, True)
        except ValueError as e:
            await ctx.send(str(e))
            return
        async with ctx.typing():
            members = utl_m.server_lfm_members(ctx.guild, ["wk_banned"])
            if not members:
                await ctx.send("No one on this server has a last.fm account set.")
                return
            await NoodleFunctions.send_noodles(ctx, ctx.guild.name, args, list(members), args["sources"] or set(SOURCE_TRUST), True)



    async def send_noodles(ctx, name: str, args: dict, lfm_names: list[str], sources: set, server: bool) -> None:
        """fetches the data and sends the noodles (or the text with `text`), name: the user's or the server's, server: the listeners are named in the subtitle"""
        now      = utl_s.utcnow()
        weekday, zone = await asyncio.to_thread(utl_g.week_start)
        starts   = NoodleFunctions.week_starts(now, args["weeks"], weekday, zone)
        try:
            weekly, shown, listeners = await asyncio.to_thread(NoodleFunctions.noodle_data, lfm_names, starts, now + 1, sources, args["mode"])
        except Exception as e:
            utl_s.debug(f"Error while fetching noodle data: {e}")
            await utl_d.safe_reply(ctx, f"Error while fetching the genre data: {e}")
            return
        if not any(w["total"] for w in weekly):
            await utl_d.safe_reply(ctx, f"No scrobbles found in the last {args['weeks']} weeks. {utl_g.emoji('disappointed')}")
            return

        rankings = [utl_ge.weekly_ranking(w["plays"], args["top"], MIN_PLAYS) for w in weekly]
        labels   = [NoodleFunctions.week_label(s, k == len(starts) - 1, zone) for k, s in enumerate(starts)]
        weeks    = NoodleFunctions.week_text(weekday, zone)
        subtitle = f"last {args['weeks']} weeks" + (f"  ·  {listeners} listener{'s' if listeners != 1 else ''}" if server else "")
        coverage = NoodleFunctions.coverage_text(weekly)
        title    = f"**{discord.utils.escape_markdown(name)}'s genre noodles**"

        if args["text"]:
            body   = NoodleFunctions.text_output(labels, weekly, rankings, shown)
            await utl_d.safe_reply(ctx, f"{title} `[{subtitle}{f'  ·  {weeks}' if weeks else ''}]`\n{coverage}")
            for chunk in NoodleFunctions.chunks(body, 1900)[:8]: # (16 weeks × 12 genres: about 6 messages)
                await ctx.send(f"```{chunk}```")
            return

        if not any(rankings):
            await utl_d.safe_reply(ctx, f"Not enough genre data to draw noodles: {coverage}.")
            return
        short  = NoodleFunctions.week_text(weekday, zone, now)
        footer = f"{coverage}  ·  {short + ', ' if short else ''}* current week so far  ·  each scrobble split across its genres"
        try:
            picture = await asyncio.to_thread(NoodleFunctions.render, name, subtitle, labels, rankings, shown, args["top"], footer)
        except Exception as e:
            utl_s.debug(f"Error while rendering genre noodles: {e}")
            await utl_d.safe_reply(ctx, f"Error while creating the noodles image: {e}")
            return

        await utl_d.safe_reply(ctx, f"{title} `[{subtitle}]`", file=discord.File(io.BytesIO(picture), filename="noodles.png"))

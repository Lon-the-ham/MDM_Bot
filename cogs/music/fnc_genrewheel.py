import asyncio
import discord
import io
import math
import re

from cogs.music.fnc_noodles        import NoodleFunctions       as fnc_nd
from cogs.music.fnc_noodles        import SOURCE_WORDS, MODE_WORDS, TEXT_WORDS, LOW_COVERAGE
from cogs.music.fnc_scrobble_user  import UserStatsFunctions    as fnc_us
from cogs.music.fnc_scrobble_user  import MINUTE_WORDS, UNKNOWN_LENGTH
from cogs.music.fnc_whoknows       import WhoKnowsFunctions     as fnc_wk
from cogs.music.utl_genres         import GenreUtils            as utl_ge
from cogs.music.utl_genres         import DEFAULT_ENTITY_MODE, SOURCE_TRUST
from cogs.music.utl_music          import MusicUtils            as utl_m
from cogs.music.utl_plays_graph    import SURFACE, TEXT, TEXT_2, OTHERS, SERIES
from cogs.music.utl_scrobbles      import ScrobbleUtils         as utl_sc
from cogs.music.utl_scrobbles      import MIN_VALID_TIME
from cogs.utils.utl_discord        import DiscordUtils          as utl_d
from cogs.utils.utl_fonts          import FontStack
from cogs.utils.utl_general        import GeneralUtils          as utl_g
from cogs.utils.utl_simple         import SimpleUtils           as utl_s
from cogs.utils.utl_time           import TIMEFRAMES

try:
    from PIL import Image, ImageDraw
except ImportError:
    Image = None # the commands are turned off without Pillow (check of the image charts)

# GENRE WHEEL: the genres of a user's or a server's scrobbles in a timeframe (default: the past week) as a donut chart
# each scrobble counts once, split across the genres of its release (or of its artist if the release has none), like -noodles
# the biggest genres get the colours of the plays graphs in their fixed order (validated for neighbouring slices), the rest is one grey 'other' slice,
# and the list beside the wheel gives each slice's share and plays, so close slices can still be told apart

DEFAULT_TIME = 7 * 24 * 3600   # past week
PARENT_WORDS = ["parents", "parent", "parentgenres", "broad", "main", "maingenres"]
DEFAULT_TOP  = 8               # genres with their own slice (one colour each, the rest is 'other')
TOP_RANGE    = (3, len(SERIES))

# image (drawn at twice the size, then scaled down: smooth edges)
S        = 2
WIDTH    = 1000
HEIGHT   = 600
PAD      = 40
RADIUS   = 205  # outer radius of the wheel
HOLE     = 0.58 # inner radius as part of the outer one
GAP      = 2    # surface between neighbouring slices (px of the final image)



class GenreWheelFunctions():

    #########################################################################################################
    ##                                            arguments                                                ##
    #########################################################################################################


    def parse_args(text: str, server: bool) -> dict:
        """timeframe (`day`, `week`, ..., `all`, a year like `2023`, also with two hyphens), `top:8`, `src:rym,mb`, `release`/`artist`/`mix`, `text`,
        `minutes` (weighted by listening time), `parents` (parent genres),
        and (not for the server) a user mention/ID or last.fm name; raises ValueError with a message for the user"""
        args = {"period": DEFAULT_TIME, "top": DEFAULT_TOP, "sources": None, "mode": DEFAULT_ENTITY_MODE, "text": False, "minutes": False, "parents": False,
                "user_id": None, "name": None}
        text   = re.sub(r"\s*([:=])\s*", ":", text.strip())
        tokens = [t for t in re.split(r"[\s,;]+", text) if t]
        in_sources = False
        for raw in tokens:
            name, colon, value = raw.partition(":")
            key = utl_s.alphanum(name)
            if in_sources and not colon and utl_s.alphanum(raw) in SOURCE_WORDS:
                args["sources"] |= fnc_nd.parse_sources(raw)
                continue
            in_sources = False
            if colon:
                if key in ["src", "source", "sources", "tags"]:
                    args["sources"] = fnc_nd.parse_sources(value)
                    in_sources = True
                elif key in ["top", "genres", "n", "slices"]:
                    args["top"] = fnc_nd.number_in(value, *TOP_RANGE, "top")
                elif key in ["time", "timeframe", "t"]:
                    args["period"] = GenreWheelFunctions.period_of(value, raw)
                elif not server and key in ["user", "u"] and utl_s.user_id(value) is not None:
                    args["user_id"] = utl_s.user_id(value)
                elif not server and key in ["user", "u", "fm", "lfm"] and value:
                    args["name"] = value
                else:
                    raise ValueError(f"Unknown argument `{utl_s.shorten(raw, 40)}`.")
                continue
            word  = raw.lower().removeprefix("--")
            lower = utl_s.alphanum(word)
            if not lower:
                continue
            if word in TIMEFRAMES or utl_sc.calendar_year(word) is not None:
                args["period"] = GenreWheelFunctions.period_of(word, raw)
            elif lower in MODE_WORDS:
                args["mode"] = MODE_WORDS[lower]
            elif lower in TEXT_WORDS:
                args["text"] = True
            elif lower in MINUTE_WORDS:
                args["minutes"] = True
            elif lower in PARENT_WORDS:
                args["parents"] = True
            elif utl_sc.year_error(word): # (before the user name: last.fm names start with a letter)
                raise ValueError(utl_sc.year_error(word))
            elif not server and utl_s.user_id(raw) is not None and args["user_id"] is None and args["name"] is None:
                args["user_id"] = utl_s.user_id(raw)
            elif not server and args["name"] is None and args["user_id"] is None and not raw.startswith("--"):
                args["name"] = raw
            else:
                raise ValueError(f"Unknown argument `{utl_s.shorten(raw, 40)}`.")
        return args



    def period_of(word: str, raw: str):
        """timeframe of a word: seconds, None for all time, ('year', 2023) for a calendar year"""
        word = word.lower().removeprefix("--")
        if word in TIMEFRAMES:
            return TIMEFRAMES[word]
        year = utl_sc.calendar_year(word)
        if year is not None:
            return ("year", year)
        raise ValueError(f"Unknown timeframe `{utl_s.shorten(raw, 40)}`. Use `day`, `week`, `fortnight`, `month`, `quarter`, `half`, `year`, `all` or a year like `2023`.")



    #########################################################################################################
    ##                                              data                                                   ##
    #########################################################################################################


    def wheel_data(lfm_names: list[str], since, until: int, sources: set, mode: str, minutes: bool = False, parents: bool = False) -> dict:
        """{"plays": genre key -> amount, "tagged": amount with genres, "total": amount of all scrobbles, "shown": genre key -> name, "listeners": users with scrobbles,
        "scrobbles": number of scrobbles, "known": scrobbles with a known track length (minutes only)}
        of the users' scrobbles after since (None: all time) up to until, each scrobble split across the genres of its release or artist
        amount: scrobbles, with minutes the listening time in minutes (track lengths of info_tracks, UNKNOWN_LENGTH for unknown ones)
        parents: the genres summed into their parent genres (utl_genres.PARENT_GENRES)"""
        curFm = utl_m.fm_connection().cursor()
        times, params = utl_sc.time_condition(since, until)
        bounds = f"utc_time >= {MIN_VALID_TIME}{times}"
        found, listeners = [], set()
        track = ", track_key" if minutes else ""
        for placeholders, chunk in fnc_wk.name_chunks(lfm_names):
            for *row, names in curFm.execute(f"SELECT artist_key, album_key{track}, MAX(artist_full), COUNT(*), GROUP_CONCAT(DISTINCT lfm_name) FROM scrobbles "
                                             f"WHERE lfm_name IN ({placeholders}) AND {bounds} GROUP BY artist_key, album_key{track}", chunk + params).fetchall():
                found.append(row)
                listeners |= set(str(names or "").split(","))
        scrobbles, known = sum(row[-1] for row in found), 0
        if minutes: # (each row: the plays of a track, weighted with its length)
            lengths = fnc_us.track_lengths(curFm, list({str(row[0] or "") for row in found}))
            rows = []
            for artist_key, album_key, track_key, artist_full, count in found:
                seconds = fnc_us.length_of(lengths, artist_key, album_key, track_key)
                known  += count if seconds else 0
                rows.append((artist_key, album_key, artist_full, count * (seconds or UNKNOWN_LENGTH) / 60))
        else:
            rows = found
        vectors, shown = fnc_nd.entity_vectors(rows, sources, mode)
        week  = utl_ge.weekly_genre_plays([(0, (str(a or ""), str(b or "")), amount) for a, b, _, amount in rows], vectors, 1)[0]
        plays = week["plays"]
        if parents:
            plays, shown = utl_ge.parent_amounts(plays, shown)
        return {"plays": plays, "tagged": week["tagged"], "total": week["total"], "shown": shown, "listeners": len(listeners - {""}), "scrobbles": scrobbles, "known": known}



    def slices(plays: dict, top: int) -> list[tuple]:
        """[(genre key or None for 'other', plays)]: the top genres by plays (ties alphabetically), then the rest as one 'other' slice (if any)"""
        ranked = sorted(plays.items(), key=lambda x: (-round(x[1], 9), x[0]))
        result = [(key, p) for key, p in ranked[:top] if p > 0]
        rest   = sum(p for _, p in ranked[top:])
        if rest > 1e-9:
            result.append((None, rest))
        return result



    def amount_text(amount: float, minutes: bool) -> str:
        """'1,234 plays', or with minutes '45 min', '6.5 h', '1,234 h'"""
        return fnc_us.listening_text(amount) if minutes else f"{round(amount):,} plays"



    def coverage_text(data: dict, minutes: bool = False) -> str:
        share = data["tagged"] / data["total"] if data["total"] else 0
        total = GenreWheelFunctions.amount_text(data["total"], True) if minutes else f"{data['total']:,} scrobbles"
        text  = f"genre data for {share:.0%} of {total}"
        if minutes:
            known = data["known"] / data["scrobbles"] if data["scrobbles"] else 0
            text += f", track lengths known for {known:.0%} of the scrobbles (the others count {UNKNOWN_LENGTH // 60} min)"
        if data["total"] and share < LOW_COVERAGE:
            text += " (more is looked up over time in the background)"
        return text



    def slice_lines(slices: list[tuple], data: dict, minutes: bool = False) -> list[tuple]:
        """(name, share text, plays or listening time text) of each slice"""
        tagged = data["tagged"] or 1
        return [(data["shown"].get(key, key) if key is not None else "other", f"{p / tagged:.1%}", GenreWheelFunctions.amount_text(p, minutes)) for key, p in slices]



    #########################################################################################################
    ##                                              image                                                  ##
    #########################################################################################################


    def colours(slices: list[tuple]) -> list[tuple]:
        """the colours of the plays graphs in their fixed order (neighbouring colours validated against each other), grey for 'other'"""
        result, k = [], 0
        for key, _ in slices:
            if key is None:
                result.append(OTHERS)
            else:
                result.append(SERIES[k % len(SERIES)])
                k += 1
        return result



    def render(title: str, subtitle: str, slices: list[tuple], data: dict, footer: str, minutes: bool = False) -> bytes:
        """the wheel (slices clockwise from the top, biggest first, 'other' last) with the tagged scrobbles in its middle, and the list of slices beside it"""
        width, height = WIDTH * S, HEIGHT * S
        image  = Image.new("RGB", (width, height), SURFACE)
        draw   = ImageDraw.Draw(image)
        fonts  = {"title": FontStack(30 * S), "sub": FontStack(17 * S), "name": FontStack(19 * S), "value": FontStack(17 * S),
                  "hero": FontStack(44 * S), "small": FontStack(15 * S)}

        # header
        draw.text((PAD * S, 26 * S), "GENRE WHEEL", font=fonts["title"].primary, fill=TEXT, stroke_width=S, stroke_fill=TEXT)
        line, _ = fonts["sub"].fit(f"{title}  ·  {subtitle}", width - 2 * PAD * S)
        fonts["sub"].draw(draw, (PAD * S, 70 * S), line, TEXT_2)

        # wheel
        cx, cy = (PAD + RADIUS + 10) * S, (HEIGHT / 2 + 30) * S
        r      = RADIUS * S
        box    = [cx - r, cy - r, cx + r, cy + r]
        colours = GenreWheelFunctions.colours(slices)
        total   = sum(p for _, p in slices) or 1
        angle   = -90.0
        bounds  = []
        for (key, p), colour in zip(slices, colours):
            sweep = 360 * p / total
            draw.pieslice(box, angle, angle + sweep, fill=colour)
            bounds.append(angle)
            angle += sweep
        if len(slices) > 1: # (surface gaps between the slices)
            for a in bounds:
                rad = math.radians(a)
                draw.line([(cx, cy), (cx + (r + S) * math.cos(rad), cy + (r + S) * math.sin(rad))], fill=SURFACE, width=GAP * S * 2)
        hole = r * HOLE
        draw.ellipse([cx - hole, cy - hole, cx + hole, cy + hole], fill=SURFACE)

        # middle: the scrobbles with genre data
        hero = GenreWheelFunctions.amount_text(data["tagged"], True) if minutes else f"{data['tagged']:,}"
        _, _, w, h = fonts["hero"].bbox(hero)
        fonts["hero"].draw(draw, (cx - w / 2, cy - h / 2 - 16 * S), hero, TEXT)
        for k, text in enumerate(["listened", "with genre data"] if minutes else ["scrobbles", "with genre data"]):
            _, _, w, _ = fonts["small"].bbox(text)
            fonts["small"].draw(draw, (cx - w / 2, cy + (20 + 20 * k) * S), text, TEXT_2)

        # list beside the wheel: swatch, name, share, plays
        left   = cx + r + 60 * S
        right  = width - PAD * S
        row_h  = 44 * S
        top    = cy - row_h * len(slices) / 2
        for k, ((name, share, plays), colour) in enumerate(zip(GenreWheelFunctions.slice_lines(slices, data, minutes), colours)):
            y = top + k * row_h
            draw.rounded_rectangle([left, y + 4 * S, left + 16 * S, y + 20 * S], radius=4 * S, fill=colour)
            _, _, share_w, _ = fonts["value"].bbox(share)
            _, _, plays_w, _ = fonts["small"].bbox(plays)
            name_text, _ = fonts["name"].fit(name, right - left - 28 * S - share_w - 16 * S)
            fonts["name"].draw(draw, (left + 28 * S, y), name_text, TEXT)
            fonts["value"].draw(draw, (right - share_w, y + 1 * S), share, TEXT)
            fonts["small"].draw(draw, (left + 28 * S, y + 23 * S), plays, TEXT_2)

        line, _ = fonts["small"].fit(footer, width - 2 * PAD * S)
        fonts["small"].draw(draw, (PAD * S, height - 34 * S), line, TEXT_2)

        image  = image.resize((WIDTH, HEIGHT), Image.LANCZOS)
        output = io.BytesIO()
        image.save(output, "PNG")
        return output.getvalue()



    #########################################################################################################
    ##                                             commands                                                ##
    #########################################################################################################


    async def send_wheel(ctx, title: str, args: dict, lfm_names: list[str], sources: set, server: bool) -> None:
        """fetches the data and sends the wheel (or the text with `text`), server: the listeners are named in the subtitle"""
        now = utl_s.utcnow()
        since, until = utl_sc.period_bounds(args["period"], now)
        try:
            data = await asyncio.to_thread(GenreWheelFunctions.wheel_data, lfm_names, since, until, sources, args["mode"], args["minutes"], args["parents"])
        except Exception as e:
            utl_s.debug(f"Error while fetching genre wheel data: {e}")
            await utl_d.safe_reply(ctx, f"Error while fetching the genre data: {e}")
            return
        period = utl_sc.period_name(args["period"])
        if not data["total"]:
            await utl_d.safe_reply(ctx, f"No scrobbles found ({period}). {utl_g.emoji('disappointed')}")
            return
        slices   = GenreWheelFunctions.slices(data["plays"], args["top"])
        coverage = GenreWheelFunctions.coverage_text(data, args["minutes"])
        listeners = f"  ·  {data['listeners']} listener{'s' if data['listeners'] != 1 else ''}" if server else ""
        subtitle = f"{period}{listeners}"
        if not slices:
            await utl_d.safe_reply(ctx, f"Not enough genre data for a genre wheel: {coverage}.")
            return

        if args["text"]:
            lines = [f"{k:>2}. {utl_s.shorten(name, 34).replace('`', chr(39)).ljust(34)} {share:>6}  {plays}" for k, (name, share, plays) in enumerate(GenreWheelFunctions.slice_lines(slices, data, args["minutes"]), 1)]
            await utl_d.safe_reply(ctx, f"**{discord.utils.escape_markdown(title)}'s genre wheel** `[{subtitle}]`\n{coverage}\n```{chr(10).join(lines)}```")
            return

        footer = f"{coverage}  ·  each scrobble split across its genres, shares of the {'listening time' if args['minutes'] else 'scrobbles'} with genre data"
        try:
            picture = await asyncio.to_thread(GenreWheelFunctions.render, title, subtitle, slices, data, footer, args["minutes"])
        except Exception as e:
            utl_s.debug(f"Error while rendering the genre wheel: {e}")
            await utl_d.safe_reply(ctx, f"Error while creating the genre wheel image: {e}")
            return
        await utl_d.safe_reply(ctx, file=discord.File(io.BytesIO(picture), filename="genrewheel.png"))



    async def genre_wheel(ctx, text: str) -> None:
        try:
            args = GenreWheelFunctions.parse_args(text, False)
        except ValueError as e:
            await ctx.send(str(e))
            return
        user_id, lfm_name, error = fnc_nd.find_account(ctx, args)
        if error:
            await ctx.send(error)
            return
        async with ctx.typing():
            sources = args["sources"] or await asyncio.to_thread(fnc_nd.user_sources, user_id)
            await GenreWheelFunctions.send_wheel(ctx, lfm_name, args, [lfm_name], sources, False)



    async def server_genre_wheel(ctx, text: str) -> None:
        """the genres of the server's active members (without scrobble/who knows bans and inactivity role), all sources unless `src:` is given"""
        try:
            args = GenreWheelFunctions.parse_args(text, True)
        except ValueError as e:
            await ctx.send(str(e))
            return
        async with ctx.typing():
            members = utl_m.server_lfm_members(ctx.guild, ["wk_banned"])
            if not members:
                await ctx.send("No one on this server has a last.fm account set.")
                return
            sources = args["sources"] or set(SOURCE_TRUST)
            await GenreWheelFunctions.send_wheel(ctx, ctx.guild.name, args, list(members), sources, True)

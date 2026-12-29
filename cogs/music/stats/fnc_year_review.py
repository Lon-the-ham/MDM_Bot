import asyncio
import datetime
import discord

from cogs.music.charts.fnc_genrewheel    import GenreWheelFunctions as fnc_gw
from cogs.music.core.utl_genre_data      import GenreDataUtils      as utl_gd
from cogs.music.core.utl_genres          import DEFAULT_ENTITY_MODE
from cogs.music.core.utl_music           import MusicUtils          as utl_m
from cogs.music.core.utl_scrobbles       import ScrobbleUtils       as utl_sc
from cogs.music.stats.fnc_scrobble_stats import StatsFunctions      as fnc_st
from cogs.utils.utl_general              import GeneralUtils        as utl_g
from cogs.utils.utl_pages                import PageUtils           as utl_p
from cogs.utils.utl_simple               import SimpleUtils         as utl_s
from cogs.utils.utl_trans                import TransformationUtils as utl_t

# YEAR IN REVIEW: a user's top genres, artists, albums and tracks of a calendar year, with rank arrows compared to the year before
# page 1: genres and artists, page 2: albums and tracks, each page with the biggest rises and drops of its two lists
# genres count like the genre wheel: each scrobble split across the genres of its release (or artist), with the user's own tag sources

SHOWN     = 10  # entries per top list
MOVE_TOP  = 15  # a rise ends and a drop starts within the top 15
MOVE_MIN  = 5   # a rise or drop needs at least 5 ranks
MOVES     = 3   # rises and drops shown per list (e.g. the top 3 genre rises, then the top 3 artist rises)
NAME_MAX  = 40  # characters of a shown name
FIELD_MAX = 1024 # characters of an embed field (whole lines only: the custom arrow emojis are about 32 characters each)
ARROWS    = ["change_up", "change_down", "change_new", "change_none"]
PAGES     = [("genre", "artist"), ("album", "track")]
TITLES    = {"genre": "Genres", "artist": "Artists", "album": "Albums", "track": "Tracks"}



class YearReviewFunctions():

    #########################################################################################################
    ##                                              data                                                   ##
    #########################################################################################################


    def default_year(now: int) -> int:
        """the current year from April on, up to March the year before (the new one has barely started)"""
        today = datetime.datetime.fromtimestamp(now, datetime.timezone.utc)
        return today.year - 1 if today.month <= 3 else today.year



    def parse_year(words: list[str], now: int) -> tuple:
        """(year, None) or (None, error text) of the words left after the user"""
        if not words:
            return YearReviewFunctions.default_year(now), None
        if len(words) > 1:
            return None, "Give only one year, like `2023`."
        year = utl_sc.calendar_year(words[0])
        if year is None:
            return None, utl_sc.year_error(words[0]) or f"`{utl_t.clean_text(words[0])}` isn't a year. Give a year like `2023`."
        return year, None



    def year_lists(lfm_name: str, since: int, until: int, sources: set) -> tuple:
        """({list type -> {key: (names, amount)}}, scrobbles, genre coverage text of the genre wheel) of the scrobbles after since up to until
        names: a tuple of the names (artist, album or track), for genres (genre name,)"""
        data  = fnc_gw.wheel_data([lfm_name], since, until, sources, DEFAULT_ENTITY_MODE)
        lists = {"genre": {key: ((data["shown"].get(key, key),), amount) for key, amount in data["plays"].items() if amount > 1e-9}}
        for wk_type in ["artist", "album", "track"]:
            lists[wk_type] = fnc_st.user_top_items(lfm_name, wk_type, since, until)
        return lists, data["scrobbles"], fnc_gw.coverage_text(data)



    def review_data(lfm_name: str, year: int, sources: set, now: int) -> dict:
        """lists, scrobbles and genre coverage of the year and the year before (empty before the first year with scrobbles)"""
        since, until, previous = utl_sc.top_bounds(("year", year), now)
        current = YearReviewFunctions.year_lists(lfm_name, since, until, sources)
        before  = YearReviewFunctions.year_lists(lfm_name, *previous, sources) if previous else ({t: {} for t in TITLES}, 0, "")
        return {"current": current[0], "previous": before[0], "scrobbles": (current[1], before[1]), "coverage": current[2]}



    def ranking(items: dict) -> dict:
        """key -> rank by amount (ties share a rank: 1, 2, 2, 4), ordered by rank, ties by key"""
        ordered = sorted(items.items(), key=lambda x: (-round(x[1][1], 6), x[0]))
        return utl_sc.competition_ranks([(key, round(amount, 6)) for key, (_, amount) in ordered])



    def moves(now_ranks: dict, before_ranks: dict) -> tuple[list, list]:
        """(rises, drops) as (key, rank before, rank now or None without plays now)
        rises: into the top MOVE_TOP from at least MOVE_MIN ranks lower, drops: out of the top MOVE_TOP of the year before by at least MOVE_MIN ranks (or to no plays)"""
        rises = [(k, before_ranks[k], r) for k, r in now_ranks.items() if r <= MOVE_TOP and k in before_ranks and before_ranks[k] - r >= MOVE_MIN]
        drops = [(k, r, now_ranks.get(k)) for k, r in before_ranks.items() if r <= MOVE_TOP and (k not in now_ranks or now_ranks[k] - r >= MOVE_MIN)]
        return rises, drops



    #########################################################################################################
    ##                                              text                                                   ##
    #########################################################################################################


    def item_text(wk_type: str, names: tuple) -> str:
        """'**name**' (genres, artists) or '**artist** - album/track': without addenda like brackets, shortened, markdown escaped"""
        if wk_type == "genre":
            return f"**{utl_t.clean_text_escape_markdown(utl_s.shorten(str(names[0]), NAME_MAX))}**"
        artist = f"**{utl_m.shown_name(names[0], 'artist', NAME_MAX)}**"
        if wk_type == "artist":
            return artist
        return f"{artist} - {utl_m.shown_name(names[1], wk_type, NAME_MAX)}"



    def field_text(lines: list[str]) -> str:
        """the lines that fit into an embed field, whole lines only"""
        return utl_s.fit_lines(lines, FIELD_MAX)[0].rstrip("\n")



    def top_lines(wk_type: str, data: dict, ranks: dict, arrows: dict) -> str:
        """the top SHOWN of the year: '<arrow> 1. **name**' (arrows: emoji name -> emoji of the rank compared to the year before, None: no arrows)"""
        now_ranks, before_ranks = ranks[wk_type]
        lines = []
        for key, rank in list(now_ranks.items())[:SHOWN]:
            arrow = f"{arrows[fnc_st.rank_change(key, now_ranks, before_ranks)]} " if arrows else ""
            lines.append(f"{arrow}{rank}. {YearReviewFunctions.item_text(wk_type, data['current'][wk_type][key][0])}")
        return YearReviewFunctions.field_text(lines) if lines else "-"



    def move_lines(types: tuple, data: dict, ranks: dict, arrows: dict) -> tuple[str, str]:
        """(rises, drops) of the lists of a page: the biggest MOVES of each list in the page's order (drops to no plays first), '' if none
        (per list, as the lists differ in length: a long tail of artists or tracks would always beat the genres or albums by rank gap)"""
        rises, drops = [], []
        for wk_type in types:
            up, down = YearReviewFunctions.moves(*ranks[wk_type])
            up.sort(key=lambda m: (-(m[1] - m[2]), m[2]))
            down.sort(key=lambda m: (m[2] is not None, -((m[2] or 0) - m[1]), m[1]))
            rises += [(wk_type, *m) for m in up[:MOVES]]
            drops += [(wk_type, *m) for m in down[:MOVES]]
        names = lambda wk_type, key: (data["current"][wk_type].get(key) or data["previous"][wk_type][key])[0]
        rise_text = [f"{arrows['change_up']} {YearReviewFunctions.item_text(t, names(t, k))} (from #{b} to #{n})" for t, k, b, n in rises]
        drop_text = [f"{arrows['change_down']} {YearReviewFunctions.item_text(t, names(t, k))} (from #{b} to {f'#{n}' if n else 'no plays'})" for t, k, b, n in drops]
        return YearReviewFunctions.field_text(rise_text), YearReviewFunctions.field_text(drop_text)



    def page_parts(year: int, data: dict, own: bool) -> list[dict]:
        """{"description", "fields": [(name, value, inline)], "footer"} of page 1: genres and artists and page 2: albums and tracks
        (arrows, rises and drops only if the year before has scrobbles), own: 'Your top ...'"""
        ranks   = {t: (YearReviewFunctions.ranking(data["current"][t]), YearReviewFunctions.ranking(data["previous"][t])) for t in TITLES}
        before  = data["scrobbles"][1] > 0
        intro   = (f"**{data['scrobbles'][0]:,}** scrobbles in {year}" + (f" ({data['scrobbles'][1]:,} in {year - 1})" if before else "") + ".\n"
                   + f"{'Your top' if own else 'Top'} genres, artists, albums and tracks of {year}" + (f" compared to {year - 1}." if before else "."))
        footer  = data["coverage"]
        arrows  = {name: utl_g.emoji(name) for name in ARROWS} if before else None # (each lookup opens botsettings.db)
        result  = []
        for types in PAGES:
            fields = [(TITLES[wk_type], YearReviewFunctions.top_lines(wk_type, data, ranks, arrows), True) for wk_type in types]
            if before:
                rises, drops = YearReviewFunctions.move_lines(types, data, ranks, arrows)
                fields += [(name, text, False) for name, text in [("Rises", rises), ("Drops", drops)] if text]
            result.append({"description": intro, "fields": fields, "footer": footer})
        return result



    async def year_review(ctx, args: list[str]) -> None:
        member, lfm_name, rest = await utl_m.user_and_lfm(ctx, args)
        if lfm_name is None:
            return
        now = utl_s.utcnow()
        year, error = YearReviewFunctions.parse_year(rest, now)
        if error:
            await ctx.send(error)
            return
        async with ctx.typing():
            sources = await asyncio.to_thread(utl_gd.user_sources, member.id)
            data    = await asyncio.to_thread(YearReviewFunctions.review_data, lfm_name, year, sources, now)
        if not data["scrobbles"][0]:
            await ctx.send(f"No scrobbles of {discord.utils.escape_markdown(member.display_name)} in {year}. {utl_g.emoji('disappointed')}")
            return
        pages = []
        for part in YearReviewFunctions.page_parts(year, data, member.id == ctx.author.id):
            embed = discord.Embed(description=part["description"], color=member.colour)
            embed.set_author(name=utl_m.user_header(member, f"{year} in review"), icon_url=member.display_avatar.url, url=f"https://www.last.fm/user/{lfm_name}")
            for name, value, inline in part["fields"]:
                embed.add_field(name=name, value=value, inline=inline)
            embed.set_footer(text=part["footer"])
            pages.append(embed)
        await utl_p.send(ctx, "year review", pages, numbered=True)

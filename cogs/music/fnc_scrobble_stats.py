import asyncio
import calendar
import discord
import io
import math
import sqlite3
import time

import cogs.music.utl_plays_graph as utl_pg
from cogs.music.fnc_scrobble_info import ScrobbleInfoFunctions as fnc_si
from cogs.music.fnc_whoknows   import WhoKnowsFunctions   as fnc_wk
from cogs.music.utl_caches     import CacheUtils          as utl_ca
from cogs.music.utl_caches     import PLAYS_TABLE
from cogs.music.utl_music      import MusicUtils          as utl_m
from cogs.music.utl_scrobbles  import ScrobbleUtils       as utl_sc
from cogs.music.utl_scrobbles  import MIN_VALID_TIME, NOT_GIVEN, SORTING_RULES
from cogs.utils.utl_discord    import DiscordUtils        as utl_d
from cogs.utils.utl_general    import GeneralUtils        as utl_g
from cogs.utils.utl_simple     import SimpleUtils         as utl_s
from cogs.utils.utl_trans      import TransformationUtils as utl_t
from cogs.utils.utl_time       import DAY

# TOP LISTS AND PLAY COUNTS FROM THE SCROBBLE DATABASE (databases/music/fm.db, table scrobbles)


TOP_COLOUR        = 0x4682b4 # steel blue
USER_PAGE_LENGTH  = 15
SERVER_PAGE_LENGTH = 10
SERVER_TOP_MAX    = 100
SERVER_PLAYS_TOP  = 3        # listeners named in the server plays embed
GRAPH_FILE        = "plays.png"
ALBUM_FLAGS       = ["--albums", "--album", "--releases", "--release"] # server artist plays: the graph's bars split by album (also the command sapa)
NO_ALBUM          = "(no album)"
CACHED_TYPES      = ["artist", "genre"] # targets the plays cache (plays per user, artist and month) can count
CACHED_SCOPE_MONTHS = 24                  # raw reads of up to this many months are narrowed with the plays cache (to the users and artists with plays in them)
KEY_COLUMNS       = {"artist": ("artist_key",), "album": ("artist_key", "album_key"), "track": ("artist_key", "track_key")}
NAME_COLUMNS      = {"artist": ("artist_full",), "album": ("artist_full", "album_full"), "track": ("artist_full", "track_full")}



class StatsFunctions():

    #########################################################################################################
    ##                                           utility                                                   ##
    #########################################################################################################


    async def user_target(ctx, args: list[str], wk_type: str, with_time: bool = False):
        """(member, lfm_name, target, timeframe) for a user's plays of an artist/album/track, target None if there is no usable account or nothing was found
        without artist: the artist the user scrobbled it most of (then the server members), with '--all' all matching artists combined
        with_time: a timeframe can be given besides the name (see split_artist_options), otherwise the timeframe is NOT_GIVEN"""
        argument, combine = utl_m.split_all_flag(' '.join(args))
        member, lfm_name, rest = await utl_m.user_and_lfm(ctx, argument.split())
        if lfm_name is None:
            return member, None, None, NOT_GIVEN
        artist_from = None
        if not combine and wk_type != "genre":
            artist_from = [[lfm_name]] + ([list(utl_m.server_lfm_members(ctx.guild, ["wk_banned"]))] if ctx.guild else [])
        if with_time:
            timelength, target = await StatsFunctions.plays_target(ctx, rest, wk_type, artist_from)
            return member, lfm_name, target, timelength
        return member, lfm_name, await fnc_wk.find_target(ctx, ' '.join(rest), wk_type, artist_from), NOT_GIVEN



    async def genre_target(ctx, words: list[str]):
        """target of the plays of a genre: the artists with a tag containing each genre (several separated by commas, see fnc_scrobble_info.genre_artist_keys), None if there is none"""
        genre_text = ' '.join(words).strip()
        problem = fnc_si.genre_problem(genre_text)
        if problem:
            await ctx.send(problem)
            return None
        genres = fnc_si.genre_search(genre_text)
        artist_keys = await asyncio.to_thread(fnc_si.genre_artist_keys, genres)
        if not artist_keys:
            await ctx.send(f"No artists with this genre found {utl_g.emoji('disappointed')}")
            return None
        name = ', '.join(fnc_si.genre_pieces(genre_text))[:100] # (escaped where it is shown as text: the graph image uses it too)
        return {"type": "genre", "artist_keys": artist_keys, "header": f"{name} artists"}



    async def artist_options(ctx, *args):
        """utl_sc.split_artist_options(*args) in a thread, None after sending the error of a year without scrobbles ('--1999')"""
        try:
            return await asyncio.to_thread(utl_sc.split_artist_options, *args)
        except ValueError as e:
            await ctx.send(str(e))
            return None



    async def plays_target(ctx, args: list[str], wk_type: str, artist_from=None) -> tuple:
        """(timeframe, target or None) from arguments without user: a genre, or an artist/album/track (see fnc_whoknows.find_target)"""
        options = await StatsFunctions.artist_options(ctx, args, NOT_GIVEN, "c", wk_type, False, True)
        if options is None:
            return NOT_GIVEN, None
        timelength, _, rest = options
        if wk_type == "genre":
            return timelength, await StatsFunctions.genre_target(ctx, rest)
        return timelength, await fnc_wk.find_target(ctx, ' '.join(rest), wk_type, artist_from)



    def best_names(rows, key_len: int) -> dict:
        """keys -> most common spelling, from rows (keys..., names..., count)"""
        best = {}
        for row in rows:
            keys, names, count = tuple(row[:key_len]), tuple(row[key_len:2*key_len]), utl_s.force_integer(row[-1])
            if keys not in best or count > best[keys][1]:
                best[keys] = (names, count)
        return {k: v[0] for k, v in best.items()}



    def display(names: tuple, wk_type: str) -> str:
        artist = utl_m.shown_name(names[0])
        return f"**{artist}**" if wk_type == "artist" else f"**{artist}** - {utl_m.shown_name(names[1], wk_type)}"



    #########################################################################################################
    ##                                           user top                                                  ##
    #########################################################################################################


    def user_top_fetch(lfm_name: str, wk_type: str, since, until=None) -> list[tuple]:
        """(display name, plays) sorted by plays, of the scrobbles after since (None: from the beginning) up to until (None: up to now)"""
        result = [(StatsFunctions.display(names, wk_type), n) for names, n in StatsFunctions.user_top_items(lfm_name, wk_type, since, until).values()]
        result.sort(key=lambda x: x[1], reverse=True)
        return result



    def user_top_items(lfm_name: str, wk_type: str, since, until=None) -> dict:
        """keys -> (most common spelling of the names, plays) of the scrobbles after since (None: from the beginning) up to until (None: up to now)"""
        keys, names = KEY_COLUMNS[wk_type], NAME_COLUMNS[wk_type]
        conFm = utl_m.fm_connection()
        curFm = conFm.cursor()
        times, params = utl_sc.time_condition(since, until)
        rows = curFm.execute(f"SELECT {', '.join(keys + names)}, COUNT(*) FROM scrobbles WHERE lfm_name = ?{times} GROUP BY {', '.join(keys + names)}", [lfm_name] + params).fetchall()

        plays = {}
        for row in rows:
            k = tuple(row[:len(keys)])
            if any(x in [None, ""] for x in k):
                continue
            plays[k] = plays.get(k, 0) + utl_s.force_integer(row[-1])
        spelled = StatsFunctions.best_names(rows, len(keys))
        return {k: (spelled[k], n) for k, n in plays.items()}



    async def user_top(ctx, args: list[str], wk_type: str) -> None:
        member, lfm_name, rest = await utl_m.user_and_lfm(ctx, args)
        if lfm_name is None:
            return
        timelength, rest = utl_sc.parse_timeframe(rest, 30*DAY)
        if utl_sc.timeframe_error(rest):
            await ctx.send(utl_sc.timeframe_error(rest))
            return
        since, until, _ = utl_sc.top_bounds(timelength, utl_s.utcnow())

        async with ctx.typing():
            result = await asyncio.to_thread(StatsFunctions.user_top_fetch, lfm_name, wk_type, since, until)
        lines  = [f"`{i}.` {name} - *{plays} plays*" for i, (name, plays) in enumerate(result, start=1)] or [f"no scrobbles in this timeframe {utl_g.emoji('disappointed')}"]
        header = f"Top {wk_type}s of {member.display_name} ({utl_sc.period_name(timelength)}) 📊"
        footer = f"{len(result)} different {wk_type}s - {sum(x[1] for x in result)} plays in total"
        await utl_d.embed_pages(ctx, header, utl_d.line_pages(lines, USER_PAGE_LENGTH), TOP_COLOUR, footer, True)



    #########################################################################################################
    ##                                          server top                                                 ##
    #########################################################################################################


    def item_rows(curFm, lfm_names: list[str], wk_type: str, start, end, artist_key: str = None) -> list[tuple]:
        """rows (lfm_name, keys..., names..., plays) of the scrobbles after start (None: from the beginning) up to end (None: up to now)"""
        keys, names = KEY_COLUMNS[wk_type], NAME_COLUMNS[wk_type]
        conditions, params = utl_sc.time_condition(start, end)
        if artist_key is not None:
            conditions, params = " AND artist_key = ?" + conditions, [artist_key] + params
        rows = []
        for placeholders, chunk in fnc_wk.name_chunks(lfm_names):
            query = f"SELECT lfm_name, {', '.join(keys + names)}, COUNT(*) FROM scrobbles WHERE lfm_name IN ({placeholders}){conditions} GROUP BY lfm_name, {', '.join(keys + names)}"
            rows += curFm.execute(query, chunk + params).fetchall()
        return rows



    def cached_artist_rows(curFm, lfm_names: list[str], months) -> list[tuple]:
        """rows (lfm_name, artist_key, plays) from the plays cache: of the months from months[0] up to before months[1], all months (also scrobbles without valid time) if months is None"""
        condition, params = ("", []) if months is None else (" AND month >= ? AND month < ?", list(months))
        rows = []
        for placeholders, chunk in fnc_wk.name_chunks(lfm_names):
            rows += curFm.execute(f"SELECT lfm_name, artist_key, SUM(plays) FROM {PLAYS_TABLE} WHERE lfm_name IN ({placeholders}) AND artist_key != ''{condition} GROUP BY 1, 2", chunk + params).fetchall()
        return rows



    def period_items(curFm, lfm_names: list[str], wk_type: str, start, end, artist_key: str = None, cached: bool = False) -> tuple[dict, int]:
        """(items, number of users with scrobbles) of the scrobbles after start (None: from the beginning) up to end (None: up to now)
        per item key: key, plays, listeners, score (sum of square roots of each listener's plays), name (None if it only has plays from the cache, see fill_names)
        cached: artists of all users from the plays cache (complete months from it, the incomplete months at both ends from the scrobbles)"""
        key_len = len(KEY_COLUMNS[wk_type])
        user_plays = {} # (key, lfm_name) -> plays
        def add(k: tuple, lfm_name: str, plays) -> None:
            if not any(x in [None, ""] for x in k):
                user_plays[(k, lfm_name)] = user_plays.get((k, lfm_name), 0) + utl_s.force_integer(plays)

        ranges, cache_rows = [(start, end)], []
        if cached and wk_type == "artist" and artist_key is None:
            if start is None and end is None:
                ranges, cache_rows = [], StatsFunctions.cached_artist_rows(curFm, lfm_names, None)
            elif start is not None:
                until = end if end is not None else utl_s.utcnow()
                cut_ranges, months = StatsFunctions.cached_months(start, until)
                if months is not None:
                    cache_rows = StatsFunctions.cached_artist_rows(curFm, lfm_names, months)
                    ranges = [(a, None if end is None and b == until else b) for a, b in cut_ranges] # (up to now stays open, as without the cache)
        rows = []
        for range_start, range_end in ranges:
            rows += StatsFunctions.item_rows(curFm, lfm_names, wk_type, range_start, range_end, artist_key)
        for row in rows:
            add(tuple(row[1:1+key_len]), row[0], row[-1])
        for lfm_name, key, plays in cache_rows:
            add((key,), lfm_name, plays)
        spelled = StatsFunctions.best_names([row[1:] for row in rows], key_len)

        items = {}
        for (k, _), plays in user_plays.items():
            item = items.setdefault(k, {"key": k, "plays": 0, "listeners": 0, "score": 0.0, "name": StatsFunctions.display(spelled[k], wk_type) if k in spelled else None})
            item["plays"]     += plays
            item["listeners"] += 1
            item["score"]     += math.sqrt(plays)
        return items, len({name for (_, name) in user_plays})



    def fill_names(items: dict, rule: str, lfm_names: list[str]) -> None:
        """names of the shown artists that only have plays from the cache: the name stored in the artist info, else the most scrobbled spelling among the users"""
        missing = [item["key"][0] for item in StatsFunctions.sort_items(items, rule)[:SERVER_TOP_MAX] if item["name"] is None]
        if not missing:
            return
        names = fnc_si.stored_artist_names(missing)
        rest  = [key for key in missing if key not in names]
        names.update(utl_m.artist_spellings(rest, lfm_names) if rest else {})
        for key in missing:
            items[(key,)]["name"] = StatsFunctions.display((names.get(key, key),), "artist")



    def server_top_fetch(lfm_names: list[str], wk_type: str, since, until, previous, artist_key: str = None, rule: str = "c") -> tuple[dict, int, dict]:
        """(items, number of users with scrobbles, items of the previous period) for the scrobbles after since up to until (see top_bounds)
        previous: (since, until) of the period before, None to skip it (its items are then empty)
        artist_key: only items of this artist (wk_type album/track), rule: the sorting (the shown items get names)
        artists of all users are counted with the plays cache if it is ready (host setting 'genre caches')"""
        return StatsFunctions.without_cache_on_error(StatsFunctions.server_top_counts, lfm_names, wk_type, since, until, previous, artist_key, rule)



    def server_top_counts(lfm_names: list[str], wk_type: str, since, until, previous, artist_key, rule: str, cache: bool) -> tuple[dict, int, dict]:
        conFm  = utl_m.fm_connection()
        curFm  = conFm.cursor()
        cached = cache and wk_type == "artist" and artist_key is None and utl_ca.plays_ready(curFm)
        items, active = StatsFunctions.period_items(curFm, lfm_names, wk_type, since, until, artist_key, cached)
        previous_items = {}
        if previous is not None:
            previous_items, _ = StatsFunctions.period_items(curFm, lfm_names, wk_type, previous[0], previous[1], artist_key, cached)
        if cached:
            StatsFunctions.fill_names(items, rule, lfm_names)
        return items, active, previous_items



    def sort_key(item: dict, rule: str) -> tuple:
        if rule == "l":
            return (item["listeners"], item["plays"])
        if rule == "p":
            return (item["plays"], item["listeners"])
        return (item["score"], item["listeners"])



    def sort_items(items: dict, rule: str) -> list[dict]:
        return sorted(items.values(), key=lambda x: StatsFunctions.sort_key(x, rule), reverse=True)



    def ranks(items: dict, rule: str) -> dict:
        """item key -> rank by the sorting rule, items that are equal by it share a rank (1, 2, 2, 4)"""
        return utl_sc.competition_ranks([(item["key"], StatsFunctions.sort_key(item, rule)) for item in StatsFunctions.sort_items(items, rule)])



    def rank_change(key, current: dict, previous: dict) -> str:
        """emoji name of the rank movement: change_new without rank in the previous period, else change_up/change_down/change_none"""
        if key not in previous:
            return "change_new"
        if current[key] < previous[key]:
            return "change_up"
        if current[key] > previous[key]:
            return "change_down"
        return "change_none"



    async def server_top(ctx, args: list[str], wk_type: str) -> None:
        """top artists/albums/tracks of the server, sorted by score, plays or listeners"""
        timelength, rest = utl_sc.parse_timeframe(args, 7*DAY)
        if utl_sc.timeframe_error(rest):
            await ctx.send(utl_sc.timeframe_error(rest))
            return
        rule = next((SORTING_RULES[a.lower()] for a in rest if a.lower() in SORTING_RULES), "c")
        await StatsFunctions.send_server_list(ctx, wk_type, timelength, rule)



    async def send_server_list(ctx, wk_type: str, timelength, rule: str, target: dict = None) -> None:
        """fetches and sends the server's top items in the timeframe (only those of the target artist if given)"""
        since, until, previous_bounds = utl_sc.top_bounds(timelength, utl_s.utcnow())

        async with ctx.typing():
            members = utl_m.server_lfm_members(ctx.guild, ["wk_banned"])
            if not members:
                await ctx.send("No one on this server has a last.fm account set.")
                return
            artist_key = target["artist_key"] if target else None
            items, active, previous = await asyncio.to_thread(StatsFunctions.server_top_fetch, list(members), wk_type, since, until, previous_bounds, artist_key, rule)

        header = f"Top {target['header'] + ' ' if target else ''}{wk_type}s on {ctx.guild.name} ({utl_sc.period_name(timelength)}) 📊"
        sorted_items = StatsFunctions.sort_items(items, rule)
        # arrows: rank compared to the previous period of the same length (the year before for a year), by the same sorting rule
        current_ranks  = StatsFunctions.ranks(items, rule)
        previous_ranks = StatsFunctions.ranks(previous, rule)
        # score in percent: relative to the best item if every active user had listened to it like its listeners did
        max_item  = max(sorted_items, key=lambda x: (x["score"], x["listeners"]), default=None)
        factor    = (max_item["score"] * max(active, 1) / max_item["listeners"]) if max_item else 1

        lines = []
        for i, item in enumerate(sorted_items[:SERVER_TOP_MAX], start=1):
            change = ""
            if previous: # (no arrows for all time, and none if nothing was played in the previous period)
                change = " " + utl_g.emoji(StatsFunctions.rank_change(item["key"], current_ranks, previous_ranks))
            score = round(item["score"] / factor * 100) if factor else 0
            lines.append(f"`{i}.`{change} {item['name']}\n>> {item['listeners']} listeners - *{item['plays']} plays* (score: {score}%)")
        if not lines:
            lines = [f"no scrobbles in this timeframe {utl_g.emoji('disappointed')}"]
        footer = f"{len(items)} different {wk_type}s - {sum(x['plays'] for x in items.values())} plays in total"
        await utl_d.embed_pages(ctx, header, utl_d.line_pages(lines, SERVER_PAGE_LENGTH), TOP_COLOUR, footer, True)



    async def server_artist_top(ctx, args: list[str], wk_type: str) -> None:
        """top albums/tracks of an artist on the server"""
        options = await StatsFunctions.artist_options(ctx, args, None, "c", "artist", True, True)
        if options is None:
            return
        timelength, rule, rest = options

        async with ctx.typing():
            target = await fnc_wk.find_target(ctx, ' '.join(rest), "artist")
        if target is not None:
            await StatsFunctions.send_server_list(ctx, wk_type, timelength, rule, target)



    #########################################################################################################
    ##                                       user plays of an artist                                       ##
    #########################################################################################################


    def artist_items_fetch(lfm_name: str, artist_key: str, wk_type: str, since=None, until=None) -> list[tuple]:
        """(name, plays) of the albums/tracks of an artist, of the scrobbles after since up to until (None: no limit)"""
        key, name = ("album_key", "album_full") if wk_type == "album" else ("track_key", "track_full")
        times, params = utl_sc.time_condition(since, until)
        conFm = utl_m.fm_connection()
        curFm = conFm.cursor()
        rows  = curFm.execute(f"SELECT {key}, {name}, COUNT(*) FROM scrobbles WHERE lfm_name = ? AND artist_key = ?{times} GROUP BY {key}, {name}", [lfm_name, artist_key] + params).fetchall()
        return StatsFunctions.named_plays(rows, wk_type)



    def named_plays(rows, wk_type: str) -> list[tuple]:
        """(shown name, plays) sorted by plays, from rows (key, spelling, count): the plays of all spellings of a key added up, shown with its most common spelling"""
        plays = {}
        for k, _, count in rows:
            if k:
                plays[k] = plays.get(k, 0) + utl_s.force_integer(count)
        spelled = StatsFunctions.best_names(rows, 1)
        result  = [(utl_t.clean_text_escape_markdown(utl_m.addendum_filter(str(spelled[(k,)][0] or ""), wk_type).strip()), n) for k, n in plays.items()]
        result.sort(key=lambda x: x[1], reverse=True)
        return result



    async def artist_items(ctx, args: list[str], wk_type: str) -> None:
        """a user's top albums/tracks of an artist"""
        member, lfm_name, rest = await utl_m.user_and_lfm(ctx, args)
        if lfm_name is None:
            return
        options = await StatsFunctions.artist_options(ctx, rest, None, "c", "artist", False, True)
        if options is None:
            return
        timelength, _, rest = options
        since, until, _ = utl_sc.top_bounds(timelength, utl_s.utcnow())
        async with ctx.typing():
            target = await fnc_wk.find_target(ctx, ' '.join(rest), "artist")
            if target is None:
                return
            result = await asyncio.to_thread(StatsFunctions.artist_items_fetch, lfm_name, target["artist_key"], wk_type, since, until)

        empty  = f"no {wk_type} plays of this artist{' in this timeframe' if timelength is not None else ''} {utl_g.emoji('disappointed')}"
        lines  = [f"`{i}.` **{name}** - *{plays} plays*" for i, (name, plays) in enumerate(result, start=1)] or [empty]
        title  = f"{target['header'][:128]} {wk_type} plays{utl_sc.period_suffix(timelength)}"
        header = utl_m.user_header(member, title)
        footer = f"{len(result)} {wk_type}s - {sum(x[1] for x in result)} plays"
        await utl_d.embed_pages(ctx, header, utl_d.line_pages(lines, USER_PAGE_LENGTH), member.colour, footer, True)



    #########################################################################################################
    ##                                    user plays of artist/album/track                                 ##
    #########################################################################################################


    def without_cache_on_error(function, *args):
        """function(*args) with the plays cache, again without it if its table vanished meanwhile (switched off or fm.db replaced during the command)"""
        try:
            return function(*args, True)
        except sqlite3.OperationalError as e:
            if PLAYS_TABLE not in str(e):
                raise
            return function(*args, False)



    def plays_fetch(lfm_names: list[str], target: dict, since, until: int = None) -> dict:
        """lfm_name -> (plays, plays after since up to until) of users with plays (see plays_counts)"""
        return StatsFunctions.without_cache_on_error(StatsFunctions.plays_counts, lfm_names, target, since, until)



    def plays_counts(lfm_names: list[str], target: dict, since, until, cache: bool) -> dict:
        """lfm_name -> (plays, plays after since up to until) of users with plays (since None: no recent plays)
        two queries: the totals only need the index of users and keys (no row reads), the recent plays the index of users and times
        (one query reading utc_time of every play was much slower for a genre with hundreds of thousands of plays)
        with the plays cache: totals from it, the recent plays only of the users and artists it has plays of in these months"""
        cond, params = utl_m.condition(target)
        curFm  = utl_m.fm_connection().cursor()
        cached = cache and StatsFunctions.plays_cached(target, curFm)
        totals = f"SELECT lfm_name, SUM(plays) FROM {PLAYS_TABLE}" if cached else "SELECT lfm_name, COUNT(*) FROM scrobbles"
        result = {}
        for placeholders, chunk in fnc_wk.name_chunks(lfm_names):
            for name, total in curFm.execute(f"{totals} WHERE lfm_name IN ({placeholders}) AND {cond} GROUP BY lfm_name", chunk + params).fetchall():
                result[name] = (utl_s.force_integer(total), 0)
        if since is None:
            return result
        end = until if until is not None else 2**62
        for name, recent in StatsFunctions.raw_rows(curFm, lfm_names, target, since, end, "", cached):
            if name in result:
                result[name] = (result[name][0], utl_s.force_integer(recent))
        return result



    def raw_rows(cur, lfm_names: list[str], target: dict, start: int, end: int, group: str, cached: bool) -> list[tuple]:
        """rows (lfm_name, [group,] plays) of the scrobbles after start up to end, grouped by lfm_name and the SQL expression group (if given)
        with the plays cache (cached) only of the users and artists with plays in these months: a genre has hundreds of artists,
        each user and artist pair costs an index lookup, even for a few days of scrobbles"""
        if cached:
            lfm_names, target = StatsFunctions.cached_scope(cur, lfm_names, target, start, end)
        cond, params = utl_m.condition(target)
        columns = f"lfm_name, {group}, COUNT(*)" if group else "lfm_name, COUNT(*)"
        rows = []
        for placeholders, chunk in fnc_wk.name_chunks(lfm_names):
            query = f"SELECT {columns} FROM scrobbles WHERE lfm_name IN ({placeholders}) AND {cond} AND utc_time > ? AND utc_time <= ? GROUP BY {'1, 2' if group else '1'}"
            rows += cur.execute(query, chunk + params + [start, end]).fetchall()
        return rows



    def cached_scope(cur, lfm_names: list[str], target: dict, start: int, end: int) -> tuple:
        """(users, target) narrowed to the users and artists the plays cache has plays of in the months of the plays after start up to end
        (unchanged for more than CACHED_SCOPE_MONTHS months, e.g. all time)"""
        if end - start > CACHED_SCOPE_MONTHS * 31 * DAY:
            return lfm_names, target
        months, month = [], utl_pg.unit_start(max(start + 1, MIN_VALID_TIME), "month")
        while month <= min(end, 2**40):
            months.append(utl_pg.bucket_key(month, "month"))
            month = utl_pg.next_start(month, "month")
        cond, params = utl_m.condition(target)
        users, artists = set(), set()
        for placeholders, chunk in fnc_wk.name_chunks(lfm_names):
            query = f"SELECT DISTINCT lfm_name, artist_key FROM {PLAYS_TABLE} WHERE lfm_name IN ({placeholders}) AND {cond} AND month IN ({','.join('?' for _ in months)})"
            for name, artist in cur.execute(query, chunk + params + months).fetchall():
                users.add(name)
                artists.add(artist)
        if target["type"] == "genre":
            target = dict(target, artist_keys=artists)
        return sorted(users), target



    def graph_data(lfm_names: list[str], target: dict, period, now: int) -> tuple:
        """(bucket plan, lfm_name -> plays per bucket) for the plays graph (see graph_counts)"""
        return StatsFunctions.without_cache_on_error(StatsFunctions.graph_counts, lfm_names, target, period, now)



    def graph_counts(lfm_names: list[str], target: dict, period, now: int, cache: bool) -> tuple:
        """(bucket plan, lfm_name -> plays per bucket) for the plays graph of a timeframe or calendar year ('year', 2023),
        plan None if there are no plays (all time) or the year hasn't started
        all time starts with the first scrobble of the item (scrobbles without valid time are left out)
        with the plays cache: complete months from it, the rest from the scrobbles (see raw_rows)"""
        cond, params = utl_m.condition(target)
        curFm  = utl_m.fm_connection().cursor()
        cached = cache and StatsFunctions.plays_cached(target, curFm)
        plan, cut = StatsFunctions.graph_plan(curFm, lfm_names, target, period, now, cached)
        if plan is None:
            return None, {}
        raw_ranges, months = [(cut, plan["until"])], None
        if plan["unit"] in ["month", "year"] and cached:
            raw_ranges, months = StatsFunctions.cached_months(cut, plan["until"])
        grouped = {}
        def add(rows) -> None:
            for name, key, count in rows:
                grouped.setdefault(name, {})[key] = grouped.get(name, {}).get(key, 0) + utl_s.force_integer(count)
        for start, end in raw_ranges:
            add(StatsFunctions.raw_rows(curFm, lfm_names, target, start, end, utl_pg.group_sql(plan["unit"], plan.get("origin", utl_pg.MONDAY)), cached))
        if months is not None:
            key = "month" if plan["unit"] == "month" else "substr(month, 1, 4)"
            for placeholders, chunk in fnc_wk.name_chunks(lfm_names):
                add(curFm.execute(f"SELECT lfm_name, {key}, SUM(plays) FROM {PLAYS_TABLE} WHERE lfm_name IN ({placeholders}) AND {cond} AND month >= ? AND month < ? GROUP BY 1, 2",
                                  chunk + params + list(months)).fetchall())
        return plan, {name: utl_pg.counts_of(keys, plan) for name, keys in grouped.items()}



    def graph_plan(curFm, lfm_names: list[str], target: dict, period, now: int, cached: bool) -> tuple:
        """(bucket plan, the time after which the graph's scrobbles count) of the plays graph of a timeframe or calendar year, (None, None) if there are
        no plays (all time) or the year hasn't started; all time starts with the first scrobble of the item (scrobbles without valid time are left out)
        weekly bars start on the day of the host setting 'week start' (in UTC)"""
        first = StatsFunctions.first_play(curFm, lfm_names, target, cached) if period is None else None
        plan  = utl_pg.period_plan(period, now, first, utl_pg.week_origin(utl_g.week_start()[0]))
        if plan is None:
            return None, None
        return plan, plan["since"] if plan["since"] is not None else MIN_VALID_TIME - 1



    def album_graph_data(lfm_names: list[str], target: dict, period, now: int) -> tuple:
        """(bucket plan, (artist_key, album_key) -> plays per bucket, (artist_key, album_key) -> shown name, lfm_name -> plays per bucket)
        of the users' scrobbles of the target for the plays graph split by album (from the scrobbles: the plays cache has no albums),
        plan None if there are no plays (all time); the plays per user are the same as graph_counts' (for the listeners and top listeners)
        shown name: the most common spelling, NO_ALBUM for scrobbles without album, with the artist if the target has several (--all)"""
        cond, params = utl_m.condition(target)
        curFm = utl_m.fm_connection().cursor()
        plan, cut = StatsFunctions.graph_plan(curFm, lfm_names, target, period, now, False)
        if plan is None:
            return None, {}, {}, {}
        group = utl_pg.group_sql(plan["unit"], plan.get("origin", utl_pg.MONDAY))
        grouped, spellings, artists, users = {}, {}, {}, {}
        for placeholders, chunk in fnc_wk.name_chunks(lfm_names):
            rows = curFm.execute(f"""SELECT artist_key, album_key, album_full, MAX(artist_full), {group}, lfm_name, COUNT(*) FROM scrobbles
                                     WHERE lfm_name IN ({placeholders}) AND {cond} AND utc_time > ? AND utc_time <= ? GROUP BY 1, 2, 3, 5, 6""",
                                 chunk + params + [cut, plan["until"]]).fetchall()
            for artist_key, album_key, album_full, artist_full, bucket, lfm_name, count in rows:
                key, count = (str(artist_key or ""), str(album_key or "")), utl_s.force_integer(count)
                buckets = grouped.setdefault(key, {})
                buckets[bucket] = buckets.get(bucket, 0) + count
                buckets = users.setdefault(lfm_name, {})
                buckets[bucket] = buckets.get(bucket, 0) + count
                names = spellings.setdefault(key, {})
                names[str(album_full or "")] = names.get(str(album_full or ""), 0) + count
                artists.setdefault(key[0], str(artist_full or ""))
        several = len({key[0] for key in grouped}) > 1
        shown = {}
        for key, names in spellings.items():
            name = max(names.items(), key=lambda x: (x[1], x[0]))[0] if key[1] else NO_ALBUM
            shown[key] = f"{name} ({artists[key[0]]})" if several else name
        return (plan, {key: utl_pg.counts_of(buckets, plan) for key, buckets in grouped.items()}, shown,
                {name: utl_pg.counts_of(buckets, plan) for name, buckets in users.items()})



    def split_album_flag(argument: str) -> tuple:
        """(argument without --albums/--album/--releases/--release, whether one was given)"""
        words = argument.split()
        return ' '.join(w for w in words if w.lower() not in ALBUM_FLAGS), any(w.lower() in ALBUM_FLAGS for w in words)



    def first_play(cur, lfm_names: list[str], target: dict, cached: bool):
        """time of the users' first scrobble of the target with valid time, None if there is none
        with the plays cache: its first month, then the scrobbles of that month of the users and artists with plays in it"""
        if cached:
            cond, params = utl_m.condition(target)
            months = []
            for placeholders, chunk in fnc_wk.name_chunks(lfm_names):
                months.append(cur.execute(f"SELECT MIN(month) FROM {PLAYS_TABLE} WHERE lfm_name IN ({placeholders}) AND {cond} AND month != ''", chunk + params).fetchone()[0])
            months = [m for m in months if m]
            if not months:
                return None
            start = calendar.timegm(time.strptime(min(months), "%Y-%m"))
            lfm_names, target = StatsFunctions.cached_scope(cur, lfm_names, target, start - 1, utl_pg.next_start(start, "month") - 1)
        cond, params = utl_m.condition(target)
        first = None
        for placeholders, chunk in fnc_wk.name_chunks(lfm_names):
            found = cur.execute(f"SELECT MIN(utc_time) FROM scrobbles WHERE lfm_name IN ({placeholders}) AND {cond} AND utc_time >= ?", chunk + params + [MIN_VALID_TIME]).fetchone()[0]
            if found is not None:
                first = min(first, utl_s.force_integer(found)) if first is not None else utl_s.force_integer(found)
        return first



    def plays_cached(target: dict, cur) -> bool:
        """whether the plays of the target can be counted with the plays cache (host setting 'genre caches', see utl_caches)"""
        return target["type"] in CACHED_TYPES and utl_ca.plays_ready(cur)



    def cached_months(cut: int, until: int) -> tuple:
        """([(after, up to)] time ranges read from the scrobbles, (first month, month after the last) read from the plays cache) for the plays after cut up to until:
        the complete months from the cache, the incomplete months at both ends from the scrobbles (no months: everything from the scrobbles)"""
        first = utl_pg.unit_start(cut + 1, "month")
        if first != cut + 1:
            first = utl_pg.next_start(first, "month")
        end = utl_pg.unit_start(until + 1, "month") # (start of the month in which until isn't the last second: the months before are complete)
        if first >= end:
            return [(cut, until)], None
        ranges = [(start, stop) for start, stop in [(cut, first - 1), (end - 1, until)] if stop > start]
        return ranges, (utl_pg.bucket_key(first, "month"), utl_pg.bucket_key(end, "month"))



    async def graph_file(plan: dict, title: str, subtitle: str, series: list[tuple], others: bool = False):
        """discord file of the plays graph, None without Pillow, plays or if rendering failed (the embed is sent without graph)"""
        if not utl_pg.image_enabled or plan is None or not any(sum(counts) for _, counts in series):
            return None
        try:
            picture = await asyncio.to_thread(utl_pg.render, title, subtitle, plan, series, others)
        except Exception as e:
            utl_s.debug(f"Error while rendering plays graph: {e}")
            return None
        return discord.File(io.BytesIO(picture), filename=GRAPH_FILE)



    def plays_lines(total: int, recent: int, target: dict, timelength, where: str = "") -> str:
        """total plays and the plays in the timeframe (past week without timeframe, nothing for all time)"""
        text = f"**{total}** plays of {utl_t.clean_text_escape_markdown(target['header'][:256])}{where}"
        if timelength is NOT_GIVEN:
            text += f"\n{recent} in the past week"
        elif timelength is not None:
            text += f"\n{recent} {utl_sc.timeframe_text(timelength)}"
        return text



    async def target_footer(embed, target: dict, lfm_names: list[str]) -> None:
        """artist matches of an album/track without artist, the number of artists of a genre, else thumbnail and note about several matching artists"""
        if target["type"] == "genre":
            count = len(target["artist_keys"])
            embed.set_footer(text=f"{count:,} artist{'s' if count != 1 else ''} with a tag containing it (only artists with tag data, partial matches included)")
        elif "without artist" in target["type"]:
            artists = await asyncio.to_thread(fnc_wk.matched_artists, target, lfm_names)
            if artists:
                embed.set_footer(text=fnc_wk.matches_footer(target["type"], artists))
        else:
            if fnc_wk.thumbnail(target):
                embed.set_thumbnail(url=fnc_wk.thumbnail(target))
            note = fnc_wk.match_note(target)
            if note:
                embed.set_footer(text=note)



    async def user_plays(ctx, args: list[str], wk_type: str) -> None:
        """a user's plays of an artist/album/track, the plays in the timeframe (past week without) and a graph of the timeframe (all time without)
        album/track without artist: plays of the artist the user scrobbled it most of (or the server members, if the user has no plays)
        with '--all' the plays of all matching artists combined"""
        async with ctx.typing():
            member, lfm_name, target, timelength = await StatsFunctions.user_target(ctx, args, wk_type, True)
            if target is None:
                return
            now    = utl_s.utcnow()
            plays  = await asyncio.to_thread(StatsFunctions.plays_fetch, [lfm_name], target, *utl_sc.period_bounds(timelength, now))
            count, recent_count = plays.get(lfm_name, (0, 0))

            graph_time = timelength if timelength is not NOT_GIVEN else None
            plan, per_user = await asyncio.to_thread(StatsFunctions.graph_data, [lfm_name], target, graph_time, now)
            counts   = per_user.get(lfm_name, [])
            subtitle = f"{member.display_name} · {utl_sc.period_name(graph_time)} · {sum(counts):,} plays"
            picture  = await StatsFunctions.graph_file(plan, target["header"], subtitle, [(member.display_name, counts)])

        embed = discord.Embed(description=StatsFunctions.plays_lines(count, recent_count, target, timelength), color=member.colour)
        embed.set_author(name=f"{member.display_name}'s {wk_type} plays", icon_url=member.display_avatar.url)
        await StatsFunctions.target_footer(embed, target, [lfm_name])
        if picture is not None:
            embed.set_image(url=f"attachment://{GRAPH_FILE}")
        await ctx.send(embed=embed, file=picture)



    async def server_plays(ctx, args: list[str], wk_type: str, by_album: bool = False) -> None:
        """plays of an artist/album/track by the server's active members (without scrobble/who knows bans and inactivity role),
        top listeners and a stacked graph of the timeframe (all time without, the text then also shows the past week)
        album/track without artist: the artist the members scrobbled it most of, with '--all' all matching artists combined
        by_album (or --albums/--releases): the graph's bars of an artist split by album instead of by listener"""
        argument, combine = utl_m.split_all_flag(' '.join(args))
        argument, album_flag = StatsFunctions.split_album_flag(argument)
        by_album = by_album or album_flag
        if by_album and wk_type != "artist":
            await ctx.send(f"`--albums` only works for artist plays (`{ctx.bot.prfx}sap <artist> --albums` or `{ctx.bot.prfx}sapa <artist>`).")
            return
        async with ctx.typing():
            members = utl_m.server_lfm_members(ctx.guild, ["wk_banned"])
            if not members:
                await ctx.send("No one on this server has a last.fm account set.")
                return
            timelength, target = await StatsFunctions.plays_target(ctx, argument.split(), wk_type, None if combine else [list(members)])
            if target is None:
                return
            lfm_names = list(members)
            now    = utl_s.utcnow()
            plays  = await asyncio.to_thread(StatsFunctions.plays_fetch, lfm_names, target, *utl_sc.period_bounds(timelength, now))

            graph_time = timelength if timelength is not NOT_GIVEN else None
            names  = {name: members[name].display_name for name in lfm_names}
            if by_album:
                plan, per_album, album_names, per_user = await asyncio.to_thread(StatsFunctions.album_graph_data, lfm_names, target, graph_time, now)
                series, others = utl_pg.stack_series(per_album, album_names, noun="albums")
            else:
                plan, per_user = await asyncio.to_thread(StatsFunctions.graph_data, lfm_names, target, graph_time, now)
                series, others = utl_pg.stack_series(per_user, names)
            in_graph  = sum(sum(counts) for counts in per_user.values())
            listening = len([1 for counts in per_user.values() if sum(counts)])
            subtitle = f"{ctx.guild.name} · {utl_sc.period_name(graph_time)} · {in_graph:,} plays by {listening} listener{'s' if listening != 1 else ''}{' · by album' if by_album else ''}"
            picture  = await StatsFunctions.graph_file(plan, target["header"], subtitle, series, others)

        total     = sum(p[0] for p in plays.values())
        recent_count = sum(p[1] for p in plays.values())
        listeners = len(plays)
        text = StatsFunctions.plays_lines(total, recent_count, target, timelength, f" by {listeners} listener{'s' if listeners != 1 else ''}")
        # a timeframe: its exact plays (the graph starts at the start of its first bar, a whole day/week/month, so it can have more), all time: the graph's plays (with valid time)
        in_timeframe = {name: sum(counts) for name, counts in per_user.items()} if graph_time is None else {name: p[1] for name, p in plays.items()}
        ranked = sorted([(count, names[name]) for name, count in in_timeframe.items() if count], key=lambda x: (-x[0], x[1].lower()))
        if ranked and not by_album: # (by album: no top listeners)
            text += f"\n\nTop listeners ({utl_sc.period_name(graph_time)}):"
            for i, (count, name) in enumerate(ranked[:SERVER_PLAYS_TOP], start=1):
                text += f"\n`{i}.` {discord.utils.escape_markdown(name)} - *{count} plays*"
        embed = discord.Embed(description=text[:4096], color=TOP_COLOUR)
        embed.set_author(name=f"{ctx.guild.name} {wk_type} plays", icon_url=ctx.guild.icon.url if ctx.guild.icon else None)
        await StatsFunctions.target_footer(embed, target, lfm_names)
        if picture is not None:
            embed.set_image(url=f"attachment://{GRAPH_FILE}")
        await ctx.send(embed=embed, file=picture)



    def album_tracks_fetch(lfm_name: str, target: dict, since=None, until=None) -> tuple[list[tuple], list[str]]:
        """(track name, plays) of an album (of the scrobbles after since up to until, None: no limit) and artist matches (if album was given without artist)"""
        cond, params = utl_m.condition(target)
        times, time_params = utl_sc.time_condition(since, until)
        conFm = utl_m.fm_connection()
        curFm = conFm.cursor()
        rows  = curFm.execute(f"SELECT track_key, track_full, COUNT(*) FROM scrobbles WHERE lfm_name = ? AND {cond}{times} GROUP BY track_key, track_full", [lfm_name] + params + time_params).fetchall()
        artists = fnc_wk.matched_artists(target, [lfm_name]) if "without artist" in target["type"] else []
        return StatsFunctions.named_plays(rows, "track"), artists



    async def album_tracks(ctx, args: list[str]) -> None:
        """album without artist: the artist the user scrobbled it most of (or the server members, if the user has no plays)
        with '--all' the tracks of all matching artists combined"""
        async with ctx.typing():
            member, lfm_name, target, timelength = await StatsFunctions.user_target(ctx, args, "album", with_time=True)
            if target is None:
                return
            timelength = None if timelength is NOT_GIVEN else timelength
            since, until, _ = utl_sc.top_bounds(timelength, utl_s.utcnow())
            result, artists = await asyncio.to_thread(StatsFunctions.album_tracks_fetch, lfm_name, target, since, until)

        empty  = f"no plays of this album{' in this timeframe' if timelength is not None else ''} {utl_g.emoji('disappointed')}"
        lines  = [f"`{i}.` **{name}** - *{plays} plays*" for i, (name, plays) in enumerate(result, start=1)] or [empty]
        title  = f"{target['header'][:160]} track plays{utl_sc.period_suffix(timelength)}"
        header = utl_m.user_header(member, title)
        plays  = f"{sum(x[1] for x in result)} album plays"
        footer = fnc_wk.matches_footer(target["type"], artists, plays, 1500) or plays
        note   = fnc_wk.match_note(target)
        if note:
            footer += f"\n{note}"
        await utl_d.embed_pages(ctx, header, utl_d.line_pages(lines, USER_PAGE_LENGTH), member.colour, footer, True)

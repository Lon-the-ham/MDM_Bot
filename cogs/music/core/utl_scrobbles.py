import asyncio
import datetime
import math
import os
import pytz

from collections import Counter

from cogs.music.core.utl_music                 import MusicUtils          as utl_m, LastfmAccountError, LastfmKeyError, LastfmUnavailable
from cogs.music.maintenance.utl_image_requests import ImageRequestUtils   as utl_ir
from cogs.music.maintenance.utl_nsfw           import NsfwUtils           as utl_ns, SUGGESTION_TABLE
from cogs.utils.utl_discord                    import DiscordUtils        as utl_d
from cogs.utils.utl_general                    import GeneralUtils        as utl_g
from cogs.utils.utl_simple                     import SimpleUtils         as utl_s
from cogs.utils.utl_time                       import DAY, TIMEFRAMES, TIMEFRAME_NAMES
from cogs.utils.utl_time                       import TimeUtils           as utl_tm
from cogs.utils.utl_trans                      import TransformationUtils as utl_t

# CORE OF THE SCROBBLE DATABASE (databases/music/fm.db, table scrobbles)
# used by the update commands and the automatic update, rows are written exactly like in the v3->v4 transfer

PAGE_SIZE            = 200
RETRY_WAITS          = [5, 10, 15, 20] # seconds before each retry of a failed page request (no wait after the last attempt)
MAX_COOLDOWN_WAITS   = 120 # seconds a bot-side request waits at most for the bot-wide cooldown
MIN_VALID_TIME       = 1000000000 # scrobbles with an earlier timestamp have no proper date
FIRST_YEAR           = utl_tm.year_of(MIN_VALID_TIME) # earliest year a command accepts as timeframe
LFM_PERMANENT_ERRORS = [6, 17] # user not found, private profile (login required): not retried
LOADINGBAR_LEN       = 16
RESYNC_WINDOW        = DAY # updates fetch this much before the newest saved scrobble again, for scrobbles that reach last.fm late
REKEY_BATCH          = 100000 # scrobbles per batch when rekeying everyone
REKEY_CACHE          = 200000 # distinct names whose keys are kept while rekeying
REKEY_ROWS           = 500 # scrobbles per query when rekeying one user or some artists
ARTIST_TABLES        = ["info_artists", "info_releases", "info_tracks", "custom_images", "nsfw_releases", "image_requests"] # artist based tables with artist_full besides the scrobbles
NOT_GIVEN            = object() # no timeframe given (None is all time)
# sorting rules of the server top lists: l(isteners), p(lays), c(ombined score)
SORTING_RULES  = {"l": "l", "listen": "l", "listener": "l", "listeners": "l",
                  "p": "p", "play": "p", "plays": "p", "scrobble": "p", "scrobbles": "p",
                  "s": "c", "score": "c", "c": "c", "com": "c", "combi": "c", "combination": "c", "mix": "c", "mixed": "c"}
# only one update/reload at a time (bot-wide), holder is a readable name like the user name or "auto-update"
UPDATE_STATE = {"holder": None}



class ScrobbleUtils():

    def calendar_year(word: str):
        """the year of a word like '2023' or '--2023' (FIRST_YEAR up to the current year), else None (the year option of the genre and plays commands)"""
        word = str(word).removeprefix("--")
        if len(word) == 4 and word.isdecimal() and FIRST_YEAR <= int(word) <= utl_tm.year_of(utl_s.utcnow()):
            return int(word)
        return None



    def competition_ranks(ordered: list[tuple]) -> dict:
        """key -> rank of (key, value) pairs sorted best first, equal values share a rank (1, 2, 2, 4)"""
        result, rank, last = {}, 0, object()
        for i, (key, value) in enumerate(ordered, start=1):
            if value != last:
                rank, last = i, value
            result[key] = rank
        return result



    def year_error(word: str):
        """the error text for a word like '1999' or '--2031' that looks like a year but isn't one with scrobbles, else None"""
        word = str(word).strip().lower().removeprefix("--")
        if len(word) == 4 and word.isdecimal() and ScrobbleUtils.calendar_year(word) is None:
            return f"`{word}` isn't a year with scrobbles: years go from {FIRST_YEAR} to now."
        return None



    #########################################################################################################
    ##                          timeframes and options of the scrobble commands                            ##
    #########################################################################################################


    def parse_timeframe(args: list[str], default):
        """(seconds or None for all time or ('year', 2023) for a calendar year, remaining arguments), for arguments without names (also with two hyphens: --week, --2023)"""
        for i, arg in enumerate(args):
            word = arg.lower().removeprefix("--")
            if word in TIMEFRAMES:
                return TIMEFRAMES[word], args[:i] + args[i+1:]
            if ScrobbleUtils.calendar_year(word) is not None:
                return ("year", ScrobbleUtils.calendar_year(word)), args[:i] + args[i+1:]
        return default, args



    def timeframe_error(args: list[str]):
        """the error text for the arguments left after parse_timeframe: one that looks like a year without scrobbles (e.g. 1999) or a second timeframe, else None"""
        for arg in args:
            if ScrobbleUtils.year_error(arg):
                return ScrobbleUtils.year_error(arg)
            if arg.lower().removeprefix("--") in TIMEFRAMES or ScrobbleUtils.calendar_year(arg) is not None:
                return f"Only one timeframe at a time: `{utl_s.shorten(arg, 20)}` is a second one."
        return None



    def top_bounds(period, now: int) -> tuple:
        """(since, until, previous) of a top list: since exclusive (None: from the beginning), until inclusive (None: up to now),
        previous: (since, until) of the period before (for the rank arrows), None for all time and the first year with scrobbles
        a timeframe in seconds: the time before now and the same length before it, a calendar year ('year', 2023): it and the year before"""
        if period is None:
            return None, None, None
        if isinstance(period, tuple):
            since, until = utl_tm.year_bounds(period[1], now)
            previous     = utl_tm.year_bounds(period[1] - 1, now) if period[1] - 1 >= FIRST_YEAR else None
            return since, until, previous
        return now - period, None, (now - 2*period, now - period)



    def artist_known(name: str) -> bool:
        """whether anyone scrobbled an artist of this name"""
        key = utl_m.artist_key(name)
        if not key:
            return False
        conFm = utl_m.fm_connection()
        return conFm.cursor().execute("SELECT 1 FROM scrobbles WHERE artist_key = ? LIMIT 1", (key,)).fetchone() is not None



    def item_known(text: str, wk_type: str) -> bool:
        """whether anyone scrobbled an artist/album/track of this name (album/track as '<artist> - <name>' or just the name), never for a genre"""
        if wk_type == "genre":
            return False
        if wk_type == "artist":
            return ScrobbleUtils.artist_known(text)
        column = "album_key" if wk_type == "album" else "track_key"
        curFm = utl_m.fm_connection().cursor()
        pair  = utl_m.split_pair(text)
        if pair is not None:
            artist_key, name_key = utl_m.release_keys(*pair) if wk_type == "album" else (utl_m.artist_key(pair[0]), utl_m.track_key(pair[1]))
            if artist_key and name_key and curFm.execute(f"SELECT 1 FROM scrobbles WHERE artist_key = ? AND {column} = ? LIMIT 1", (artist_key, name_key)).fetchone():
                return True
        key = utl_m.album_key_without_artist(text) if wk_type == "album" else utl_m.track_key(text)
        return bool(key) and curFm.execute(f"SELECT 1 FROM scrobbles WHERE {column} = ? LIMIT 1", (key,)).fetchone() is not None



    def split_artist_options(args: list[str], default_time, default_rule: str = "c", wk_type: str = "artist", rules: bool = True, years: bool = False) -> tuple:
        """(timeframe, sorting rule, item words) from arguments that contain an artist (or album/track) name besides the options
        with two hyphens (--year, --plays) an option counts anywhere, otherwise only as first or last word, never as single letter,
        and not if the words around it form the name of something scrobbled (e.g. 'Year of the Rabbit', 'The Score')
        rules: whether sorting rules are options (otherwise only timeframes)
        years: whether a calendar year ('2023', '--2023') is a timeframe, returned as ('year', 2023)
        raises ValueError (the error text) for a year without scrobbles given with two hyphens ('--1999'), without them it stays part of the name (e.g. the band 1914)"""
        words = list(args)
        found = {"time": None, "rule": None}

        def take(i: int, word: str) -> bool:
            if word in TIMEFRAMES and found["time"] is None:
                found["time"] = ("set", TIMEFRAMES[word])
            elif years and found["time"] is None and ScrobbleUtils.calendar_year(word) is not None:
                found["time"] = ("set", ("year", ScrobbleUtils.calendar_year(word)))
            elif rules and word in SORTING_RULES and found["rule"] is None:
                found["rule"] = SORTING_RULES[word]
            else:
                return False
            del words[i]
            return True

        for i in range(len(words) - 1, -1, -1):
            if words[i].startswith("--") and not take(i, words[i][2:].lower()) and years and ScrobbleUtils.year_error(words[i]):
                raise ValueError(ScrobbleUtils.year_error(words[i]))

        while words and not ScrobbleUtils.item_known(' '.join(words), wk_type):
            if not any(len(words[i]) > 1 and take(i, words[i].lower()) for i in dict.fromkeys([len(words) - 1, 0])):
                break

        timeframe = found["time"][1] if found["time"] is not None else default_time
        return timeframe, found["rule"] or default_rule, words



    def period_name(period) -> str:
        """'2023' for a calendar year ('year', 2023), else the name of the timeframe (e.g. 'past week', 'all time')"""
        return str(period[1]) if isinstance(period, tuple) else TIMEFRAME_NAMES[period]



    def period_bounds(period, now: int) -> tuple:
        """(since, until) of the recent plays in the plays text: since exclusive (None: no recent plays), until inclusive
        no timeframe given: the past week, all time: none (the total is all time already)"""
        if period is NOT_GIVEN:
            return now - 7*DAY, now
        since, until, _ = ScrobbleUtils.top_bounds(period, now)
        return since, (until if until is not None else now)



    def period_suffix(period) -> str:
        """' (2023)' or ' (past week)' after a title, nothing for all time (None or NOT_GIVEN)"""
        return "" if period is None or period is NOT_GIVEN else f" ({ScrobbleUtils.period_name(period)})"



    def timeframe_text(period) -> str:
        """'in the past week', 'in 2023'"""
        return f"in {period[1]}" if isinstance(period, tuple) else f"in the {TIMEFRAME_NAMES[period]}"



    def time_condition(since, until) -> tuple[str, list]:
        """(SQL condition starting with AND, parameters) for the scrobbles after since up to until (None: no limit)"""
        condition, params = "", []
        if since is not None:
            condition += " AND utc_time > ?"
            params.append(since)
        if until is not None:
            condition += " AND utc_time <= ?"
            params.append(until)
        return condition, params



    #########################################################################################################
    ##                                       update pipe / timing                                          ##
    #########################################################################################################


    def update_holder():
        """name of whoever currently runs a scrobble update, None if free"""
        return UPDATE_STATE["holder"]



    def block_update(holder: str) -> bool:
        """True if the update pipe was free and is now blocked"""
        if UPDATE_STATE["holder"] is not None:
            return False
        UPDATE_STATE["holder"] = str(holder)
        return True



    def unblock_update() -> None:
        UPDATE_STATE["holder"] = None



    async def acquire_pipe(ctx, holder: str, action: str, buffer_min: int = 0) -> bool:
        """blocks the update pipe for an action (release with unblock_update), False after sending a message if it is in use
        or the scheduled reboot is less than buffer_min minutes away"""
        if buffer_min > 0 and ScrobbleUtils.close_to_reboot(buffer_min):
            await ctx.send(f"Halted execution of {action} due to closeness in time to scheduled reboot. Please try again later. {utl_g.emoji('pray')}")
            return False
        if not ScrobbleUtils.block_update(holder):
            await ctx.send(f"Update pipe is currently in use ({ScrobbleUtils.update_holder()}). Please try again later. {utl_g.emoji('shy')}")
            return False
        return True



    def close_to_reboot(buffer_min: int = 15) -> bool:
        """True if the scheduled reboot is less than buffer_min minutes away"""
        saved = utl_g.get_host_setting_row("time reboot")
        if saved is None or ":" not in str(saved[0]):
            return False

        try:
            tz = pytz.timezone(str(saved[1] or "").strip())
        except Exception:
            tz = pytz.UTC
        try:
            hour, minute = [utl_s.force_integer(x.strip()) for x in str(saved[0]).split(":")[:2]]
            now    = datetime.datetime.now(tz=tz)
            target = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
            if target < now - datetime.timedelta(minutes=1):
                target += datetime.timedelta(days=1)
            return (target - now) <= datetime.timedelta(minutes=buffer_min)
        except Exception as e:
            utl_s.debug(f"Error while comparing reboot time: {e}")
            return False



    def loadingbar(percent: int, width: int = LOADINGBAR_LEN) -> str:
        filled = int(percent * width / 100)
        return "█" * filled + "░" * (width - filled) + f" {percent}%"



    #########################################################################################################
    ##                                          name keys                                                  ##
    #########################################################################################################


    def artist_alias_dict() -> dict:
        """artist alias key -> artist key (later entries win, as in MusicUtils.artist_alias)"""
        conFm = utl_m.fm_connection()
        curFm = conFm.cursor()
        return {str(alias): str(key) for alias, key in curFm.execute("SELECT artist_alias, artist_key FROM namealias_artists").fetchall()}



    def scrobble_row(lfm_name: str, artist: str, album: str, track: str, utc_time: int, aliases: dict, album_aliases: dict) -> tuple:
        """row of the scrobbles table (same keys as in the transfer, plus the album aliases), see artist_alias_dict and utl_m.album_alias_dict"""
        artist_key = utl_m.compact_name(artist, "artist")
        artist_key = aliases.get(artist_key, artist_key)
        album_key  = utl_m.album_key(album)
        album_key  = album_aliases.get((artist_key, album_key), album_key)
        return (lfm_name, utc_time, artist_key, album_key, utl_m.track_key(track), 0,
                utl_m.album_extra(album), utl_m.bracket_info(track or ""), artist, album, track)



    #########################################################################################################
    ##                                       database operations                                           ##
    #########################################################################################################


    def scrobble_stats(lfm_name: str, until: int = None) -> tuple[int, int]:
        """(number of scrobbles, time of latest scrobble) of a user in the database, only up to until (inclusive) if given"""
        conFm = utl_m.fm_connection()
        curFm = conFm.cursor()
        if until is None:
            count, latest = curFm.execute("SELECT COUNT(*), MAX(utc_time) FROM scrobbles WHERE lfm_name = ?", (lfm_name,)).fetchone()
        else:
            count, latest = curFm.execute("SELECT COUNT(*), MAX(utc_time) FROM scrobbles WHERE lfm_name = ? AND utc_time <= ?", (lfm_name, until)).fetchone()
        return int(count or 0), int(latest or 0)



    def move_scrobbles(old_name: str, new_name: str) -> int:
        """gives all scrobbles of old_name to new_name (e.g. a renamed last.fm account), returns the number of moved scrobbles
        (the plays cache follows by its update trigger)"""
        conFm = utl_m.fm_connection()
        curFm = conFm.cursor()
        try:
            curFm.execute("UPDATE scrobbles SET lfm_name = ? WHERE lfm_name = ?", (new_name, old_name))
            conFm.commit()
        except Exception:
            conFm.rollback()
            raise
        return curFm.rowcount



    def delete_scrobbles(lfm_name: str, after: int) -> int:
        """deletes the user's scrobbles later than the given time (all with after < 0), returns number of deleted rows"""
        return ScrobbleUtils.replace_scrobbles(lfm_name, after, [])[0]



    def unsaved_scrobbles(lfm_name: str, since: int, scrobbles: list[tuple]) -> list[tuple]:
        """the fetched scrobbles (artist, album, track, utc_time) later than since that aren't in the database yet (as often as they are missing)"""
        conFm = utl_m.fm_connection()
        saved = Counter((str(a or ""), str(b or ""), str(t or ""), utl_s.force_integer(u)) for a, b, t, u in conFm.cursor().execute(
                        "SELECT artist_full, album_full, track_full, utc_time FROM scrobbles WHERE lfm_name = ? AND utc_time > ?", (lfm_name, since)).fetchall())
        result = []
        for item in scrobbles:
            if saved[item] > 0:
                saved[item] -= 1
            else:
                result.append(item)
        return result



    def insert_scrobbles(lfm_name: str, scrobbles: list[tuple]) -> int:
        """scrobbles: (artist, album, track, utc_time), returns number of inserted rows"""
        return ScrobbleUtils.replace_scrobbles(lfm_name, None, scrobbles)[1]



    def replace_scrobbles(lfm_name: str, after: int, scrobbles: list[tuple]) -> tuple[int, int]:
        """deletes the user's scrobbles later than after (all with after < 0, none with None) and inserts the given ones
        (artist, album, track, utc_time) in the same transaction, returns (deleted rows, inserted rows)"""
        aliases = ScrobbleUtils.artist_alias_dict()
        albums  = utl_m.album_alias_dict(aliases)
        rows    = [ScrobbleUtils.scrobble_row(lfm_name, a, b, t, u, aliases, albums) for (a, b, t, u) in sorted(scrobbles, key=lambda x: x[3])]
        conFm = utl_m.fm_connection()
        curFm = conFm.cursor()
        deleted = 0
        try:
            if after is not None:
                if after < 0:
                    curFm.execute("DELETE FROM scrobbles WHERE lfm_name = ?", (lfm_name,))
                else:
                    curFm.execute("DELETE FROM scrobbles WHERE lfm_name = ? AND utc_time > ?", (lfm_name, after))
                deleted = curFm.rowcount
            curFm.executemany("INSERT INTO scrobbles VALUES (?,?,?,?,?,?,?,?,?,?,?)", rows)
            conFm.commit()
        except Exception:
            conFm.rollback()
            raise
        return deleted, len(rows)



    def remove_duplicates(lfm_name: str, leeway: int = 0) -> tuple[int, int, int]:
        """removes consecutive identical scrobbles that are at most leeway seconds apart
        returns (number before, number after, number of scrobbles sharing their timestamp with the previous one)"""
        conFm = utl_m.fm_connection()
        curFm = conFm.cursor()
        rows  = curFm.execute("SELECT rowid, artist_full, album_full, track_full, utc_time FROM scrobbles WHERE lfm_name = ? ORDER BY utc_time ASC, rowid ASC", (lfm_name,)).fetchall()

        remove     = []
        suspicious = 0
        previous   = None
        for rowid, artist, album, track, utc_time in rows:
            utc_time = utl_s.force_integer(utc_time)
            if previous is not None:
                p_artist, p_album, p_track, p_time = previous
                if (artist, album, track) == (p_artist, p_album, p_track) and abs(utc_time - p_time) <= leeway and utc_time >= MIN_VALID_TIME:
                    remove.append((rowid,))
                    continue
                if utc_time == p_time:
                    suspicious += 1
            previous = (artist, album, track, utc_time)

        if remove:
            curFm.executemany("DELETE FROM scrobbles WHERE rowid = ?", remove)
            conFm.commit()
        return len(rows), len(rows) - len(remove), suspicious



    def rekey_scrobbles(lfm_name: str = None, artist_keys: list[str] = None) -> tuple[int, int]:
        """recalculates the name keys (e.g. after alias changes) of one user or everyone (lfm_name None),
        optionally only of scrobbles that currently have one of the given artist keys
        returns (number of scrobbles checked, number of scrobbles changed)"""
        aliases       = ScrobbleUtils.artist_alias_dict()
        album_aliases = utl_m.album_alias_dict(aliases)
        conFm = utl_m.fm_connection()
        curFm = conFm.cursor()
        query              = "SELECT rowid, artist_key, album_key, track_key, album_extra, track_extra, artist_full, album_full, track_full FROM scrobbles"
        conditions, params = [], []
        if lfm_name is not None:
            conditions.append("lfm_name = ?")
            params.append(lfm_name)
        if artist_keys is not None:
            conditions.append(f"artist_key IN ({','.join('?' for _ in artist_keys)})")
            params += list(artist_keys)

        # in batches (all scrobbles at once would need several GB of memory); one user or some artists: only the rowids at once, as the changes move the index entries
        def batches():
            if conditions:
                rowids = sorted(rowid for (rowid,) in curFm.execute("SELECT rowid FROM scrobbles WHERE " + " AND ".join(conditions), params))
                for i in range(0, len(rowids), REKEY_ROWS):
                    chunk = rowids[i:i+REKEY_ROWS]
                    yield curFm.execute(f"{query} WHERE rowid IN ({','.join('?' for _ in chunk)})", chunk).fetchall()
                return
            last = -1
            while True:
                rows = curFm.execute(query + " WHERE rowid > ? ORDER BY rowid LIMIT ?", [last, REKEY_BATCH]).fetchall()
                if not rows:
                    return
                yield rows
                last = rows[-1][0]

        # many scrobbles share names, so keys are calculated once per distinct name (cache emptied now and then to bound memory)
        cache = {}
        def keys(artist, album, track):
            name = (artist, album, track)
            if name not in cache:
                if len(cache) >= REKEY_CACHE:
                    cache.clear()
                row = ScrobbleUtils.scrobble_row("", artist, album, track, 0, aliases, album_aliases)
                cache[name] = (row[2], row[3], row[4], row[6], row[7])
            return cache[name]

        checked, changed = 0, 0
        for rows in batches():
            changes = []
            for rowid, artist_key, album_key, track_key, album_extra, track_extra, artist, album, track in rows:
                new = keys(artist or "", album or "", track or "")
                if new != (artist_key, album_key, track_key, album_extra, track_extra):
                    changes.append(new + (rowid,))
            if changes:
                curFm.executemany("UPDATE scrobbles SET artist_key = ?, album_key = ?, track_key = ?, album_extra = ?, track_extra = ? WHERE rowid = ?", changes)
            checked += len(rows)
            changed += len(changes)
        if changed:
            conFm.commit()
        return checked, changed



    def retranslate_alias_tables() -> int:
        """applies the current letter rules (utl_trans, e.g. after they were extended) to the alias tables of fm.db, which store only keys, no names:
        a key's letters are already filtered, so translating the stored key gives the same as making it again from the name, and keys that
        are right stay as they are. Run before rekey_scrobbles/rekey_artist_tables (they look up the aliases); an alias that now points
        to itself is removed. Returns the number of changed rows"""
        conFm   = utl_m.fm_connection()
        curFm   = conFm.cursor()
        plain   = lambda key: utl_t.diacritic_uppercase_translation(str(key or ""))
        changed = 0
        try:
            for rowid, alias, key in curFm.execute("SELECT rowid, artist_alias, artist_key FROM namealias_artists").fetchall():
                new_alias, new_key = plain(alias), plain(key)
                if new_alias == new_key:
                    changed += curFm.execute("DELETE FROM namealias_artists WHERE rowid = ?", (rowid,)).rowcount
                elif (new_alias, new_key) != (alias, key):
                    changed += curFm.execute("UPDATE namealias_artists SET artist_alias = ?, artist_key = ? WHERE rowid = ?", (new_alias, new_key, rowid)).rowcount
            for rowid, artist_key, alias, key in curFm.execute("SELECT rowid, artist_key, album_alias, album_key FROM namealias_releases").fetchall():
                new = (plain(artist_key), plain(alias), plain(key))
                if new[1] == new[2]:
                    changed += curFm.execute("DELETE FROM namealias_releases WHERE rowid = ?", (rowid,)).rowcount
                elif new != (artist_key, alias, key):
                    changed += curFm.execute("UPDATE namealias_releases SET artist_key = ?, album_alias = ?, album_key = ? WHERE rowid = ?", new + (rowid,)).rowcount
            conFm.commit()
        except Exception:
            conFm.rollback()
            raise
        return changed + ScrobbleUtils.move_album_aliases()



    def move_album_aliases() -> int:
        """moves the album aliases of artists that are an alias (now) to the official artist, returns the number of changed rows; run before rekey_scrobbles
        rules that don't fit together (after that or after changed letter rules): the official artist's own rule counts, then the older one, and chains (X -> Y, Y -> Z) lead to the last name"""
        aliases     = ScrobbleUtils.artist_alias_dict()
        rules, kept = {}, set() # (rules: artist key -> album alias -> album key)
        changed     = 0
        with utl_m.fm_connection() as con:
            rows = con.execute("SELECT rowid, artist_key, album_alias, album_key FROM namealias_releases ORDER BY utc_timestamp, rowid").fetchall()
            for rowid, artist, alias, key in sorted(rows, key=lambda row: row[1] in aliases): # (own rules first)
                own = rules.setdefault(aliases.get(artist, artist), {})
                key = own.get(key, key)
                if alias in own or key == alias: # (another rule for the same name, or the opposite one)
                    continue
                own.update({other: key for other, target in own.items() if target == alias})
                own[alias] = key
                kept.add(rowid)
            for rowid, artist, alias, key in rows:
                official = aliases.get(artist, artist)
                if rowid not in kept:
                    changed += con.execute("DELETE FROM namealias_releases WHERE rowid = ?", (rowid,)).rowcount
                elif (official, rules[official][alias]) != (artist, key):
                    changed += con.execute("UPDATE namealias_releases SET artist_key = ?, album_key = ? WHERE rowid = ?", (official, rules[official][alias], rowid)).rowcount
        return changed



    def rekey_artists(artist_keys: list[str]) -> tuple[int, int]:
        """applies changed artist or album aliases of these artists to the scrobbles and the other artist based data
        returns (changed scrobbles, custom images and NSFW marks dropped because both names had one)"""
        marks  = lambda: utl_m.fm_connection().execute("SELECT (SELECT COUNT(*) FROM custom_images) + (SELECT COUNT(*) FROM nsfw_releases)").fetchone()[0]
        before = marks()
        ScrobbleUtils.move_album_aliases()
        _, changed = ScrobbleUtils.rekey_scrobbles(None, artist_keys)
        ScrobbleUtils.rekey_artist_tables(artist_keys)
        return changed, before - marks()



    def forget_merged_info(artist_keys: list[str], album_keys: list[str] = None) -> None:
        """deletes the info of artists that aren't aliases of each other any more, and of the albums both have (album_keys: of these albums of the artist only)
        after an alias is removed (and the keys are adjusted): it was merged and could belong to the other one, so it's looked up again
        only the RYM data of albums stays: rym.db doesn't have everything the v3 transfer brought (the next matching corrects what belongs to another release)"""
        con     = utl_m.fm_connection()
        artists = f"artist_key IN ({','.join('?' for _ in artist_keys)})"
        albums  = album_keys
        if albums is None: # (before the first change: it takes a while and would block other writes)
            albums = [key for (key,) in con.execute(f"SELECT album_key FROM scrobbles WHERE {artists} AND album_key != '' GROUP BY album_key HAVING COUNT(DISTINCT artist_key) > 1", artist_keys)]
        columns = [row[1] for row in con.execute("PRAGMA table_info(info_releases)")]
        has_rym = ' OR '.join(f"COALESCE({column}, '') != ''" for column in columns if column.startswith("rym_") and not column.endswith("_updated"))
        emptied = ', '.join(f"{column} = NULL" for column in columns if not column.startswith("rym_") and column not in ["artist_key", "ambiguity_id", "album_key", "album_extra", "artist_full", "album_full"])
        params  = [(*artist_keys, key) for key in albums]
        with con:
            if album_keys is None:
                con.execute(f"DELETE FROM info_artists WHERE {artists}", artist_keys)
            con.executemany(f"DELETE FROM info_releases WHERE {artists} AND album_key = ? AND NOT ({has_rym})", params)
            con.executemany(f"UPDATE info_releases SET {emptied} WHERE {artists} AND album_key = ?", params)
        utl_m.artist_tags_changed()



    def rekey_artist_tables(artist_keys: list[str] = None) -> int:
        """recalculates the artist and album keys of the other artist based tables of fm.db (info, custom images, NSFW marks), e.g. after alias changes or new key rules,
        like rekey_scrobbles (artist_keys None: all rows), rows that then describe the same artist or album are merged, returns number of changed rows"""
        aliases       = ScrobbleUtils.artist_alias_dict()
        album_aliases = utl_m.album_alias_dict(aliases)
        conFm   = utl_m.fm_connection()
        curFm   = conFm.cursor()
        keys    = list(dict.fromkeys(artist_keys)) if artist_keys is not None else None
        condition = f" WHERE artist_key IN ({','.join('?' for _ in keys)})" if keys is not None else ""
        if keys is not None and not keys:
            return 0

        changed = 0
        suggestions = [SUGGESTION_TABLE] if utl_ns.has_table(conFm) else [] # (only exists once -nsfwcheck was used)
        for table in ARTIST_TABLES + suggestions:
            albums  = table != "info_artists" # (the other tables have album_key and album_full)
            changes = []
            for row in curFm.execute(f"SELECT rowid, artist_key, artist_full{', album_key, album_full' if albums else ''} FROM {table}" + condition, keys or []).fetchall():
                rowid, key, full = row[:3]
                new = utl_m.compact_name(str(full), "artist") if full else str(key or "")
                new = aliases.get(new, new) or str(key or "")
                if albums:
                    album_key = str(row[3] or "")
                    new_album = utl_m.album_key(str(row[4])) if row[4] else album_key # (artist images: album_key and album_full '')
                    new_album = album_aliases.get((new, new_album), new_album)
                    if (new, new_album) != (key, album_key):
                        changes.append((new, new_album, rowid))
                elif new != key:
                    changes.append((new, rowid))
            if changes:
                curFm.executemany(f"UPDATE {table} SET artist_key = ?{', album_key = ?' if albums else ''} WHERE rowid = ?", changes)
                changed += len(changes)

        # rows that now describe the same artist or album: merged into one, one custom image (the newest) and one NSFW mark each
        if changed:
            changed += ScrobbleUtils.merge_rows(curFm, "info_artists", ["artist_key", "ambiguity_id"]) # (ambiguous artists, e.g. two bands of one name, stay apart)
            changed += ScrobbleUtils.merge_rows(curFm, "info_releases", ["artist_key", "ambiguity_id", "album_key", "album_extra"])
            for table in ["custom_images", "nsfw_releases"]:
                curFm.execute(f"""DELETE FROM {table} WHERE EXISTS (SELECT 1 FROM {table} AS other WHERE other.artist_key = {table}.artist_key AND other.album_key = {table}.album_key
                                  AND (other.utc_timestamp > {table}.utc_timestamp OR (other.utc_timestamp = {table}.utc_timestamp AND other.rowid > {table}.rowid)))""")
            if suggestions:
                utl_ns.merge(curFm)
            utl_ir.merge(curFm)
        conFm.commit()
        if changed:
            utl_m.artist_tags_changed()
        return changed



    def merge_rows(cur, table: str, key_columns: list[str]) -> int:
        """merges rows with the same keys into one, returns number of removed rows
        column with its own update time (lfm_tags, lfm_tags_updated): both from the row where a value was found most recently
        other columns: the value of the most recently updated row that has one, artist_full and album_full: the official name (not an alias)
        RYM or Metal Archives columns of rows matched to different entries there: all from the same row"""
        columns = [row[1] for row in cur.execute(f"PRAGMA table_info({table})").fetchall()]
        times   = [column for column in columns if column.endswith("_updated")]
        matches = [(column, prefix) for column, prefix in [("rym_album_id", "rym_"), ("rym_id", "rym_"), ("ma_id", "ma_")] if column in columns]
        paired  = {column: column + "_updated" for column in columns if column + "_updated" in times}
        when    = lambda row, column: utl_s.force_integer(row[column]) if row[column] is not None else -1
        empty   = lambda column: 0 if column == "ambiguity_id" else "" # (missing keys count as the same, as in GROUP BY; a missing ambiguity id as 0, the default)
        keys    = ', '.join(f"COALESCE({column}, {empty(column)!r})" for column in key_columns)
        groups  = {}
        for row in cur.execute(f"SELECT rowid, * FROM {table} WHERE ({keys}) IN (SELECT {keys} FROM {table} GROUP BY {keys} HAVING COUNT(*) > 1)").fetchall(): # (all duplicates in one go)
            row = dict(zip(["rowid"] + columns, row))
            groups.setdefault(tuple(row[column] if row[column] is not None else empty(column) for column in key_columns), []).append(row)
        removed = 0
        for rows in groups.values():
            rows.sort(key=lambda row: max([utl_s.force_integer(row[column]) for column in times] or [0]), reverse=True)
            official = {"artist_full": sorted(rows, key=lambda row: utl_m.compact_name(str(row["artist_full"] or ""), "artist") != row["artist_key"])} # (stable: else the newest)
            if "album_full" in columns:
                official["album_full"] = sorted(rows, key=lambda row: utl_m.album_key(str(row["album_full"] or "")) != row["album_key"])
            merged = {}
            for column in columns:
                if column in paired.values():
                    continue # (set with its value)
                if column in paired:
                    by_time = sorted(rows, key=lambda row: when(row, paired[column]), reverse=True)
                    found   = next((row for row in by_time if row[column] not in (None, "")), None)
                    newest = max((utl_s.force_integer(row[paired[column]]) for row in rows if row[paired[column]] is not None), default=None)
                    if found is not None:
                        merged[column]         = found[column]
                        merged[paired[column]] = found[paired[column]] if found[paired[column]] is not None else newest # (value without time: from the v3 transfer)
                    else:
                        merged[column], merged[paired[column]] = rows[0][column], newest
                elif column in times:
                    merged[column] = max((utl_s.force_integer(row[column]) for row in rows if row[column] is not None), default=None)
                else:
                    merged[column] = next((row[column] for row in official.get(column, rows) if row[column] not in (None, "")), rows[0][column])
            for match_id, prefix in matches:
                matched = [row for row in rows if row[match_id]]
                if len({row[match_id] for row in matched}) > 1:
                    merged.update({column: matched[0][column] for column in columns if column.startswith(prefix)})
            cur.execute(f"UPDATE {table} SET {', '.join(f'{column} = ?' for column in columns)} WHERE rowid = ?", [merged[column] for column in columns] + [rows[0]["rowid"]])
            cur.executemany(f"DELETE FROM {table} WHERE rowid = ?", [(row["rowid"],) for row in rows[1:]])
            removed += len(rows) - 1
        return removed



    def all_lfm_names() -> list[str]:
        """last.fm names with scrobbles in the database (one index lookup per name, instead of reading all scrobbles)"""
        conFm = utl_m.fm_connection()
        query = """WITH RECURSIVE names(name) AS (SELECT MIN(lfm_name) FROM scrobbles
                       UNION ALL SELECT (SELECT MIN(lfm_name) FROM scrobbles WHERE lfm_name > name) FROM names WHERE name IS NOT NULL)
                   SELECT name FROM names WHERE name IS NOT NULL"""
        return [str(item[0]) for item in conFm.execute(query).fetchall()]



    def saved_lfm_name(name: str):
        """the spelling of a last.fm name in the scrobbles (last.fm names ignore case, the scrobbles don't), None if it has no scrobbles"""
        return next((saved for saved in ScrobbleUtils.all_lfm_names() if saved.lower() == name.lower()), None)



    #########################################################################################################
    ##                                         fetching from last.fm                                       ##
    #########################################################################################################


    def parse_track(trackdata: dict) -> tuple:
        """(artist, album, track, utc_time) of a recent tracks entry, utc_time 0 for the currently playing track"""
        def get(*path):
            value = trackdata
            try:
                for key in path:
                    value = value[key]
                return value
            except (KeyError, TypeError, IndexError):
                return None
        return (str(get('artist', '#text') or ""), str(get('album', '#text') or ""), str(get('name') or ""), utl_s.force_integer(get('date', 'uts') or 0))



    def account_error_text(lfm_name: str, error: int) -> str:
        """message for a last.fm error of LFM_PERMANENT_ERRORS"""
        if error == 17: # 'Login: User required to be logged in': the user hides their recent listening
            return (f"`{lfm_name}` hides their recent listening on last.fm, so the bot can't read their scrobbles. "
                    "To change that, turn off \"Hide recent listening information\" in the last.fm privacy settings: <https://www.last.fm/settings/privacy>")
        if error == 6:
            return f"last.fm can't find the user `{lfm_name}`. If the account was renamed, please set the new name with the setfm command."
        return f"last.fm doesn't give out the scrobbles of `{lfm_name}` (error {error})."



    async def request_page(bot, ctx, lfm_name: str, page: int) -> dict:
        """one page of recent tracks, the cooldown of the invoking user only applies to the first page"""
        api_key = os.getenv("lfm_api_key")
        if not api_key:
            raise LastfmKeyError("no last.fm API key provided")

        error_code = await utl_d.cooldown(ctx if page == 1 else None, bot, "userupdate")
        if error_code > 0:
            raise ValueError(f"rate limit ({error_code})")

        params = {'method': 'user.getRecentTracks', 'user': lfm_name, 'limit': str(PAGE_SIZE), 'page': str(page), 'api_key': api_key}
        rjson  = await utl_m.lfm_request(bot, params, "ScrobbleUpdate", 30)
        if 'recenttracks' not in rjson:
            if isinstance(rjson, dict) and rjson.get('error') in LFM_PERMANENT_ERRORS:
                raise LastfmAccountError(ScrobbleUtils.account_error_text(lfm_name, rjson.get('error')))
            raise ValueError(f"unexpected last.fm response: {str(rjson)[:500]}")

        # a page that is empty although there should be tracks would end the update too early, with a gap in the scrobbles
        info  = rjson['recenttracks']
        pages = utl_s.force_integer(info.get('@attr', {}).get('totalPages', 0))
        if (page > 1 and pages == 0) or (page < pages and not utl_m.as_list(info.get('track'))):
            raise ValueError("incomplete last.fm response")
        return info



    async def fetch_page(bot, ctx, lfm_name: str, page: int) -> dict:
        """request_page with retries, raises LastfmUnavailable if last.fm doesn't respond properly, ValueError for an unusable account, LastfmKeyError without a usable API key"""
        last_error  = ""
        error_waits = list(RETRY_WAITS)
        cooldown_waits = 0
        while True:
            try:
                return await ScrobbleUtils.request_page(bot, ctx, lfm_name, page)
            except LastfmKeyError:
                raise # same for every user, the caller decides
            except LastfmAccountError:
                raise # retrying wouldn't help
            except Exception as e:
                last_error = str(e)
                if last_error.startswith("rate limit"):
                    if page == 1 and ctx is not None:
                        raise # the invoking user should rather try again later
                    # bot-side request (later pages or automatic update): wait for the bot-wide cooldown
                    cooldown_waits += 1
                    if cooldown_waits > MAX_COOLDOWN_WAITS:
                        break
                    await asyncio.sleep(1)
                    continue
                if not error_waits:
                    break
                wait = error_waits.pop(0)
                utl_s.log(f"Error while fetching scrobble page {page} of {lfm_name} ({e}), waiting {wait} seconds...")
                await asyncio.sleep(wait)
        raise LastfmUnavailable(f"Unable to fetch scrobble data from: {lfm_name} (page {page}: {last_error})")



    async def fetch_new_scrobbles(bot, ctx, lfm_name: str, since: int, previous_count: int = 0, progress=None) -> list[tuple]:
        """all scrobbles later than since, as (artist, album, track, utc_time)
        progress: optional async function taking the percentage (0-99)"""
        scrobbles   = []
        previous    = None
        page        = 0
        total_pages = 1
        pages_needed = 1

        while page < total_pages:
            page += 1
            info = await ScrobbleUtils.fetch_page(bot, ctx, lfm_name, page)
            attr = info.get('@attr', {})
            total_pages = utl_s.force_integer(attr.get('totalPages', 0))
            if page == 1:
                total = utl_s.force_integer(attr.get('total', 0))
                pages_needed = max(math.ceil((total - previous_count) / PAGE_SIZE), 1)

            tracks = utl_m.as_list(info.get('track'))

            reached_known = False
            for trackdata in tracks:
                item = ScrobbleUtils.parse_track(trackdata)
                if item[3] == 0:
                    continue # currently playing
                if item[3] <= since:
                    reached_known = True
                    break
                if previous is not None and (item == previous or item[3] > previous[3]):
                    continue # double entry or time anomaly (pages shifted while fetching)
                scrobbles.append(item)
                previous = item

            if progress is not None:
                await progress(min(int(page / pages_needed * 100), 99))
            if reached_known:
                break

        return scrobbles



    async def clean_new_scrobbles(lfm_name: str, count: int) -> None:
        """removes duplicates after an update of more than a page (last.fm's pages can shift while fetching)"""
        if count < PAGE_SIZE:
            return
        before, after, _ = await asyncio.to_thread(ScrobbleUtils.remove_duplicates, lfm_name, 0)
        if before != after:
            utl_s.log(f"removed {before - after} duplicate scrobbles of {lfm_name}")



    async def update_user(bot, ctx, lfm_name: str, force_after: int = None, progress=None) -> int:
        """fetches and inserts the new scrobbles of a user, returns number of new scrobbles
        force_after: refetch everything after this time (-1 for everything) and replace the saved scrobbles of that range,
                     the saved ones are only deleted after every page was fetched (nothing is lost if last.fm fails)
        the caller has to block/unblock the update pipe"""
        if force_after is not None:
            # fetched from the newest kept scrobble on (like a normal update), so gaps before force_after are filled too
            # (e.g. no update for months, or no scrobbles yet: then it is a full import)
            kept_count, kept_latest, since = 0, 0, -1
            if force_after >= 0:
                kept_count, kept_latest = await asyncio.to_thread(ScrobbleUtils.scrobble_stats, lfm_name, force_after)
                since = min(kept_latest - RESYNC_WINDOW if kept_latest >= MIN_VALID_TIME + RESYNC_WINDOW else kept_latest, force_after)
            scrobbles = await ScrobbleUtils.fetch_new_scrobbles(bot, ctx, lfm_name, since, kept_count, progress)
            if not scrobbles and (await asyncio.to_thread(ScrobbleUtils.scrobble_stats, lfm_name))[0] > 0:
                raise LastfmUnavailable(f"last.fm returned no scrobbles of {lfm_name}") # (at least the newest kept one should be there)
            older = [s for s in scrobbles if s[3] <= force_after]
            if older: # (before force_after the saved scrobbles stay, only missing ones are added)
                older = await asyncio.to_thread(ScrobbleUtils.unsaved_scrobbles, lfm_name, since, older)
            scrobbles = [s for s in scrobbles if s[3] > force_after] + older
            deleted, count = await asyncio.to_thread(ScrobbleUtils.replace_scrobbles, lfm_name, force_after, scrobbles)
            utl_s.log(f"forced update of {lfm_name}: replaced {deleted} saved scrobbles by {count} fetched ones")
            await ScrobbleUtils.clean_new_scrobbles(lfm_name, count)
            return count

        previous_count, latest = await asyncio.to_thread(ScrobbleUtils.scrobble_stats, lfm_name)
        # scrobbles can reach last.fm late with an earlier time (e.g. offline plays synced from a phone):
        # the last RESYNC_WINDOW before the newest saved scrobble is fetched again, only scrobbles that aren't saved yet are added
        since     = latest - RESYNC_WINDOW if latest >= MIN_VALID_TIME + RESYNC_WINDOW else latest
        scrobbles = await ScrobbleUtils.fetch_new_scrobbles(bot, ctx, lfm_name, since, previous_count, progress)
        if since < latest and scrobbles:
            scrobbles = await asyncio.to_thread(ScrobbleUtils.unsaved_scrobbles, lfm_name, since, scrobbles)
        if not scrobbles:
            return 0

        count = await asyncio.to_thread(ScrobbleUtils.insert_scrobbles, lfm_name, scrobbles)
        await ScrobbleUtils.clean_new_scrobbles(lfm_name, count)
        utl_s.log(f"loaded scrobble data of {lfm_name} ({count} entries)")
        return count



    #########################################################################################################
    ##                                          artists of a user                                          ##
    #########################################################################################################


    def user_artists(lfm_name: str, since, limit: int = 0, until=None, names: bool = True) -> list[tuple]:
        """(artist_key, artist name, plays) sorted by plays
        names False: name None (the spellings read a row of nearly every play, slow for heavy users: use named for the artists shown)"""
        conFm = utl_m.fm_connection()
        times, params = ScrobbleUtils.time_condition(since, until)
        query = f"SELECT artist_key, COUNT(*) FROM scrobbles WHERE lfm_name = ? AND artist_key != ''{times} GROUP BY artist_key ORDER BY COUNT(*) DESC" + (f" LIMIT {int(limit)}" if limit > 0 else "")
        rows  = conFm.cursor().execute(query, [lfm_name] + params).fetchall()
        if not names:
            return [(str(k), None, utl_s.force_integer(c)) for k, c in rows]
        spellings = utl_m.artist_spellings([row[0] for row in rows], [lfm_name])
        return [(str(k), spellings.get(k, str(k)), utl_s.force_integer(c)) for k, c in rows]

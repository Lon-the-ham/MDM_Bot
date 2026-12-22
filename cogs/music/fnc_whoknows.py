import asyncio
import discord
import math
import re
import sqlite3
import threading
import time

from cogs.music.fnc_nowplaying import NowPlayingFunctions as fnc_np
from cogs.music.utl_music_info import MusicInfoUtils      as utl_mi
from cogs.music.utl_music      import MusicUtils          as utl_m
from cogs.music.utl_music      import TAG_SEPARATOR
from cogs.music.utl_scrobbles  import MIN_VALID_TIME
from cogs.music.utl_scrobbles  import ScrobbleUtils       as utl_sc
from cogs.utils.utl_time       import TIMEFRAMES
from cogs.utils.utl_general    import GeneralUtils        as utl_g
from cogs.utils.utl_simple     import SimpleUtils         as utl_s
from cogs.utils.utl_trans      import TransformationUtils as utl_t

# WHO KNOWS (ranking of users by plays of an artist/album/track) AND CROWNS
# crowns (per server, databases/<server id>/community.db) are only claimed via artist who knows on a server

WK_COLOUR        = 0x800000
CROWN_MIN_PLAYS  = 30
WK_LIST_LENGTH   = 15
FIRST_LIST_LENGTH = 3
NAME_CHUNK       = 500 # last.fm names per query (sqlite variable limit)
SUGGEST_SIMILARITY = 0.85 # minimum Jaro-Winkler similarity of the name keys for a "Did you mean" suggestion
SUGGEST_CANDIDATES = 25   # most similar names checked for plays of the participants
SUGGEST_WAIT_SEC   = 3    # the "no one listened" answer waits this long for the suggestion to send both at once (with millions of scrobbles about 1s, the first one after a restart longer: SuggestionKeys)
SUGGEST_MAX_SEC    = 10   # a suggestion that took longer is dropped (it would come too late to be helpful)
SUGGEST_TIMEOUT_SEC = 60  # the ✅ of a suggestion can be clicked this long
SUGGEST_EMOJI      = "✅"
SUGGEST_KEYS_MAX_AGE = 24 * 3600 # the keys in memory are read again from scratch after this long (keys of removed scrobbles stay until then)



class SuggestionKeys():
    """the distinct artist/album/track keys of all scrobbles in memory: the candidates of the spelling suggestions
    a SELECT DISTINCT reads the whole index (10-20s with millions of scrobbles), so the keys are read once
    (in a background thread at the first who knows), then only the scrobbles added since (rowid higher than the last one read)
    keys of removed scrobbles stay until the next full read: harmless, every candidate is checked for plays of the participants anyway
    stored per (length, first character) as one newline-joined string: a fraction of the memory of a million single strings,
    and the candidates that can't reach SUGGEST_SIMILARITY are skipped without a python loop over every key (see candidates)"""
    COLUMNS    = ("artist_key", "album_key", "track_key")
    lock       = threading.Lock() # the fields below
    build_lock = threading.Lock() # one full read at a time
    buckets    = {}    # column -> {(length, first character): keys joined by newlines}
    added      = {}    # column -> set of keys of scrobbles added since the full read
    chars      = set() # every character of the keys
    rowid      = 0     # highest rowid read
    last_row   = None  # (user, time) of the scrobble with this rowid (if it changed, scrobbles were removed and their rowids given out again)
    built      = 0.0   # time.monotonic() of the full read, 0 if there is none


    def newest(conFm):
        """(highest rowid, (user, time) of its scrobble) of the scrobbles
        (not the keys: fmdebug and reloaddbs change them in place, that's no removed scrobble)"""
        found = conFm.execute("SELECT rowid, lfm_name, utc_time FROM scrobbles ORDER BY rowid DESC LIMIT 1").fetchone()
        return (utl_s.force_integer(found[0]), tuple(found[1:])) if found else (0, None)


    def read_all():
        """(buckets, characters, highest rowid, its scrobble) of all scrobbles
        each key found by an index search for the next higher one (skip-scan): about twice as fast as a DISTINCT, which reads every scrobble's index entry"""
        conFm  = utl_m.fm_connection()
        rowid, last_row = SuggestionKeys.newest(conFm)
        buckets, chars = {}, set()
        for column in SuggestionKeys.COLUMNS:
            grouped = {}
            query = f"""WITH RECURSIVE k(x) AS (SELECT MIN({column}) FROM scrobbles
                        UNION ALL SELECT (SELECT MIN({column}) FROM scrobbles WHERE {column} > x) FROM k WHERE x IS NOT NULL)
                        SELECT x FROM k WHERE x IS NOT NULL"""
            for (key,) in conFm.execute(query):
                key = str(key)
                if key and "\n" not in key:
                    grouped.setdefault((len(key), key[0]), []).append(key)
            buckets[column] = {group: "\n".join(keys) for group, keys in grouped.items()}
            for text in buckets[column].values():
                chars.update(text)
        chars.discard("\n")
        return buckets, chars, rowid, last_row


    def build(again: bool = False) -> None:
        """reads all keys, again: also if they were read before (otherwise a thread that waited for another one's first read uses that)"""
        with SuggestionKeys.build_lock:
            if SuggestionKeys.built and not again:
                return
            buckets, chars, rowid, last_row = SuggestionKeys.read_all()
            with SuggestionKeys.lock:
                SuggestionKeys.buckets, SuggestionKeys.chars, SuggestionKeys.rowid, SuggestionKeys.last_row = buckets, chars, rowid, last_row
                SuggestionKeys.added = {column: set() for column in SuggestionKeys.COLUMNS}
                SuggestionKeys.built = time.monotonic()


    def build_in_background(again: bool = True) -> None:
        """full read in a daemon thread, unless one is running already"""
        def target():
            try:
                SuggestionKeys.build(again)
            except Exception as e:
                utl_s.debug(f"Could not read the scrobble keys for spelling suggestions: {e}")
        if not SuggestionKeys.build_lock.locked():
            threading.Thread(target=target, daemon=True).start()


    def warm_up() -> None:
        """starts the first full read (at the first who knows: the keys are ready when a suggestion is needed)"""
        if not SuggestionKeys.built:
            SuggestionKeys.build_in_background(again=False)


    def refresh() -> None:
        """keys up to date: the first full read (waits for it), the scrobbles added since, a new full read in the background once a day,
        a new full read right away if the newest scrobble read was removed (its rowid and the following ones are given out again: scrobbles added since would be missed)"""
        if not SuggestionKeys.built:
            SuggestionKeys.build()
        elif time.monotonic() - SuggestionKeys.built > SUGGEST_KEYS_MAX_AGE:
            SuggestionKeys.build_in_background()
        conFm = utl_m.fm_connection()
        with SuggestionKeys.lock:
            known, known_row = SuggestionKeys.rowid, SuggestionKeys.last_row
        found = conFm.execute("SELECT lfm_name, utc_time FROM scrobbles WHERE rowid = ?", (known,)).fetchone() if known else None
        if (tuple(found) if found else None) != known_row:
            SuggestionKeys.build(again=True)
        with SuggestionKeys.lock:
            rowid, last_row = SuggestionKeys.newest(conFm)
            if rowid > SuggestionKeys.rowid:
                for row in conFm.execute(f"SELECT {', '.join(SuggestionKeys.COLUMNS)} FROM scrobbles WHERE rowid > ? AND rowid <= ?", (SuggestionKeys.rowid, rowid)):
                    for column, key in zip(SuggestionKeys.COLUMNS, row):
                        if key and "\n" not in str(key):
                            SuggestionKeys.added[column].add(str(key))
                            SuggestionKeys.chars.update(str(key))
                SuggestionKeys.rowid, SuggestionKeys.last_row = rowid, last_row


    def min_matches(jaro: float, length_a: int, length_b: int) -> int:
        """fewest matching characters two strings of these lengths need for this Jaro similarity (jaro <= (m/la + m/lb + 1) / 3)"""
        return math.ceil((3 * jaro - 1) / (1 / length_a + 1 / length_b) - 1e-9)


    def candidates(column: str, query: str):
        """the keys in memory that might be SUGGEST_SIMILARITY similar to the query (the others can't reach it), call refresh before
        Jaro-Winkler is jaro + prefix * 0.1 * (1 - jaro): with the same first character (prefix up to 4) jaro needs at least (S - 0.4) / 0.6,
        otherwise S. That needs a number of matching characters, at most the characters of the key that are in the query:
        counted for a whole bucket at once (translate removes the others, a regex finds the long enough lines)"""
        if not query:
            return
        with SuggestionKeys.lock:
            buckets, added, chars = SuggestionKeys.buckets.get(column, {}), set(SuggestionKeys.added.get(column, set())), set(SuggestionKeys.chars)
        length, first = len(query), query[0]
        counts = {char: query.count(char) for char in set(query)}
        others = str.maketrans({char: None for char in chars if char not in counts})
        loose  = (SUGGEST_SIMILARITY - 0.4) / 0.6
        for (key_length, key_first), text in buckets.items():
            if utl_s.jaro_winkler_bound(length, key_length) < SUGGEST_SIMILARITY:
                continue
            need = SuggestionKeys.min_matches(loose if key_first == first else SUGGEST_SIMILARITY, length, key_length)
            if need > min(length, key_length):
                continue
            kept, index, last = text.translate(others), 0, 0
            for match in re.finditer(r"^[^\n]{%d,}$" % max(need, 1), kept, re.M):
                index += kept.count("\n", last, match.start())
                last   = match.start()
                # (the characters of the key that are in the query, minus those more often in the key than in the query: an upper bound of the matches)
                found, spare = match.group(), match.end() - match.start() - need
                for char, count in counts.items():
                    spare -= max(found.count(char) - count, 0)
                    if spare < 0:
                        break
                else:
                    yield text[index * (key_length + 1) : index * (key_length + 1) + key_length] # (all keys of a bucket have the same length)
        yield from added



class WhoKnowsFunctions():

    #########################################################################################################
    ##                                       what to look up                                               ##
    #########################################################################################################


    def display_names(artist_key: str, album_key: str = None, track_key: str = None):
        """most scrobbled spelling (artist, album, track) of the keys, None entries if not scrobbled"""
        conFm = utl_m.fm_connection()
        curFm = conFm.cursor()
        result = []
        for column, condition, params in [("artist_full", "artist_key = ?", [artist_key]),
                                          ("album_full",  "artist_key = ? AND album_key = ?", [artist_key, album_key]),
                                          ("track_full",  "artist_key = ? AND track_key = ?", [artist_key, track_key])]:
            if None in params:
                result.append(None)
                continue
            found = curFm.execute(f"SELECT {column}, COUNT(*) FROM scrobbles WHERE {condition} GROUP BY {column} ORDER BY COUNT(*) DESC LIMIT 1", params).fetchone()
            result.append(str(found[0]) if found and found[0] else None)
        return tuple(result)



    async def lfm_info(ctx, method: str, payload: dict, cooldown: bool = True) -> dict:
        """last.fm API info without cooldown message, empty dict on failure"""
        try:
            rjson = await utl_m.lfm_get(ctx, dict(payload, method=method), cooldown, notify=False)
            return rjson if isinstance(rjson, dict) else {}
        except Exception as e:
            utl_s.debug(f"last.fm {method} failed: {e}")
            return {}



    async def album_cover(ctx, artist: str, album: str, track: str = "", cooldown: bool = True, database_checked: bool = False):
        """(cover url, last.fm tags) from the database or last.fm (album.getInfo, or track.getInfo without album), what last.fm sends is saved
        cooldown False for bulk requests (e.g. charts): one cooldown per lookup would make them take minutes
        database_checked: the caller already found no recent saved cover (no second query)"""
        if album:
            cover = "" if database_checked else await asyncio.to_thread(utl_m.database_cover, artist, album)
            if cover:
                return cover, []
            try:
                return await utl_mi.lastfm_album(ctx, artist, album, cooldown=cooldown)
            except Exception as e:
                utl_s.debug(f"last.fm album.getInfo of {artist} - {album} failed, saved cover instead: {e}")
                return await asyncio.to_thread(utl_m.database_cover, artist, album, True), []
        if not track:
            return "", []
        info  = await WhoKnowsFunctions.lfm_info(ctx, "track.getInfo", {"artist": artist, "track": track}, cooldown)
        await asyncio.to_thread(utl_mi.save_lastfm_track_length, artist, track, info.get("track"))
        if not isinstance(info.get("track"), dict): # (last.fm failed or doesn't know it: the saved cover of its album)
            return await asyncio.to_thread(utl_m.track_cover, artist, track), []
        data  = info.get("track", {}).get("album", {}) if isinstance(info.get("track"), dict) else {}
        cover = utl_mi.lastfm_cover(data)
        album_name  = str(data.get('title') or data.get('name') or "")
        artist_name = str(data.get('artist') or artist) if isinstance(data.get('artist'), str) else artist
        if album_name: # (only the cover counts as tried: the album's tags aren't in the track info)
            await asyncio.to_thread(utl_mi.save_album_lookup, artist_name, album_name, {"lfm_cover": cover}, ["lfm_cover_updated"])
        return cover, []



    async def find_target(ctx, argument: str, wk_type: str, artist_from: list[list[str]] = None, fetch_tags: bool = True):
        """lookup with the error sent to the user (nothing for rate limits, they are reported by the cooldown), None if not found"""
        try:
            return await WhoKnowsFunctions.lookup(ctx, argument, wk_type, artist_from, fetch_tags)
        except Exception as e:
            if str(e) != "rate limit":
                await ctx.send(f"Error: {e}")
            return None



    async def lookup(ctx, argument: str, wk_type: str, artist_from: list[list[str]] = None, fetch_tags: bool = True) -> dict:
        """what to rank: {type, artist, artist_key, name, name_key, header, image, tags, artist_matches}
        type is 'artist', 'album', 'track', 'album without artist' or 'track without artist'
        artist_from: groups of lfm names, an album/track given without artist is assigned to the artist these users scrobbled it most of
        (the next group is only used if the previous one has no matches), without it (or without matches) the type stays '... without artist'"""
        argument = argument.strip()
        target   = {"type": wk_type, "artist": "", "artist_key": "", "name": "", "name_key": "", "image": "", "tags": [], "artist_matches": 0}
        resolved = None
        playing_album = "" # (album of the current track: its custom cover counts for a track too)

        if argument == "":
            data = await fnc_np.current_track(ctx)
            playing_album = data["album"]
            artist, name = data["artist"], (data["album"] if wk_type == "album" else data["song"])
            if wk_type != "artist" and not name:
                raise ValueError(f"Could not find the {wk_type} you are listening to.")
            target["image"] = data["cover"] if wk_type != "artist" else ""
        elif wk_type == "artist":
            artist, name = argument, ""
        else:
            pair = utl_m.split_pair(argument)
            if pair is None:
                key = utl_m.album_key(argument) if wk_type == "album" else utl_m.track_key(argument)
                target.update({"type": f"{wk_type} without artist", "name": argument, "name_key": key,
                               "header": f"{wk_type.capitalize()}: {utl_m.addendum_filter(argument, wk_type).strip()}"})
                resolved = await asyncio.to_thread(WhoKnowsFunctions.top_matched_artist, target, artist_from) if artist_from else None
                if resolved is None:
                    return target
                artist_key, matches = resolved
                db_artist = (await asyncio.to_thread(WhoKnowsFunctions.display_names, artist_key))[0]
                pair = (db_artist or artist_key, argument)
                target.update({"type": wk_type, "name": "", "name_key": "", "header": "", "artist_matches": matches})
            artist, name = pair

        artist_key = resolved[0] if resolved else utl_m.artist_key(artist)
        if artist_key == "":
            raise ValueError("Could not make sense of this artist name.")
        name_key = (utl_m.album_key(name) if wk_type == "album" else utl_m.track_key(name)) if wk_type != "artist" else ""
        db_artist, db_album, db_track = await asyncio.to_thread(WhoKnowsFunctions.display_names, artist_key,
                                                                name_key if wk_type == "album" else None, name_key if wk_type == "track" else None)
        artist = db_artist or artist
        name   = (db_album if wk_type == "album" else db_track) or name
        target.update({"artist": artist, "artist_key": artist_key, "name": name, "name_key": name_key})

        if wk_type == "artist":
            image, tags, updated = await asyncio.to_thread(utl_m.stored_artist_info, artist_key)
            if fetch_tags and updated < utl_s.utcnow() - utl_m.info_max_age(): # (not tried for a while: the update time is also saved if there were no tags; fetch_tags False: the caller asks last.fm itself)
                try:
                    tags = await utl_mi.lastfm_artist(ctx, artist, artist_key, cooldown=True) or tags
                except Exception as e:
                    utl_s.debug(f"last.fm artist.getInfo of {artist} failed: {e}")
            target.update({"image": image, "tags": tags, "header": utl_m.addendum_filter(artist, "artist").strip()})

        elif wk_type == "album":
            # a cover set by mods comes first (some bands' covers are never uploaded to last.fm), then the player's, then saved/last.fm
            custom = await asyncio.to_thread(utl_m.custom_cover, artist, name)
            cover, tags = (custom or target["image"], []) if custom or target["image"] else await WhoKnowsFunctions.album_cover(ctx, artist, name)
            target.update({"image": cover, "tags": tags, "header": f"{utl_m.addendum_filter(artist, 'artist').strip()} - {utl_m.addendum_filter(name, 'album').strip()}"})

        else:
            info = await WhoKnowsFunctions.lfm_info(ctx, "track.getInfo", {"artist": artist, "track": name})
            await asyncio.to_thread(utl_mi.save_lastfm_track_length, artist, name, info.get("track"))
            if not target["image"]:
                try:
                    target["image"] = str(info['track']['album']['image'][-1]['#text'])
                except (KeyError, IndexError, TypeError):
                    pass
            if not target["image"] and not isinstance(info.get("track"), dict): # (last.fm failed or doesn't know it: the saved cover of its album)
                target["image"] = await asyncio.to_thread(utl_m.track_cover, artist, name)
            album_data = info['track'].get('album') if isinstance(info.get("track"), dict) else None
            album_name = playing_album or (str(album_data.get('title') or "") if isinstance(album_data, dict) else "")
            custom     = await asyncio.to_thread(utl_m.custom_cover, artist, album_name) if album_name else ""
            target["image"] = custom or target["image"]
            target.update({"tags": [tag.lower() for tag in utl_mi.lastfm_tag_names(info.get("track") or {}, "toptags")],
                           "header": f"{utl_m.addendum_filter(artist, 'artist').strip()} - {utl_m.addendum_filter(name, 'track').strip()}"})

        if utl_m.is_placeholder_image(target["image"]):
            target["image"] = ""
        return target



    #########################################################################################################
    ##                                        participants / plays                                         ##
    #########################################################################################################


    def participants(server, scope: str) -> dict:
        """lfm_name -> {member (None if not on server), status, private, inactive}
        server scope: members of the server without wk/scrobble bans and inactivity role
        global scope: everyone without scrobble ban, wk banned and users not on this server are shown as private"""
        result = {}
        if scope == "server":
            accounts = utl_m.lfm_accounts()
            for lfm_name, member in utl_m.server_lfm_members(server, ["wk_banned"]).items():
                status = accounts.get(member.id, ("", ""))[1]
                result[lfm_name] = {"member": member, "status": status, "private": False, "inactive": False}
            return result

        active = utl_m.server_lfm_members(server, ["wk_banned"]) if server is not None else {}
        for user_id, (lfm_name, status) in utl_m.lfm_accounts().items():
            if status.startswith("scrobble_banned") or lfm_name in result:
                continue
            member = server.get_member(user_id) if server is not None else None
            private  = member is None or status.startswith("wk_banned")
            inactive = member is not None and not private and lfm_name not in active
            result[lfm_name] = {"member": member, "status": status, "private": private, "inactive": inactive}
        return result



    def name_chunks(lfm_names: list[str]):
        """(placeholders, names) in chunks of NAME_CHUNK names, for queries with all names as variables (sqlite variable limit)"""
        for i in range(0, len(lfm_names), NAME_CHUNK):
            chunk = list(lfm_names[i:i+NAME_CHUNK])
            yield ','.join('?' for _ in chunk), chunk



    def plays_per_user(target: dict, lfm_names: list[str], since=None, until=None) -> dict:
        """lfm_name -> (plays, last time, first valid time or None), of the scrobbles after since up to until (None: no limit)"""
        cond, params = utl_m.condition(target)
        times, time_params = utl_sc.time_condition(since, until)
        cond, params = cond + times, params + time_params
        conFm = utl_m.fm_connection()
        curFm = conFm.cursor()
        result = {}
        for placeholders, chunk in WhoKnowsFunctions.name_chunks(lfm_names):
            rows = curFm.execute(f"SELECT lfm_name, COUNT(*), MAX(utc_time), MIN(CASE WHEN utc_time >= {MIN_VALID_TIME} THEN utc_time END) FROM scrobbles WHERE {cond} AND lfm_name IN ({placeholders}) GROUP BY lfm_name", params + chunk).fetchall()
            for name, count, last, first in rows:
                result[str(name)] = (utl_s.force_integer(count), utl_s.force_integer(last), utl_s.force_integer(first) if first is not None else None)
        return result



    def matched_artists(target: dict, lfm_names: list[str]) -> list[str]:
        """artists of an album/track given without artist (most scrobbled spelling)"""
        cond, params = utl_m.condition(target)
        conFm = utl_m.fm_connection()
        curFm = conFm.cursor()
        counts = {}
        for placeholders, chunk in WhoKnowsFunctions.name_chunks(lfm_names):
            for key, full, count in curFm.execute(f"SELECT artist_key, artist_full, COUNT(*) FROM scrobbles WHERE {cond} AND lfm_name IN ({placeholders}) GROUP BY artist_key, artist_full", params + chunk).fetchall():
                counts[(key, str(full))] = counts.get((key, str(full)), 0) + utl_s.force_integer(count)
        best = {}
        for (key, full), count in counts.items():
            if key not in best or count > best[key][1]:
                best[key] = (full, count)
        return sorted(full.lower() for full, _ in best.values())



    def matches_footer(kind: str, artists: list[str], stats: str = "", limit: int = 2048) -> str:
        """footer of an album/track without artist, the same in every command: 'artist matches: a, b' (shortened to the limit)
        and a line '<kind> - N potential artists - <stats>' (one artist: just 'album'/'track'), '' without artists"""
        if not artists:
            return ""
        info = f"\n{kind} - {len(artists)} potential artists" if len(artists) > 1 else f"\n{kind.split()[0]}"
        info += f" - {stats}" if stats else ""
        return utl_s.shorten("artist matches: " + ", ".join(artists), limit - len(info)) + info



    def top_matched_artist(target: dict, name_groups: list[list[str]]):
        """(artist_key, number of matched artists) of the artist with the most plays of an album/track given without artist, None without matches
        name_groups: lfm names whose plays count, the next group is only used if the previous one has no matches"""
        cond, params = utl_m.condition(target)
        conFm = utl_m.fm_connection()
        curFm = conFm.cursor()
        for lfm_names in name_groups:
            plays = {}
            for placeholders, chunk in WhoKnowsFunctions.name_chunks(lfm_names):
                rows = curFm.execute(f"SELECT artist_key, COUNT(*) FROM scrobbles WHERE {cond} AND artist_key != '' AND lfm_name IN ({placeholders}) GROUP BY artist_key", params + chunk).fetchall()
                for key, count in rows:
                    plays[str(key)] = plays.get(str(key), 0) + utl_s.force_integer(count)
            if plays:
                return min(plays, key=lambda k: (-plays[k], k)), len(plays)
        return None



    def thumbnail(target: dict) -> str:
        """image of the target for an embed thumbnail, empty for album covers marked as NSFW"""
        if target["type"] == "album":
            return utl_m.thumbnail_cover(target["artist"], target["name"], target["image"])
        return target["image"]



    def match_note(target: dict) -> str:
        """footer note if an album/track without artist was assigned to the most played of several matching artists"""
        matches = target.get("artist_matches", 0)
        if matches <= 1:
            return ""
        return f"most played of {matches} matching artists (use --all to combine them)"



    #########################################################################################################
    ##                                   spelling suggestions (did you mean)                               ##
    #########################################################################################################


    def closest_keys(query: str, candidates, limit: int) -> list[str]:
        """the candidate keys most similar to the query (Jaro-Winkler, at least SUGGEST_SIMILARITY), best first"""
        scored, length = {}, len(query)
        for candidate in candidates:
            if not candidate or candidate in scored or utl_s.jaro_winkler_bound(length, len(candidate)) < SUGGEST_SIMILARITY:
                continue
            scored[candidate] = utl_s.jaro_winkler(query, candidate)
        best = sorted((-score, candidate) for candidate, score in scored.items() if score >= SUGGEST_SIMILARITY)
        return [candidate for _, candidate in best[:limit]]



    def scrobbled(cur, condition: str, params: list, lfm_names: list[str] = None) -> bool:
        """whether there are scrobbles matching the condition (of these users, of anyone with None)"""
        if lfm_names is None:
            return cur.execute(f"SELECT 1 FROM scrobbles WHERE {condition} LIMIT 1", params).fetchone() is not None
        return any(cur.execute(f"SELECT 1 FROM scrobbles WHERE {condition} AND lfm_name IN ({placeholders}) LIMIT 1", params + chunk).fetchone() is not None
                   for placeholders, chunk in WhoKnowsFunctions.name_chunks(lfm_names))



    def similar_artists(cur, artist_key: str, lfm_names: list[str], limit: int) -> list[str]:
        """artist keys similar to the given one that these users scrobbled, most similar first"""
        SuggestionKeys.refresh()
        found = []
        for key in WhoKnowsFunctions.closest_keys(artist_key, SuggestionKeys.candidates("artist_key", artist_key), SUGGEST_CANDIDATES):
            if key != artist_key and WhoKnowsFunctions.scrobbled(cur, "artist_key = ?", [key], lfm_names):
                found.append(key)
                if len(found) >= limit:
                    break
        return found



    def suggestion(argument: str, wk_type: str, lfm_names: list[str]):
        """(shown name, command argument) of the closest spelling these users scrobbled, for a who knows without listeners, None if there is none
        no suggestion if the name was scrobbled by anyone of this bot (spelled correctly, just not listened to by these users)"""
        argument = argument.strip()
        if not argument or not lfm_names:
            return None
        conFm = utl_m.fm_connection()
        cur   = conFm.cursor()

        if wk_type == "artist":
            artist_key = utl_m.artist_key(argument)
            if not artist_key or WhoKnowsFunctions.scrobbled(cur, "artist_key = ?", [artist_key]):
                return None
            found = WhoKnowsFunctions.similar_artists(cur, artist_key, lfm_names, 1)
            if not found:
                return None
            name = WhoKnowsFunctions.display_names(found[0])[0] or found[0]
            return name, name

        column   = "album_key" if wk_type == "album" else "track_key"
        name_key = utl_m.album_key if wk_type == "album" else utl_m.track_key
        pair     = utl_m.split_pair(argument)
        if pair is not None:
            artist_key, key = utl_m.artist_key(pair[0]), name_key(pair[1])
            if not artist_key or not key or WhoKnowsFunctions.scrobbled(cur, f"artist_key = ? AND {column} = ?", [artist_key, key]):
                return None
            # the given artist if these users scrobbled it, otherwise the most similar ones (album/track spelling compared within each artist)
            artist_keys = [artist_key] if WhoKnowsFunctions.scrobbled(cur, "artist_key = ?", [artist_key], lfm_names) else WhoKnowsFunctions.similar_artists(cur, artist_key, lfm_names, 5)
            for candidate_artist in artist_keys:
                names = set()
                for placeholders, chunk in WhoKnowsFunctions.name_chunks(lfm_names):
                    names.update(row[0] for row in cur.execute(f"SELECT DISTINCT {column} FROM scrobbles WHERE artist_key = ? AND lfm_name IN ({placeholders})", [candidate_artist] + chunk))
                best = WhoKnowsFunctions.closest_keys(key, names, 1)
                if best:
                    return WhoKnowsFunctions.suggested_pair(candidate_artist, best[0], wk_type)
            return None

        # without artist: all album/track names of this bot (kept in memory, SuggestionKeys), the most similar one these users scrobbled,
        # assigned to the artist they scrobbled it most of (as the who knows does)
        key = name_key(argument)
        if not key or WhoKnowsFunctions.scrobbled(cur, f"{column} = ?", [key]):
            return None
        SuggestionKeys.refresh()
        for candidate in WhoKnowsFunctions.closest_keys(key, SuggestionKeys.candidates(column, key), SUGGEST_CANDIDATES):
            resolved = WhoKnowsFunctions.top_matched_artist({"type": f"{wk_type} without artist", "name_key": candidate}, [lfm_names])
            if resolved:
                return WhoKnowsFunctions.suggested_pair(resolved[0], candidate, wk_type)
        return None



    def suggested_pair(artist_key: str, key: str, wk_type: str):
        """('artist - album/track', argument for the rerun) in the most scrobbled spellings
        the argument leaves out an artist's ' - Topic' (not part of its key), as the rerun splits artist and name at the first ' - '"""
        artist, album, track = WhoKnowsFunctions.display_names(artist_key, key if wk_type == "album" else None, key if wk_type == "track" else None)
        artist, name = artist or artist_key, (album if wk_type == 'album' else track) or key
        argument_artist = artist[:-len(" - Topic")] if artist.endswith(" - Topic") else artist
        return f"{artist} - {name}", f"{argument_artist} - {name}"



    async def offer_suggestion(ctx, suggested, wk_type: str, scope: str) -> None:
        """'Did you mean ...?' with a ✅: a click of the command author within SUGGEST_TIMEOUT_SEC runs the who knows again with that spelling,
        otherwise the ✅ is removed"""
        shown, argument = suggested
        message = await ctx.send(f"Did you mean **{utl_t.clean_text_escape_markdown(utl_m.addendum_filter(shown, wk_type).strip())}**?", allowed_mentions=discord.AllowedMentions.none())
        try:
            await message.add_reaction(SUGGEST_EMOJI)
        except Exception as e:
            utl_s.debug(f"Could not add suggestion reaction: {e}")
            return

        def check(payload):
            return payload.message_id == message.id and payload.user_id == ctx.author.id and str(payload.emoji) == SUGGEST_EMOJI
        try:
            await ctx.bot.wait_for("raw_reaction_add", timeout=SUGGEST_TIMEOUT_SEC, check=check)
        except asyncio.TimeoutError:
            try:
                await message.remove_reaction(SUGGEST_EMOJI, ctx.bot.user)
            except Exception as e:
                utl_s.debug(f"Could not remove suggestion reaction: {e}")
            return
        await WhoKnowsFunctions.whoknows(ctx, argument, wk_type, scope, suggest=False)



    #########################################################################################################
    ##                                            crowns                                                   ##
    #########################################################################################################


    def set_crown(server_id: int, artist_full: str, artist_key: str, lfm_name: str, discord_name: str, playcount: int) -> None:
        conC = sqlite3.connect(f'databases/{server_id}/community.db')
        curC = conC.cursor()
        curC.execute("DELETE FROM scrobble_crowns WHERE artist_key = ?", (artist_key,))
        curC.execute("INSERT INTO scrobble_crowns VALUES (?,?,?,?,?,?)", (artist_full, artist_key, lfm_name, discord_name, playcount, ""))
        conC.commit()



    def crown_update(server, target: dict, holder: str, member, playcount: int) -> str:
        """updates the crown of the artist, returns text for the embed"""
        previous = utl_m.crown_row(server.id, target["artist_key"])
        WhoKnowsFunctions.set_crown(server.id, target["artist"], target["artist_key"], holder, member.name, playcount)
        if previous is None or not previous[0]:
            return f"Crown claimed by {member.name} with {playcount} plays! {utl_g.emoji('thumbs_up')}"
        if previous[0].lower() == holder.lower():
            if playcount > previous[2]:
                return f"(Updated crown playcount from {previous[2]} to {playcount}. {utl_g.emoji('stonks')})"
            return ""
        return f"{member.name} yoinked crown (with {playcount} plays) from {previous[1]} ({previous[2]} plays)! {utl_g.emoji('unleashed')}"



    #########################################################################################################
    ##                                            commands                                                 ##
    #########################################################################################################


    async def target_plays(ctx, argument: str, wk_type: str, scope: str, since=None, until=None):
        """(participants, target, plays per participant) for who knows and first scrobblers, target None if not found (message already sent)
        album/track without artist: the artist with the most plays among the participants, with '--all' all matching artists combined
        since, until: only the plays after since up to until (None: no limit; the artist of an album/track without artist is still the one with the most plays of all time)"""
        argument, combine = utl_m.split_all_flag(argument)
        people = WhoKnowsFunctions.participants(ctx.guild, scope)
        target = await WhoKnowsFunctions.find_target(ctx, argument, wk_type, None if combine else [list(people)])
        if target is None:
            return people, None, {}
        plays = await asyncio.to_thread(WhoKnowsFunctions.plays_per_user, target, list(people), since, until)
        return people, target, plays



    def time_option(argument: str, wk_type: str) -> tuple:
        """(timeframe: seconds, ('year', 2023) or None for all time, argument without it) of a who knows argument
        a timeframe or year counts as first or last word (or anywhere with two hyphens), not if the words form something scrobbled (see utl_sc.split_artist_options)
        raises ValueError for a year without scrobbles given with two hyphens ('--1999')"""
        given, combine = utl_m.split_all_flag(argument)
        words = given.split()
        if not any(w.lower().removeprefix("--") in TIMEFRAMES or utl_sc.calendar_year(w) is not None or (w.startswith("--") and utl_sc.year_error(w)) for w in words):
            return None, argument
        timelength, _, rest = utl_sc.split_artist_options(words, None, "c", wk_type, False, True)
        return timelength, ' '.join(rest) + (" --all" if combine else "")



    async def whoknows(ctx, argument: str, wk_type: str, scope: str = "server", suggest: bool = True) -> None:
        """suggest: without listeners a possibly misspelled name gets a 'Did you mean' with the closest spelling the participants scrobbled"""
        search = None
        if suggest:
            SuggestionKeys.warm_up() # (first who knows: the keys for a spelling suggestion are read in the background)
        async with ctx.typing():
            try:
                timelength, argument = await asyncio.to_thread(WhoKnowsFunctions.time_option, argument, wk_type)
            except ValueError as e:
                await ctx.send(str(e))
                return
            bounds = ()
            if timelength is not None:
                bounds = utl_sc.top_bounds(timelength, utl_s.utcnow())[:2]
                suggest = False # (no listeners in a timeframe isn't a sign of a misspelled name)
            people, target, plays = await WhoKnowsFunctions.target_plays(ctx, argument, wk_type, scope, *bounds)
            if target is None:
                return
            ranking = [[name, count, last] for name, (count, last, _) in plays.items() if count > 0]
            ranking.sort(key=lambda x: (-x[1], x[2])) # ties: who reached the count first
            listeners   = len(ranking)
            total_plays = sum(x[1] for x in ranking)

            own_lfm = (utl_m.lfm_account(ctx.author.id) or (None, ""))[0]
            if own_lfm in people and own_lfm not in [x[0] for x in ranking] and not people[own_lfm]["private"]:
                ranking.append([own_lfm, 0, 0]) # always show the author

            crown_holder = None
            if scope == "server" and target["type"] == "artist" and timelength is None: # (crowns go by the plays of all time)
                for name, count, _ in ranking:
                    if count < CROWN_MIN_PLAYS:
                        break
                    if not people[name]["status"].startswith("crown_banned"):
                        crown_holder = (name, count)
                        break

            crown_emoji = utl_g.emoji("crown")
            crown_shown = crown_emoji if utl_g.emoji_is_set("crown") else f"`{crown_emoji}`" # set emoji without backticks, fallback in code style like the numbers
            lines = []
            for i, (name, count, _) in enumerate(ranking, start=1):
                person = people[name]
                is_own = name == own_lfm
                if i > WK_LIST_LENGTH and not is_own:
                    continue
                placing = crown_shown if crown_holder is not None and name == crown_holder[0] else f"`{i}.`"
                if person["private"]:
                    shown = "*private user*"
                elif person["inactive"]:
                    shown = f"{utl_t.clean_text_escape_markdown(person['member'].name)} ({utl_g.emoji('inactive')})"
                else:
                    shown = f"[{utl_t.escape_link_text(person['member'].name)}](https://www.last.fm/user/{name})"
                    if is_own:
                        shown = f"**{shown}**"
                lines.append(f"{placing} {shown} - **{count}** plays")

            kind = target["type"]
            given, _ = utl_m.split_all_flag(argument)
            if listeners == 0 and suggest and given.strip():
                search = asyncio.create_task(asyncio.to_thread(WhoKnowsFunctions.suggestion, given, wk_type, list(people)))
                search_start = time.monotonic()
            if listeners == 0:
                if scope == "global":
                    description = "Could not find any matches."
                else:
                    description = f"No one here has listened to this {kind}{' in this timeframe' if timelength is not None else ''}."
            else:
                description = '\n'.join(lines)
                if crown_holder is not None:
                    crown_text = await asyncio.to_thread(WhoKnowsFunctions.crown_update, ctx.guild, target, crown_holder[0], people[crown_holder[0]]["member"], crown_holder[1])
                    if crown_text:
                        description += f"\n{crown_text}"

            header = target["header"] + (" globally (within this bot)" if scope == "global" else f" in {ctx.guild.name}") + utl_sc.period_suffix(timelength)
            embed  = discord.Embed(title=header[:256], description=description[:4096], color=WK_COLOUR)
            stats  = f"{listeners} listener{'' if listeners == 1 else 's'} - {total_plays} plays" if listeners > 0 else ""
            if "without artist" in kind:
                artists = await asyncio.to_thread(WhoKnowsFunctions.matched_artists, target, [x[0] for x in ranking if x[1] > 0])
                footer  = WhoKnowsFunctions.matches_footer(kind, artists, stats)
            else:
                footer = TAG_SEPARATOR.join(utl_m.filter_genre_tags(target["tags"])) + (f"\n{kind} - {stats}" if stats else "")
                note   = WhoKnowsFunctions.match_note(target)
                if note:
                    footer += f"\n{note}"
            if footer.strip():
                embed.set_footer(text=footer.strip()[:2048])
            if WhoKnowsFunctions.thumbnail(target):
                embed.set_thumbnail(url=WhoKnowsFunctions.thumbnail(target))
            if search is not None:
                await asyncio.wait({search}, timeout=SUGGEST_WAIT_SEC) # (a quick search: answer and suggestion at once, otherwise the answer first)
        await ctx.send(embed=embed)

        if search is not None:
            if not search.done():
                async with ctx.typing():
                    await asyncio.wait({search}, timeout=max(SUGGEST_MAX_SEC - (time.monotonic() - search_start), 0))
            suggested = None
            if not search.done():
                # (the thread can't be stopped: it finishes in the background, its result or error is dropped)
                search.add_done_callback(lambda task: task.cancelled() or task.exception())
                utl_s.debug(f"Dropped the spelling suggestion for '{given}': search took longer than {SUGGEST_MAX_SEC}s")
            else:
                try:
                    suggested = search.result()
                except Exception as e:
                    utl_s.debug(f"Error while searching a spelling suggestion: {e}")
            if suggested:
                await WhoKnowsFunctions.offer_suggestion(ctx, suggested, wk_type, scope)



    async def first_scrobblers(ctx, argument: str, wk_type: str) -> None:
        async with ctx.typing():
            people, target, plays = await WhoKnowsFunctions.target_plays(ctx, argument, wk_type, "server")
            if target is None:
                return
            firsts  = sorted([(first, name) for name, (count, _, first) in plays.items() if count > 0 and first is not None])
            lines   = [f"{i}. [{utl_t.escape_link_text(people[name]['member'].name)}](https://www.last.fm/user/{name}) - <t:{first}:D>" for i, (first, name) in enumerate(firsts[:FIRST_LIST_LENGTH], start=1)]

            kind = target["type"]
            description = '\n'.join(lines) if lines else f"No one here has listened to this {kind}. {utl_g.emoji('disappointed')}"
            stats   = f"first scrobblers - {len(firsts)} listeners"
            artists = []
            if "without artist" in kind and lines:
                artists = await asyncio.to_thread(WhoKnowsFunctions.matched_artists, target, [name for _, name in firsts])

            header = f"{target['header']} : First {len(lines)} in {ctx.guild.name}"
            embed  = discord.Embed(title=header[:256], description=description[:4096], color=WK_COLOUR)
            note   = WhoKnowsFunctions.match_note(target)
            footer = WhoKnowsFunctions.matches_footer(kind, artists, stats, 2048 - len(note) - 1) or f"{kind} - {stats}"
            embed.set_footer(text=footer + (f"\n{note}" if note else ""))
            if WhoKnowsFunctions.thumbnail(target):
                embed.set_thumbnail(url=WhoKnowsFunctions.thumbnail(target))
        await ctx.send(embed=embed)
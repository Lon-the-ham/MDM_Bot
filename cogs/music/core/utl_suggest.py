import math
import re
import threading
import time

from cogs.music.core.utl_music   import MusicUtils  as utl_m
from cogs.music.core.utl_targets import TargetUtils as utl_tg
from cogs.utils.utl_simple       import SimpleUtils as utl_s
from cogs.utils.utl_time         import DAY

# SPELLING SUGGESTIONS: the closest artist, album or track name in the scrobbles for a misspelled one

SUGGEST_SIMILARITY   = 0.85 # minimum Jaro-Winkler similarity of the name keys
SUGGEST_CANDIDATES   = 25   # most similar names checked for plays of the users
SUGGEST_KEYS_MAX_AGE = DAY  # the keys in memory are read again from scratch after this long (keys of removed scrobbles stay until then)



class SuggestionKeys():
    """the distinct keys of one column (artist_key, album_key or track_key) of all scrobbles in memory: the candidates of the spelling suggestions
    a full read takes seconds with millions of scrobbles, so it runs once in the background, then only scrobbles added since are read
    (keys of removed scrobbles stay until the next full read: every candidate is checked for plays anyway)
    stored per (length, first character) as one newline-joined string: takes far less memory and can be searched at once (see candidates)"""
    columns = {}   # column -> its SuggestionKeys (each is read on its own: a misspelled album doesn't wait for the far more track names)
    warming = None # thread of warm_up

    def __init__(self, column: str) -> None:
        self.column     = column
        self.lock       = threading.Lock() # the fields below
        self.build_lock = threading.Lock() # one full read at a time
        self.buckets    = {}    # (length, first character) -> keys joined by newlines
        self.added      = set() # keys of scrobbles added since the full read
        self.chars      = set() # every character of the keys
        self.rowid      = 0     # highest rowid read
        self.last_row   = None  # (user, time) of the scrobble with this rowid (if it changed, scrobbles were removed and their rowids given out again)
        self.built      = 0.0   # time.monotonic() of the full read, 0 if there is none



    @staticmethod
    def newest(conFm):
        """(highest rowid, (user, time) of its scrobble) of the scrobbles
        (not the keys: fmdebug and reloaddbs change them in place, that's no removed scrobble)"""
        found = conFm.execute("SELECT rowid, lfm_name, utc_time FROM scrobbles ORDER BY rowid DESC LIMIT 1").fetchone()
        return (utl_s.force_integer(found[0]), tuple(found[1:])) if found else (0, None)



    def read_all(self):
        """(buckets, characters, highest rowid, its scrobble) of all scrobbles
        each key found by an index search for the next higher one (skip-scan): about twice as fast as a DISTINCT, which reads every scrobble's index entry"""
        conFm           = utl_m.fm_connection()
        rowid, last_row = SuggestionKeys.newest(conFm)
        grouped, chars  = {}, set()
        query = f"""WITH RECURSIVE k(x) AS (SELECT MIN({self.column}) FROM scrobbles
                    UNION ALL SELECT (SELECT MIN({self.column}) FROM scrobbles WHERE {self.column} > x) FROM k WHERE x IS NOT NULL)
                    SELECT x FROM k WHERE x IS NOT NULL"""
        for (key,) in conFm.execute(query):
            key = str(key)
            if key and "\n" not in key:
                grouped.setdefault((len(key), key[0]), []).append(key)
        buckets = {group: "\n".join(keys) for group, keys in grouped.items()}
        for text in buckets.values():
            chars.update(text)
        chars.discard("\n")
        return buckets, chars, rowid, last_row



    def build(self, again: bool = False) -> None:
        """reads all keys, again: also if they were read before (otherwise a thread that waited for another one's first read uses that)"""
        with self.build_lock:
            if self.built and not again:
                return
            buckets, chars, rowid, last_row = self.read_all()
            with self.lock:
                self.buckets, self.chars, self.rowid, self.last_row = buckets, chars, rowid, last_row
                self.added = set()
                self.built = time.monotonic()



    @staticmethod
    def build_in_background(keys: list, again: bool):
        """full read of these SuggestionKeys one after another in a daemon thread"""
        def target():
            try:
                for entry in keys:
                    entry.build(again)
            except Exception as e:
                utl_s.debug(f"Could not read the scrobble keys for spelling suggestions: {e}")
        thread = threading.Thread(target=target, daemon=True)
        thread.start()
        return thread



    @staticmethod
    def warm_up() -> None:
        """starts the first full read, unless it's done or running (a minute after start-up, so the keys are ready when a suggestion is needed)"""
        missing = [entry for entry in SuggestionKeys.columns.values() if not entry.built]
        if missing and not (SuggestionKeys.warming and SuggestionKeys.warming.is_alive()):
            SuggestionKeys.warming = SuggestionKeys.build_in_background(missing, False)



    def refresh(self) -> None:
        """brings the keys up to date: reads the scrobbles added since, everything at the first call, once a day (in the background)
        and if the newest scrobble read was removed (its rowid is given out again, so new scrobbles would be missed)"""
        if not self.built:
            self.build()
        elif time.monotonic() - self.built > SUGGEST_KEYS_MAX_AGE and not self.build_lock.locked():
            SuggestionKeys.build_in_background([self], True)
        conFm = utl_m.fm_connection()
        with self.lock:
            known, known_row = self.rowid, self.last_row
        found = conFm.execute("SELECT lfm_name, utc_time FROM scrobbles WHERE rowid = ?", (known,)).fetchone() if known else None
        if (tuple(found) if found else None) != known_row:
            self.build(again=True)
        with self.lock:
            rowid, last_row = SuggestionKeys.newest(conFm)
            if rowid > self.rowid:
                for (key,) in conFm.execute(f"SELECT {self.column} FROM scrobbles WHERE rowid > ? AND rowid <= ?", (self.rowid, rowid)):
                    if key and "\n" not in str(key):
                        self.added.add(str(key))
                        self.chars.update(str(key))
                self.rowid, self.last_row = rowid, last_row



    @staticmethod
    def add_keys(column: str, keys: list[str]) -> None:
        """adds keys that got scrobbles without new rows (after alias changes), ones without scrobbles don't matter"""
        entry = SuggestionKeys.columns[column]
        with entry.lock:
            entry.added.update(keys)
            entry.chars.update(*keys)



    @staticmethod
    def min_matches(jaro: float, length_a: int, length_b: int) -> int:
        """fewest matching characters two strings of these lengths need for this Jaro similarity (jaro <= (m/la + m/lb + 1) / 3)"""
        return math.ceil((3 * jaro - 1) / (1 / length_a + 1 / length_b) - 1e-9)



    def candidates(self, query: str):
        """the keys in memory that might be SUGGEST_SIMILARITY similar to the query (the others can't reach it), call refresh before
        that similarity needs a minimum number of matching characters, at most the characters of the key that are in the query:
        counted for a whole bucket at once (translate removes the others, a regex finds the long enough lines)"""
        if not query:
            return
        with self.lock:
            buckets, added, chars = self.buckets, set(self.added), set(self.chars)
        length, first = len(query), query[0]
        counts = {char: query.count(char) for char in set(query)}
        others = str.maketrans({char: None for char in chars if char not in counts})
        loose  = (SUGGEST_SIMILARITY - 0.4) / 0.6 # jaro needed with the same first character (Jaro-Winkler: jaro + prefix * 0.1 * (1 - jaro), prefix up to 4)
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


SuggestionKeys.columns = {column: SuggestionKeys(column) for column in ("album_key", "artist_key", "track_key")} # (warm_up reads them in this order, tracks take longest)



class SuggestUtils():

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
                   for placeholders, chunk in utl_m.name_chunks(lfm_names))



    def similar_artists(cur, artist_key: str, lfm_names: list[str], limit: int) -> list[str]:
        """artist keys similar to the given one that these users scrobbled, most similar first"""
        keys, found = SuggestionKeys.columns["artist_key"], []
        keys.refresh()
        for key in SuggestUtils.closest_keys(artist_key, keys.candidates(artist_key), SUGGEST_CANDIDATES):
            if key != artist_key and SuggestUtils.scrobbled(cur, "artist_key = ?", [key], lfm_names):
                found.append(key)
                if len(found) >= limit:
                    break
        return found



    def suggestion(argument: str, wk_type: str, lfm_names: list[str], artist_from: list[list[str]] = None):
        """(shown name, command argument) of the closest spelling these users scrobbled, for a name without matches, None if there is none
        no suggestion if the name was scrobbled by anyone of this bot (spelled correctly, just not listened to by these users)
        artist_from: groups of lfm names for the artist of an album/track without artist (see TargetUtils.top_matched_artist), default: these users"""
        argument = argument.strip()
        if not argument or not lfm_names:
            return None
        conFm = utl_m.fm_connection()
        cur   = conFm.cursor()

        if wk_type == "artist":
            artist_key = utl_m.artist_key(argument)
            if not artist_key or SuggestUtils.scrobbled(cur, "artist_key = ?", [artist_key]):
                return None
            found = SuggestUtils.similar_artists(cur, artist_key, lfm_names, 1)
            if not found:
                return None
            name = utl_tg.display_names(found[0])[0] or found[0]
            return name, name

        column = "album_key" if wk_type == "album" else "track_key"
        pair   = utl_m.split_pair(argument)
        if pair is not None:
            artist_key, key = utl_m.release_keys(*pair) if wk_type == "album" else (utl_m.artist_key(pair[0]), utl_m.track_key(pair[1]))
            if not artist_key or not key or SuggestUtils.scrobbled(cur, f"artist_key = ? AND {column} = ?", [artist_key, key]):
                return None
            # the given artist if these users scrobbled it, otherwise the most similar ones (album/track spelling compared within each artist)
            artist_keys = [artist_key] if SuggestUtils.scrobbled(cur, "artist_key = ?", [artist_key], lfm_names) else SuggestUtils.similar_artists(cur, artist_key, lfm_names, 5)
            for candidate_artist in artist_keys:
                names = set()
                for placeholders, chunk in utl_m.name_chunks(lfm_names):
                    names.update(row[0] for row in cur.execute(f"SELECT DISTINCT {column} FROM scrobbles WHERE artist_key = ? AND lfm_name IN ({placeholders})", [candidate_artist] + chunk))
                best = SuggestUtils.closest_keys(key, names, 1)
                if best:
                    return SuggestUtils.suggested_pair(candidate_artist, best[0], wk_type)
            return None

        # without artist: all album/track names of this bot (kept in memory, SuggestionKeys), the most similar one these users scrobbled,
        # assigned to the artist they (or the users of artist_from) scrobbled it most of
        key = utl_m.album_key_without_artist(argument) if wk_type == "album" else utl_m.track_key(argument)
        if not key or SuggestUtils.scrobbled(cur, f"{column} = ?", [key]):
            return None
        keys = SuggestionKeys.columns[column]
        keys.refresh()
        for candidate in SuggestUtils.closest_keys(key, keys.candidates(key), SUGGEST_CANDIDATES):
            resolved = utl_tg.top_matched_artist({"type": f"{wk_type} without artist", "name_key": candidate}, artist_from or [lfm_names])
            if resolved:
                return SuggestUtils.suggested_pair(resolved[0], candidate, wk_type)
        return None



    def suggested_pair(artist_key: str, key: str, wk_type: str):
        """('artist - album/track', argument for the rerun) in the most scrobbled spellings
        the argument leaves out an artist's ' - Topic' (not part of its key), as the rerun splits artist and name at the first ' - '"""
        artist, album, track = utl_tg.display_names(artist_key, key if wk_type == "album" else None, key if wk_type == "track" else None)
        artist, name = artist or artist_key, (album if wk_type == 'album' else track) or key
        argument_artist = artist[:-len(" - Topic")] if artist.endswith(" - Topic") else artist
        return f"{artist} - {name}", f"{argument_artist} - {name}"

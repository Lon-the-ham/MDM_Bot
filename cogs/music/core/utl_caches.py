import sqlite3
import time

from cogs.music.core.utl_genres    import GenreUtils as utl_ge, CUSTOM_MAPS
from cogs.music.core.utl_music     import MusicUtils as utl_m, INFO_CHANGES
from cogs.music.core.utl_scrobbles import MIN_VALID_TIME
from cogs.utils.utl_general        import GeneralUtils as utl_g

# GENRE CACHES (host setting 'genre caches', default off), built and kept up to date by the time loops (see fnc_music_maintenance.genre_caches):
# - plays_month in fm.db: plays per user, artist and month, kept exact by triggers on scrobbles (every insert, delete and update),
#   so totals and month/year graphs of an artist or genre don't read single scrobbles (costs up to ~80% more time per scrobble insert, about 0.5 ms on a slow disk)
# - genre tag index in memory: cleaned tag -> keys of the artists with it, so finding a genre's artists doesn't scan and clean info_artists,
#   rebuilt within a minute when the bot saves artist tags or names, info_artists gets new rows (also e.g. fm.db replaced), tag bans or genre aliases change,
#   and every GENRE_REFRESH anyway (for changes made outside the bot)
# while a cache isn't ready (building, switched off, fm.db replaced by a cloud download) the commands read the scrobbles and info_artists as without it

CACHE_SETTING  = "genre caches"
PLAYS_TABLE    = "plays_month"
READY_TABLE    = "plays_month_ready" # created once plays_month is completely filled
DONE_TABLE     = "plays_month_done"  # users already recounted while plays_month is being built (an interrupted build continues with the others)
PLAYS_CHUNK    = 500 # artists per recount transaction: scrobble imports only wait for one such chunk
TRIGGERS       = ["plays_month_insert", "plays_month_delete", "plays_month_update"]
INVALID_MONTH  = "" # month of scrobbles without valid time (they count in totals, not in graphs)
GENRE_REFRESH  = 6*60*60 # seconds after which the genre tag index is rebuilt even if nothing seems to have changed

GENRE_INDEX = {"tags": None, "signature": None, "built": 0} # tags: (cleaned tag -> artist keys, cleaned tag -> search keys), None while not built



def month_sql(prefix: str = "") -> str:
    """SQL expression of the month ('2023-07', like utl_plays_graph.group_sql) of a scrobble (prefix 'NEW.'/'OLD.' in triggers), '' without valid time"""
    t = f"CAST({prefix}utc_time AS INTEGER)"
    return f"(CASE WHEN {t} >= {MIN_VALID_TIME} THEN strftime('%Y-%m', {t}, 'unixepoch') ELSE '{INVALID_MONTH}' END)"



class CacheUtils():

    def switched_on() -> bool:
        """host setting 'genre caches' in 0host.db, off if not set"""
        return utl_g.get_host_setting(CACHE_SETTING, "off").lower() == "on"



    #########################################################################################################
    ##                                      plays per month (fm.db)                                        ##
    #########################################################################################################


    def plays_ready(cur=None) -> bool:
        """whether plays_month can be used: switched on, completely filled and kept up to date by all its triggers"""
        if not CacheUtils.switched_on():
            return False
        cur   = cur or utl_m.fm_connection().cursor()
        names = TRIGGERS + [PLAYS_TABLE, READY_TABLE]
        found = cur.execute(f"SELECT COUNT(*) FROM sqlite_master WHERE name IN ({','.join('?' for _ in names)})", names).fetchone()[0]
        return found == len(names)



    def plays_exist(con) -> bool:
        """whether any part of the plays cache is in fm.db"""
        names = TRIGGERS + [PLAYS_TABLE, READY_TABLE, DONE_TABLE]
        return con.execute(f"SELECT COUNT(*) FROM sqlite_master WHERE name IN ({','.join('?' for _ in names)})", names).fetchone()[0] > 0



    def plays_resumable(con) -> bool:
        """whether a build of the plays cache was started and can continue: table, triggers and the list of recounted users are there, the ready mark not"""
        names = TRIGGERS + [PLAYS_TABLE, DONE_TABLE]
        found = con.execute(f"SELECT COUNT(*) FROM sqlite_master WHERE name IN ({','.join('?' for _ in names)})", names).fetchone()[0]
        ready = con.execute("SELECT 1 FROM sqlite_master WHERE name = ?", (READY_TABLE,)).fetchone()
        return found == len(names) and ready is None



    def drop_plays(con) -> None:
        """removes table, triggers and ready mark of the plays cache (its pages are reused for new data, the file keeps its size)"""
        for trigger in TRIGGERS:
            con.execute(f"DROP TRIGGER IF EXISTS {trigger}")
        con.execute(f"DROP TABLE IF EXISTS {READY_TABLE}")
        con.execute(f"DROP TABLE IF EXISTS {DONE_TABLE}")
        con.execute(f"DROP TABLE IF EXISTS {PLAYS_TABLE}")
        con.commit()



    def build_plays(con=None) -> tuple[bool, int, int]:
        """builds plays_month or continues an interrupted build, returns (complete, users recounted, all users)
        first table and triggers (from then on every change is counted), then each user's plays recounted, PLAYS_CHUNK artists per transaction:
        changes counted by the triggers before a chunk's recount are replaced by it, later ones add to it, so nothing is counted twice or missed,
        and scrobble imports only wait for one chunk at a time
        a user whose recount finds the database locked (e.g. a long import) is left for the next call, the ready mark comes once all are done"""
        con = con or utl_m.fm_connection()
        if not CacheUtils.plays_resumable(con):
            try:
                CacheUtils.start_plays(con)
            except sqlite3.OperationalError as e:
                if not CacheUtils.locked(e):
                    raise
                con.rollback()
                return False, 0, 0
        done  = {row[0] for row in con.execute(f"SELECT lfm_name FROM {DONE_TABLE}").fetchall()}
        users = [row[0] for row in con.execute("SELECT DISTINCT lfm_name FROM scrobbles WHERE lfm_name IS NOT NULL").fetchall()]
        left  = 0
        for user in users:
            if user in done:
                continue
            try:
                CacheUtils.recount_user(con, user)
            except sqlite3.OperationalError as e:
                if not CacheUtils.locked(e):
                    raise
                con.rollback()
                left += 1
        if left:
            return False, len(users) - left, len(users)
        con.execute(f"CREATE TABLE {READY_TABLE} (built integer)")
        con.execute(f"INSERT INTO {READY_TABLE} VALUES (?)", (int(time.time()),))
        con.execute(f"DROP TABLE {DONE_TABLE}")
        con.commit()
        return True, len(users), len(users)



    def locked(error) -> bool:
        """whether an sqlite error means another connection is writing (try again later)"""
        return "locked" in str(error) or "busy" in str(error)



    def recount_user(con, user: str) -> None:
        """recounts a user's plays in plays_month, PLAYS_CHUNK artists per transaction (scrobbles without artist key as one more), then marks the user as done"""
        artists = [row[0] for row in con.execute("SELECT DISTINCT artist_key FROM scrobbles WHERE lfm_name = ? AND artist_key != ''", (user,)).fetchall()]
        count   = f"SELECT ?, COALESCE(artist_key, ''), {month_sql()}, COUNT(*) FROM scrobbles WHERE lfm_name = ? AND {{}} GROUP BY 2, 3"
        units   = [("artist_key IN ({})".format(','.join('?' for _ in chunk)), chunk) for chunk in (artists[i:i+PLAYS_CHUNK] for i in range(0, len(artists), PLAYS_CHUNK))]
        units.append(("(artist_key IS NULL OR artist_key = '')", []))
        for condition, keys in units:
            con.execute("BEGIN IMMEDIATE")
            try:
                con.execute(f"DELETE FROM {PLAYS_TABLE} WHERE lfm_name = ? AND {condition.replace('artist_key IS NULL OR ', '')}", [user] + keys)
                con.execute(f"INSERT INTO {PLAYS_TABLE} (lfm_name, artist_key, month, plays) {count.format(condition)}", [user, user] + keys)
                con.execute("COMMIT")
            except Exception:
                con.rollback()
                raise
        con.execute(f"INSERT INTO {DONE_TABLE} VALUES (?)", (user,))
        con.commit()



    def start_plays(con) -> None:
        """a new plays_month (dropping anything left of an earlier one): empty table, the triggers that count every change from now on, empty list of recounted users"""
        CacheUtils.drop_plays(con)
        key = "COALESCE({0}lfm_name, ''), COALESCE({0}artist_key, ''), {1}"
        con.execute(f"CREATE TABLE {PLAYS_TABLE} (lfm_name text, artist_key text, month text, plays integer, PRIMARY KEY (lfm_name, artist_key, month)) WITHOUT ROWID")
        add = (f"INSERT INTO {PLAYS_TABLE} (lfm_name, artist_key, month, plays) VALUES ({key.format('NEW.', month_sql('NEW.'))}, 1) "
               f"ON CONFLICT (lfm_name, artist_key, month) DO UPDATE SET plays = plays + 1;")
        old = f"lfm_name = COALESCE(OLD.lfm_name, '') AND artist_key = COALESCE(OLD.artist_key, '') AND month = {month_sql('OLD.')}"
        remove = f"UPDATE {PLAYS_TABLE} SET plays = plays - 1 WHERE {old}; DELETE FROM {PLAYS_TABLE} WHERE {old} AND plays <= 0;"
        con.execute(f"CREATE TRIGGER {TRIGGERS[0]} AFTER INSERT ON scrobbles BEGIN {add} END")
        con.execute(f"CREATE TRIGGER {TRIGGERS[1]} AFTER DELETE ON scrobbles BEGIN {remove} END")
        con.execute(f"CREATE TRIGGER {TRIGGERS[2]} AFTER UPDATE OF lfm_name, artist_key, utc_time ON scrobbles BEGIN {remove} {add} END")
        con.execute(f"CREATE TABLE {DONE_TABLE} (lfm_name text)")
        con.commit()



    #########################################################################################################
    ##                                    genre tag index (in memory)                                      ##
    #########################################################################################################


    def genre_signature() -> tuple:
        """what the genre tag index depends on, cheap enough to check every minute (doesn't read the tags):
        the bot's changes of artist tags and names (utl_music.artist_tags_changed, also after merges and database loads), the newest info_artists row,
        tag bans and the genre aliases in use (not those in botsettings.db: the index is built with the ones in use)"""
        cur  = utl_m.fm_connection().cursor()
        rows = cur.execute("SELECT MAX(rowid) FROM info_artists").fetchone() # (COUNT would read the whole table)
        return (tuple(rows), INFO_CHANGES["artist tags"], tuple(map(tuple, utl_m.unwanted_tags())), CUSTOM_MAPS["current"])



    def set_genre_index(artist_tags: dict, signature) -> None:
        """builds the index from artist_key -> {source: cleaned tags} (one new object: a lookup running meanwhile keeps the old one)"""
        tags = {}
        for key, source_tags in artist_tags.items():
            for source in source_tags.values():
                for tag in source:
                    tags.setdefault(tag, set()).add(key)
        GENRE_INDEX["tags"] = (tags, {tag: utl_ge.tag_keys(tag) for tag in tags})
        GENRE_INDEX["signature"] = signature
        GENRE_INDEX["built"] = time.time()



    def clear_genre_index() -> None:
        GENRE_INDEX.update({"tags": None, "signature": None, "built": 0})



    def genre_index_due(signature) -> bool:
        """whether the index needs to be (re)built: not built, something changed or GENRE_REFRESH passed"""
        return GENRE_INDEX["tags"] is None or GENRE_INDEX["signature"] != signature or time.time() - GENRE_INDEX["built"] > GENRE_REFRESH



    def genre_index_keys(genres: list[set]):
        """keys of the artists with a tag containing each of the genres (their search_keys), None if the index isn't there (switched off or not built)"""
        index = GENRE_INDEX["tags"]
        if index is None or not CacheUtils.switched_on():
            return None
        tags, keys = index
        result = None
        for g in genres:
            matching = set()
            for tag, artists in tags.items():
                if utl_ge.tag_matches(g, keys[tag]):
                    matching |= artists
            result = matching if result is None else result & matching
        return result if result is not None else set()

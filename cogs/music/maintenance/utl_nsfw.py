import json

from cogs.music.core.utl_music import MusicUtils  as utl_m
from cogs.utils.utl_simple     import SimpleUtils as utl_s

# POSSIBLY NSFW ALBUM COVERS (-nsfwcheck): albums whose cover RateYourMusic blocks, as suggestions for mods (RYM also blocks e.g. blood, so none is marked by itself)
# the table is only created by the first -nsfwcheck, from then on the RYM matching adds the newly blocked ones
# its own table, as the matching replaces the blocked picture in info_releases once it finds a real cover

BLOCKED_COVER    = "/blocked_art/" # part of the address of RYM's picture for blocked covers
SUGGESTION_TABLE = "nsfw_suggestions"



class NsfwUtils():

    def has_table(con) -> bool:
        return con.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?", (SUGGESTION_TABLE,)).fetchone() is not None



    def is_blocked(rym_cover) -> bool:
        return BLOCKED_COVER in str(rym_cover or "")



    def build() -> None:
        """creates the table with the albums blocked in the saved RYM data (nothing if it already exists)"""
        con = utl_m.fm_connection()
        if NsfwUtils.has_table(con):
            return
        rows = con.execute("SELECT artist_key, album_key, MIN(artist_full), MIN(album_full) FROM info_releases WHERE rym_cover LIKE ? GROUP BY artist_key, album_key", (f"%{BLOCKED_COVER}%",)).fetchall()
        NsfwUtils.add(con, {(artist_key, album_key): (artist, album) for artist_key, album_key, artist, album in rows}, True)



    def add(con, albums: dict, create: bool = False) -> None:
        """adds albums, (artist key, album key) -> (artist, album), that aren't in the table yet, the most played ones first (they get the lowest numbers)"""
        known = set() if create else set(con.execute(f"SELECT artist_key, album_key FROM {SUGGESTION_TABLE}").fetchall())
        new   = [pair for pair in albums if pair not in known and all(pair) and all(albums[pair])]
        if not new and not create:
            return
        plays = NsfwUtils.plays(con, new) # (counted before the transaction: it takes a while and would block the scrobble updates)
        now   = utl_s.utcnow()
        rows  = [(*pair, *albums[pair], plays.get(pair, 0), "", now) for pair in sorted(new, key=lambda pair: (-plays.get(pair, 0), pair))]
        with con:
            con.execute("BEGIN IMMEDIATE")
            if create:
                con.execute(f"CREATE TABLE {SUGGESTION_TABLE} (number integer PRIMARY KEY, artist_key text, album_key text, artist_full text, album_full text, plays integer, dismissed_by text, utc_timestamp integer)")
            con.executemany(f"INSERT INTO {SUGGESTION_TABLE} (artist_key, album_key, artist_full, album_full, plays, dismissed_by, utc_timestamp) VALUES (?, ?, ?, ?, ?, ?, ?)", rows)



    def plays(con, pairs: list[tuple]) -> dict:
        """(artist key, album key) -> plays of all users (user by user: that way the index has everything needed)"""
        artists, result = json.dumps(sorted({artist_key for artist_key, _ in pairs})), dict.fromkeys(pairs, 0)
        for lfm_name in {lfm_name for lfm_name, _ in utl_m.lfm_accounts().values()}: # (several users can have the same account)
            for artist_key, album_key, count in con.execute("""SELECT artist_key, album_key, COUNT(*) FROM scrobbles INDEXED BY scrobbles_user_artist_time
                                                               WHERE lfm_name = ? AND artist_key IN (SELECT value FROM json_each(?)) GROUP BY artist_key, album_key""", (lfm_name, artists)):
                if (artist_key, album_key) in result:
                    result[(artist_key, album_key)] += count
        return result



    def open_suggestions() -> dict:
        """number -> (artist, album, plays, cover or '') of the albums neither marked as NSFW nor dismissed, most played first"""
        cover = lambda column: f"(SELECT {column} FROM info_releases AS i WHERE i.artist_key = s.artist_key AND i.album_key = s.album_key AND {column} != '' LIMIT 1)"
        con   = utl_m.fm_connection()
        marks = set(con.execute("SELECT artist_key, album_key FROM nsfw_releases").fetchall())
        alias = dict(con.execute("SELECT artist_alias, artist_key FROM namealias_artists").fetchall())
        album_aliases = utl_m.album_alias_dict(alias)
        rows  = con.execute(f"""SELECT artist_key, album_key, number, artist_full, album_full, plays, {cover('lfm_cover')}, {cover('spotify_cover')} FROM {SUGGESTION_TABLE} AS s
                                WHERE dismissed_by = '' ORDER BY plays DESC, number""").fetchall()

        def is_marked(artist_key: str, album_key: str, artist: str, album: str) -> bool:
            """by the saved keys or the ones of the names (the marks have these, the saved ones can be from older key rules)"""
            name_key = utl_m.compact_name(artist, "artist")
            pair     = (alias.get(name_key, name_key), utl_m.album_key(album))
            return (artist_key, album_key) in marks or (pair[0], album_aliases.get(pair, pair[1])) in marks

        return {number: (artist, album, plays, next((c for c in covers if not utl_m.is_placeholder_image(c)), ""))
                for artist_key, album_key, number, artist, album, plays, *covers in rows if not is_marked(artist_key, album_key, artist, album)}



    def merge(cur) -> None:
        """one entry per album (after alias changes): a dismissed one if there is one, else the one with the lowest number"""
        cur.execute(f"""DELETE FROM {SUGGESTION_TABLE} AS s WHERE EXISTS (SELECT 1 FROM {SUGGESTION_TABLE} AS other WHERE other.artist_key = s.artist_key AND other.album_key = s.album_key
                        AND (other.dismissed_by != '', -other.number) > (s.dismissed_by != '', -s.number))""")



    def dismiss(numbers: list[int], author: str) -> None:
        with utl_m.fm_connection() as con:
            con.executemany(f"UPDATE {SUGGESTION_TABLE} SET dismissed_by = ?, utc_timestamp = ? WHERE number = ?", [(f"by {author}", utl_s.utcnow(), number) for number in numbers])

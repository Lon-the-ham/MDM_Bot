import os
import re
import sqlite3

from cogs.music.core.utl_music       import MusicUtils          as utl_m
from cogs.music.core.utl_music_info  import MusicInfoUtils      as utl_mi, TRACK_LENGTH_COLUMNS, TRACK_LENGTH_MAX
from cogs.music.core.utl_scrobbles   import ScrobbleUtils       as utl_sc
from cogs.music.maintenance.utl_nsfw import NsfwUtils           as utl_ns
from cogs.utils.utl_trans            import TransformationUtils as utl_t

# RATEYOURMUSIC DATABASE (plan: other/plans/rym_plan.md)
# databases/music/rym.db is filled by a separate scraper, the bot only reads it; once a day (and with '-hostsetting rym match') the scrobbled albums are
# matched to its releases by name and get their genres, descriptors, ratings... copied into fm.db, the artists follow from their matched albums
# every run matches from scratch with the current aliases: the saved RYM IDs (info_releases.rym_album_id, info_artists.rym_id) are only its result

RYM_DB          = 'databases/music/rym.db'
RYM_URL         = "https://rateyourmusic.com"
NEEDED_COLUMNS  = { # (without them the table can't be used; releases and meta are required, artists and tracks optional)
    "releases": ["rym_id", "artist", "album", "release_type", "year", "genres_1", "rating", "votes", "stats_updated", "genres_source", "genres_updated"],
    "meta":     ["key", "value"],
    "artists":  ["rym_artist_id", "name"],
    "tracks":   ["rym_id", "number", "title", "seconds"],
}
RELEASE_VALUES  = ["rym_id", "rym_artist_id", "release_type", "year", "date", "genres_1", "genres_2", "descriptors", "rating", "votes", "cover", "stats_updated",
                   "genres_source", "genres_updated", "page_updated"]
# the columns a run fills, and empties if the match was wrong
RELEASE_COLUMNS = ["rym_album_id", "rym_artist_id", "rym_release_type", "rym_year", "rym_date", "rym_cover", "rym_tags_1", "rym_tags_2", "rym_descriptors", "rym_avg_score",
                   "rym_voters", "rym_tags_1_updated", "rym_tags_2_updated", "rym_descriptors_updated", "rym_rating_updated", "rym_tracks_updated"]
ARTIST_COLUMNS  = ["rym_id", "rym_tags", "rym_tags_updated", "rym_area", "rym_area_updated"]
TYPE_ORDER      = {"album": 0, "ep": 1} # several releases of one name: the album, else the EP, else the others
TYPE_NAMES      = {"ep": "EP", "dj mix": "DJ Mix"} # (the others only with a capital first letter, as in the v3 data)
MATCH_BATCH     = 1000 # rows per commit
COVER_PARTS     = re.compile(r"/i/(\w+)/(?:.*/)?(\d+)/[^/]*$") # (size, image ID)
BRACKET_PART    = re.compile(r"\[([^\]]+)\]")
MONTHS          = {name: i for i, name in enumerate(["january", "february", "march", "april", "may", "june", "july", "august", "september", "october", "november", "december"], 1)}



class RymDatabaseError(ValueError):
    """rym.db is missing, broken or has another layout"""



class RymUtils():

    #########################################################################################################
    ##                                          database                                                   ##
    #########################################################################################################


    def has_database() -> bool:
        return os.path.isfile(RYM_DB)



    def table_columns(con, table: str) -> list[str]:
        """columns of a table of rym.db, empty if it's missing or can't be used"""
        columns = [row[1] for row in con.execute(f"PRAGMA table_info({table})").fetchall()]
        return columns if set(NEEDED_COLUMNS[table]) <= set(columns) else []



    def select(con, table: str, columns: list[str]) -> str:
        """SELECT of the columns, missing optional ones as NULL"""
        existing = RymUtils.table_columns(con, table)
        return f"SELECT {', '.join(column if column in existing else f'NULL AS {column}' for column in columns)} FROM {table}"



    def connection():
        """read-only connection to rym.db, RymDatabaseError if it's missing, broken or has another layout"""
        if not RymUtils.has_database():
            raise RymDatabaseError(f"there is no {RYM_DB}")
        con = sqlite3.connect(f"file:{RYM_DB}?mode=ro", uri=True, timeout=30)
        try:
            missing = [table for table in ["releases", "meta"] if not RymUtils.table_columns(con, table)]
            if missing:
                raise RymDatabaseError(f"{RYM_DB} has another layout than expected (table {' and '.join(missing)})")
            if con.execute("SELECT value FROM meta WHERE key = 'last_update'").fetchone() is None:
                raise RymDatabaseError(f"{RYM_DB} has no last_update in its table meta")
        except sqlite3.Error as e:
            con.close()
            raise RymDatabaseError(f"{RYM_DB} can't be read: {e}")
        except RymDatabaseError:
            con.close()
            raise
        return con



    def number(value, low: float = 0, high: float = 10**15, kind=int):
        """a value of rym.db as number, 0 if it's none or out of range (one unusable value doesn't stop a run)"""
        try:
            value = kind(float(value))
        except (TypeError, ValueError, OverflowError):
            return 0
        return value if low <= value <= high else 0



    def full_url(url) -> str:
        """link of a RYM page or image: '//e.snmc.io/...' and '/release/...' completed"""
        url = str(url or "").strip()
        return f"https:{url}" if url.startswith("//") else (RYM_URL + url if url.startswith("/") else url)



    def type_name(release_type) -> str:
        """'ep' of rym.db -> 'EP'"""
        release_type = str(release_type or "").strip().lower()
        return TYPE_NAMES.get(release_type, release_type.capitalize())



    #########################################################################################################
    ##                                           matching                                                  ##
    #########################################################################################################


    def name_keys(name: str, kind: str) -> set:
        """keys (without aliases) of a RYM name, kind 'artist' or 'album': of a name in another script also the key of its transliteration ('暴君 [Boukun]')"""
        name  = str(name or "")
        other = utl_t.has_other_script(BRACKET_PART.sub("", name))
        names = [name] + (BRACKET_PART.findall(name) if other else [])
        return {key for key in (utl_m.compact_name(n, kind) for n in names) if key}



    def id_list(text) -> list[int]:
        return [number for number in map(RymUtils.number, str(text or "").split(",")) if number]



    def artist_names(con) -> dict:
        """RYM artist ID -> keys (without aliases) of its names: its own and the credit texts of releases by only this artist
        ('Bobby McFerrin & Chick Corea' is no name of one of them)"""
        names = {}
        if RymUtils.table_columns(con, "artists"):
            for artist_id, name in con.execute("SELECT rym_artist_id, name FROM artists"):
                if RymUtils.number(artist_id):
                    names.setdefault(RymUtils.number(artist_id), set()).add(name)
        for ids, artist in con.execute(RymUtils.select(con, "releases", ["artist_ids", "artist"])):
            ids = RymUtils.id_list(ids)
            if len(ids) == 1:
                names.setdefault(ids[0], set()).add(artist)
        keys = {artist_id: set().union(*(RymUtils.name_keys(name, "artist") for name in found)) for artist_id, found in names.items()}
        return {artist_id: found for artist_id, found in keys.items() if found}



    def match(con, aliases: dict, pairs: set, saved_albums: set, saved_artists: set, old_votes: dict, album_aliases: dict = {}) -> dict:
        """matches the scrobbled (artist key, album key) pairs to the releases of rym.db, returns
        'albums' (pair -> RYM ID), 'artists' (artist key -> RYM ID), 'left_out' (number of pairs with several equally good releases, or one with less than half the ratings
        fm.db already has: another release of that name; old_votes: pair -> ratings of the albums without saved ID) and the saved IDs that contradict the data:
        'wrong_albums' (of saved_albums: (pair, ID)), 'wrong_artists' (of saved_artists: (artist key, ID)); missing data is no contradiction"""
        own_keys    = RymUtils.artist_names(con)
        artist_keys = {artist_id: {aliases.get(key, key) for key in keys} for artist_id, keys in own_keys.items()}
        owners      = {} # artist key without aliases -> number of RYM artists of that name
        for keys in own_keys.values():
            for key in keys:
                owners[key] = owners.get(key, 0) + 1

        # releases by the pairs they can be scrobbled as: under their credit text and each credited artist
        wanted         = pairs | {pair for pair, _ in saved_albums}
        wanted_artists = {artist_key for artist_key, _ in wanted}
        saved_ids      = {rym_id for _, rym_id in saved_albums}
        found, credited, ratings, credit_keys = {}, {}, {}, {} # pair -> {RYM ID: rank of its type}, RYM ID -> artist IDs and votes, credit text -> keys (many releases share it)
        for rym_id, artist, album, ids, release_type, votes in con.execute(RymUtils.select(con, "releases", ["rym_id", "artist", "album", "artist_ids", "release_type", "votes"])):
            rym_id, ids = RymUtils.number(rym_id), RymUtils.id_list(ids)
            if not rym_id:
                continue
            if artist not in credit_keys:
                credit_keys[artist] = {aliases.get(key, key) for key in RymUtils.name_keys(artist, "artist")}
            keys = credit_keys[artist].union(*(artist_keys.get(artist_id, set()) for artist_id in ids)) & wanted_artists
            hits = {(artist_key, album_aliases.get((artist_key, album_key), album_key)) for album_key in (RymUtils.name_keys(album, "album") if keys else []) for artist_key in keys} & wanted
            for pair in hits:
                found.setdefault(pair, {})[rym_id] = TYPE_ORDER.get(str(release_type or "").lower(), len(TYPE_ORDER))
            if hits or rym_id in saved_ids:
                credited[rym_id], ratings[rym_id] = ids, RymUtils.number(votes)

        albums, left_out = {}, 0
        for pair in pairs & found.keys():
            best = min(found[pair].values())
            ids  = [rym_id for rym_id, rank in found[pair].items() if rank == best]
            if len(ids) > 1 or ratings[ids[0]] * 2 < old_votes.get(pair, 0):
                left_out += 1
            elif not (pair[0] == pair[1] and owners.get(pair[0], 0) > 1): # (self-titled, and several artists of that name: could be the album of any of them)
                albums[pair] = ids[0]

        # artists: only through their matched albums
        candidates = {}
        for (artist_key, _), rym_id in albums.items():
            candidates.setdefault(artist_key, set()).update(artist_id for artist_id in credited[rym_id] if artist_key in artist_keys.get(artist_id, set()))
        artists = {}
        for artist_key, ids in candidates.items():
            if len(ids) > 1: # (joined by an alias: the one whose own name it is)
                ids = {artist_id for artist_id in ids if artist_key in own_keys[artist_id]}
            if len(ids) == 1:
                artists[artist_key] = next(iter(ids))

        wrong_albums  = {(pair, rym_id) for pair, rym_id in saved_albums if pair not in albums and credited.get(rym_id) and rym_id not in found.get(pair, {})
                         and all(artist_id in artist_keys for artist_id in credited[rym_id])}
        wrong_artists = {(key, artist_id) for key, artist_id in saved_artists if key not in artists
                         and (len(candidates.get(key, [])) > 1 or (artist_id in artist_keys and key not in artist_keys[artist_id]))}
        return {"albums": albums, "artists": artists, "left_out": left_out, "wrong_albums": wrong_albums, "wrong_artists": wrong_artists}



    #########################################################################################################
    ##                                     values for fm.db                                                ##
    #########################################################################################################


    def tags(text) -> list[str]:
        return [tag.strip() for tag in str(text or "").split(";") if tag.strip()]



    def tag_list(text) -> str:
        """'Black Metal; Folk Metal' of rym.db in the bot's tag format 'Black Metal;Folk Metal'"""
        return ';'.join(RymUtils.tags(text))



    def date_number(text):
        """YYYYMMDD of a RYM date like '17 November 1995', None if the day or month is missing"""
        words = str(text or "").replace(",", " ").split()
        year  = next((int(word) for word in words if word.isdecimal() and len(word) == 4), None)
        month = next((MONTHS[word.lower()] for word in words if word.lower() in MONTHS), None)
        day   = next((int(word) for word in words if word.isdecimal() and len(word) <= 2), None)
        return year * 10000 + month * 100 + day if year and month and day else None



    def release_values(release: dict) -> dict:
        """info_releases columns of a release of rym.db (RELEASE_VALUES), only the ones with a value; the genres always together"""
        values       = {"rym_album_id": release["rym_id"], "rym_artist_id": RymUtils.number(release["rym_artist_id"]), "rym_year": RymUtils.number(release["year"], high=9999), "rym_date": RymUtils.date_number(release["date"])}
        genres_updated = RymUtils.number(release["genres_updated"])
        values["rym_release_type"] = RymUtils.type_name(release["release_type"])
        if not utl_m.is_rym_placeholder(release["cover"]):
            values["rym_cover"] = RymUtils.full_url(release["cover"])
        if RymUtils.tag_list(release["descriptors"]):
            values.update({"rym_descriptors": RymUtils.tag_list(release["descriptors"]), "rym_descriptors_updated": genres_updated})
        rating, votes = RymUtils.number(release["rating"], 0.5, 5, float), RymUtils.number(release["votes"])
        if rating and votes:
            values.update({"rym_avg_score": f"{rating:.2f}", "rym_voters": votes, "rym_rating_updated": RymUtils.number(release["stats_updated"])})
        values = {column: value for column, value in values.items() if value}
        if RymUtils.tag_list(release["genres_1"]): # (without secondary genres it has none: replaces older ones)
            values.update({"rym_tags_1": RymUtils.tag_list(release["genres_1"]), "rym_tags_2": RymUtils.tag_list(release["genres_2"]),
                           "rym_tags_1_updated": genres_updated, "rym_tags_2_updated": genres_updated})
        return values



    def same_cover_larger(old: str, new: str) -> bool:
        """whether two RYM covers are the same image and the old one is at least as large ('.../i/600/w/<hash>/10221062/<name>.jpg')"""
        old, new = COVER_PARTS.search(old or ""), COVER_PARTS.search(new or "")
        size     = lambda found: int(found.group(1)) if found.group(1).isdecimal() else 9999 # ('fullsize')
        return bool(old and new) and old.group(2) == new.group(2) and size(old) >= size(new)



    def differences(saved: dict, new: dict) -> dict:
        """the columns of new with another value than saved (None, '' and 0 are the same)"""
        return {column: value or None for column, value in new.items() if (value or None) != (saved[column] or None)}



    def release_changes(saved: dict, release: dict, wrong: bool) -> dict:
        """columns to change in an info_releases row (saved: its RELEASE_COLUMNS), release: the matched one of rym.db or None,
        wrong: the saved values belong to another release (emptied first)
        rym.db wins, except: empty values replace nothing, a chart's descriptors (at most 8) no longer list, a cover no larger size of the same image"""
        new = dict.fromkeys(saved) if wrong else dict(saved)
        if release:
            values = RymUtils.release_values(release)
            if release["genres_source"] == "chart" and len(RymUtils.tags(values.get("rym_descriptors"))) < len(RymUtils.tags(new["rym_descriptors"])):
                values.pop("rym_descriptors", None)
                values.pop("rym_descriptors_updated", None)
            if RymUtils.same_cover_larger(new["rym_cover"], values.get("rym_cover")):
                values.pop("rym_cover")
            new.update(values)
            if new["rym_date"] and "rym_year" in values and "rym_date" not in values and new["rym_date"] // 10000 != new["rym_year"]: # (an older date of another year)
                new["rym_date"] = None
        return RymUtils.differences(saved, new)



    def artist_changes(saved: dict, artist: dict, wrong: bool) -> dict:
        """likewise for an info_artists row (saved: its ARTIST_COLUMNS), artist: {'rym_id'} and, if rym.db has its page, genres, country and updated"""
        new = dict.fromkeys(saved) if wrong else dict(saved)
        if artist:
            new["rym_id"] = artist["rym_id"]
            for column, value in [("rym_tags", RymUtils.tag_list(artist.get("genres"))), ("rym_area", str(artist.get("country") or "").strip())]:
                if value:
                    new.update({column: value, f"{column}_updated": RymUtils.number(artist["updated"])})
        return RymUtils.differences(saved, new)



    #########################################################################################################
    ##                                       writing into fm.db                                            ##
    #########################################################################################################


    def rows_by_id(con, table: str, id_column: str, columns: list[str], ids) -> dict:
        """ID -> {column: value} of the rows of a rym.db table with these IDs"""
        result, query = {}, RymUtils.select(con, table, columns)
        for placeholders, chunk in utl_m.name_chunks(sorted(ids)):
            for row in con.execute(f"{query} WHERE {id_column} IN ({placeholders})", chunk):
                row = dict(zip(columns, row))
                result[int(row[id_column])] = row
        return result



    def update_row(curFm, table: str, rowid: int, changes: dict) -> None:
        curFm.execute(f"UPDATE {table} SET {', '.join(f'{column} = ?' for column in changes)} WHERE rowid = ?", list(changes.values()) + [rowid])



    def add_missing_rows(conFm, pairs) -> None:
        """creates the info_releases rows of matched albums that have none, with a scrobbled spelling of their names"""
        curFm    = conFm.cursor()
        existing = {(str(a), str(b)) for a, b in curFm.execute("SELECT DISTINCT artist_key, album_key FROM info_releases")}
        for i, (artist_key, album_key) in enumerate(sorted(pair for pair in pairs if pair not in existing), 1):
            curFm.execute("""INSERT INTO info_releases (artist_key, ambiguity_id, album_key, album_extra, artist_full, album_full)
                             SELECT artist_key, 0, album_key, '', artist_full, album_full FROM scrobbles WHERE artist_key = ? AND +album_key = ? LIMIT 1""", (artist_key, album_key)) # (+: searches the artist's scrobbles, not all albums of that name)
            if i % MATCH_BATCH == 0:
                conFm.commit()
        conFm.commit()



    def save_tracks(curFm, con, rym_id: int, pair: tuple, names: tuple) -> None:
        """the track lengths of a release, of a title that is on it twice the first one; without any usable length nothing (else the album would count as looked up)"""
        tracks = {}
        for title, seconds in con.execute("SELECT title, seconds FROM tracks WHERE rym_id = ? ORDER BY number", (rym_id,)):
            seconds = RymUtils.number(seconds, high=TRACK_LENGTH_MAX)
            if seconds:
                tracks.setdefault(utl_m.track_key(title or ""), (title, seconds))
        if tracks:
            utl_mi.write_track_lengths(curFm, pair, names, list(tracks.values()), "rym")



    def empty_tracks(curFm, pair: tuple) -> None:
        """empties the RYM track lengths of an album; without other lengths also its marker row, so its track list is looked up again"""
        curFm.execute("UPDATE info_tracks SET rym_duration_sec = NULL WHERE artist_key = ? AND album_key = ? AND rym_duration_sec IS NOT NULL", pair)
        if curFm.rowcount > 0:
            lengths = " OR ".join(f"{column} > 0" for column, _ in TRACK_LENGTH_COLUMNS.values())
            curFm.execute(f"""DELETE FROM info_tracks WHERE artist_key = ? AND album_key = ? AND track_key = ''
                              AND NOT EXISTS (SELECT 1 FROM info_tracks WHERE artist_key = ? AND album_key = ? AND ({lengths}))""", pair + pair)



    def save_releases(conFm, con, matched: dict, counts: dict) -> dict:
        """writes the values of the matched albums (all editions) and empties the wrong ones, returns the albums whose cover RYM blocks: keys -> (artist, album)"""
        curFm, last, done, blocked = conFm.cursor(), 0, set(), {}
        has_tracks = bool(RymUtils.table_columns(con, "tracks"))
        query      = f"SELECT rowid, artist_key, album_key, artist_full, album_full, {', '.join(RELEASE_COLUMNS)} FROM info_releases WHERE rowid > ? ORDER BY rowid LIMIT ?"
        while True:
            rows = curFm.execute(query, (last, MATCH_BATCH)).fetchall()
            if not rows:
                return blocked
            last     = rows[-1][0]
            releases = RymUtils.rows_by_id(con, "releases", "rym_id", RELEASE_VALUES, {matched["albums"][row[1:3]] for row in rows if row[1:3] in matched["albums"]})
            for row in rows:
                pair, saved = row[1:3], dict(zip(RELEASE_COLUMNS, row[5:]))
                release, old_id = releases.get(matched["albums"].get(pair)), saved["rym_album_id"]
                wrong   = bool(old_id) and ((pair, old_id) in matched["wrong_albums"] if release is None else release["rym_id"] != old_id)
                changes = RymUtils.release_changes(saved, release, wrong)
                page    = RymUtils.number(release["page_updated"]) if release and has_tracks else 0
                known   = saved["rym_tracks_updated"] or 0 if release and release["rym_id"] == old_id else 0
                if page > known: # (tracks only of pages scraped since the last time)
                    changes["rym_tracks_updated"] = page
                if changes:
                    RymUtils.update_row(curFm, "info_releases", row[0], changes)
                    counts["album_rows"] += 1
                if pair in done: # (another edition)
                    continue
                if wrong:
                    counts["emptied"] += 1
                    RymUtils.empty_tracks(curFm, pair)
                if release and not old_id:
                    counts["new"] += 1
                if page > known:
                    RymUtils.save_tracks(curFm, con, release["rym_id"], pair, (row[3] or "", row[4] or ""))
                if release and utl_ns.is_blocked(release["cover"]):
                    blocked[pair] = (row[3], row[4])
                if release or wrong:
                    done.add(pair)
            conFm.commit()



    def save_artists(conFm, con, matched: dict, counts: dict) -> bool:
        """likewise for the artists, returns whether genres changed; one without info_artists row waits until the music info lookup has made it"""
        curFm, genres = conFm.cursor(), False
        pages = RymUtils.rows_by_id(con, "artists", "rym_artist_id", ["rym_artist_id", "genres", "country", "updated"], set(matched["artists"].values())) if RymUtils.table_columns(con, "artists") else {}
        for row in curFm.execute(f"SELECT rowid, artist_key, {', '.join(ARTIST_COLUMNS)} FROM info_artists").fetchall():
            saved   = dict(zip(ARTIST_COLUMNS, row[2:]))
            new_id  = matched["artists"].get(row[1])
            wrong   = bool(saved["rym_id"]) and ((row[1], saved["rym_id"]) in matched["wrong_artists"] if new_id is None else new_id != saved["rym_id"])
            changes = RymUtils.artist_changes(saved, {"rym_id": new_id, **pages.get(new_id, {})} if new_id else None, wrong)
            if changes:
                RymUtils.update_row(curFm, "info_artists", row[0], changes)
                counts["artist_rows"] += 1
                counts["emptied"]     += wrong
                genres = genres or "rym_tags" in changes
        conFm.commit()
        return genres



    def match_and_save() -> dict:
        """one run, see run_matching"""
        con, conFm = RymUtils.connection(), utl_m.fm_connection()
        try:
            con.execute("BEGIN") # (the same state of rym.db for the whole run, the scraper can go on writing)
            pairs         = {(str(a), str(b)) for a, b in conFm.execute("SELECT DISTINCT artist_key, album_key FROM scrobbles INDEXED BY scrobbles_user_artist_time") if a and b}
            saved_albums  = {((str(a), str(b)), i) for a, b, i in conFm.execute("SELECT artist_key, album_key, rym_album_id FROM info_releases WHERE rym_album_id IS NOT NULL")}
            saved_artists = {(str(a), i) for a, i in conFm.execute("SELECT artist_key, rym_id FROM info_artists WHERE rym_id IS NOT NULL")}
            old_votes     = {(str(a), str(b)): RymUtils.number(votes) for a, b, votes in conFm.execute("SELECT artist_key, album_key, MAX(rym_voters) FROM info_releases WHERE rym_voters > 0 AND rym_album_id IS NULL GROUP BY artist_key, album_key")}
            aliases       = utl_sc.artist_alias_dict()
            matched       = RymUtils.match(con, aliases, pairs, saved_albums, saved_artists, old_votes, utl_m.album_alias_dict(aliases))
            counts        = {"albums": len(matched["albums"]), "artists": len(matched["artists"]), "left_out": matched["left_out"], "new": 0, "album_rows": 0, "artist_rows": 0, "emptied": 0}
            RymUtils.add_missing_rows(conFm, matched["albums"])
            blocked = RymUtils.save_releases(conFm, con, matched, counts)
            if blocked and utl_ns.has_table(conFm): # (only once -nsfwcheck was used)
                utl_ns.add(conFm, blocked)
            if RymUtils.save_artists(conFm, con, matched, counts): # (the genre index only has the artists' tags)
                utl_m.artist_tags_changed()
            return counts
        finally:
            con.close()
            conFm.close()



    def counts_text(counts: dict) -> str:
        return (f"{counts['albums']:,} albums ({counts['new']:,} new) and {counts['artists']:,} artists matched, {counts['left_out']:,} albums without a clear release left out; "
                f"changed {counts['album_rows']:,} album rows and {counts['artist_rows']:,} artists, {counts['emptied']:,} wrong matches emptied")

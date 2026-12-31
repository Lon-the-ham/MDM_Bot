from cogs.music.core.utl_music import TITLE_SIMILARITY
from cogs.music.core.utl_music import MusicUtils          as utl_m
from cogs.utils.utl_simple     import SimpleUtils         as utl_s
from cogs.utils.utl_trans      import TransformationUtils as utl_t

# ARTISTS AND ALBUMS IN OTHER SCRIPTS WITHOUT ALIAS (-aliasqueue): scrobbled names that aren't only in Latin letters, mods decide whether they are an alias of another name
# albums only if the artist has another scrobbled album in Latin letters that is likely the same one (most have one name only, there is nothing to count together)
# the lists are made anew every time, table alias_queue of fm.db only keeps what has to stay: the number of an entry (album_key '' for artists), the name suggested last and who dismissed it

MIN_LISTENERS = 2
MIN_PLAYS     = 10
SHARED_ALBUMS = 2 # albums a suggested name has in common with the artist (one is often a coincidence or a compilation)
ALBUM_ARTISTS = 3 # albums with more artists of that name say nothing ('Greatest Hits')
ALBUM_TRACKS  = 4 # from this number of tracks on, albums with the same number and one track in common are likely the same



class AliasQueueUtils():

    def decided(con, albums: bool) -> set:
        """(artist key, album key or '') of the artists or albums that are alias or official name of one"""
        if albums:
            return {(artist, key) for artist, *pair in con.execute("SELECT artist_key, album_alias, album_key FROM namealias_releases") for key in pair}
        return {(key, "") for pair in con.execute("SELECT artist_alias, artist_key FROM namealias_artists") for key in pair}



    def saved(con, albums: bool) -> dict:
        """(artist key, album key or '') -> (number, suggested name, whether it's dismissed) of the saved artists or albums
        with the current letter rules, albums also with the current artist aliases; if entries became the same: a dismissed one first, then the lowest number"""
        aliases = dict(con.execute("SELECT artist_alias, artist_key FROM namealias_artists").fetchall()) if albums else {}
        plain   = utl_t.diacritic_uppercase_translation
        entries = {}
        for number, artist, album, suggestion, dismissed_by in con.execute("SELECT number, artist_key, album_key, suggestion, dismissed_by FROM alias_queue WHERE (album_key != '') = ? ORDER BY dismissed_by = '', number", (albums,)):
            artist = plain(artist)
            entries.setdefault((aliases.get(artist, artist), plain(album)), (number, suggestion, dismissed_by != ""))
        return entries



    def artist_entries(con, saved: dict) -> dict:
        """(artist key, '') -> (artist, '', listeners, plays, suggested name or '') of the artists in other scripts that are neither alias nor official name of one"""
        keys  = {(key, "") for (key,) in con.execute("SELECT artist_key FROM info_artists WHERE artist_key GLOB '*[^ -~]*'")} | saved.keys() # (a removed alias has no info at first)
        found = {}
        for key, _ in keys - AliasQueueUtils.decided(con, False):
            if not utl_t.has_other_script(key):
                continue
            listeners, plays = con.execute("SELECT COUNT(DISTINCT lfm_name), COUNT(*) FROM scrobbles WHERE artist_key = ?", (key,)).fetchone()
            if listeners >= MIN_LISTENERS and plays >= MIN_PLAYS:
                name       = con.execute("SELECT artist_full FROM scrobbles WHERE artist_key = ? LIMIT 1", (key,)).fetchone()[0]
                found[key] = (name or key, "", listeners, plays)
        suggestions = AliasQueueUtils.suggestions(con, found.keys())
        return {(key, ""): (*entry, suggestions.get(key) or saved.get((key, ""), (0, ""))[1]) for key, entry in found.items()} # (after a removed alias there may be no info to compare)



    def suggestions(con, artist_keys) -> dict:
        """artist key -> name in Latin letters of the artist with the most albums of the same names, for those that have one"""
        albums, shared = {}, {}
        for artist_key, album_key in con.execute("SELECT DISTINCT artist_key, album_key FROM info_releases WHERE album_key != ''"):
            albums.setdefault(album_key, set()).add(artist_key)
        for artists in albums.values():
            if len(artists) > ALBUM_ARTISTS:
                continue
            for key in artists & artist_keys:
                for other in artists:
                    if other not in key and not utl_t.has_other_script(other): # (part of the name: a collaboration, 'DAOKO' and 'DAOKO × 米津玄師')
                        found        = shared.setdefault(key, {})
                        found[other] = found.get(other, 0) + 1

        result = {}
        for key, found in shared.items():
            other = max(found, key=lambda name: (found[name], name))
            if found[other] >= SHARED_ALBUMS:
                row         = con.execute("SELECT artist_full FROM info_artists WHERE artist_key = ? LIMIT 1", (other,)).fetchone()
                result[key] = row[0] if row and row[0] and utl_m.compact_name(row[0], "artist") == other else other
        return result



    def same_album(con, artist_key: str, album_key: str, names: dict, tracks: dict) -> str:
        """key of the artist's scrobbled album in Latin letters that is most likely the same one: similar title or common tracks, '' if there is none
        names: album key -> full name, tracks: album key -> track keys (both of this artist)"""
        own, likely = tracks.get(album_key, set()), []
        for other, name in names.items():
            if utl_t.has_other_script(other):
                continue
            similarity = utl_m.title_similarity(name, album_key)
            others     = tracks.get(other, set())
            shared     = len(own & others)
            most       = max(len(own), len(others))
            if similarity >= TITLE_SIMILARITY:
                likely.append((1 + similarity, other))
            elif shared and (2 * shared >= most or len(own) == len(others) >= ALBUM_TRACKS): # (the other tracks can be in the other script, too)
                likely.append((shared / most, other))
        scrobbled = (other for _, other in sorted(likely, reverse=True) if con.execute("SELECT 1 FROM scrobbles WHERE artist_key = ? AND album_key = ? LIMIT 1", (artist_key, other)).fetchone())
        return next(scrobbled, "")



    def album_entries(con, saved: dict) -> dict:
        """(artist key, album key) -> (artist, album, listeners, plays, suggested name) of the albums in other scripts that are neither alias nor official name of one"""
        decided = AliasQueueUtils.decided(con, True)
        albums  = {}
        for artist_key, album_key, name in con.execute("""SELECT artist_key, album_key, MAX(album_full) FROM info_releases WHERE album_key != ''
                                                          AND artist_key IN (SELECT artist_key FROM info_releases WHERE album_key GLOB '*[^ -~]*') GROUP BY artist_key, album_key"""):
            albums.setdefault(artist_key, {})[album_key] = name or album_key
        for artist_key, album_key in saved: # (a removed alias has no info at first)
            albums.setdefault(artist_key, {}).setdefault(album_key, album_key)

        found = {}
        for artist_key, names in albums.items():
            keys = [key for key in names if utl_t.has_other_script(key) and (artist_key, key) not in decided]
            if not keys or (len(names) == 1 and (artist_key, keys[0]) not in saved):
                continue
            tracks = {}
            for album_key, track_key in con.execute("SELECT DISTINCT album_key, track_key FROM info_tracks WHERE artist_key = ? AND track_key != ''", (artist_key,)):
                tracks.setdefault(album_key, set()).add(track_key)
            for key in keys:
                other = AliasQueueUtils.same_album(con, artist_key, key, names, tracks)
                name  = names[other] if other and utl_m.album_key(names[other]) == other else other or saved.get((artist_key, key), (0, ""))[1] # (after a removed alias there may be no info to compare)
                if not name:
                    continue
                listeners, plays = con.execute("SELECT COUNT(DISTINCT lfm_name), COUNT(*) FROM scrobbles WHERE artist_key = ? AND album_key = ?", (artist_key, key)).fetchone()
                if listeners >= MIN_LISTENERS and plays >= MIN_PLAYS:
                    artist, album = con.execute("SELECT artist_full, album_full FROM scrobbles WHERE artist_key = ? AND album_key = ? LIMIT 1", (artist_key, key)).fetchone()
                    found[(artist_key, key)] = (artist or artist_key, album or key, listeners, plays, name)
        return found



    def open_entries(albums: bool = False) -> list[tuple]:
        """(number, artist, album or '', listeners, plays, suggested name or '') of the artists or albums no one has decided on yet, most listeners first; new ones get their number here"""
        con     = utl_m.fm_connection()
        saved   = AliasQueueUtils.saved(con, albums)
        found   = AliasQueueUtils.album_entries(con, saved) if albums else AliasQueueUtils.artist_entries(con, saved)
        new     = [(*key, entry[-1], utl_s.utcnow()) for key, entry in sorted(found.items(), key=lambda item: (-item[1][2], -item[1][3], item[0])) if key not in saved]
        changed = [(entry[-1], saved[key][0]) for key, entry in found.items() if key in saved and saved[key][1] != entry[-1]]
        if new or changed: # (after the slow part and only if needed: writing has to wait for scrobble updates and blocks them)
            with con:
                con.executemany("INSERT OR IGNORE INTO alias_queue (artist_key, album_key, suggestion, dismissed_by, utc_timestamp) VALUES (?, ?, ?, '', ?)", new)
                con.executemany("UPDATE alias_queue SET suggestion = ? WHERE number = ?", changed)
            saved = AliasQueueUtils.saved(con, albums)
        entries = [(saved[key][0], *entry) for key, entry in found.items() if key in saved and not saved[key][2]] # (not in saved: the info still has a key from before an alias or letter rule that is just being applied)
        return sorted(entries, key=lambda entry: (-entry[3], -entry[4], entry[1:3]))



    def entry(number: int) -> tuple:
        """(artist key, album key or '', name suggested last or '') of a number, None if there is none"""
        con = utl_m.fm_connection()
        return next(((*key, suggestion) for albums in [False, True] for key, (n, suggestion, _) in AliasQueueUtils.saved(con, albums).items() if n == number), None)



    def dismiss(numbers: list[int], author: str) -> list[str]:
        """takes artists and albums off the lists for good, returns the keys of those that were on it"""
        con, on_list = utl_m.fm_connection(), {}
        for albums in [False, True]:
            decided = AliasQueueUtils.decided(con, albums)
            on_list.update({number: key for key, (number, _, dismissed) in AliasQueueUtils.saved(con, albums).items() if not dismissed and key not in decided})
        chosen = [number for number in dict.fromkeys(numbers) if number in on_list]
        with con:
            con.executemany("UPDATE alias_queue SET dismissed_by = ?, utc_timestamp = ? WHERE number = ?", [(f"by {author}", utl_s.utcnow(), number) for number in chosen])
        return [" - ".join(filter(None, on_list[number])) for number in chosen]

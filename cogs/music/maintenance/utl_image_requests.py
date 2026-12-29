from cogs.music.core.utl_music import MusicUtils  as utl_m
from cogs.utils.utl_simple     import SimpleUtils as utl_s

# IMAGE REQUESTS (-requestimage, -imagequeue): images users suggest for artists and albums, mods decide about them
# image_requests: one row per artist/album and link (album_key '' for artist images), denied ones stay (denied_by) so they can't be requested again
# image_request_users: who requested it, image_request_blocks: who can't request images (all in fm.db, next to the custom images)

OPEN_LIMIT = 10 # open requests per user



class ImageRequestUtils():

    #########################################################################################################
    ##                                              users                                                  ##
    #########################################################################################################


    def blocked_users() -> list[tuple]:
        """(user_id, username), the last blocked first"""
        return utl_m.fm_connection().execute("SELECT user_id, username FROM image_request_blocks ORDER BY utc_timestamp DESC, user_id").fetchall()



    def block_user(user_id: int, username: str, author: str) -> bool:
        """False if the user already is blocked"""
        with utl_m.fm_connection() as con:
            return con.execute("INSERT OR IGNORE INTO image_request_blocks VALUES (?,?,?,?)", (user_id, username, f"by {author}", utl_s.utcnow())).rowcount > 0



    def unblock_user(user_id: int) -> bool:
        """False if the user isn't blocked"""
        with utl_m.fm_connection() as con:
            return con.execute("DELETE FROM image_request_blocks WHERE user_id = ?", (user_id,)).rowcount > 0



    def refusal(con, keys: tuple[str, str], url: str, user_id: int) -> tuple[str, int]:
        """why the user can't request the image: 'blocked', 'custom' (already set), 'denied', 'known' (they already did) or 'limit', '' if they can, and the number of the request (0 if there is none)"""
        if con.execute("SELECT 1 FROM image_request_blocks WHERE user_id = ?", (user_id,)).fetchone():
            return "blocked", 0
        if con.execute("SELECT 1 FROM custom_images WHERE artist_key = ? AND album_key = ? AND image_url = ?", (*keys, url)).fetchone():
            return "custom", 0
        number, denied_by = con.execute("SELECT request_id, denied_by FROM image_requests WHERE artist_key = ? AND album_key = ? AND image_url = ?", (*keys, url)).fetchone() or (0, "")
        if denied_by:
            return "denied", number
        if number and con.execute("SELECT 1 FROM image_request_users WHERE request_id = ? AND user_id = ?", (number, user_id)).fetchone():
            return "known", number
        if con.execute("SELECT COUNT(*) FROM image_request_users JOIN image_requests USING (request_id) WHERE user_id = ? AND denied_by = ''", (user_id,)).fetchone()[0] >= OPEN_LIMIT:
            return "limit", 0
        return "", number



    def check_request(artist: str, album: str, url: str, user_id: int) -> tuple[str, int]:
        """see refusal, before the image is opened"""
        return ImageRequestUtils.refusal(utl_m.fm_connection(), (utl_m.artist_key(artist), utl_m.album_key(album)), url, user_id)



    def add_request(artist: str, album: str, url: str, user_id: int, username: str) -> tuple[str, int]:
        """requests the image, returns the result ('added', 'joined' if someone else already requested it, or a refusal) and the number of the request"""
        keys, now = (utl_m.artist_key(artist), utl_m.album_key(album)), utl_s.utcnow()
        with utl_m.fm_connection() as con:
            con.execute("BEGIN IMMEDIATE") # (checks and saving in one go: two requests at the same time would else create a duplicate)
            refused, number = ImageRequestUtils.refusal(con, keys, url, user_id)
            if refused:
                return refused, number
            result = "joined" if number else "added"
            if not number:
                number = con.execute("INSERT INTO image_requests (artist_key, album_key, image_url, artist_full, album_full, denied_by, utc_timestamp, queue_timestamp) VALUES (?,?,?,?,?,'',?,?)",
                                     (*keys, url, artist, album, now, now)).lastrowid
            con.execute("INSERT INTO image_request_users VALUES (?,?,?,?)", (number, user_id, username, now))
            return result, number



    def own_images(user_id: int) -> dict:
        """(artist key, album key or '') -> link of the user's open requests, the one they requested last"""
        rows = utl_m.fm_connection().execute("""SELECT artist_key, album_key, image_url FROM image_request_users AS u JOIN image_requests AS r USING (request_id)
                                                WHERE user_id = ? AND denied_by = '' ORDER BY u.utc_timestamp, request_id""", (user_id,)).fetchall()
        return {(artist_key, album_key): url for artist_key, album_key, url in rows}



    def own_image(own: dict, artist: str, album: str = "") -> str:
        """link of the artist or album in own_images, '' if none"""
        return own.get((utl_m.artist_key(artist), utl_m.album_key(album)), "") if own else ""



    #########################################################################################################
    ##                                              queue                                                  ##
    #########################################################################################################


    def open_requests(denied: list[int] = ()) -> dict:
        """number -> {keys, artist, album ('' for artist images), url, added, postponed, denied ('' or 'by <mod>'), users: [(user_id, username)], others: numbers of the open requests for the same artist/album,
        custom: current custom image or ''}, in the order of the queue (denied: numbers of requests that are included even if they were denied)"""
        con, users, same = utl_m.fm_connection(), {}, {}
        rows = con.execute(f"""SELECT request_id, artist_key, album_key, denied_by, image_url, artist_full, album_full, utc_timestamp, queue_timestamp,
                                      (SELECT image_url FROM custom_images AS c WHERE c.artist_key = r.artist_key AND c.album_key = r.album_key)
                               FROM image_requests AS r WHERE denied_by = '' OR request_id IN ({','.join(str(int(n)) for n in denied)}) ORDER BY queue_timestamp, request_id""").fetchall()
        for number, user_id, username in con.execute("SELECT request_id, user_id, username FROM image_request_users ORDER BY utc_timestamp, rowid").fetchall():
            users.setdefault(number, []).append((user_id, username))
        for number, *keys, denied_by in [row[:4] for row in rows]:
            if not denied_by:
                same.setdefault(tuple(keys), []).append(number)
        return {number: {"keys": (artist_key, album_key), "artist": artist, "album": album, "url": url, "added": added, "postponed": position != added, "denied": denied_by, "users": users.get(number, []),
                         "others": [n for n in same.get((artist_key, album_key), []) if n != number], "custom": custom or ""}
                for number, artist_key, album_key, denied_by, url, artist, album, added, position, custom in rows}



    def counts() -> tuple[int, int]:
        """open requests of (artists, albums)"""
        return utl_m.fm_connection().execute("SELECT COALESCE(SUM(album_key = ''), 0), COALESCE(SUM(album_key != ''), 0) FROM image_requests WHERE denied_by = ''").fetchone()



    def count_text(artists: int, albums: int) -> str:
        return f"{artists} artist image{'' if artists == 1 else 's'} and {albums} album image{'' if albums == 1 else 's'}"



    def remove_requests(cur, artist_key: str, album_key: str, url: str) -> None:
        """removes the requests (also denied ones) for an image that is set now"""
        for number, in cur.execute("SELECT request_id FROM image_requests WHERE artist_key = ? AND album_key = ? AND image_url = ?", (artist_key, album_key, url)).fetchall():
            cur.execute("DELETE FROM image_request_users WHERE request_id = ?", (number,))
            cur.execute("DELETE FROM image_requests WHERE request_id = ?", (number,))



    def approve(number: int, author: str, denied: str = ""):
        """sets the image and removes the request, returns whether it replaced a custom image, None if someone else decided about it in the meantime (denied: see open_requests)"""
        with utl_m.fm_connection() as con:
            con.execute("BEGIN IMMEDIATE")
            row = con.execute("SELECT artist_key, album_key, image_url, artist_full, album_full FROM image_requests WHERE request_id = ? AND denied_by = ?", (number, denied)).fetchone()
            if row is None:
                return None
            users = [name for name, in con.execute("SELECT username FROM image_request_users WHERE request_id = ? ORDER BY utc_timestamp, rowid", (number,)).fetchall()]
            ImageRequestUtils.remove_requests(con, *row[:3])
            return utl_m.save_custom_image(con, *row, f"requested by {', '.join(users)}, approved by {author}")



    def deny(numbers: list[int], author: str) -> list[int]:
        """returns the ones that were open"""
        with utl_m.fm_connection() as con:
            return [n for n in numbers if con.execute("UPDATE image_requests SET denied_by = ? WHERE request_id = ? AND denied_by = ''", (f"by {author}", n)).rowcount > 0]



    def postpone(numbers: list[int]) -> list[int]:
        """moves them to the end of the queue, returns the ones that were open"""
        with utl_m.fm_connection() as con:
            con.execute("BEGIN IMMEDIATE")
            end = max(utl_s.utcnow(), con.execute("SELECT COALESCE(MAX(queue_timestamp), 0) + 1 FROM image_requests").fetchone()[0]) # (later than any other one)
            return [n for n in numbers if con.execute("UPDATE image_requests SET queue_timestamp = ? WHERE request_id = ? AND denied_by = ''", (end, n)).rowcount > 0]



    def remove_user(user_id: int, numbers: list[int]) -> tuple[int, int]:
        """removes the user from the requests, and the ones no one else made completely (not saved as denied: others can still request these images)
        returns the number of removed requests and of the ones that stay for others"""
        removed, left = 0, 0
        with utl_m.fm_connection() as con:
            con.execute("BEGIN IMMEDIATE")
            for number in numbers:
                if con.execute("SELECT 1 FROM image_requests JOIN image_request_users USING (request_id) WHERE request_id = ? AND denied_by = '' AND user_id = ?", (number, user_id)).fetchone() is None:
                    continue
                con.execute("DELETE FROM image_request_users WHERE request_id = ? AND user_id = ?", (number, user_id))
                if con.execute("SELECT 1 FROM image_request_users WHERE request_id = ?", (number,)).fetchone():
                    left += 1
                else:
                    removed += con.execute("DELETE FROM image_requests WHERE request_id = ?", (number,)).rowcount
        return removed, left



    def merge(cur) -> None:
        """after alias changes: requests for images that are already set removed, one request per artist/album and link: lowest number, earliest date and position (only postponed if all of them were), all users, denied if one of them was"""
        for keys in cur.execute("SELECT DISTINCT artist_key, album_key, image_url FROM image_requests JOIN custom_images USING (artist_key, album_key, image_url)").fetchall():
            ImageRequestUtils.remove_requests(cur, *keys)
        for artist_key, album_key, url, number, added, position, denied_by in cur.execute("""SELECT artist_key, album_key, image_url, MIN(request_id), MIN(utc_timestamp),
                                                                                                    CASE WHEN MAX(queue_timestamp = utc_timestamp) THEN MIN(utc_timestamp) ELSE MIN(queue_timestamp) END, MAX(denied_by)
                                                                                             FROM image_requests GROUP BY artist_key, album_key, image_url HAVING COUNT(*) > 1""").fetchall():
            others = [n for n, in cur.execute("SELECT request_id FROM image_requests WHERE artist_key = ? AND album_key = ? AND image_url = ? AND request_id != ?", (artist_key, album_key, url, number)).fetchall()]
            cur.execute("UPDATE image_requests SET utc_timestamp = ?, queue_timestamp = ?, denied_by = ? WHERE request_id = ?", (added, position, denied_by, number))
            for other in others:
                cur.execute("UPDATE OR IGNORE image_request_users SET request_id = ? WHERE request_id = ?", (number, other)) # (ignored: users who requested both)
                cur.execute("DELETE FROM image_request_users WHERE request_id = ?", (other,))
                cur.execute("DELETE FROM image_requests WHERE request_id = ?", (other,))

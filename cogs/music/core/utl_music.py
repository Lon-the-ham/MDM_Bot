import asyncio
import contextlib
import difflib
import ipaddress
import json
import os
import re
import requests
import socket
import sqlite3
import time
import unicodedata

from urllib.parse import urljoin, urlparse

from cogs.music.core.utl_genres import GenreUtils # (utl_genres doesn't import this module)
from cogs.utils.utl_defaults    import BROWSER_HEADERS, IMAGE_HEADERS, IMAGE_HOSTS
from cogs.utils.utl_discord     import DiscordUtils        as utl_d
from cogs.utils.utl_general     import GeneralUtils        as utl_g
from cogs.utils.utl_simple      import SimpleUtils         as utl_s
from cogs.utils.utl_time        import DAY
from cogs.utils.utl_trans       import TransformationUtils as utl_t

try:
    import spotipy
    from spotipy.oauth2 import SpotifyClientCredentials
    spotipy_enabled = True
except ImportError:
    spotipy_enabled = False



LFM_API_URL     = 'https://ws.audioscrobbler.com/2.0/'
LFM_UNREACHABLE = "last.fm is currently not reachable" # (start of the user messages where last.fm itself is needed: now playing, scrobble updates)
NSFW_FILE       = "other/resources/nsfw_placeholder.jpg"
NSFW_IMAGE      = f"https://raw.githubusercontent.com/Lon-the-ham/MDM_Bot/main/{NSFW_FILE}" # (embeds need an address, not a file)
IMGUR_REMOVED   = ["https://imgur.com/", "https://i.imgur.com/removed.png"] # where imgur redirects links of removed images to (instead of a 404)
DISCORD_FILES   = ["cdn.discordapp.com", "media.discordapp.net"] # their links expire outside of Discord, so an error there doesn't mean that the image is gone
IMGUR_LINK      = re.compile(r"(?:(?:www|m|i)\.)?imgur\.com/(\w{5}|\w{7})(\.\w+)?/?", re.A) # page or image, with the id of the image
IMGUR_PAGES     = "imgur.com" # (their first redirect leads to a page there)
IMAGE_CHECK_SEC = 3 # the check for a broken image link takes at most this long (the image stays then)
IMAGE_LOAD_SEC  = 10 # downloading an image takes at most this long
IMAGE_BYTES     = 5 * 1024 * 1024 # larger images aren't downloaded (a chart keeps up to 144 of them in memory)
IMAGE_REDIRECTS = 5
# asked twice, as last.fm may answer 404 for one image format (Accept header) although it has the image
IMAGE_TRIES     = [IMAGE_HEADERS, {"User-Agent": IMAGE_HEADERS["User-Agent"]}]
LFM_KEY_ERRORS  = [4, 10, 26] # authentication failed, invalid API key, suspended API key: not retried, affect every user
TAG_SEPARATOR   = " ‧ "

# columns of the tag_settings table in userdata.db (after user_id, username)
# values: 1 always on, 0 standard (only when that service was used for now playing), -1 off,
#         2 standard + substitute (also used when no other genre tags were found), 3 only when called (e.g. -npx get: mb, only x commands)
TAG_SETTINGS = [
    "artist_scrobbles", "album_scrobbles", "track_scrobbles", "server_rank", "server_crown", "server_artistplays",
    "spotify_monthlylisteners", "spotify_genretags", "lastfm_listeners", "lastfm_total_artistplays", "lastfm_tags",
    "musicbrainz_tags", "musicbrainz_area", "musicbrainz_date",
    "rym_genretags", "rym_area", "rym_date", "rym_releasetype", "rym_average_rating", "rym_individual_rating",
    "redundancy_filter",
    "metallum_tags", # (later columns at the end: set_tag_settings writes them in this order, add_missing_columns adds them at the end of the table)
]

# settings of now playing commands without x (e.g. -np instead of -npx)
NP_STANDARD_SETTINGS = {
    "artist_scrobbles": -1, "album_scrobbles": -1, "track_scrobbles": -1, "server_rank": -1, "server_crown": -1, "server_artistplays": -1,
    "spotify_monthlylisteners": 0, "spotify_genretags": 0, "lastfm_listeners": 0, "lastfm_total_artistplays": 0, "lastfm_tags": 2,
    "musicbrainz_tags": 2, "musicbrainz_area": -1, "musicbrainz_date": -1,
    "rym_genretags": -1, "rym_area": -1, "rym_date": -1, "rym_releasetype": -1, "rym_average_rating": -1, "rym_individual_rating": -1,
    "redundancy_filter": -1,
    "metallum_tags": 2,
}

# initial custom settings of a user (same as written by the v3->v4 transfer)
USER_DEFAULT_SETTINGS = {
    "artist_scrobbles": 1, "album_scrobbles": 1, "track_scrobbles": 1, "server_rank": 1, "server_crown": 1, "server_artistplays": -1,
    "spotify_monthlylisteners": 0, "spotify_genretags": 0, "lastfm_listeners": 0, "lastfm_total_artistplays": 0, "lastfm_tags": 2,
    "musicbrainz_tags": 2, "musicbrainz_area": -1, "musicbrainz_date": -1,
    "rym_genretags": 2, "rym_area": -1, "rym_date": -1, "rym_releasetype": -1, "rym_average_rating": -1, "rym_individual_rating": -1,
    "redundancy_filter": 1,
    "metallum_tags": 2,
}

LFM_DEFAULT_IMAGE  = "2a96cbd8b46e442fc41c2b86b821562f" # last.fm's placeholder star image
INFO_MAX_AGE_DAYS  = 180 # default of the host setting 'music info days': looked up info is used this long, then looked up again (also if nothing was found, e.g. no album cover)
COVER_MAX_AGE_DAYS = 365 # default of the host setting 'music cover days': a found album cover is used this long (they rarely change, unlike artist images)
SPOTIFY            = {}      # the spotify client, created on first use
FM_DB              = 'databases/music/fm.db'
INFO_CHANGES       = {"artist tags": 0} # counts saves of artist tags or names in info_artists since start (the genre tag index is rebuilt when it changes)
FM_TIMEOUT         = 30      # seconds a connection to fm.db waits for another write (in WAL mode, set on start, reading doesn't block writing)
NAME_CHUNK         = 500     # last.fm names or artist keys per query (sqlite variable limit)



class LastfmKeyError(LookupError):
    """the API key is missing or refused by last.fm: no request can succeed, so callers can stop instead of trying every user"""

class LastfmUnavailable(ValueError):
    """last.fm didn't answer usably (no connection, timeout, no JSON, retries used up): likely the same for the next request"""

class LastfmAccountError(ValueError):
    """last.fm can't give out this user's scrobbles (not found, private): retrying wouldn't help, the text is meant for users"""



class TagBans():
    """tag bans ([string, compare_type] of unwanted_tags) prepared once: compact strings of the exact and included bans, compiled regexes (invalid ones left out)"""

    def __init__(self, unwanted: list[list[str]]):
        self.exact, self.included, self.regexes = set(), [], []
        for string, compare_type in unwanted:
            if compare_type == "regex":
                try:
                    self.regexes.append(re.compile(string))
                except re.error:
                    pass
            elif compare_type == "included":
                if utl_s.alphanum(string):
                    self.included.append(utl_s.alphanum(string))
            else:
                self.exact.add(utl_s.alphanum(string))



class ForeignRedirect(Exception):
    """a link to a known image host leads to another site"""

# Cyrillic and Greek letters -> Latin ones, roughly (Й, Ё, Ї, Ά etc. as the letter without marks; Y and J count as I): RYM has only the original album titles, players often send them in Latin letters
LATIN_LETTERS    = str.maketrans({
    **dict(zip("АБВГДЕЗИКЛМНОПРСТУФЦЫЭІЈҐЋ", "ABVGDEZIKLMNOPRSTUFCIEIIGC")),
    "Ж": "ZH", "Х": "KH", "Ч": "CH", "Ш": "SH", "Щ": "SHCH", "Ъ": "", "Ь": "", "Ю": "IU", "Я": "IA", "Є": "IE", "Ђ": "DI", "Љ": "LI", "Њ": "NI", "Џ": "DZ", "Ѕ": "DZ",
    **dict(zip("ΑΒΓΔΕΖΗΙΚΛΜΝΞΟΠΡΣΤΥΦΩ", "AVGDEZIIKLMNXOPRSTIFO")),
    "Θ": "TH", "Χ": "CH", "Ψ": "PS",
    "Y": "I", "J": "I"})
TITLE_SIMILARITY = 0.85 # (of titles in Latin letters, 1 = the same)


class MusicUtils():

    def fm_connection():
        """connection to fm.db (scrobbles, artist and album info, aliases, custom images, NSFW marks)
        secure_delete zeroes freed space (on by default only in some sqlite builds): removed scrobbles then compress to almost nothing in the cloud backup"""
        con = sqlite3.connect(FM_DB, timeout=FM_TIMEOUT)
        con.execute("PRAGMA secure_delete = ON")
        return con



    #########################################################################################################
    ##                                     name keys (as in transfer)                                      ##
    #########################################################################################################


    def addendum_filter(name: str, kind: str = None) -> str:
        """removes ' - Topic', ' - EP' etc. and bracket information"""
        result = name
        if kind == "artist" and name.endswith(" - Topic"):
            result = name[:-len(" - Topic")]
        elif kind == "album":
            for suffix in [" - EP", " - Reissue", " - Remaster", " - Remastered", " - Re-Recorded"]:
                if name.endswith(suffix):
                    result = name[:-len(suffix)]
                    break
            if " | Live in " in name and len(name.split(" | Live in ")[0]) > 3:
                result = name.split(" | Live in ")[0]

        if "(" in result and not result.startswith("("):
            result = result.split("(", 1)[0]
        if "[" in result and not result.startswith("["):
            result = result.split("[", 1)[0]
        return result



    def artist_alias(key: str) -> str:
        try:
            conFm = MusicUtils.fm_connection()
            curFm = conFm.cursor()
            found = curFm.execute("SELECT artist_key FROM namealias_artists WHERE artist_alias = ?", (key,)).fetchall()
            return str(found[-1][0]) if found else key
        except Exception as e:
            utl_s.debug(f"Error while looking up artist alias: {e}")
            return key



    def compact_name(name: str, kind: str = None, alias: bool = False) -> str:
        """upper case alphanumeric key of an artist/album/track name (kind: 'artist', 'album', 'track')"""
        if name is None or name == "":
            return ""
        edited = MusicUtils.addendum_filter(name, kind).upper() if kind else name.upper()
        if " & " in edited:
            edited = edited.replace(" & ", " AND ")
        for article in ["THE ", "A ", "AN "]:
            if edited.startswith(article) and len(edited) > len(article):
                edited = edited[len(article):]
                break
        filtered = ''.join(c for c in edited if c.isalnum())
        if filtered == "":
            return edited
        filtered = utl_t.diacritic_uppercase_translation(filtered)
        if kind == "artist" and alias:
            filtered = MusicUtils.artist_alias(filtered)
        return filtered



    def artist_key(artist: str) -> str:
        return MusicUtils.compact_name(artist, "artist", True)



    def album_key(album: str, artist_key: str = "") -> str:
        """with the key of its artist also the album aliases (as the scrobbles are saved)"""
        key = MusicUtils.compact_name(album, "album")
        return MusicUtils.album_alias(artist_key, key) if artist_key and key else key



    def album_key_without_artist(album: str) -> str:
        """key of an album whose artist isn't known: an alias counts if no one has scrobbled an album of that name (any more)"""
        key = MusicUtils.album_key(album)
        try:
            conFm = MusicUtils.fm_connection()
            found = conFm.execute("SELECT DISTINCT album_key FROM namealias_releases WHERE album_alias = ?", (key,)).fetchall()
            if len(found) == 1 and conFm.execute("SELECT 1 FROM scrobbles WHERE album_key = ? LIMIT 1", (key,)).fetchone() is None:
                return str(found[0][0])
        except Exception as e:
            utl_s.debug(f"Error while looking up album alias: {e}")
        return key



    def album_alias(artist_key: str, key: str) -> str:
        try:
            found = MusicUtils.fm_connection().execute("SELECT album_key FROM namealias_releases WHERE artist_key = ? AND album_alias = ?", (artist_key, key)).fetchall()
            return str(found[-1][0]) if found else key
        except Exception as e:
            utl_s.debug(f"Error while looking up album alias: {e}")
            return key



    def album_alias_dict(aliases: dict) -> dict:
        """(artist key, album alias key) -> album key, aliases: the artist aliases (alias key -> artist key)"""
        rows = MusicUtils.fm_connection().execute("SELECT artist_key, album_alias, album_key FROM namealias_releases").fetchall()
        return {(aliases.get(str(artist), str(artist)), str(alias)): str(key) for artist, alias, key in rows}



    def release_keys(artist: str, album: str) -> tuple[str, str]:
        """(artist key, album key or '') with the artist and album aliases"""
        artist_key = MusicUtils.artist_key(artist)
        return artist_key, MusicUtils.album_key(album, artist_key)



    def track_key(track: str) -> str:
        return MusicUtils.compact_name(track, "track")



    def latin_title(key: str) -> str:
        """rough Latin form of an album key ('ЭТАЖИ' -> 'ETAZHI'), other scripts stay"""
        letters = ''.join(c for c in unicodedata.normalize("NFD", key) if not unicodedata.combining(c))
        return letters.replace("ΟΥ", "OU").translate(LATIN_LETTERS)



    def title_similarity(album: str, title_key: str) -> float:
        """similarity (0 to 1) of an album name in Latin letters and the key of a Cyrillic or Greek title, 0 for other scripts, other numbers ('Pesni II', 'ПЕСНИIII') or additions ('... Live')"""
        title = MusicUtils.latin_title(title_key)
        if not title.isascii():
            return 0
        played  = MusicUtils.latin_title(MusicUtils.album_key(album))
        numbers = re.findall(r"\d+|\b[IVXLC]+\b", MusicUtils.addendum_filter(album, "album").upper())
        if abs(len(played) - len(title)) > 2 or numbers != re.findall(r"\d+|(?<=[^A-Z0-9])[IVXLC]+$", title_key):
            return 0
        return difflib.SequenceMatcher(None, played, title, autojunk=False).ratio()



    def bracket_info(name: str) -> str:
        found, content = False, ""
        for c in (name or "")[1:]:
            if c in ["(", "[", "{"]:
                found = True
            if found:
                content += c
        return ''.join(c for c in content.strip() if c.isalpha() or c.isnumeric())



    def album_extra(album_full: str) -> str:
        """extra information of an album name: bracket content and suffixes like ' - EP' or ' - Remastered'"""
        if not album_full:
            return ""
        bracket = MusicUtils.bracket_info(album_full).upper()
        suffix_info = ""
        for separator in [" - ", " | "]:
            if separator in album_full:
                suffix = album_full.split(separator)[-1].split("(")[0].split("[")[0].split("{")[0].strip().upper()
                if suffix in ["EP", "REISSUE", "REMASTER", "REMASTERED", "RE-RECORDED"] or suffix.startswith(("LIVE IN ", "REISSUE ", "REMASTER ", "REMASTERED ", "RE-RECORDED ")):
                    suffix_info = ''.join(c for c in suffix if c.isalnum())
                break
        return bracket + suffix_info



    def first_artist(artist: str) -> str:
        """first artist of a ';'-separated list (as some players send it)"""
        if ";" in artist and not artist.startswith(";"):
            return artist.split(";", 1)[0].strip()
        return artist



    #########################################################################################################
    ##                                         last.fm accounts                                            ##
    #########################################################################################################


    def lfm_account(user_id: int):
        """(last.fm name, status) of a user (also scrobble banned ones), None if not set
        status: '' or e.g. 'wk_banned', 'crown_banned', 'scrobble_banned'"""
        conU = sqlite3.connect('databases/userdata.db')
        found = conU.cursor().execute("SELECT lfm_name, details FROM lastfm WHERE user_id = ?", (user_id,)).fetchone()
        if found is None or not found[0]:
            return None
        return str(found[0]), str(found[1] or "").lower().strip()



    def get_lfm(user_id: int):
        """(last.fm name, status) of a user, (None, None) if not set or scrobble banned"""
        account = MusicUtils.lfm_account(user_id)
        if account is None or account[1].startswith("scrobble_banned"):
            return None, None
        return account



    def find_lfm_account(text: str):
        """(user_id, lfm_name, status) by last.fm name, user mention or ID (also scrobble banned ones), None if not found"""
        conU  = sqlite3.connect('databases/userdata.db')
        curU  = conU.cursor()
        found = curU.execute("SELECT user_id, lfm_name, details FROM lastfm WHERE UPPER(lfm_name) = ?", (text.strip().upper(),)).fetchone()
        if found is None:
            words   = text.split()
            user_id = utl_s.user_id(words[0]) if words else None
            if user_id is None:
                return None
            found = curU.execute("SELECT user_id, lfm_name, details FROM lastfm WHERE user_id = ?", (user_id,)).fetchone()
        if found is None or not found[1]:
            return None
        return utl_s.force_integer(found[0]), str(found[1]), str(found[2] or "").lower().strip()



    def lfm_accounts() -> dict:
        """user_id -> (lfm_name, status) of all users"""
        conU = sqlite3.connect('databases/userdata.db')
        curU = conU.cursor()
        result = {}
        for user_id, lfm_name, details in curU.execute("SELECT user_id, lfm_name, details FROM lastfm").fetchall():
            if lfm_name:
                result[utl_s.force_integer(user_id)] = (str(lfm_name), str(details or "").lower().strip())
        return result



    async def user_and_lfm(ctx, args: list[str]):
        """(member, lfm_name, remaining arguments), sends an error and returns None for lfm_name if there is no usable account"""
        member, _, rest = utl_d.fetch_member_and_colour(ctx, args)
        account = MusicUtils.lfm_account(member.id)
        error   = MusicUtils.account_error(ctx, account, member.id == ctx.author.id)
        if not error and not MusicUtils.has_scrobbles(account[0]):
            error = MusicUtils.no_scrobbles_text(ctx, member)
        if error:
            await utl_d.safe_reply(ctx, error)
            return member, None, rest
        return member, account[0], rest



    def has_scrobbles(lfm_name: str) -> bool:
        """whether any scrobbles of the account are saved (via the index of lfm_name)"""
        return MusicUtils.fm_connection().execute("SELECT 1 FROM scrobbles WHERE lfm_name = ? LIMIT 1", (lfm_name,)).fetchone() is not None



    def no_scrobbles_text(ctx, member) -> str:
        """for an account without saved scrobbles, the same in every scrobble command"""
        if member.id == ctx.author.id:
            return f"You haven't imported any of your scrobbles yet. Use `{ctx.bot.prfx}u` to do that."
        return f"No scrobbles of {utl_t.clean_text(member.name)} found in database."



    def shown_name(name: str, kind: str = "artist", max_length: int = None) -> str:
        """artist/album/track name for embeds: without addenda like ' - Topic' or brackets, then shortened to max_length (None: not), markdown escaped"""
        name = MusicUtils.addendum_filter(str(name or ""), kind).strip()
        return utl_t.clean_text_escape_markdown(utl_s.shorten(name, max_length) if max_length else name)



    def user_header(member, title: str) -> str:
        """"<member>'s <title>" within the 256 characters of an embed title (the member name is shortened)"""
        return member.display_name[:253-len(title)] + "'s " + title



    def no_account_text(prefix: str) -> str:
        """the same in every scrobble command"""
        return f"You haven't set your lastfm account yet.\nUse `{prefix}setfm <your username>` to set your account and `{prefix}u` to load your scrobbles."



    def account_error(ctx, account, own: bool = True) -> str:
        """error text if the account (from lfm_account) can't be used for scrobble commands, '' if it can"""
        if account is None:
            return MusicUtils.no_account_text(ctx.bot.prfx) if own else "They haven't set their lastfm account yet."
        if account[1].startswith("scrobble_banned"):
            return f"{'You are' if own else 'They are'} scrobble banned, so there is no scrobble data. welp."
        return ""



    def server_lfm_members(server, exclude: list[str] = None) -> dict:
        """lfm_name -> member of server members with last.fm account (excluding given statuses, scrobble banned and members with inactivity role)"""
        exclude = (exclude or []) + ["scrobble_banned"]
        inactivity_role_id = utl_g.get_db_role_id(server.id, "inactivity role") if server is not None else None
        result = {}
        for user_id, (lfm_name, status) in MusicUtils.lfm_accounts().items():
            member = server.get_member(user_id)
            if member is None or any(status.startswith(s) for s in exclude):
                continue
            if inactivity_role_id is not None and inactivity_role_id in [role.id for role in member.roles]:
                continue
            result.setdefault(lfm_name, member)
        return result



    def is_placeholder_image(url: str) -> bool:
        """True for last.fm's placeholder star image (or no image)"""
        return (not url) or (LFM_DEFAULT_IMAGE in url)



    def lfm_to_member_name(server, lfm_name: str) -> str:
        """name of the server member with this last.fm account, 'lfm:<name>' if there is none"""
        conU = sqlite3.connect('databases/userdata.db')
        for (user_id,) in conU.cursor().execute("SELECT user_id FROM lastfm WHERE LOWER(lfm_name) = ?", (str(lfm_name).lower(),)).fetchall():
            member = server.get_member(utl_s.force_integer(user_id)) if server is not None else None
            if member is not None:
                return member.name
        return f"lfm:{lfm_name}"



    #########################################################################################################
    ##                                           requests                                                  ##
    #########################################################################################################


    def bot_user_agent(bot, function: str = "") -> str:
        version = utl_g.version_tag(bot)
        app     = os.getenv("lfm_app_name")
        owner   = os.getenv("lfm_registered_to")
        return f"MDM_Bot_{version}" + (f"_{app}" if app else "") + (f"_by:{owner}" if owner else "") + (f"_function:{function}" if function else "")



    async def lfm_get(ctx, payload: dict, cooldown: bool = True, service: str = "lastfm", notify: bool = True) -> dict:
        """last.fm API request, raises ValueError if no key or rate limited"""
        api_key = os.getenv("lfm_api_key")
        if not api_key:
            raise LastfmKeyError("no last.fm API key provided")
        if cooldown and not await utl_d.cooldown_check(ctx, service, notify):
            raise ValueError("rate limit")
        return await MusicUtils.lfm_request(ctx.bot, dict(payload, api_key=api_key), "NowPlaying", 15)



    def as_list(value) -> list:
        """a list of the last.fm API as list: it sends a single item as dict, and an empty string or nothing instead of no items"""
        if isinstance(value, dict):
            return [value]
        return value if isinstance(value, list) else []



    def latest_track(rjson: dict) -> dict:
        """newest track of a user.getRecentTracks answer, raises ValueError if there is none"""
        tracks = MusicUtils.as_list((rjson.get('recenttracks') or {}).get('track'))
        if not tracks:
            raise ValueError(f"no recent track (last.fm error {rjson.get('error')})" if 'error' in rjson else "no recent track")
        return tracks[0]



    async def lfm_request(bot, params: dict, agent: str, timeout: int):
        """json answer of the last.fm API (params with api_key), outside the event loop
        raises LastfmUnavailable or LastfmKeyError (without the request address, see api_get)"""
        headers = {"user-agent": MusicUtils.bot_user_agent(bot, agent)}
        try:
            response = await utl_g.api_get(LFM_API_URL, headers, dict(params, format="json"), timeout)
        except ValueError as e:
            raise LastfmUnavailable(str(e)) from None
        try:
            rjson = response.json()
        except ValueError:
            raise LastfmUnavailable(f"no valid last.fm answer (HTTP {response.status_code})") from None
        if isinstance(rjson, dict) and rjson.get('error') in LFM_KEY_ERRORS:
            raise LastfmKeyError(f"last.fm refused the API key (error {rjson.get('error')}: {rjson.get('message', '')})")
        return rjson



    async def web_get(url: str, headers: dict = None, params: dict = None):
        return await asyncio.to_thread(requests.get, url, headers=headers or BROWSER_HEADERS, params=params, timeout=15)



    #########################################################################################################
    ##                                       scrobble statistics                                           ##
    #########################################################################################################


    def plays(lfm_name: str, artist_key: str, album_key: str = None, track_key: str = None) -> int:
        conFm = MusicUtils.fm_connection()
        curFm = conFm.cursor()
        query  = "SELECT COUNT(*) FROM scrobbles WHERE lfm_name = ? AND artist_key = ?"
        params = [lfm_name, artist_key]
        if album_key is not None:
            query += " AND album_key = ?"
            params.append(album_key)
        if track_key is not None:
            query += " AND track_key = ?"
            params.append(track_key)
        return utl_s.force_integer(curFm.execute(query, params).fetchone()[0])



    def server_ranking(server, artist_key: str) -> list[list]:
        """[lfm_name, member, plays, last scrobble time] of server members with plays of the artist, ordered by rank"""
        members = MusicUtils.server_lfm_members(server, ["wk_banned"])
        if len(members) == 0:
            return []
        conFm = MusicUtils.fm_connection()
        curFm = conFm.cursor()
        placeholders = ','.join('?' for _ in members)
        rows = curFm.execute(f"SELECT lfm_name, COUNT(*), MAX(utc_time) FROM scrobbles WHERE artist_key = ? AND lfm_name IN ({placeholders}) GROUP BY lfm_name", [artist_key] + list(members)).fetchall()
        ranking = [[str(name), members[name], utl_s.force_integer(count), utl_s.force_integer(last)] for name, count, last in rows if utl_s.force_integer(count) > 0]
        ranking.sort(key=lambda x: (-x[2], x[3])) # earlier reached count wins ties
        return ranking



    def artist_spellings(artist_keys: list[str], lfm_names: list[str]) -> dict:
        """artist_key -> most scrobbled spelling of the artist among these users
        (MAX(artist_full) in a query would be the alphabetically last spelling, e.g. a lower case or alias spelling)"""
        keys  = [key for key in dict.fromkeys(artist_keys) if key]
        names = list(dict.fromkeys(lfm_names))
        if not keys or not names:
            return {}
        conFm = MusicUtils.fm_connection()
        curFm = conFm.cursor()
        best  = {}
        for placeholders, chunk in MusicUtils.name_chunks(keys):
            rows  = curFm.execute(f"SELECT artist_key, artist_full, COUNT(*) FROM scrobbles WHERE lfm_name IN ({','.join('?' for _ in names)}) AND artist_key IN ({placeholders}) GROUP BY artist_key, artist_full", names + chunk).fetchall()
            for key, full, count in rows:
                if key not in best or count > best[key][1]:
                    best[key] = (str(full or ""), count)
        return {key: value[0] for key, value in best.items()}



    def save_artist_info(artist_full: str, values: dict, artist_key: str = None) -> None:
        """updates columns of the artist's info_artists row (creates it if needed), e.g. {'mb_area': 'Norway'}
        artist_key: if already known (default: key of artist_full)"""
        artist_key = artist_key or MusicUtils.artist_key(artist_full)
        if not artist_key or not values:
            return
        try:
            conFm = MusicUtils.fm_connection()
            curFm = conFm.cursor()
            # (one statement: two saves at the same time can't both create the row)
            curFm.execute("INSERT INTO info_artists (artist_key, ambiguity_id, artist_full) SELECT ?, 0, ? WHERE NOT EXISTS (SELECT 1 FROM info_artists WHERE artist_key = ?)", (artist_key, artist_full, artist_key))
            genre_columns = [column for column in values if column.endswith("_tags") or column == "artist_full"] # (what the genre tag index depends on)
            changed = False
            if genre_columns: # (most saves repeat the tags already saved, e.g. every now playing: only real changes count)
                rows    = curFm.execute(f"SELECT {', '.join(genre_columns)} FROM info_artists WHERE artist_key = ?", (artist_key,)).fetchall()
                changed = any((row[i] or "") != (values[column] or "") for row in rows for i, column in enumerate(genre_columns))
            columns = ', '.join(f"{column} = ?" for column in values) # column names only come from code
            curFm.execute(f"UPDATE info_artists SET {columns} WHERE artist_key = ?", list(values.values()) + [artist_key])
            conFm.commit()
            if changed:
                MusicUtils.artist_tags_changed()
        except Exception as e:
            utl_s.debug(f"Error while saving artist info of {artist_full}: {e}")



    def artist_tags_changed() -> None:
        """to call after changing tags, names or keys in info_artists: the genre tag index (utl_caches) is rebuilt within a minute"""
        INFO_CHANGES["artist tags"] += 1



    def save_release_info(artist_full: str, album_full: str, values: dict, artist_key: str = None, album_key: str = None) -> None:
        """updates columns of all info_releases rows of the album (all editions), creates one without edition if needed, e.g. {'lfm_cover': url}
        artist_key/album_key: if already known (default: keys of the names)"""
        artist_key = artist_key or MusicUtils.artist_key(artist_full)
        album_key  = album_key or MusicUtils.album_key(album_full, artist_key)
        if not artist_key or not album_key or not values:
            return
        try:
            conFm = MusicUtils.fm_connection()
            curFm = conFm.cursor()
            # (one statement: two saves at the same time can't both create the row)
            curFm.execute("INSERT INTO info_releases (artist_key, ambiguity_id, album_key, album_extra, artist_full, album_full) SELECT ?, 0, ?, '', ?, ? WHERE NOT EXISTS (SELECT 1 FROM info_releases WHERE artist_key = ? AND album_key = ?)",
                          (artist_key, album_key, artist_full, album_full, artist_key, album_key))
            columns = ', '.join(f"{column} = ?" for column in values) # column names only come from code
            curFm.execute(f"UPDATE info_releases SET {columns} WHERE artist_key = ? AND album_key = ?", list(values.values()) + [artist_key, album_key])
            conFm.commit()
        except Exception as e:
            utl_s.debug(f"Error while saving album info of {artist_full} - {album_full}: {e}")



    #########################################################################################################
    ##                                            tags                                                     ##
    #########################################################################################################


    def split_tags(text) -> list[str]:
        """tags saved in fm.db (separated by ;) as lower case list"""
        return [t.strip().lower() for t in str(text or "").split(";") if t.strip()]



    def get_tag_settings(user_id: int, custom: bool) -> dict:
        if not custom:
            return dict(NP_STANDARD_SETTINGS)
        conU = sqlite3.connect('databases/userdata.db')
        curU = conU.cursor()
        found = curU.execute(f"SELECT {', '.join(TAG_SETTINGS)} FROM tag_settings WHERE user_id = ?", (user_id,)).fetchone()
        if found is None:
            return dict(USER_DEFAULT_SETTINGS)
        return {name: (utl_s.force_integer(value) if value is not None else USER_DEFAULT_SETTINGS[name]) for name, value in zip(TAG_SETTINGS, found)}



    def set_tag_settings(user, settings: dict) -> None:
        conU = sqlite3.connect('databases/userdata.db')
        curU = conU.cursor()
        curU.execute("DELETE FROM tag_settings WHERE user_id = ?", (user.id,))
        curU.execute(f"INSERT INTO tag_settings VALUES ({','.join('?' for _ in range(len(TAG_SETTINGS) + 2))})", [user.id, str(user.name)] + [settings[name] for name in TAG_SETTINGS])
        conU.commit()



    def unwanted_tags() -> list[list[str]]:
        """[string, compare_type] with compare_type 'exact', 'included' or 'regex'"""
        conB = sqlite3.connect('databases/botsettings.db')
        curB = conB.cursor()
        return [[str(item[0]), str(item[1])] for item in curB.execute("SELECT string, compare_type FROM unwanted_tags").fetchall()]



    def genre_aliases() -> list[tuple[str, str]]:
        """(alias, canonical) pairs of the admin genre aliases (-genrealias), oldest first"""
        conB = sqlite3.connect('databases/botsettings.db')
        curB = conB.cursor()
        return [(str(a), str(c)) for a, c in curB.execute("SELECT alias, canonical FROM genre_aliases ORDER BY rowid").fetchall()]



    def load_genre_aliases() -> None:
        """sets the admin genre aliases of botsettings.db as the custom aliases of utl_genres (at start-up and after changes)"""
        GenreUtils.set_custom_aliases(MusicUtils.genre_aliases())



    def tag_bans(unwanted=None) -> "TagBans":
        """the tag bans (default: of botsettings.db) prepared for is_unwanted, for checking many tags (already prepared ones are returned as they are)"""
        if isinstance(unwanted, TagBans):
            return unwanted
        return TagBans(MusicUtils.unwanted_tags() if unwanted is None else unwanted)



    def not_a_genre(tag: str) -> bool:
        """tags that are never shown or counted as genres: a genre key (see utl_genres.normalise_tag, 'r&b' -> 'randb') of 2 characters or less,
        or only digits (years like '2023', which last.fm users tag releases with)"""
        key = GenreUtils.normalise_tag(tag, False)
        return len(key) <= 2 or key.isdigit()



    def is_unwanted(tag: str, unwanted) -> bool:
        """whether a tag is tag banned: unwanted from unwanted_tags or (faster for many tags) tag_bans
        exact bans also match singular/plural (-s, -es), included bans anywhere in the tag, both regardless of case, spaces and punctuation"""
        bans     = unwanted if isinstance(unwanted, TagBans) else TagBans(unwanted)
        compact  = utl_s.alphanum(tag)
        variants = {compact, compact[:-1] if compact.endswith("s") else compact + "s", compact[:-2] if compact.endswith("es") else compact + "es"}
        if not bans.exact.isdisjoint(variants) or any(string in compact for string in bans.included):
            return True
        lower = tag.lower()
        return any(regex.search(lower) for regex in bans.regexes)



    def filter_genre_tags(tags: list[str], unwanted=None) -> list[str]:
        """removes unwanted (tag banned) tags, tags that aren't genres (see not_a_genre) and duplicates (also singular/plural)
        unwanted: from unwanted_tags or tag_bans (default: the bans of botsettings.db)"""
        unwanted = MusicUtils.tag_bans(unwanted)
        result, seen = [], set()
        for tag in tags:
            compact = utl_s.alphanum(tag)
            if MusicUtils.not_a_genre(tag) or MusicUtils.is_unwanted(tag, unwanted):
                continue
            variants = {compact, compact[:-1] if compact.endswith("s") else compact + "s"}
            if seen & variants:
                continue
            seen |= variants
            result.append(tag.lower())
        return result



    def filter_redundancies(tags: list[str]) -> list[str]:
        """removes tags whose words all appear in longer tags, e.g. 'metal' next to 'death metal'"""
        indexed = sorted(enumerate(tag.lower() for tag in tags), key=lambda x: len(x[1]), reverse=True)
        keep, found_words = [], []
        for position, tag in indexed:
            words = tag.split()
            if not all(word in found_words for word in words): # whole words: 'pop' isn't redundant next to 'synthpop'
                keep.append((position, tag))
                found_words += words
        return [tag for position, tag in sorted(keep)]



    #########################################################################################################
    ##                                    stored data and arguments                                        ##
    #########################################################################################################


    def split_pair(argument: str):
        """(artist, name) from 'artist - name', None if there is no hyphen"""
        for separator in [" - ", "-"]:
            if separator in argument:
                artist, name = [x.strip() for x in argument.split(separator, 1)]
                if artist and name:
                    return artist, name
        return None



    def split_all_flag(argument: str):
        """(argument without '--all', whether it was given)"""
        words = argument.split()
        return ' '.join(w for w in words if w.lower() != "--all"), any(w.lower() == "--all" for w in words)



    def condition(target: dict):
        """SQL condition and parameters for the scrobbles of the target (a genre: the scrobbles of its artists, artist_keys)"""
        kind = target["type"]
        if kind == "genre":
            return "artist_key IN (SELECT value FROM json_each(?))", [json.dumps(sorted(target["artist_keys"]))]
        if kind == "artist":
            return "artist_key = ?", [target["artist_key"]]
        if kind == "album":
            return "artist_key = ? AND album_key = ?", [target["artist_key"], target["name_key"]]
        if kind == "track":
            return "artist_key = ? AND track_key = ?", [target["artist_key"], target["name_key"]]
        if kind == "album without artist":
            return "album_key = ?", [target["name_key"]]
        return "track_key = ?", [target["name_key"]]



    def stored_artist_info(artist_key: str):
        """(image, lfm tags, update time of the lfm tags) from fm.db"""
        conFm = MusicUtils.fm_connection()
        curFm = conFm.cursor()
        custom = MusicUtils.custom_image(artist_key)
        found  = curFm.execute("SELECT spotify_image, lfm_image, lfm_tags, lfm_tags_updated FROM info_artists WHERE artist_key = ?", (artist_key,)).fetchone()
        if found is None:
            return custom, [], 0
        image = next((str(x) for x in [custom, *found[:2]] if x and not MusicUtils.is_placeholder_image(str(x))), "")
        tags  = MusicUtils.split_tags(found[2])
        return image, tags, utl_s.force_integer(found[3])



    def crown_row(server_id: int, artist_key: str):
        """(holder lfm name, discord name, playcount) of the crown of an artist on a server, None if there is none"""
        conC = sqlite3.connect(f'databases/{server_id}/community.db')
        curC = conC.cursor()
        found = curC.execute("SELECT crown_holder, discord_name, playcount FROM scrobble_crowns WHERE artist_key = ?", (artist_key,)).fetchone()
        if found is None:
            return None
        return str(found[0] or ""), str(found[1] or ""), utl_s.force_integer(found[2])



    def info_max_age() -> int:
        """seconds after which artists and albums are looked up again (host setting 'music info days')"""
        return utl_g.get_host_number("music info days", INFO_MAX_AGE_DAYS) * DAY



    def cover_max_age() -> int:
        """seconds a found album cover is used before it is looked up again (host setting 'music cover days')"""
        return utl_g.get_host_number("music cover days", COVER_MAX_AGE_DAYS) * DAY



    def database_cover(artist: str, album: str, any_age: bool = False) -> str:
        """album cover from fm.db, '' if none: manually set, else last.fm or Spotify (within 'music cover days'), else RYM (of any age)
        any_age: also older last.fm/Spotify ones (for when last.fm can't be asked)"""
        return next(MusicUtils.saved_covers(artist, album, any_age), "")



    def saved_covers(artist: str, album: str, any_age: bool = False):
        """yields the covers database_cover chooses from, in its order"""
        custom = MusicUtils.custom_cover(artist, album)
        if custom:
            yield custom
        try:
            conFm = MusicUtils.fm_connection()
            curFm = conFm.cursor()
            keys  = MusicUtils.release_keys(artist, album)
            for cover, updated in [("lfm_cover", "lfm_cover_updated"), ("spotify_cover", "spotify_cover_updated")]: # (column names only come from code)
                found = curFm.execute(f"SELECT {cover}, {updated} FROM info_releases WHERE artist_key = ? AND album_key = ? AND {cover} != '' AND {cover} NOT LIKE ? ORDER BY {updated} DESC", keys + (f"%{LFM_DEFAULT_IMAGE}%",)).fetchone() # (last.fm's placeholder isn't a cover)
                if found and (any_age or utl_s.force_integer(found[1]) > utl_s.utcnow() - MusicUtils.cover_max_age()):
                    yield str(found[0])
            for (cover,) in curFm.execute("SELECT rym_cover FROM info_releases WHERE artist_key = ? AND album_key = ? AND rym_cover IS NOT NULL AND rym_cover != ''", keys).fetchall():
                if not MusicUtils.is_rym_placeholder(str(cover)):
                    yield str(cover)
        except Exception as e:
            utl_s.debug(f"Error while fetching cover from database: {e}")



    def is_rym_placeholder(url: str) -> bool:
        """True for RYM's stand-in images (blocked art, 'no cover' pictures like .../img/images/8m.png): real covers are under /i/"""
        return (not url) or ("/img/" in url) or ("/i/" not in url)



    def stored_track(artist: str, track: str):
        """(artist, album, track) in the most scrobbled spellings of the bot's scrobbles (album: the one it was scrobbled with most often, '' if none),
        None if the track wasn't scrobbled"""
        try:
            conFm = MusicUtils.fm_connection()
            curFm = conFm.cursor()
            keys  = (MusicUtils.artist_key(artist), MusicUtils.track_key(track))
            names = []
            for column, extra in [("artist_full", ""), ("album_full", " AND album_key != ''"), ("track_full", "")]:
                found = curFm.execute(f"SELECT {column} FROM scrobbles WHERE artist_key = ? AND track_key = ?{extra} GROUP BY {column} ORDER BY COUNT(*) DESC LIMIT 1", keys).fetchone()
                names.append(str(found[0]) if found and found[0] else "")
        except Exception as e:
            utl_s.debug(f"Error while fetching a track from database: {e}")
            return None
        if not names[0]:
            return None
        return names[0], names[1], names[2] or track



    def track_album(artist: str, track: str) -> str:
        """album the track was scrobbled with most often, empty string if none"""
        try:
            conFm = MusicUtils.fm_connection()
            found = conFm.cursor().execute("SELECT album_full FROM scrobbles WHERE artist_key = ? AND track_key = ? AND album_key != '' GROUP BY album_key ORDER BY COUNT(*) DESC LIMIT 1",
                                           (MusicUtils.artist_key(artist), MusicUtils.track_key(track))).fetchone()
        except Exception as e:
            utl_s.debug(f"Error while fetching the album of a track from database: {e}")
            return ""
        return str(found[0]) if found and found[0] else ""



    def track_cover(artist: str, track: str) -> tuple[str, str]:
        """(saved cover of any age, album) of the album the track was scrobbled with most often, empty strings if none"""
        album = MusicUtils.track_album(artist, track)
        return (MusicUtils.database_cover(artist, album, True) if album else ""), album



    def is_nsfw(artist: str, album: str) -> bool:
        """whether the album cover is marked as NSFW"""
        try:
            conFm = MusicUtils.fm_connection()
            return conFm.cursor().execute("SELECT 1 FROM nsfw_releases WHERE artist_key = ? AND album_key = ?", MusicUtils.release_keys(artist, album)).fetchone() is not None
        except Exception as e:
            utl_s.debug(f"Error while checking NSFW status: {e}")
            return False



    def custom_cover(artist: str, album: str) -> str:
        """album cover set by mods (-setimage): it comes before every other cover (some bands' covers are never uploaded to last.fm), empty string if none"""
        artist_key, album_key = MusicUtils.release_keys(artist, album)
        return MusicUtils.custom_image(artist_key, album_key) if album_key else ""



    def custom_image(artist_key: str, album_key: str = "") -> str:
        """image set by mods (-setimage) of the album, without album_key of the artist, empty string if none"""
        try:
            conFm  = MusicUtils.fm_connection()
            custom = conFm.cursor().execute("SELECT image_url FROM custom_images WHERE artist_key = ? AND album_key = ?", (artist_key, album_key)).fetchone()
        except Exception as e:
            utl_s.debug(f"Error while fetching custom image from database: {e}")
            return ""
        return str(custom[0]) if custom and custom[0] else ""



    async def is_broken_image(url: str) -> bool:
        """whether the site says that the image is gone, False if the site takes too long"""
        return await MusicUtils.image_problem(url) == "gone"



    async def image_problem(url: str) -> str:
        """'gone', 'no image' (e.g. a web page), 'discord' (an attachment, not checked), 'unchecked' (the site didn't confirm that it's an image or takes too long) or ''"""
        try:
            return await asyncio.wait_for(asyncio.to_thread(MusicUtils.request_image, url), IMAGE_CHECK_SEC)
        except asyncio.TimeoutError:
            utl_s.debug(f"Image check of {url} took longer than {IMAGE_CHECK_SEC}s")
            return "unchecked"



    def request_image(url: str) -> str:
        """see image_problem, 'gone' only if the site says so: a site that is down or blocks the bot doesn't count"""
        try:
            if MusicUtils.is_discord_file(url):
                return "discord"
            for headers in IMAGE_TRIES:
                with MusicUtils.open_link(url, headers, IMAGE_CHECK_SEC) as response: # (without downloading the image)
                    if response.status_code not in [404, 410] and response.url not in IMGUR_REMOVED:
                        content = str(response.headers.get("Content-Type", "")).lower()
                        if response.status_code != 200 or not content or "octet-stream" in content: # (octet-stream: any kind of file)
                            return "unchecked"
                        return "" if content.startswith("image/") and "svg" not in content else "no image" # (Discord doesn't show svg)
            return "gone"
        except Exception as e:
            utl_s.debug(f"Error while checking image {url}: {e}")
            return "unchecked"



    def download_image(url: str) -> tuple:
        """(content, '') or (None, problem): 'gone', 'no answer' (the site is down, too slow or blocks the bot), 'size' or 'redirect' (see open_link)"""
        stop = time.monotonic() + IMAGE_LOAD_SEC
        try:
            for headers in IMAGE_TRIES:
                with MusicUtils.open_link(url, headers, IMAGE_LOAD_SEC) as response:
                    if response.status_code in [404, 410] or response.url in IMGUR_REMOVED:
                        continue
                    if response.status_code != 200:
                        return None, "no answer"
                    # read1 returns what is there, iter_content waits for full blocks: a slow site could keep the bot busy (urllib3 before 2.2 has no read1)
                    chunks  = iter(lambda: response.raw.read1(8192, decode_content=True), b"") if hasattr(response.raw, "read1") else response.iter_content(8192)
                    content = bytearray()
                    for chunk in chunks:
                        content += chunk
                        if len(content) > IMAGE_BYTES:
                            return None, "size"
                        if time.monotonic() > stop:
                            return None, "no answer"
                    return bytes(content), ""
            return None, "gone"
        except ForeignRedirect:
            return None, "redirect"
        except Exception as e:
            utl_s.debug(f"Error while downloading image {url}: {e}")
            return None, "no answer"



    @contextlib.contextmanager
    def open_link(url: str, headers: dict, timeout: float):
        """response of an image link (body not read yet), opened safely, as users can choose the link:
        a known image host may only redirect to known ones (else ForeignRedirect), other hosts need a public address (nothing in the bot's home network)"""
        known = MusicUtils.is_known_host(url)
        for _ in range(IMAGE_REDIRECTS + 1):
            url = MusicUtils.normal_link(url)
            if not known and not MusicUtils.is_public_host(urlparse(url).hostname):
                raise ValueError("not a public address")
            with requests.get(url, headers=headers, timeout=timeout, stream=True, allow_redirects=False) as response:
                location = response.headers.get("Location") if response.status_code in [301, 302, 303, 307, 308] else None
                if not location:
                    yield response
                    return
            url = urljoin(url, location)
            if known and not MusicUtils.is_known_host(url) and urlparse(MusicUtils.normal_link(url)).hostname != IMGUR_PAGES:
                raise ForeignRedirect(f"redirect to {url}")
        raise ValueError("too many redirects")



    def normal_link(url: str) -> str:
        """the link as requests opens it (urlparse can see another host in the original, e.g. in 'https://evil.example\\@i.imgur.com/')"""
        return requests.Request("GET", url).prepare().url



    def direct_link(url: str) -> str:
        """the same link in one spelling: an imgur page (imgur.com/<id>) as link to its image (albums have another id), without parts that don't matter for the image"""
        parsed = urlparse(url)
        parsed = parsed._replace(netloc=parsed.netloc.lower(), fragment="")
        imgur  = IMGUR_LINK.fullmatch(f"{parsed.hostname}{parsed.path}")
        if imgur:
            animated = str(imgur[2]).lower() in [".gif", ".gifv"] # (.gifv is a web page)
            return f"https://i.imgur.com/{imgur[1]}{'.gif' if animated else '.jpg'}" # (imgur sends the image in its real format for any ending)
        if parsed.scheme == "http" and MusicUtils.is_known_host(parsed._replace(scheme="https").geturl()):
            parsed = parsed._replace(scheme="https")
        if parsed.query and MusicUtils.is_known_host(url): # (only used against outdated copies there, e.g. photo.jpg?1234)
            parsed = parsed._replace(query="")
        return parsed.geturl()



    def is_known_host(url: str) -> bool:
        """whether the link leads to one of IMAGE_HOSTS (https, without port or user name)"""
        try:
            parsed = urlparse(MusicUtils.normal_link(url))
            if parsed.scheme != "https" or parsed.port is not None or "@" in parsed.netloc:
                return False
            return any(parsed.hostname == host or (host.startswith(".") and parsed.hostname.endswith(host)) for hosts in IMAGE_HOSTS.values() for host in hosts)
        except Exception: # (not a link)
            return False



    def is_public_host(host: str) -> bool:
        """whether all addresses of the host are public"""
        addresses = {info[4][0].split("%")[0] for info in socket.getaddrinfo(host, None, type=socket.SOCK_STREAM)}
        return all(ipaddress.ip_address(address).is_global for address in addresses)



    def is_discord_file(url: str) -> bool:
        return urlparse(url).netloc.lower() in DISCORD_FILES



    def save_custom_image(curFm, artist_key: str, album_key: str, url: str, artist: str, album: str, details: str) -> bool:
        """sets the custom image of the artist (album_key '') or album, returns whether it replaced one"""
        replaced = MusicUtils.delete_custom_image(curFm, artist_key, album_key)
        curFm.execute("INSERT INTO custom_images VALUES (?,?,?,?,?,?,?)", (artist_key, album_key, url, artist, album, details, utl_s.utcnow()))
        return replaced



    def delete_custom_image(curFm, artist_key: str, album_key: str, url: str = "") -> bool:
        """deletes the custom image of the artist (album_key '') or album, with url only if it is this one, returns whether there was one"""
        condition, params = ("artist_key = ? AND album_key = ?" + (" AND image_url = ?" if url else ""), (artist_key, album_key) + ((url,) if url else ()))
        links   = curFm.execute(f"SELECT image_url FROM custom_images WHERE {condition}", params).fetchall()
        deleted = curFm.execute(f"DELETE FROM custom_images WHERE {condition}", params).rowcount > 0 # (False if another command was faster)
        for (link,) in links:
            MusicUtils.clear_image_link(curFm, artist_key, album_key, link)
        return deleted



    def clear_image_link(curFm, artist_key: str, album_key: str, url: str) -> None:
        """removes the link from the saved last.fm/Spotify image of the artist (album_key '') or album, else it would still be shown (the v3 transfer saved custom images there too)"""
        if album_key:
            for column in ["lfm_cover", "spotify_cover"]:
                curFm.execute(f"UPDATE info_releases SET {column} = '' WHERE artist_key = ? AND album_key = ? AND {column} = ?", (artist_key, album_key, url))
        else:
            curFm.execute("UPDATE info_artists SET lfm_image = '' WHERE artist_key = ? AND lfm_image = ?", (artist_key, url))
            curFm.execute("UPDATE info_artists SET spotify_image = '', spotify_image_updated = 0 WHERE artist_key = ? AND spotify_image = ?", (artist_key, url)) # (searched again)



    def remove_broken_image(artist_key: str, album_key: str, url: str) -> bool:
        """removes a broken link of an artist (album_key '') or album: the custom image and the saved last.fm/Spotify image
        returns whether it was the custom image (not if another command already removed it or mods set another one in the meantime)"""
        conFm   = MusicUtils.fm_connection()
        curFm   = conFm.cursor()
        removed = MusicUtils.delete_custom_image(curFm, artist_key, album_key, url)
        MusicUtils.clear_image_link(curFm, artist_key, album_key, url) # (it isn't always a custom image)
        conFm.commit()
        return removed



    def cover_mode(server, artist: str, album: str) -> str:
        """how to show the cover of the album on the server (None in DMs): 'enable' unless it's marked as NSFW, else as set there ('enable', 'blur' or 'disable')"""
        if not album or not MusicUtils.is_nsfw(artist, album):
            return "enable"
        return utl_g.nsfw_mode(server.id if server else None)



    def thumbnail_cover(server, artist: str, album: str, url: str) -> str:
        """cover url for an embed thumbnail: the NSFW picture for albums marked as NSFW unless the server enabled them (thumbnails can't be spoilered),
        else the custom cover of the album if mods set one, otherwise the given one"""
        if MusicUtils.cover_mode(server, artist, album) != "enable":
            return NSFW_IMAGE
        return MusicUtils.custom_cover(artist, album) or url or ""



    def spoiler_cover(server, artist: str, album: str, url: str) -> tuple[str, bool]:
        """(cover url, whether to spoiler it) for pictures that can be spoilered: covers marked as NSFW are shown, spoilered or replaced as set on the server
        (replaced also if there is no cover)"""
        mode = MusicUtils.cover_mode(server, artist, album)
        return (NSFW_IMAGE, False) if mode == "disable" else (url, mode == "blur" and bool(url))



    def spotify_client():
        """one client for the whole bot: it keeps its access token until it expires (a new client would request a new one every time)"""
        client_id, client_secret = os.getenv("Spotify_ClientID"), os.getenv("Spotify_ClientSecret")
        if not spotipy_enabled or not client_id or not client_secret:
            return None
        if "client" not in SPOTIFY:
            SPOTIFY["client"] = spotipy.Spotify(auth_manager=SpotifyClientCredentials(client_id=client_id, client_secret=client_secret))
        return SPOTIFY["client"]



    #########################################################################################################
    ##                                 artists and last.fm names in queries                                ##
    #########################################################################################################


    def stored_artist_names(artist_keys: list[str]) -> dict:
        """artist_key -> name stored in info_artists (artists without a stored name left out)"""
        curFm  = MusicUtils.fm_connection().cursor()
        result = {}
        for placeholders, chunk in MusicUtils.name_chunks(artist_keys):
            for key, name in curFm.execute(f"SELECT artist_key, artist_full FROM info_artists WHERE artist_key IN ({placeholders}) ORDER BY ambiguity_id", chunk).fetchall():
                if name and str(name).strip():
                    result.setdefault(str(key), str(name))
        return result



    def name_chunks(names: list[str]):
        """(placeholders, names) in chunks of NAME_CHUNK names (last.fm names or artist keys), for queries with all of them as variables (sqlite variable limit)"""
        for i in range(0, len(names), NAME_CHUNK):
            chunk = list(names[i:i+NAME_CHUNK])
            yield ','.join('?' for _ in chunk), chunk

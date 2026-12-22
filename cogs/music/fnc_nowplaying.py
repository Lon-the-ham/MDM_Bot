import asyncio
import datetime
import discord
import html
import sqlite3
import urllib.parse

from cogs.music.utl_metallum  import MetallumUtils       as utl_ma
from cogs.music.utl_music_info import MusicInfoUtils      as utl_mi
from cogs.music.utl_music    import MusicUtils          as utl_m
from cogs.music.utl_music    import TAG_SEPARATOR, LFM_UNREACHABLE, LastfmKeyError, LastfmUnavailable
from cogs.utils.utl_discord  import DiscordUtils        as utl_d
from cogs.utils.utl_general  import GeneralUtils        as utl_g
from cogs.utils.utl_geo      import GeoUtils            as utl_geo
from cogs.utils.utl_simple   import SimpleUtils         as utl_s
from cogs.utils.utl_simple   import is_emoji
from cogs.utils.utl_trans    import TransformationUtils as utl_t

try:
    from bs4 import BeautifulSoup
    bs4_enabled = True
except ImportError:
    bs4_enabled = False



SERVICE_NAMES     = {"spotify": "Spoofy", "lastfm": "LFM", "musicbrainz": "MB", "rym": "RYM", "metallum": "MA"}
CALLABLE_ALIASES  = {"spotify": ["spotify", "spoofy", "sp"], "lastfm": ["lastfm", "lfm", "fm"], "musicbrainz": ["musicbrainz", "mb"], "rym": ["rateyourmusic", "rym"],
                     "metallum": ["metallum", "ma", "metalarchives"]}
ERROR_COLOUR      = 0xD30000



class NowPlayingFunctions():

    #########################################################################################################
    ##                                     reading the activities                                          ##
    #########################################################################################################


    def track(service: str, artist: str, album: str, song: str, **extra) -> dict:
        data = {"service": service, "artist": utl_t.clean_text(artist or "").strip(), "album": utl_t.clean_text(album or "").strip(), "song": utl_t.clean_text(song or "").strip(),
                "url": "", "cover": "", "colour": 0x000000, "author": "", "spotify_id": "", "mbid": "", "length": 0} # (length: seconds, if the source sends it)
        data.update(extra)
        return data



    def lfm_link(artist: str, song: str = "", album: str = "") -> str:
        q = lambda s: urllib.parse.quote_plus(s.replace("\\", ""))
        if song:
            return f"https://www.last.fm/music/{q(artist)}/_/{q(song)}"
        return f"https://www.last.fm/music/{q(artist)}/{q(album)}"



    def spotify_track(member):
        for activity in getattr(member, "activities", []) or []:
            if isinstance(activity, discord.Spotify):
                return NowPlayingFunctions.track("spotify", activity.artist, activity.album, activity.title,
                    url=activity.track_url, cover=activity.album_cover_url, colour=activity.colour.value,
                    author=f"{member.display_name}'s Spoofy", spotify_id=activity.track_id, length=NowPlayingFunctions.seconds(getattr(activity, "duration", None)))
        return None



    def seconds(duration) -> float:
        """seconds of a timedelta (e.g. the duration of a Discord Spotify activity), 0 if there is none"""
        return duration.total_seconds() if isinstance(duration, datetime.timedelta) else 0



    async def save_length(data: dict) -> None:
        """saves the track length the source sent with the track (Spotify status, fake now playing lookups) for the listening time"""
        if data.get("length") and data.get("song"):
            await asyncio.to_thread(utl_mi.save_track_length, data["artist"], data["album"], data["song"], data["length"], data["service"])



    def musicbee_track(member):
        for activity in getattr(member, "activities", []) or []:
            if activity.type != discord.ActivityType.playing or getattr(activity, "name", "") != "MusicBee":
                continue
            details = str(getattr(activity, "details", "") or "")
            state   = str(getattr(activity, "state", "") or "")
            separator = " - " if " - " in details else "-"
            parts     = details.split(separator, 1)
            if "ꜰʀᴏᴍ " in state and len(parts) == 2:
                artist, song, album = parts[0], parts[1], state.split("ꜰʀᴏᴍ ", 1)[1]
            elif len(parts) == 2:
                artist, album, song = parts[0], parts[1], state
            else:
                artist, album, song = "", "", f"{details} {state}".strip()
            cover = getattr(activity, "large_image_url", None) or getattr(activity, "small_image_url", None) or ""
            data = NowPlayingFunctions.track("musicbee", artist, album, song, cover=cover, author=f"{member.display_name}'s MusicBee")
            if data["artist"] and (data["song"] or data["album"]):
                data["url"] = NowPlayingFunctions.lfm_link(data["artist"], data["song"], data["album"])
            return data
        return None



    def applemusic_track(member):
        activities = getattr(member, "activities", []) or []
        rich_presence = any(str(getattr(a, "name", "")) in ["iTunes Rich Presence for Discord", "Apple Music"] for a in activities)
        for activity in activities:
            if activity.type != discord.ActivityType.playing:
                continue
            name    = str(getattr(activity, "name", ""))
            details = str(getattr(activity, "details", "") or "")
            state   = str(getattr(activity, "state", "") or "")
            if name == "Music":
                song   = details.replace("🎶", "")
                artist = state.split("💿")[0].replace("👤", "")
                album  = state.split("💿")[1] if "💿" in state else ""
            elif name == "Apple Music":
                if " - " in details and "on " in state:
                    artist, song = details.split(" - ", 1)
                    album = state.split("on ", 1)[1]
                elif " — " in state:
                    song = details
                    artist, album = state.split(" — ", 1)
                else:
                    song, artist, album = details, state, ""
            else:
                continue

            album = album.strip()
            if len(album) > 5 and album.endswith(" - EP"):
                album = album[:-5]
            cover = getattr(activity, "large_image_url", None) or getattr(activity, "small_image_url", None) or ""
            if rich_presence:
                data = NowPlayingFunctions.track("applemusic", artist, album, song, cover=cover, colour=0xFE647B, author=f"{member.display_name}'s Apple Music")
            else:
                data = NowPlayingFunctions.track("unspecified", artist, album, song, cover=cover or "https://i.imgur.com/0Djj7I6.jpg", colour=0x808080, author=f"{member.display_name}'s unspecified player")
            term = ' '.join([data["artist"], data["album"], data["song"]])
            if rich_presence:
                data["url"] = "https://music.apple.com/us/search?term=" + urllib.parse.quote(term)
            else:
                data["url"] = "https://music.youtube.com/search?q=" + urllib.parse.quote_plus(term)
            return data
        return None



    async def current_track(ctx) -> dict:
        """track the author is listening to (Spotify, MusicBee, Apple Music or last.fm), raises ValueError if none"""
        member = ctx.author
        data   = NowPlayingFunctions.spotify_track(member) or NowPlayingFunctions.musicbee_track(member) or NowPlayingFunctions.applemusic_track(member)
        if data is None:
            try:
                data = await NowPlayingFunctions.lastfm_track(ctx, member)
            except Exception as e:
                if str(e) == "no lastfm":
                    raise ValueError(f"You haven't set your lastfm user account yet.\nUse `{ctx.bot.prfx}setfm <your username>` to do that, or provide an artist as argument.")
                raise
        data["artist"] = utl_m.first_artist(data["artist"])
        await NowPlayingFunctions.save_length(data)
        return data



    async def lastfm_track(ctx, member):
        """current/last track via last.fm API, falls back to scraping the profile page, raises ValueError('no lastfm') if no account set"""
        account = utl_m.lfm_account(member.id) # also scrobble banned users: their now playing still works, only their scrobbles aren't saved
        if account is None:
            raise ValueError("no lastfm")
        lfm_name = account[0]
        colour = member.colour.value if isinstance(member, discord.Member) else 0xFFFFFF

        api_error = None
        try:
            rjson = await utl_m.lfm_get(ctx, {'method': 'user.getRecentTracks', 'user': lfm_name, 'limit': "1"})
            tjson = utl_m.latest_track(rjson)
            recency = "current track" if str(tjson.get('@attr', {}).get('nowplaying', "")) == "true" else "last track"
            return NowPlayingFunctions.track("lastfm", tjson['artist']['#text'], tjson['album']['#text'], tjson['name'],
                url=tjson['url'], cover=tjson['image'][-1]['#text'], colour=colour,
                author=f"{lfm_name}'s {recency} on LastFM", mbid=tjson['artist'].get('mbid', ""))
        except Exception as e:
            if str(e) == "rate limit":
                raise
            api_error = e
            utl_s.debug(f"last.fm API failed ({e}), scraping profile instead")

        # the API refused or didn't answer, and the profile page didn't work either: last.fm can't be used right now
        unreachable = ValueError(f"{LFM_UNREACHABLE}, so the track of `{utl_t.clean_text(lfm_name)}` can't be shown. Please try again later.")
        if not bs4_enabled:
            if isinstance(api_error, (LastfmKeyError, LastfmUnavailable)):
                raise unreachable
            raise ValueError(f"an error occurred while trying to fetch song from {lfm_name}'s lastfm")
        try:
            response = await utl_m.web_get(f"https://www.last.fm/user/{urllib.parse.quote(lfm_name)}")
            recency  = "current track" if "/pro/modal?action=scrobbling-now-theirs" in response.text else "last track"
            soup     = BeautifulSoup(response.text.split("Recent Tracks", 1)[1], "html.parser")
            image    = soup.find("img")
            link     = soup.find('a', attrs={"data-track-url": True})
            cover    = str(image['src']).replace("u/64s/", "u/500x500/")
            return NowPlayingFunctions.track("lastfm", link['data-artist-name'], html.unescape(image['alt']), link['data-track-name'],
                url="https://www.last.fm" + link['data-track-url'], cover=cover, colour=colour, author=f"{lfm_name}'s {recency} on LastFM")
        except Exception as e:
            utl_s.debug(f"Error while scraping last.fm profile of {lfm_name}: {e}")
            if isinstance(api_error, (LastfmKeyError, LastfmUnavailable)):
                raise unreachable
            raise ValueError(f"an error occurred while trying to fetch song from {lfm_name}'s lastfm")



    #########################################################################################################
    ##                                           covers                                                    ##
    #########################################################################################################


    async def applemusic_cover(ctx, data: dict) -> str:
        if not bs4_enabled or not await utl_d.cooldown_check(ctx, "applemusic", notify=False):
            return ""
        try:
            term = ' '.join(''.join(c for c in s if c.isalnum() or c == " ") for s in [data["artist"], data["album"], data["song"]])
            response = await utl_m.web_get(f"https://music.apple.com/us/search?term={urllib.parse.quote(term)}")
            soup = BeautifulSoup(response.text, "html.parser")
            for div in soup.find_all("div"):
                if not str((div.get("class") or [""])[0]).startswith("shelf-grid__body"):
                    continue
                texts = [utl_s.alphanum(a.getText().split("(")[0]) for a in div.find_all("a")]
                if utl_s.alphanum(data["album"]) in texts and utl_s.alphanum(data["artist"]) in texts:
                    for source in div.find_all("source"):
                        for pic in str(source.get("srcset")).replace(",", " ").split():
                            if pic.startswith("https://") and pic.endswith((".jpg", ".png", ".webp")):
                                return pic
        except Exception as e:
            utl_s.debug(f"Error while trying to fetch album cover from Apple Music: {e}")
        return ""



    #########################################################################################################
    ##                                       tag sources                                                   ##
    #########################################################################################################


    def spotify_search_track_id(sp, artist: str, album: str, song: str) -> str:
        """best matching spotify track ID (album match > album without brackets > track and artist(s))"""
        def cut(s: str) -> str:
            for char in ["(", "[", "{", ","]:
                s = s.split(char)[0]
            return utl_s.alphanum(s)

        items = sp.search(q=f"artist:{artist} track:{song}", type="track", limit=10)['tracks']['items']
        if not items:
            return ""
        for item in items:
            if utl_s.alphanum(item['album']['name']) == utl_s.alphanum(album):
                return item['id']
        for item in items:
            if cut(item['album']['name']) and cut(item['album']['name']) == cut(album):
                return item['id']
        first = items[0]
        found_artists = [utl_s.alphanum(a['name']) for a in first['artists']]
        if cut(first['name']) and cut(first['name']) == cut(song) and all(utl_s.alphanum(a) in found_artists for a in artist.split(";")):
            return first['id']
        return ""



    def spotify_info(data: dict, genres: bool) -> tuple[list[str], str]:
        """(genre tags, artist ID) via spotify API, the artist's genres are saved in fm.db"""
        sp = utl_m.spotify_client()
        if sp is None:
            return [], ""
        track_id = data["spotify_id"] or NowPlayingFunctions.spotify_search_track_id(sp, data["artist"], data["album"], data["song"])
        if not track_id:
            return [], ""
        track = sp.track(f"spotify:track:{track_id}")
        if not data.get("length"): # (the Spotify status already sent it)
            utl_mi.save_track_length(data["artist"], data["album"] or (track.get("album") or {}).get("name", ""), data["song"], utl_s.force_integer(track.get("duration_ms")) / 1000, "spotify")
        artist_id = track["artists"][0]["id"]
        if not genres:
            return [], artist_id
        artist = sp.artist(artist_id)
        album  = sp.album(track["album"]["id"])
        utl_mi.save_spotify_artist(utl_m.first_artist(data["artist"]), artist)
        return list(dict.fromkeys(artist.get("genres", []) + album.get("genres", []))), artist_id



    async def spotify_monthly_listeners(artist_id: str) -> str:
        if not artist_id:
            return ""
        try:
            response = await utl_m.web_get(f"https://open.spotify.com/artist/{artist_id}")
            text = response.text
            for marker in ['"monthly-listeners-label">', 'ata-encore-id="text">']:
                if marker in text and " monthly listeners" in text.split(marker, 1)[1]:
                    return text.split(marker, 1)[1].split(" monthly listeners")[0].strip()
            if " monthly listeners" in text:
                return text.split(" monthly listeners")[0].split()[-1].split(">")[-1]
        except Exception as e:
            utl_s.debug(f"Error while fetching spotify monthly listeners: {e}")
        return ""



    async def lastfm_artist_info(ctx, data: dict, cooldown: bool) -> tuple[str, str, list[str], bool]:
        """(listeners, total plays, tags, scraped) of the artist via API or web scraping"""
        artist = utl_m.first_artist(data["artist"])
        try:
            payload = {'method': 'artist.getInfo'}
            if data["mbid"]:
                payload['mbid'] = data["mbid"]
            else:
                payload['artist'] = artist
            rjson = await utl_m.lfm_get(ctx, payload, cooldown, notify=False)
            info  = rjson['artist']
            tags  = utl_mi.clean_lastfm_tags(artist, utl_mi.lastfm_tag_names(info))
            return str(info['stats']['listeners']), str(info['stats']['playcount']), tags, False
        except Exception as e:
            if str(e) == "rate limit":
                return "", "", [], False
            utl_s.debug(f"last.fm API artist info failed ({e}), scraping instead")

        if not bs4_enabled:
            return "", "", [], True
        try:
            response = await utl_m.web_get(f"https://www.last.fm/music/{urllib.parse.quote_plus(artist)}")
            soup = BeautifulSoup(response.text, "html.parser")
            counters = [abbr.get_text().strip() for abbr in soup.find_all('abbr') if "counter" in ' '.join(abbr.get('class') or [])]
            tags = []
            for ul in soup.find_all('ul'):
                if str((ul.get("class") or [""])[0]).startswith("tags-list"):
                    tags = utl_mi.clean_lastfm_tags(artist, [a.getText().strip() for a in ul.find_all("a")])
                    break
            return (counters[0] if counters else ""), (counters[1] if len(counters) > 1 else ""), tags, True
        except Exception as e:
            utl_s.debug(f"Error while scraping last.fm artist page: {e}")
            return "", "", [], True



    async def musicbrainz_info(ctx, data: dict, year: bool, area: bool, tags: bool) -> tuple[list[str], str, str]:
        """(genre tags, year, area flag) from musicbrainz (the artist page is saved: genres and area)"""
        headers = utl_mi.musicbrainz_headers(ctx.bot)
        plain   = utl_mi.musicbrainz_query_text
        artist, album, song = utl_m.first_artist(data["artist"]), data["album"], data["song"]
        mbid, found_year, found_area, found_tags = data["mbid"], "", "", []

        try:
            if year or not mbid:
                if song:
                    url, entity = "https://musicbrainz.org/ws/2/recording", "recordings"
                    query = f'recording:"{plain(song)}" AND artist:"{plain(artist)}"' + (f' AND release:"{plain(album)}"' if album else "")
                elif album:
                    url, entity = "https://musicbrainz.org/ws/2/release-group", "release-groups"
                    query = f'releasegroup:"{plain(album)}" AND artist:"{plain(artist)}"'
                else:
                    return [], "", ""
                response = await utl_m.web_get(url, headers, {"fmt": "json", "query": query})
                result = response.json()[entity][0]
                found_artist = result['artist-credit'][0]['artist']
                if not mbid and utl_s.alphanum(found_artist.get('name', "")) == utl_s.alphanum(artist): # the top search result might be another artist
                    mbid = found_artist['id']
                if mbid == found_artist['id'] and year:
                    found_year = str(result.get('first-release-date', "")).split("-")[0]
                if entity == "recordings" and utl_m.track_key(result.get('title', "")) == utl_m.track_key(song) and utl_mi.same_name(found_artist.get('name', ""), artist):
                    await asyncio.to_thread(utl_mi.save_track_length, artist, album, song, utl_s.force_integer(result.get('length')) / 1000, "musicbrainz")

            if (area or tags) and mbid:
                page_tags, area_name = await utl_mi.musicbrainz_artist_page(ctx.bot, artist, mbid)
                found_area = utl_geo.flag(area_name) if area else ""
                found_tags = page_tags if tags else []
        except Exception as e:
            utl_s.debug(f"Error while fetching musicbrainz info: {e}")
        return found_tags, found_year, found_area



    #########################################################################################################
    ##                                         tag footer                                                  ##
    #########################################################################################################


    def parse_called_services(args: list[str]) -> list[str]:
        """services given after 'get:' or 'call:', e.g. -npx get: mb lfm"""
        words = [a.lower() for a in ' '.join(args).replace(",", " ").replace(";", " ").replace("|", " ").split()]
        for marker in ["get:", "call:"]:
            if marker in words:
                called = words[words.index(marker) + 1:]
                return [service for service, aliases in CALLABLE_ALIASES.items() if any(a in called for a in aliases)]
        return []



    def is_active(value: int, service: str, np_service: str, called: list[str]) -> bool:
        return value == 1 or (value in [0, 2] and service == np_service) or (value == 3 and service in called)



    async def user_stats(ctx, member, data: dict, settings: dict) -> str:
        """own plays of artist/album/track, server rank and crown"""
        lfm_name, status = utl_m.get_lfm(member.id)
        if lfm_name is None:
            return ""

        artist_key = utl_m.artist_key(utl_m.first_artist(data["artist"]))
        parts = []
        # (database queries outside the event loop, as in the other scrobble commands)
        artist_plays = album_plays = track_plays = None
        if settings["artist_scrobbles"] == 1:
            artist_plays = await asyncio.to_thread(utl_m.plays, lfm_name, artist_key)
        if settings["album_scrobbles"] == 1 and data["album"]:
            album_plays = await asyncio.to_thread(utl_m.plays, lfm_name, artist_key, utl_m.album_key(data["album"]))
        if settings["track_scrobbles"] == 1 and data["song"]:
            track_plays = await asyncio.to_thread(utl_m.plays, lfm_name, artist_key, None, utl_m.track_key(data["song"]))

        if artist_plays is not None:
            parts.append(f"{artist_plays:,} artist play{'' if artist_plays == 1 else 's'}")
            details = [f"{label}: {count:,}" for label, count in [("album", album_plays), ("track", track_plays)] if count is not None]
            if details:
                parts.append(f"({', '.join(details)})")
        else:
            for label, count in [("album", album_plays), ("track", track_plays)]:
                if count is not None:
                    parts.append(f"{count:,} {label} play{'' if count == 1 else 's'}")

        line = ' '.join(parts)
        if ctx.guild is None:
            return line

        # server stats
        crown_text = ""
        if settings["server_crown"] in [1, 2] and not status.startswith(("wk_banned", "crown_banned")):
            holder, _, count = await asyncio.to_thread(utl_m.crown_row, ctx.guild.id, artist_key) or (None, None, None)
            emoji = utl_g.emoji("crown")
            if not emoji or emoji.startswith("<"):
                emoji = "♕"
            if holder and holder.lower() == lfm_name.lower():
                line = f"{emoji} {line}".strip()
            elif holder and settings["server_crown"] == 1 and count:
                crown_text = f"{emoji}{count:,} ({utl_m.lfm_to_member_name(ctx.guild, holder)})"

        rank_text, server_plays = "", ""
        if settings["server_rank"] == 1 or settings["server_artistplays"] == 1:
            ranking = await asyncio.to_thread(utl_m.server_ranking, ctx.guild, artist_key)
            if settings["server_rank"] == 1 and ranking:
                position  = next((i for i, row in enumerate(ranking, start=1) if row[0].lower() == lfm_name.lower()), None)
                rank_text = f"[{utl_s.ordinal(position)}/{len(ranking)}]" if position else f"server listeners: {len(ranking)}"
            if settings["server_artistplays"] == 1 and ranking:
                server_plays = f"{utl_s.shortnum(sum(row[2] for row in ranking))} server plays"

        if crown_text:
            # someone else holds the crown: second line with rank and crown
            server_line = [f"server rank: {rank_text.strip('[]')}" if rank_text.startswith("[") else rank_text, server_plays, crown_text]
            return '\n'.join(x for x in [line, TAG_SEPARATOR.join(x for x in server_line if x)] if x)
        line = ' '.join(x for x in [line, rank_text] if x)
        return TAG_SEPARATOR.join(x for x in [line, server_plays] if x)



    async def tag_footer(ctx, member, data: dict, settings: dict, called: list[str]) -> str:
        np_service  = data["service"]
        unwanted    = utl_m.tag_bans() # (prepared once for all sources)
        redundancy  = settings["redundancy_filter"] == 1
        genre_tags  = {} # service -> list
        listener    = []
        art_info    = []
        scraped_lfm = False
        lfm_tags    = None  # tags of the first last.fm request, reused for the substitute step
        skipped     = False # a source was left out because of its cooldown

        def active(name: str) -> bool:
            return NowPlayingFunctions.is_active(settings[name], name.split("_")[0], np_service, called)

        def clean(tags: list[str]) -> list[str]:
            tags = utl_m.filter_genre_tags(tags, unwanted)
            return utl_m.filter_redundancies(tags) if redundancy and len(tags) > 1 else tags

        async def allowed(service: str) -> bool:
            """cooldown check without message, remembers if a source had to be skipped"""
            nonlocal skipped
            if await utl_d.cooldown_check(ctx, service, notify=False):
                return True
            skipped = True
            return False

        async def lastfm_info():
            """(listeners, plays, tags) of the artist, None if skipped because of the cooldown (the now playing request itself already went through it)"""
            nonlocal lfm_tags, scraped_lfm
            if np_service != "lastfm" and not await allowed("lastfm"):
                return None
            listeners, plays, tags, scraped_lfm = await NowPlayingFunctions.lastfm_artist_info(ctx, data, False)
            lfm_tags = tags
            if listeners or tags: # (the lookup went through: saved also without tags, it counts as tried)
                await asyncio.to_thread(utl_mi.save_lastfm_tags, utl_m.first_artist(data["artist"]), tags)
            return listeners, plays, tags

        # SPOTIFY
        if active("spotify_genretags") or active("spotify_monthlylisteners"):
            if np_service == "spotify" or await allowed("spotify"):
                try:
                    tags, artist_id = await asyncio.to_thread(NowPlayingFunctions.spotify_info, data, active("spotify_genretags"))
                    if tags:
                        genre_tags["spotify"] = clean(tags)
                    if active("spotify_monthlylisteners"):
                        listeners = await NowPlayingFunctions.spotify_monthly_listeners(artist_id)
                        if listeners:
                            listener.append(f"{listeners} monthly {'spoofy ' if np_service != 'spotify' else ''}listeners")
                except Exception as e:
                    utl_s.debug(f"Error while fetching spotify tags: {e}")

        # LAST.FM
        if active("lastfm_tags") or active("lastfm_listeners") or active("lastfm_total_artistplays"):
            info = await lastfm_info()
            if info is not None:
                listeners, plays, tags = info
                if active("lastfm_listeners") and listeners:
                    listener.append(f"{utl_s.shortnum(listeners)} lfm listeners")
                if active("lastfm_total_artistplays") and plays:
                    listener.append(f"{utl_s.shortnum(plays)} total scrobbles")
                if active("lastfm_tags") and tags:
                    genre_tags["lastfm"] = clean(tags)

        # MUSICBRAINZ
        if active("musicbrainz_tags") or active("musicbrainz_date") or active("musicbrainz_area"):
            if await allowed("musicbrainz"):
                tags, year, area = await NowPlayingFunctions.musicbrainz_info(ctx, data, active("musicbrainz_date"), active("musicbrainz_area"), active("musicbrainz_tags"))
                if tags and active("musicbrainz_tags"):
                    genre_tags["musicbrainz"] = clean(tags)
                art_info += [x for x in [area, year] if x]

        # METAL ARCHIVES (saved tags of matched bands, no request)
        if active("metallum_tags"):
            tags = await asyncio.to_thread(utl_ma.saved_tags, utl_m.first_artist(data["artist"]))
            if tags:
                genre_tags["metallum"] = clean(tags)

        # SUBSTITUTES (if no genre tags were found; Metal Archives first: saved, no request)
        if not any(genre_tags.values()):
            for name in ["metallum_tags", "lastfm_tags", "musicbrainz_tags", "spotify_genretags"]:
                service = name.split("_")[0]
                if settings[name] != 2 or active(name):
                    continue
                try:
                    if service == "metallum":
                        tags = await asyncio.to_thread(utl_ma.saved_tags, utl_m.first_artist(data["artist"]))
                    elif service == "lastfm":
                        if lfm_tags is None: # not asked yet (e.g. only shown as substitute)
                            info = await lastfm_info()
                            tags = info[2] if info is not None else []
                        else:
                            tags = lfm_tags
                    elif service == "musicbrainz":
                        tags = (await NowPlayingFunctions.musicbrainz_info(ctx, data, False, False, True))[0] if await allowed("musicbrainz") else []
                    else:
                        tags = (await asyncio.to_thread(NowPlayingFunctions.spotify_info, data, True))[0] if await allowed("spotify") else []
                except Exception as e:
                    utl_s.debug(f"Error while fetching substitute tags from {service}: {e}")
                    tags = []
                if clean(tags):
                    genre_tags[service] = clean(tags)
                    break

        # GENRE TAG TEXT
        genre_tags = {service: tags for service, tags in genre_tags.items() if tags}
        if len(genre_tags) > 1 or (len(genre_tags) == 1 and np_service not in genre_tags):
            genre_text = '\n'.join(f"{SERVICE_NAMES[service]}{'*' if service == 'lastfm' and scraped_lfm else ''}: {TAG_SEPARATOR.join(tags)}" for service, tags in genre_tags.items())
        else:
            genre_text = '\n'.join(TAG_SEPARATOR.join(tags) for tags in genre_tags.values())
        looked_for_tags = any(active(name) or settings[name] == 2 for name in ["spotify_genretags", "lastfm_tags", "musicbrainz_tags", "metallum_tags"])
        if genre_text == "" and looked_for_tags:
            genre_text = "genre tags skipped (cooldown)" if skipped else "no genre tags found"

        stats  = await NowPlayingFunctions.user_stats(ctx, member, data, settings)
        footer = '\n'.join(part for part in [stats, TAG_SEPARATOR.join(listener + art_info), genre_text] if part.strip())
        return utl_s.shorten(footer, 2048)



    #########################################################################################################
    ##                                          sending                                                    ##
    #########################################################################################################


    async def build_embed(ctx, member, data: dict, show_tags: bool, custom: bool, called: list[str]):
        await NowPlayingFunctions.save_length(data)
        description = f"[{data['song']}]({data['url']})" if data["url"] and data["song"] else (data["song"] or "")
        description += f"\nby **{data['artist']}**" + (f" | {data['album']}" if data["album"] else "")
        embed = discord.Embed(description=description.strip()[:4096], color=data["colour"])
        embed.set_author(name=data["author"][:256], icon_url=member.display_avatar.url)

        # cover: player image, or for last.fm without cover the database/default image
        cover = data["cover"]
        if data["service"] == "applemusic":
            cover = await NowPlayingFunctions.applemusic_cover(ctx, data) or cover or "https://i.imgur.com/4Ims0Ed.png"
        if data["service"] == "lastfm" and utl_m.is_placeholder_image(cover):
            cover = utl_m.database_cover(data["artist"], data["album"]) or cover
        cover = utl_m.thumbnail_cover(data["artist"], data["album"], cover)
        if cover:
            embed.set_thumbnail(url=cover)

        if show_tags:
            try:
                async with ctx.typing():
                    settings = utl_m.get_tag_settings(ctx.author.id, custom)
                    footer   = await NowPlayingFunctions.tag_footer(ctx, member, data, settings, called)
                if footer:
                    embed.set_footer(text=footer)
            except Exception as e:
                utl_s.debug(f"Error while fetching tags: {e}")
        return embed



    async def add_np_reactions(ctx, message, member) -> None:
        """reactions the user chose for their now playing embeds (only on own now playing)"""
        if ctx.author.id != member.id:
            return
        conU = sqlite3.connect('databases/userdata.db')
        curU = conU.cursor()
        found = curU.execute("SELECT emoji1, emoji2, emoji3, emoji4, emoji5 FROM np_reactions WHERE user_id = ?", (member.id,)).fetchone()
        if found is None:
            return
        usable = [str(e) for e in ctx.bot.emojis]
        for emoji in found:
            emoji = str(emoji or "").strip()
            if emoji and (is_emoji(emoji) or emoji in usable):
                try:
                    await message.add_reaction(emoji)
                    await asyncio.sleep(0.5)
                except Exception as e:
                    utl_s.debug(f"Error while trying to add np reaction: {e}")



    async def error_embed(ctx, text: str, footer: str = "") -> None:
        embed = discord.Embed(description=f"{utl_g.emoji('attention')} {text}"[:4096], color=ERROR_COLOUR)
        if footer.strip():
            embed.set_footer(text=footer.strip())
        await ctx.send(embed=embed)



    async def now_playing(ctx, args: list[str], source: str, show_tags: bool = True, custom: bool = False) -> None:
        """source: 'spotify', 'musicbee', 'applemusic', 'lastfm' or 'any' (first one found in that order)"""
        member, _, rest = utl_d.fetch_member_and_colour(ctx, args)
        called  = NowPlayingFunctions.parse_called_services(rest)
        prefix  = ctx.bot.prfx
        own     = member.id == ctx.author.id
        data    = None
        lfm_error = None

        readers = {"spotify": NowPlayingFunctions.spotify_track, "musicbee": NowPlayingFunctions.musicbee_track, "applemusic": NowPlayingFunctions.applemusic_track}
        for name in (["spotify", "musicbee", "applemusic"] if source == "any" else [source]):
            if name in readers:
                data = readers[name](member)
                if data is not None:
                    break
        if data is None and source in ["lastfm", "any"]:
            try:
                data = await NowPlayingFunctions.lastfm_track(ctx, member)
            except Exception as e:
                lfm_error = str(e)

        if data is None:
            names = {"spotify": ("Spoofy", "🔇", "Spotify"), "musicbee": ("MusicBee", "🐝", "MusicBee"), "applemusic": ("Apple Music", "🍏", "Apple Music")}
            if source in names:
                label, icon, app = names[source]
                footer = f"Make sure to check that your {app} is properly connected to Discord, and that your status is not set to 'invisible'." if own else f"{member.name} is either not using {app} at the moment, it's not properly connected to discord or their status is set to 'invisible'."
                await NowPlayingFunctions.error_embed(ctx, f"No {label} status found {icon}", footer)
            elif lfm_error == "rate limit":
                return # cooldown message was already sent
            elif (source == "lastfm" and lfm_error != "no lastfm") or (lfm_error or "").startswith(LFM_UNREACHABLE):
                await NowPlayingFunctions.error_embed(ctx, lfm_error or "Error while fetching last.fm data.")
            elif source == "lastfm":
                await NowPlayingFunctions.error_embed(ctx, f"No lastfm name set for {member.mention}", f"Use '{prefix}setfm <username>' to set your lastfm username.")
            else:
                await NowPlayingFunctions.error_embed(ctx, f"No played music found {utl_g.emoji('disappointed')}", f"Use '{prefix}setfm <username>' to set your lastfm username to display your current/last track on LFM." if own else "")
            return

        embed   = await NowPlayingFunctions.build_embed(ctx, member, data, show_tags, custom, called)
        message = await ctx.send(embed=embed)
        await NowPlayingFunctions.add_np_reactions(ctx, message, member)

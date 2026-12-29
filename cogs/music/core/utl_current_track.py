import asyncio
import datetime
import discord
import html
import urllib.parse

from cogs.music.core.utl_music      import MusicUtils          as utl_m
from cogs.music.core.utl_music      import LFM_UNREACHABLE, LastfmKeyError, LastfmUnavailable
from cogs.music.core.utl_music_info import MusicInfoUtils      as utl_mi
from cogs.utils.utl_simple          import SimpleUtils         as utl_s
from cogs.utils.utl_trans           import TransformationUtils as utl_t

try:
    from bs4 import BeautifulSoup
    bs4_enabled = True
except ImportError:
    bs4_enabled = False

# CURRENT TRACK of a member: from their activities (Spotify, MusicBee, Apple Music) or last.fm



class CurrentTrackUtils():

    #########################################################################################################
    ##                                              activities                                             ##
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
                return CurrentTrackUtils.track("spotify", activity.artist, activity.album, activity.title,
                    url=activity.track_url, cover=activity.album_cover_url, colour=activity.colour.value,
                    author=f"{member.display_name}'s Spoofy", spotify_id=activity.track_id, length=CurrentTrackUtils.seconds(getattr(activity, "duration", None)))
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
            data = CurrentTrackUtils.track("musicbee", artist, album, song, cover=cover, author=f"{member.display_name}'s MusicBee")
            if data["artist"] and (data["song"] or data["album"]):
                data["url"] = CurrentTrackUtils.lfm_link(data["artist"], data["song"], data["album"])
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
                data = CurrentTrackUtils.track("applemusic", artist, album, song, cover=cover, colour=0xFE647B, author=f"{member.display_name}'s Apple Music")
            else:
                data = CurrentTrackUtils.track("unspecified", artist, album, song, cover=cover or "https://i.imgur.com/0Djj7I6.jpg", colour=0x808080, author=f"{member.display_name}'s unspecified player")
            term = ' '.join([data["artist"], data["album"], data["song"]])
            if rich_presence:
                data["url"] = "https://music.apple.com/us/search?term=" + urllib.parse.quote(term)
            else:
                data["url"] = "https://music.youtube.com/search?q=" + urllib.parse.quote_plus(term)
            return data
        return None



    #########################################################################################################
    ##                                            current track                                            ##
    #########################################################################################################


    async def current_track(ctx) -> dict:
        """track the author is listening to (Spotify, MusicBee, Apple Music or last.fm), raises ValueError if none"""
        member = ctx.author
        data   = CurrentTrackUtils.spotify_track(member) or CurrentTrackUtils.musicbee_track(member) or CurrentTrackUtils.applemusic_track(member)
        if data is None:
            try:
                data = await CurrentTrackUtils.lastfm_track(ctx, member)
            except Exception as e:
                if str(e) == "no lastfm":
                    raise ValueError(f"You haven't set your lastfm user account yet.\nUse `{ctx.bot.prfx}setfm <your username>` to do that, or provide an artist as argument.")
                raise
        data["artist"] = utl_m.first_artist(data["artist"])
        await CurrentTrackUtils.save_length(data)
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
            return CurrentTrackUtils.track("lastfm", tjson['artist']['#text'], tjson['album']['#text'], tjson['name'],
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
            return CurrentTrackUtils.track("lastfm", link['data-artist-name'], html.unescape(image['alt']), link['data-track-name'],
                url="https://www.last.fm" + link['data-track-url'], cover=cover, colour=colour, author=f"{lfm_name}'s {recency} on LastFM")
        except Exception as e:
            utl_s.debug(f"Error while scraping last.fm profile of {lfm_name}: {e}")
            if isinstance(api_error, (LastfmKeyError, LastfmUnavailable)):
                raise unreachable
            raise ValueError(f"an error occurred while trying to fetch song from {lfm_name}'s lastfm")

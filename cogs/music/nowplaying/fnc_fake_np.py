import asyncio
import discord

from cogs.general.fnc_websearch           import WebSearchFunctions
from cogs.music.core.utl_current_track    import CurrentTrackUtils   as utl_ct
from cogs.music.core.utl_music            import MusicUtils          as utl_m
from cogs.music.core.utl_music_info       import MusicInfoUtils      as utl_mi
from cogs.music.nowplaying.fnc_nowplaying import NowPlayingFunctions as fnc_np
from cogs.utils.utl_discord               import DiscordUtils        as utl_d
from cogs.utils.utl_simple                import SimpleUtils         as utl_s

# FAKE NOW PLAYING: a now playing embed of any track the user writes, completed with last.fm, MusicBrainz or Spotify



class FakeNpFunctions():

    #########################################################################################################
    ##                                           fake now playing                                          ##
    #########################################################################################################


    async def fake_now_playing(ctx, text: str, show_tags: bool, custom: bool) -> None:
        text = text.strip()
        if " - " in text:
            artist, _, song = text.partition(" - ")
        elif "-" in text:
            artist, _, song = text.partition("-")
        else:
            await ctx.send(f"Error: Could not parse artist and track. Please use a hyphen as separator, i.e. `{ctx.bot.prfx}fnp artist name - track name`.")
            return

        artist, song = artist.strip(), song.strip()
        colour = ctx.author.colour.value if isinstance(ctx.author, discord.Member) else 0xFFFFFF
        author = f"{ctx.author.display_name}'s fakenowplaying"
        async with ctx.typing():
            try:
                rjson = await utl_m.lfm_get(ctx, {'method': 'track.getInfo', 'track': song, 'artist': artist})
                info  = rjson['track']
                album = info.get('album', {}) or {}
                cover = (album.get('image') or [{}])[-1].get('#text', "")
                data  = utl_ct.track("lastfm", info['artist']['name'], album.get('title', ""), info['name'],
                            url=info['url'], cover=cover, colour=colour, author=author, mbid=info['artist'].get('mbid', ""), length=utl_s.force_integer(info.get('duration')) / 1000)
            except Exception as e:
                if str(e) == "rate limit":
                    return
                # last.fm doesn't know the track or can't be asked (no key, refused, not reachable): the other sources
                utl_s.debug(f"last.fm track.getInfo failed for fake now playing ({e}), trying other sources")
                data = await FakeNpFunctions.fake_track_elsewhere(ctx, artist, song, colour=colour, author=author)

            # nobody knows the track: as written, with the first image of a google search as cover
            no_info = data is None
            if no_info:
                cover = await WebSearchFunctions.google_image(ctx, f"{artist} {song} cover")
                data  = utl_ct.track("lastfm", artist, "", song, url=utl_ct.lfm_link(artist, song), cover=cover, colour=colour, author=author)

        embed = await fnc_np.build_embed(ctx, ctx.author, data, show_tags, custom, []) # tries database cover if last.fm has none
        if embed.thumbnail is None or not embed.thumbnail.url:
            embed.set_thumbnail(url="https://i.imgur.com/0Djj7I6.jpeg")
        if no_info:
            footer = getattr(embed.footer, "text", None) or ""
            embed.set_footer(text=utl_s.shorten('\n'.join(x for x in ["no info found", footer] if x), 2048))
        message = await ctx.send(embed=embed)
        await fnc_np.add_np_reactions(ctx, message, ctx.author)



    async def fake_track_elsewhere(ctx, artist: str, song: str, **extra) -> dict:
        """track data for fake now playing when last.fm can't give it: the bot's scrobbles, MusicBrainz, Spotify (in this order),
        None if none of them knows the track (extra: colour and author of the embed)"""
        stored = await asyncio.to_thread(utl_m.stored_track, artist, song)
        if stored is not None:
            artist_full, album, song_full = stored
            cover = await asyncio.to_thread(utl_m.database_cover, artist_full, album, True) if album else ""
            return utl_ct.track("lastfm", artist_full, album, song_full, url=utl_ct.lfm_link(artist_full, song_full), cover=cover, **extra)

        for service, lookup in [("musicbrainz", FakeNpFunctions.fake_track_musicbrainz), ("spotify", FakeNpFunctions.fake_track_spotify)]:
            if not await utl_d.cooldown_check(ctx, service, notify=False):
                utl_s.debug(f"fake now playing: {service} skipped (cooldown)")
                continue
            try:
                data = await lookup(ctx, artist, song, **extra)
            except Exception as e:
                utl_s.debug(f"Error while looking up {artist} - {song} on {service}: {e}")
                continue
            if data is not None:
                return data
        return None



    def same_track(found_title: str, found_credits: list[str], artist: str, song: str) -> str:
        """the credited artist name matching the given artist if the found track is the given one, otherwise None"""
        if utl_m.track_key(found_title) != utl_m.track_key(song):
            return None
        return next((name for name in found_credits if utl_mi.same_name(name, artist)), None)



    async def fake_track_musicbrainz(ctx, artist: str, song: str, **extra) -> dict:
        """recording search (only one with this title by this artist counts), album: an official album release where possible, cover from the Cover Art Archive"""
        plain = utl_mi.musicbrainz_query_text
        rjson = await utl_mi.musicbrainz_get(ctx.bot, "recording", {"query": f'recording:"{plain(song)}" AND artist:"{plain(artist)}"', "limit": 10})
        for recording in rjson.get("recordings") or []:
            credits = [(c.get("name") or (c.get("artist") or {}).get("name", ""), (c.get("artist") or {}).get("id", "")) for c in recording.get("artist-credit") or []]
            artist_full = FakeNpFunctions.same_track(recording.get("title", ""), [name for name, _ in credits], artist, song)
            if artist_full is None:
                continue
            mbid    = next(artist_id for name, artist_id in credits if name == artist_full)
            release = FakeNpFunctions.musicbrainz_main_release(recording.get("releases") or [])
            album   = str(release.get("title") or "") if release else ""
            group   = ((release or {}).get("release-group") or {}).get("id", "")
            cover   = await FakeNpFunctions.coverart(ctx.bot, group) if group else ""
            if not cover and album:
                cover = await asyncio.to_thread(utl_m.database_cover, artist_full, album, True)
            return utl_ct.track("musicbrainz", artist_full, album, recording.get("title") or song, url=f"https://musicbrainz.org/recording/{recording['id']}",
                                cover=cover, mbid=mbid, length=utl_s.force_integer(recording.get("length")) / 1000, **extra)
        return None



    def musicbrainz_main_release(releases: list[dict]) -> dict:
        """official before others, albums before other types, without secondary types (live, compilation...) first, then the oldest"""
        def rank(release: dict) -> tuple:
            group = release.get("release-group") or {}
            return (release.get("status") != "Official", group.get("primary-type") != "Album", bool(group.get("secondary-types")), release.get("date") or "9999")
        return min(releases, key=rank) if releases else None



    async def coverart(bot, group_id: str) -> str:
        """front cover of a MusicBrainz release group from the Cover Art Archive, empty string if there is none"""
        try:
            response = await utl_m.web_get(f"https://coverartarchive.org/release-group/{group_id}", utl_mi.musicbrainz_headers(bot))
            if response.status_code != 200: # (404: no cover)
                return ""
            images = response.json().get("images") or []
            image  = next((i for i in images if i.get("front")), images[0] if images else None)
            if image is None:
                return ""
            thumbnails = image.get("thumbnails") or {}
            url = str(thumbnails.get("500") or thumbnails.get("large") or image.get("image") or "")
            return url.replace("http://", "https://", 1)
        except Exception as e:
            utl_s.debug(f"Error while fetching a cover from the Cover Art Archive: {e}")
            return ""



    async def fake_track_spotify(ctx, artist: str, song: str, **extra) -> dict:
        """track search (only one with this title by this artist counts)"""
        def search():
            sp = utl_m.spotify_client()
            if sp is None:
                return None
            for item in sp.search(q=f"artist:{artist} track:{song}", type="track", limit=10)['tracks']['items']:
                artist_full = FakeNpFunctions.same_track(item['name'], [a['name'] for a in item['artists']], artist, song)
                if artist_full is None:
                    continue
                images = item['album'].get('images') or []
                return utl_ct.track("spotify", artist_full, item['album']['name'], item['name'], url=(item.get('external_urls') or {}).get('spotify', ""),
                                    cover=images[0]['url'] if images else "", spotify_id=item['id'], length=utl_s.force_integer(item.get('duration_ms')) / 1000, **extra)
            return None
        return await asyncio.to_thread(search)

import asyncio
import discord
import sqlite3
import urllib.parse

from cogs.music.core.utl_current_track import CurrentTrackUtils   as utl_ct
from cogs.music.core.utl_music         import MusicUtils          as utl_m
from cogs.music.core.utl_music         import TAG_SEPARATOR, LFM_UNREACHABLE
from cogs.music.core.utl_music_info    import MusicInfoUtils      as utl_mi
from cogs.music.external.utl_metallum  import MetallumUtils       as utl_ma
from cogs.music.nowplaying.fnc_ratings import RatingFunctions     as fnc_ra
from cogs.utils.utl_discord            import DiscordUtils        as utl_d
from cogs.utils.utl_general            import GeneralUtils        as utl_g
from cogs.utils.utl_geo                import GeoUtils            as utl_geo
from cogs.utils.utl_simple             import SimpleUtils         as utl_s
from cogs.utils.utl_simple             import is_emoji
from cogs.utils.utl_trans              import TransformationUtils as utl_t

try:
    from bs4 import BeautifulSoup
    bs4_enabled = True
except ImportError:
    bs4_enabled = False



SERVICE_NAMES     = {"spotify": "Spoofy", "lastfm": "LFM", "musicbrainz": "MB", "metallum": "MA"}
CALLABLE_ALIASES  = {"spotify": ["spotify", "spoofy", "sp"], "lastfm": ["lastfm", "lfm", "fm"], "musicbrainz": ["musicbrainz", "mb"],
                     "metallum": ["metallum", "ma", "metalarchives"]}
ERROR_COLOUR      = 0xD30000



class NowPlayingFunctions():

    #########################################################################################################
    ##                                           covers                                                    ##
    #########################################################################################################


    async def itunes_search(data: dict) -> tuple[str, str]:
        """(cover url, Apple Music link of the song) from the iTunes search, only of the same artist and album (without album: same artist and song), '' if not found"""
        def key(name) -> str:
            name = str(name or "").lower().removesuffix(" - ep").removesuffix(" - single")
            return utl_s.alphanum(name) or name.strip() # (names without letters and digits, e.g. '!!!')

        try:
            term     = ' '.join(s for s in [data["artist"], data["album"], data["song"]] if s)
            response = await utl_m.web_get("https://itunes.apple.com/search", params={"term": term, "entity": "song", "limit": 25})
            results  = [r for r in response.json()["results"] if key(r.get("artistName")) == key(data["artist"]) and r.get("artworkUrl100")]
            songs    = [r for r in results if key(r.get("trackName")) == key(data["song"])]
            if data["album"]:
                results, songs = [[r for r in found if key(r.get("collectionName")) == key(data["album"])] for found in (results, songs)]
                found = (songs or results)[:1]
            else:
                found = songs[:1]
            if found:
                return found[0]["artworkUrl100"].replace("/100x100bb", "/600x600bb"), str(found[0].get("trackViewUrl") or "") if songs else ""
        except Exception as e:
            utl_s.debug(f"Error while searching iTunes: {e}")
        return "", ""



    async def applemusic_page_cover(data: dict) -> str:
        """cover from the search page of Apple Music"""
        if not bs4_enabled:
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



    async def applemusic_cover(ctx, data: dict) -> tuple[str, str]:
        """(cover url, link of the song) from the iTunes search, else the cover from Apple Music's search page"""
        if not await utl_d.cooldown_check(ctx, "applemusic", notify=False):
            return "", ""
        cover, url = await NowPlayingFunctions.itunes_search(data)
        return cover or await NowPlayingFunctions.applemusic_page_cover(data), url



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
        plain = utl_mi.musicbrainz_query_text
        artist, album, song = utl_m.first_artist(data["artist"]), data["album"], data["song"]
        mbid, found_year, found_area, found_tags = data["mbid"], "", "", []

        try:
            if year or not mbid:
                if song:
                    path, entity = "recording", "recordings"
                    query = f'recording:"{plain(song)}" AND artist:"{plain(artist)}"' + (f' AND release:"{plain(album)}"' if album else "")
                elif album:
                    path, entity = "release-group", "release-groups"
                    query = f'releasegroup:"{plain(album)}" AND artist:"{plain(artist)}"'
                else:
                    return [], "", ""
                result = (await utl_mi.musicbrainz_get(ctx.bot, path, {"query": query}))[entity][0]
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
            album_plays = await asyncio.to_thread(utl_m.plays, lfm_name, artist_key, utl_m.album_key(data["album"], artist_key))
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
        """stats, listeners, tags etc. below a now playing embed, as chosen in the tag settings"""
        lookup = TagLookup(ctx, data, settings, called)
        await lookup.fetch()
        stats  = await NowPlayingFunctions.user_stats(ctx, member, data, settings)
        footer = '\n'.join(part for part in [stats, TAG_SEPARATOR.join(lookup.listeners + lookup.art_info), lookup.genre_text()] if part.strip())
        return utl_s.shorten(footer, 2048)



    #########################################################################################################
    ##                                          sending                                                    ##
    #########################################################################################################


    async def build_embed(ctx, member, data: dict, show_tags: bool, custom: bool, called: list[str]):
        await utl_ct.save_length(data)
        # album of the cover: the one the track was scrobbled with most often if the player doesn't send one (for saved, custom and NSFW covers)
        artist      = utl_m.first_artist(data["artist"])
        cover_album = data["album"] or (await asyncio.to_thread(utl_m.track_album, artist, data["song"]) if data["song"] else "")
        if data["service"] == "applemusic":
            cover, url    = await NowPlayingFunctions.applemusic_cover(ctx, data)
            cover         = cover or await asyncio.to_thread(utl_m.database_cover, artist, cover_album, True)
            data["cover"] = cover or data["cover"] or "https://i.imgur.com/4Ims0Ed.png"
            data["url"]   = url or data["url"]
        description = f"[{utl_t.escape_link_text(data['song'])}]({data['url']})" if data["url"] and data["song"] else utl_t.clean_text_escape_markdown(data["song"] or "")
        description += f"\nby **{utl_t.clean_text_escape_markdown(data['artist'])}**" + (f" | {utl_t.clean_text_escape_markdown(data['album'])}" if data["album"] else "")
        embed = discord.Embed(description=description.strip()[:3900], color=data["colour"])
        embed.set_author(name=data["author"][:256], icon_url=member.display_avatar.url)

        # cover: player image, or for last.fm without cover the database/default image
        cover = data["cover"]
        if data["service"] == "lastfm" and utl_m.is_placeholder_image(cover):
            cover = utl_m.database_cover(artist, data["album"]) or cover
        cover = utl_m.thumbnail_cover(ctx.guild, artist, cover_album, cover)
        if cover:
            embed.set_thumbnail(url=cover)

        if custom:
            try:
                stars = fnc_ra.stars(await asyncio.to_thread(fnc_ra.rating, member.id, artist, data["album"]))
                if stars:
                    embed.description += f"\n{stars}"
            except Exception as e:
                utl_s.debug(f"Error while fetching the RYM rating: {e}")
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

        readers = {"spotify": utl_ct.spotify_track, "musicbee": utl_ct.musicbee_track, "applemusic": utl_ct.applemusic_track}
        for name in (["spotify", "musicbee", "applemusic"] if source == "any" else [source]):
            if name in readers:
                data = readers[name](member)
                if data is not None:
                    break
        if data is None and source in ["lastfm", "any"]:
            try:
                data = await utl_ct.lastfm_track(ctx, member)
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



class TagLookup():
    """one lookup of the tags and artist info for a now playing embed: asks the services the settings ask for and collects their answers"""

    def __init__(self, ctx, data: dict, settings: dict, called: list[str]) -> None:
        self.ctx         = ctx
        self.data        = data
        self.settings    = settings
        self.called      = called
        self.np_service  = data["service"]
        self.unwanted    = utl_m.tag_bans() # (prepared once for all sources)
        self.genre_tags  = {}    # service -> tags
        self.listeners   = []    # texts of listeners and plays
        self.art_info    = []    # area and year
        self.lfm_tags    = None  # tags of the first last.fm request, reused for the substitute step
        self.scraped_lfm = False
        self.skipped     = False # a source was left out because of its cooldown

    def active(self, name: str) -> bool:
        return NowPlayingFunctions.is_active(self.settings[name], name.split("_")[0], self.np_service, self.called)

    def add_tags(self, service: str, tags: list[str]) -> bool:
        """keeps the wanted ones of the tags, returns whether there are any"""
        tags = utl_m.filter_genre_tags(tags or [], self.unwanted)
        if self.settings["redundancy_filter"] == 1 and len(tags) > 1:
            tags = utl_m.filter_redundancies(tags)
        if tags:
            self.genre_tags[service] = tags
        return bool(tags)

    async def allowed(self, service: str) -> bool:
        """cooldown check without message, remembers if a source had to be skipped"""
        if await utl_d.cooldown_check(self.ctx, service, notify=False):
            return True
        self.skipped = True
        return False

    async def fetch(self) -> None:
        if self.active("spotify_genretags") or self.active("spotify_monthlylisteners"):
            await self.spotify()
        if self.active("lastfm_tags") or self.active("lastfm_listeners") or self.active("lastfm_total_artistplays"):
            await self.lastfm()
        if self.active("musicbrainz_tags") or self.active("musicbrainz_date") or self.active("musicbrainz_area"):
            await self.musicbrainz()
        if self.active("metallum_tags"):
            self.add_tags("metallum", await self.metallum_tags())
        if not self.genre_tags:
            await self.substitutes()

    async def spotify(self) -> None:
        if self.np_service != "spotify" and not await self.allowed("spotify"):
            return
        try:
            tags, artist_id = await asyncio.to_thread(NowPlayingFunctions.spotify_info, self.data, self.active("spotify_genretags"))
            self.add_tags("spotify", tags)
            if self.active("spotify_monthlylisteners"):
                listeners = await NowPlayingFunctions.spotify_monthly_listeners(artist_id)
                if listeners:
                    self.listeners.append(f"{listeners} monthly {'spoofy ' if self.np_service != 'spotify' else ''}listeners")
        except Exception as e:
            utl_s.debug(f"Error while fetching spotify tags: {e}")

    async def lastfm_info(self):
        """(listeners, plays, tags) of the artist, None if skipped because of the cooldown (the now playing request itself already went through it)"""
        if self.np_service != "lastfm" and not await self.allowed("lastfm"):
            return None
        listeners, plays, tags, self.scraped_lfm = await NowPlayingFunctions.lastfm_artist_info(self.ctx, self.data, False)
        self.lfm_tags = tags
        if listeners or tags: # (the lookup went through: saved also without tags, it counts as tried)
            await asyncio.to_thread(utl_mi.save_lastfm_tags, utl_m.first_artist(self.data["artist"]), tags)
        return listeners, plays, tags

    async def lastfm(self) -> None:
        info = await self.lastfm_info()
        if info is None:
            return
        listeners, plays, tags = info
        if self.active("lastfm_listeners") and listeners:
            self.listeners.append(f"{utl_s.shortnum(listeners)} lfm listeners")
        if self.active("lastfm_total_artistplays") and plays:
            self.listeners.append(f"{utl_s.shortnum(plays)} total scrobbles")
        if self.active("lastfm_tags"):
            self.add_tags("lastfm", tags)

    async def musicbrainz(self) -> None:
        if not await self.allowed("musicbrainz"):
            return
        with_tags        = self.active("musicbrainz_tags")
        tags, year, area = await NowPlayingFunctions.musicbrainz_info(self.ctx, self.data, self.active("musicbrainz_date"), self.active("musicbrainz_area"), with_tags)
        if with_tags:
            self.add_tags("musicbrainz", tags)
        self.art_info += [x for x in [area, year] if x]

    async def metallum_tags(self) -> list[str]:
        """saved tags of matched bands (no request)"""
        return await asyncio.to_thread(utl_ma.saved_tags, utl_m.first_artist(self.data["artist"]))

    async def substitutes(self) -> None:
        """no genre tags found: the first service set as substitute that has some (Metal Archives first: saved, no request)"""
        for name in ["metallum_tags", "lastfm_tags", "musicbrainz_tags", "spotify_genretags"]:
            service = name.split("_")[0]
            if self.settings[name] != 2 or self.active(name):
                continue
            tags = []
            try:
                if service == "metallum":
                    tags = await self.metallum_tags()
                elif service == "lastfm":
                    if self.lfm_tags is None: # not asked yet (e.g. only shown as substitute)
                        await self.lastfm_info()
                    tags = self.lfm_tags or []
                elif await self.allowed(service):
                    if service == "musicbrainz":
                        tags = (await NowPlayingFunctions.musicbrainz_info(self.ctx, self.data, False, False, True))[0]
                    else:
                        tags = (await asyncio.to_thread(NowPlayingFunctions.spotify_info, self.data, True))[0]
            except Exception as e:
                utl_s.debug(f"Error while fetching substitute tags from {service}: {e}")
            if self.add_tags(service, tags):
                break

    def genre_text(self) -> str:
        """the tags, with the names of the services if they aren't (only) from the one used for now playing"""
        if self.genre_tags:
            if list(self.genre_tags) == [self.np_service]:
                return TAG_SEPARATOR.join(self.genre_tags[self.np_service])
            return '\n'.join(f"{SERVICE_NAMES[service]}{'*' if service == 'lastfm' and self.scraped_lfm else ''}: {TAG_SEPARATOR.join(tags)}" for service, tags in self.genre_tags.items())
        if not any(self.active(name) or self.settings[name] == 2 for name in ["spotify_genretags", "lastfm_tags", "musicbrainz_tags", "metallum_tags"]):
            return ""
        return "genre tags skipped (cooldown)" if self.skipped else "no genre tags found"

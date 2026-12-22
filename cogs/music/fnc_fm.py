import asyncio
import discord
import io
import re
import sqlite3

from cogs.general.fnc_websearch import WebSearchFunctions
from cogs.music.fnc_crowns     import CrownFunctions      as fnc_cr
from cogs.music.fnc_nowplaying import NowPlayingFunctions as fnc_np
from cogs.music.utl_genres     import GenreUtils          as utl_ge
from cogs.music.utl_genres     import GENRE_ALIASES
from cogs.music.utl_music      import MusicUtils          as utl_m
from cogs.music.utl_music_info import MusicInfoUtils      as utl_mi
from cogs.music.utl_music      import TAG_SETTINGS, USER_DEFAULT_SETTINGS, LFM_UNREACHABLE, LastfmKeyError, LastfmUnavailable
from cogs.music.utl_scrobbles  import ScrobbleUtils       as utl_sc
from cogs.utils.utl_discord    import DiscordUtils        as utl_d
from cogs.utils.utl_general    import GeneralUtils        as utl_g
from cogs.utils.utl_simple     import SimpleUtils         as utl_s
from cogs.utils.utl_simple     import is_emoji
from cogs.utils.utl_trans      import TransformationUtils as utl_t



LFM_NAME_PATTERN = re.compile(r"[A-Za-z][A-Za-z0-9_\-]{1,14}")
SERVICE_STYLES = {
    "spotify":    ("Spoofy",           0x1F8B4C, "https://i.imgur.com/NHQO2SW.png"),
    "musicbee":   ("Music Bee",        0x000000, "https://i.imgur.com/7YXIimO.png"),
    "applemusic": ("Apple Music",      0xFE647B, "https://i.imgur.com/4Ims0Ed.png"),
    "lastfm":     ("LastFM",           0xFFFFFF, "https://i.imgur.com/tpowQld.jpeg"),
}
TAG_VALUE_NAMES = {1: "on", 0: "standard", -1: "off", 2: "substitute", 3: "callable"}
TAG_VALUE_ARGS  = {"on": 1, "always": 1, "standard": 0, "std": 0, "default": 0, "off": -1, "never": -1, "substitute": 2, "sub": 2, "callable": 3, "call": 3, "called": 3}
STAT_SETTINGS   = ["artist_scrobbles", "album_scrobbles", "track_scrobbles", "server_rank", "server_crown", "server_artistplays", "redundancy_filter"]
RYM_SETTINGS    = ["rym_genretags", "rym_area", "rym_date", "rym_releasetype", "rym_average_rating", "rym_individual_rating"]
GENRE_SETTINGS  = ["spotify_genretags", "lastfm_tags", "musicbrainz_tags", "metallum_tags"]
ORPHANS_PAGE_LENGTH = 15 # (lines per page of the scrobbles without account)



class FmFunctions():

    #########################################################################################################
    ##                                         fake now playing                                            ##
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
                data  = fnc_np.track("lastfm", info['artist']['name'], album.get('title', ""), info['name'],
                            url=info['url'], cover=cover, colour=colour, author=author, mbid=info['artist'].get('mbid', ""), length=utl_s.force_integer(info.get('duration')) / 1000)
            except Exception as e:
                if str(e) == "rate limit":
                    return
                # last.fm doesn't know the track or can't be asked (no key, refused, not reachable): the other sources
                utl_s.debug(f"last.fm track.getInfo failed for fake now playing ({e}), trying other sources")
                data = await FmFunctions.fake_track_elsewhere(ctx, artist, song, colour=colour, author=author)

            # nobody knows the track: as written, with the first image of a google search as cover
            no_info = data is None
            if no_info:
                cover = await WebSearchFunctions.google_image(ctx, f"{artist} {song} cover")
                data  = fnc_np.track("lastfm", artist, "", song, url=fnc_np.lfm_link(artist, song), cover=cover, colour=colour, author=author)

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
            return fnc_np.track("lastfm", artist_full, album, song_full, url=fnc_np.lfm_link(artist_full, song_full), cover=cover, **extra)

        for service, lookup in [("musicbrainz", FmFunctions.fake_track_musicbrainz), ("spotify", FmFunctions.fake_track_spotify)]:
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
            artist_full = FmFunctions.same_track(recording.get("title", ""), [name for name, _ in credits], artist, song)
            if artist_full is None:
                continue
            mbid    = next(artist_id for name, artist_id in credits if name == artist_full)
            release = FmFunctions.musicbrainz_main_release(recording.get("releases") or [])
            album   = str(release.get("title") or "") if release else ""
            group   = ((release or {}).get("release-group") or {}).get("id", "")
            cover   = await FmFunctions.coverart(ctx.bot, group) if group else ""
            if not cover and album:
                cover = await asyncio.to_thread(utl_m.database_cover, artist_full, album, True)
            return fnc_np.track("musicbrainz", artist_full, album, recording.get("title") or song, url=f"https://musicbrainz.org/recording/{recording['id']}",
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
                artist_full = FmFunctions.same_track(item['name'], [a['name'] for a in item['artists']], artist, song)
                if artist_full is None:
                    continue
                images = item['album'].get('images') or []
                return fnc_np.track("spotify", artist_full, item['album']['name'], item['name'], url=(item.get('external_urls') or {}).get('spotify', ""),
                                    cover=images[0]['url'] if images else "", spotify_id=item['id'], length=utl_s.force_integer(item.get('duration_ms')) / 1000, **extra)
            return None
        return await asyncio.to_thread(search)



    #########################################################################################################
    ##                                         server playing                                              ##
    #########################################################################################################


    def is_excluded(server, member) -> bool:
        """members in access wall, timeout or inactivity (only those roles)"""
        for feature, role_key in [("inactivity filter", "inactivity role"), ("timeout system", "timeout role"), ("access wall", "access wall role")]:
            if not utl_g.functionality_enabled(server.id, feature):
                continue
            role_id = utl_g.get_db_role_id(server.id, role_key)
            if role_id is not None and role_id in [role.id for role in member.roles]:
                return True
        return False



    async def server_playing(ctx, args: list[str]) -> None:
        server = ctx.guild
        words  = [a.lower() for a in args]
        compact = [utl_s.alphanum(a) for a in args]
        include_all = any(w in ["all"] for w in compact)
        include_inactive = include_all or any(w in ["inc", "include", "inactive", "active"] for w in compact)
        lfm_substitute = include_all or any(w in ["+fm", "+lfm", "lfm+", "fm+"] for w in words) or any(w in ["add", "plus", "additional"] for w in compact)
        # compared with the words as written: alphanumerically '+fm' would be 'fm' as well
        lfm_only = any(w in ["fm", "lfm", "lastfm", "fmonly", "onlyfm", "lfmonly", "lastfmonly", "onlylfm", "onlylastfm"] for w in words)
        if lfm_only:
            lfm_substitute = False

        listeners = {"spotify": [], "musicbee": [], "applemusic": [], "lastfm": []}
        with_presence = set()
        lfm_note = "" # (last.fm not reachable: its users are left out, which is said)
        members =[m for m in server.members if not m.bot and (include_inactive or not FmFunctions.is_excluded(server, m))]

        if not lfm_only:
            for member in members:
                for name, reader in [("spotify", fnc_np.spotify_track), ("musicbee", fnc_np.musicbee_track), ("applemusic", fnc_np.applemusic_track)]:
                    data = reader(member)
                    if data is not None and data["service"] != "unspecified":
                        listeners[name].append((member, data))
                        with_presence.add(member.id)

        if lfm_substitute or lfm_only:
            async with ctx.typing():
                for user_id, (lfm_name, status) in utl_m.lfm_accounts().items():
                    member = server.get_member(user_id)
                    if member is None or member not in members or user_id in with_presence or status.startswith("scrobble_banned"):
                        continue
                    try:
                        rjson = await utl_m.lfm_get(ctx, {'method': 'user.getRecentTracks', 'user': lfm_name, 'limit': "1"}, cooldown=False)
                        tjson = utl_m.latest_track(rjson)
                        if str(tjson.get('@attr', {}).get('nowplaying', "")) != "true":
                            continue
                        listeners["lastfm"].append((member, fnc_np.track("lastfm", tjson['artist']['#text'], tjson['album']['#text'], tjson['name'], url=tjson['url'])))
                    except (LastfmKeyError, LastfmUnavailable) as e:
                        utl_s.debug(f"Stopped fetching now playing from last.fm: {e}") # (the same for every other user, each would wait for the timeout)
                        lfm_note = f"{LFM_UNREACHABLE}, so last.fm users without Discord status couldn't be checked."
                        break
                    except Exception as e:
                        utl_s.debug(f"Error while fetching now playing of {lfm_name}: {e}")

        if not any(listeners.values()):
            text = f"No one is listening to music right now.. {utl_g.emoji('pensive')}"
            if not (lfm_substitute or lfm_only):
                text += "\n(or they just too shy to show this on discord)"
            await utl_d.safe_reply(ctx, text + (f"\n\n{lfm_note}" if lfm_note else ""))
            return

        for service, entries in listeners.items():
            if not entries:
                continue
            label, colour, icon = SERVICE_STYLES[service]
            entries.sort(key=lambda x: x[0].display_name.lower())
            description, unmentioned = "", 0
            for member, data in entries:
                if data["song"] or data["artist"]:
                    song = f"[{data['song']}]({data['url']})" if data["url"] else data["song"]
                    line = f"{member.mention}: {song} by **{data['artist']}**\n"
                else:
                    line = f"{member.mention}: _error_\n"
                if len(description) + len(line) < 4000:
                    description += line
                else:
                    unmentioned += 1
            embed = discord.Embed(description=description.strip(), color=colour)
            if len(entries) == 1:
                embed.set_author(name=f"Lonesome {label} listener..", icon_url=icon)
            else:
                embed.set_author(name=f"Server {label} listeners", icon_url=icon)
                embed.set_footer(text=f"{len(entries)} listeners" + (f", {unmentioned} unmentioned ones" if unmentioned else ""))
            await ctx.send(embed=embed)
        if lfm_note:
            await ctx.send(lfm_note)



    async def activities(ctx, args: list[str]) -> None:
        """debug: activities of a member as discord sends them"""
        member, colour, _ = utl_d.fetch_member_and_colour(ctx, args)
        lines = []
        for i, activity in enumerate(getattr(member, "activities", []) or [], start=1):
            line = f"`{i}.` **{utl_t.clean_text(getattr(activity, 'name', '?'))}**"
            for attribute in ["type", "details", "state"]:
                value = getattr(activity, attribute, None)
                if value is not None:
                    line += f"\n[{attribute}: {utl_t.clean_text(str(value))}]"
            lines.append(line)
        embed = discord.Embed(description=('\n\n'.join(lines) or "None")[:4096], color=colour)
        embed.set_author(name=f"{member.display_name}'s activities", icon_url=member.display_avatar.url)
        await ctx.send(embed=embed)



    #########################################################################################################
    ##                                       last.fm account                                               ##
    #########################################################################################################


    async def set_fm(ctx, args: list[str]) -> None:
        if len(args) == 0:
            await ctx.send("Command needs your last.fm username as argument!")
            return

        name = utl_t.clean_text('_'.join(args)).replace("\\", "").strip("<>").strip()
        if name.startswith("https://www.last.fm/user/"):
            name = name.removeprefix("https://www.last.fm/user/").strip("/")
        if not LFM_NAME_PATTERN.fullmatch(name):
            await ctx.send("Error: Invalid name. Needs to start with a letter, be between 2 and 15 characters long and can only contain letters, numbers, `-` and `_`.")
            return

        # last.fm names ignore case, the scrobbles in the database don't: their spelling is taken (otherwise e.g. orphaned scrobbles would be imported a second time)
        name = await asyncio.to_thread(utl_sc.saved_lfm_name, name) or name

        user = ctx.author
        conU = sqlite3.connect('databases/userdata.db')
        curU = conU.cursor()
        taken = curU.execute("SELECT user_id FROM lastfm WHERE LOWER(lfm_name) = ? AND user_id != ?", (name.lower(), user.id)).fetchone()
        if taken is not None:
            text = f"Error: This name is taken by <@{utl_s.force_integer(taken[0])}>. If this is your account ask mods to `{ctx.bot.prfx}removefm` that lastfm account from the database first."
            await ctx.send(embed=discord.Embed(description=text, color=0xFF0000), allowed_mentions=discord.AllowedMentions.none())
            return

        current = curU.execute("SELECT lfm_name FROM lastfm WHERE user_id = ?", (user.id,)).fetchone()
        if current is None:
            curU.execute("INSERT INTO lastfm VALUES (?, ?, ?, ?)", (user.id, str(user.name), name, ""))
            text = f"Added your LastFM account: `{name}`!\n\nIf you want your scrobbles to be imported into the bot use `{ctx.bot.prfx}u`. This is a one-time thing and the bot will automatically update your scrobbles after that."
        elif str(current[0]).lower() == name.lower():
            await ctx.send("That's already your lastfm account.")
            return
        else:
            if not await utl_d.confirmation_check(ctx, f"You are about to change your lastfm account from `{current[0]}` to `{name}`. Respond with `yes` or click ✅ to continue."):
                return
            curU.execute("UPDATE lastfm SET lfm_name = ?, username = ? WHERE user_id = ?", (name, str(user.name), user.id))
            text = f"Changed your LastFM account to `{name}`."
        conU.commit()
        await ctx.send(text)

        # the scrobbles of the previous account can move to the new name (a renamed last.fm account: nothing to import again), with its crowns;
        # otherwise they are kept (e.g. for switching back) and the bot-wide data is noted in the main server's botspam channel
        # its crowns are kept on purpose then (unlike removefm and scrobble bans)
        if current is not None:
            old_name = str(current[0])
            count, _ = await asyncio.to_thread(utl_sc.scrobble_stats, old_name)
            if count > 0 and await FmFunctions.move_old_scrobbles(ctx, old_name, name, count):
                return
            if count > 0:
                notice  = f"<@{user.id}> (`{utl_t.clean_text(user.name)}`) changed their last.fm account from `{old_name}` to `{name}`.\n"
                notice += f"The {count:,} scrobbles of `{old_name}` are kept in the database, but now belong to no user (orphaned scrobble data set). They are used again if someone sets `{old_name}` as their account. "
                notice += f"Mods can remove them with `{ctx.bot.prfx}removefm {old_name}`."
                await utl_d.notification_send(ctx.bot, ctx.bot.main_guild_id, "Orphaned scrobble data", notice)



    async def move_old_scrobbles(ctx, old_name: str, new_name: str, count: int) -> bool:
        """asks whether the count scrobbles of old_name should move to new_name (only if new_name has none in the database yet), moves them and the crowns,
        True if they were moved"""
        new_count, _ = await asyncio.to_thread(utl_sc.scrobble_stats, new_name)
        if new_count > 0: # (e.g. switching back to an earlier account: its scrobbles are still there)
            return False
        question = (f"Do you want to move the {count:,} scrobbles of `{old_name}` to `{new_name}`? Do this if you renamed your last.fm account, then they don't need to be imported again. "
                    f"Respond with `yes` or click ✅ to move them, `no` or ❌ to keep them under `{old_name}`.")
        # (no command moves them later: switching back to the old name and to the new one again asks again)
        retry = f"To move them later, use `{ctx.bot.prfx}setfm {old_name}` and then `{ctx.bot.prfx}setfm {new_name}` again."
        if not await utl_d.confirmation_check(ctx, question, f"The scrobbles stay under `{old_name}`. Use `{ctx.bot.prfx}u` to import the scrobbles of `{new_name}`. {retry}"):
            return False
        if not await utl_sc.acquire_pipe(ctx, f"setfm of {ctx.author.name}", "moving the scrobbles"):
            await ctx.send(retry)
            return False
        try:
            async with ctx.typing():
                moved  = await asyncio.to_thread(utl_sc.move_scrobbles, old_name, new_name)
                crowns = await asyncio.to_thread(fnc_cr.move_crowns, old_name, new_name)
        except Exception as e:
            utl_s.debug(f"Error while moving the scrobbles of {old_name} to {new_name}: {e}")
            await ctx.send(f"Error while moving the scrobbles: {e}\n{retry}")
            return False
        finally:
            utl_sc.unblock_update()
        await ctx.send(f"Moved {moved:,} scrobbles" + (f" and {crowns:,} crowns" if crowns else "") + f" from `{old_name}` to `{new_name}`.")
        return True



    async def remove_fm(ctx, text: str) -> None:
        """removes a last.fm account and all its scrobbles (by last.fm name, user mention or ID),
        or scrobbles that belong to no account (orphaned scrobble data, by last.fm name)"""
        text = text.strip()
        if len(text) < 2:
            await ctx.send("Argument is too short! Needs to be discord user ID/mention or last.fm name!")
            return

        account = utl_m.find_lfm_account(text)
        if account is None:
            orphan = await asyncio.to_thread(utl_sc.saved_lfm_name, text)
            if orphan is None:
                await ctx.send("Could not find such a last.fm name, or a last.fm account of this user ID/mention.. :(")
                return
            account = (None, orphan, "")

        user_id, lfm_name, _ = account
        count, _ = await asyncio.to_thread(utl_sc.scrobble_stats, lfm_name)
        if user_id is None:
            question = f"`{lfm_name}` is no one's lastfm account, but has {count:,} scrobbles in the database (orphaned scrobble data). Are you sure you want to delete them and their crowns? Respond with `yes` or click ✅ to continue."
        else:
            question = f"Are you sure you want to remove the lastfm account `{lfm_name}` of <@{user_id}> and delete all its {count:,} scrobbles and crowns? Respond with `yes` or click ✅ to continue."
        if not await utl_d.confirmation_check(ctx, question):
            return
        # blocked only now: an update could have started while waiting for the confirmation
        if not await utl_sc.acquire_pipe(ctx, f"mod action by {ctx.author.name}", "removing the account"):
            return
        try:
            async with ctx.typing():
                await asyncio.to_thread(utl_sc.delete_scrobbles, lfm_name, -1)
                if user_id is not None:
                    conU = sqlite3.connect('databases/userdata.db')
                    conU.cursor().execute("DELETE FROM lastfm WHERE user_id = ? AND lfm_name = ?", (user_id, lfm_name))
                    conU.commit()
                # the crowns would belong to an account without scrobbles (as with a scrobble ban)
                crowns = await asyncio.to_thread(fnc_cr.remove_crowns_of, lfm_name)
        finally:
            utl_sc.unblock_update()
        removed = f"Removed lastfm account `{lfm_name}` and its scrobble data" if user_id is not None else f"Removed the orphaned scrobble data of `{lfm_name}`"
        await utl_d.safe_reply(ctx, removed + (f" and {crowns} crowns." if crowns else "."))



    def orphaned_scrobbles() -> list[tuple[str, int, int]]:
        """(last.fm name, number of scrobbles, time of the newest) of the scrobbles that belong to no account, most scrobbles first
        (no account: no saved last.fm name like it, ignoring case, as removefm looks them up)"""
        conU     = sqlite3.connect('databases/userdata.db')
        accounts = {str(name).lower() for (name,) in conU.execute("SELECT lfm_name FROM lastfm").fetchall() if name}
        conU.close()
        orphans  = [(name, *utl_sc.scrobble_stats(name)) for name in utl_sc.all_lfm_names() if name.lower() not in accounts]
        return sorted(orphans, key=lambda orphan: -orphan[1])



    async def list_orphaned_scrobbles(ctx) -> None:
        """the scrobbles without account (e.g. of previous accounts after a change with setfm), which removefm can remove"""
        async with ctx.typing():
            orphans = await asyncio.to_thread(FmFunctions.orphaned_scrobbles)
        lines  = [f"`{name}` - **{count:,}** scrobble{'' if count == 1 else 's'}" + (f", newest <t:{latest}:D>" if latest else "") for name, count, latest in orphans] or ["All scrobbles belong to an account."]
        footer = f"{len(orphans)} names, {sum(count for _, count, _ in orphans):,} scrobbles. Remove with {ctx.bot.prfx}removefm <name>" if orphans else ""
        await utl_d.embed_pages(ctx, "Scrobbles without account", utl_d.line_pages(lines, ORPHANS_PAGE_LENGTH), SERVICE_STYLES["lastfm"][1], footer, True)



    #########################################################################################################
    ##                                         np reactions                                                ##
    #########################################################################################################


    def find_emoji(bot, text: str, main_server_id: int):
        """emoji string from emoji, custom emoji ID or :name: (main server emojis preferred), None if not found"""
        if is_emoji(text):
            return text
        custom = sorted(bot.emojis, key=lambda e: e.guild_id != main_server_id)
        name = text.strip(":")
        for emoji in custom:
            if text in [str(emoji), str(emoji.id)]:
                return str(emoji)
        for emoji in custom:
            if emoji.name == name:
                return str(emoji)
        return None



    async def set_reacts(ctx, text: str) -> None:
        prefix = ctx.bot.prfx
        if text.strip() == "":
            await ctx.send(f"With this command you can add up to 5 reaction emojis to your `{prefix}np`, `{prefix}npx`, `{prefix}fm`, `{prefix}spotify`, `{prefix}musicbee`, `{prefix}applemusic`. \nUse `{prefix}help reacts` for more info.")
            return

        user = ctx.author
        conU = sqlite3.connect('databases/userdata.db')
        curU = conU.cursor()
        if text.strip().lower() in ["clear", "remove", "delete"]:
            curU.execute("DELETE FROM np_reactions WHERE user_id = ?", (user.id,))
            conU.commit()
            await ctx.send("Cleared your np reacts!")
            return

        parts = text.replace("><", "> <").replace(":<", ": <").replace(">:", "> :").split()
        valid, invalid = [], []
        for part in parts:
            emoji = FmFunctions.find_emoji(ctx.bot, part, ctx.bot.main_guild_id)
            if emoji is None:
                invalid.append(part)
            elif emoji not in valid:
                valid.append(emoji)

        if len(valid) == 0:
            await ctx.send(f"None of the given emojis are valid. {utl_g.emoji('disappointed')}\nAre you sure I am on the server these emojis are on?\n(Also make sure that there are spaces between the emoji.)")
            return

        reacts = (valid[:5] + ["", "", "", "", ""])[:5]
        curU.execute("DELETE FROM np_reactions WHERE user_id = ?", (user.id,))
        curU.execute("INSERT INTO np_reactions VALUES (?, ?, ?, ?, ?, ?, ?, ?)", (user.id, str(user.name), *reacts, ""))
        conU.commit()

        text = "Successfully set your reacts to:\n" + ' '.join(valid[:5])
        if len(valid) > 5:
            text += "\n\nOnly up to 5 reacts allowed, so could not add:\n" + ' '.join(valid[5:])
        if invalid:
            text += "\n\nDid not understand the following emojis:\n" + ' '.join(invalid) + "\n(Make sure that there are spaces between the emoji.)"
        await ctx.send(embed=discord.Embed(description=text[:4096], color=user.colour.value if isinstance(user, discord.Member) else 0))



    #########################################################################################################
    ##                                           tag bans                                                  ##
    #########################################################################################################


    def remove_ban_entries(entries: list[tuple[str, str]]) -> None:
        """entries: (string, compare_type)"""
        conB = sqlite3.connect('databases/botsettings.db')
        conB.cursor().executemany("DELETE FROM unwanted_tags WHERE string = ? AND compare_type = ?", entries)
        conB.commit()



    def matching_bans(texts: list[str]) -> list[tuple[str, str]]:
        """(string, compare_type) of the exact/included bans matching one of the texts alphanumerically"""
        keys = {utl_s.alphanum(text) for text in texts}
        return [(s, t) for s, t in utl_m.unwanted_tags() if t != "regex" and utl_s.alphanum(s) in keys]



    def ban_entry(string: str, compare_type: str) -> None:
        """adds ban or changes its compare type (exact <-> included) if it exists"""
        if compare_type != "regex":
            FmFunctions.remove_ban_entries(FmFunctions.matching_bans([string]))
        conB = sqlite3.connect('databases/botsettings.db')
        conB.cursor().execute("INSERT INTO unwanted_tags VALUES (?, ?, ?)", (string, compare_type, f"added {utl_s.utcnow_string()}"))
        conB.commit()



    async def tag_ban(ctx, args: list[str]) -> None:
        if len(args) == 0:
            await ctx.send("Command needs arguments.")
            return
        phrase = args[0].lower() in ["p", "phrase"]
        items  = [x.strip() for x in ' '.join(args[1:] if phrase else args).split(";") if x.strip()]
        if not items:
            await ctx.send("Command needs a tag or phrase argument.")
            return

        compare_type = "included" if phrase else "exact"
        existing = {(utl_s.alphanum(s), t) for s, t in utl_m.unwanted_tags()}
        messages = []
        for item in items:
            if (utl_s.alphanum(item), compare_type) in existing:
                messages.append(f"{'Phrase' if phrase else 'Tag'} `{item}` is already banned.")
                continue
            changed = (utl_s.alphanum(item), "exact" if phrase else "included") in existing
            FmFunctions.ban_entry(item.lower(), compare_type)
            existing.add((utl_s.alphanum(item), compare_type))
            if changed:
                messages.append(f"Changed ban of `{item}` to {'entire phrase' if phrase else 'tag as is'}.")
            else:
                messages.append(f"Banned {'entire phrase' if phrase else 'tag'} `{item}`.")
        await ctx.send('\n'.join(messages)[:2000])



    async def tag_unban(ctx, text: str) -> None:
        items = [x for x in text.split(";") if x.strip()]
        if not items:
            await ctx.send("Command needs arguments.")
            return
        entries = FmFunctions.matching_bans(items)
        FmFunctions.remove_ban_entries(entries)
        await ctx.send(f"Removed {len(entries)} tag(s) from unwanted tags database.")



    async def tag_ban_regex(ctx, expression: str, ban: bool) -> None:
        expression = expression.strip()
        if expression == "":
            await ctx.send("Command needs a regular expression as argument.")
            return
        regexes = [s for s, t in utl_m.unwanted_tags() if t == "regex"]
        if ban:
            try:
                re.compile(expression)
            except re.error as e:
                await ctx.send(f"Error: This is not a valid regular expression: `{e}`")
                return
            if expression in regexes:
                await ctx.send("This regular expression is already in the database!")
                return
            FmFunctions.ban_entry(expression, "regex")
            await ctx.send(f"Banned regular expression.```{expression}```")
        else:
            if expression not in regexes:
                await ctx.send("This regular expression was not in the database!")
                return
            FmFunctions.remove_ban_entries([(expression, "regex")])
            await ctx.send(f"This regular expression was removed from the database!```{expression}```")



    async def test_tags(ctx, text: str) -> None:
        tags = [x.strip() for x in text.split(";") if x.strip()]
        if not tags:
            await ctx.send("Command needs arguments.")
            return
        bans = utl_m.tag_bans()
        kept = utl_m.filter_genre_tags(tags, bans)
        if not kept and not any(utl_m.is_unwanted(t, bans) for t in tags):
            await ctx.send(f"{'None of the tags are' if len(tags) > 1 else 'Tag not'} blocked, but {'they are' if len(tags) > 1 else 'it is'} too short or only digits, which is never shown as genre.")
        elif not kept:
            await ctx.send("All tags are blocked." if len(tags) > 1 else "Tag is blocked.")
        elif len(kept) == len(tags):
            await ctx.send(f"{'None of the tags are' if len(tags) > 1 else 'Tag not'} blocked.\n\nOutput:```{', '.join(kept)[:1900]}```")
        else:
            await ctx.send(f"Some of the tags were filtered out.\n\nOutput:```{', '.join(kept)[:1900]}```")



    async def tag_ban_import(ctx, compare_type: str) -> None:
        """compare_type: 'exact', 'included' or 'regex'"""
        if not ctx.message.attachments or not ctx.message.attachments[0].filename.lower().endswith(".txt"):
            await ctx.send("No .txt attachment found. Needs a .txt file with one entry per line.")
            return
        lines = [line.strip() for line in (await ctx.message.attachments[0].read()).decode("utf-8", errors="replace").splitlines() if line.strip()]
        if len(lines) > 10000:
            await ctx.send("Error: File is too large for the tagban functionality.")
            return

        existing = {(utl_s.alphanum(s) if t != "regex" else s, t) for s, t in utl_m.unwanted_tags()}
        conB = sqlite3.connect('databases/botsettings.db')
        curB = conB.cursor()
        added, invalid = 0, 0
        for line in lines:
            entry = line if compare_type == "regex" else line.lower()
            key   = (entry if compare_type == "regex" else utl_s.alphanum(entry), compare_type)
            if key in existing:
                continue
            if compare_type == "regex":
                try:
                    re.compile(entry)
                except re.error:
                    invalid += 1
                    continue
            curB.execute("INSERT INTO unwanted_tags VALUES (?, ?, ?)", (entry, compare_type, f"import {utl_s.utcnow_string()}"))
            existing.add(key)
            added += 1
        conB.commit()
        await ctx.send(f"Added {added} items to the tagban database ({compare_type})." + (f"\n{invalid} invalid regular expressions skipped." if invalid else ""))



    async def tag_ban_export(ctx) -> None:
        rows  = utl_m.unwanted_tags()
        files = []
        for compare_type, filename in [("exact", "tagban_norm.txt"), ("included", "tagban_phrases.txt"), ("regex", "tagban_regex.txt")]:
            entries = sorted(s.strip() for s, t in rows if t == compare_type)
            files.append(discord.File(io.BytesIO('\n'.join(entries).encode("utf-8")), filename=filename))
        await ctx.send("Here are the full lists of banned tags, banned phrases and regex match exclusions (left out of now playing and the genre stats).", files=files)



    #########################################################################################################
    ##                                          genre aliases                                              ##
    #########################################################################################################


    def split_alias(text: str):
        """(spelling, genre) of 'spelling > genre' (also '=', ';' or ' to '), None without a separator"""
        for separator in [">", "=", ";", " to "]:
            if separator in text:
                alias, canonical = [x.strip() for x in text.split(separator, 1)]
                return (alias, canonical) if alias and canonical else None
        return None



    def genre_alias_works(alias: str, canonical: str) -> bool:
        """whether the alias would make the spelling count as the genre (False if it would make a loop with the other aliases), changes nothing"""
        key   = utl_ge.normalise_tag(alias, False)
        pairs = [p for p in utl_m.genre_aliases() if utl_ge.normalise_tag(p[0], False) != key] + [(alias, canonical)]
        return utl_ge.alias_works(pairs, alias, canonical) # (on a copy: the aliases in use stay untouched meanwhile)



    def genre_alias_change(alias: str, canonical: str = None) -> int:
        """adds the alias (replacing one of the same spelling) or removes it (canonical None), reloads the aliases, returns the number of rows removed"""
        key  = utl_ge.normalise_tag(alias, False)
        conB = sqlite3.connect('databases/botsettings.db')
        curB = conB.cursor()
        same = [a for a, _ in utl_m.genre_aliases() if utl_ge.normalise_tag(a, False) == key]
        for spelling in same:
            curB.execute("DELETE FROM genre_aliases WHERE alias = ?", (spelling,))
        if canonical is not None:
            curB.execute("INSERT INTO genre_aliases VALUES (?, ?, ?)", (alias.lower(), canonical.lower(), f"added {utl_s.utcnow_string()}"))
        conB.commit()
        utl_m.load_genre_aliases()
        return len(same)



    async def genre_alias(ctx, text: str) -> None:
        words  = text.split(maxsplit=1)
        action = utl_s.alphanum(words[0]) if words else "list"
        rest   = words[1].strip() if len(words) > 1 else ""

        if action in ["add", "set", "new"]:
            pair = FmFunctions.split_alias(rest)
            if pair is None:
                await ctx.send(f"Use e.g. `{ctx.bot.prfx}genrealias add trve kvlt > black metal`.")
                return
            alias, canonical = pair
            alias_key = utl_ge.normalise_tag(alias, False)
            if len(alias_key) <= 2 or len(utl_ge.normalise_tag(canonical, False)) <= 2:
                await ctx.send("Spelling and genre need more than 2 letters or digits.")
                return
            if utl_ge.normalise_tag(alias) == utl_ge.normalise_tag(canonical):
                reverse = [a for a, c in utl_m.genre_aliases() if utl_ge.normalise_tag(a, False) == utl_ge.normalise_tag(canonical, False)]
                hint = f" To turn an alias around, first remove `{utl_s.shorten(reverse[0], 50)}` with `{ctx.bot.prfx}genrealias remove {utl_s.shorten(reverse[0], 50)}`." if reverse else ""
                await ctx.send(f"These already count as the same genre.{hint}")
                return
            if not await asyncio.to_thread(FmFunctions.genre_alias_works, alias, canonical):
                await ctx.send(f"Error: `{utl_s.shorten(alias, 50)}` can't be an alias of `{utl_s.shorten(canonical, 50)}`, because this would make a loop with other aliases.")
                return
            replaced = await asyncio.to_thread(FmFunctions.genre_alias_change, alias, canonical)
            verb = "Changed" if replaced else "Added"
            await ctx.send(f"{verb} genre alias: `{utl_s.shorten(alias.lower(), 80)}` now counts as `{utl_s.shorten(canonical.lower(), 80)}`.")

        elif action in ["remove", "delete", "del", "rm"]:
            if not rest:
                await ctx.send(f"Use e.g. `{ctx.bot.prfx}genrealias remove trve kvlt`.")
                return
            alias   = (FmFunctions.split_alias(rest) or (rest,))[0]
            removed = await asyncio.to_thread(FmFunctions.genre_alias_change, alias)
            await ctx.send(f"Removed genre alias `{utl_s.shorten(alias.lower(), 80)}`." if removed else f"There is no genre alias `{utl_s.shorten(alias.lower(), 80)}`. (Built-in aliases can't be removed.)")

        elif action in ["list", "show", "all"]:
            aliases = await asyncio.to_thread(utl_m.genre_aliases)
            if not aliases:
                await ctx.send(f"No genre aliases added yet (only the {len(GENRE_ALIASES)} built-in ones). Add one with `{ctx.bot.prfx}genrealias add <spelling> > <genre>`.")
                return
            lines = [f"{alias} > {canonical}" for alias, canonical in aliases]
            text  = '\n'.join(lines)
            if len(text) > 1850:
                await ctx.send(f"{len(lines)} genre aliases (plus {len(GENRE_ALIASES)} built-in ones):", file=discord.File(io.BytesIO(text.encode("utf-8")), filename="genre_aliases.txt"))
            else:
                await ctx.send(f"{len(lines)} genre aliases (plus {len(GENRE_ALIASES)} built-in ones):```{text}```")
        else:
            await ctx.send("Use `add <spelling> > <genre>`, `remove <spelling>` or `list`.")



    #########################################################################################################
    ##                                          tag settings                                               ##
    #########################################################################################################


    def tag_settings_text(settings: dict) -> str:
        def value(name: str) -> str:
            v = settings[name]
            if name in STAT_SETTINGS:
                return {1: "on", 2: "only own"}.get(v, "off") if name == "server_crown" else ("on" if v == 1 else "off")
            return TAG_VALUE_NAMES.get(v, str(v))

        sections = [
            ("Your stats", STAT_SETTINGS[:6]),
            ("Spotify", ["spotify_genretags", "spotify_monthlylisteners"]),
            ("LastFM", ["lastfm_tags", "lastfm_listeners", "lastfm_total_artistplays"]),
            ("MusicBrainz", ["musicbrainz_tags", "musicbrainz_area", "musicbrainz_date"]),
            ("Metal Archives", ["metallum_tags"]),
            ("Other", ["redundancy_filter"]),
        ]
        text = ""
        for title, names in sections:
            text += f"**{title}**\n" + '\n'.join(f"`{name:<25}` {value(name)}" for name in names) + "\n\n"
        return text



    async def tag_settings(ctx, args: list[str]) -> None:
        prefix   = ctx.bot.prfx
        user     = ctx.author
        settings = utl_m.get_tag_settings(user.id, True)

        if len(args) == 0 or args[0].lower() in ["show", "list"]:
            help_text  = f"Change with `{prefix}tagsettings <setting> <value>`, reset with `{prefix}tagsettings reset`.\n"
            help_text += "Values for service tags: `on` (always), `standard` (only when you use that service, e.g. Spotify tags on -spx), `substitute` (standard + used when no other genre tags were found), `callable` (only with e.g. `-npx get: mb`), `off`.\n"
            help_text += "Values for your stats: `on` or `off` (server_crown also `own`: only show your own crowns)."
            embed = discord.Embed(title=f"Tag settings of {utl_t.clean_text(user.display_name)}", description=FmFunctions.tag_settings_text(settings), color=0x4A9FB1)
            embed.add_field(name="How to change", value=help_text[:1024], inline=False)
            embed.set_footer(text=f"These settings apply to {prefix}npx, {prefix}spx, {prefix}mbx, {prefix}apx, {prefix}fmx and {prefix}fnpx.")
            await ctx.send(embed=embed)
            return

        if args[0].lower() in ["reset", "default"]:
            utl_m.set_tag_settings(user, dict(USER_DEFAULT_SETTINGS))
            await ctx.send("Reset your tag settings to default.")
            return

        if len(args) < 2:
            await ctx.send(f"Use `{prefix}tagsettings <setting> <value>`, see `{prefix}tagsettings` for all settings.")
            return

        name = args[0].lower().replace("-", "_")
        candidates = [s for s in TAG_SETTINGS if s not in RYM_SETTINGS and (s == name or s.replace("_", "") == name.replace("_", ""))]
        if not candidates:
            await ctx.send(f"Unknown setting `{utl_t.clean_text(args[0])}`. See `{prefix}tagsettings` for all settings." + (" (RYM tags are not available yet.)" if name.startswith("rym") else ""))
            return
        name = candidates[0]

        arg = args[1].lower()
        if name in STAT_SETTINGS:
            if name == "server_crown" and arg in ["own", "onlyown", "only_own"]:
                new = 2
            elif arg in ["on", "always", "yes"]:
                new = 1
            elif arg in ["off", "never", "no"]:
                new = -1
            else:
                await ctx.send("Value needs to be `on` or `off`" + (" (or `own`)." if name == "server_crown" else "."))
                return
        else:
            if arg not in TAG_VALUE_ARGS:
                await ctx.send("Value needs to be `on`, `standard`, `substitute`, `callable` or `off`.")
                return
            new = TAG_VALUE_ARGS[arg]
            if new == 2 and name not in GENRE_SETTINGS:
                await ctx.send("`substitute` only works for genre tag settings. Use `standard` instead.")
                return

        settings[name] = new
        utl_m.set_tag_settings(user, settings)
        shown = {1: "on", 2: "own", -1: "off"}[new] if name in STAT_SETTINGS else TAG_VALUE_NAMES.get(new)
        await ctx.send(f"Set `{name}` to `{shown}`.")

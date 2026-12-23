import asyncio
import os
import sqlite3
import time
import types

from cogs.admin.fnc_inactivity import InactivityFunctions as fnc_ia
from cogs.admin.utl_moderation import ModerationUtils     as utl_mod
from cogs.music.utl_caches     import CacheUtils          as utl_ca
from cogs.music.utl_genre_data import GenreDataUtils      as utl_gd
from cogs.music.utl_metallum   import MetallumUtils       as utl_ma
from cogs.music.utl_music      import MusicUtils          as utl_m
from cogs.music.utl_music      import LastfmKeyError, LastfmUnavailable
from cogs.music.utl_music_info import MusicInfoUtils      as utl_mi
from cogs.music.utl_music_info import ALBUM_TIMES, ARTIST_TIMES, MusicBrainzBusy
from cogs.music.utl_scrobbles  import ScrobbleUtils       as utl_sc
from cogs.roles.utl_roles      import RoleUtils           as utl_r
from cogs.utils.utl_checks     import ComCheckUtils       as utl_c
from cogs.utils.utl_discord    import DiscordUtils        as utl_d, MFA_EXPLANATION
from cogs.utils.utl_general    import GeneralUtils        as utl_g
from cogs.utils.utl_simple     import SimpleUtils         as utl_s
from cogs.utils.utl_time       import DAY
from cogs.utils.utl_trans      import TransformationUtils as utl_t

# REGULAR MAINTENANCE TASKS (called by the time loops)
# every task returns a list of notifications (title, message, success, server_id or None for the bot-wide channel), only unmuting sends them one by one

UPDATE_ERROR_HOURS = [0] # hours (UTC) in which errors of the automatic scrobble update are reported (once a day instead of hourly)
ROLE_CHECK_GRACE   = 10*60 # seconds after joining before a member without roles counts (the join event may still be giving the role)
REPORTED_ROLE_ISSUES = {} # (server id, issue) -> member IDs found last time: only new cases are reported, not the same ones every hour
MUSIC_INFO_DEFAULTS  = {"music info minutes": 5, "music info batch lastfm": 100, "music info batch musicbrainz": 30, "music info batch spotify": 50}
# host settings: a run every x minutes, entries (artists and albums) per service and run; the services run at the same time:
# MusicBrainz (about 1 request per second, 2-4 per entry): 30 take about 2-3 minutes, more would fill the interval and make it answer busy more often
# last.fm (1 request per entry, about 5 per second allowed): 100 take about 1-2 minutes; Spotify (2 requests per album, limit not published, long waits when exceeded): 50
MUSIC_INFO_STATE     = {"queues": {}, "deferred": {}, "taken": set(), "built": 0, "last_run": 0, "lastfm_paused": 0, "musicbrainz_paused": 0}
# queues/deferred: kind -> service -> entries still to do (rebuilt once a day), taken: keys some service took since then, the time of the last run, last.fm/MusicBrainz left out until then
UNAVAILABLE_STOP_USERS = 3 # the scrobble auto-update stops after this many users in a row for whom last.fm didn't respond
LASTFM_PAUSE_SEC       = 60*60 # the music info auto fetch leaves out last.fm this long after it refused the key or didn't respond
MUSICBRAINZ_BUSY_LIMIT = 3     # the music info auto fetch leaves out MusicBrainz after this many lookups in a row it was busy for (each after its retries)
MUSICBRAINZ_PAUSE_SEC  = 30*60 # ... for this long
GENRE_CACHE_ERRORS     = {"plays": "", "genres": ""} # last error of each cache, logged only when it changes (the check runs every minute)



class MaintenanceFunctions():

    #########################################################################################################
    ##                                     automatic scrobble update                                       ##
    #########################################################################################################


    def scrobble_auto_update_enabled(bot) -> bool:
        if not bot.webinfo_import.get("lfm"):
            return False
        return utl_g.get_host_setting("scrobble auto update", "off").lower() == "on"



    async def scrobble_auto_update(bot) -> list[tuple]:
        """fetches the new scrobbles of all users that are on a server with the bot and have imported their scrobbles before"""
        if not MaintenanceFunctions.scrobble_auto_update_enabled(bot):
            return []
        if utl_sc.close_to_reboot(15):
            utl_s.log("Not auto-updating scrobbles, due to being close to reboot time.")
            return []

        for _ in range(5):
            if utl_sc.block_update("auto-update"):
                break
            await asyncio.sleep(2)
        else:
            utl_s.log(f"Skipping scrobble auto-update. Update pipe in use: {utl_sc.update_holder()}")
            return []

        errors, updated, total, unavailable = [], 0, 0, 0
        try:
            member_ids = {member.id for guild in bot.guilds for member in guild.members}
            for user_id, (lfm_name, status) in utl_m.lfm_accounts().items():
                if status.startswith("scrobble_banned") or user_id not in member_ids:
                    continue
                count, _ = await asyncio.to_thread(utl_sc.scrobble_stats, lfm_name)
                if count == 0:
                    continue # first import only via the update command
                try:
                    new = await utl_sc.update_user(bot, None, lfm_name)
                    updated += 1 if new > 0 else 0
                    total   += new
                    unavailable = 0
                except LastfmKeyError as e:
                    utl_s.log(f"Stopping scrobble auto-update: {e}")
                    errors.append(f"Stopped for all users: {e}")
                    break # every other user would fail the same way
                except LastfmUnavailable as e:
                    # last.fm down (or gone): each further user would hold the update pipe for minutes of retries
                    unavailable += 1
                    utl_s.log(f"Error while auto-updating scrobbles of {lfm_name}: {e}")
                    errors.append(f"[{utl_t.escape_link_text(lfm_name)}](https://www.last.fm/user/{lfm_name}) (<@{user_id}>): {str(e)[:300]}")
                    if unavailable >= UNAVAILABLE_STOP_USERS:
                        utl_s.log(f"Stopping scrobble auto-update: last.fm didn't respond for {unavailable} users in a row")
                        errors.append(f"Stopped for all users: last.fm didn't respond for {unavailable} users in a row.")
                        break
                except Exception as e:
                    unavailable = 0
                    utl_s.log(f"Error while auto-updating scrobbles of {lfm_name}: {e}")
                    errors.append(f"[{utl_t.escape_link_text(lfm_name)}](https://www.last.fm/user/{lfm_name}) (<@{user_id}>): {str(e)[:300]}")
                if utl_sc.close_to_reboot(5):
                    utl_s.log("Stopping scrobble auto-update, due to being close to reboot time.")
                    break
        finally:
            utl_sc.unblock_update()

        utl_s.log(f"finished scrobble auto-update: {total} new scrobbles of {updated} users")

        hour = int(utl_s.utcnow() // 3600 % 24)
        if errors and hour in UPDATE_ERROR_HOURS:
            text = "Could not update the scrobbles of:\n" + '\n'.join(errors)
            text += "\n\nIf the last.fm page of a user doesn't exist anymore and this error persists, scrobble ban them (`scban`) or remove their account (`removefm`)."
            return [("Scrobble Auto-Update", text[:4096], False, None)]
        return []



    #########################################################################################################
    ##                                    automatic music info fetch                                       ##
    #########################################################################################################


    def music_info_setting(key: str) -> int:
        """host setting 'music info minutes' or 'music info batch <service>' (default if not set)"""
        value = utl_s.force_integer(utl_g.get_host_setting(key, ""))
        return value if value > 0 else MUSIC_INFO_DEFAULTS[key]



    def music_info_services() -> list[str]:
        """services the automatic lookup uses: last.fm with API key, MusicBrainz always, Spotify if it is set up"""
        return [service for service, ready in [("lastfm", bool(os.getenv("lfm_api_key"))), ("musicbrainz", True), ("spotify", utl_m.spotify_client() is not None)] if ready]



    def tried_times(kind: str, services: list[str], keys: list[tuple] = None) -> dict:
        """('artists' or 'albums') keys -> {service: when it was last tried, 0 for never}: all update times of its lookup need to be there,
        for albums the newest of the editions counts, keys: (artist_key,) or (artist_key, album_key), None for all"""
        times    = ARTIST_TIMES if kind == "artists" else ALBUM_TIMES
        columns  = sorted({column for service in services for column in times[service]})
        key_cols = ["artist_key"] if kind == "artists" else ["artist_key", "album_key"]
        table    = "info_artists" if kind == "artists" else "info_releases"
        query    = f"SELECT {', '.join(key_cols + [f'MAX({column})' for column in columns])} FROM {table}"
        grouping = f" GROUP BY {', '.join(key_cols)}"
        conFm    = utl_m.fm_connection()
        rows     = conFm.execute(query + grouping).fetchall() if keys is None else []
        for i in range(0, len(keys or []), 200):
            chunk = keys[i:i+200]
            match = ' OR '.join("(" + ' AND '.join(f"{column} = ?" for column in key_cols) + ")" for _ in chunk)
            rows += conFm.execute(f"{query} WHERE {match}{grouping}", [value for key in chunk for value in key]).fetchall()
        result = {}
        for row in rows:
            values = dict(zip(columns, row[len(key_cols):]))
            result[tuple(row[:len(key_cols)])] = {service: min(utl_s.force_integer(values[column]) for column in times[service]) for service in services}
        return result



    def music_info_queues(services: list[str], now: int, max_age: int) -> tuple[list, list]:
        """(artists, albums) of the scrobbles with services not tried within max_age seconds: entries (keys, names, services due, {service: last tried}, plays),
        never tried first, then the least recently tried, then the most scrobbled (both from one pass over the scrobbles)"""
        conFm = utl_m.fm_connection()
        rows  = conFm.execute("SELECT artist_key, album_key, MIN(artist_full), MIN(album_full), COUNT(*) FROM scrobbles WHERE artist_key != '' GROUP BY artist_key, album_key").fetchall() # (MIN: capitals and the plain album name come first, before lower case spellings and editions)
        artists, albums = {}, []
        for artist_key, album_key, artist, album, plays in rows:
            entry = artists.setdefault(artist_key, [artist, 0])
            entry[0] = min([name for name in [entry[0], artist] if name], default="") # (over all albums of the artist as well, without missing names)
            entry[1] += plays
            if album_key and album:
                albums.append((artist_key, album_key, album, plays))
        # albums with the spelling chosen for their artist, entries without names (missing in the scrobbles) are left out
        albums = [((artist_key, album_key), (artists[artist_key][0], album), plays) for artist_key, album_key, album, plays in albums if artists[artist_key][0]]

        queues    = []
        tracklist = utl_mi.tracklist_albums() # (albums looked up before the track lengths were saved are due once more)
        for kind, entries in [("artists", [((key,), (name,), plays) for key, (name, plays) in artists.items() if name]), ("albums", albums)]:
            tried, queue = MaintenanceFunctions.tried_times(kind, services), []
            for keys, names, plays in entries:
                times = tried.get(keys, {})
                no_tracklist = kind == "albums" and keys not in tracklist # (due for every service, but with its real times: the queues put real gaps first)
                due   = [service for service in services if no_tracklist or times.get(service, 0) < now - max_age]
                if due:
                    queue.append((keys, names, due, {service: times.get(service, 0) for service in services}, plays))
            queue.sort(key=lambda entry: (min(entry[3][service] for service in entry[2]), -entry[4]))
            queues.append(queue)
        return queues[0], queues[1]



    def service_queues(entries: list, services: list[str]) -> dict:
        """service -> the entries due for it: first the ones it never tried (its gaps before refreshing old ones), within that the ones the fewest
        other services already have (so the services spread over the entries instead of all doing the same ones), then the least recently tried by it,
        then the most scrobbled"""
        result = {}
        for service in services:
            queue = [entry for entry in entries if service in entry[2]]
            queue.sort(key=lambda entry: (entry[3].get(service, 0) > 0, len(services) - len(entry[2]), entry[3].get(service, 0), -entry[4]))
            result[service] = queue
        return result



    def take_entries(queue: list, deferred: list, taken: set, n: int) -> list:
        """the next n entries of a service's queue, entries another service already took since the queues were built go to its deferred list
        (taken later, once the queue is empty: until then other entries come first), the taken ones are added to taken (keys)"""
        picked, i = [], 0
        while len(picked) < n and i < len(queue):
            (deferred if queue[i][0] in taken else picked).append(queue[i])
            i += 1
        del queue[:i]
        while len(picked) < n and deferred:
            picked.append(deferred.pop(0))
        taken.update(entry[0] for entry in picked)
        return picked



    def split_batch(size: int, artists: int, albums: int) -> tuple[int, int]:
        """(artists, albums) of a run: divided by the ratio of the artists and albums still due, at least one each (if any are due)"""
        if artists == 0 or albums == 0:
            return (size if artists else 0), (size if albums else 0)
        n_artists = min(max(round(size * artists / (artists + albums)), 1), max(size - 1, 1))
        return n_artists, max(size - n_artists, 1)



    async def music_info_lookup(bot, kind: str, service: str, names: tuple) -> None:
        """names: (artist,) or (artist, album), the lookups derive the keys from them (with the current aliases)"""
        ctx = types.SimpleNamespace(bot=bot) # (the last.fm request only needs the bot, without cooldown)
        if kind == "artists":
            lookups = {"lastfm":      lambda: utl_mi.lastfm_artist(ctx, *names),
                       "musicbrainz": lambda: utl_mi.musicbrainz_artist(bot, *names, retry=True), # (in the background, waiting out a busy MusicBrainz is fine)
                       "spotify":     lambda: asyncio.to_thread(utl_mi.spotify_artist, *names)}
        else:
            lookups = {"lastfm":      lambda: utl_mi.lastfm_album(ctx, *names),
                       "musicbrainz": lambda: utl_mi.musicbrainz_album(bot, *names, retry=True),
                       "spotify":     lambda: asyncio.to_thread(utl_mi.spotify_album, *names)}
        await lookups[service]()



    async def music_info_auto_fetch(bot) -> None:
        """looks up tags, genres, areas, dates, images and covers of the scrobbled artists and albums (host setting 'music info auto fetch' on):
        every 'music info minutes' minutes 'music info batch <service>' entries per service, each service only if it wasn't tried within 'music info days' days
        the services run at the same time, each with its own queue (entries it never tried first, see service_queues), in one run they mostly look up
        different entries; entries a stopped service didn't get to go back to the front of its queue; last.fm is left out for LASTFM_PAUSE_SEC after it refused the key or didn't respond, MusicBrainz for MUSICBRAINZ_PAUSE_SEC after
        MUSICBRAINZ_BUSY_LIMIT lookups in a row it was busy for (503 also after the retries); the log line counts the errors per service"""
        if utl_g.get_host_setting("music info auto fetch", "off").lower() != "on":
            return
        state, now = MUSIC_INFO_STATE, utl_s.utcnow()
        if now - state["last_run"] < MaintenanceFunctions.music_info_setting("music info minutes") * 60 - 30: # (the loop runs every minute)
            return
        if utl_sc.close_to_reboot(15) or utl_sc.update_holder() is not None: # (the scrobble update uses the last.fm key as well)
            return
        state["last_run"] = now

        all_services, max_age = MaintenanceFunctions.music_info_services(), utl_m.info_max_age()
        rebuild = state["built"] < now - DAY # (once a day: new entries come in, ones done in the meantime drop out)
        utl_s.log("music info auto fetch: starting" + (" (building the queues first, reads all scrobbles)" if rebuild else ""))
        if rebuild:
            artists, albums   = await asyncio.to_thread(MaintenanceFunctions.music_info_queues, all_services, now, max_age)
            state["queues"]   = {kind: MaintenanceFunctions.service_queues(entries, all_services) for kind, entries in [("artists", artists), ("albums", albums)]}
            state["deferred"] = {kind: {service: [] for service in all_services} for kind in ["artists", "albums"]}
            state["taken"]    = set()
            state["built"]    = now
        services = [service for service in all_services if state.get(f"{service}_paused", 0) <= now and service in state["queues"]["artists"]]

        # each service its own 'music info batch <service>' entries, divided between artists and albums by how many of each are due for it
        batches = {}
        for service in services:
            size = MaintenanceFunctions.music_info_setting(f"music info batch {service}")
            left = {kind: len(state["queues"][kind][service]) + len(state["deferred"][kind][service]) for kind in ["artists", "albums"]}
            n    = dict(zip(["artists", "albums"], MaintenanceFunctions.split_batch(size, left["artists"], left["albums"])))
            batches[service] = [(kind, entry) for kind in ["artists", "albums"]
                                for entry in MaintenanceFunctions.take_entries(state["queues"][kind][service], state["deferred"][kind][service], state["taken"], n[kind])]
        if not any(batches.values()):
            return

        # looked up in the meantime (np, whoknows, charts...): those services are skipped
        current   = {kind: await asyncio.to_thread(MaintenanceFunctions.tried_times, kind, services, [entry[0] for batch in batches.values() for k, entry in batch if k == kind]) for kind in ["artists", "albums"]}
        tracklist = await asyncio.to_thread(utl_mi.tracklist_albums) if any(kind == "albums" for batch in batches.values() for kind, _ in batch) else set()
        results   = await asyncio.gather(*[MaintenanceFunctions.music_info_worker(bot, service, batch, current, tracklist, now, max_age) for service, batch in batches.items()])

        # entries a stopped service (paused, reboot) didn't get to: back to the front of its queue, no longer taken (other services may do them)
        for (service, batch), (_, left) in zip(batches.items(), results):
            for kind in ["artists", "albums"]:
                entries = [entry for k, entry in left if k == kind]
                state["queues"][kind][service][:0] = entries
                state["taken"].difference_update(entry[0] for entry in entries)
            batches[service] = batch[:len(batch) - len(left)]

        errors = {service: count for service, (count, _) in zip(batches, results) if count} # service -> failed lookups
        error_text = f"{sum(errors.values())} errors" + (": " + ", ".join(f"{service} {count}" for service, count in sorted(errors.items())) if errors else "")
        done_text  = ", ".join(f"{service} {sum(kind == 'artists' for kind, _ in batch)}+{sum(kind == 'albums' for kind, _ in batch)}" for service, batch in batches.items())
        left_text  = ", ".join(f"{service} {sum(len(state['queues'][kind][service]) + len(state['deferred'][kind][service]) for kind in ['artists', 'albums'])}" for service in batches)
        utl_s.log(f"music info auto fetch: looked up artists+albums {done_text} ({error_text}), left: {left_text}")



    async def music_info_worker(bot, service: str, batch: list, current: dict, tracklist: set, now: int, max_age: int) -> tuple[int, list]:
        """looks up the batch's entries ((kind, entry)) with one service, at its own pace (all services run at the same time),
        returns (number of errors, the entries it didn't get to: the rest of the batch when it stopped)
        last.fm refusing the key or not answering, or MusicBrainz busy MUSICBRAINZ_BUSY_LIMIT times in a row: the service stops and is paused
        (the failed entry counts as not got to: it wasn't the entry's fault); other errors: not saved, tried again once the queues are rebuilt"""
        state, errors, busy = MUSIC_INFO_STATE, 0, 0 # (busy: MusicBrainz lookups in a row it was busy for)
        for i, (kind, (keys, names, _, _, _)) in enumerate(batch):
            if utl_sc.close_to_reboot(5):
                return errors, batch[i:]
            if not (kind == "albums" and keys not in tracklist) and current[kind].get(keys, {}).get(service, 0) >= now - max_age:
                continue # (looked up in the meantime)
            try:
                await MaintenanceFunctions.music_info_lookup(bot, kind, service, names)
                busy = 0
            except (LastfmKeyError, LastfmUnavailable) as e:
                state["lastfm_paused"] = utl_s.utcnow() + LASTFM_PAUSE_SEC
                utl_s.log(f"music info auto fetch: leaving out last.fm for {LASTFM_PAUSE_SEC // 60} minutes ({e})")
                return errors + 1, batch[i:]
            except MusicBrainzBusy as e:
                errors, busy = errors + 1, busy + 1
                utl_s.debug(f"MusicBrainz busy while looking up {' - '.join(names)}: {e}")
                if busy >= MUSICBRAINZ_BUSY_LIMIT:
                    state["musicbrainz_paused"] = utl_s.utcnow() + MUSICBRAINZ_PAUSE_SEC
                    utl_s.log(f"music info auto fetch: leaving out MusicBrainz for {MUSICBRAINZ_PAUSE_SEC // 60} minutes (busy {busy} times in a row)")
                    return errors, batch[i:]
            except Exception as e:
                errors += 1
                utl_s.debug(f"Error while looking up {service} info of {' - '.join(names)}: {e}")
            await asyncio.sleep(1.1 if service == "musicbrainz" else 0.3) # (MusicBrainz allows about one request per second)
        return errors, []



    #########################################################################################################
    ##                                        Metal Archives matching                                      ##
    #########################################################################################################


    async def metallum_matching() -> None:
        """once a day: the scrobbled artists matched to the saved MA bands again (only if a dump was imported), see utl_metallum.match_artists"""
        if not await asyncio.to_thread(utl_ma.has_bands):
            return
        counts = await asyncio.to_thread(utl_ma.match_artists)
        utl_s.log(f"Metal Archives matching: {counts['mb'] + counts['name'] + counts['country'] + counts['manual']} artists matched, "
                  f"{counts['changed']} artists and {counts.get('releases', 0)} album rows changed")



    #########################################################################################################
    ##                                            genre caches                                             ##
    #########################################################################################################


    def log_cache_error(cache: str, error) -> None:
        if str(error) != GENRE_CACHE_ERRORS[cache]:
            utl_s.log(f"genre caches: error with the {cache} cache: {error}"[:300])
        GENRE_CACHE_ERRORS[cache] = str(error)



    def drop_plays_cache() -> bool:
        """removes the plays cache from fm.db if any part of it is there, returns whether something was removed"""
        con = utl_m.fm_connection()
        try:
            if not utl_ca.plays_exist(con):
                return False
            utl_ca.drop_plays(con)
            return True
        finally:
            con.close()



    async def genre_caches() -> None:
        """host setting 'genre caches' (see utl_caches), checked every minute (first a minute after start):
        on: builds the plays cache if it isn't complete (e.g. after a cloud download, which replaces fm.db), afterwards its triggers keep it up to date,
        and (re)builds the genre tag index if the bot saved tags or names, artists were added, tag bans or genre aliases changed (or after some hours)
        off: removes both"""
        if not utl_ca.switched_on():
            utl_ca.clear_genre_index()
            try:
                if await asyncio.to_thread(MaintenanceFunctions.drop_plays_cache):
                    utl_s.log("genre caches: switched off, removed the plays cache")
            except Exception as e:
                MaintenanceFunctions.log_cache_error("plays", e)
            return

        try:
            if not await asyncio.to_thread(utl_ca.plays_ready):
                start = time.time()
                complete, counted, users = await asyncio.to_thread(utl_ca.build_plays)
                if complete:
                    utl_s.log(f"genre caches: built the plays cache ({users} users, {time.time() - start:.0f}s)")
                else:
                    utl_s.debug(f"genre caches: plays cache {counted} of {users} users, the database was busy, continuing in a minute")
            GENRE_CACHE_ERRORS["plays"] = ""
        except Exception as e:
            MaintenanceFunctions.log_cache_error("plays", e)

        try:
            signature = await asyncio.to_thread(utl_ca.genre_signature)
            if utl_ca.genre_index_due(signature):
                start = time.time()
                artist_tags = await asyncio.to_thread(utl_gd.all_artist_tags)
                await asyncio.to_thread(utl_ca.set_genre_index, artist_tags, signature)
                utl_s.debug(f"genre caches: built the genre tag index ({len(artist_tags)} artists, {time.time() - start:.1f}s)")
            GENRE_CACHE_ERRORS["genres"] = ""
        except Exception as e:
            utl_ca.clear_genre_index()
            MaintenanceFunctions.log_cache_error("genres", e)



    #########################################################################################################
    ##                                            emoji check                                              ##
    #########################################################################################################


    def fixed_emoji(value: str, available: dict):
        """None if the value is fine, otherwise the corrected value ('' if the custom emoji isn't usable anymore)"""
        emoji_id = utl_r.custom_emoji_id(str(value or ""))
        if emoji_id is None:
            return None # unicode emoji or name: nothing to check
        current = available.get(emoji_id)
        if current is None:
            return ""
        return current if current != value else None



    def repair_column(cur, table: str, key_column: str, column: str, available: dict) -> list[tuple]:
        """repairs/removes the custom emojis of one column, returns [(key, removed emoji)]"""
        removed = []
        for key, value in cur.execute(f"SELECT {key_column}, {column} FROM {table} WHERE {column} IS NOT NULL AND {column} != ''").fetchall():
            new = MaintenanceFunctions.fixed_emoji(value, available)
            if new is None:
                continue
            cur.execute(f"UPDATE {table} SET {column} = ? WHERE {key_column} = ? AND {column} = ?", (new, key, value))
            if new == "":
                removed.append((key, value))
        return removed



    def check_emoji_tables(available: dict, server_ids: list[int]) -> dict:
        """repairs/removes custom emojis in the databases, returns {server_id or None: [removed descriptions]}"""
        removed = {}
        repair  = MaintenanceFunctions.repair_column

        # bot emojis (botsettings.db)
        conB = sqlite3.connect('databases/botsettings.db')
        gone = repair(conB.cursor(), "emoji", "name", "value", available)
        conB.commit()
        removed.setdefault(None, []).extend(f"{value} :: bot emoji `{name}` (fallback is used now)" for name, value in gone)

        # np reactions (userdata.db)
        conU = sqlite3.connect('databases/userdata.db')
        curU = conU.cursor()
        np_removed = set()
        for column in ["emoji1", "emoji2", "emoji3", "emoji4", "emoji5"]:
            np_removed |= {value for _, value in repair(curU, "np_reactions", "user_id", column, available)}
        conU.commit()
        if np_removed:
            removed[None].append(f"{', '.join(sorted(np_removed))} :: np reactions")

        # recurring reminders (schedule.db), reported to the reminder's server
        conS = sqlite3.connect('databases/schedule.db')
        curS = conS.cursor()
        gone = repair(curS, "recurring", "reminder_id", "emoji", available)
        conS.commit()
        guild_ids = dict(curS.execute("SELECT reminder_id, guild_id FROM recurring").fetchall())
        for reminder_id, value in gone:
            removed.setdefault(guild_ids.get(reminder_id), []).append(f"{value} :: recurring reminder `{reminder_id}`")

        # role emojis (serversettings.db of each moderated server)
        for server_id in server_ids:
            try:
                conR = sqlite3.connect(f'databases/{server_id}/serversettings.db')
                gone = repair(conR.cursor(), "roles", "role_id", "emoji", available)
                conR.commit()
                removed.setdefault(server_id, []).extend(f"{value} :: role <@&{role_id}>" for role_id, value in gone)
            except Exception as e:
                utl_s.debug(f"Error while checking role emojis of server {server_id}: {e}")
        return {server_id: lines for server_id, lines in removed.items() if lines}



    async def emoji_check(bot) -> list[tuple]:
        """repairs custom emojis whose name changed and removes the ones the bot can't use anymore"""
        if len(bot.guilds) == 0 or any(guild.unavailable for guild in bot.guilds):
            utl_s.debug("Skipping emoji check: not all servers are available.")
            return []
        available = {emoji.id: str(emoji) for emoji in bot.emojis}
        removed = await asyncio.to_thread(MaintenanceFunctions.check_emoji_tables, available, utl_mod.get_moderated_servers())
        if not removed:
            utl_s.debug("Successful emoji check: all good!")
            return []
        notifications = []
        for server_id, lines in removed.items():
            notifications.append(("Removed emojis that are no longer usable", '\n'.join(lines)[:4096], False, server_id))
        return notifications



    #########################################################################################################
    ##                                         inactivity filter                                           ##
    #########################################################################################################


    async def inactivity_filter(bot) -> list[tuple]:
        """puts members of moderated servers that weren't active for the set number of days into inactivity"""
        notifications = []
        now = utl_s.utcnow()
        for server_id in utl_mod.get_moderated_servers():
            server = bot.get_guild(server_id)
            if server is None or not utl_g.functionality_enabled(server_id, "inactivity filter"):
                continue

            role    = utl_d.get_special_role(server, "inactivity role")
            blocked = "The inactivity role is not set." if role is None else fnc_ia.server_blocking_reason(server, role)
            if blocked:
                notifications.append(("Inactivity Filter", f"The inactivity filter is on, but: {blocked} No action was taken.", False, server_id))
                continue

            days = fnc_ia.get_inactivity_days(server_id)
            _, _, start = utl_g.get_functionality(server_id, "inactivity filter")
            if not utl_s.represents_integer(str(start).strip()) or utl_s.force_integer(start) <= 0:
                # no start of counting known (e.g. after transfer): start now instead of judging everyone without data as inactive
                utl_g.set_functionality(server_id, "inactivity filter", param_2=str(now))
                continue
            start     = utl_s.force_integer(start)
            threshold = now - days * DAY
            if start > threshold:
                continue # not counting long enough yet

            activity = await asyncio.to_thread(fnc_ia.saved_activity, server_id)
            moved, failed, stopped = [], [], ""
            for member in server.members:
                if role in member.roles or fnc_ia.is_exempt(bot, member):
                    continue
                # joined within the set days (discord's or the saved join time, unknown join: counting starts now)
                if fnc_ia.is_new_member(server, member, activity, now, days):
                    continue
                last_active = activity.get(member.id, (0, 0))[0]
                if max(last_active, start) > threshold:
                    continue
                reason = await fnc_ia.put_into_inactivity(server, member, role)
                if reason == MFA_EXPLANATION:
                    stopped = reason # every further role edit would fail the same way
                    break
                if reason:
                    failed.append(f"{member.mention}: {reason}")
                else:
                    moved.append(member.mention)
                    await asyncio.sleep(1) # only after role edits (no request when the edit isn't possible)

            if moved or failed or stopped:
                text = ""
                if moved:
                    text += f"Put {len(moved)} user(s) into inactivity (no activity for {days} days):\n{' '.join(moved)}\n"
                if stopped:
                    text += f"\nStopped, no further members were checked: {stopped}\n"
                if failed:
                    text += f"\nCould not put {len(failed)} inactive user(s) into inactivity:\n" + '\n'.join(failed)
                notifications.append(("Inactivity Filter", text.strip()[:4096], not (failed or stopped), server_id))
        return notifications



    #########################################################################################################
    ##                                            role check                                               ##
    #########################################################################################################


    def role_issues(bot, server) -> dict:
        """issue -> members with inconsistent roles (bots, moderators and members still in membership screening aren't checked: moderators often give themselves every role)
        'no roles': no roles at all, although new members get one (access wall or automatic community role on)
        'timeout'/'inactivity'/'access wall': the timeout/inactivity/access wall role together with other roles (for the access wall: except roles of the access wall role channel)
        'unverified': with access wall on, other roles but neither the access wall role nor the verified role (and no penalty role, which replaces all roles)
        roles the bot can't give or take (@everyone, booster role, integration roles) don't count"""
        now     = utl_s.utcnow()
        members = [member for member in server.members if not member.bot and not member.pending and utl_c.get_mod_tier(bot, member) == 0]
        issues  = {}

        def other_roles(member, *exceptions) -> bool:
            return any(not utl_mod.is_fixed_role(role) and role not in exceptions for role in member.roles)

        access_wall = utl_g.functionality_enabled(server.id, "access wall")
        if access_wall or utl_g.functionality_enabled(server.id, "automatic role"):
            issues["no roles"] = [member for member in members if not other_roles(member)
                                  and (member.joined_at is None or now - member.joined_at.timestamp() > ROLE_CHECK_GRACE)]

        # timeout, inactivity and access wall role replace all other roles (the saved ones come back with unmute/letmeout, verifying gives the verified role),
        # except the roles of the access wall role channel (if on), which members behind the access wall can give themselves
        special    = {issue: utl_d.get_special_role(server, f"{issue} role") for issue in ["timeout", "inactivity", "access wall"]}
        wall_roles = utl_r.access_wall_reaction_roles(bot, server) if access_wall else []
        for issue, role in special.items():
            if role is not None and (issue != "access wall" or access_wall):
                allowed = [role] + (wall_roles if issue == "access wall" else [])
                issues[issue] = [member for member in members if role in member.roles and other_roles(member, *allowed)]

        verified_role = utl_d.get_special_role(server, "verified role")
        if access_wall and special["access wall"] is not None and verified_role is not None:
            penalty_roles = [role for role in [special["timeout"], special["inactivity"]] if role is not None]
            issues["unverified"] = [member for member in members if other_roles(member)
                                    and not any(role in member.roles for role in [special["access wall"], verified_role] + penalty_roles)]
        return issues



    async def role_check(bot) -> list[tuple]:
        """reports members of moderated servers with inconsistent roles (see role_issues) to the mods
        each case only once (and again if it comes back after it was fixed), not every hour"""
        texts = {
            "no roles": "{} member(s) have no roles at all, although new members get one (access wall or automatic role is on). Did giving them the role fail, or was a role removed or deleted?",
            "timeout":    "{} member(s) have the timeout role together with other roles. Was the mute incomplete (e.g. a role above my highest role), or did they get roles during the timeout?",
            "inactivity": "{} member(s) have the inactivity role together with other roles. Couldn't all roles be removed (e.g. a role above my highest role), or did they get roles while inactive?",
            "access wall": "{} member(s) have the access wall role together with other roles. Was the access wall role not removed when they were verified, or did they get roles before being verified?",
            "unverified": "{} member(s) have roles, but neither the access wall role nor the verified role. Was the access wall role removed by hand instead of verifying them, or did they join before the access wall was set up (see verifyall)?",
        }
        notifications = []
        for server_id in utl_mod.get_moderated_servers():
            server = bot.get_guild(server_id)
            if server is None:
                continue
            lines = []
            for issue, members in MaintenanceFunctions.role_issues(bot, server).items():
                reported = REPORTED_ROLE_ISSUES.get((server_id, issue), set())
                REPORTED_ROLE_ISSUES[(server_id, issue)] = {member.id for member in members}
                new = [member.mention for member in members if member.id not in reported]
                if new:
                    lines.append(texts[issue].format(len(new)) + "\n" + ' '.join(new))
            if lines:
                notifications.append(("Role check", '\n\n'.join(lines)[:4096], False, server_id))
        return notifications



    #########################################################################################################
    ##                                               unmuting                                              ##
    #########################################################################################################


    async def unmuting(bot, notify) -> None:
        """ends the timeouts that are over, notify: function (title, message, success, server_id) for the results"""
        now  = utl_s.utcnow()
        conT = sqlite3.connect('databases/tracking.db')
        curT = conT.cursor()
        # indefinite timeouts have no timestamp (NULL) and are never selected
        timeout_list = curT.execute("SELECT guild_id, user_id, role_id_list FROM users_excluded WHERE status = ? AND utc_timestamp <= ? ORDER BY utc_timestamp", ("timeout", now)).fetchall()
        unmute_count = 0 # max 20 role changes per loop

        for guild_id, user_id, role_id_list in timeout_list:
            title = "Auto-Unmute"

            # SERVER AND TIMEOUT ROLE

            server = bot.get_guild(guild_id)
            if server is None:
                await notify(title, f"Could not find server with ID {guild_id}. Unmuting <@{user_id}> was cancelled.", False)
                utl_mod.remove_timeout_entries(guild_id, user_id)
                continue

            timeout_role = utl_d.get_special_role(server, "timeout role")
            if timeout_role is None:
                # the saved roles are removed from the database, so they are listed for the manual unmute
                role_ids    = utl_mod.pop_timeout_roles(server, user_id) or []
                saved_roles = ', '.join(f"<@&{role_id}>" for role_id in role_ids) or "none"
                await notify(title, f"Could not find Timeout role. Unmuting <@{user_id}> was cancelled. Please unmute manually.\nRoles before the timeout: {saved_roles}", False, guild_id)
                continue

            # MEMBER

            member = server.get_member(user_id)
            if member is None:
                # not on the server (anymore) and the timeout is over: nothing to undo, a rejoin is handled by on_member_join
                utl_mod.remove_timeout_entries(guild_id, user_id)
                continue

            if timeout_role not in member.roles:
                # timeout role removed by hand (not via unmute, which removes the entry): the saved roles would be lost otherwise
                role_ids = utl_mod.pop_timeout_roles(server, user_id) or []
                missing  = [role for role in [server.get_role(role_id) for role_id in role_ids] if role is not None and role not in member.roles and not utl_mod.is_fixed_role(role)]
                failed, mfa = [], ""
                for role in missing:
                    try:
                        await member.add_roles(role, reason="timeout over")
                    except Exception as e:
                        failed.append(role.mention)
                        if utl_d.is_mfa_error(e):
                            mfa = utl_d.error_text(e)
                text = f"The timeout role of <@{user_id}> was already removed by hand. {utl_g.emoji('think')}"
                if missing:
                    text += f"\nGave back their roles from before the timeout: {', '.join(role.mention for role in missing if role.mention not in failed) or 'none'}"
                if failed:
                    text += f"\nCould not give back: {', '.join(failed)}"
                if mfa:
                    text += f"\n{mfa}"
                await notify(title, text, not failed, guild_id)
                continue

            unmute_count += 1
            if unmute_count > 20:
                return
            await asyncio.sleep(1)

            # RESTORE ROLES (keeping roles the bot can't remove, e.g. booster role)

            role_ids = utl_mod.pop_timeout_roles(server, user_id) or []
            error = await utl_mod.end_timeout(member, timeout_role, role_ids)
            if error:
                # the saved roles are already removed from the database, so they are listed for the manual unmute
                saved_roles = ', '.join(f"<@&{role_id}>" for role_id in role_ids) or "none"
                await notify(title, f"Error while trying to remove Timeout role from <@{user_id}>: {error}\nPlease unmute manually.\nRoles before the timeout: {saved_roles}", False, guild_id)
                continue

            await notify(f"{title}: Timeout ended", f"Unmuted <@{user_id}>. {utl_g.emoji('unleashed_mild')}", True, guild_id)



    #########################################################################################################
    ##                                          database clean up                                          ##
    #########################################################################################################


    def clear_databases() -> None:
        """removes reaction embed data older than a year"""
        threshold = utl_s.utcnow() - 365*DAY
        conT = sqlite3.connect('databases/tracking.db')
        curT = conT.cursor()
        for table in ["reaction_embeds_singlepage", "reaction_embeds_multipage", "reaction_embeds_multipage_current"]:
            curT.execute(f"DELETE FROM {table} WHERE utc_timestamp < ?", (threshold,))
        conT.commit()

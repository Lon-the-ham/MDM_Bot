import asyncio
import os
import time
import types

from cogs.music.utl_caches     import CacheUtils          as utl_ca
from cogs.music.utl_genre_data import GenreDataUtils      as utl_gd
from cogs.music.utl_metallum   import MetallumUtils       as utl_ma
from cogs.music.utl_music      import MusicUtils          as utl_m
from cogs.music.utl_music      import LastfmKeyError, LastfmUnavailable
from cogs.music.utl_music_info import MusicInfoUtils      as utl_mi
from cogs.music.utl_music_info import ALBUM_TIMES, ARTIST_TIMES, MusicBrainzBusy
from cogs.music.utl_rym        import RymUtils            as utl_rym, RymDatabaseError
from cogs.music.utl_scrobbles  import ScrobbleUtils       as utl_sc
from cogs.utils.utl_defaults   import MUSIC_INFO_DEFAULTS
from cogs.utils.utl_general    import GeneralUtils        as utl_g
from cogs.utils.utl_simple     import SimpleUtils         as utl_s
from cogs.utils.utl_time       import DAY
from cogs.utils.utl_trans      import TransformationUtils as utl_t

# REGULAR MAINTENANCE TASKS OF THE MUSIC FEATURES (called by the time loops, the other tasks: fnc_maintenance)

UPDATE_ERROR_HOURS     = [0] # hours (UTC) in which errors of the automatic scrobble update are reported (once a day instead of hourly)
RYM_MATCH_TRIES        = 30 # the daily RYM matching waits up to this many minutes for the update pipe
MUSIC_INFO_STATE       = {"queues": {}, "deferred": {}, "taken": set(), "built": 0, "last_run": 0, "lastfm_paused": 0, "musicbrainz_paused": 0}
# queues/deferred: kind -> service -> entries still to do (rebuilt once a day), taken: keys some service took since then, the time of the last run, last.fm/MusicBrainz left out until then
UNAVAILABLE_STOP_USERS = 3 # the scrobble auto-update stops after this many users in a row for whom last.fm didn't respond
LASTFM_PAUSE_SEC       = 60*60 # the music info auto fetch leaves out last.fm this long after it refused the key or didn't respond
MUSICBRAINZ_BUSY_LIMIT = 3     # the music info auto fetch leaves out MusicBrainz after this many lookups in a row it was busy for (each after its retries)
MUSICBRAINZ_PAUSE_SEC  = 30*60 # ... for this long
GENRE_CACHE_ERRORS     = {"plays": "", "genres": ""} # last error of each cache, logged only when it changes (the check runs every minute)



class MusicMaintenanceFunctions():

    #########################################################################################################
    ##                                     automatic scrobble update                                       ##
    #########################################################################################################


    def scrobble_auto_update_enabled(bot) -> bool:
        if not bot.webinfo_import.get("lfm"):
            return False
        return utl_g.get_host_setting("scrobble auto update", "off").lower() == "on"



    async def scrobble_auto_update(bot) -> list[tuple]:
        """fetches the new scrobbles of all users that are on a server with the bot and have imported their scrobbles before"""
        if not MusicMaintenanceFunctions.scrobble_auto_update_enabled(bot):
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
            tried, queue = MusicMaintenanceFunctions.tried_times(kind, services), []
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
        if now - state["last_run"] < MusicMaintenanceFunctions.music_info_setting("music info minutes") * 60 - 30: # (the loop runs every minute)
            return
        if utl_sc.close_to_reboot(15) or utl_sc.update_holder() is not None: # (the scrobble update uses the last.fm key as well)
            return
        state["last_run"] = now

        all_services, max_age = MusicMaintenanceFunctions.music_info_services(), utl_m.info_max_age()
        rebuild = state["built"] < now - DAY # (once a day: new entries come in, ones done in the meantime drop out)
        utl_s.log("music info auto fetch: starting" + (" (building the queues first, reads all scrobbles)" if rebuild else ""))
        if rebuild:
            artists, albums   = await asyncio.to_thread(MusicMaintenanceFunctions.music_info_queues, all_services, now, max_age)
            state["queues"]   = {kind: MusicMaintenanceFunctions.service_queues(entries, all_services) for kind, entries in [("artists", artists), ("albums", albums)]}
            state["deferred"] = {kind: {service: [] for service in all_services} for kind in ["artists", "albums"]}
            state["taken"]    = set()
            state["built"]    = now
        services = [service for service in all_services if state.get(f"{service}_paused", 0) <= now and service in state["queues"]["artists"]]

        # each service its own 'music info batch <service>' entries, divided between artists and albums by how many of each are due for it
        batches = {}
        for service in services:
            size = MusicMaintenanceFunctions.music_info_setting(f"music info batch {service}")
            left = {kind: len(state["queues"][kind][service]) + len(state["deferred"][kind][service]) for kind in ["artists", "albums"]}
            n    = dict(zip(["artists", "albums"], MusicMaintenanceFunctions.split_batch(size, left["artists"], left["albums"])))
            batches[service] = [(kind, entry) for kind in ["artists", "albums"]
                                for entry in MusicMaintenanceFunctions.take_entries(state["queues"][kind][service], state["deferred"][kind][service], state["taken"], n[kind])]
        if not any(batches.values()):
            return

        # looked up in the meantime (np, whoknows, charts...): those services are skipped
        current   = {kind: await asyncio.to_thread(MusicMaintenanceFunctions.tried_times, kind, services, [entry[0] for batch in batches.values() for k, entry in batch if k == kind]) for kind in ["artists", "albums"]}
        tracklist = await asyncio.to_thread(utl_mi.tracklist_albums) if any(kind == "albums" for batch in batches.values() for kind, _ in batch) else set()
        results   = await asyncio.gather(*[MusicMaintenanceFunctions.music_info_worker(bot, service, batch, current, tracklist, now, max_age) for service, batch in batches.items()])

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
                await MusicMaintenanceFunctions.music_info_lookup(bot, kind, service, names)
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
    ##                                            RYM matching                                             ##
    #########################################################################################################


    async def rym_matching(bot) -> None:
        """once a day: the scrobbled albums matched to rym.db again (only if there is one), see utl_rym
        holds the update pipe: no alias change or scrobble update in between"""
        if not utl_rym.has_database():
            return
        for _ in range(RYM_MATCH_TRIES):
            if not bot.is_active(): # (another instance took over while waiting)
                return
            if utl_sc.close_to_reboot(15):
                utl_s.log("Skipping the RYM matching, due to being close to reboot time.")
                return
            if utl_sc.block_update("RYM matching"):
                break
            await asyncio.sleep(60)
        else:
            utl_s.log(f"Skipping the RYM matching. Update pipe in use: {utl_sc.update_holder()}")
            return
        try:
            utl_s.log(f"RYM matching: {utl_rym.counts_text(await asyncio.to_thread(utl_rym.match_and_save))}")
        except RymDatabaseError as e:
            utl_s.log(f"Skipping the RYM matching: {e}")
        finally:
            utl_sc.unblock_update()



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
                if await asyncio.to_thread(MusicMaintenanceFunctions.drop_plays_cache):
                    utl_s.log("genre caches: switched off, removed the plays cache")
            except Exception as e:
                MusicMaintenanceFunctions.log_cache_error("plays", e)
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
            MusicMaintenanceFunctions.log_cache_error("plays", e)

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
            MusicMaintenanceFunctions.log_cache_error("genres", e)

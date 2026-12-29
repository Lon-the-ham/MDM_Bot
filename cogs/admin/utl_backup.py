import asyncio
import datetime
import discord
import gzip
import os
import requests
import shutil
import sqlite3
import tempfile
import time
import zipfile

from pathlib import Path

from cogs.admin.utl_activity import ActivityUtils as utl_act
from cogs.admin.utl_activity import DATABASE_DIR, ROOT_DIR
from cogs.utils.utl_defaults import FM_INDEXES
from cogs.utils.utl_general  import GeneralUtils  as utl_g
from cogs.utils.utl_simple   import SimpleUtils   as utl_s

try:
    import dropbox
    dropbox_enabled = True
except ImportError:
    dropbox_enabled = False

# DATABASE BACKUPS: used by other/reboot_messenger.py (on every restart via start_discordbot.sh) and the makebackup command
# - all databases except the instance specific 0host.db and the scrobble data (databases/music) are zipped and sent to the bot channel
#   (format read by troubleshoot: "`LAST ACTIVE`" if this instance was active, "last edited: <t:...>" and the zip with paths relative to databases/)
# - the scrobble data (too large for discord) is uploaded to dropbox, if the host setting 'cloud backup' is on (default: off) and the dropbox module and keys are provided
#   to fit into the free 2GB: fm.db without its indexes, gzip compressed,
#   and one shared folder for all instances (an instance only uploads if its data is newer than the cloud's)
# every file is first copied via sqlite's backup function, so a running bot can't leave a half-written copy
# all paths are absolute, so this works from the bot (cwd: main folder) as well as from scripts in other/

TEMP_DIR         = ROOT_DIR / "temp"
LOCAL_EXCLUDE    = ["0host.db"]    # instance specific (activity, host settings)
CLOUD_FOLDER     = "music"         # scrobble data: excluded from the discord backup (and never replaced by loadbackup)
CLOUD_DB         = "music/fm.db"   # the database that is backed up to the cloud
CLOUD_DIR        = "/scrobble_backup"
CLOUD_FILE       = "fm.db.gz"
CLOUD_TIME_FILE  = "time.txt"      # newest scrobble time and the instance that uploaded
GZIP_LEVEL       = 6
V3_ONLY_DATABASES = ["activity.db", "aftermostchange.db", "cooldowns.db", "exchangerate.db", "memobacklog.db", "npsettings.db", "pingterest.db", "robotactivity.db",
                     "roles.db", "scrobbledata.db", "scrobblemeta.db", "scrobblestats.db", "shenanigans.db", "timetables.db", "useractivity.db"]
DROPBOX_CHUNK    = 64 * 1024 * 1024
DROPBOX_SINGLE   = 140 * 1024 * 1024 # files_upload limit is 150MB, larger files need an upload session



class BackupUtils():

    #########################################################################################################
    ##                                            helper                                                   ##
    #########################################################################################################


    def relative(path: Path) -> str:
        return path.relative_to(DATABASE_DIR).as_posix()



    def database_files(include_protected: bool = False) -> list[Path]:
        """.db files for the discord backup (include_protected: all .db files, incl. 0host.db and scrobble data)"""
        return [path for path in sorted(DATABASE_DIR.rglob("*.db")) if include_protected or not BackupUtils.protected(BackupUtils.relative(path))]



    def snapshot(source: Path, target: Path) -> None:
        """consistent copy of a database (also while the bot writes to it), also into an existing database: through sqlite instead of replacing the file,
        since in WAL mode (fm.db) an old -wal file next to a replaced file would be applied to it, the copy is then checkpointed out of the -wal file"""
        target.parent.mkdir(parents=True, exist_ok=True)
        con_source = sqlite3.connect(f"{source.as_uri()}?mode=ro", uri=True)
        con_target = sqlite3.connect(target, timeout=60)
        try:
            con_source.backup(con_target)
            try:
                con_target.execute("PRAGMA wal_checkpoint(TRUNCATE)") # (nothing to do without WAL mode)
            except sqlite3.Error as e:
                # the copy is saved anyway (valid in the -wal file), a later checkpoint writes it into the database file
                utl_s.debug(f"Backup: checkpoint after copying into {target.name} failed, done later: {e}")
        finally:
            con_target.close()
            con_source.close()



    def readable(path: Path) -> bool:
        """whether the database is intact: quick_check reads every page, so it also finds damage that reading the first rows misses
        (reads the whole file: run large databases in a thread)"""
        con = None
        try:
            con = sqlite3.connect(f"{Path(path).as_uri()}?mode=ro", uri=True)
            result = con.execute("PRAGMA quick_check").fetchall()
            if result != [("ok",)]:
                utl_s.debug(f"Backup: {path} is damaged: {result[:3]}")
                return False
            return True
        except Exception as e:
            utl_s.debug(f"Backup: {path} not readable: {e}")
            return False
        finally:
            if con is not None:
                con.close() # an open handle would block replacing the file on Windows



    def instance_number() -> str:
        return str(os.getenv("bot_instance") or "").strip() or "unknown"



    def protected(rel: str) -> bool:
        """databases that are never replaced by a discord backup (instance specific and scrobble data)"""
        return rel in LOCAL_EXCLUDE or rel.startswith(f"{CLOUD_FOLDER}/")



    def extract_zip(zip_path, target_dir) -> list[str]:
        """extracts a backup zip, returns the paths of the .db files relative to databases/
        raises ValueError if the zip contains anything else or paths leaving the target folder"""
        with zipfile.ZipFile(zip_path, 'r') as zip_ref:
            names = [name for name in zip_ref.namelist() if not name.endswith("/")]
            for name in names:
                parts = name.replace("\\", "/").split("/")
                if not name.endswith((".db", ".txt")) or os.path.isabs(name) or ".." in parts or ":" in name:
                    raise ValueError(f"The zip must only contain database files (found `{name[:100]}`).")
            zip_ref.extractall(target_dir)
        return sorted(name.replace("\\", "/") for name in names if name.endswith(".db"))



    def looks_like_v3(source_dir, rel_paths: list[str]) -> bool:
        """v3 backups have other database names, and botsettings.db has a 'botsettings' instead of a 'bot_settings' table"""
        if any(rel in V3_ONLY_DATABASES for rel in rel_paths):
            return True
        if "botsettings.db" in rel_paths:
            con = None
            try:
                con = sqlite3.connect(f"{(Path(source_dir) / 'botsettings.db').as_uri()}?mode=ro", uri=True)
                tables = [t[0] for t in con.cursor().execute("SELECT name FROM sqlite_master WHERE type = ?", ("table",)).fetchall()]
                return "bot_settings" not in tables and "botsettings" in tables
            except Exception:
                return False
            finally:
                if con is not None:
                    con.close() # an open handle would block deleting the temp folder on Windows
        return False



    def replace_databases(source_dir, rel_paths: list[str]) -> tuple:
        """moves the given databases from source_dir into databases/ (only readable ones, protected ones are skipped)
        returns (replaced, skipped, broken)"""
        replaced, skipped, broken = [], [], []
        for rel in rel_paths:
            if BackupUtils.protected(rel):
                skipped.append(rel)
                continue
            source = Path(source_dir) / rel
            if not BackupUtils.readable(source):
                broken.append(rel)
                continue
            target = DATABASE_DIR / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            os.replace(source, target)
            replaced.append(rel)
        return replaced, skipped, broken



    #########################################################################################################
    ##                                         discord backup                                              ##
    #########################################################################################################


    def work_dir(name: str) -> Path:
        """new, empty folder in temp: the bot, its commands and the reboot messenger can back up at the same time"""
        TEMP_DIR.mkdir(parents=True, exist_ok=True)
        return Path(tempfile.mkdtemp(prefix=f"{name}_", dir=TEMP_DIR))



    def make_zip(active: bool = None) -> tuple:
        """(zip path, message text) of all databases except instance specific and scrobble ones, raises if there is nothing to back up
        the zip is in its own folder in temp (remove the folder when done)
        damaged databases are left out (and named in the text), so they don't prevent the backup of the others
        active: whether this instance was the active one (default: read from 0host.db)"""
        files = BackupUtils.database_files()
        if len(files) == 0:
            raise FileNotFoundError("No databases to back up yet.")

        date      = datetime.datetime.today().strftime('%Y-%m-%d_%H-%M-%S')
        work_dir  = BackupUtils.work_dir("backup")
        zip_path  = work_dir / f"backup_{date}_{BackupUtils.instance_number()}.zip"
        last_edit = 0
        damaged   = []
        try:
            with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
                for path in files:
                    rel  = BackupUtils.relative(path)
                    copy = work_dir / "files" / rel
                    try:
                        BackupUtils.snapshot(path, copy)
                        if not BackupUtils.readable(copy):
                            raise ValueError("damaged")
                    except Exception as e:
                        utl_s.debug(f"Backup: left out {rel}: {e}")
                        damaged.append(rel)
                        continue
                    zf.write(copy, rel)
                    last_edit = max(last_edit, int(path.stat().st_mtime))
        except Exception:
            shutil.rmtree(work_dir, ignore_errors=True)
            raise
        finally:
            shutil.rmtree(work_dir / "files", ignore_errors=True)

        text = f"last edited: <t:{last_edit}:f> i.e. <t:{last_edit}:R>"
        if (utl_act.is_active_in_db() if active is None else active):
            text = f"`LAST ACTIVE`\n{text}"
        if damaged:
            text += f"\n⚠️ Left out (damaged, use `troubleshoot`): {', '.join(damaged)}"
        return zip_path, text



    async def send_backup(channel, active: bool = None) -> None:
        """zips the databases and sends them to the channel"""
        zip_path, text = await asyncio.to_thread(BackupUtils.make_zip, active)
        try:
            await channel.send(text[:2000], file=discord.File(str(zip_path)))
        except discord.HTTPException as e:
            if e.status == 413:
                size = round(os.path.getsize(zip_path) / 1024 / 1024, 1)
                await channel.send(f"Backup is too large for this channel ({size} MB).\n{text}"[:2000])
            else:
                raise
        finally:
            shutil.rmtree(zip_path.parent, ignore_errors=True)



    #########################################################################################################
    ##                                          cloud backup                                               ##
    #########################################################################################################


    def cloud_switched_on() -> bool:
        """host setting 'cloud backup' in 0host.db, off if not set"""
        return utl_g.get_host_setting("cloud backup", "off").lower() == "on"



    def cloud_keys_provided() -> bool:
        return all(os.getenv(key) for key in ["dropbox_key", "dropbox_secret", "dropbox_refresh_token"])



    def dropbox_access_token() -> str:
        """short-lived access token via the refresh token"""
        response = requests.post("https://api.dropbox.com/oauth2/token", data={
            "refresh_token": os.getenv("dropbox_refresh_token"),
            "grant_type":    "refresh_token",
            "client_id":     os.getenv("dropbox_key"),
            "client_secret": os.getenv("dropbox_secret"),
        }, timeout=30)
        response.raise_for_status()
        return response.json()["access_token"]



    def dropbox_upload(dbx, local: Path, remote: str) -> None:
        """uploads (overwrites) a file, in chunks if it's large"""
        size  = local.stat().st_size
        mtime = datetime.datetime(*time.gmtime(local.stat().st_mtime)[:6])
        mode  = dropbox.files.WriteMode.overwrite
        with open(local, "rb") as f:
            if size <= DROPBOX_SINGLE:
                dbx.files_upload(f.read(), remote, mode=mode, client_modified=mtime, mute=True)
                return
            session = dbx.files_upload_session_start(f.read(DROPBOX_CHUNK))
            cursor  = dropbox.files.UploadSessionCursor(session_id=session.session_id, offset=f.tell())
            commit  = dropbox.files.CommitInfo(path=remote, mode=mode, client_modified=mtime, mute=True)
            while size - f.tell() > DROPBOX_CHUNK:
                dbx.files_upload_session_append_v2(f.read(DROPBOX_CHUNK), cursor)
                cursor.offset = f.tell()
            dbx.files_upload_session_finish(f.read(), cursor, commit)



    def last_scrobble_time(path: Path = None) -> int:
        """newest scrobble time in fm.db (per user via index, then the max)"""
        path = path or DATABASE_DIR / CLOUD_DB
        try:
            con = sqlite3.connect(f"{path.as_uri()}?mode=ro", uri=True)
            found = con.cursor().execute("SELECT MAX(m) FROM (SELECT MAX(utc_time) AS m FROM scrobbles GROUP BY lfm_name)").fetchone()
            con.close()
            return int(found[0]) if found and found[0] else 0
        except Exception as e:
            utl_s.debug(f"Backup: could not read last scrobble time: {e}")
            return 0



    def local_state() -> tuple:
        """(newest scrobble time, last modification time) of the local fm.db
        the modification time also covers changes without new scrobbles (aliases, images, info, removed scrobbles),
        and changes still in fm.db-wal (WAL mode: they get into fm.db itself only later, an emptied -wal file doesn't count)"""
        path = DATABASE_DIR / CLOUD_DB
        wal  = path.with_name(path.name + "-wal")
        try:
            modified = int(path.stat().st_mtime)
        except OSError:
            modified = 0
        if wal.is_file() and wal.stat().st_size > 0:
            modified = max(modified, int(wal.stat().st_mtime))
        return BackupUtils.last_scrobble_time(path), modified



    def cloud_state(dbx) -> tuple:
        """(newest scrobble time, data time, uploading instance) of the cloud backup, (0, 0, '') if there is none
        data time: when the uploaded copy was taken (older time files without it: 0)
        other errors (e.g. no connection) are raised: otherwise a newer cloud backup could be overwritten"""
        try:
            _, response = dbx.files_download(f"{CLOUD_DIR}/{CLOUD_TIME_FILE}")
        except dropbox.exceptions.ApiError as e:
            if isinstance(e.error, dropbox.files.DownloadError) and e.error.is_path() and e.error.get_path().is_not_found():
                return 0, 0, ""
            raise
        try:
            lines = [line.strip() for line in response.content.decode().strip().split("\n")]
            scrobble_time = int(lines[0])
            source        = lines[1] if len(lines) > 1 else ""
            data_time     = int(lines[2]) if len(lines) > 2 and lines[2].isdigit() else 0
            return scrobble_time, data_time, source
        except (ValueError, IndexError) as e:
            utl_s.debug(f"Backup: unreadable time file of the cloud backup: {e}")
            return 0, 0, ""



    def prepare_upload(source: Path, work_dir: Path) -> Path:
        """compressed copy of fm.db without indexes (they are rebuilt after a download), returns the path of the .gz file
        secure_delete zeroes the pages of the dropped indexes, so they compress to almost nothing (no VACUUM needed, which would need even more space)"""
        from cogs.music.core.utl_caches import CacheUtils as utl_ca # here, so the backup to discord (reboot messenger) works without the music utilities
        copy = work_dir / "fm.db"
        BackupUtils.snapshot(source, copy)
        con = sqlite3.connect(copy)
        try:
            cur = con.cursor()
            cur.execute("PRAGMA secure_delete = ON")
            for (index,) in cur.execute("SELECT name FROM sqlite_master WHERE type = 'index' AND sql IS NOT NULL").fetchall():
                cur.execute(f"DROP INDEX IF EXISTS [{index}]")
            con.commit()
            utl_ca.drop_plays(con) # (the plays cache too: each instance builds it if its host setting is on, see utl_caches)
        finally:
            con.close()
        # checked here instead of the source: without indexes the check is faster, and it's exactly what is uploaded
        if not BackupUtils.readable(copy):
            raise ValueError(f"{CLOUD_DB} seems to be damaged, nothing was uploaded (the cloud backup stays as it is).")
        packed = work_dir / CLOUD_FILE
        with open(copy, "rb") as f_in, gzip.open(packed, "wb", compresslevel=GZIP_LEVEL) as f_out:
            shutil.copyfileobj(f_in, f_out, 16 * 1024 * 1024)
        copy.unlink()
        return packed



    def cloud_backup(ignore_setting: bool = False, overwrite_newer: bool = False) -> str:
        """uploads fm.db (compressed, without indexes) to the shared dropbox folder, returns a report for the bot channel (always contains 'cloud')
        nothing is uploaded if the cloud backup is as new as the local data, or newer (unless overwrite_newer)
        ignore_setting: ignores the host setting 'cloud backup' (savecloud command)
        blocking: run in a thread when called from the bot"""
        if not ignore_setting and not BackupUtils.cloud_switched_on():
            return "No cloud backup of scrobble data, since it's turned off (host setting `cloud backup`)."
        if not dropbox_enabled:
            return "No cloud backup of scrobble data, since the dropbox module is not installed."
        if not BackupUtils.cloud_keys_provided():
            return "No cloud backup of scrobble data, since no dropbox keys are provided."

        source = DATABASE_DIR / CLOUD_DB
        if not source.is_file():
            return "No scrobble data to back up to cloud."

        dbx      = dropbox.Dropbox(BackupUtils.dropbox_access_token())
        work_dir = None
        try:
            # compared: (newest scrobble, time of the data), so changes without new scrobbles are uploaded too
            local_time, local_modified           = BackupUtils.local_state()
            cloud_time, cloud_data, cloud_source = BackupUtils.cloud_state(dbx)
            if (cloud_time, cloud_data) >= (local_time, local_modified) and cloud_time > 0 and not overwrite_newer:
                if cloud_time == local_time and cloud_data >= local_modified:
                    return f"Cloud backup of scrobble data is already up to date (newest scrobble: <t:{cloud_time}:f>)."
                return (f"Skipped cloud backup, the scrobble data in the cloud is newer (cloud: <t:{cloud_time}:f>{f' from instance {cloud_source}' if cloud_source else ''}, local: <t:{local_time}:f>)."
                        + "\nUse `loadcloud` to get it, or `savecloud force` to overwrite it anyway.")

            work_dir  = BackupUtils.work_dir("cloud_backup")
            data_time = int(time.time()) - 1 # before the copy: writes during it count as newer than the upload
            packed    = BackupUtils.prepare_upload(source, work_dir)
            size      = round(packed.stat().st_size / 1024 / 1024, 1)
            utl_s.debug(f"Backup: uploading {CLOUD_FILE} ({size} MB)")
            BackupUtils.dropbox_upload(dbx, packed, f"{CLOUD_DIR}/{CLOUD_FILE}")

            # time file last, so it only describes completely uploaded data
            time_file = work_dir / CLOUD_TIME_FILE
            time_file.write_text(f"{local_time}\n{BackupUtils.instance_number()}\n{data_time}")
            BackupUtils.dropbox_upload(dbx, time_file, f"{CLOUD_DIR}/{CLOUD_TIME_FILE}")
        finally:
            if work_dir is not None:
                shutil.rmtree(work_dir, ignore_errors=True)
            dbx.close()
        return f"Uploaded scrobble data to cloud ({size} MB compressed, newest scrobble: <t:{local_time}:f>)."



    def put_in_place(unpacked: Path, target: Path) -> str:
        """puts a downloaded fm.db in place, returns an error text (empty if done)
        into an existing fm.db through sqlite (see snapshot): in WAL mode all of the new data first goes into its -wal file, and the checkpoint afterwards
        grows fm.db to the new size while the -wal still exists, so free disk space for both is needed (twice the download for an almost empty fm.db),
        without fm.db yet the file is moved there, after removing orphaned -wal/-shm files (they would be applied to it)"""
        if target.is_file():
            new, old = unpacked.stat().st_size, target.stat().st_size
            needed   = int((new + max(0, new - old)) * 1.1) # (10% margin: the -wal file also has frame headers, and there is the -shm file)
            free     = shutil.disk_usage(target.parent).free
            if free < needed:
                return f"Error: Not enough free disk space to load the cloud backup (needs about {needed // 1024**2:,} MB, {free // 1024**2:,} MB free). Nothing was replaced."
            BackupUtils.snapshot(unpacked, target)
            return ""
        for suffix in ["-wal", "-shm"]:
            target.with_name(target.name + suffix).unlink(missing_ok=True)
        target.parent.mkdir(parents=True, exist_ok=True)
        os.replace(unpacked, target)
        return ""



    def cloud_download(force: bool = False) -> tuple[bool, str]:
        """replaces the local fm.db with the cloud backup, if it is newer than the local data (or force)
        the file is downloaded, unpacked, checked and indexed before it replaces the local one, returns (whether it was replaced, report)
        blocking: run in a thread, the caller needs to block scrobble updates"""
        if not dropbox_enabled:
            return False, "Error: The dropbox module is not installed."
        if not BackupUtils.cloud_keys_provided():
            return False, "Error: No dropbox keys provided in the `.env` file."

        dbx      = dropbox.Dropbox(BackupUtils.dropbox_access_token())
        work_dir = TEMP_DIR / "cloud_download"
        try:
            cloud_time, cloud_data, cloud_source = BackupUtils.cloud_state(dbx)
            if cloud_time == 0:
                return False, "Could not find a valid cloud backup to draw from."
            source_text                = f" from instance {cloud_source}" if cloud_source else ""
            local_time, local_modified = BackupUtils.local_state()
            if (cloud_time, cloud_data) <= (local_time, local_modified) and not force:
                return False, f"Local scrobble data is already the newest (local: <t:{local_time}:f>, cloud backup{source_text}: <t:{cloud_time}:f>).\nUse with argument `force` to load the cloud backup anyway."

            shutil.rmtree(work_dir, ignore_errors=True)
            work_dir.mkdir(parents=True, exist_ok=True)
            packed   = work_dir / CLOUD_FILE
            unpacked = work_dir / "fm.db"
            utl_s.debug(f"Backup: downloading {CLOUD_FILE}")
            dbx.files_download_to_file(str(packed), f"{CLOUD_DIR}/{CLOUD_FILE}")
            with gzip.open(packed, "rb") as f_in, open(unpacked, "wb") as f_out:
                shutil.copyfileobj(f_in, f_out, 16 * 1024 * 1024)
            packed.unlink()
            if not BackupUtils.readable(unpacked):
                return False, "Error: The downloaded cloud backup seems to be broken, nothing was replaced."

            utl_s.debug("Backup: rebuilding the indexes of fm.db (this may take a while)")
            con = sqlite3.connect(unpacked)
            try:
                for statement in FM_INDEXES:
                    try:
                        con.execute(statement)
                    except sqlite3.OperationalError as e:
                        if "no such table" not in str(e):
                            raise
                        # (a table missing in an upload of an older version: created with its index after loading, see create_necessary_databases)
                con.commit()
            finally:
                con.close()

            target = DATABASE_DIR / CLOUD_DB
            error  = BackupUtils.put_in_place(unpacked, target)
            if error:
                return False, error
            if cloud_data > 0: # same data as the cloud: so it isn't uploaded again right away
                os.utime(target, (cloud_data, cloud_data))
            return True, f"Loaded scrobble data from cloud{source_text} (newest scrobble: <t:{cloud_time}:f>, before: <t:{local_time}:f>)."
        finally:
            shutil.rmtree(work_dir, ignore_errors=True)
            dbx.close()

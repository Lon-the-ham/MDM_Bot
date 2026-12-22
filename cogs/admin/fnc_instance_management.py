import asyncio
import os
import shutil
import zipfile

from cogs.utils.utl_discord  import DiscordUtils        as utl_d
from cogs.utils.utl_general  import GeneralUtils        as utl_g
from cogs.utils.utl_simple   import SimpleUtils         as utl_s
from cogs.utils.prc_bootload import BootLoadFunctions  as blf

from cogs.admin.utl_admin     import AdministrationUtils as utl_a
from cogs.admin.utl_backup    import BackupUtils         as utl_bu
from cogs.admin.utl_activity  import ActivityUtils      as utl_act
from cogs.music.utl_scrobbles import ScrobbleUtils     as utl_sc
from cogs.music.utl_music     import MusicUtils        as utl_m

SYNC_WAIT          = 90      # seconds an instance waits during a switch for the backup of the previously active instance
UPLOAD_NOTICE      = "...uploading scrobble data to cloud"
UPLOAD_NOTICE_WAIT = 60      # seconds to wait for the upload notice of the previously active instance
UPLOAD_WAIT        = 60 * 60 # seconds to wait for its upload to finish
BACKGROUND_TASKS   = set()   # references to running background tasks (cloud download after switch)



class AdministrationFunctions():

    async def botstatus(ctx) -> None:
        """sends the status of this instance (active or not, version)"""
        version = ctx.bot.version
        app_num = ctx.bot.bot_instance

        if app_num < 1:
            await ctx.send("Error: `bot_instance` in the `.env` file of this instance is missing or not a positive number, so it can't be switched on.")
        else:
            if ctx.bot.is_active():
                emoji    = utl_g.emoji("awoken")
                activity = "active"
            else:
                emoji    = utl_g.emoji("sleep")
                activity = "inactive"
            await ctx.send(f"This instance ({app_num}) is set `{activity}` {emoji}.\nMDM Bot {version}")



    def reload_from_databases(bot) -> None:
        """after databases were replaced (loadbackup, sync, troubleshoot): adds tables missing in older backups,
        then reloads what the bot keeps in memory from the databases (bot masters, moderated servers, cooldowns, genre aliases...)"""
        blf.create_necessary_databases(bot)
        bot.bot_master_ids = []
        blf.setup_bot_masters(bot)
        utl_a.register_application(bot)
        blf.setup_moderated_servers(bot)
        for guild in bot.guilds:
            blf.setup_server_databases(bot, guild.id)
        blf.setup_cooldown_settings(bot)
        blf.setup_botsettings_defaults()
        blf.setup_genre_aliases()
        utl_m.artist_tags_changed() # (fm.db may be another one: the genre tag index is rebuilt within a minute)



    async def replace_from_zip(ctx, zip_source, label: str) -> str:
        """replaces databases with the ones in a backup zip (only the files in the zip, never 0host.db and scrobble data)
        zip_source: discord attachment, label: text for the report (e.g. which backup)
        the caller takes care of inactivity and backing up the current databases, returns a report"""
        bot      = ctx.bot
        temp_dir = os.path.abspath("temp/loadbackup")
        try:
            shutil.rmtree(temp_dir, ignore_errors=True)
            os.makedirs(temp_dir, exist_ok=True)
            zip_path    = os.path.join(temp_dir, "backup.zip")
            extract_dir = os.path.join(temp_dir, "files")
            await zip_source.save(fp=zip_path)
            try:
                rel_paths = await asyncio.to_thread(utl_bu.extract_zip, zip_path, extract_dir)
            except (ValueError, zipfile.BadZipFile) as e:
                return f"Error with the zip file of {label}: {e}\nNothing was replaced."
            if len(rel_paths) == 0:
                return f"The zip file of {label} contains no .db files. Nothing was replaced."
            if utl_bu.looks_like_v3(extract_dir, rel_paths):
                return f"{label[:1].upper()}{label[1:]} looks like a backup of version 3, which has a different database structure. Nothing was replaced.\nUse `other/transfer_v3_to_v4.py` to transfer v3 databases."

            replaced, skipped, broken = await asyncio.to_thread(utl_bu.replace_databases, extract_dir, rel_paths)
            AdministrationFunctions.reload_from_databases(bot)
        finally:
            shutil.rmtree(temp_dir, ignore_errors=True)

        report = f"Replaced {len(replaced)} database{'s' if len(replaced) != 1 else ''} with {label}" + (f": {', '.join(replaced)}" if replaced else ".")
        if skipped:
            report += f"\nSkipped (never replaced via backup): {', '.join(skipped)}"
        if broken:
            report += f"\nSkipped (file not readable): {', '.join(broken)}"
        return report



    async def last_active_backups(bot) -> list[tuple]:
        """(last edited time, message) of the "`LAST ACTIVE`" backups of this bot's instances in the bot channel, newest posted first"""
        channel = await utl_act.bot_channel(bot)

        # from any bot account (users can't fake that): an instance doesn't necessarily know the application ids of the others
        backups = []
        async for msg in channel.history(limit=300): # newest first (by discord's time, not the devices' clocks)
            if msg.author.bot and "`LAST ACTIVE`" in msg.content and len(msg.attachments) > 0 and msg.attachments[0].filename.endswith(".zip"):
                try:
                    backups.append((int(msg.content.split("last edited: <t:")[1].split(":")[0]), msg))
                except Exception:
                    pass
        return backups



    async def load_backups(ctx) -> None:
        """replaces databases with the ones in the attached zip, the current databases are backed up first, the instance is inactive while replacing"""
        bot         = ctx.bot
        attachments = [a for a in ctx.message.attachments if a.filename.lower().endswith(".zip")]
        if len(attachments) == 0:
            await ctx.send("Attach a .zip file with the .db files you want to replace (e.g. a backup from the bot channel) to the command message.")
            return
        if not await utl_d.confirmation_check(ctx, "This replaces all databases contained in the zip file. The current databases are backed up first. Respond with `yes` or click ✅ to confirm."):
            return

        was_active = bot.is_active()
        report     = ""
        try:
            utl_act.set_activity(bot, False) # so no other commands change the databases meanwhile
            async with ctx.typing():
                await ctx.send("...backing up current databases")
                await AdministrationFunctions.make_backups(ctx, was_active, cloud=False)
                await ctx.send("...replacing databases")
                report = await AdministrationFunctions.replace_from_zip(ctx, attachments[0], "the uploaded backup")
                if report.startswith("Replaced"):
                    report += "\nA restart is recommended, so everything is loaded from the new databases."
        except Exception as e:
            utl_s.debug(f"Error while loading backup: {e}")
            report = f"Error while loading backup.```{e}```"
        finally:
            if was_active:
                utl_act.set_activity(bot, True)
            await ctx.send(report[:2000] or "done.")



    async def sync(ctx) -> None:
        """sync command (reaches all instances): the active instance posts a current backup, the inactive ones back up their databases and load it"""
        if ctx.bot.is_active():
            if not await utl_d.confirmation_check(ctx, "This is the active instance: it posts a current backup, which the inactive instances load. Respond with `yes` or click ✅ to confirm."):
                return
            async with ctx.typing():
                await AdministrationFunctions.make_backups(ctx, True, cloud=False)
            return
        if not await utl_d.confirmation_check(ctx, "This replaces the databases (except scrobble data) with a current backup of the active instance. The current databases are backed up first. Respond with `yes` or click ✅ to confirm."):
            return

        try:
            async with ctx.typing():
                await ctx.send("...backing up current databases")
                # not marked as last active, so it isn't picked as the newest backup to sync with
                await AdministrationFunctions.make_backups(ctx, False, cloud=False)
                await AdministrationFunctions.synchronise_databases(ctx, ctx.message.created_at)
        except Exception as e:
            utl_s.debug(f"Error while synchronising: {e}")
            await ctx.send(f"Error while synchronising.```{e}```"[:2000])



    async def make_backups(ctx, this_instance_was_active: bool = None, cloud: bool = True) -> None:
        """zip of all databases (except instance specific and scrobble ones) to the bot channel, scrobble data to the cloud (if set up)
        this_instance_was_active: activity before a switch (the switch sets the instance inactive before the backup), None: current activity
        cloud: False for safety backups before replacing databases (the scrobble data isn't replaced by them)"""
        bot     = ctx.bot
        channel = await utl_act.bot_channel(bot)
        try:
            await utl_bu.send_backup(channel, active=this_instance_was_active)
        except Exception as e:
            utl_s.debug(f"Error while making backup: {e}")
            await ctx.send(f"Error while trying to backup data.```{e}```"[:2000])

        # only the (previously) active instance uploads: an inactive one has older data, and a switching instance waits for the active one's upload
        was_active = utl_act.is_active_in_db() if this_instance_was_active is None else this_instance_was_active
        if cloud and was_active and utl_bu.cloud_switched_on():
            await channel.send(UPLOAD_NOTICE) # a switching instance waits for the report after this notice before downloading
            try:
                report = await asyncio.to_thread(utl_bu.cloud_backup)
            except Exception as e:
                report = f"Error during cloud backup of scrobble data.```{e}```"
            await channel.send(report[:2000])



    async def switch_instance(ctx, args: list[str]) -> None:
        """switches the active instance"""

        if len(args) == 0:
            await ctx.send("No argument provided. Command needs either integer argument (application index) or `off` argument.")
            return

        arg = args[0]
        if arg.lower() == "off":
            await AdministrationFunctions.switch_instance_off(ctx)
            return

        if not utl_s.represents_integer(arg):
            await ctx.send("Argument invalid. Command needs either integer argument (application index) or `off` argument.")
            return

        # every instance only decides whether it is the target itself: it doesn't necessarily know the registrations of the others
        # (each instance registers only itself), so an unknown index must not stop the other instances from switching
        app_index    = utl_s.force_integer(arg)
        own_index    = ctx.bot.bot_instance
        index_found, _ = utl_a.find_application_by_index(app_index)
        if not index_found and app_index != own_index:
            await ctx.send(f"Note: instance {app_index} is not registered on this instance (instance {own_index or '?'}), it will switch to inactive anyway.")

        confirmed = await utl_d.confirmation_check(ctx, "Are you sure you want to switch instances? Respond with `yes` or click ✅ to confirm.")

        if not confirmed:
            return

        # start actual switching
        await ctx.send("...starting switch")
        # the command message is the same for all instances: backups and upload notices of this switch are posted after it
        # (an instance's own message could be posted after the previously active instance's backup already)
        reference_time = ctx.message.created_at

        syncing = ''.join(args[1:]).lower() not in ["nosync", "nosynchronisation", "nonsync", "nosynch", "nosynchro", "nosynchronization"]

        async with ctx.typing():
            # save activity status for later
            this_instance_was_active = utl_act.is_active_in_db() and ctx.bot.is_active()

            # first set to inactive, so no other commands are executed
            utl_act.set_activity(ctx.bot, False)

            # then synchronise LOCAL databases
            await ctx.send("...creating backups")
            await asyncio.sleep(1)
            await AdministrationFunctions.make_backups(ctx, this_instance_was_active)

            if this_instance_was_active:
                await ctx.send("...awaiting")
                if syncing:
                    await asyncio.sleep(2)
            elif not syncing:
                await ctx.send("...skipping synchronisation")
            else:
                await ctx.send("...start synchronisation process")
                await AdministrationFunctions.synchronise_databases(ctx, reference_time)

            # then set the correct app to active
            if app_index == own_index and own_index > 0:
                utl_act.set_activity(ctx.bot, True)

                emoji = utl_g.emoji("awoken")
                try:
                    # marker: instances that are offline right now set themselves inactive when they are back
                    await utl_act.post_marker(ctx.bot, str(app_index))
                except Exception as e:
                    utl_s.debug("Error while trying to post activation marker:", e)
                    await ctx.send(f"⚠️ Could not post the activation marker in the activity thread of the bot channel (permission to create threads?): {e}")
                await utl_act.set_botrole(ctx.bot, True)

                # then sync CLOUD databases (scrobble data) in the background, if the host setting 'cloud backup' is on
                if syncing and not this_instance_was_active and utl_bu.cloud_switched_on():
                    await ctx.send("...scrobble data will be loaded from cloud in the background (scrobble updates are blocked until then)")
                    task = asyncio.create_task(AdministrationFunctions.synchronise_cloud(ctx, reference_time))
                    BACKGROUND_TASKS.add(task)
                    task.add_done_callback(BACKGROUND_TASKS.discard)
            else:
                # keep inactive
                emoji = utl_g.emoji("sleep")
                await utl_act.set_botrole(ctx.bot, False)

            await blf.set_discord_status(ctx.bot) # saved status if active, otherwise 'standby mode'
            await ctx.send(f"done {emoji}")



    async def switch_instance_off(ctx) -> None:

        confirmed = await utl_d.confirmation_check(ctx, "Are you sure you want to deactivate all bot instances? Respond with `yes` or click ✅ to confirm.")

        if not confirmed:
            return

        async with ctx.typing():
            this_instance_was_active = utl_act.is_active_in_db() and ctx.bot.is_active()
            utl_act.set_activity(ctx.bot, False)

            if this_instance_was_active:
                await asyncio.sleep(1)
                await AdministrationFunctions.make_backups(ctx, this_instance_was_active)

            try:
                # marker (posted by every online instance, since the active one might be the one that's offline):
                # an instance that is offline right now and still thinks it's active sets itself inactive when it's back
                # one after another (by instance number), so they don't all create the activity thread at the same time if it doesn't exist yet
                own_index = ctx.bot.bot_instance
                await asyncio.sleep(min(max(own_index - 1, 0), 10) * 5)
                await utl_act.post_marker(ctx.bot, "none")
            except Exception as e:
                utl_s.debug("Error while trying to post deactivation marker:", e)

            await utl_act.set_botrole(ctx.bot, False)
            await blf.set_discord_status(ctx.bot)
            await ctx.send("Shut down.")



    async def wait_for_cloud_upload(bot, posted_after) -> None:
        """waits until the upload of the previously active instance (notice posted after posted_after) is reported done
        returns right away if no upload notice appears within UPLOAD_NOTICE_WAIT seconds"""
        channel = await utl_act.bot_channel(bot)
        waited  = 0
        notice  = None
        while waited < UPLOAD_WAIT:
            # other bot accounts: an instance doesn't necessarily know the application ids of the others
            messages = [msg async for msg in channel.history(limit=500, after=posted_after) if msg.author.bot and msg.author.id != bot.user.id]
            if notice is None:
                notice = next((msg for msg in messages if msg.content.startswith(UPLOAD_NOTICE)), None)
                if notice is None and waited >= UPLOAD_NOTICE_WAIT:
                    return # previously active instance doesn't upload
            if notice is not None and any(msg.author.id == notice.author.id and msg.created_at > notice.created_at and "cloud" in msg.content.lower() for msg in messages):
                return # upload report posted
            await asyncio.sleep(10)
            waited += 10



    async def synchronise_cloud(ctx, reference_time) -> None:
        """(switch, newly active instance) loads the newest scrobble data from the cloud, if it is newer than the local data
        waits for the upload of the previously active instance first, scrobble updates are blocked meanwhile"""
        if not utl_sc.block_update("cloud download after switch"):
            await ctx.send("Skipped loading scrobble data from cloud, since a scrobble update is running. Use `loadcloud` later.")
            return
        try:
            await AdministrationFunctions.wait_for_cloud_upload(ctx.bot, reference_time)
            report = await asyncio.to_thread(utl_bu.cloud_download, False)
            if report.startswith("Loaded"):
                blf.create_necessary_databases(ctx.bot) # tables missing in an upload of an older version
                utl_m.artist_tags_changed() # (another fm.db: the genre tag index is rebuilt within a minute)
        except Exception as e:
            utl_s.debug(f"Error while loading scrobble data from cloud: {e}")
            report = f"Error while trying to sync with cloud data.```{e}```"
        finally:
            utl_sc.unblock_update()
        await ctx.send(report[:2000])



    async def synchronise_databases(ctx, posted_after=None) -> None:
        """replaces the databases (except 0host.db and scrobble data) with the newest "`LAST ACTIVE`" backup in the bot channel
        the caller sets the instance inactive and backs up the current databases first (sync command, switch)
        posted_after: waits up to SYNC_WAIT seconds for the backup the (previously) active instance posts after this time"""
        prefix  = ctx.bot.prfx
        backups = await AdministrationFunctions.last_active_backups(ctx.bot)
        if posted_after is not None:
            waited = 0
            while not any(msg.created_at > posted_after for _, msg in backups) and waited < SYNC_WAIT:
                await asyncio.sleep(5)
                waited += 5
                backups = await AdministrationFunctions.last_active_backups(ctx.bot)
            if not any(msg.created_at > posted_after for _, msg in backups):
                await ctx.send("No new backup of the (previously) active instance appeared, using the newest one available.")
        if len(backups) == 0:
            await ctx.send(f"Could not find a backup of the last active instance in the bot channel (last 300 messages). Please synchronise manually via `{prefix}loadbackup` and attaching a zip file.")
            return
        timestamp, message = backups[0]
        await ctx.send(f"...syncing with backup from <t:{timestamp}:f>")
        report = await AdministrationFunctions.replace_from_zip(ctx, message.attachments[0], f"the backup from <t:{timestamp}:f>")
        await ctx.send(report[:2000])



    #########################################################################################################
    ##                                       troubleshooting                                               ##
    #########################################################################################################



    async def restore_from_backups(ctx, broken_files: list[str]) -> list[str]:
        """replaces broken files with readable versions from the newest 'LAST ACTIVE' backups in the bot channel
        returns the files that could not be restored (also if a backup fails, so fixed files are never reported as broken)"""
        backups   = await AdministrationFunctions.last_active_backups(ctx.bot)
        remaining = list(broken_files)
        temp_dir  = os.path.abspath("temp/restore")

        for timestamp, msg in backups:
            if len(remaining) == 0:
                break
            try:
                shutil.rmtree(temp_dir, ignore_errors=True)
                os.makedirs(temp_dir, exist_ok=True)
                zip_path = os.path.join(temp_dir, "backup.zip")
                await msg.attachments[0].save(fp=zip_path)
                rel_paths = await asyncio.to_thread(utl_bu.extract_zip, zip_path, temp_dir)
                if utl_bu.looks_like_v3(temp_dir, rel_paths): # same message format, e.g. its botsettings.db would be readable but wrong
                    continue

                for path in list(remaining):
                    candidate = os.path.join(temp_dir, path)
                    if os.path.isfile(candidate) and utl_bu.readable(candidate):
                        os.replace(candidate, os.path.join("databases", path))
                        remaining.remove(path)
                        await ctx.send(f"Fixed {path} with backup from <t:{timestamp}:f>.")
            except Exception as e:
                utl_s.debug(f"Skipping backup from {timestamp}: {e}")

        shutil.rmtree(temp_dir, ignore_errors=True)
        return remaining



    async def troubleshoot(ctx) -> None:
        prefix = ctx.bot.prfx

        def find_broken() -> list[str]:
            return [utl_bu.relative(path) for path in utl_bu.database_files(include_protected=True) if not utl_bu.readable(path)]

        await ctx.send("...checking all databases (the scrobble data can take a while)")
        async with ctx.typing():
            broken_files = await asyncio.to_thread(find_broken) # reads every page of every database, the bot keeps responding meanwhile

        if len(broken_files) == 0:
            await ctx.send("No errors detected. All available database files seem to be readable.")
            return

        await ctx.send(f"Issues detected with: {', '.join(broken_files)}\nLooking for solutions...")

        # 0host.db and the scrobble data are not in the discord backups
        protected  = [path for path in broken_files if utl_bu.protected(path)]
        restorable = [path for path in broken_files if path not in protected]
        async with ctx.typing():
            remaining = await AdministrationFunctions.restore_from_backups(ctx, restorable)
        if len(remaining) < len(restorable):
            AdministrationFunctions.reload_from_databases(ctx.bot) # the restored files take effect right away
        broken_files = remaining + protected

        if len(broken_files) == 0:
            await ctx.send("Done.")
            return

        hints = []
        if len(broken_files) > len(protected):
            hints.append(f"Put the backup files you want as replacement in a .zip folder and upload it with `{prefix}loadbackup` to replace the files.")
        if any(path.startswith("music/") for path in protected):
            hints.append(f"The scrobble data (music/) can be replaced with the cloud backup via `{prefix}loadcloud force`.")
        if "0host.db" in protected:
            hints.append("0host.db (host settings and activity of this instance) is in no backup, delete it to have it created anew.")
        await ctx.send(f"The following databases could not be fixed automatically:\n{', '.join(broken_files)}\n\n" + "\n".join(hints) + "\n______")
        if await utl_d.confirmation_check(ctx, "In case there are no suitable backup files: Do you want to delete the corrupted files?\nRespond with `yes` or click ✅ to confirm, skip with `no`."):
            for path in broken_files:
                try:
                    os.remove(os.path.join("databases", path))
                except Exception as e:
                    utl_s.debug(f"Error while trying to delete {path}: {e}")
            await ctx.send("Removed corrupted files. Restart the bot so they are created again.")

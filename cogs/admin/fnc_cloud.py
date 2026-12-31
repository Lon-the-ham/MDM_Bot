import asyncio

from cogs.admin.utl_backup         import BackupUtils       as utl_bu
from cogs.music.core.utl_scrobbles import ScrobbleUtils     as utl_sc
from cogs.music.core.utl_music     import MusicUtils        as utl_m
from cogs.music.stats.utl_crowns   import CrownUtils        as utl_cr
from cogs.utils.prc_bootload       import BootLoadFunctions as blf
from cogs.utils.utl_discord        import DiscordUtils      as utl_d



class CloudFunctions():

    async def download(bot, force: bool) -> str:
        """loads the cloud backup and adapts the rest to the new fm.db, returns the report (the caller needs to block scrobble updates)"""
        loaded, report = await asyncio.to_thread(utl_bu.cloud_download, force)
        if loaded:
            blf.create_necessary_databases(bot) # tables missing in an upload of an older version
            await asyncio.to_thread(utl_cr.clean_up_crowns) # (they aren't in fm.db, its artist aliases can be others)
            utl_m.artist_tags_changed() # (another fm.db: the genre tag index is rebuilt within a minute)
        return report



    async def load_databases_from_cloud(ctx, args: list[str]):
        """replaces the local scrobble databases with the newest cloud backup (of any instance), if it is newer (or with argument 'force')"""
        force  = any(arg.lower() == "force" for arg in args)
        if not await utl_d.confirmation_check(ctx, f"This replaces the local scrobble data with the newest cloud backup{'' if force else ' (if it is newer)'}. Respond with `yes` or click ✅ to confirm."):
            return
        if not await utl_sc.acquire_pipe(ctx, "cloud download", "loading the cloud backup"):
            return

        await ctx.send("...checking cloud backups, downloading can take a while")
        try:
            async with ctx.typing():
                report = await CloudFunctions.download(ctx.bot, force)
        except Exception as e:
            report = f"Error while loading cloud backup.```{e}```"
        finally:
            utl_sc.unblock_update()
        await ctx.send(report[:2000])



    async def save_databases_to_cloud(ctx, args: list[str]):
        """uploads the scrobble data to dropbox, regardless of the host setting 'cloud backup' (only needs dropbox module and keys)
        with argument 'force' also if the cloud backup is newer than the local data"""
        force = any(arg.lower() == "force" for arg in args)
        if force and not await utl_d.confirmation_check(ctx, "This overwrites the cloud backup even if it is newer than this instance's scrobble data. Respond with `yes` or click ✅ to confirm."):
            return
        await ctx.send("...uploading scrobble data to cloud, this may take a while")
        async with ctx.typing():
            try:
                report = await asyncio.to_thread(utl_bu.cloud_backup, True, force) # ignore the 'cloud backup' setting
            except Exception as e:
                report = f"Error during cloud backup of scrobble data.```{e}```"
        await ctx.send(report[:2000])

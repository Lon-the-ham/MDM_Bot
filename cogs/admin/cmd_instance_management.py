from   discord.ext                        import commands
from   cogs.utils.utl_checks              import ComCheckUtils           as utl_c
from   cogs.admin.fnc_instance_management import AdministrationFunctions as fnc_adm
from   cogs.admin.fnc_cloud               import CloudFunctions          as fnc_clo
from   cogs.admin.fnc_host_settings       import HostSettingsFunctions   as fnc_hs

# COG for management of different bot instances
# relevant if this application is hosted on multiple bot accounts for redundancy
# otherwise probably only the backup function is important



class Administration_of_Bot_Instance(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot



    @commands.command(name='status', aliases = ["instancestatus"])
    @commands.check(utl_c.check_is_bot_master)
    @commands.check(utl_c.check_is_main_server)
    async def _botstatus(self, ctx):
        """🔒 Shows bot instance's status

        Shows for each instance whether the bot is active or inactive, as well as its current version.
        """
        await fnc_adm.botstatus(ctx)



    @commands.command(name='loadbackup', aliases = ["loaddatabases"])
    @commands.check(utl_c.check_is_bot_master)
    @commands.check(utl_c.check_is_main_server)
    async def _load_backups(self, ctx):
        """🔒 Upload DBs and synchronise

        Attach a .zip of .db files (e.g. a backup): replaces those databases, after backing up the current ones.
        """
        await fnc_adm.load_backups(ctx)



    @commands.command(name='makebackup', aliases = ["backup", "makebackups", "savebackup", "savebackups", "backups"])
    @commands.check(utl_c.check_is_bot_master)
    @commands.check(utl_c.check_is_main_server)
    async def _make_backups(self, ctx):
        """🔒 Backup of all databases

        Posts a .zip of the databases (without scrobble data) in the bot channel.
        """
        await fnc_adm.make_backups(ctx)



    @commands.command(name='switch', aliases = ["instance", "instances"])
    @commands.check(utl_c.check_is_bot_master)
    @commands.check(utl_c.check_is_main_server)
    async def _switch(self, ctx, *, args: str = ""):
        """🔒 Switches bot instance

        `<prefix>switch <1/2/3/off>` (add `nosync` to keep this instance's databases)
        """
        await fnc_adm.switch_instance(ctx, args.split())



    @commands.command(name='sync', aliases = ['synchronise', "synchronize"])
    @commands.check(utl_c.check_is_bot_master)
    @commands.check(utl_c.check_is_main_server)
    async def _synchronise(self, ctx):
        """🔒 Sync databases between instances

        The inactive instances take over the databases of the active one (without scrobble data).
        """
        await fnc_adm.sync(ctx)



    @commands.command(name='troubleshoot', aliases = ['trouble','troubles'])
    @commands.check(utl_c.check_is_bot_master)
    @commands.check(utl_c.check_is_main_server)
    async def _troubleshoot(self, ctx):
        """🔒 Looks for problems and solutions with the database files

        Replaces broken database files with the newest backups in the bot channel.
        """
        await fnc_adm.troubleshoot(ctx)



    @commands.command(name="hostsetting", aliases = ["hostcom", "hostcommand", "hostset"])
    async def _hostsetting(self, ctx, *, args: str = ""):
        """🔒💻 Settings only for the host of a bot instance

        `<prefix>hostsetting <instance> <setting> <value>` (instance `0` for all), e.g. `<prefix>hostsetting 0 cloud backup on`
        Settings like `reboot time`, `scrobbling`, `cloud backup`, `week start`, `music info auto fetch`, ...
        """
        # no check here: every instance decides whether it is addressed, and only then whether the user is its host
        await fnc_hs.host_setting(ctx, args.split())



    #########################################################################################################
    ##                                         cloud stuff                                                 ##
    #########################################################################################################



    @commands.command(name='loadcloud', aliases = ["cloudload"])
    @commands.check(utl_c.check_is_bot_master)
    @commands.check(utl_c.check_is_main_server)
    async def _load_cloud_backups(self, ctx, *, args: str = ""):
        """🔒 Retrieves the newest scrobble data from cloud

        Loads the Dropbox backup if it is newer than the local data (`<prefix>loadcloud force`: anyway).
        """
        await fnc_clo.load_databases_from_cloud(ctx, args.split())



    @commands.command(name='savecloud', aliases = ["cloudsave"])
    @commands.check(utl_c.check_is_active) # only the active instance: several instances uploading at once would overwrite each other
    @commands.check(utl_c.check_is_bot_master)
    @commands.check(utl_c.check_is_main_server)
    async def _save_cloud_backups(self, ctx, *, args: str = ""):
        """🔒 Uploads the scrobble data to cloud

        Uploads to Dropbox unless the backup there is newer (`<prefix>savecloud force`: anyway).
        """
        await fnc_clo.save_databases_to_cloud(ctx, args.split())



async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(Administration_of_Bot_Instance(bot))
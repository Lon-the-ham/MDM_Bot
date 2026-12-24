# MAIN PYTHON FILE

import discord
import traceback

from discord.ext import commands

from cogs.admin.utl_activity    import ActivityUtils        as utl_act
from cogs.admin.utl_admin       import AdministrationUtils  as utl_a
from cogs.utils.prc_bootload    import Environment          as env
from cogs.utils.prc_bootload    import BootLoadFunctions    as blf
from cogs.utils.utl_checks      import ComCheckUtils        as utl_c
from cogs.utils.utl_discord     import DiscordUtils         as utl_d
from cogs.utils.utl_general     import GeneralUtils         as utl_g
from cogs.utils.utl_simple      import SimpleUtils          as utl_s

environment = env()



class MDMBot(commands.Bot):

    def __init__(self):
        super().__init__(
            case_insensitive = True,
            command_prefix   = environment.prefix,
            help_command     = None,
            intents          = discord.Intents.all(),
            # texts users wrote (reminders, translations, gpt answers...) are sent back: they must never ping @everyone/@here or roles
            allowed_mentions = discord.AllowedMentions(everyone=False, roles=False, users=True, replied_user=True)
            )
        self.before_invoke(MDMBot.log_command)

        self.activity_status            = -1
        self.version                    = "??"
        self.bot_channel_id             = environment.bot_channel_id
        self.bot_instance               = environment.bot_instance
        self.host_id                    = environment.host_user_id
        self.main_guild_id              = environment.main_guild_id
        self.main_extension_dict        = environment.main_extension_dict
        self.optional_extension_dict    = environment.optional_extension_dict
        self.prfx                       = environment.prefix
        self.reboot_time_string         = environment.reboot_time_string
        self.webinfo_import             = environment.webinfo_import
        self.bot_master_ids             = []
        self.cooldown_settings          = {}
        self.modtier_settings           = {}
        self.moderated_server_ids       = []
        self.failed_extensions          = [] # main cogs that could not be loaded (reported in the bot channel after login)
        self.setup_done                 = False # on_ready setup only once (on_ready can fire again after reconnects)



    #########################################################################################################
    ##                                         direct checks                                               ##
    #########################################################################################################


    def is_active(self):
        return (self.activity_status > 0)



    def is_moderated_server(self, server_id: int):
        return (server_id in self.moderated_server_ids)



    @staticmethod
    async def log_command(ctx):
        """every command that runs (after its checks passed)"""
        place = f"{ctx.guild.name} #{ctx.channel}" if ctx.guild is not None else "DMs"
        utl_s.log(f"command {ctx.command.qualified_name} by {ctx.author} ({ctx.author.id}) in {place}")



    #########################################################################################################
    ##                                           bot setup                                                 ##
    #########################################################################################################



    @staticmethod
    def extension_enabled(setting) -> bool:
        """extensions are loaded unless their .env entry is 'false'"""
        return setting is None or str(setting).lower().strip() != "false"



    async def setup_hook(self):
        # before the cogs are loaded: the time loops already read and write settings when they are created (new instances have no databases yet)
        try:
            blf.create_necessary_databases(self)
        except Exception as e:
            utl_s.error(f"> error while creating databases: {e}")
            utl_s.error(traceback.format_exc())

        # a cog that can't be loaded doesn't stop the others
        for ext, setting in self.main_extension_dict.items():
            if not MDMBot.extension_enabled(setting):
                utl_s.debug(f"> cog {ext} disabled")
                continue
            try:
                await self.load_extension(ext)
            except commands.ExtensionError as e:
                original = getattr(e, "original", e) # ExtensionFailed wraps the actual exception
                self.failed_extensions.append(ext)
                utl_s.error(f"> error: cog {ext} could not be loaded: {original}")
                utl_s.error(''.join(traceback.format_exception(type(original), original, original.__traceback__)))

        # optional cogs are not part of the repository: silently skipped if they don't exist
        for ext, setting in self.optional_extension_dict.items():
            if not MDMBot.extension_enabled(setting):
                continue
            try:
                await self.load_extension(ext)
                utl_s.debug(f"> optional cog {ext} enabled")
            except commands.ExtensionNotFound:
                pass
            except commands.ExtensionError as e:
                utl_s.debug(f"> optional cog {ext} could not be loaded: {getattr(e, 'original', e)}")



    async def on_ready(self):
        utl_s.log(f"event ready: logged in as {self.user}")
        if self.setup_done:
            # on_ready also fires after reconnects with a new session: no second setup (it would e.g. clear the temp folder while a backup is using it), but another instance might have been activated meanwhile
            await utl_act.enforce_single_activity(self)
            return
        try:
            # setup/load meta information (the databases are created in setup_hook)
            blf.setup_botsettings_defaults()
            blf.setup_genre_aliases()
            blf.setup_moderated_servers(self)
            for guild in self.guilds:
                blf.setup_server_databases(self, guild.id)
            self.activity_status = blf.load_activeness()
            self.version         = blf.getsave_version_from_file()

            blf.set_reboot_time(self.reboot_time_string)
            blf.clear_db_residue()
            await utl_act.instance_wide_activity_check(self)
            await utl_d.set_discord_status(self) # after the activity check: inactive instances show 'standby mode'
            blf.setup_cooldown_settings(self)
            self.cooldown_ram_db = blf.setup_cooldown_in_memory_db()
            blf.setup_webinfo_import(self)
            blf.setup_bot_masters(self)
            utl_a.register_application(self)
            self.setup_done = True

            # announce presence
            channel = await utl_d.bot_channel(self)
            emoji   = utl_g.emoji("login")
            await channel.send(f'`I have logged in` {emoji}')
            if self.failed_extensions:
                names = ', '.join(f"`{ext.split('.')[-1]}`" for ext in self.failed_extensions)
                await channel.send(f"⚠️ Could not load: {names}. Their features don't work until this is fixed and the bot restarted, see the console output for details."[:2000])

        except Exception as e:
            utl_s.error(f"> error in executing on_ready: {e}")
            utl_s.error(traceback.format_exc())
            if self.activity_status == -1:
                utl_s.error("Error: failed loading, please restart")



    async def on_command_error(self, ctx, error):
        # one handler for all commands (error messages, permission notes, detailed error reporting), unknown commands are ignored
        if isinstance(error, commands.CommandNotFound):
            return
        await utl_c.error_handling(ctx, error)



    async def on_resumed(self):
        # reconnected after a connection loss (without new login): another instance might have been activated meanwhile
        utl_s.log("event resumed: reconnected")
        await utl_act.enforce_single_activity(self)



    async def on_guild_join(self, guild):
        blf.setup_server_databases(self, guild.id)
        moderation = "moderation enabled" if self.is_moderated_server(guild.id) else "QoL only"
        utl_s.log(f"event guild join: joined server {guild.name} ({guild.id}): {moderation}")


###################################

bot = MDMBot()
bot.run(environment.discord_token)

###################################
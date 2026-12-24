from   discord.ext                    import commands
from   cogs.utils.utl_checks          import ComCheckUtils       as utl_c
from   cogs.general.fnc_shenanigans   import ShenaniganFunctions as fnc_sh

# COG for fun commands and custom trigger/responses
# entries are server specific (databases/<server id>/shenanigans.db), in DMs the main server's entries are used



class Shenanigans(commands.Cog):
    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot



    def cog_check(self, ctx) -> bool:
        # every command of this cog only runs on the active instance
        return utl_c.check_is_active(ctx)



    @commands.command(name='sudo', aliases = ['please', 'pls'])
    async def _sudo(self, ctx: commands.Context, *, args: str = ""):
        """sudo do something

        `<prefix>sudo <command>` answers with one of the responses added for that command.
        """
        await fnc_sh.sudo(ctx, args.split())



    @commands.command(name='inspire', aliases = ['inspiration'])
    async def _inspire(self, ctx: commands.Context):
        """quote that may or may not be inspiring"""
        await fnc_sh.inspire(ctx)



    @commands.command(name='mrec', aliases = ['memerec', 'memerecommendation'])
    async def _mrec(self, ctx: commands.Context, *, args: str = ""):
        """possibly great recommendation

        `<prefix>mrec` for a random one, `<prefix>mrec <filter name>` for a certain kind.
        """
        await fnc_sh.mrec(ctx, args.split())



    #########################################################################################################
    ##                                      commands to fill the database                                  ##
    #########################################################################################################



    @commands.command(name='shenaniganadd', aliases = ['addshenanigans', 'addshenanigan', 'shenanigansadd'])
    @commands.guild_only()
    @commands.has_permissions(manage_guild=True)
    async def _add_a_shenanigan(self, ctx: commands.Context, *, args: str = ""):
        """🔒 Adds DB entry

        `<prefix>addshenanigan <table> <arg>;; <arg>` with the table `inspire`, `mrec`, `sudo`, `customtext` or `customreact`.
        `inspire`: quote;; optional author;; optional link
        `mrec`: link;; optional filter name;; optional filter alias
        `sudo`: command name;; response;; optional second response
        `customtext`: trigger text;; response text;; optional trigger type (`standard`, `strict` or `include`)
        `customreact`: trigger text;; reaction emoji(s);; optional trigger type (`standard`, `strict` or `include`)
        """
        await fnc_sh.add(ctx, args)



    @commands.command(name='shenaniganedit', aliases = ['editshenanigan', 'editshenanigans', 'shenanigansedit'])
    @commands.guild_only()
    @commands.has_permissions(manage_guild=True)
    async def _edit_a_shenanigan(self, ctx: commands.Context, *, args: str = ""):
        """🔒 Replaces DB entry

        `<prefix>editshenanigan <table> <id> <arg>;; <arg>`: replaces the entry with that ID by the new one (the ID stays), the arguments are the same as in `<prefix>addshenanigan`.
        """
        await fnc_sh.edit(ctx, args)



    @commands.command(name='shenaniganremove', aliases = ['removeshenanigans', 'shenanigansremove', 'removeshenanigan', 'deleteshenanigan', 'deleteshenanigans', 'shenanigandelete', 'shenanigansdelete'])
    @commands.guild_only()
    @commands.has_permissions(manage_guild=True)
    async def _remove_a_shenanigan(self, ctx: commands.Context, *, args: str = ""):
        """🔒 Removes DB entry

        `<prefix>removeshenanigan <table> <id>` (`inspire`, `mrec`, `sudo` or `custom`), e.g. `<prefix>removeshenanigan sudo 12`
        """
        await fnc_sh.remove(ctx, args.split())



    @commands.command(name='shenaniganshow', aliases = ['showshenanigan', 'showshenanigans', 'shenanigansshow'])
    @commands.guild_only()
    @commands.has_permissions(manage_guild=True)
    async def _show_shenanigans(self, ctx: commands.Context, *, args: str = ""):
        """🔒 Shows DB entries

        `<prefix>shenaniganshow <table>` (`inspire`, `mrec`, `sudo` or `custom`)
        """
        await fnc_sh.show(ctx, args.split())



    #########################################################################################################
    ##                                         response event                                              ##
    #########################################################################################################



    @commands.Cog.listener()
    async def on_message(self, message):
        if not self.bot.is_active():
            return
        if message.author.bot or message.guild is None:
            return
        await fnc_sh.custom_response(self.bot, message)



async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(Shenanigans(bot))

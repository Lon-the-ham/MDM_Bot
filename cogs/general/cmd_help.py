from   discord.ext              import commands
from   cogs.utils.utl_checks    import ComCheckUtils as utl_c
from   cogs.general.fnc_help    import HelpFunctions as fnc_hlp

# COG for help, bot availability and server info



class Help(commands.Cog):
    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot



    def cog_check(self, ctx) -> bool:
        # every command of this cog only runs on the active instance
        return utl_c.check_is_active(ctx)



    @commands.group(name='help', aliases = ['halp'], invoke_without_command=True, case_insensitive=True)
    async def _help(self, ctx, *, args: str = ""):
        """shows command info

        `<prefix>help` lists all categories with their commands.
        `<prefix>help <number>` (or `<prefix>help cog <number/name>`) shows a category, `<prefix>help <command>` a command.
        Mods can add `simple` or `mod` to hide or only show mod commands, e.g. `<prefix>help mod 2`."""
        async with ctx.typing():
            await fnc_hlp.help(ctx, args.split())



    @_help.command(name="cog", aliases = ["cat", "category"])
    async def _help_cog(self, ctx, *, args: str = ""):
        """Shows commands of a cog

        Takes the cog's number or name, e.g. `<prefix>help cog 1`."""
        async with ctx.typing():
            await fnc_hlp.help_cog(ctx, args.split())



    #########################################################################################################
    ##                                            info                                                     ##
    #########################################################################################################



    @commands.command(name='test')
    async def _test(self, ctx):
        """check availability

        The bot will reply with a message if online and active.
        """
        await ctx.send('`I am online!`')



    @commands.command(name='version', aliases = ["v"])
    async def _botversion(self, ctx):
        """shows version of the bot
        """
        await ctx.send(f"MDM Bot {self.bot.version}")



    @commands.command(name='info', aliases = ["serverinfo"])
    @commands.guild_only()
    async def _serverinfo(self, ctx):
        """shows server information
        """
        await fnc_hlp.serverinfo(ctx)



async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(Help(bot))

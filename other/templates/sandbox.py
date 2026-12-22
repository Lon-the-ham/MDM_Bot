# SANDBOX COG FOR CUSTOM STUFF
# copy this file into the cogs folder (cogs/sandbox.py), it is git-ignored there
# it's loaded on start unless the .env file contains: sandbox = false



from   discord.ext            import commands
from   cogs.utils.utl_checks  import ComCheckUtils as utl_c



class SandBox(commands.Cog):
    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot



    def cog_check(self, ctx) -> bool:
        # every command of this cog only runs on the active instance
        return utl_c.check_is_active(ctx)



    @commands.command(name='sandbox', aliases = ['boxsand'])
    async def _sandbox_test(self, ctx, *, args: str = ""):
        """help text
        """
        await ctx.send('Sandbox was loaded!')

    # new commands can go here:
    # make sure to change the 3 following things within angles <> for each function:
    # 1. name = <'sandbox'>
    # 2. aliases = <['boxsand']>
    # 3. async def <_sandbox_test>(self, ctx, *, args: str = ""):
    #
    # the arguments of the command are in args (as one string, e.g. args.split() for a list of words)
    # errors are handled for all commands by the bot (on_command_error in mdmbot.py), no error handler needed
    # (do not use an already existing command name. you can check this by using `-help name` within discord. if the response is "Don't think I got that command, chief!" then you're good to go)



# don't change this:
async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(SandBox(bot))

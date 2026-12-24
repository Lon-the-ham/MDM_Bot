from   discord.ext                 import commands
from   cogs.utils.utl_checks       import ComCheckUtils       as utl_c
from   cogs.utils.utl_general      import GeneralUtils        as utl_g
from   cogs.userown.fnc_pingterest import PingterestFunctions as fnc_pi

# COG FOR PINGABLE INTERESTS
# pingterests are saved per server (community.db), so they work on all servers



def check_pingterests_enabled(ctx) -> bool:
    if ctx.guild is None:
        raise commands.CheckFailure("Error: Pingterests only work on servers.")
    if not utl_g.functionality_enabled(ctx.guild.id, "pingable interests functionality"):
        raise commands.CheckFailure("The pingable interest functionality is turned off on this server.")
    return True



def check_pingterest_admin(ctx) -> bool:
    """server_settings permission (on servers without moderation: members with manage server permission)"""
    if ctx.guild is None or not utl_c.has_permission(ctx.bot, ctx.author, "server_settings"):
        raise commands.CheckFailure("Error: Permission denied.\n-# You'd need a moderator role with `server_settings` permission.")
    return True



class Pingable_Interests(commands.Cog):
    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot



    def cog_check(self, ctx) -> bool:
        # every command of this cog only runs on the active instance and where the pingterest functionality is enabled
        return utl_c.check_is_active(ctx) and check_pingterests_enabled(ctx)



    @commands.command(name='pingterest', aliases=['newpingterest', 'pingableinterest', 'createpi', 'newpi', 'pi'])
    async def _pingterest(self, ctx, *, args: str = ""):
        """(New) PI + message

        `<prefix>pi <name>` creates the pingterest if needed and sends a message to join it by reacting.
        """
        await fnc_pi.create(ctx, args)



    @commands.command(name='joinpi', aliases=['joinpingterest'])
    async def _joinpi(self, ctx, *, args: str = ""):
        """Join pingable interest

        `<prefix>joinpi <name>`
        """
        await fnc_pi.join(ctx, args)



    @commands.command(name='leavepi', aliases=['leavepingterest'])
    async def _leavepi(self, ctx, *, args: str = ""):
        """Leave pingable interest

        `<prefix>leavepi <name>`
        """
        await fnc_pi.leave(ctx, args)



    @commands.command(name='listmypi', aliases=['listmypis', 'listmypingterests', 'listmypingterest'])
    async def _listmypi(self, ctx, *, args: str = ""):
        """Lists your pingterests

        Use `<prefix>listmypi compact` to not show each pingterest in a separate line.
        """
        await fnc_pi.list_mine(ctx, args.split())



    @commands.command(name='pisubs', aliases=['pisubscribers'])
    async def _pisubs(self, ctx, *, args: str = ""):
        """Lists subscribers of given pingterest

        Use `<prefix>pisubs <name> compact` to not display entries one per line.
        """
        await fnc_pi.subscribers(ctx, args.split())



    @commands.command(name='listallpi', aliases=['listpi', 'listpis', 'listallpis', 'listallpingterests', 'listallpingterest'])
    async def _listallpi(self, ctx, *, args: str = ""):
        """Lists all pingterests of this server

        Use `<prefix>listallpi compact` to not display entries one per line.
        """
        await fnc_pi.list_all(ctx, args.split())



    @commands.command(name='ping', aliases=['pingall'])
    async def _ping(self, ctx, *, args: str = ""):
        """Pings members of PI

        `<prefix>ping <name>` or `<prefix>ping <name>, <message>`
        """
        await fnc_pi.ping(ctx, args)



    @commands.command(name='clearpi', aliases=['clearpingterest'])
    @commands.check(check_pingterest_admin)
    async def _clearpi(self, ctx, *, args: str = ""):
        """🔒 Removes given pingterest

        `<prefix>clearpi <name>`
        """
        await fnc_pi.clear(ctx, args)



    @commands.command(name='clearallpi', aliases=['clearallpis', 'clearallpingterest', 'clearallpingterests'])
    @commands.check(check_pingterest_admin)
    async def _clearallpi(self, ctx):
        """🔒 Removes all pingterests of this server"""
        await fnc_pi.clear_all(ctx)



async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(Pingable_Interests(bot))

from   discord.ext                      import commands
from   cogs.utils.utl_checks             import ComCheckUtils             as utl_c
from   cogs.admin.fnc_servermoderation   import ServerModerationFunctions as fnc_mod

# COG for mod features such as banning, kicking, timing out users
# permissions: moderator tiers (permissions table in botsettings.db), members with manage server permission count as tier 1



class Administration_of_Server(commands.Cog):
    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot



    def cog_check(self, ctx) -> bool:
        # every command of this cog only runs on the active instance
        return utl_c.check_is_active(ctx)



    @commands.command(name='ban', aliases = ['userban'])
    @commands.check(utl_c.check_mod_permission("ban"))
    async def _ban(self, ctx: commands.Context, *, args: str = ""):
        """🔒 ban user from server

        `<prefix>ban <user> <reason>` (users not on the server by ID)
        """
        await fnc_mod.ban(ctx, args.split())



    @commands.command(name='kick', aliases = ['userkick'])
    @commands.check(utl_c.check_mod_permission("kick"))
    async def _kick(self, ctx: commands.Context, *, args: str = ""):
        """🔒 Kicks user

        `<prefix>kick <user> <reason>`
        """
        await fnc_mod.kick(ctx, args.split())



    @commands.command(name='unban', aliases = ['userunban'])
    @commands.check(utl_c.check_mod_permission("ban"))
    async def _unban(self, ctx: commands.Context, *, args: str = ""):
        """🔒 Unbans user

        `<prefix>unban <user ID>`
        """
        await fnc_mod.unban(ctx, args.split())



    @commands.command(name='mute', aliases = ['usermute','silence','timeout'])
    @commands.check(utl_c.check_mod_permission("mute"))
    async def _mute(self, ctx: commands.Context, *, args: str = ""):
        """🔒 Mutes user

        `<prefix>mute <user> <time> <reason>`, e.g. `<prefix>mute @user 1 day 6 hours spam` (without time: indefinitely)
        """
        await fnc_mod.mute(ctx, args.split())



    @commands.command(name='unmute', aliases = ['unusermute','unsilence'])
    @commands.check(utl_c.check_mod_permission("mute"))
    async def _unmute(self, ctx: commands.Context, *, args: str = ""):
        """🔒 Unmutes user

        `<prefix>unmute <user>`
        """
        await fnc_mod.unmute(ctx, args.split())



    @commands.command(name='batchban', aliases = ['userbatchban'])
    @commands.check(utl_c.check_mod_permission("ban"))
    async def _batchban(self, ctx, *, args: str = ""):
        """🔒 Bans multiple users

        `<prefix>batchban <reason>` with a .txt file attached (1 user ID per row)
        """
        await fnc_mod.batchban(ctx, args.strip())



    @commands.command(name='purge', aliases = ['delmsg'])
    @commands.check(utl_c.check_mod_permission("purge"))
    async def _purge(self, ctx: commands.Context, *, args: str = ""):
        """🔒 Deletes given number of messages from channel (Limit 100)

        `<prefix>purge 5`, `<prefix>purge 20 @user` only deletes that user's messages among the last 20.
        """
        await fnc_mod.purge(ctx, args.split())



    @commands.command(name='verify', aliases = ['verifying'])
    @commands.check(utl_c.check_mod_permission("verify"))
    async def _verify(self, ctx: commands.Context, *, args: str = ""):
        """🔒 Verifies user

        `<prefix>verify <user>` lets them through the access wall with a welcome message (`nomsg` for none).
        As a reply to a message of the user, `<user>` can be left out.
        """
        await fnc_mod.verify(ctx, args.split())



    @commands.command(name='verifyall', aliases = ['verifyingall'])
    @commands.check(utl_c.check_mod_permission("verify"))
    async def _verifyall(self, ctx: commands.Context):
        """🔒 Verifies all members

        For a new access wall: verifies all members who don't have the access wall role (muted and inactive ones are skipped).
        """
        await fnc_mod.verify_all(ctx)



    @commands.command(name='yeetaccesswall', aliases = ['yeetaw', 'awyeet', 'clearaccesswall', 'clearaw', 'awclear', 'purgeaccesswall', 'purgeaw', 'awpurge', 'winterspurge', 'gatepurge', 'wintersyeet'])
    @commands.check(utl_c.check_mod_permission("kick"))
    async def _yeetaccesswall(self, ctx: commands.Context, *, args: str = ""):
        """🔒 Kick accesswall dwellers

        `<prefix>yeetaw 14` kicks everyone in the access wall for 14+ days (default 7), after confirmation.
        """
        await fnc_mod.yeet_access_wall(ctx, args.split())



    @commands.command(name='userinfo', aliases = ['memberinfo'])
    @commands.check(utl_c.check_mod_permission("userinfo"))
    async def _userinfo(self, ctx: commands.Context, *, args: str = ""):
        """🔒 Show info about user

        `<prefix>userinfo <user>`
        """
        await fnc_mod.userinfo(ctx, args.split())



    @commands.command(name='booststatus', aliases = ['boosts'])
    @commands.check(utl_c.check_mod_permission("booststatus"))
    async def _booststatus(self, ctx: commands.Context):
        """🔒 Shows boost status

        shows number of boosts as well as the donors
        """
        await fnc_mod.booststatus(ctx)



async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(Administration_of_Server(bot))

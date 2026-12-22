from   discord.ext               import commands
from   cogs.utils.utl_checks     import ComCheckUtils     as utl_c
from   cogs.music.fnc_exchanges  import ExchangeFunctions as fnc_ex

# COG FOR MUSIC EXCHANGES (secret santa style album exchanges etc.)



class Music_Exchange(commands.Cog):
    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot



    def cog_check(self, ctx) -> bool:
        # every command of this cog only runs on the active instance
        return utl_c.check_is_active(ctx)



    @commands.command(name='cycle', aliases = ['cyclepermute', "circle", "circlepermute", "cyclic", "cyclicpermute", "cyclepermutation", "circlepermutation", "cyclicpermutation"])
    async def _cycle(self, ctx, *, args: str = ""):
        """Cyclic permute

        Everyone gives to the next one in a single circle: `<prefix>cycle 6` or `<prefix>cycle anna; ben; chris`
        """
        await fnc_ex.cycle(ctx, args)



    @commands.command(name='permute', aliases = ["rearrange", "derange", "derangement", "permutate", "permutation"])
    async def _permute(self, ctx, *, args: str = ""):
        """Permute without fixpoints

        For secret santa exchanges (nobody gets themselves): `<prefix>permute 6` or `<prefix>permute anna; ben; chris`
        """
        await fnc_ex.derange(ctx, args)



    @commands.command(name='pairs', aliases = ['pair', "pairing", "pairings"])
    async def _pairs(self, ctx, *, args: str = ""):
        """Pairings

        `<prefix>pairs 6` or `<prefix>pairs anna; ben; chris` (with an odd number the first is paired twice)
        """
        await fnc_ex.pairs(ctx, args)



    @commands.command(name='countdown', aliases = ['cd'])
    async def _countdown(self, ctx, *, args: str = ""):
        """Starts countdown

        `<prefix>cd 10` counts down from 10 (1 to 10, default 5).
        """
        await fnc_ex.countdown(ctx, args.split())



async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(Music_Exchange(bot))

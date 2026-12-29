from   discord.ext                            import commands
from   cogs.music.external.fnc_membertimeline import MemberTimelineFunctions as fnc_mtl
from   cogs.music.external.fnc_metal_archives import MetalArchivesFunctions  as fnc_ma
from   cogs.music.external.fnc_rym            import RymFunctions            as fnc_rym
from   cogs.music.stats.fnc_scrobble_info     import ScrobbleInfoFunctions   as fnc_si
from   cogs.utils.utl_checks                  import ComCheckUtils           as utl_c

# COG FOR MUSIC INFO FROM WEBSITES (METAL ARCHIVES, RATEYOURMUSIC, MUSICBRAINZ, WIKIPEDIA) AND ARTIST INFO AND ALBUM COVERS (LAST.FM AND THE SCROBBLE DATABASE)
# both scrapers can be switched off by the host (see <prefix>hostsetting), the member timeline needs Pillow



class Music_Info(commands.Cog):
    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot



    def cog_check(self, ctx) -> bool:
        # every command of this cog only runs on the active instance
        return utl_c.check_is_active(ctx)



    @commands.command(name='metal', aliases = ['metallum', 'ma', 'metalarchives'])
    @commands.check(fnc_ma.check_enabled)
    async def _metallum(self, ctx, *, args: str = ""):
        """Metal Archives info

        `<prefix>ma <band>` (without: your current artist), `<prefix>ma <band>; 2` or `; <country>` if there are several.
        """
        await fnc_ma.metal_archives(ctx, args)



    @commands.command(name='membertimeline', aliases = ['mtl', 'lineup', 'bandtimeline'])
    @commands.check(fnc_mtl.check_enabled)
    async def _membertimeline(self, ctx, *, args: str = ""):
        """Band member timeline

        `<prefix>mtl <band>` (without: your current artist): the line-up over time as an image.
        `--live` adds live musicians, `<prefix>mtl <band>; 2` picks one of several bands.
        """
        await fnc_mtl.member_timeline(ctx, args)



    @commands.command(name='rym', aliases = ['rateyourmusic', 'sonemic'])
    @commands.check(utl_c.check_is_import_rym_enabled)
    async def _rym(self, ctx, *, args: str = ""):
        """RateYourMusic info

        `<prefix>rym <artist>`, `<prefix>rym <artist> - <album>` or `<prefix>rym genre: <genre>` (without: your current album)
        """
        await fnc_rym.rate_your_music(ctx, args)



    @commands.command(name='ai', aliases = ["artistinfo"])
    @commands.check(utl_c.check_is_import_scrobbles_enabled)
    async def _artistinfo(self, ctx, *, args: str = ""):
        """Information about an artist

        `<prefix>ai <artist>` (without: your current artist): stats, crown, similar artists and bio.
        """
        await fnc_si.artist_info(ctx, args.split())



    @commands.command(name='cover', aliases = ["co", "cov", "albumart", "albumcover"])
    @commands.check(utl_c.check_is_import_scrobbles_enabled)
    async def _cover(self, ctx, *, args: str = ""):
        """Shows an album cover

        `<prefix>cover <artist> - <album>` or just `<album>` (without: your current album)
        """
        await fnc_si.cover(ctx, args.split())



async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(Music_Info(bot))

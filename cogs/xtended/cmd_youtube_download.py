from   discord.ext                       import commands
from   cogs.utils.utl_checks             import ComCheckUtils             as utl_c
from   cogs.xtended.fnc_youtube_download import YoutubeDownloadFunctions  as fnc_yt

# COG FOR DOWNLOADING VIDEOS AND AUDIO (needs the yt-dlp module, who may use it is set via hostsetting youtube download)



class YouTube_Download(commands.Cog):
    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot



    def cog_check(self, ctx) -> bool:
        # every command of this cog only runs on the active instance
        return utl_c.check_is_active(ctx)



    @commands.command(name='ytdl', aliases = ['youtubedownload'])
    @commands.check(fnc_yt.check_module_enabled)
    async def _youtube_download(self, ctx, *, args: str = ""):
        """㊙️ Downloads a YouTube video

        `<prefix>ytdl <URL>`, the video needs to fit Discord's upload limit.
        """
        await fnc_yt.youtube_download(ctx, args, False)



    @commands.command(name='ytmp3', aliases = ['yta', 'yttmp3', 'youtubeaudio', 'youtubetomp3', 'youtube2mp3', 'yt2mp3'])
    @commands.check(fnc_yt.check_module_enabled)
    async def _youtube_audioextract(self, ctx, *, args: str = ""):
        """㊙️ Extracts the audio of a YouTube video

        `<prefix>ytmp3 <URL>` sends the audio as mp3 (or m4a without ffmpeg on the host).
        """
        await fnc_yt.youtube_download(ctx, args, True)



async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(YouTube_Download(bot))

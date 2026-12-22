import asyncio
import discord
import io
import os
import shutil
import tempfile

from discord.ext              import commands
from cogs.utils.utl_checks    import ComCheckUtils       as utl_c
from cogs.utils.utl_defaults  import YOUTUBE_DOWNLOAD_MODES
from cogs.utils.utl_discord   import DiscordUtils        as utl_d
from cogs.utils.utl_general   import GeneralUtils        as utl_g
from cogs.utils.utl_simple    import SimpleUtils         as utl_s
from cogs.utils.utl_trans     import TransformationUtils as utl_t

from urllib.parse import urlparse

try:
    import yt_dlp
    youtube_download_enabled = True
except ImportError:
    utl_s.debug("Not importing YouTube Download functionality.")
    youtube_download_enabled = False

# DOWNLOAD OF VIDEOS/AUDIO (via yt-dlp), who may use it is set by the host (hostsetting youtube download <mode>)
# only YouTube links (yt-dlp would fetch any address, also in the host's own network), the host can use any link

YOUTUBE_DOMAINS = ["youtube.com", "youtu.be"] # with all subdomains (www., m., music.)



class YoutubeDownloadFunctions():

    def check_module_enabled(ctx) -> bool:
        if not youtube_download_enabled:
            raise commands.CheckFailure("This functionality is turned off (yt-dlp module not installed).")
        return True



    def get_mode() -> str:
        mode = utl_g.get_host_setting("youtube download", "").lower()
        return mode if mode in YOUTUBE_DOWNLOAD_MODES else "off"



    def permission_error(ctx) -> str:
        """reason why the author can't download here, empty string if allowed"""
        mode   = YoutubeDownloadFunctions.get_mode()
        is_dm  = ctx.guild is None
        is_mod = utl_c.is_moderated_server(ctx) and utl_c.get_mod_tier(ctx.bot, ctx.author) > 0
        if mode == "on":
            return ""
        if mode == "off":
            return "Youtube Download is disabled."
        if mode == "dm_only":
            return "" if is_dm else "Youtube Download is only available in Direct Messages to the bot."
        if mode == "server_only":
            return "" if utl_c.is_main_server(ctx) else "Youtube Download is only available on the main server."
        if mode == "mod_only":
            return "" if is_mod else "Youtube Download is only available to moderators."
        return "" if (is_dm or is_mod) else "Youtube Download is only available via Direct Messages to the bot or to moderators."



    def is_youtube_link(url: str) -> bool:
        try:
            parsed = urlparse(url)
        except ValueError:
            return False
        domain = (parsed.hostname or "").lower()
        return parsed.scheme in ["http", "https"] and any(domain == base or domain.endswith("." + base) for base in YOUTUBE_DOMAINS)



    def refuse_livestreams(info, *, incomplete=False):
        """yt-dlp match filter: livestreams would be recorded for as long as they run"""
        if info.get("is_live") or info.get("live_status") in ["is_live", "is_upcoming"]:
            return "livestreams can't be downloaded"
        return None



    def download(url: str, audio: bool, max_size: int):
        """(title, file name, content) of the downloaded file, raises on errors"""
        with tempfile.TemporaryDirectory() as folder:
            options = {
                'paths':       {'home': folder, 'temp': folder},
                'outtmpl':     {'default': 'download.%(ext)s'},
                'noplaylist':  True,
                'max_filesize': max_size,
                'match_filter': YoutubeDownloadFunctions.refuse_livestreams,
                'quiet':       True,
            }
            if audio:
                options['format'] = 'bestaudio[ext=m4a]/bestaudio'
                if shutil.which("ffmpeg"):
                    options['postprocessors'] = [{'key': 'FFmpegExtractAudio', 'preferredcodec': 'mp3'}]
            else:
                options['format'] = f'best[ext=mp4][filesize<{max_size}]/best[ext=mp4]/best'

            with yt_dlp.YoutubeDL(options) as ydl:
                info = ydl.extract_info(url, download=False) # checked first: a refused video otherwise only gets skipped silently
                reason = YoutubeDownloadFunctions.refuse_livestreams(info or {})
                if reason:
                    raise ValueError(reason)
                info  = ydl.extract_info(url, download=True)
                title = str((info or {}).get('title') or ("audio" if audio else "video"))

            files = [f for f in os.listdir(folder) if f.startswith("download.") and not f.endswith((".part", ".ytdl"))]
            if not files:
                raise ValueError("the file is too large or could not be downloaded")
            path = os.path.join(folder, files[0])
            if os.path.getsize(path) > max_size:
                raise ValueError("the file is too large to send")
            with open(path, "rb") as f:
                content = f.read()
            extension = files[0].rsplit(".", 1)[-1]
        safe_title = ''.join(c for c in title if c.isalnum() or c in " -_").strip()[:60] or "download"
        return title, f"{safe_title}.{extension}", content



    async def youtube_download(ctx, text: str, audio: bool) -> None:
        reason = YoutubeDownloadFunctions.permission_error(ctx)
        if reason:
            await ctx.send(reason)
            return

        url = next((arg.strip("<>,") for arg in text.split() if arg.strip("<>,").startswith(("http://", "https://"))), "")
        if not url:
            await ctx.send("Command needs a URL as argument.")
            return
        if not YoutubeDownloadFunctions.is_youtube_link(url) and not utl_c.is_host(ctx):
            await ctx.send("Error: Only YouTube links (youtube.com, youtu.be) can be downloaded.")
            return

        loading = utl_g.emoji("load")
        try:
            await ctx.message.add_reaction(loading)
        except Exception:
            pass

        kind = "audio" if audio else "video"
        try:
            async with ctx.typing():
                title, filename, content = await asyncio.to_thread(YoutubeDownloadFunctions.download, url, audio, utl_d.file_limit(ctx))
            caption = f"Downloaded `{utl_t.clean_text(title)}`" + (" (audio only)" if audio else "") + ":"
            await utl_d.safe_reply(ctx, caption[:2000], file=discord.File(io.BytesIO(content), filename=filename))
        except Exception as e:
            utl_s.debug(f"Error with youtube download of {url}: {e}")
            await ctx.send(f"Error while trying to download {kind}:\n{str(e)[:1900]}")
        finally:
            try:
                await ctx.message.remove_reaction(loading, ctx.bot.user)
            except Exception:
                pass

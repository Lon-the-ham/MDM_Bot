# REBOOT MESSENGER
# called by start_discordbot.sh before the bot is (re)started:
# announces the reboot in the bot channel, sends a backup of the databases (without scrobble data) there
# and uploads the scrobble data to dropbox (if the host setting 'cloud backup' is on and the dropbox module and keys are provided)

import asyncio
import discord
import os
import sys

from dotenv  import load_dotenv
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT_DIR))
os.chdir(ROOT_DIR)

from cogs.admin.utl_activity import ActivityUtils as utl_act
from cogs.admin.utl_backup   import BackupUtils   as utl_bu
from cogs.utils.utl_simple   import SimpleUtils   as utl_s

load_dotenv(ROOT_DIR / ".env")



async def send(channel, text: str) -> None:
    try:
        await channel.send(text[:2000])
    except Exception as e:
        utl_s.error(f"Reboot messenger: could not send message: {e}")



async def main() -> None:
    token = os.getenv("discord_token")
    try:
        channel_id = int(os.getenv("bot_channel_id"))
    except (TypeError, ValueError):
        utl_s.error("Reboot messenger: bot_channel_id missing in .env file")
        return

    # only HTTP requests (no gateway connection), so the running bot isn't disturbed
    async with discord.Client(intents=discord.Intents.none()) as client:
        # without discord (no connection, wrong token or channel) nothing happens, also no cloud upload:
        # it couldn't be checked whether another instance became active meanwhile, whose newer data must not be overwritten
        try:
            await client.login(token)
            channel = await client.fetch_channel(channel_id)
        except Exception as e:
            utl_s.log(f"Reboot messenger: no backup, could not reach the bot channel: {e}")
            return
        await send(channel, "`--rebooting.`")

        # another instance activated while this one was offline: inactive from now on, so its outdated data isn't marked as last active or uploaded
        if utl_act.is_active_in_db():
            try:
                thread = await utl_act.messenger_thread(client)
                if thread is not None and await utl_act.superseded(thread, client.user.id):
                    utl_act.set_active_in_db(False)
                    await send(channel, "(set inactive: another instance was activated while this one was offline, its changes since then were not synchronised)")
            except Exception as e:
                utl_s.error(f"Reboot messenger: could not check activation marker: {e}")

        try:
            await utl_bu.send_backup(channel)
        except FileNotFoundError as e:
            utl_s.debug(f"Reboot messenger: {e}")
        except Exception as e:
            utl_s.error(f"Reboot messenger: error while sending backup: {e}")
            await send(channel, f"Error while trying to backup data.```{e}```")

        # only the active instance uploads (an inactive one has older scrobble data)
        if not utl_act.is_active_in_db():
            utl_s.debug("Reboot messenger: no cloud backup, this instance is inactive")
            return
        try:
            report = await asyncio.to_thread(utl_bu.cloud_backup)
            utl_s.debug(f"Reboot messenger: {report}")
            if utl_bu.cloud_switched_on():
                await send(channel, report)
        except Exception as e:
            utl_s.error(f"Reboot messenger: error during cloud backup: {e}")
            await send(channel, f"Error during cloud backup of scrobble data.```{e}```")



asyncio.run(main())

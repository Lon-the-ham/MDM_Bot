import discord
import sqlite3

from pathlib import Path
from cogs.utils.utl_simple import SimpleUtils as utl_s

# WHICH INSTANCE IS ACTIVE: activation markers in the activity thread
# the instance that becomes active (switch) posts "`ACTIVE INSTANCE` <n>", switch off posts "`ACTIVE INSTANCE` none"
# the newest marker of this bot's instances is the source of truth: an instance that lost its connection during a switch
# still has "active" in its 0host.db, but sees a newer marker of another instance when it's back and sets itself inactive
# checked: on start (on_ready), after reconnects (on_resumed), hourly, and by the reboot messenger before it backs up
#
# the markers are posted in a thread of the bot channel (or in the bot channel itself, if that is a thread), so they don't clutter it
# the bot finds the thread (active or archived, by its name) or creates it, and remembers its id in 0host.db,
# so the reboot messenger (which runs without the bot's cache) can read it

ROOT_DIR       = Path(__file__).resolve().parents[2]
DATABASE_DIR   = ROOT_DIR / "databases"
MARKER         = "`ACTIVE INSTANCE`"
THREAD_NAME    = "instance activity"
THREAD_ID_KEY  = "activity thread id"
HISTORY_LIMIT  = 100 # the thread only contains markers, the newest one is among the last messages



class ActivityUtils():

    #########################################################################################################
    ##                                            helper                                                   ##
    #########################################################################################################


    def get_meta(name: str):
        """value of an entry of the meta table in 0host.db (instance specific: activity, version, activity thread), None if not set or not readable"""
        con = None
        try:
            con   = sqlite3.connect(DATABASE_DIR / "0host.db")
            found = con.cursor().execute("SELECT value FROM meta WHERE name = ?", (name,)).fetchone()
            return str(found[0]) if found is not None else None
        except Exception as e:
            utl_s.debug(f"Activity: could not read '{name}' from 0host.db: {e}")
            return None
        finally:
            if con is not None:
                con.close()



    def set_meta(name: str, value: str) -> None:
        con = sqlite3.connect(DATABASE_DIR / "0host.db")
        cur = con.cursor()
        cur.execute("DELETE FROM meta WHERE name = ?", (name,))
        cur.execute("INSERT INTO meta VALUES (?, ?)", (name, str(value)))
        con.commit()
        con.close()



    def stored_thread_id() -> int:
        value = ActivityUtils.get_meta(THREAD_ID_KEY) or ""
        return int(value) if value.isdecimal() else 0



    def store_thread_id(thread_id: int) -> None:
        if thread_id != ActivityUtils.stored_thread_id():
            ActivityUtils.set_meta(THREAD_ID_KEY, thread_id)



    def is_active_in_db() -> bool:
        """activity saved in 0host.db (also readable without the bot, e.g. by the reboot messenger)"""
        return (ActivityUtils.get_meta("active") or "").lower().strip() == "yes"



    def set_active_in_db(active: bool) -> None:
        ActivityUtils.set_meta("active", "yes" if active else "no")



    def set_activity(bot, active: bool) -> None:
        """activity in 0host.db and in the running bot"""
        ActivityUtils.set_active_in_db(active)
        bot.activity_status = 1 if active else 0



    #########################################################################################################
    ##                                         activity thread                                             ##
    #########################################################################################################


    async def bot_channel(bot):
        """the bot channel (bot_channel_id in .env), fetched if it isn't cached"""
        return bot.get_channel(bot.bot_channel_id) or await bot.fetch_channel(bot.bot_channel_id)



    async def get_thread(bot, create: bool = True):
        """the activity thread: the bot channel itself if it is a thread, otherwise the thread in it (created if necessary and create is True)
        several matching threads (e.g. created by two instances at once): the oldest one, so all instances use the same"""
        channel = await ActivityUtils.bot_channel(bot)
        if isinstance(channel, discord.Thread):
            ActivityUtils.store_thread_id(channel.id)
            return channel

        # by name (not by creator): an instance doesn't necessarily know the application ids of the others (each registers only itself)
        def matches(thread) -> bool:
            return thread.parent_id == channel.id and thread.name == THREAD_NAME

        candidates = []
        try:
            candidates += [t for t in await channel.guild.active_threads() if matches(t)]
        except Exception as e:
            utl_s.debug(f"Activity: could not read active threads: {e}")
        try:
            async for thread in channel.archived_threads(limit=100):
                if matches(thread):
                    candidates.append(thread)
        except Exception as e:
            utl_s.debug(f"Activity: could not read archived threads: {e}")

        if candidates:
            thread = min(candidates, key=lambda t: t.id)
        elif create:
            thread = await channel.create_thread(name=THREAD_NAME, type=discord.ChannelType.public_thread, auto_archive_duration=10080)
            await thread.send("This thread shows which instance of the bot is active (newest message). Instances that were offline during a switch use it to set themselves inactive.")
        else:
            return None
        ActivityUtils.store_thread_id(thread.id)
        return thread



    async def messenger_thread(client):
        """the activity thread for the reboot messenger (http-only client): by the id the bot remembered, None if unknown"""
        thread_id = ActivityUtils.stored_thread_id()
        if thread_id == 0:
            return None
        try:
            return await client.fetch_channel(thread_id)
        except Exception as e:
            utl_s.debug(f"Activity: could not fetch activity thread: {e}")
            return None



    #########################################################################################################
    ##                                            markers                                                  ##
    #########################################################################################################


    async def newest_marker(thread):
        """newest activation marker in the thread, None if there is none
        markers count from any bot account (users can't fake them): an instance doesn't necessarily know the application ids of the others"""
        try:
            async for msg in thread.history(limit=HISTORY_LIMIT): # newest first
                if msg.author.bot and msg.content.startswith(MARKER):
                    return msg
        except Exception as e:
            utl_s.debug(f"Activity: could not read activity thread: {e}")
        return None



    async def superseded(thread, own_id: int) -> bool:
        """True if the newest marker says another instance (or none) is active"""
        marker = await ActivityUtils.newest_marker(thread)
        if marker is None:
            return False # no markers yet (before the first switch): nothing to compare with
        active_part = marker.content[len(MARKER):].strip().lower()
        return marker.author.id != own_id or active_part.startswith("none")



    async def post_marker(bot, instance_text: str) -> None:
        """posts the activation marker in the activity thread (sending also un-archives it)"""
        thread = await ActivityUtils.get_thread(bot)
        await thread.send(f"{MARKER} {instance_text}")



    #########################################################################################################
    ##                                       bot display role / check                                      ##
    #########################################################################################################


    async def known_instance_ids(bot) -> list[int]:
        """application ids of this bot's instances: registered ones and the bots that posted in the activity thread
        (an instance doesn't necessarily have the others registered, see newest_marker)"""
        from cogs.admin.utl_admin import AdministrationUtils as utl_a # here, so the reboot messenger doesn't need it
        ids = set(utl_a.app_ids())
        try:
            thread = await ActivityUtils.get_thread(bot, create=False)
            if thread is not None:
                async for msg in thread.history(limit=HISTORY_LIMIT):
                    if msg.author.bot:
                        ids.add(msg.author.id)
        except Exception as e:
            utl_s.debug(f"Activity: could not read instance ids from activity thread: {e}")
        return list(ids)



    async def set_botrole(bot, assign: bool) -> None:
        """gives (or removes) this instance the bot display role on every moderated server with the bot display switch on
        when assigning, the role is also removed from the other instances (an instance that is offline during a switch can't remove it itself)
        errors are reported per server (botspam channel), not raised"""
        from cogs.utils.utl_discord import DiscordUtils as utl_d # here, so the reboot messenger doesn't need them
        from cogs.utils.utl_general import GeneralUtils as utl_g
        other_ids = [i for i in await ActivityUtils.known_instance_ids(bot) if i != bot.user.id] if assign else []
        for server in bot.guilds:
            if not bot.is_moderated_server(server.id) or not utl_g.functionality_enabled(server.id, "bot display"):
                continue
            role = utl_d.get_special_role(server, "bot display role")
            if role is None:
                continue
            try:
                member = server.get_member(bot.user.id)
                if member is not None:
                    if assign and role not in member.roles:
                        await member.add_roles(role)
                    elif not assign and role in member.roles:
                        await member.remove_roles(role)
                if assign:
                    for other in [m for m in role.members if m.id in other_ids]:
                        await other.remove_roles(role, reason="another instance is active")
            except Exception as error:
                info = f"Error while trying to {'assign' if assign else 'remove'} bot display role (ID: {role.id})"
                utl_s.debug(info)
                await utl_d.send_error(bot, server.id, error, info)



    async def has_markers(bot) -> bool:
        """whether there is an activation marker yet (otherwise the bot display role decides, see instance_wide_activity_check)"""
        thread = await ActivityUtils.get_thread(bot, create=False)
        if thread is None:
            return False
        return await ActivityUtils.newest_marker(thread) is not None



    async def enforce_single_activity(bot) -> bool:
        """sets this instance inactive if another instance was activated in the meantime (or all were switched off)
        returns True if it was set inactive"""
        if not bot.is_active():
            return False
        try:
            thread = await ActivityUtils.get_thread(bot, create=False)
            if thread is None or not await ActivityUtils.superseded(thread, bot.user.id):
                return False
            from cogs.utils.prc_bootload import BootLoadFunctions as blf # here, as prc_bootload imports this module
            ActivityUtils.set_activity(bot, False)
            await ActivityUtils.set_botrole(bot, False)
            await blf.set_discord_status(bot)
            channel = await ActivityUtils.bot_channel(bot)
            await channel.send("(set inactive: another instance was activated while this one was offline, its changes since then were not synchronised)")
            utl_s.debug("> set inactive: another instance is active")
            return True
        except Exception as e:
            utl_s.debug(f"> error while checking instance activity: {e}")
            return False



    async def instance_wide_activity_check(bot) -> None:
        """on start: if multiple instances are online it can happen that
            1. THIS instance has connection issues
            2. you then switch the active instance
            3. THIS instance comes back online and you have 2 instances claiming to be active
        -> primarily decided by the activation markers (see enforce_single_activity)
        -> before the first switch with markers: the bot display role (if enabled only one instance has it, and a switch also switches who has it),
           an instance without it is set inactive"""
        try:
            if await ActivityUtils.has_markers(bot):
                await ActivityUtils.enforce_single_activity(bot)
                return
        except Exception as e:
            utl_s.debug(f"> error while checking activation marker: {e}")

        from cogs.utils.utl_discord import DiscordUtils as utl_d # here, so the reboot messenger doesn't need it
        from cogs.utils.utl_general import GeneralUtils as utl_g
        try:
            if not utl_g.functionality_enabled(bot.main_guild_id, "bot display"):
                return
            server = await utl_d.get_server(bot)
            if server is None:
                raise ValueError("bot.fetch_guild(<guild_id>) returned None")
            bot_member       = server.get_member(bot.user.id)
            bot_display_role = utl_d.get_special_role(server, "bot display role")
            if bot_member is None or bot_display_role is None or bot_display_role in bot_member.roles or not ActivityUtils.is_active_in_db():
                return
            ActivityUtils.set_activity(bot, False)
            try:
                channel = await ActivityUtils.bot_channel(bot)
                await channel.send('(set inactive)')
            except Exception as e:
                utl_s.debug(f"> failed to send inactivity setting message: {e}")
        except Exception as e:
            utl_s.debug(f"> error in serverwide instance activity check: {e}")

import asyncio
import datetime
import random
import traceback

from discord.ext import tasks, commands

from cogs.admin.utl_activity           import ActivityUtils             as utl_act
from cogs.events.fnc_due_reminders     import DueReminderFunctions      as fnc_dr
from cogs.events.fnc_exchangerates     import ExchangeRateFunctions     as fnc_exr
from cogs.events.fnc_maintenance       import MaintenanceFunctions      as fnc_mt
from cogs.events.fnc_music_maintenance import MusicMaintenanceFunctions as fnc_mm
from cogs.music.utl_suggest            import SuggestionKeys
from cogs.utils.utl_discord            import DiscordUtils              as utl_d
from cogs.utils.utl_general            import GeneralUtils              as utl_g
from cogs.utils.utl_simple             import SimpleUtils               as utl_s
from cogs.utils.utl_time               import TimeUtils                 as utl_tm

# COG for tasks that run in regular time intervals
# minutely: reminders, unmuting, report of the open image requests (once a day at its own time) | hourly: role check, scrobble auto-update | daily (at the update time): exchange rates, emoji check, inactivity filter, Metal Archives and RYM matching, clean up
# every few minutes (host setting): automatic music info fetch (artists and albums)
# every minute (host setting 'genre caches'): building, updating or removing the genre caches; first reading the names for spelling suggestions



class TimeLoops(commands.Cog):
    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot
        self.daily_check.change_interval(time=self.get_update_time()) # changes of the update time take effect after a reboot
        self.minutely_check.start()
        self.hourly_check.start()
        self.daily_check.start()
        self.music_info_check.start()
        self.genre_cache_check.start()



    def cog_unload(self):
        self.minutely_check.cancel()
        self.hourly_check.cancel()
        self.daily_check.cancel()
        self.music_info_check.cancel()
        self.genre_cache_check.cancel()



    async def send_notifications(self, notifications: list[tuple]) -> None:
        """notifications: (title, message, success, server_id or None)"""
        for title, message, success, server_id in notifications:
            await self.timeloop_notification(title, message, success, server_id)



    async def timeloop_error(self, error, function: str) -> None:
        """always logged: one line, then the details (traceback)"""
        utl_s.log(f"event time loop: error in {function}: {error}".replace("\n", " ")[:300])
        utl_s.error("-------------------------------------")
        utl_s.error(''.join(traceback.format_exception(type(error), error, error.__traceback__))) # (from the error itself, not the exception currently handled)
        utl_s.error("-------------------------------------")



    async def timeloop_notification(self, title: str, message: str, success: bool, server_id: int = None) -> None:
        """notification to the given server's botspam channel (or the bot channel)"""
        if not success:
            title = "⚠️ " + title + " Error"
        utl_s.log(f"event time loop: {title}: {message}".replace("\n", " ")[:200])
        try:
            await utl_d.notification_send(self.bot, server_id, title[:256], message[:4096])
        except Exception as e:
            utl_s.debug(f"Error while sending time loop notification ({title}): {e}")



    #########################################################################################################
    ##                                            loops                                                    ##
    #########################################################################################################



    @tasks.loop(minutes=1.0)
    async def minutely_check(self):
        if not self.bot.is_active():
            return

        # one-time reminders (whenever after passing trigger time)
        try:
            await fnc_dr.temp_reminders(self.bot, self.timeloop_notification)
        except Exception as e:
            await self.timeloop_error(e, "minutely_check:temp_reminders")

        # recurring reminders
        try:
            await fnc_dr.recc_reminders(self.bot, self.timeloop_notification)
        except Exception as e:
            await self.timeloop_error(e, "minutely_check:recc_reminders")

        # timeout unmuting (whenever after passing trigger time)
        try:
            await fnc_mt.unmuting(self.bot, self.timeloop_notification)
        except Exception as e:
            await self.timeloop_error(e, "minutely_check:unmuting")

        # open image requests (once a day, whenever after passing the time set on the main server)
        try:
            await self.send_notifications(fnc_mm.image_request_report(self.bot))
        except Exception as e:
            await self.timeloop_error(e, "minutely_check:image_request_report")

    @minutely_check.before_loop
    async def before_minutely_check(self):
        await self.bot.wait_until_ready()



    @tasks.loop(hours=1.0)
    async def hourly_check(self):
        if not self.bot.is_active():
            return

        # another instance activated in the meantime (missed reconnect events)? then this one stops here
        if await utl_act.enforce_single_activity(self.bot):
            return

        # members with inconsistent roles (before the scrobble update, which can take a while)
        try:
            await self.send_notifications(await fnc_mt.role_check(self.bot))
        except Exception as e:
            await self.timeloop_error(e, "hourly_check:role_check")

        # automatic scrobble update (if enabled via hostsetting)
        try:
            await self.send_notifications(await fnc_mm.scrobble_auto_update(self.bot))
        except Exception as e:
            await self.timeloop_error(e, "hourly_check:scrobble_auto_update")

    @hourly_check.before_loop
    async def before_hourly_check(self):
        await self.bot.wait_until_ready()
        await asyncio.sleep(5*60) # not right at start-up, when other things are going on



    @tasks.loop(hours=24.0) # runs at the daily update time instead, see __init__
    async def daily_check(self):
        if not self.bot.is_active():
            return

        # another instance activated in the meantime (missed reconnect events)? then this one stops here (the minutely loop isn't checked: that would ask Discord every minute)
        if await utl_act.enforce_single_activity(self.bot):
            return
        utl_s.log("event time loop: daily check (exchange rates, emoji check, inactivity filter, Metal Archives and RYM matching, clean up)")

        # update currency table
        try:
            response, success = await fnc_exr.update()
            await self.timeloop_notification("Update Exchange Rates", response, success)
        except Exception as e:
            await self.timeloop_error(e, "daily_check:update_currency")

        # repair/remove custom emojis that aren't usable anymore
        try:
            await self.send_notifications(await fnc_mt.emoji_check(self.bot))
        except Exception as e:
            await self.timeloop_error(e, "daily_check:emoji_check")

        # inactivity filter (moderated servers with the filter enabled)
        try:
            await self.send_notifications(await fnc_mt.inactivity_filter(self.bot))
        except Exception as e:
            await self.timeloop_error(e, "daily_check:inactivity_filter")

        # Metal Archives: matching the scrobbled artists again (new artists, new tags or MusicBrainz links since)
        try:
            await fnc_mm.metallum_matching()
        except Exception as e:
            await self.timeloop_error(e, "daily_check:metallum_matching")

        # clear old data
        try:
            fnc_mt.clear_databases()
            utl_d.cooldown_garbage_collection(self.bot.cooldown_settings)
        except Exception as e:
            await self.timeloop_error(e, "daily_check:clear_databases")

        # RateYourMusic: matching the scrobbled albums to rym.db again (last, as it may wait for a scrobble update)
        try:
            await fnc_mm.rym_matching(self.bot)
        except Exception as e:
            await self.timeloop_error(e, "daily_check:rym_matching")

    @daily_check.before_loop
    async def before_daily_check(self):
        await self.bot.wait_until_ready()



    @tasks.loop(minutes=1.0) # (a run only every 'music info minutes' minutes, so changes of that host setting take effect right away)
    async def music_info_check(self):
        if not self.bot.is_active():
            return
        try:
            await fnc_mm.music_info_auto_fetch(self.bot)
        except Exception as e:
            await self.timeloop_error(e, "music_info_check")

    @music_info_check.before_loop
    async def before_music_info_check(self):
        await self.bot.wait_until_ready()
        await asyncio.sleep(10*60) # not right at start-up, when other things are going on



    @tasks.loop(minutes=1.0) # (every minute: a change of the host setting or new tags take effect right away, a cloud download gets a rebuilt plays cache)
    async def genre_cache_check(self):
        try:
            if self.bot.is_active():
                SuggestionKeys.warm_up() # (only until the names are in memory, also on an instance that gets activated later)
            await fnc_mm.genre_caches()
        except Exception as e:
            await self.timeloop_error(e, "genre_cache_check")

    @genre_cache_check.before_loop
    async def before_genre_cache_check(self):
        await self.bot.wait_until_ready()
        await asyncio.sleep(60) # a minute after start



    def get_update_time(self) -> datetime.time:
        """daily update time (UTC) from host database, set randomly between 0:01 and 2:58 if not set (or invalid)"""
        clock = utl_tm.clock_time(utl_g.get_host_setting("time update", ""))
        if clock is not None:
            return datetime.time(*clock, tzinfo=datetime.timezone.utc)

        hour   = random.randint(0, 2)
        minute = random.randint(1 if hour == 0 else 0, 58)
        utl_g.set_host_setting("time update", f"{hour}:{minute}", "UTC")
        utl_s.debug(f"> set daily update time: {hour}:{minute} UTC")
        return datetime.time(hour, minute, tzinfo=datetime.timezone.utc)



async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(TimeLoops(bot))

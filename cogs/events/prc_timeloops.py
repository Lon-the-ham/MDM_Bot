import asyncio
import datetime
import discord
import random
import sqlite3
import traceback

from discord.ext import tasks, commands

from cogs.admin.utl_activity       import ActivityUtils         as utl_act
from cogs.admin.utl_moderation     import ModerationUtils       as utl_mod
from cogs.events.fnc_exchangerates import ExchangeRateFunctions as fnc_exr
from cogs.events.fnc_maintenance   import MaintenanceFunctions  as fnc_mt
from cogs.utils.utl_discord        import DiscordUtils          as utl_d
from cogs.utils.utl_general        import GeneralUtils          as utl_g
from cogs.utils.utl_simple         import SimpleUtils           as utl_s
from cogs.utils.utl_time           import TimeUtils             as utl_tm
from cogs.utils.utl_time           import DAY
from cogs.utils.utl_trans          import TransformationUtils   as utl_t

# COG for tasks that run in regular time intervals
# minutely: reminders, unmuting | hourly: role check, scrobble auto-update | daily (at the update time): exchange rates, emoji check, inactivity filter, clean up
# every few minutes (host setting): automatic music info fetch (artists and albums)
# every minute (host setting 'genre caches'): building, updating or removing the genre caches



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
            await self.temp_reminders()
        except Exception as e:
            await self.timeloop_error(e, "minutely_check:temp_reminders")

        # recurring reminders
        try:
            await self.recc_reminders()
        except Exception as e:
            await self.timeloop_error(e, "minutely_check:recc_reminders")

        # timeout unmuting (whenever after passing trigger time)
        try:
            await self.unmuting()
        except Exception as e:
            await self.timeloop_error(e, "minutely_check:unmuting")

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

        # members without roles or with the timeout role besides other roles (before the scrobble update, which can take a while)
        try:
            await self.send_notifications(await fnc_mt.role_check(self.bot))
        except Exception as e:
            await self.timeloop_error(e, "hourly_check:role_check")

        # automatic scrobble update (if enabled via hostsetting)
        try:
            await self.send_notifications(await fnc_mt.scrobble_auto_update(self.bot))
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
        utl_s.log("event time loop: daily check (exchange rates, emoji check, inactivity filter, clean up)")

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
            await fnc_mt.metallum_matching()
        except Exception as e:
            await self.timeloop_error(e, "daily_check:metallum_matching")

        # clear old data
        try:
            self.clear_databases()
            utl_d.cooldown_garbage_collection(self.bot.cooldown_settings)
        except Exception as e:
            await self.timeloop_error(e, "daily_check:clear_databases")

    @daily_check.before_loop
    async def before_daily_check(self):
        await self.bot.wait_until_ready()



    @tasks.loop(minutes=1.0) # (a run only every 'music info minutes' minutes, so changes of that host setting take effect right away)
    async def music_info_check(self):
        if not self.bot.is_active():
            return
        try:
            await fnc_mt.music_info_auto_fetch(self.bot)
        except Exception as e:
            await self.timeloop_error(e, "music_info_check")

    @music_info_check.before_loop
    async def before_music_info_check(self):
        await self.bot.wait_until_ready()
        await asyncio.sleep(10*60) # not right at start-up, when other things are going on



    @tasks.loop(minutes=1.0) # (every minute: a change of the host setting or new tags take effect right away, a cloud download gets a rebuilt plays cache)
    async def genre_cache_check(self):
        try:
            await fnc_mt.genre_caches()
        except Exception as e:
            await self.timeloop_error(e, "genre_cache_check")

    @genre_cache_check.before_loop
    async def before_genre_cache_check(self):
        await self.bot.wait_until_ready()
        await asyncio.sleep(60) # a minute after start



    def get_update_time(self) -> datetime.time:
        """daily update time (UTC) from host database, set randomly between 0:01 and 2:58 if not set (or invalid)"""
        hour, _, minute = utl_g.get_host_setting("time update", "").partition(":")
        if utl_s.represents_integer(hour) and utl_s.represents_integer(minute) and 0 <= int(hour) <= 23 and 0 <= int(minute) <= 59:
            return datetime.time(int(hour), int(minute), tzinfo=datetime.timezone.utc)

        hour   = random.randint(0, 2)
        minute = random.randint(1 if hour == 0 else 0, 58)
        utl_g.set_host_setting("time update", f"{hour}:{minute}", "UTC")
        utl_s.debug(f"> set daily update time: {hour}:{minute} UTC")
        return datetime.time(hour, minute, tzinfo=datetime.timezone.utc)



    #########################################################################################################
    ##                                          reminders                                                  ##
    #########################################################################################################



    async def get_channel(self, channel_id: int):
        channel = self.bot.get_channel(channel_id)
        if channel is None:
            try:
                channel = await self.bot.fetch_channel(channel_id)
            except Exception:
                channel = None
        return channel



    async def temp_reminders(self):
        now  = utl_s.utcnow()
        conS = sqlite3.connect('databases/schedule.db')
        curS = conS.cursor()
        reminder_list = curS.execute("SELECT reminder_id, user_id, remindertext, guild_id, channel_id, og_message_id, og_time FROM reminders WHERE utc_timestamp <= ? ORDER BY utc_timestamp LIMIT 5", (now,)).fetchall()

        for reminder_id, user_id, remindertext, guild_id, channel_id, og_message_id, og_time in reminder_list:
            await asyncio.sleep(1)

            channel = await self.get_channel(channel_id)

            if channel is None:
                await self.timeloop_notification("Reminder", f"Error with channel ID {channel_id}, i.e. channel <#{channel_id}>. Reminder of <@{user_id}> could not be sent:```{str(remindertext)[:500]}```", False, guild_id)
            else:
                try:
                    og_message = await channel.fetch_message(og_message_id)
                except Exception:
                    og_message = None

                try:
                    og_time          = utl_s.force_integer(og_time)
                    time_diff_string = f"\n({utl_tm.seconds_to_readable_time(now - og_time, True, og_time)} ago)" # months counted from the creation day, as when it was set
                except Exception:
                    time_diff_string = ""

                message_text = f"<@{user_id}>: " + utl_t.clean_text(str(remindertext).strip())
                message_text = utl_s.shorten(message_text, 2000 - len(time_diff_string))
                message_text += time_diff_string

                utl_s.log(f"event time loop: reminder {reminder_id} for {user_id} in #{channel}")
                try:
                    if og_message is not None:
                        await utl_d.reply_to(og_message, message_text) # (deleted since the fetch: sent without reply) pings the reminded user, not who set it
                    else:
                        await channel.send(message_text)
                except Exception as e:
                    utl_s.debug("Error while trying to send reminder:", e)
                    await self.timeloop_notification("Reminder", f"Error while trying to send reminder to <#{channel_id}>.\nError message:```{e}```\n-# {user_id}", False, guild_id)

            curS.execute("DELETE FROM reminders WHERE reminder_id = ? AND user_id = ?", (reminder_id, user_id))
            conS.commit()



    async def recc_reminders(self):
        now  = utl_s.utcnow()
        conS = sqlite3.connect('databases/schedule.db')
        curS = conS.cursor()
        reminder_list = curS.execute("SELECT reminder_id, pinglist, interval, remindertitle, remindertext, adaptivelink, guild_id, channel_id, emoji, thumbnail, next_time FROM recurring WHERE next_time <= ? AND interval != ? ORDER BY next_time LIMIT 5", (now, "blocked")).fetchall()

        def block(reminder_id):
            """in case of an error the reminder gets blocked, so it doesn't trigger every minute over and over"""
            curS.execute("UPDATE recurring SET interval = ? WHERE reminder_id = ?", ("blocked", reminder_id))
            conS.commit()

        for reminder_id, pinglist, interval, title, remindertext, adaptivelink, guild_id, channel_id, emoji_string, thumbnail, this_time in reminder_list:
            await asyncio.sleep(1)
            blocked_note = "This recurring reminder will be blocked from future execution."

            # PARSE

            try:
                ping_list     = [x.strip() for x in str(pinglist).split(",") if utl_s.represents_integer(x.strip())]
                title         = utl_t.clean_text(str(title).strip())
                remindertext  = utl_g.custom_text_parse(utl_t.clean_text(str(remindertext).strip()))
                this_time     = int(this_time)
                adapted_link  = utl_tm.adapt_link(str(adaptivelink).strip(), utl_g.link_week_day())
                emoji         = utl_g.emoji_or_text(emoji_string, self.bot)
            except Exception as e:
                await self.timeloop_notification("Recurring Reminder", f"Error with {interval} recurring reminder {reminder_id}.```{str(title)[:500]}```Error message:```{e}```{blocked_note}", False, guild_id)
                block(reminder_id)
                continue

            channel = await self.get_channel(channel_id)
            if channel is None:
                await self.timeloop_notification("Recurring Reminder", f"Error with channel ID {channel_id} of recurring reminder {reminder_id}, i.e. channel <#{channel_id}>.\n{blocked_note}", False, guild_id)
                block(reminder_id)
                continue

            # PINGS (the reminder switch only restricts who can create reminders, recurring ones are made by server managers anyway)

            if len(ping_list) > 0:
                try:
                    await channel.send(("Reminder! " + ' '.join([f"<@{user_id}>" for user_id in ping_list]) + " " + emoji).strip())
                except Exception as e:
                    await self.timeloop_notification("Recurring Reminder", f"Error while trying to send pings of recurring reminder {reminder_id}.\nError message:```{e}```{blocked_note}", False, guild_id)
                    block(reminder_id)
                    continue

            # EMBED

            try:
                embed = discord.Embed(title=title, url=adapted_link or None, description=remindertext, color=0xd30000)
                if str(thumbnail).strip() != "":
                    embed.set_thumbnail(url=str(thumbnail).strip())
                if this_time < now - DAY:
                    specify = " very" if this_time < now - 7*DAY else "n"
                    embed.set_footer(text=f"This is a{specify} old reminder that was still stuck in db memory.")
                await channel.send(embed=embed)
                utl_s.log(f"event time loop: recurring reminder {reminder_id} ({interval}) in #{channel}")
            except Exception as e:
                # blocked as well, otherwise it (and its pings) would be repeated every minute
                await self.timeloop_notification("Recurring Reminder", f"Error while trying to send recurring reminder {reminder_id} embed.\nError message:```{e}```{blocked_note}", False, guild_id)
                block(reminder_id)
                continue

            # NEXT TIME

            try:
                # older entries without written out day (e.g. 'monthly'): fixed to the current day, so they don't drift any further
                interval  = utl_tm.anchored_interval(str(interval), this_time)
                next_time = this_time + utl_tm.recurring_time_to_seconds(interval, this_time)
                i = 0
                while next_time <= now:
                    i += 1
                    if i > 100000: # only a safeguard: a daily reminder needs that many steps after ~270 years of downtime
                        await self.timeloop_notification("Recurring Reminder", f"Potentially very old reminder. Function trying to find next appropriate date looped over 100000 times and was halted. Please review the recurring reminder {reminder_id} with title {title}.", False, guild_id)
                        next_time = now + utl_tm.recurring_time_to_seconds(interval, now)
                        break
                    next_time += utl_tm.recurring_time_to_seconds(interval, next_time)
            except Exception as e:
                await self.timeloop_notification("Recurring Reminder", f"Error while trying to compute next reminding time of {reminder_id}:```{e}```{blocked_note}", False, guild_id)
                block(reminder_id)
                continue

            curS.execute("UPDATE recurring SET next_time = ?, interval = ? WHERE reminder_id = ?", (next_time, interval, reminder_id))
            conS.commit()



    #########################################################################################################
    ##                                          unmuting                                                   ##
    #########################################################################################################



    async def unmuting(self):
        now  = utl_s.utcnow()
        conT = sqlite3.connect('databases/tracking.db')
        curT = conT.cursor()
        # indefinite timeouts have no timestamp (NULL) and are never selected
        timeout_list = curT.execute("SELECT guild_id, user_id, role_id_list FROM users_excluded WHERE status = ? AND utc_timestamp <= ? ORDER BY utc_timestamp", ("timeout", now)).fetchall()
        unmute_count = 0 # max 20 role changes per loop

        for guild_id, user_id, role_id_list in timeout_list:
            title = "Auto-Unmute"

            # SERVER AND TIMEOUT ROLE

            server = self.bot.get_guild(guild_id)
            if server is None:
                await self.timeloop_notification(title, f"Could not find server with ID {guild_id}. Unmuting <@{user_id}> was cancelled.", False)
                utl_mod.remove_timeout_entries(guild_id, user_id)
                continue

            timeout_role = utl_d.get_special_role(server, "timeout role")
            if timeout_role is None:
                # the saved roles are removed from the database, so they are listed for the manual unmute
                role_ids    = utl_mod.pop_timeout_roles(server, user_id) or []
                saved_roles = ', '.join(f"<@&{role_id}>" for role_id in role_ids) or "none"
                await self.timeloop_notification(title, f"Could not find Timeout role. Unmuting <@{user_id}> was cancelled. Please unmute manually.\nRoles before the timeout: {saved_roles}", False, guild_id)
                continue

            # MEMBER

            member = server.get_member(user_id)
            if member is None:
                # not on the server (anymore) and the timeout is over: nothing to undo, a rejoin is handled by on_member_join
                utl_mod.remove_timeout_entries(guild_id, user_id)
                continue

            if timeout_role not in member.roles:
                # timeout role removed by hand (not via unmute, which removes the entry): the saved roles would be lost otherwise
                role_ids = utl_mod.pop_timeout_roles(server, user_id) or []
                missing  = [role for role in [server.get_role(role_id) for role_id in role_ids] if role is not None and role not in member.roles and not utl_mod.is_fixed_role(role)]
                failed, mfa = [], ""
                for role in missing:
                    try:
                        await member.add_roles(role, reason="timeout over")
                    except Exception as e:
                        failed.append(role.mention)
                        if utl_d.is_mfa_error(e):
                            mfa = utl_d.error_text(e)
                text = f"The timeout role of <@{user_id}> was already removed by hand. {utl_g.emoji('think')}"
                if missing:
                    text += f"\nGave back their roles from before the timeout: {', '.join(role.mention for role in missing if role.mention not in failed) or 'none'}"
                if failed:
                    text += f"\nCould not give back: {', '.join(failed)}"
                if mfa:
                    text += f"\n{mfa}"
                await self.timeloop_notification(title, text, not failed, guild_id)
                continue

            unmute_count += 1
            if unmute_count > 20:
                return
            await asyncio.sleep(1)

            # RESTORE ROLES (keeping roles the bot can't remove, e.g. booster role)

            role_ids = utl_mod.pop_timeout_roles(server, user_id) or []
            error = await utl_mod.end_timeout(member, timeout_role, role_ids)
            if error:
                # the saved roles are already removed from the database, so they are listed for the manual unmute
                saved_roles = ', '.join(f"<@&{role_id}>" for role_id in role_ids) or "none"
                await self.timeloop_notification(title, f"Error while trying to remove Timeout role from <@{user_id}>: {error}\nPlease unmute manually.\nRoles before the timeout: {saved_roles}", False, guild_id)
                continue

            await self.timeloop_notification(f"{title}: Timeout ended", f"Unmuted <@{user_id}>. {utl_g.emoji('unleashed_mild')}", True, guild_id)



    #########################################################################################################
    ##                                       database clean up                                             ##
    #########################################################################################################



    def clear_databases(self):
        """removes reaction embed data older than a year"""
        threshold = utl_s.utcnow() - 365*DAY
        conT = sqlite3.connect('databases/tracking.db')
        curT = conT.cursor()
        for table in ["reaction_embeds_singlepage", "reaction_embeds_multipage", "reaction_embeds_multipage_current"]:
            curT.execute(f"DELETE FROM {table} WHERE utc_timestamp < ?", (threshold,))
        conT.commit()



async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(TimeLoops(bot))

import asyncio
import discord
import sqlite3

from cogs.utils.utl_discord import DiscordUtils        as utl_d
from cogs.utils.utl_general import GeneralUtils        as utl_g
from cogs.utils.utl_simple  import SimpleUtils         as utl_s
from cogs.utils.utl_time    import TimeUtils           as utl_tm
from cogs.utils.utl_time    import DAY
from cogs.utils.utl_trans   import TransformationUtils as utl_t

# SENDING THE DUE REMINDERS (one-time and recurring, called every minute by the time loops; the reminder commands are in general/fnc_reminders)



class DueReminderFunctions():

    async def get_channel(bot, channel_id: int):
        channel = bot.get_channel(channel_id)
        if channel is None:
            try:
                channel = await bot.fetch_channel(channel_id)
            except Exception:
                channel = None
        return channel



    async def temp_reminders(bot, notify) -> None:
        """sends the due one-time reminders, notify: function (title, message, success, server_id) for errors"""
        now  = utl_s.utcnow()
        conS = sqlite3.connect('databases/schedule.db')
        curS = conS.cursor()
        reminder_list = curS.execute("SELECT reminder_id, user_id, remindertext, guild_id, channel_id, og_message_id, og_time FROM reminders WHERE utc_timestamp <= ? ORDER BY utc_timestamp LIMIT 5", (now,)).fetchall()

        for reminder_id, user_id, remindertext, guild_id, channel_id, og_message_id, og_time in reminder_list:
            await asyncio.sleep(1)

            channel = await DueReminderFunctions.get_channel(bot, channel_id)

            if channel is None:
                await notify("Reminder", f"Error with channel ID {channel_id}, i.e. channel <#{channel_id}>. Reminder of <@{user_id}> could not be sent:```{str(remindertext)[:500]}```", False, guild_id)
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
                    await notify("Reminder", f"Error while trying to send reminder to <#{channel_id}>.\nError message:```{e}```\n-# {user_id}", False, guild_id)

            curS.execute("DELETE FROM reminders WHERE reminder_id = ? AND user_id = ?", (reminder_id, user_id))
            conS.commit()



    async def recc_reminders(bot, notify) -> None:
        """sends the due recurring reminders and saves their next time, notify: as in temp_reminders"""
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
                emoji         = utl_g.emoji_or_text(emoji_string, bot)
            except Exception as e:
                await notify("Recurring Reminder", f"Error with {interval} recurring reminder {reminder_id}.```{str(title)[:500]}```Error message:```{e}```{blocked_note}", False, guild_id)
                block(reminder_id)
                continue

            channel = await DueReminderFunctions.get_channel(bot, channel_id)
            if channel is None:
                await notify("Recurring Reminder", f"Error with channel ID {channel_id} of recurring reminder {reminder_id}, i.e. channel <#{channel_id}>.\n{blocked_note}", False, guild_id)
                block(reminder_id)
                continue

            # PINGS (the reminder switch only restricts who can create reminders, recurring ones are made by server managers anyway)

            if len(ping_list) > 0:
                try:
                    await channel.send(("Reminder! " + ' '.join([f"<@{user_id}>" for user_id in ping_list]) + " " + emoji).strip())
                except Exception as e:
                    await notify("Recurring Reminder", f"Error while trying to send pings of recurring reminder {reminder_id}.\nError message:```{e}```{blocked_note}", False, guild_id)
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
                await notify("Recurring Reminder", f"Error while trying to send recurring reminder {reminder_id} embed.\nError message:```{e}```{blocked_note}", False, guild_id)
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
                        await notify("Recurring Reminder", f"Potentially very old reminder. Function trying to find next appropriate date looped over 100000 times and was halted. Please review the recurring reminder {reminder_id} with title {title}.", False, guild_id)
                        next_time = now + utl_tm.recurring_time_to_seconds(interval, now)
                        break
                    next_time += utl_tm.recurring_time_to_seconds(interval, next_time)
            except Exception as e:
                await notify("Recurring Reminder", f"Error while trying to compute next reminding time of {reminder_id}:```{e}```{blocked_note}", False, guild_id)
                block(reminder_id)
                continue

            curS.execute("UPDATE recurring SET next_time = ?, interval = ? WHERE reminder_id = ?", (next_time, interval, reminder_id))
            conS.commit()

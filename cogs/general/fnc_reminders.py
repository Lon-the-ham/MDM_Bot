import discord
import re
import sqlite3

from cogs.utils.utl_discord import DiscordUtils         as utl_d
from cogs.utils.utl_general import GeneralUtils         as utl_g
from cogs.utils.utl_simple  import SimpleUtils          as utl_s
from cogs.utils.utl_time    import TimeUtils            as utl_tm
from cogs.utils.utl_time    import TIME_UNITS
from cogs.utils.utl_trans   import TransformationUtils  as utl_t



DISABLED_NOTE = "Note: Reminder setting is turned off. Non-mods cannot create new reminders at the moment."
MAX_TIMESTAMP = 253402300799 # 9999-12-31 23:59:59 UTC, later dates are out of range for the time calculations



class ReminderFunctions():

    #########################################################################################################
    ##                                            helper                                                   ##
    #########################################################################################################


    def reminders_enabled(server_id: int) -> bool:
        return utl_g.functionality_enabled(server_id, "reminder functionality")



    def connect():
        conS = sqlite3.connect('databases/schedule.db')
        return conS, conS.cursor()



    def next_id(curS, marker: str) -> int:
        """next reminder number: one more than the stored counter or the highest existing id"""
        stored = max([utl_s.force_integer(item[0]) for item in curS.execute("SELECT num FROM taskmarker WHERE type = ?", (marker,)).fetchall()], default=0)

        if marker == "recurring":
            existing = [utl_s.force_integer(str(item[0]).upper().removeprefix("R")) for item in curS.execute("SELECT reminder_id FROM recurring").fetchall()]
        else:
            existing = [utl_s.force_integer(item[0]) for item in curS.execute("SELECT reminder_id FROM reminders").fetchall()]

        new_id = max(stored, max(existing, default=100)) + 1

        curS.execute("DELETE FROM taskmarker WHERE type = ?", (marker,))
        curS.execute("INSERT INTO taskmarker VALUES (?, ?)", (marker, new_id))
        return new_id



    def short(text) -> str:
        return utl_t.clean_text_escape_markdown(utl_s.shorten(text, 50))



    def list_text(header: str, lines: list[str]) -> str:
        """header and as many whole lines as fit into an embed (4096 characters), with a note on how many are left out"""
        if len(lines) == 0:
            return header + "_none_"
        text = header
        for i, line in enumerate(lines):
            if len(text) + len(line) > 4096 - 30: # room for the note
                return text + f"… and {len(lines) - i} more"
            text += line + "\n"
        return text



    async def send_list(ctx, text: str) -> None:
        embed = discord.Embed(title="", description=text, color=0x000000)
        if not ReminderFunctions.reminders_enabled(ctx.guild.id):
            embed.set_footer(text=DISABLED_NOTE)
        await ctx.send(embed=embed)



    #########################################################################################################
    ##                                       create reminders                                              ##
    #########################################################################################################


    def parse_reminder_time(arguments: list[str], now: int, prefix: str) -> tuple[int, str]:
        """(UNIX timestamp, reminder text) from arguments like 'in 5 hours <text>', 'at <UNIX timestamp> <text>' or '5h <text>'
        raises ValueError with the message for the user"""
        arguments = list(arguments)
        time_type = arguments.pop(0).lower() if arguments and arguments[0].lower() in ["in", "at"] else "undecided"
        if len(arguments) == 0:
            raise ValueError("Command needs arguments") # e.g. only `me` or `at`

        # discord timestamp (e.g. <t:2023668360:f> or <t:2023668360>) as UNIX timestamp, with or without 'at'
        discord_timestamp = re.fullmatch(r"<t:(-?\d+)(:[tTdDfFR])?>", arguments[0])
        if discord_timestamp:
            arguments[0] = discord_timestamp.group(1)
            if time_type == "undecided":
                time_type = "at"

        if time_type == "undecided":
            first = arguments[0]
            if utl_s.represents_integer(first):
                unit_follows = len(arguments) > 1 and arguments[1].lower() in TIME_UNITS
                time_type = "at" if int(first) > now and not unit_follows else "in"
            elif first[:1].isdecimal():
                time_type = "in" # number and unit without space, e.g. 5h
            else:
                raise ValueError(f"Error (possibly in syntax): Use e.g. `{prefix}remind in 5 hours` or `{prefix}remind at <UNIX timestamp>`.")

        if time_type == "at":
            if not utl_s.represents_integer(arguments[0]):
                raise ValueError("Error with `at` reminder: invalid UNIX timestamp")
            utc_timestamp = int(arguments.pop(0))
            if utc_timestamp < now + 60:
                raise ValueError("Error with `at` reminder: UNIX timestamp needs to be at least a minute in the future.")
            if utc_timestamp > MAX_TIMESTAMP:
                raise ValueError("Error with `at` reminder: UNIX timestamp is too far in the future.")
            if arguments and arguments[0].lower() in ["to", "about"]:
                arguments.pop(0)
            return utc_timestamp, ' '.join(arguments) or "*vaguely gestures*"

        try:
            timeseconds, _, remindertext = utl_tm.timeparse(' '.join(arguments), now)
        except (ValueError, OverflowError):
            # dates outside the years 1 to 9999
            raise ValueError("Error: Given time is negative." if arguments[0].startswith("-") else "Error: Given time is too far in the future.")
        except Exception as e:
            raise ValueError(f"Error while trying to fetch time: {e}")
        if timeseconds is None:
            raise ValueError("Error with the given amount of time.")
        if timeseconds < 0:
            raise ValueError("Error: Given time is negative.")
        if timeseconds < 60:
            raise ValueError("Time is too short for me to act.")
        if now + timeseconds > MAX_TIMESTAMP:
            raise ValueError("Error: Given time is too far in the future.")
        return now + timeseconds, remindertext or "*vaguely gestures*"



    async def remind(ctx, args: str) -> None:
        if not ctx.author.guild_permissions.manage_guild and not ReminderFunctions.reminders_enabled(ctx.guild.id):
            await ctx.send("Reminder functionality has been disabled. Creating new reminders is a mod privilege as of now.")
            return

        arguments = utl_t.remove_role_mentions(utl_t.clean_text(args), ctx.guild).split()
        if len(arguments) == 0:
            await ctx.send("Command needs arguments")
            return

        # who: the author ('me' or nothing) or a mentioned user
        user_id = ctx.author.id
        if arguments[0].lower() == "me":
            arguments.pop(0)
        elif utl_s.user_id(arguments[0], plain=False) is not None:
            user_id = utl_s.user_id(arguments.pop(0), plain=False)
            # reminders for others only by server managers: they ping the other user, and only that user can list/remove them
            if not ctx.author.guild_permissions.manage_guild and user_id != ctx.author.id:
                await ctx.send("You can only set reminders for yourself.")
                return

        now = utl_s.utcnow()
        try:
            utc_timestamp, remindertext = ReminderFunctions.parse_reminder_time(arguments, now, ctx.bot.prfx)
        except ValueError as e:
            await ctx.send(str(e))
            return

        conS, curS  = ReminderFunctions.connect()
        reminder_id = ReminderFunctions.next_id(curS, "reminders")
        curS.execute("INSERT INTO reminders VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", (reminder_id, str(ctx.author.name), user_id, utc_timestamp, remindertext, ctx.guild.id, str(ctx.guild.name), ctx.channel.id, str(ctx.channel.name), ctx.message.id, now))
        conS.commit()

        readable_time = utl_tm.seconds_to_readable_time(utc_timestamp - now, False, now)
        whom = "you" if user_id == ctx.author.id else f"<@{user_id}>"
        await utl_d.safe_reply(ctx, f"Alrighty. Will remind {whom} in {readable_time} or so.\n(ID: {reminder_id} | <t:{utc_timestamp}:f>)", allowed_mentions=discord.AllowedMentions.none())



    def parse_recurring(ctx, arguments: list[str]) -> dict:
        """the 9 arguments of a recurring reminder (empty ones with defaults), raises ValueError with the message for the user
        everything is checked here: an error at the first firing would block the reminder"""
        def invalid(arg_number: int, message: str) -> ValueError:
            return ValueError(f"Error with provided arguments (arg {arg_number}):```{message}```")
        def is_url(s: str) -> bool:
            return s.startswith(("https://", "http://"))

        arguments = arguments + [""] * (9 - len(arguments))

        # 1: first time (in the future: a time in the past would be sent right away as an 'old reminder that was stuck')
        if not utl_s.represents_integer(arguments[0]):
            raise invalid(1, "needs to be a UNIX timestamp")
        first_time = int(arguments[0])
        if first_time < utl_s.utcnow() + 60:
            raise invalid(1, "the first reminder time needs to be in the future")
        if first_time > MAX_TIMESTAMP:
            raise invalid(1, "the first reminder time is too far in the future")

        # 2: interval, with the day written out (e.g. 'monthly' -> 'monthly on 31st'), so it doesn't drift
        interval = utl_tm.anchored_interval(arguments[1].lower(), first_time)
        try:
            utl_tm.recurring_time_to_seconds(interval, first_time)
        except Exception as e:
            raise invalid(2, e)

        # 3: channel
        channel = ctx.channel if arguments[2] == "" else utl_d.find_text_channel(ctx.guild, arguments[2])
        if channel is None:
            raise invalid(3, "channel seems to be invalid (needs to be a channel of this server)")
        permissions = channel.permissions_for(ctx.guild.me)
        if not (permissions.send_messages and permissions.embed_links):
            raise invalid(3, "I cannot send embeds in that channel")

        # 4-7: embed
        title     = arguments[3] or "Reminder!"
        text      = arguments[4] or "⏰"
        title_url = arguments[5] or "https://hammertime.cyou/"
        thumbnail = arguments[6]
        if len(title) > 256:
            raise invalid(4, "title can have at most 256 characters")
        if len(utl_g.custom_text_parse(text)) > 4096:
            raise invalid(5, "text can have at most 4096 characters")
        try:
            adapted_link = utl_tm.adapt_link(title_url, utl_g.link_week_day())
        except Exception as e:
            raise invalid(6, e)
        if not is_url(adapted_link):
            raise invalid(6, "title link needs to start with https://")
        if thumbnail != "" and not is_url(thumbnail):
            raise invalid(7, "thumbnail link needs to start with https://")

        # 8-9: pings (IDs or mentions) and the emoji sent with them
        ping_list = ','.join(str(user_id) for user_id in map(utl_s.user_id, arguments[7].split(",")) if user_id is not None)
        emoji     = arguments[8]
        if ping_list != "":
            ping_message = ("Reminder! " + ' '.join(f"<@{user_id}>" for user_id in ping_list.split(",")) + " " + utl_g.emoji_or_text(emoji, ctx.bot)).strip() # as the time loop sends it
            if len(ping_message) > 2000:
                raise invalid(8, "the ping message (pings and emoji) can have at most 2000 characters")

        return {"first_time": first_time, "interval": interval, "channel": channel, "title": title, "text": text, "title_url": title_url,
                "adapted_link": adapted_link, "thumbnail": thumbnail, "ping_list": ping_list, "emoji": emoji}



    async def remind_recurring(ctx, args: str) -> None:
        if args.strip() == "":
            await ctx.send("Command needs arguments")
            return

        arguments = [utl_t.clean_text(arg.strip()) for arg in args.split(";;")]
        if len(arguments) < 2:
            await ctx.send(f"Too few arguments. Make sure to separate them with double-semicolons. See `{ctx.bot.prfx}help remind recurring` for more info.")
            return
        try:
            r = ReminderFunctions.parse_recurring(ctx, arguments)
        except ValueError as e:
            await ctx.send(str(e))
            return

        # PREVIEW (as the time loop will send it) before saving: if discord refuses the embed (e.g. a malformed link), nothing is saved
        embed = discord.Embed(title=r["title"], url=r["adapted_link"], description=utl_g.custom_text_parse(r["text"]), color=0xf8de7e)
        if r["thumbnail"] != "":
            embed.set_thumbnail(url=r["thumbnail"])
        embed.set_footer(text="This is a preview.")
        try:
            await ctx.send(embed=embed)
        except Exception as e:
            await ctx.send(f"Error with provided arguments: discord refused the reminder embed, so it was not saved.```{str(e)[:1500]}```")
            return

        # SAVE
        conS, curS  = ReminderFunctions.connect()
        reminder_id = "R" + str(ReminderFunctions.next_id(curS, "recurring"))
        curS.execute("INSERT INTO recurring VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", (reminder_id, str(ctx.author.name), ctx.author.id, r["ping_list"], r["interval"], r["first_time"], r["title"], r["text"], r["title_url"], ctx.guild.id, str(ctx.guild.name), r["channel"].id, str(r["channel"].name), r["thumbnail"], r["emoji"]))
        conS.commit()

        pings = "none"
        if r["ping_list"] != "":
            pings = (', '.join(f"<@{user_id}>" for user_id in r["ping_list"].split(",")) + " " + utl_g.emoji_or_text(r["emoji"], ctx.bot)).strip()
        text  = f"Successfully added a recurring reminder with ID {reminder_id}!\n"
        text += f"{r['interval']} reminder in <#{r['channel'].id}>, first time <t:{r['first_time']}:R>\n"
        text += f"users who will be pinged: {pings}"
        await ctx.send(embed=discord.Embed(title="", description=text, color=0x000000))



    #########################################################################################################
    ##                                         show/remove                                                 ##
    #########################################################################################################


    async def list_channel(ctx) -> None:
        conS, curS = ReminderFunctions.connect()
        reminder_list = curS.execute("SELECT reminder_id, utc_timestamp, remindertext FROM reminders WHERE user_id = ? AND channel_id = ? ORDER BY reminder_id", (ctx.author.id, ctx.channel.id)).fetchall()

        lines = [f"`{reminder_id}.` ~<t:{utc_timestamp}:f> : {ReminderFunctions.short(remindertext)}" for reminder_id, utc_timestamp, remindertext in reminder_list]
        await ReminderFunctions.send_list(ctx, ReminderFunctions.list_text(f"⏰ <@{ctx.author.id}>'s reminders in <#{ctx.channel.id}>:\n", lines))



    async def list_server(ctx) -> None:
        conS, curS = ReminderFunctions.connect()
        reminder_list = curS.execute("SELECT reminder_id, utc_timestamp, remindertext, channel_id FROM reminders WHERE user_id = ? AND guild_id = ? ORDER BY reminder_id", (ctx.author.id, ctx.guild.id)).fetchall()

        lines = [f"`{reminder_id}.` ~<t:{utc_timestamp}:f> in <#{channel_id}>: {ReminderFunctions.short(remindertext)}" for reminder_id, utc_timestamp, remindertext, channel_id in reminder_list]
        await ReminderFunctions.send_list(ctx, ReminderFunctions.list_text(f"⏰ All of <@{ctx.author.id}>'s reminders on this server:\n", lines))



    async def list_recurring(ctx) -> None:
        """(ordered by length first: the IDs are text, R1000 comes after R999)"""
        conS, curS = ReminderFunctions.connect()
        reminder_list = curS.execute("SELECT reminder_id, next_time, remindertext, channel_id, interval, remindertitle FROM recurring WHERE guild_id = ? ORDER BY LENGTH(reminder_id), reminder_id", (ctx.guild.id,)).fetchall()

        lines = [f"`{reminder_id}.` ~<t:{next_time}:f> {interval} in <#{channel_id}>: [**{ReminderFunctions.short(title)}**] {ReminderFunctions.short(remindertext)}" for reminder_id, next_time, remindertext, channel_id, interval, title in reminder_list]
        await ctx.send(embed=discord.Embed(title="", description=ReminderFunctions.list_text("♻️⏰ All recurring reminders on this server:\n", lines), color=0x000000))



    async def remove(ctx, args: list[str]) -> None:
        is_manager = ctx.author.guild_permissions.manage_guild

        # PARSE ARGUMENTS: own one-time reminders by number, recurring ones (R<number>) only for server managers

        reminder_ids  = []
        recurring_ids = []
        for arg in args:
            digits = ''.join([x for x in arg if x.isdecimal()])
            if digits == "":
                continue
            if arg.upper().startswith("R"):
                recurring_ids.append("R" + str(int(digits)))
            else:
                reminder_ids.append(int(digits))

        if len(reminder_ids) == 0 and len(recurring_ids) == 0:
            await ctx.send("Please provide valid arguments.")
            return

        conS, curS = ReminderFunctions.connect()

        reminders_to_remove = [item for item in curS.execute("SELECT reminder_id, utc_timestamp, remindertext, channel_id FROM reminders WHERE user_id = ? ORDER BY reminder_id", (ctx.author.id,)).fetchall() if item[0] in reminder_ids]

        recurring_to_remove = []
        if is_manager:
            recurring_to_remove = [item for item in curS.execute("SELECT reminder_id, next_time, remindertext, channel_id FROM recurring WHERE guild_id = ? ORDER BY LENGTH(reminder_id), reminder_id", (ctx.guild.id,)).fetchall() if str(item[0]).upper() in recurring_ids]

        if len(reminders_to_remove) == 0 and len(recurring_to_remove) == 0:
            await ctx.send("You cannot remove any of these reminders.")
            return

        text_removed = ""
        if len(reminders_to_remove) > 0:
            text_removed += "**Removed reminder(s):**\n"
            for reminder_id, utc_timestamp, remindertext, channel_id in reminders_to_remove:
                curS.execute("DELETE FROM reminders WHERE user_id = ? AND reminder_id = ?", (ctx.author.id, reminder_id))
                text_removed += f"`{reminder_id}.` <t:{utc_timestamp}:f> in <#{channel_id}> : {ReminderFunctions.short(remindertext)}\n"

        if len(recurring_to_remove) > 0:
            text_removed += "\n**Removed recurring reminder(s):**\n"
            for reminder_id, utc_timestamp, remindertext, channel_id in recurring_to_remove:
                curS.execute("DELETE FROM recurring WHERE reminder_id = ? AND guild_id = ?", (reminder_id, ctx.guild.id))
                text_removed += f"`{reminder_id}.` <t:{utc_timestamp}:f> in <#{channel_id}> : {ReminderFunctions.short(remindertext)}\n"

        conS.commit()
        await ctx.send(embed=discord.Embed(title="", description=text_removed[:4096], color=0x000000))

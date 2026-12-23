import asyncio
import discord
import os
import pytz
import sqlite3

from cogs.admin.fnc_inactivity import InactivityFunctions as fnc_ia
from cogs.admin.utl_moderation import ModerationUtils     as utl_mod
from cogs.roles.utl_roles      import RoleUtils           as utl_r
from cogs.utils.utl_checks     import ComCheckUtils       as utl_c
from cogs.utils.utl_defaults   import DEFAULT_PERMISSIONS, FUNCTIONALITIES, NOTIFICATIONS, SPECIAL_CHANNELS, SPECIAL_ROLES, YOUTUBE_DOWNLOAD_MODES
from cogs.utils.utl_discord    import DiscordUtils        as utl_d
from cogs.utils.utl_general    import GeneralUtils        as utl_g
from cogs.utils.utl_simple     import SimpleUtils         as utl_s
from cogs.utils.utl_time       import TimeUtils           as utl_tm
from cogs.utils.utl_time       import WEEKDAYS


STATUS_TYPES = {
    "c": ["c", "competing", "competingin", "compete"],
    "l": ["l", "listening", "listeningto", "listen"],
    "p": ["p", "playing", "play"],
    "s": ["s", "streaming", "stream"],
    "w": ["w", "watching", "viewing", "watch"],
    "n": ["n", "no", "non", "none", "off"],
}
MUSIC_INFO_SERVICE_NAMES = {"lastfm": ["lastfm", "last.fm", "lfm"], "musicbrainz": ["musicbrainz", "mb"], "spotify": ["spotify"]} # (service key of the 'music info batch <service>' host setting -> names accepted)

# names of the host settings -> key in 0host.db (switches: also the key of bot.webinfo_import and the .env entry, numbers: also minimum and maximum)
HOST_TIMES    = {"reboot time": "time reboot", "reboot": "time reboot", "daily update": "time update", "daily update time": "time update", "update time": "time update"}
HOST_SWITCHES = {"rym scraping": ("rym scraping", "rym", "import_rym"), "metallum scraping": ("metallum scraping", "ma", "import_metallum"), "ma scraping": ("metallum scraping", "ma", "import_metallum"), "scrobbling": ("scrobbling", "lfm", "import_scrobbles"),
                 "scrobble auto update": ("scrobble auto update", None, None), "scrobble autoupdate": ("scrobble auto update", None, None), "scrobbling auto update": ("scrobble auto update", None, None),
                 "cloud backup": ("cloud backup", None, None), "cloudbackup": ("cloud backup", None, None), "dropbox backup": ("cloud backup", None, None),
                 "genre caches": ("genre caches", None, None), "genre cache": ("genre caches", None, None), "genre table caches": ("genre caches", None, None),
                 "make genre table caches": ("genre caches", None, None),
                 "metallum data": ("metallum data", None, None), "ma data": ("metallum data", None, None), "metal archives data": ("metallum data", None, None),
                 "music info auto fetch": ("music info auto fetch", None, None), "music info": ("music info auto fetch", None, None), "music info fetch": ("music info auto fetch", None, None)}
HOST_NUMBERS  = {"music info minutes": ("music info minutes", 1, 1440), "music info interval": ("music info minutes", 1, 1440),
                 "music info days": ("music info days", 1, 3650), "music cover days": ("music cover days", 1, 3650), "cover days": ("music cover days", 1, 3650)} # (key, minimum, maximum)
for service, names in MUSIC_INFO_SERVICE_NAMES.items(): # (batch size per service of the music info auto fetch)
    HOST_NUMBERS.update({f"music info batch {name}": (f"music info batch {service}", 1, 200) for name in names})
WEEK_START_NAMES = ["week start", "weekstart", "week start day", "noodles week start", "noodle week start"]

STATUS_TEXT = {"c": "competing in", "l": "listening to", "p": "playing", "s": "streaming", "w": "watching", "n": ""}


API_KEYS = [
    ("Contact E-Mail", "contact_email"), ("Dropbox Key", "dropbox_key"), ("Dropbox Secret", "dropbox_secret"), ("Dropbox Refresh Token", "dropbox_refresh_token"),
    ("Exchangerate Key", "exchangerate_key"), ("Google Image Search Key", "google_search_key"),
    ("Google Search Engine ID", "google_search_engine_id"), ("LastFM Key", "lfm_api_key"), ("LastFM Secret", "lfm_shared_secret"),
    ("OpenAI Key", "openai_secret_key"), ("Open Weather Map Key", "openweathermap_key"), ("Spotify Client ID", "Spotify_ClientID"),
    ("Spotify Client Secret", "Spotify_ClientSecret"), ("Wikipedia Token", "wikipedia_token"), ("WolframAlpha ID", "wolframalpha_id"),
]

SETTINGS_COLOUR = 0x468284
TURING_FALLBACK_EMOJI = "👍"



class SettingsFunctions():

    #########################################################################################################
    ##                                            helper                                                   ##
    #########################################################################################################


    def parse_on_off(args: list[str]):
        """True/False for on/off argument, None otherwise"""
        if len(args) == 0:
            return None
        return {"on": True, "off": False}.get(args[0].lower().replace("`", "").strip(), None)



    #########################################################################################################
    ##                                     switches and settings                                           ##
    #########################################################################################################


    async def switch_functionality(ctx, args: list[str], name: str):
        """returns new state or None if not changed"""
        active = SettingsFunctions.parse_on_off(args)
        if active is None:
            await ctx.send("Argument needs to be either `on` or `off`.")
            return None
        utl_g.set_functionality(ctx.guild.id, name, active=active)
        await ctx.send(f"{FUNCTIONALITIES[name][0]} turned {utl_s.on_off_from_bool(active)}!")
        return active



    async def switch_notification(ctx, args: list[str], name: str) -> None:
        active = SettingsFunctions.parse_on_off(args)
        if active is None:
            await ctx.send("Argument needs to be either `on` or `off`.")
            return
        utl_g.set_notification(ctx.guild.id, name, active)
        await ctx.send(f"{NOTIFICATIONS[name][0]} notification turned {utl_s.on_off_from_bool(active)}!")



    async def set_channel(ctx, args: list[str], key: str) -> None:
        if len(args) == 0:
            await ctx.send("Command needs a channel (mention, ID or name) or `none` as argument.")
            return
        if args[0].lower() == "none":
            utl_g.set_db_channel(ctx.guild.id, key, -1, "")
            await ctx.send(f"Removed {SPECIAL_CHANNELS[key]}.")
            return
        channel = utl_d.find_text_channel(ctx.guild, args[0])
        if channel is None:
            await ctx.send("This channel seems to not exist.")
            return
        utl_g.set_db_channel(ctx.guild.id, key, channel.id, channel.name)
        await ctx.send(f"{SPECIAL_CHANNELS[key]} changed to <#{channel.id}>!")



    async def set_special_role(ctx, args: list[str], key: str) -> None:
        if len(args) == 0:
            await ctx.send("Command needs a role (mention, ID or name) or `none` as argument.")
            return
        if args[0].lower() == "none":
            utl_g.set_db_role(ctx.guild.id, key, -1, "")
            await ctx.send(f"Removed {SPECIAL_ROLES[key]}, set to `none`.")
        else:
            role = utl_r.find_role(ctx.guild, ' '.join(args))
            if role is None:
                await ctx.send("Error: Invalid input, needs to be role mention, ID or name.")
                return
            utl_g.set_db_role(ctx.guild.id, key, role.id, role.name)
            warning = ""
            if not key.endswith("_moderator") and role >= ctx.guild.me.top_role: # moderator roles are never given by the bot
                warning = f"\nWarning: `@{role.name}` is above my highest role, I won't be able to assign it. Move my role higher in the server settings."
            await ctx.send(f"Set {SPECIAL_ROLES[key]} to `@{role.name}`.{warning}")

        if key.endswith("_moderator"):
            utl_mod.load_modtier_settings(ctx.bot)



    async def set_mod_role(ctx, args: list[str]) -> None:
        tier = args[0].lower().removeprefix("tier").removeprefix("t") if len(args) > 0 else ""
        if tier not in ["1", "2", "3", "4"] or len(args) < 2:
            await ctx.send("Command needs the tier (`1` to `4`, 1 being the highest) and a role (mention, ID or name) or `none`.\ni.e. `<prefix>set modrole 2 @moderators`".replace("<prefix>", ctx.bot.prfx))
            return
        await SettingsFunctions.set_special_role(ctx, args[1:], f"t{tier}_moderator")



    async def set_inactivity_filter(ctx, args: list[str]) -> None:
        was_active = utl_g.functionality_enabled(ctx.guild.id, "inactivity filter")
        active     = await SettingsFunctions.switch_functionality(ctx, args, "inactivity filter")
        if active and was_active:
            # already on: keep counting (a reset would wipe the activity data and delay the filter by the full number of days)
            _, _, start = utl_g.get_functionality(ctx.guild.id, "inactivity filter")
            if utl_s.represents_integer(str(start).strip()) and utl_s.force_integer(start) > 0:
                await ctx.send(f"It was already on, counting continues since <t:{utl_s.force_integer(start)}:f>.")
        elif active:
            # start counting from now
            now  = utl_s.utcnow()
            utl_g.set_functionality(ctx.guild.id, "inactivity filter", param_2=str(now))
            conT = sqlite3.connect('databases/tracking.db')
            curT = conT.cursor()
            # members in inactivity keep their entry: it holds the roles they get back with letmeout
            curT.execute("DELETE FROM user_activity WHERE guild_id = ? AND (previous_roles IS NULL OR previous_roles = '')", (ctx.guild.id,))
            conT.commit()
            await ctx.send(f"Reset counting time to <t:{now}:f>.")



    async def set_inactivity_days(ctx, args: list[str]) -> None:
        number = ' '.join(args).strip()
        if not utl_s.represents_integer(number) or int(number) <= 0:
            await ctx.send("Error: Input needs to be a positive integer.")
            return
        if int(number) < 7:
            await ctx.send("The number of days should be at least 7.")
            return
        utl_g.set_functionality(ctx.guild.id, "inactivity filter", param_1=str(int(number)))
        await ctx.send(f"Set the trigger time of the user inactivity filter to {int(number)} days!")



    async def set_genretag_channels(ctx, args: list[str]) -> None:
        if len(args) == 0 or args[0].lower() not in ["add", "insert", "remove", "delete", "del", "rem", "show", "display"]:
            await ctx.send("Error: Command needs either 1st arg `add` or `remove` followed by channels, or 1st arg `show`.")
            return

        directive = args[0].lower()
        _, _, param_2 = utl_g.get_functionality(ctx.guild.id, "genre tag reminder")
        channel_list = [x for x in param_2.split(";;") if x.strip() != ""]

        if directive not in ["show", "display"]:
            given = [utl_d.find_text_channel(ctx.guild, arg) for arg in args[1:]]
            if len(given) == 0 or None in given:
                await ctx.send("Error: Could not find (all) given channels.")
                return
            for channel in given:
                if directive in ["add", "insert"] and str(channel.id) not in channel_list:
                    channel_list.append(str(channel.id))
                elif directive not in ["add", "insert"] and str(channel.id) in channel_list:
                    channel_list.remove(str(channel.id))
            utl_g.set_functionality(ctx.guild.id, "genre tag reminder", param_2=';;'.join(channel_list))

        description = ' '.join([f"<#{channel_id}>" for channel_id in channel_list]) or "*none*"
        await ctx.send(embed=discord.Embed(title="Genre Tag Reminder Channels", description=description[:4096], color=0x000000))



    #########################################################################################################
    ##                                             texts                                                   ##
    #########################################################################################################


    async def set_welcome_text(ctx, text: str) -> None:
        """separate texts for servers with and without access wall"""
        user_id = ctx.author.id
        if utl_g.functionality_enabled(ctx.guild.id, "access wall"):
            utl_g.set_functionality(ctx.guild.id, "welcome message", param_2=text)
            default_text = f'Welcome <@{user_id}>! {utl_g.emoji("yay")}\nYou made it {utl_g.emoji("excited")}'
        else:
            utl_g.set_functionality(ctx.guild.id, "welcome message", param_1=text)
            default_text = f'Welcome <@{user_id}>! {utl_g.emoji("yay")}'

        if text == "":
            await ctx.send("Set welcome message text back to default.")
            await ctx.send("`PREVIEW:`\n" + default_text)
        else:
            await ctx.send("Done.")
            await ctx.send("`PREVIEW:`\n" + utl_g.custom_text_parse(text, user_id))



    async def set_accesswall_text(ctx, text: str) -> None:
        user_id = ctx.author.id
        utl_g.set_functionality(ctx.guild.id, "access wall", param_2=text)

        if text == "":
            await ctx.send("Set access wall message text back to default.")
            preview = f'Welcome <@{user_id}>!\nGive us a little intro about yourself and a moderator will verify and grant you access to the rest of the server as soon as possible.'
        else:
            await ctx.send("Done.")
            preview = utl_g.custom_text_parse(text, user_id)
        await ctx.send("`PREVIEW:`\n" + preview)



    async def set_turingban_text(ctx, text: str) -> None:
        utl_g.set_functionality(ctx.guild.id, "turing ban message", param_1=text)

        if text == "":
            await ctx.send("Disabled turing ban message, set to none.")
            return

        disabled = [display for name, display in [("turing ban message", "the turing ban message"), ("access wall", "the access wall"), ("turing test", "the turing test")] if not utl_g.functionality_enabled(ctx.guild.id, name)]
        note = ""
        if len(disabled) > 0:
            note = "\nNote that " + ', '.join(disabled) + (" feature is" if len(disabled) == 1 else " features are") + " turned off."

        await ctx.send(f"Done.{note}\n\n`DM PREVIEW:`")
        await ctx.send(embed=discord.Embed(title="", description=utl_g.custom_text_parse(text, ctx.author.id), color=0xB80F0A))



    async def set_turing_action(ctx, args: list[str]) -> None:
        action = args[0].lower() if len(args) > 0 else ""
        if action not in ["kick", "ban"]:
            current = "ban" if utl_g.functionality_enabled(ctx.guild.id, "turing test ban") else "kick"
            await ctx.send(f"Argument needs to be either `kick` or `ban`. (currently: `{current}`)")
            return
        utl_g.set_functionality(ctx.guild.id, "turing test ban", active=(action == "ban"))
        await ctx.send(f"Users failing the turing test will now be {'banned' if action == 'ban' else 'kicked'}.")



    async def calibrate_turing_test(ctx, args: list[str]) -> None:
        prefix = ctx.bot.prfx
        turing_channel = utl_d.get_special_channel(ctx.guild, "turing channel")
        if turing_channel is None:
            await ctx.send(f"Error: No valid turing test channel set.\nUse `{prefix}set turingchannel #channel` and choose a valid channel.")
            return

        try:
            if len(args) == 0:
                # last message in channel (not this command, if it was sent there; last_message_id could also be a deleted message)
                messages = [msg async for msg in turing_channel.history(limit=2) if msg.id != ctx.message.id]
                message  = messages[0] if messages else None
                if message is None:
                    await ctx.send(f"Error: There is no message in {turing_channel.mention} that I can see. Write one (e.g. your rules) and use `{prefix}set turingmsg` afterwards.")
                    return
            else:
                message_id = args[0].split("/")[-1] if args[0].startswith("https://discord.com/channels/") else args[0]
                message = await turing_channel.fetch_message(int(message_id))
        except Exception:
            await ctx.send(f"Error: Could not find the message in channel {turing_channel.mention}. Argument needs to be a message ID or a message link.")
            return

        if len(message.reactions) > 0:
            trigger_emoji = str(message.reactions[0])
        else:
            trigger_emoji = None
            for candidate in [utl_g.emoji("pensive"), TURING_FALLBACK_EMOJI]: # the bot emoji could be unset or not usable
                try:
                    await message.add_reaction(candidate)
                    trigger_emoji = candidate
                    break
                except Exception as e:
                    utl_s.debug(f"Could not react with {candidate!r} to the turing message: {e}")
            if trigger_emoji is None:
                await ctx.send(f"Error: I can't react to the message in {turing_channel.mention}. Check my permissions there (add reactions, read message history).")
                return

        utl_g.set_functionality(ctx.guild.id, "turing test", param_1=trigger_emoji, param_2=str(message.id))
        await ctx.send(f"Done. Set trigger to: {trigger_emoji}")



    #########################################################################################################
    ##                                      bot-wide settings                                              ##
    #########################################################################################################


    async def set_activity(ctx, args: list[str]) -> None:
        if len(args) == 0:
            await ctx.send("Command needs arguments.\n1st arg needs to be C, L, P, S, W or N. The following will be the activity status text.```> c : competing in\n> l : listening to\n> p : playing\n> s : streaming \n> w : watching\n> n : (no status)```")
            return

        stat_type = next((short for short, aliases in STATUS_TYPES.items() if args[0].lower() in aliases), None)
        if stat_type is None:
            await ctx.send("1st arg needs to be C, L, P, S, W or N.")
            return

        stat_name = ' '.join(args[1:]).replace("\\e", "")[:128] # \e empty character
        if stat_type != "n" and stat_name.strip() == "":
            await ctx.send("Provided activity is an empty string.")
            return

        utl_g.set_bot_setting("status", stat_name, stat_type)

        try:
            await utl_d.set_discord_status(ctx.bot)
        except Exception as e:
            await ctx.send(f"Error while trying to change activity status in discord presence: {e}")
            return
        await ctx.send("Activity changed!")



    async def set_emoji(ctx, args: list[str]) -> None:
        prefix = ctx.bot.prfx
        if len(args) <= 1:
            await ctx.send(f"Error: Too few arguments.\n1st arg needs to be the emoji's shorthand name as you can find in `{prefix}settings emoji`.\n2nd arg needs to be the new emoji.")
            return

        conB = sqlite3.connect('databases/botsettings.db')
        curB = conB.cursor()
        name = args[0].lower()
        if curB.execute("SELECT name FROM emoji WHERE name = ?", (name,)).fetchone() is None:
            await ctx.send(f"Error: Could not find this shortname.\nCheck with `{prefix}settings emoji` which shortnames currently exist in the database.")
            return
        if not utl_r.is_usable_emoji(ctx.bot, args[1]):
            await ctx.send("Error: 2nd arg needs to be a unicode emoji or a custom emoji I can use (of a server I'm on).")
            return

        curB.execute("UPDATE emoji SET value = ? WHERE name = ?", (args[1], name))
        conB.commit()
        await ctx.send("Done.")



    async def set_permission(ctx, args: list[str]) -> None:
        """set permission <perm> <user|t1..t4|all mods> <on|off>"""
        prefix = ctx.bot.prfx
        if len(args) < 3:
            await ctx.send(f"Command needs 3 arguments: permission, who (`user`, `t1`-`t4` or `mods`) and `on`/`off`.\ni.e. `{prefix}set permission ban t3 on`\nSee `{prefix}settings permissions` for the current permissions.")
            return

        perm   = args[0].lower()
        who    = args[1].lower().removeprefix("tier")
        active = SettingsFunctions.parse_on_off(args[2:])

        conB = sqlite3.connect('databases/botsettings.db')
        curB = conB.cursor()
        known_perms = [item[0] for item in curB.execute("SELECT perm FROM permissions").fetchall()] + list(DEFAULT_PERMISSIONS.keys())
        if perm not in known_perms:
            await ctx.send(f"Error: Unknown permission `{perm}`. See `{prefix}settings permissions`.")
            return

        columns = {"user": ["user"], "users": ["user"], "mods": ["mod_t1", "mod_t2", "mod_t3", "mod_t4"], "t1": ["mod_t1"], "t2": ["mod_t2"], "t3": ["mod_t3"], "t4": ["mod_t4"], "1": ["mod_t1"], "2": ["mod_t2"], "3": ["mod_t3"], "4": ["mod_t4"]}.get(who)
        if columns is None or active is None:
            await ctx.send("Error: 2nd argument needs to be `user`, `t1`-`t4` or `mods`, 3rd argument `on` or `off`.")
            return

        # make sure the permission has an entry (with its current values) before changing it
        row = curB.execute("SELECT user, mod_t4, mod_t3, mod_t2, mod_t1 FROM permissions WHERE perm = ?", (perm,)).fetchone()
        if row is None:
            curB.execute("INSERT INTO permissions VALUES (?, ?, ?, ?, ?, ?)", (perm, *DEFAULT_PERMISSIONS.get(perm, (False, False, False, False, True))))
        for column in columns:
            curB.execute(f"UPDATE permissions SET {column} = ? WHERE perm = ?", (active, perm))
        conB.commit()
        await ctx.send(f"Permission `{perm}` turned {utl_s.on_off_from_bool(active)} for {who}.")



    async def bot_master(ctx, args: list[str]) -> None:
        """botmaster command: list (bot masters), add/remove (host only)
        stored in botsettings.db (shared by all instances via the backups), takes effect right away on this instance"""
        bot    = ctx.bot
        prefix = bot.prfx
        action = args[0].lower() if len(args) > 0 else "list"

        if action in ["list", "show"]:
            lines = [f"<@{user_id}>" + (" (host of this instance)" if user_id == bot.host_id else "") for user_id in bot.bot_master_ids]
            await ctx.send(embed=discord.Embed(title="Bot masters", description='\n'.join(lines)[:4096] or "*none*", color=SETTINGS_COLOUR)) # mentions in embeds don't ping
            return

        if action not in ["add", "remove", "rem", "delete", "del"] or len(args) < 2:
            await ctx.send(f"Use `{prefix}botmaster add @user`, `{prefix}botmaster remove @user` or `{prefix}botmaster list`.")
            return
        if not utl_c.is_host(ctx):
            await ctx.send("Error: Permission denied, only the host can add or remove bot masters.")
            return
        user_id = utl_s.user_id(args[1])
        if user_id is None:
            await ctx.send("Error: Second argument needs to be a user mention or user ID.")
            return

        conB = sqlite3.connect('databases/botsettings.db')
        curB = conB.cursor()
        if action == "add":
            try:
                user = await bot.fetch_user(user_id)
            except Exception:
                await ctx.send("Error: Could not find a user with this ID.")
                return
            if user.bot:
                await ctx.send("Error: Bot accounts can't be bot masters.")
                return
            if user_id in bot.bot_master_ids:
                await ctx.send(f"{user.mention} already is a bot master.")
                return
            num = max([utl_s.force_integer(item[0]) for item in curB.execute("SELECT num FROM bot_settings WHERE name = ?", ("master",)).fetchall()], default=0) + 1
            curB.execute("INSERT INTO bot_settings VALUES (?, ?, ?, ?)", ("master", num, str(user_id), str(user.name)))
            conB.commit()
            bot.bot_master_ids.append(user_id)
            await ctx.send(f"{user.mention} is now a bot master. The other instances take this over with the next sync or switch.")
        else:
            if user_id == bot.host_id:
                await ctx.send("Error: The host of this instance is always a bot master (`host_user_id` in the `.env` file).")
                return
            curB.execute("DELETE FROM bot_settings WHERE name = ? AND value = ?", ("master", str(user_id)))
            conB.commit()
            if curB.rowcount == 0 and user_id not in bot.bot_master_ids:
                await ctx.send(f"<@{user_id}> is not a bot master.")
                return
            if user_id in bot.bot_master_ids:
                bot.bot_master_ids.remove(user_id)
            await ctx.send(f"<@{user_id}> is no longer a bot master. The other instances take this over with the next sync or switch.")



    async def set_moderation(ctx, args: list[str]) -> None:
        bot    = ctx.bot
        server = ctx.guild
        arg    = args[0].lower() if len(args) > 0 else ""

        if arg == "":
            status = "enabled" if bot.is_moderated_server(server.id) else "disabled"
            await ctx.send(f"Moderation is `{status}` on this server.")
        elif arg == "on":
            if utl_mod.enable_moderation(bot, server.id, server.name):
                await ctx.send("Moderation enabled on this server.")
            else:
                await ctx.send("Moderation already was enabled on this server.")
        elif arg == "off":
            if server.id == bot.main_guild_id:
                await ctx.send("The main server can't be unmoderated.")
            elif utl_mod.disable_moderation(bot, server.id):
                await ctx.send("Moderation disabled on this server. Its settings are kept in case you enable it again.")
            else:
                await ctx.send("Moderation already was disabled on this server.")
        else:
            await ctx.send("Argument invalid. Use `on` or `off`.")



    async def host_setting(ctx, args: list[str]) -> None:
        """hostsetting command, reaches all instances (host settings are instance specific, in 0host.db)
        optional first argument: instance number (0: all instances), without it the active instance (in DMs: the instance DMed)
        an instance only answers if it is addressed: with 0 the instances of other hosts stay silent instead of denying permission"""
        own = ctx.bot.bot_instance
        target = None
        if len(args) > 0 and utl_s.represents_integer(args[0]):
            target, args = int(args[0]), args[1:]

        if target is None:
            addressed = ctx.guild is None or ctx.bot.is_active()
        else:
            addressed = target in [0, own]
        if not addressed:
            if ctx.guild is None: # in DMs this is the only instance that sees the command
                await ctx.send(f"This is instance {own}, use instance {target}'s bot account or a server channel.")
            return

        if not utl_c.is_host(ctx):
            if target != 0:
                await ctx.send(f"Error: Permission denied, you are not the host of instance {own}.")
            return

        text = await SettingsFunctions.set_host_setting(ctx, args)
        await ctx.send(f"`instance {own}:` {text}"[:2000])



    async def set_host_setting(ctx, args: list[str]) -> str:
        """settings in 0host.db (names and aliases: HOST_TIMES, HOST_NUMBERS, HOST_SWITCHES), returns the answer for the host"""
        if [a.lower() for a in args[:2]] in [["metallum", "import"], ["ma", "import"], ["metallum", "match"], ["ma", "match"]]:
            return await SettingsFunctions.host_metallum(ctx, args[1].lower(), ' '.join(args[2:]))
        if len(args) < 2:
            return f"Too few arguments. Use e.g. `{ctx.bot.prfx}hostsetting reboot time 4:30` or `{ctx.bot.prfx}hostsetting rym scraping off`."

        # times and week start: the value is the last argument, or followed by a time zone
        for n_name_args in [len(args) - 1, len(args) - 2]:
            setting   = ' '.join(args[:n_name_args]).replace("_", " ").lower().strip()
            value     = args[n_name_args]
            time_zone = ' '.join(args[n_name_args + 1:]) or "UTC"
            if setting in WEEK_START_NAMES:
                return SettingsFunctions.host_week_start(ctx, value, time_zone)
            if setting in HOST_TIMES:
                return SettingsFunctions.host_time(setting, value.lower(), time_zone)

        setting = ' '.join(args[:-1]).replace("_", " ").lower().strip()
        value   = args[-1]
        if setting in ["youtube download", "ytdl", "youtubedownload"]:
            mode = value.lower().strip()
            if mode not in YOUTUBE_DOWNLOAD_MODES:
                return "Error: Mode needs to be one of " + ', '.join(f"`{m}`" for m in YOUTUBE_DOWNLOAD_MODES) + "."
            utl_g.set_host_setting("youtube download", mode)
            return f"Set youtube download to `{mode}`: {YOUTUBE_DOWNLOAD_MODES[mode]}."
        if setting == "music info batch" or setting in HOST_NUMBERS:
            return SettingsFunctions.host_number(ctx, setting, value)
        if setting in HOST_SWITCHES:
            return SettingsFunctions.host_switch(ctx, setting, value)

        return "Error: No such host setting. Use `reboot time`, `daily update`, `rym scraping`, `metallum scraping`, `metallum data`, `metallum import`, `metallum match`, `scrobbling`, `scrobble auto update`, `cloud backup`, `genre caches`, `week start`, `youtube download`, `music info auto fetch`, `music info minutes`, `music info batch` (optionally with `lastfm`, `musicbrainz` or `spotify`), `music info days` or `music cover days`."



    async def host_metallum(ctx, action: str, path: str) -> str:
        """Metal Archives dump: 'import' (path of the zip file or the folder of its CSV files, may contain spaces) and 'match' (both take a while: in a thread)"""
        from cogs.music.utl_metallum import MetallumUtils as utl_ma # (here: the admin functions don't need the music utilities otherwise)
        if action == "match":
            await ctx.send("Matching the scrobbled artists to the saved Metal Archives bands...")
            counts = await asyncio.to_thread(utl_ma.match_artists)
            return (f"Matched artists: {counts['mb']:,} by MusicBrainz link, {counts['name']:,} by name, {counts['country']:,} by name and country, {counts['manual']:,} manual; "
                    f"{counts['none']:,} without match. Changed {counts['changed']:,} artists and {counts.get('releases', 0):,} album rows.")
        path = path.strip().strip('"').strip("'")
        if not path:
            return f"Error: Give the path of the dump on the bot's machine, e.g. `{ctx.bot.prfx}hostsetting metallum import /home/bot/archive.zip` (the zip file or the folder with `metal_bands.csv` and `all_bands_discography.csv`)."
        await ctx.send("Importing the Metal Archives dump and matching the scrobbled artists, this takes a minute or two...")
        try:
            return await asyncio.to_thread(utl_ma.import_and_match, path)
        except Exception as e:
            return f"Error while importing the Metal Archives dump: {e}"[:1900]



    def host_week_start(ctx, value: str, time_zone: str) -> str:
        day = utl_tm.weekday_number(value)
        if day is None:
            return "Error: The week start needs a weekday, e.g. `monday` or `friday`, optionally followed by a time zone (default: UTC)."
        try:
            time_zone = pytz.timezone(time_zone).zone
        except pytz.UnknownTimeZoneError:
            return f"Error: Unknown time zone `{time_zone}`. Use e.g. `UTC` or `Europe/Berlin`."
        utl_g.set_host_setting("week start", WEEKDAYS[day], time_zone)
        last = WEEKDAYS[(day + 6) % 7]
        return (f"Set week start to `{WEEKDAYS[day]}` ({time_zone}): the weeks of `{ctx.bot.prfx}noodles` now run from {WEEKDAYS[day].capitalize()} 00:00 to {last.capitalize()} 23:59:59 {time_zone}, "
                f"the weekly bars of the plays graphs (e.g. `{ctx.bot.prfx}ap`) start on {WEEKDAYS[day].capitalize()} too (in UTC, like their days and months).")



    def host_time(setting: str, value: str, time_zone: str) -> str:
        """'H:M' or 'none', the time zone is only used by the reboot time"""
        key = HOST_TIMES[setting]
        if value != "none":
            hour, _, minute = value.partition(":")
            if not (utl_s.represents_integer(hour) and utl_s.represents_integer(minute) and 0 <= int(hour) <= 23 and 0 <= int(minute) <= 59):
                return "Error: Time needs to be of the form `<hour>:<minute>` (24h, no spaces) or `none`."
            value = f"{int(hour)}:{int(minute)}"
        if key == "time update" and value == "none":
            return "Error: The daily update can't be turned off."
        if key == "time update" and time_zone.upper() != "UTC":
            return "Error: The daily update time is always in UTC, leave out the time zone."
        if key == "time reboot":
            try:
                time_zone = pytz.timezone(time_zone).zone # also corrects the case, e.g. europe/berlin
            except pytz.UnknownTimeZoneError:
                return f"Error: Unknown time zone `{time_zone}`. Use e.g. `UTC` or `Europe/Berlin`."
        utl_g.set_host_setting(key, value, time_zone if key == "time reboot" else "UTC")

        note = ""
        if key == "time update":
            note = "\nThis change takes effect after a reboot."
        elif os.getenv("reboot") is not None or os.getenv("reboot_time") is not None:
            note = "\n⚠️ The reboot time in the `.env` file will overwrite this setting on the next start."
        return f"Set {setting} to `{value}`{f' ({time_zone})' if key == 'time reboot' and value != 'none' else ''}.{note}"



    def host_number(ctx, setting: str, value: str) -> str:
        if setting == "music info batch": # (all services at once)
            if not utl_s.represents_integer(value) or not 1 <= int(value) <= 200:
                return "Error: `music info batch` needs a whole number from 1 to 200."
            for service in MUSIC_INFO_SERVICE_NAMES:
                utl_g.set_host_setting(f"music info batch {service}", str(int(value)))
            return (f"Set the music info batch of every service to `{int(value)}`. Per service: `{ctx.bot.prfx}hostsetting music info batch <lastfm/musicbrainz/spotify> <number>` "
                    f"(defaults: last.fm 100, MusicBrainz 30, Spotify 50).")

        key, minimum, maximum = HOST_NUMBERS[setting]
        if not utl_s.represents_integer(value) or not minimum <= int(value) <= maximum:
            return f"Error: `{key}` needs a whole number from {minimum} to {maximum}."
        utl_g.set_host_setting(key, str(int(value)))
        return f"Set {key} to `{int(value)}`."



    def host_switch(ctx, setting: str, value: str) -> str:
        key, short, env_name = HOST_SWITCHES[setting]
        active = SettingsFunctions.parse_on_off([value])
        if active is None:
            return "Error: 2nd arg needs to be `on` or `off`."
        utl_g.set_host_setting(key, utl_s.on_off_from_bool(active))
        if short is not None:
            ctx.bot.webinfo_import[short] = active
        if key == "metallum data": # (the genre tag index includes the MA tags or not: rebuilt)
            from cogs.music.utl_music import MusicUtils as utl_m # (here: see host_metallum)
            utl_m.artist_tags_changed()

        note = ""
        if env_name is not None and os.getenv(env_name) is not None:
            note = f"\n⚠️ The `{env_name}` entry in the `.env` file will overwrite this setting on the next start."
        return f"Set {key} to `{utl_s.on_off_from_bool(active)}`.{note}"



    #########################################################################################################
    ##                                         show settings                                               ##
    #########################################################################################################


    def text_features(server_id: int) -> list[str]:
        lines = []
        for name, (display, default) in sorted(FUNCTIONALITIES.items(), key=lambda x: x[1][0].lower()):
            active, param_1, param_2 = utl_g.get_functionality(server_id, name)
            extra = ""
            if name == "inactivity filter" and active:
                extra = f" ({fnc_ia.get_inactivity_days(server_id)} days)"
            elif name == "reaction roles" and active:
                extra = f" (sorting: `{param_1 or 'default'}`)"
            elif name in ["access wall", "turing ban message"]:
                text = param_2 if name == "access wall" else param_1
                extra = f" (text: `{'custom' if text.strip() else 'default'}`)"
            elif name == "welcome message":
                text = param_2 if utl_g.functionality_enabled(server_id, "access wall") else param_1
                extra = f" (text: `{'custom' if text.strip() else 'default'}`)"
            elif name == "turing test" and active:
                action = "ban" if utl_g.functionality_enabled(server_id, "turing test ban") else "kick"
                extra = f" (trigger: {param_1 or '⚠️ not set'}, action: `{action}`)"
            elif name == "turing test ban":
                continue # shown as action of the turing test
            lines.append(f"{display}: `{utl_s.on_off_from_bool(active)}`{extra}")
        return lines



    def text_notifications(server_id: int) -> list[str]:
        return [f"{display}: `{utl_s.on_off_from_bool(utl_g.notification_enabled(server_id, name))}`" for name, (display, default) in sorted(NOTIFICATIONS.items(), key=lambda x: x[1][0].lower())]



    def text_channels(server_id: int, keys: list[str] = None) -> list[str]:
        """the given special channels (default: all)"""
        lines = []
        for key in keys or SPECIAL_CHANNELS:
            display    = SPECIAL_CHANNELS[key]
            channel_id = utl_g.get_db_channel_id(server_id, key)
            lines.append(f"{display}: {f'<#{channel_id}>' if channel_id is not None else '*not set*'}")
        return lines



    def text_roles(server) -> list[str]:
        lines = []
        for key, display in SPECIAL_ROLES.items():
            role    = utl_d.get_special_role(server, key)
            lines.append(f"{display}: {role.mention if role is not None else '*not set*'}")
        return lines



    def text_mods(bot, server) -> list[str]:
        lines = []
        managers = [member for member in server.members if member.guild_permissions.manage_guild and not member.bot]
        lines.append("**Manage server permission** (count as tier 1):")
        lines.append(', '.join([member.mention for member in managers]) or "*none*")
        for tier in range(1, 5):
            role_id = bot.modtier_settings.get(server.id, {}).get(tier, -1)
            role    = server.get_role(role_id) if role_id is not None and role_id > 0 else None
            if role is None:
                lines.append(f"\n**Tier {tier}:** *role not set*")
            else:
                members = [member.mention for member in role.members if member not in managers]
                lines.append(f"\n**Tier {tier}:** {role.mention}")
                lines.append(', '.join(members) or "*no further members*")
        bots = [member.mention for member in server.members if member.guild_permissions.manage_guild and member.bot]
        if len(bots) > 0:
            lines.append("\n**Moderation bots:**\n" + ', '.join(bots))
        return lines



    def text_permissions() -> list[str]:
        conB = sqlite3.connect('databases/botsettings.db')
        curB = conB.cursor()
        rows = {item[0]: item[1:] for item in curB.execute("SELECT perm, user, mod_t4, mod_t3, mod_t2, mod_t1 FROM permissions").fetchall()}
        for perm, values in DEFAULT_PERMISSIONS.items():
            rows.setdefault(perm, values)

        def mark(value): return "✅" if value else "🚫"
        lines = ["`permission     ` `user` `T4` `T3` `T2` `T1`"]
        for perm in sorted(rows):
            user, t4, t3, t2, t1 = rows[perm]
            lines.append(f"`{perm:<15}` {mark(user)} {mark(t4)} {mark(t3)} {mark(t2)} {mark(t1)}")
        lines.append("\n-# applies to all servers, members with manage server permission count as T1")
        return lines



    def text_general(bot, server) -> list[str]:
        conB = sqlite3.connect('databases/botsettings.db')
        curB = conB.cursor()
        lines = [f"**Moderation:** `{'enabled' if bot.is_moderated_server(server.id) else 'disabled'}`"]

        lines.append("\n**Instances:**")
        for num, app_id in sorted(curB.execute("SELECT num, value FROM bot_settings WHERE name = ?", ("app id",)).fetchall(), key=lambda x: utl_s.force_integer(x[0])):
            lines.append(f"`Instance {num}`: <@{app_id}>")

        status = utl_g.get_bot_setting_row("status")
        if status is not None:
            lines.append(f"\n**Bot activity status:**\n`{STATUS_TEXT.get(str(status[1]), '?')} {status[0]}`")

        lines.append("\n**Settings:**")
        lines += SettingsFunctions.text_features(server.id)
        lines.append("\n**Notifications:**")
        lines += SettingsFunctions.text_notifications(server.id)
        lines.append("\n**Channels:**")
        lines += SettingsFunctions.text_channels(server.id)
        lines.append("\n**Roles:**")
        lines += SettingsFunctions.text_roles(server)
        return lines



    def text_channel_info(bot, server) -> list[str]:
        reference_role = utl_d.get_reference_role(bot, server)
        public_write = public_read = public_threads = public_vc = 0
        for channel in server.text_channels:
            perms = channel.permissions_for(reference_role)
            if perms.send_messages or perms.read_messages:
                if perms.send_messages:
                    public_write += 1
                else:
                    public_read += 1
                public_threads += len([thread for thread in channel.threads if not (thread.archived or thread.locked)])
        for channel in server.voice_channels:
            if channel.permissions_for(reference_role).connect:
                public_vc += 1

        return ["\n**Channels info:**",
                f"Text channels: {len(server.text_channels)}",
                f"Open threads: {sum(len(channel.threads) for channel in server.text_channels)}",
                f"Voice channels: {len(server.voice_channels)}",
                "\n**Public info:**",
                f"Text chat channels: {public_write}",
                f"Read-only channels: {public_read}",
                f"Open threads: {public_threads}",
                f"Voice channels: {public_vc}"]



    def text_emoji() -> list[str]:
        conB = sqlite3.connect('databases/botsettings.db')
        curB = conB.cursor()
        return [f"{i}. {name}: {value if str(value).strip() else fallback}" for i, (name, value, fallback) in enumerate(sorted(curB.execute("SELECT name, value, fallback FROM emoji").fetchall()), start=1)]



    def text_keys() -> list[str]:
        return [f"{display}: {'provided ✅' if os.getenv(key) else 'none 🚫'}" for display, key in API_KEYS]



    async def show_settings(ctx, args: list[str]) -> None:
        bot      = ctx.bot
        server   = ctx.guild
        argument = args[0].lower() if len(args) > 0 else "general"

        sections = {
            ("general", "default"):                     ("General settings",        lambda: SettingsFunctions.text_general(bot, server)),
            ("feature", "features", "on/off", "onoff"): ("Feature settings",        lambda: SettingsFunctions.text_features(server.id)),
            ("notification", "notifications"):          ("Notification settings",   lambda: SettingsFunctions.text_notifications(server.id) + ["\n" + SettingsFunctions.text_channels(server.id, ["botspam channel"])[0]]),
            ("channel", "channels"):                    ("Channel settings",        lambda: SettingsFunctions.text_channels(server.id) + SettingsFunctions.text_channel_info(bot, server)),
            ("role", "roles"):                          ("Role settings",           lambda: SettingsFunctions.text_roles(server)),
            ("mod", "mods", "moderator", "moderators", "staff"): ("Moderators",     lambda: SettingsFunctions.text_mods(bot, server)),
            ("permission", "permissions", "perms"):     ("Moderator permissions",   lambda: SettingsFunctions.text_permissions()),
            ("emoji", "emojis", "moji", "mojis"):       ("Emoji settings",          lambda: SettingsFunctions.text_emoji()),
            ("key", "keys"):                            ("Key settings",            lambda: SettingsFunctions.text_keys()),
        }

        for aliases, (title, function) in sections.items():
            if argument in aliases:
                await utl_d.multi_embed_message(ctx, f"{title} of {server.name}", function(), SETTINGS_COLOUR, f"server id: {server.id}")
                return

        await ctx.send(f"The provided argument seems to be faulty. Use one of: `{'`, `'.join([aliases[0] for aliases in sections])}`")

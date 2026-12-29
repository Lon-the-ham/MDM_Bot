import asyncio
import os
import pytz
import random
import re
import requests
import sqlite3

from pathlib import Path

from cogs.utils.utl_defaults import FUNCTIONALITIES, NOTIFICATIONS
from cogs.utils.utl_simple   import SimpleUtils  as utl_s
from cogs.utils.utl_time     import WEEKDAYS



class GeneralUtils():

    #########################################################################################################
    ##                                              databases                                              ##
    #########################################################################################################


    def create_database(path: str, tables: list[str], statements: list[str] = None) -> None:
        """creates folder, tables (definitions after CREATE TABLE IF NOT EXISTS) and further statements (e.g. indexes) of a database if missing"""
        try:
            Path(path).parent.mkdir(parents=True, exist_ok=True)
            con = sqlite3.connect(path)
            for table in tables:
                con.execute(f"CREATE TABLE IF NOT EXISTS {table}")
            for statement in statements or []:
                con.execute(statement)
            con.commit()
            con.close()
        except Exception as e:
            utl_s.debug(f"> error with database {path}:", e)



    def add_missing_columns(path: str, table: str, columns: list[str], statements: list[str] = None) -> list[str]:
        """adds columns (definitions like 'mb_release_type text') that an existing table of an earlier version lacks (at its end),
        runs the statements (e.g. filling them) only if a column was added, returns the names of the added columns"""
        added = []
        try:
            con      = sqlite3.connect(path)
            existing = [row[1] for row in con.execute(f"PRAGMA table_info({table})").fetchall()]
            for column in columns:
                if existing and column.split()[0] not in existing: # (no table: it is created with the columns)
                    con.execute(f"ALTER TABLE {table} ADD COLUMN {column}")
                    added.append(column.split()[0])
            if added:
                for statement in statements or []:
                    con.execute(statement)
            con.commit()
            con.close()
        except Exception as e:
            utl_s.debug(f"> error while adding columns to {table} of {path}:", e)
        return added



    def create_serverspecific_mod_database(server_id: int) -> None:
        GeneralUtils.create_database(f'databases/{server_id}/serversettings.db', [
            "functionalities        (name text, active bool, param_1 text, param_2 text)",
            "notifications          (name text, active bool, channel_id integer, channel_name text)",
            "protections            (id_type text, name text, obj_id integer, ban integer, kick integer, mute integer)",
            "reaction_role_settings (role_category text, active bool, radiobutton bool, msg_id integer, rank integer, embed_header text, embed_text text, embed_footer text, embed_color integer, access_wall bool, wall_msg_id integer)",
            "roles                  (role_id integer, name text, assignable bool, color integer, category text, emoji text, permissions text)",
            "special_channels       (channel_key text, channel_id integer, channel_name text)",
            "special_roles          (role_key text, role_id integer, role_name text)",
        ])



    def create_serverspecific_qol_databases(server_id: int) -> None:
        GeneralUtils.create_database(f'databases/{server_id}/community.db', [
            "pingterests     (name text, user_id integer, username text, details text)",
            "scrobble_crowns (artist_full text, artist_key text, crown_holder text, discord_name text, playcount integer, details text)",
        ])
        GeneralUtils.create_database(f'databases/{server_id}/shenanigans.db', [
            "custom  (custom_id integer, trigger_text text, trigger_type text, response text, response_type text)",
            "inspire (quote_id  integer, quote text, author text, link text)",
            "mrec    (mrec_id   integer, subcommand text, alias text, link text)",
            "sudo    (sudo_id   integer, command text, response1 text, response2 text)",
        ])



    #########################################################################################################
    ##                                                emoji                                                ##
    #########################################################################################################


    def emoji(name: str) -> str:
        """emoji from the database by name (its fallback if no value is set), otherwise a random one of the emojis with this alternative name, empty string if none"""
        underscored = ''.join(c for c in name.strip().lower().replace(" ", "_") if c.isalnum() or c == "_")
        if underscored.strip("_") == "":
            return "" # e.g. an emoji itself: it would match every entry without alternative name
        try:
            con  = sqlite3.connect('databases/botsettings.db')
            cur  = con.cursor()
            rows = {str(n): (str(v or "").strip(), str(f or "").strip()) for n, v, f in cur.execute("SELECT name, value, fallback FROM emoji").fetchall()}

            # by name (as given, with underscores, alphanumeric only)
            for term in [name.lower().strip(), underscored, utl_s.alphanum(name)]:
                if term in rows and any(rows[term]):
                    value, fallback = rows[term]
                    return value or fallback

            # by alternative name: random choice, set values preferred over fallbacks
            aliases   = cur.execute("SELECT value, fallback FROM emoji WHERE LOWER(alt_name) = ?", (underscored,)).fetchall()
            values    = list(dict.fromkeys(str(v).strip() for v, f in aliases if str(v or "").strip()))
            fallbacks = list(dict.fromkeys(str(f).strip() for v, f in aliases if not str(v or "").strip() and str(f or "").strip()))
            if values or fallbacks:
                return random.choice(values or fallbacks)

            utl_s.debug(f"Notification: Emoji with name '{name}' returned an empty string.")
            return ""

        except Exception as e:
            utl_s.debug(f"Error: {e}\n[utlG emoji]")
            return ""



    def emoji_or_text(text: str, bot) -> str:
        """the text itself if empty or a custom emoji the bot can use, otherwise the database emoji of that name, or the text as written"""
        text = str(text).strip()
        if text == "" or text in [str(x) for x in bot.emojis]:
            return text
        return GeneralUtils.emoji(text.lower()) or text



    def emoji_is_set(name: str) -> bool:
        """True if the emoji has a set value in the database (i.e. not only the fallback)"""
        try:
            con = sqlite3.connect('databases/botsettings.db')
            cur = con.cursor()
            found = cur.execute("SELECT value FROM emoji WHERE name = ?", (name.lower().strip(),)).fetchone()
            return found is not None and str(found[0] or "").strip() != ""
        except Exception as e:
            utl_s.debug(f"Error: {e}\n[utlG emoji_is_set]")
            return False



    #########################################################################################################
    ##                                             bot identity                                            ##
    #########################################################################################################


    def version_tag(bot) -> str:
        """bot version without spaces for user agents, e.g. 'v4.0.1'"""
        return str(getattr(bot, "version", "vX")).replace("version", "v").replace(" ", "").strip()



    def bot_headers(bot) -> dict:
        """request headers identifying the bot (for APIs without their own user agent rules)"""
        return {"user-agent": f"MDM_Bot/{GeneralUtils.version_tag(bot)}"} # (product/version, like the MusicBrainz user agent)



    async def api_get(url: str, headers: dict = None, params: dict = None, timeout: int = 15):
        """requests.get for addresses with an API key, outside the event loop
        raises ValueError without the address: connection errors of requests contain it, with the API key"""
        try:
            return await asyncio.to_thread(requests.get, url, headers=headers, params=params, timeout=timeout)
        except requests.RequestException as e:
            raise ValueError(f"connection error ({type(e).__name__})") from None



    #########################################################################################################
    ##                       server settings (serversettings.db of moderated servers)                      ##
    #########################################################################################################


    def get_db_role_id(server_id: int, role_key: str):
        """role ID saved in server's special_roles (e.g. 'timeout role'), None if not set"""
        return GeneralUtils.get_special_id(server_id, "special_roles", "role_key", "role_id", role_key)



    def get_db_channel_id(server_id: int, channel_key: str):
        """channel ID saved in server's special_channels (e.g. 'general channel'), None if not set"""
        return GeneralUtils.get_special_id(server_id, "special_channels", "channel_key", "channel_id", channel_key)



    def get_special_id(server_id: int, table: str, key_column: str, id_column: str, key: str):
        if not os.path.isfile(f'databases/{server_id}/serversettings.db'):
            return None
        try:
            conS = sqlite3.connect(f'databases/{server_id}/serversettings.db')
            row  = conS.cursor().execute(f"SELECT {id_column} FROM {table} WHERE {key_column} = ?", (key,)).fetchone()
            if row is not None and utl_s.force_integer(row[0]) > 0:
                return utl_s.force_integer(row[0])
        except Exception as e:
            utl_s.debug(f"Error while fetching {key} of server {server_id}: {e}")
        return None



    def set_db_channel(server_id: int, channel_key: str, channel_id: int, channel_name: str) -> None:
        """saves special channel (channel_id -1 to remove)"""
        GeneralUtils.set_special_id(server_id, "special_channels", "channel_key", channel_key, channel_id, channel_name)



    def set_db_role(server_id: int, role_key: str, role_id: int, role_name: str) -> None:
        """saves special role (role_id -1 to remove)"""
        GeneralUtils.set_special_id(server_id, "special_roles", "role_key", role_key, role_id, role_name)



    def set_special_id(server_id: int, table: str, key_column: str, key: str, obj_id: int, name: str) -> None:
        conS = sqlite3.connect(f'databases/{server_id}/serversettings.db')
        curS = conS.cursor()
        curS.execute(f"DELETE FROM {table} WHERE {key_column} = ?", (key,))
        curS.execute(f"INSERT INTO {table} VALUES (?, ?, ?)", (key, obj_id, name))
        conS.commit()



    def functionality_enabled(server_id: int, name: str, default: bool = None) -> bool:
        """whether functionality is switched on in the server's serversettings
        (default from utl_defaults if the server has no moderation database or the functionality isn't set)"""
        return GeneralUtils.get_functionality(server_id, name, default)[0]



    def get_functionality(server_id: int, name: str, default: bool = None) -> tuple:
        """(active, param_1, param_2) of a functionality in the server's serversettings
        (default from utl_defaults, "", "") if not set"""
        if default is None:
            default = FUNCTIONALITIES.get(name, ("", False))[1]
        if not os.path.isfile(f'databases/{server_id}/serversettings.db'):
            return default, "", ""
        try:
            conS = sqlite3.connect(f'databases/{server_id}/serversettings.db')
            curS = conS.cursor()
            row  = curS.execute("SELECT active, param_1, param_2 FROM functionalities WHERE name = ?", (name,)).fetchone()
            if row is not None:
                return bool(row[0]), str(row[1] or ""), str(row[2] or "")
        except Exception as e:
            utl_s.debug(f"Error while fetching functionality '{name}' of server {server_id}: {e}")
        return default, "", ""



    def last_task_day(name: str) -> int:
        """day a daily task last ran (e.g. 20261231), 0 if never"""
        row = sqlite3.connect('databases/schedule.db').execute("SELECT num FROM taskmarker WHERE type = ?", (name,)).fetchone()
        return utl_s.force_integer(row[0]) if row is not None else 0



    def set_task_day(name: str, day: int) -> None:
        with sqlite3.connect('databases/schedule.db') as con:
            con.execute("DELETE FROM taskmarker WHERE type = ?", (name,))
            con.execute("INSERT INTO taskmarker VALUES (?, ?)", (name, day))



    def nsfw_mode(server_id: int) -> str:
        """how the server shows covers marked as NSFW: 'enable', 'blur' (default, also in DMs) or 'disable'"""
        if server_id is None or not GeneralUtils.is_moderated(server_id):
            return "blur" # (a server whose moderation was turned off keeps its settings, but can't change them)
        return GeneralUtils.get_functionality(server_id, "nsfw pictures")[1] or "blur"



    def is_moderated(server_id: int) -> bool:
        """whether moderation is enabled on the server (from the database, where no bot object is at hand)"""
        try:
            conB = sqlite3.connect('databases/botsettings.db')
            return conB.cursor().execute("SELECT 1 FROM bot_settings WHERE name = ? AND value = ?", ("server id", str(server_id))).fetchone() is not None
        except Exception as e:
            utl_s.debug(f"Error while checking whether server {server_id} is moderated: {e}")
            return False



    def set_functionality(server_id: int, name: str, active: bool = None, param_1: str = None, param_2: str = None) -> None:
        """changes the given values of a functionality (None: keep current/default value)"""
        current_active, current_param_1, current_param_2 = GeneralUtils.get_functionality(server_id, name)
        values = (current_active if active is None else active, current_param_1 if param_1 is None else param_1, current_param_2 if param_2 is None else param_2)

        conS = sqlite3.connect(f'databases/{server_id}/serversettings.db')
        curS = conS.cursor()
        curS.execute("DELETE FROM functionalities WHERE name = ?", (name,))
        curS.execute("INSERT INTO functionalities VALUES (?, ?, ?, ?)", (name, *values))
        conS.commit()



    def notification_enabled(server_id: int, name: str) -> bool:
        """whether notification is switched on in the server's serversettings (default from utl_defaults if not set)"""
        default = NOTIFICATIONS.get(name, ("", False))[1]
        if not os.path.isfile(f'databases/{server_id}/serversettings.db'):
            return default
        try:
            conS = sqlite3.connect(f'databases/{server_id}/serversettings.db')
            curS = conS.cursor()
            row  = curS.execute("SELECT active FROM notifications WHERE name = ?", (name,)).fetchone()
            if row is not None:
                return bool(row[0])
        except Exception as e:
            utl_s.debug(f"Error while checking notification '{name}' of server {server_id}: {e}")
        return default



    def set_notification(server_id: int, name: str, active: bool) -> None:
        conS = sqlite3.connect(f'databases/{server_id}/serversettings.db')
        curS = conS.cursor()
        row  = curS.execute("SELECT channel_id, channel_name FROM notifications WHERE name = ?", (name,)).fetchone()
        channel_id, channel_name = row if row is not None else (0, "default")
        curS.execute("DELETE FROM notifications WHERE name = ?", (name,))
        curS.execute("INSERT INTO notifications VALUES (?, ?, ?, ?)", (name, active, channel_id, channel_name))
        conS.commit()



    #########################################################################################################
    ##                      bot-wide (botsettings.db) and instance settings (0host.db)                     ##
    #########################################################################################################


    def get_bot_setting_row(name: str) -> tuple:
        """(value, details) of a bot-wide setting in botsettings.db, None if not set"""
        try:
            conB = sqlite3.connect('databases/botsettings.db')
            return conB.cursor().execute("SELECT value, details FROM bot_settings WHERE name = ?", (name,)).fetchone()
        except Exception as e:
            utl_s.debug(f"Error while trying to fetch bot setting '{name}': {e}")
            return None



    def get_bot_setting(name: str, default: str = None) -> str:
        """value of a bot-wide setting in botsettings.db (default if not set)"""
        row = GeneralUtils.get_bot_setting_row(name)
        return default if row is None or row[0] is None else str(row[0]).strip()



    def link_week_day() -> int:
        """weekday (0 monday to 6 sunday) whose month/year a week counts as in adaptive links, bot-wide (default sunday)
        no command: set via the 'link week day' entry in botsettings.db's bot_settings, e.g. value 'monday'"""
        day = GeneralUtils.get_bot_setting("link week day", "sunday").lower()
        return WEEKDAYS.index(day) if day in WEEKDAYS else 6



    def set_bot_setting(name: str, value: str, details: str = "") -> None:
        """sets bot-wide setting in botsettings.db (single entry per name)"""
        conB = sqlite3.connect('databases/botsettings.db')
        curB = conB.cursor()
        curB.execute("DELETE FROM bot_settings WHERE name = ?", (name,))
        curB.execute("INSERT INTO bot_settings VALUES (?, ?, ?, ?)", (name, None, value, details))
        conB.commit()



    def get_host_setting_row(name: str) -> tuple:
        """(value, details) of an instance specific setting in 0host.db, None if not set"""
        try:
            con0 = sqlite3.connect('databases/0host.db')
            return con0.cursor().execute("SELECT value, details FROM settings WHERE name = ?", (name,)).fetchone()
        except Exception as e:
            utl_s.debug(f"Error while trying to fetch host setting '{name}': {e}")
            return None



    def get_host_setting(name: str, default: str = None) -> str:
        """value of an instance specific setting in 0host.db (default if not set)"""
        row = GeneralUtils.get_host_setting_row(name)
        return default if row is None or row[0] is None else str(row[0]).strip()



    def get_host_number(name: str, default: int) -> int:
        """an instance specific setting that is a positive whole number (default if not set or invalid)"""
        value = utl_s.force_integer(GeneralUtils.get_host_setting(name, ""))
        return value if value > 0 else default



    def week_start() -> tuple[int, str]:
        """(weekday 0-6, time zone name) weeks start with at 00:00: host setting 'week start' (value weekday, details time zone), default (0, 'UTC') (monday)"""
        row = GeneralUtils.get_host_setting_row("week start")
        if row is None or str(row[0] or "").lower() not in WEEKDAYS:
            return 0, "UTC"
        try:
            zone = pytz.timezone(str(row[1] or "UTC")).zone
        except pytz.UnknownTimeZoneError:
            zone = "UTC"
        return WEEKDAYS.index(str(row[0]).lower()), zone



    def set_host_setting(name: str, value: str, details: str = "") -> None:
        """sets instance specific setting in 0host.db (single entry per name)"""
        con0 = sqlite3.connect('databases/0host.db')
        cur0 = con0.cursor()
        cur0.execute("DELETE FROM settings WHERE name = ?", (name,))
        cur0.execute("INSERT INTO settings VALUES (?, ?, ?)", (name, value, details))
        con0.commit()



    #########################################################################################################
    ##                                             custom texts                                            ##
    #########################################################################################################


    def custom_text_parse(text_preparse: str, user_id: int = None) -> str:
        """
        write \\n for linebreaks
        @user to insert a mention of provided user via id (stays as written without user, e.g. in recurring reminders)
        emoji:name to insert emoji from database
        """
        text = text_preparse.replace("\\n", "\n")
        if user_id:
            text = re.sub(r"@user\b", f"<@{user_id}>", text) # also in e.g. "@user's" or "@user!"
        # unknown emoji names stay as written, so the mistake is visible
        return re.sub(r"emoji:(\w+)", lambda match: GeneralUtils.emoji(match.group(1)) or match.group(0), text)

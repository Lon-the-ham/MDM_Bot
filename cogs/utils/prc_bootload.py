import discord
import os
import shutil
import sqlite3

import pytz

from dotenv  import load_dotenv
from pathlib import Path

from cogs.admin.utl_activity   import ActivityUtils   as utl_act
from cogs.admin.utl_moderation import ModerationUtils as utl_mod
from cogs.utils.utl_defaults   import COOLDOWN_DEFAULTS, EMOJI_DEFAULTS, LIBRE_TRANSLATE_MIRRORS, FM_INDEXES, FM_OLD_INDEXES
from cogs.utils.utl_general    import GeneralUtils    as utl_g
from cogs.utils.utl_simple     import SimpleUtils     as utl_s

# (extension, .env entry that can switch it off)
MAIN_EXTENSIONS = [
    ("cogs.admin.cmd_instance_management",    "instance_management"),
    ("cogs.admin.cmd_servermoderation",       "servermoderation"),
    ("cogs.admin.cmd_settings",               "settings"),
    ("cogs.events.prc_eventresponse",         "eventresponse"),
    ("cogs.events.prc_timeloops",             "timeloops"),
    ("cogs.general.cmd_general_utility",      "general_utility"),
    ("cogs.general.cmd_help",                 "general_help"),
    ("cogs.general.cmd_shenanigans",          "shenanigans"),
    ("cogs.music.cmd_exchanges",              "music_exchanges"),
    ("cogs.music.cmd_fm",                     "music_fm"),
    ("cogs.music.cmd_info",                   "music_info"),
    ("cogs.music.cmd_scrobble_utility",       "scrobble_utility"),
    ("cogs.music.cmd_scrobble_visualization", "scrobble_visualization"),
    ("cogs.roles.cmd_roles",                  "roles"),
    ("cogs.roles.prc_reactionroles",          "reactionroles"),
    ("cogs.userown.cmd_memo",                 "memo"),
    ("cogs.userown.cmd_pingterest",           "pingterest"),
    ("cogs.xtended.cmd_youtube_download",     "youtube_download"),
]
OPTIONAL_EXTENSIONS = [("cogs.sandbox", "sandbox")] # not part of the repository, only loaded if present
STATUS_ACTIVITIES   = {"c": (discord.ActivityType.competing, "COMPETING IN"), "l": (discord.ActivityType.listening, "LISTENING TO"),
                       "p": (discord.ActivityType.playing, "PLAYING"), "w": (discord.ActivityType.watching, "WATCHING")}
STREAM_URL          = "https://www.twitch.tv/mdmbot/home"



class Environment():
    def __init__(self):
        load_dotenv()
        self.discord_token  = os.getenv("discord_token")

        try:
            self.main_guild_id  = int(os.getenv("guild_id"))
            self.bot_channel_id = int(os.getenv("bot_channel_id"))
        except Exception:
            raise ValueError("ERROR: .env file is not set up correctly.\nMake sure it includes guild_id and bot_channel_id")

        self.prefix         = (os.getenv("prefix") or "").strip()

        if self.prefix == "": # (an empty prefix would make every message a possible command)
            self.prefix     = "-"
            utl_s.debug("Note: Prefix was not set, it will default to a hyphen '-'")

        self.bot_instance   = utl_s.force_integer(os.getenv("bot_instance"))
        self.host_user_id   = utl_s.force_integer(os.getenv("host_user_id"))

        self.reboot_time_string = os.getenv("reboot") or os.getenv("reboot_time")

        # None if not set in .env (then the database value is used, see setup_webinfo_import)
        self.webinfo_import = {}
        for short, env_name in [("rym", "import_rym"), ("ma", "import_metallum"), ("lfm", "import_scrobbles")]:
            env_value = os.getenv(env_name)
            self.webinfo_import[short] = None if env_value is None or env_value.strip() == "" else utl_s.on_off_to_bool(env_value)

        # extension -> its .env switch (loaded unless the entry is 'false')
        self.main_extension_dict = {extension: os.getenv(env_name) for extension, env_name in MAIN_EXTENSIONS}
        self.optional_extension_dict = {extension: os.getenv(env_name) for extension, env_name in OPTIONAL_EXTENSIONS}



class BootLoadFunctions():

    #########################################################################################################
    ##                                   start-up: databases and settings                                  ##
    #########################################################################################################

    def create_necessary_databases(bot) -> None:
        Path("temp").mkdir(parents=True, exist_ok=True)
        utl_g.create_database('databases/0host.db', [
            "meta     (name text, value text)",
            "settings (name text, value text, details text)",
        ])
        utl_g.create_database('databases/botsettings.db', [
            "bot_settings      (name text, num integer, value text, details text)",
            "cooldown_settings (service text, cd_user integer, cd_mod_t4 integer, cd_mod_t3 integer, cd_mod_t2 integer, cd_mod_t1 integer, cd_type text, cd_bot integer, botwide_timeframe integer, botwide_amount_limit integer)",
            "emoji             (name text, value text, fallback text, alt_name text)",
            "mirrors           (service text, url text, priority integer, details text)",
            "permissions       (perm text, user bool, mod_t4 bool, mod_t3 bool, mod_t2 bool, mod_t1 bool)",
            "unwanted_tags     (string text, compare_type text, details text)",
            "genre_aliases     (alias text, canonical text, details text)",
        ])
        utl_g.create_database('databases/schedule.db', [
            "recurring  (reminder_id text, username text, user_id integer, pinglist text, interval text, next_time integer, remindertitle text, remindertext text, adaptivelink text, guild_id integer, guild_name text, channel_id integer, channel_name text, thumbnail text, emoji text)",
            "reminders  (reminder_id integer, username text, user_id integer, utc_timestamp integer, remindertext text, guild_id integer, guild_name text, channel_id integer, channel_name text, og_message_id integer, og_time integer)",
            "taskmarker (type text, num integer)",
        ])
        utl_g.create_database('databases/tracking.db', [
            "cooldowns                  (service text, user_id integer, utc_timestamp real)", # (seconds to one decimal place)
            "gpt_context                (guild_id integer, channel_id integer, user_id integer, user_name text, message_id integer, role text, content text, utc_timestamp integer)",
            "reaction_embeds_multipage  (embed_type text, guild_id integer, channel_id integer, message_id integer, app_id integer, invoker_id integer, page integer, chapter integer, title text, url text, thumbnail text, color integer, content text, fields_titles text, fields_contents text, footer text, author_name text, author_url text, author_icon text, invoker_name text, guild_name text, channel_name text, utc_timestamp integer)",
            "reaction_embeds_multipage_current (embed_type text, guild_id integer, channel_id integer, message_id integer, current_page integer, utc_timestamp integer)",
            "reaction_embeds_singlepage (embed_type text, guild_id integer, channel_id integer, message_id integer, app_id integer, invoker_id integer, invoker_name text, guild_name text, channel_name text, utc_timestamp integer)",
            "user_activity              (guild_id integer, guild_name text, user_id integer, user_name text, last_active integer, join_time integer, previous_roles text)",
            "users_excluded             (status text, guild_id integer, guild_name text, user_id integer, user_name text, role_id_list text, utc_timestamp integer)",
        ])
        utl_g.create_database('databases/userdata.db', [
            "lastfm       (user_id integer, username text, lfm_name text, details text)",
            "location     (user_id integer, username text, city text, state text, country text, zip_code text, longitude text, latitude text)",
            "memo         (memo_id text, user_id integer, username text, content text, category text, utc_timestamp integer)",
            "np_reactions (user_id integer, username text, emoji1 text, emoji2 text, emoji3 text, emoji4 text, emoji5 text, details text)",
            "tag_settings (user_id integer, username text, artist_scrobbles integer, album_scrobbles integer, track_scrobbles integer, server_rank integer, server_crown integer, server_artistplays integer, spotify_monthlylisteners integer, spotify_genretags integer, lastfm_listeners integer, lastfm_total_artistplays integer, lastfm_tags integer, musicbrainz_tags integer, musicbrainz_area integer, musicbrainz_date integer, rym_genretags integer, rym_area integer, rym_date integer, rym_releasetype integer, rym_average_rating integer, rym_individual_rating integer, redundancy_filter integer, metallum_tags integer)",
        ])
        # (metallum_tags of a later version: added at the end, as set_tag_settings writes the columns in the order of TAG_SETTINGS)
        utl_g.add_missing_columns('databases/userdata.db', "tag_settings", ["metallum_tags integer"], ["UPDATE tag_settings SET metallum_tags = 2"])
        utl_g.create_database('databases/info.db', [
            "exchangerates_USD (code text, value text, currency text, country text, last_updated text, utc_timestamp integer)",
        ])
        utl_g.create_database('databases/music/fm.db', [
            "info_artists       (artist_key text, ambiguity_id integer, lfm_tags text, lfm_image text, lfm_listeners integer, lfm_plays integer, mb_area text, mb_tags text, mbid text, spotify_tags text, spotify_image text, spotify_followers integer, spotify_popularity integer, spotify_id text, spotify_monthly_listeners integer, rym_tags text, rym_area text, rym_id integer, artist_full text, ma_id integer, ma_match text, ma_tags text, lfm_image_updated integer, lfm_tags_updated integer, mb_area_updated integer, mb_tags_updated integer, spotify_image_updated integer, spotify_tags_updated integer, spotify_monthly_listeners_updated integer, rym_area_updated integer, rym_tags_updated integer, ma_tags_updated integer)",
            "info_releases      (artist_key text, ambiguity_id integer, album_key text, album_extra text, lfm_listeners integer, lfm_plays integer, lfm_cover text, lfm_tags text, mb_tags text, mb_year integer, mb_date integer, mbid text, mb_release_type text, spotify_release_type text, spotify_cover text, spotify_tags text, spotify_popularity integer, spotify_id text, rym_release_type text, rym_cover text, rym_tags_1 text, rym_tags_2 text, rym_descriptors text, rym_year integer, rym_date integer, rym_image text, rym_avg_score text, rym_voters integer, rym_artist_id integer, rym_album_id integer, artist_full text, album_full text, ma_release_type text, ma_year integer, lfm_cover_updated integer, lfm_tags_updated integer, mb_date_updated integer, mb_tags_updated integer, mb_release_type_updated integer, spotify_cover_updated integer, spotify_tags_updated integer, rym_rating_updated integer, rym_tags_1_updated integer, rym_tags_2_updated integer, rym_descriptors_updated integer, ma_release_type_updated integer)",
            "info_tracks        (artist_key text, album_key text, track_key text, ambiguity_id integer, album_extra text, track_extra text, lfm_tags text, lfm_duration_sec integer, mbid text, mb_duration_sec integer, spotify_id text, spotify_popularity integer, spotify_duration_ms integer, rym_duration_sec integer, rym_avg_score text, rym_voters text, artist_full text, album_full text, track_full text)",
            "namealias_artists  (artist_alias text, artist_key text, ambiguity_id integer, details text, utc_timestamp integer)",
            "namealias_releases (artist_key text, ambiguity_id integer, album_alias text, album_key text, album_extra text, details text, utc_timestamp integer)",
            "scrobbles          (lfm_name text, utc_time integer, artist_key text, album_key text, track_key text, ambiguity_id integer, album_extra text, track_extra text, artist_full text, album_full text, track_full text)",
            "custom_images      (artist_key text, album_key text, image_url text, artist_full text, album_full text, details text, utc_timestamp integer)", # album_key '' for artist images
            "nsfw_releases      (artist_key text, album_key text, artist_full text, album_full text, details text, utc_timestamp integer)",
            "info_bands         (mbid text, artist_full text, page text, releases text, wikipedia text, page_updated integer, releases_updated integer, wikipedia_updated integer)", # MusicBrainz band pages and release lists (JSON) for the member timeline
        ], [f"DROP INDEX IF EXISTS {index}" for index in FM_OLD_INDEXES] + FM_INDEXES + ["PRAGMA journal_mode=WAL"])
        # (old indexes dropped first: the new ones reuse their freed pages instead of growing the file, sqlite never shrinks it by itself)
        # (WAL: reading doesn't block writing, e.g. during long scrobble queries)

        # columns of later versions in an existing fm.db (also one loaded from an older backup)
        # MusicBrainz release type: albums found on MusicBrainz before count as not looked up for it (the automatic fetch gets it),
        # ones that weren't found keep their lookup time (searching them again would find nothing new)
        utl_g.add_missing_columns('databases/music/fm.db', "info_releases", ["mb_release_type text", "mb_release_type_updated integer"],
                                  ["UPDATE info_releases SET mb_release_type_updated = mb_date_updated WHERE mbid IS NULL OR mbid = ''"])
        # saved Wikipedia timelines of the member timeline
        utl_g.add_missing_columns('databases/music/fm.db', "info_bands", ["wikipedia text", "wikipedia_updated integer"])
        # Metal Archives: the matched band, its tags, the release types (see utl_metallum), and the MA data itself in its own database
        utl_g.add_missing_columns('databases/music/fm.db', "info_artists", ["ma_id integer", "ma_match text", "ma_tags text", "ma_tags_updated integer"])
        utl_g.add_missing_columns('databases/music/fm.db', "info_releases", ["ma_release_type text", "ma_year integer", "ma_release_type_updated integer"])
        from cogs.music.utl_metallum import MetallumUtils as utl_ma # (here: the music utilities aren't needed elsewhere at start-up)
        utl_ma.create_database()



    def setup_moderated_servers(bot) -> None:
        """makes sure the main server (guild_id in .env) is registered as moderated and caches all moderated server IDs"""
        try:
            if utl_mod.add_moderated_server(bot.main_guild_id, main=True):
                utl_s.debug(f"> registered main server {bot.main_guild_id} as moderated server")
        except Exception as e:
            utl_s.debug("> error while registering main server:", e)

        bot.moderated_server_ids = utl_mod.get_moderated_servers()
        if bot.main_guild_id not in bot.moderated_server_ids:
            bot.moderated_server_ids.insert(0, bot.main_guild_id)



    def setup_server_databases(bot, server_id: int) -> None:
        """QoL databases for every server, moderation database only for moderated servers"""
        try:
            utl_g.create_serverspecific_qol_databases(server_id)
        except Exception as e:
            utl_s.debug(f"> error with server specific QoL databases for server {server_id}:", e)

        if bot.is_moderated_server(server_id):
            try:
                utl_g.create_serverspecific_mod_database(server_id)
            except Exception as e:
                utl_s.debug(f"> error with server specific moderation database for server {server_id}:", e)



    def load_activeness() -> int:
        """activity status: 1 active, 0 inactive (a new instance without saved activity starts inactive)"""
        saved = utl_act.get_meta("active")
        if saved is None:
            try:
                utl_act.set_active_in_db(False)
            except Exception as e:
                utl_s.debug("> error with activity check:", e)
            return 0
        return 0 if saved.lower().strip() == "no" else 1



    def getsave_version_from_file() -> str:
        """version from other/version.txt (first line), also saved in 0host.db"""
        try:
            with open('other/version.txt', 'r') as file:
                version = file.readline().strip() or "version ?"
        except Exception as e:
            version = "version ?"
            utl_s.debug("> error with version check:", e)
        utl_s.debug(f"> {version}")

        try:
            utl_act.set_meta("version", version)
        except Exception as e:
            utl_s.debug("> error while storing version number in DB:", e)
        return version



    def clear_db_residue() -> None:
        """clears the cooldown tracking and the temp folder (leftovers of the previous run)"""
        try:
            conT = sqlite3.connect('databases/tracking.db')
            curT = conT.cursor()
            curT.execute("DELETE FROM cooldowns")
            conT.commit()
        except Exception as e:
            utl_s.debug(f"> error while trying to clear cooldown database - user requests table: {e}")

        # clear temp folder (files and leftover work folders, e.g. of an interrupted cloud backup)
        for path in Path("temp").glob("*"): # (relative like the databases and other temp files, nothing if the folder is missing)
            if path.name == ".gitignore":
                continue
            try:
                if path.is_dir():
                    shutil.rmtree(path)
                else:
                    path.unlink()
            except Exception as e:
                utl_s.debug(f"> error while trying to clear {path.name} from temp folder:", e)



    def setup_bot_masters(bot) -> None:
        """bot masters from botsettings.db, the host (host_user_id in .env, if set) is always one"""
        conB    = sqlite3.connect('databases/botsettings.db')
        curB    = conB.cursor()
        masters = [utl_s.force_integer(item[0]) for item in curB.execute("SELECT value FROM bot_settings WHERE name = ?", ("master",)).fetchall()]
        host    = [bot.host_id] if bot.host_id > 0 else []
        if host and bot.host_id not in masters:
            curB.execute("INSERT INTO bot_settings VALUES (?, ?, ?, ?)", ("master", len(masters) + 1, str(bot.host_id), ""))
            conB.commit()
        bot.bot_master_ids = list(dict.fromkeys(bot.bot_master_ids + host + masters))



    def setup_cooldown_settings(bot) -> None:
        """caches the cooldown settings (bot.cooldown_settings, times in the database are in deciseconds) and moderator tier roles (bot.modtier_settings)
        a higher moderator tier never has a longer cooldown than a lower one"""
        conB = sqlite3.connect('databases/botsettings.db')
        curB = conB.cursor()
        # services without settings (e.g. a new instance) get the defaults, stored like the transfer stores them (deciseconds)
        known = {str(item[0]) for item in curB.execute("SELECT service FROM cooldown_settings").fetchall()}
        for service, (seconds, cd_type, timeframe, amount) in COOLDOWN_DEFAULTS.items():
            if service not in known:
                curB.execute("INSERT INTO cooldown_settings VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", (service, seconds * 10, seconds * 10, seconds * 10, 10, 10, cd_type, 10, timeframe * 10, amount))
        conB.commit()
        rows = curB.execute("SELECT service, cd_user, cd_mod_t4, cd_mod_t3, cd_mod_t2, cd_mod_t1, cd_type, cd_bot, botwide_timeframe, botwide_amount_limit FROM cooldown_settings").fetchall()

        for service, cd_user, cd_t4, cd_t3, cd_t2, cd_t1, cd_type, cd_bot, botwide_timeframe, botwide_amount_limit in rows:
            settings = {"usr": cd_user / 10}
            settings["mt4"] = min(cd_t4 / 10, settings["usr"])
            settings["mt3"] = min(cd_t3 / 10, settings["mt4"])
            settings["mt2"] = min(cd_t2 / 10, settings["mt3"])
            settings["mt1"] = min(cd_t1 / 10, settings["mt2"])
            settings["tpe"] = str(cd_type).lower().strip() == "soft"  # True: soft (wait), False: hard (refuse)
            settings["bot"] = cd_bot / 10
            settings["btf"] = botwide_timeframe / 10
            settings["bal"] = botwide_amount_limit
            settings["pre"] = min(settings["mt1"], settings["bot"], settings["btf"]) < 1 # sub-second cooldowns (mt1: the shortest user cooldown) are tracked in memory
            bot.cooldown_settings[service] = settings

        utl_mod.load_modtier_settings(bot)



    def setup_genre_aliases() -> None:
        """loads the admin genre aliases (-genrealias) into utl_genres"""
        try:
            from cogs.music.utl_music import MusicUtils as utl_m # (here: the music utilities aren't needed elsewhere at start-up)
            utl_m.load_genre_aliases()
        except Exception as e:
            utl_s.debug("> error while loading genre aliases:", e)



    def setup_botsettings_defaults() -> None:
        """default rows in botsettings.db where they are missing (e.g. on a new instance), existing rows (also customised ones) stay as they are:
        emoji names without row, LibreTranslate mirrors if there are none"""
        conB  = sqlite3.connect('databases/botsettings.db')
        curB  = conB.cursor()
        known = {str(item[0]) for item in curB.execute("SELECT name FROM emoji").fetchall()}
        missing = [(name, "", fallback, "") for name, fallback in EMOJI_DEFAULTS.items() if name not in known]
        if missing:
            curB.executemany("INSERT INTO emoji VALUES (?, ?, ?, ?)", missing)
            utl_s.debug(f"> added {len(missing)} default emoji")
        if curB.execute("SELECT 1 FROM mirrors WHERE service = ?", ("libre translate",)).fetchone() is None:
            curB.executemany("INSERT INTO mirrors VALUES (?, ?, ?, ?)", [("libre translate", url, priority, "") for priority, url in enumerate(LIBRE_TRANSLATE_MIRRORS, start=1)])
            utl_s.debug("> added default LibreTranslate mirrors")
        conB.commit()



    def setup_cooldown_in_memory_db():
        """returns the connection, which needs to be kept open: a shared in-memory database is deleted once its last connection closes"""
        conRAM = sqlite3.connect('file::memory:?cache=shared', uri=True)
        curRAM = conRAM.cursor()
        curRAM.execute('''CREATE TABLE IF NOT EXISTS cooldowns (service text, user_id integer, utc_timestamp_ds integer)''')
        curRAM.execute("DELETE FROM cooldowns")
        conRAM.commit()
        return conRAM



    def setup_webinfo_import(bot) -> None:
        """web import switches: the .env entry (if set) overwrites the host setting, otherwise the host setting is used"""
        for short, key in [("rym", "rym scraping"), ("ma", "metallum scraping"), ("lfm", "scrobbling")]:
            saved = utl_g.get_host_setting(key)
            if saved is None:
                continue
            if bot.webinfo_import[short] is None:
                bot.webinfo_import[short] = (saved != "off")
            elif utl_s.on_off_from_bool(bot.webinfo_import[short]) != saved:
                utl_g.set_host_setting(key, utl_s.on_off_from_bool(bot.webinfo_import[short]))



    def set_reboot_time(reboot_time_string: str) -> None:
        """reboot time from .env file overwrites the database entry, without .env entry the database entry (e.g. set via hostsetting command) is kept"""
        if reboot_time_string is None:
            saved = utl_g.get_host_setting_row("time reboot")
            reboot_time_string = f"{saved[0]} {saved[1] or ''}".strip() if saved is not None else "none"

        try:
            # time and time zone
            reboot_value, _, reboot_etc = reboot_time_string.strip().partition(" ")
            utl_g.set_host_setting("time reboot", reboot_value, reboot_etc)

            try:
                target_hour, target_minute = [utl_s.force_integer(x.strip()) for x in reboot_value.split(":")[:2]]
                try:
                    pytz.timezone(reboot_etc)
                    time_zone = reboot_etc
                except Exception:
                    time_zone = "UTC"
                utl_s.debug(f"> set reboot time: {target_hour:02d}:{target_minute:02d} {time_zone}")
            except Exception:
                utl_s.debug("> no reboot time set")
                utl_s.debug("(reboot time is only relevant so the bot knows around which time it should not start lengthier operations)")
        except Exception as e:
            utl_s.debug(f"> error while trying to set reboot time: {e}")



    #########################################################################################################
    ##                                       start-up: discord status                                      ##
    #########################################################################################################



    async def set_discord_status(bot) -> None:
        """the active instance shows the activity status saved in botsettings.db (set via the status command), inactive ones 'playing standby mode'
        called whenever the activity of the instance changes"""
        if not bot.is_active():
            await bot.change_presence(activity=discord.Game(name="standby mode"))
            utl_s.debug("> status: standby mode")
            return
        try:
            found = utl_g.get_bot_setting_row("status") # value: status text, details: status type
            stat_name, stat_type = (str(found[0]), str(found[1])) if found is not None else ("", "n")
            if stat_type == "n":
                await bot.change_presence(activity=None)
                utl_s.debug("> empty status")
            elif stat_type == "s":
                await bot.change_presence(activity=discord.Streaming(name=stat_name, url=STREAM_URL))
                utl_s.debug(f"> set status STREAMING {stat_name}")
            else:
                if stat_type not in STATUS_ACTIVITIES:
                    utl_s.debug("> saved status type is not valid, setting status type WATCHING")
                activity_type, text = STATUS_ACTIVITIES.get(stat_type, STATUS_ACTIVITIES["w"])
                await bot.change_presence(activity=discord.Activity(type=activity_type, name=stat_name))
                utl_s.debug(f"> set status {text} {stat_name}")
        except Exception as e:
            utl_s.debug(f"> error in loading default status: {e}")

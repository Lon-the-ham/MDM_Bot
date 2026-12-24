import asyncio
import os
import pytz

from cogs.music.utl_metallum  import MetallumUtils as utl_ma
from cogs.music.utl_music     import MusicUtils    as utl_m
from cogs.music.utl_rym       import RymUtils      as utl_rym
from cogs.music.utl_scrobbles import ScrobbleUtils as utl_sc
from cogs.utils.utl_checks    import ComCheckUtils as utl_c
from cogs.utils.utl_defaults  import MUSIC_INFO_DEFAULTS, YOUTUBE_DOWNLOAD_MODES
from cogs.utils.utl_general   import GeneralUtils  as utl_g
from cogs.utils.utl_simple    import SimpleUtils   as utl_s
from cogs.utils.utl_time      import TimeUtils     as utl_tm
from cogs.utils.utl_time      import WEEKDAYS

# HOST SETTINGS (hostsetting command): settings of a single instance, in 0host.db

MUSIC_INFO_SERVICE_NAMES = {"lastfm": ["lastfm", "last.fm", "lfm"], "musicbrainz": ["musicbrainz", "mb"], "spotify": ["spotify", "spoofy"]} # (service key of the 'music info batch <service>' host setting -> names accepted)

# names of the host settings -> key in 0host.db (switches: also the key of bot.webinfo_import and the .env entry, numbers: also minimum and maximum)
HOST_TIMES    = {"reboot time": "time reboot", "reboot": "time reboot", "daily update": "time update", "daily update time": "time update", "update time": "time update"}
HOST_SWITCHES = {
    "rym scraping":            ("rym scraping", "rym", "import_rym"),
    "metallum scraping":       ("metallum scraping", "ma", "import_metallum"),
    "ma scraping":             ("metallum scraping", "ma", "import_metallum"),
    "scrobbling":              ("scrobbling", "lfm", "import_scrobbles"),
    "scrobble auto update":    ("scrobble auto update", None, None),
    "scrobble autoupdate":     ("scrobble auto update", None, None),
    "scrobbling auto update":  ("scrobble auto update", None, None),
    "cloud backup":            ("cloud backup", None, None),
    "cloudbackup":             ("cloud backup", None, None),
    "dropbox backup":          ("cloud backup", None, None),
    "genre caches":            ("genre caches", None, None),
    "genre cache":             ("genre caches", None, None),
    "genre table caches":      ("genre caches", None, None),
    "make genre table caches": ("genre caches", None, None),
    "metallum data":           ("metallum data", None, None),
    "ma data":                 ("metallum data", None, None),
    "metal archives data":     ("metallum data", None, None),
    "music info auto fetch":   ("music info auto fetch", None, None),
    "music info":              ("music info auto fetch", None, None),
    "music info fetch":        ("music info auto fetch", None, None),
}
HOST_NUMBERS  = {
    "music info minutes":  ("music info minutes", 1, 1440),
    "music info interval": ("music info minutes", 1, 1440),
    "music info days":     ("music info days", 1, 3650),
    "music cover days":    ("music cover days", 1, 3650),
    "cover days":          ("music cover days", 1, 3650),
    "rym min votes":       ("rym min votes", 1, 100000),
    "rym minimum votes":   ("rym min votes", 1, 100000),
}
RATING_SD     = (0.3, 2.0) # minimum, maximum of 'rym rating sd'
for service, names in MUSIC_INFO_SERVICE_NAMES.items(): # (batch size per service of the music info auto fetch)
    HOST_NUMBERS.update({f"music info batch {name}": (f"music info batch {service}", 1, 200) for name in names})
WEEK_START_NAMES = ["week start", "weekstart", "week start day", "noodles week start", "noodle week start"]



class HostSettingsFunctions():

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

        text = await HostSettingsFunctions.set_host_setting(ctx, args)
        await ctx.send(f"`instance {own}:` {text}"[:2000])



    async def set_host_setting(ctx, args: list[str]) -> str:
        """settings in 0host.db (names and aliases: HOST_TIMES, HOST_NUMBERS, HOST_SWITCHES), returns the answer for the host"""
        if [a.lower() for a in args[:2]] in [["metallum", "import"], ["ma", "import"], ["metallum", "match"], ["ma", "match"]]:
            return await HostSettingsFunctions.host_metallum(ctx, args[1].lower(), ' '.join(args[2:]))
        if [a.lower() for a in args] == ["rym", "match"]:
            return await HostSettingsFunctions.host_rym_match(ctx)
        if len(args) < 2:
            return f"Too few arguments. Use e.g. `{ctx.bot.prfx}hostsetting reboot time 4:30` or `{ctx.bot.prfx}hostsetting rym scraping off`."

        # times and week start: the value is the last argument, or followed by a time zone
        for n_name_args in [len(args) - 1, len(args) - 2]:
            setting   = ' '.join(args[:n_name_args]).replace("_", " ").lower().strip()
            value     = args[n_name_args]
            time_zone = ' '.join(args[n_name_args + 1:]) or "UTC"
            if setting in WEEK_START_NAMES:
                return HostSettingsFunctions.host_week_start(ctx, value, time_zone)
            if setting in HOST_TIMES:
                return HostSettingsFunctions.host_time(setting, value.lower(), time_zone)

        setting = ' '.join(args[:-1]).replace("_", " ").lower().strip()
        value   = args[-1]
        if setting in ["youtube download", "ytdl", "youtubedownload"]:
            mode = value.lower().strip()
            if mode not in YOUTUBE_DOWNLOAD_MODES:
                return "Error: Mode needs to be one of " + ', '.join(f"`{m}`" for m in YOUTUBE_DOWNLOAD_MODES) + "."
            utl_g.set_host_setting("youtube download", mode)
            return f"Set youtube download to `{mode}`: {YOUTUBE_DOWNLOAD_MODES[mode]}."
        if setting == "music info batch" or setting in HOST_NUMBERS:
            return HostSettingsFunctions.host_number(ctx, setting, value)
        if setting == "rym rating sd":
            return HostSettingsFunctions.host_rating_sd(value)
        if setting in HOST_SWITCHES:
            return HostSettingsFunctions.host_switch(ctx, setting, value)

        return "Error: No such host setting. Use `reboot time`, `daily update`, `rym scraping`, `rym match`, `rym min votes`, `rym rating sd`, `metallum scraping`, `metallum data`, `metallum import`, `metallum match`, `scrobbling`, `scrobble auto update`, `cloud backup`, `genre caches`, `week start`, `youtube download`, `music info auto fetch`, `music info minutes`, `music info batch` (optionally with `lastfm`, `musicbrainz` or `spotify`), `music info days` or `music cover days`."



    async def host_metallum(ctx, action: str, path: str) -> str:
        """Metal Archives dump: 'import' (path of the zip file or the folder of its CSV files, may contain spaces) and 'match' (both take a while: in a thread)"""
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



    async def host_rym_match(ctx) -> str:
        """matches the scrobbled albums to rym.db (also done daily), holds the update pipe meanwhile"""
        if utl_sc.close_to_reboot(15):
            return "Error: Too close to the scheduled reboot. Please try again later."
        if not utl_sc.block_update(ctx.author.name):
            return f"Error: Update pipe is currently in use ({utl_sc.update_holder()}). Please try again later."
        try:
            await ctx.send("Matching the scrobbled albums to `rym.db`, this can take some minutes...")
            return f"Matching done: {utl_rym.counts_text(await asyncio.to_thread(utl_rym.match_and_save))}."
        except Exception as e:
            return f"Error while matching with the RYM database: {e}"[:1900]
        finally:
            utl_sc.unblock_update()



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
            defaults = ', '.join(f"{name} {MUSIC_INFO_DEFAULTS['music info batch ' + key]}" for name, key in [("last.fm", "lastfm"), ("MusicBrainz", "musicbrainz"), ("Spotify", "spotify")])
            return (f"Set the music info batch of every service to `{int(value)}`. Per service: `{ctx.bot.prfx}hostsetting music info batch <lastfm/musicbrainz/spotify> <number>` "
                    f"(defaults: {defaults}).")

        key, minimum, maximum = HOST_NUMBERS[setting]
        if not utl_s.represents_integer(value) or not minimum <= int(value) <= maximum:
            return f"Error: `{key}` needs a whole number from {minimum} to {maximum}."
        utl_g.set_host_setting(key, str(int(value)))
        return f"Set {key} to `{int(value)}`."



    def host_rating_sd(value: str) -> str:
        """the only host setting with a decimal number ('0.8' or '0,8')"""
        minimum, maximum = RATING_SD
        try:
            number = float(value.replace(",", "."))
        except ValueError:
            number = 0
        if not minimum <= number <= maximum:
            return f"Error: `rym rating sd` needs a number from {minimum} to {maximum}, e.g. `0.8`."
        utl_g.set_host_setting("rym rating sd", f"{number:g}")
        return f"Set rym rating sd to `{number:g}`."



    def host_switch(ctx, setting: str, value: str) -> str:
        key, short, env_name = HOST_SWITCHES[setting]
        active = utl_s.on_off_arg(value)
        if active is None:
            return "Error: 2nd arg needs to be `on` or `off`."
        utl_g.set_host_setting(key, utl_s.on_off_from_bool(active))
        if short is not None:
            ctx.bot.webinfo_import[short] = active
        if key == "metallum data": # (the genre tag index includes the MA tags or not: rebuilt)
            utl_m.artist_tags_changed()

        note = ""
        if env_name is not None and os.getenv(env_name) is not None:
            note = f"\n⚠️ The `{env_name}` entry in the `.env` file will overwrite this setting on the next start."
        return f"Set {key} to `{utl_s.on_off_from_bool(active)}`.{note}"

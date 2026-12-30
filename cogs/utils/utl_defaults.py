# DEFAULT SETTINGS
# used whenever a server has no entry for a setting (e.g. new servers or servers without moderation)
# every setting needs an entry here to be shown and changed via the settings commands



# functionalities table of serversettings.db: name -> (display name, default)
FUNCTIONALITIES = {
    "access wall":                      ("Access wall system",              False), # param_2: access wall text
    "access wall reaction roles":       ("Access wall reaction roles",      False), # marked reaction role categories also in the access wall role channel
    "automatic role":                   ("Auto-role on join",               False),
    "backlog functionality":            ("Memo/backlog functionality",      True),
    "bot display":                      ("Bot sidebar display switch",      False),
    "crown peek":                       ("Crown peek command",              False), # switched via peek on/off (music_settings permission)
    "custom responses":                 ("Custom response functionality",   False),
    "genre tag reminder":               ("Genre tag reminder",              False), # param_2: channel ids separated by ;;
    "image request report":             ("Daily image request report",      True),  # param_1: time, param_2: time zone (only on the main server)
    "inactivity filter":                ("Inactivity filter",               False), # param_1: days, param_2: start of counting (UNIX timestamp)
    "nsfw pictures":                    ("NSFW pictures",                   True),  # param_1: value of NSFW_MODES (always active)
    "pingable interests functionality": ("Pingable interests functionality", True),
    "reaction roles":                   ("Reaction role system",            False), # param_1: sorting
    "reminder functionality":           ("Custom reminder functionality",   True),
    "suppress botspam edit/delete":     ("Suppress botspam edit/delete notifications", True),
    "timeout system":                   ("Timeout system",                  False),
    "turing ban message":               ("Turing test ban message",         False), # param_1: ban message text
    "turing test":                      ("Access wall turing test",         False), # param_1: trigger reaction, param_2: message id
    "turing test ban":                  ("Turing test bans (instead of kicks)", False),
    "welcome message":                  ("Welcome message",                 False), # param_1: text without access wall, param_2: text with access wall
}

# album covers marked as NSFW: shown normally, behind a spoiler (default) or replaced by the NSFW picture (thumbnails can't be spoilered: replaced for blur too)
NSFW_MODES = {"enable": "enable", "enabled": "enable", "on": "enable", "blur": "blur", "blurred": "blur", "spoiler": "blur", "disable": "disable", "disabled": "disable", "off": "disable"}

# daily report of the open image requests: time if none is set (UTC)
IMAGE_REPORT_TIME = "12:00"

# texts used if a server has none of its own (parsed like those, see custom_text_parse)
DEFAULT_WELCOME          = "Welcome @user! emoji:yay"
DEFAULT_WELCOME_VERIFIED = "Welcome @user! emoji:yay\nYou made it emoji:excited" # after the access wall
DEFAULT_ACCESS_WALL      = "Welcome @user!\nGive us a little intro about yourself and a moderator will verify and grant you access to the rest of the server as soon as possible."

# music info auto fetch (host settings): a run every x minutes, entries (artists and albums) per service and run; the services run at the same time:
# MusicBrainz (about 1 request per second, 2-4 per entry): 30 take about 2-3 minutes, more would fill the interval and make it answer busy more often
# last.fm (1 request per entry, about 5 per second allowed): 100 take about 1-2 minutes; Spotify (2 requests per album, limit not published, long waits when exceeded): 50
MUSIC_INFO_DEFAULTS = {"music info minutes": 5, "music info batch lastfm": 100, "music info batch musicbrainz": 30, "music info batch spotify": 50}

# album recommendations (host settings): ratings an album needs, assumed standard deviation of an album's single ratings (RYM doesn't show it)
RYM_DEFAULTS = {"rym min votes": 25, "rym rating sd": 0.8}

# notifications table of serversettings.db: name -> (display name, default)
NOTIFICATIONS = {
    "assign role":              ("Assign/unassign roles",   False),
    "create/delete channel":    ("Create/delete channel",   False),
    "create/delete role":       ("Create/delete roles",     False),
    "create/delete thread":     ("Create/delete threads",   False),
    "detailed error reporting": ("Detailed error reporting", False),
    "edit message":             ("Message edits/deletions", False),
    "invite":                   ("Invite creation",         False),
    "join/leave server":        ("Join/leave server",       False),
    "join/leave voicechat":     ("Join/leave voice chat",   False),
    "mods mods mods":           ("'Mods mods mods' calls",  False),
    "scheduled event":          ("Scheduled events",        False),
    "user mute/ban/kick":       ("Penalty notifier (DM to punished users)", True),
    "user name change":         ("Name change",             False),
}

# special_channels table of serversettings.db: key -> display name
SPECIAL_CHANNELS = {
    "botspam channel":      "Notification (botspam) channel",
    "general channel":      "General (welcome) channel",
    "role channel":         "(Reaction) roles channel",
    "access wall channel":  "Access wall channel",
    "access wall role channel": "Access wall (reaction) roles channel",
    "turing channel":       "Turing test channel",
    "inactivity channel":   "Slumber/inactivity channel",
}

# special_roles table of serversettings.db: key -> display name
SPECIAL_ROLES = {
    "access wall role": "Access wall role",
    "bot display role": "Bot display role",
    "community role":   "Community role",
    "inactivity role":  "Inactivity role",
    "timeout role":     "Timeout role",
    "verified role":    "Verified role",
    "t1_moderator":     "Moderator tier 1 role",
    "t2_moderator":     "Moderator tier 2 role",
    "t3_moderator":     "Moderator tier 3 role",
    "t4_moderator":     "Moderator tier 4 role",
}



# permissions table of botsettings.db (same as written by the v3->v4 transfer), used for entries missing in the table
# perm -> (user, mod_t4, mod_t3, mod_t2, mod_t1)
DEFAULT_PERMISSIONS = {
    "ban":             (False, False, False, True,  True),
    "kick":            (False, False, True,  True,  True),
    "mute":            (False, True,  True,  True,  True),
    "ban_immunity":    (False, True,  True,  True,  True),
    "kick_immunity":   (False, True,  True,  True,  True),
    "mute_immunity":   (False, True,  True,  True,  True),
    "server_settings": (False, False, False, False, True),
    "music_settings":  (False, True,  True,  True,  True),
    "purge":           (False, True,  True,  True,  True),
    "verify":          (False, True,  True,  True,  True),
    "userinfo":        (False, True,  True,  True,  True),
    "booststatus":     (False, True,  True,  True,  True),
    "manage_roles":    (False, False, False, False, True),
}



# indexes of earlier versions of fm.db, dropped at start-up (replaced by one in FM_INDEXES)
FM_OLD_INDEXES = ["scrobbles_user_artist"]

# indexes of fm.db: created at start-up, left out of cloud backups (smaller upload) and rebuilt after a cloud download
FM_INDEXES = [
    '''CREATE INDEX IF NOT EXISTS scrobbles_user_artist_time ON scrobbles (lfm_name, artist_key, utc_time, album_key, track_key)''', # (the time before album/track: graphs and timeframes of an artist or genre without reading rows)
    '''CREATE INDEX IF NOT EXISTS scrobbles_artist      ON scrobbles (artist_key, lfm_name)''',
    '''CREATE INDEX IF NOT EXISTS scrobbles_user_time   ON scrobbles (lfm_name, utc_time)''', # latest scrobble, timeframes, chronological lists
    # album/track given without artist (who knows, plays, spellings, 'Did you mean' suggestions): without, every lookup reads all scrobbles of the users
    '''CREATE INDEX IF NOT EXISTS scrobbles_album       ON scrobbles (album_key)''',
    '''CREATE INDEX IF NOT EXISTS scrobbles_track       ON scrobbles (track_key)''',
    # artist and album info by key (e.g. the covers of np, whoknows and the charts): without, every lookup and save reads the whole table
    '''CREATE INDEX IF NOT EXISTS info_artists_key      ON info_artists (artist_key)''',
    '''CREATE INDEX IF NOT EXISTS info_releases_key     ON info_releases (artist_key, album_key)''',
    '''CREATE INDEX IF NOT EXISTS info_tracks_key       ON info_tracks (artist_key, album_key, track_key)''', # (track lengths: saves per track, listening time per artist)
    '''CREATE INDEX IF NOT EXISTS custom_images_key     ON custom_images (artist_key, album_key)''',
]



# host setting "youtube download" (0host.db): mode -> description, the first one is the default
YOUTUBE_DOWNLOAD_MODES = {
    "off":         "nobody can download",
    "on":          "everyone can download, on every server and in DMs",
    "dm_only":     "only in DMs to the bot",
    "server_only": "only on the main server",
    "mod_only":    "only moderators on moderated servers",
    "mod_or_dm":   "moderators on moderated servers, and everyone in DMs to the bot",
}



# cooldowns of 3rd party services (cooldown_settings in botsettings.db): rows for missing services are created at start-up, then editable there
# service -> (user cooldown in seconds, 'soft' (wait) or 'hard' (refuse), bot-wide timeframe in seconds, max. requests in that timeframe)
COOLDOWN_DEFAULTS = {
    "applemusic":     (1,  "soft", 20,  10),
    "bar_chart_race": (1,  "soft", 20,  10),
    "googlesearch":   (3,  "hard", 30,  5),
    "gpt":            (1,  "soft", 20,  10),
    "imagerequest":   (10, "hard", 60,  10), # requestimage: every request opens a link
    "lastfm":         (1,  "soft", 20,  10),
    "metallum":       (1,  "soft", 20,  10),
    "musicbrainz":    (1,  "soft", 20,  10),
    "openweathermap": (1,  "soft", 20,  10),
    "rym":            (20, "hard", 150, 5),
    "spotify":        (1,  "soft", 20,  10),
    "userupdate":     (1,  "soft", 1,   10), # scrobble update pages
    "wikipedia":      (1,  "soft", 20,  10),
    "wolframalpha":   (1,  "soft", 20,  10),
}



# emoji names used by the bot -> fallback (emoji table in botsettings.db: rows for missing names are created at start-up,
# the value can be set to e.g. a custom emoji via the emoji setting, the fallback is used while no value is set)
# the names are those of the v3->v4 transfer (e.g. v3 'hold_head' is 'ohno', 'no_stonks' is 'stonks_down', variants like 'hmm2' are 'hmm')
EMOJI_DEFAULTS = {
    "arrow_backward": "◀️", "arrow_backward_double": "⏪", "arrow_circle": "🔄", "arrow_forward": "▶️", "arrow_forward_double": "⏩", "attention": "⚠️", "awoken": "🌞",
    "aww": "☺️", "ban": "🔨", "bongo": "🪘", "bot": "🤖", "bouncy": "⛹️", "bye": "👋", "celebrate": "🥳",
    "change_down": "🔻", "change_new": "🆕", "change_none": "🔹", "change_up": "🔺", "cheer": "😃", "computer": "💻", "cover_eyes": "🙈", "cozy": "😌",
    "crown": "👑", "cry": "😭", "dance": "🕺", "derpy": "🤪", "derpy_playful": "🤪", "disappointed": "😞", "excited": "😁",
    "giggle": "😆", "grin": "🙃", "gun": "🔫", "hello": "👋", "hmm": "🤔", "inactive": "😪", "load": "⏳",
    "login": "🔆", "lurk": "👀", "metal": "🤘", "morning": "🌞", "mute": "🙊", "nice": "😀", "no": "🙅",
    "note": "📝", "nsfw": "🔞", "ohh": "😮", "ohno": "🙉", "pain": "💀", "panic": "😱", "pensive": "😔",
    "pleading": "🥺", "pout": "🙎", "powerful": "💪", "pray": "🙏", "sad": "😢", "sfw": "🚸", "shaking": "🫨",
    "shrug": "🤷", "shy": "🙈", "sleep": "😴", "smug": "👀", "sob": "😭", "star_empty": "☆", "star_full": "★", "star_half": "⯪", "stonks": "📈", "stonks_down": "📉",
    "surprised": "😮", "think": "🤔", "think_hmm": "🤔", "think_sceptic": "🤔", "think_smug": "🤔", "thumb_up": "👍", "thumbs_up": "👍",
    "umm": "😐", "unleashed": "🦖", "unleashed_mild": "🦕", "upset": "😾", "welp": "🙈", "yay": "😄", "yes": "🙆",
}



# LibreTranslate mirrors without API key (fallback of the translate command), the mirrors table is adjusted to this list at start-up
# more: https://docs.libretranslate.com/community/mirrors and https://github.com/shadersmods/libretranslate-remote-database (checked daily)
LIBRE_TRANSLATE_MIRRORS = ["translate.adminforge.de", "translate.envs.net", "opentranslate.devol.it"]



# headers of a regular browser, for web pages that refuse bot requests (scraping, image downloads)
BROWSER_HEADERS = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36", "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8", "Accept-Language": "en-US;q=0.8,en;q=0.7"}
IMAGE_HEADERS   = dict(BROWSER_HEADERS, Accept="image/webp,image/*,*/*;q=0.8") # (for images: with text/html imgur sends its web page instead, avif can't be drawn into charts)

# sites whose images users can request (requestimage) -> their hosts, a host with a dot at the start: all its subdomains
# links to other sites would show their owners the IP address of the bot
IMAGE_HOSTS = {
    "imgur":             ["i.imgur.com"],
    "freeimage.host":    ["iili.io"],
    "last.fm":           ["lastfm.freetls.fastly.net", "lastfm-img.freetls.fastly.net"],
    "Spotify":           ["i.scdn.co"],
    "Apple Music":       [".mzstatic.com"],
    "Bandcamp":          [".bcbits.com"],
    "RateYourMusic":     ["e.snmc.io", "cdn.sonemic.net"],
    "Metal Archives":    ["www.metal-archives.com"],
    "Discogs":           ["i.discogs.com"],
    "Wikimedia":         ["upload.wikimedia.org"],
    "Cover Art Archive": ["coverartarchive.org", "archive.org", ".archive.org"], # (redirects to archive.org)
}

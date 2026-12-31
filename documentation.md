...documentation is under construction…

(All commands below are written with the hyphen as prefix. Use `-help` within discord for a list of all commands and `-help <command>` for details on a command.)

(Commands with bigger consequences, e.g. kicking everyone behind the access wall or replacing databases, ask for confirmation first: click ✅ under the question or answer `yes` within 30 seconds, ❌ or any other answer cancels. With several instances one click or `yes` confirms for all of them.)



## Servers, moderators and permissions

### Main server and moderated servers

The server you put as `guild_id` into the `.env` file is your main server. The bot sends its notifications there, and the administrative commands (switching instances, backups etc) only work there. The main server is always moderated.

A bot master can enable moderation on any other server the bot is on by using `-moderation on` on that server (and disable it again with `-moderation off`). Moderated servers get all moderation features (access wall, turing test, timeouts, notifications, reaction roles, inactivity filter etc). On all other servers the bot only provides its QoL features.

### Multiple instances

If you host the bot on several devices, only one instance is active at a time; the others only respond to administrative commands. `-switch <n>` makes instance n the active one: the previously active instance posts a backup of its databases, the others load it (`-sync` does the same manually), and the new active instance posts an "`ACTIVE INSTANCE`" message in the thread "instance activity" of the bot channel (the bot creates the thread itself; if the bot channel is a thread, the messages go there directly).

The newest of these messages decides which instance is active: if an instance lost its connection while you switched to another one, it sets itself inactive as soon as it's back online (or restarted). Its changes from the time between its last backup and the connection loss are not taken over by the new instance. If you want to look at them, its databases are still on that device (and `-makebackup` there posts them).

The bot needs the permission to create threads in the bot channel. Don't delete the thread or its messages (if it's deleted, a new one is created with the next switch).

Each instance takes its number from `bot_instance` in its `.env` file: that's the number for `-switch`, `-hostsetting` and what `-status` shows. Give every instance a different number (two instances with the same number would both become active with `-switch`), an instance without a valid number can't be switched on. You can change the number later, the instance uses the new one after a restart. If an instance gets a new bot account (new token), it replaces the old account under its number on the next start.

### Backups and broken databases

On every restart via `start_discordbot.sh` and with `-makebackup` the bot posts a zip of its databases (without the scrobble data, see the LastFM section for its cloud backup) in the bot channel. A damaged database is left out of the zip and named in the message. `-troubleshoot` checks all databases and replaces damaged ones with the newest intact version from the backups of the (last) active instance. What it can't fix that way you can replace by attaching a backup zip to `-loadbackup`, or for the scrobble data with `-loadcloud force`.

### Host and bot masters

The host is the person whose discord user ID is set as `host_user_id` in the `.env` file. The host is always a bot master and can additionally change the host settings via `-hostsetting`. Host settings belong to each instance: put the instance number first to change a specific one (`-hostsetting 2 reboot time 4:30`), `0` for all instances you host, or no number for the active instance. If the instances have different hosts, each one can only change the settings of their own instances.

- `reboot time` and `daily update` time
- `rym scraping` and `metallum scraping` on/off (the `-rym` and `-metal` commands)
- `rym match`: if there is a RateYourMusic database `databases/music/rym.db` (filled by a separate scraper, the bot only reads it), matches the scrobbled albums to its releases by artist and album name and copies their genres, descriptors, rating, release type, date, cover and track lengths into the scrobble database; artists are matched through their albums and get their RYM genres and country. This runs daily, `rym match` runs it now. Every run starts from scratch with the current aliases, so new releases and changed aliases sort themselves out. Left out are albums with several releases of the same name, or whose only release has far fewer ratings than already saved. Scrobble updates have to wait until the matching is done. `rym.db` isn't backed up
- `rym min votes` and `rym rating sd`: for the album recommendations of `-rec` from `rym.db`, the number of ratings an album needs (default: 25) and the assumed standard deviation of its single ratings (default: 0.8, the higher, the lower albums with few ratings are ranked)
- `metallum import <path>`: imports a Metal Archives CSV dump (its zip file, or the folder with `metal_bands.csv` and `all_bands_discography.csv`, on the bot's machine) into `databases/music/metallum.db` and matches the scrobbled artists: by the Metal Archives link of their MusicBrainz page, else by name if they already have a metal tag from another source (several bands of that name: the one from the artist's country), or by one of their artist aliases. Matched artists get the Metal Archives genres as fifth tag source (`ma` in `src:`, `metallum_tags` in `-tagsettings`, `get: ma` in now playing), their albums the Metal Archives release type and year. The matching runs again daily, `metallum match` runs it now. Takes one to two minutes; `metallum.db` isn't backed up (import it again), the matches and tags are in `fm.db`
- `metallum data` on/off (whether the saved Metal Archives data is used, default: on): the tags, the band photos as artist images (for artists without another one), and `-ma` from saved data. `-ma` saves every band page it scrapes (with the complete line-up and similar artists), shows saved pages for `music info days` without asking the site again, and falls back to saved data (also the dump's bands) when the site blocks or with `metallum scraping` off
- `scrobbling` on/off (all commands working with the scrobble database, like `-u`, `-wk`; `-chart` and `-top` then only work with timeframes the last.fm API offers: week, month, quarter, half year, year, all time)
- `scrobble auto update` on/off (hourly update of the scrobbles of all users)
- `cloud backup` on/off (upload of the scrobble data to dropbox, off by default, see the LastFM section)
- `genre caches` on/off (faster genre and plays commands for large scrobble databases, off by default, see the LastFM section)
- `known image hosts` on/off (off by default): whether `-setimage` and `-imageimport` only accept images from the sites users can request images from (see the LastFM section). Whoever runs the site behind an image link sees the IP address of the bot, so of your home if it runs there
- `week start` with a weekday and optionally a time zone, e.g. `-hostsetting week start friday Europe/Berlin`: the weeks of `-noodles` then run from Friday 00:00 to Thursday 23:59:59 Berlin time, the way the music charts count weeks, and the weekly bars of the plays graphs (`-ap`, `-gp` etc.) start on Friday, in UTC like their days and months (default: `monday UTC`)
- `youtube download`: `off`, `on`, `dm_only`, `server_only` (main server), `mod_only` or `mod_or_dm`
- `music info auto fetch` on/off (background lookup of artist and album tags, genres, areas, dates, images and covers, off by default, see the LastFM section), with `music info minutes`, `music info batch`, `music info days` and `music cover days`

The scraping and scrobbling switches can also be set in the `.env` file, which overwrites the setting on every start:

> import_rym = on

> import_metallum = on

> import_scrobbles = on

Bot masters can change the bot-wide settings (`-set permission`, `-set emoji`, `-set activity`), enable moderation on servers and use the administrative commands on the main server. The host adds or removes bot masters with `-botmaster add @user` and `-botmaster remove @user`, `-botmaster` shows all of them. Bot masters count for all instances (the others take changes over with the next sync or switch). The host of an instance is always a bot master: removing them only lasts until their instance restarts.

### Moderator tiers

On each moderated server you can assign up to 4 moderator roles via `-set modrole <tier> <role>`, tier 1 being the highest. Members with the "Manage Server" permission always count as tier 1. What each tier is allowed to do is set bot-wide via `-set permission <permission> <who> <on/off>` (only bot masters), and `-settings permissions` shows the current state. Defaults:

| permission | allowed for |
|---|---|
| `server_settings` (server settings, `-setup`) | tier 1 |
| `manage_roles` | tier 1 |
| `ban` | tier 1, 2 |
| `kick` | tier 1, 2, 3 |
| `mute`, `purge`, `verify`, `userinfo`, `booststatus` | all tiers |
| `music_settings` (crowns, crown peek switch, custom images and image requests etc) | all tiers |
| `ban_immunity`, `kick_immunity`, `mute_immunity` | all tiers |

### Per-server switches

Most features of moderated servers can be turned on or off per server via `-set` (e.g. `-set welcome on`), `-set` without argument lists all settings and `-settings features` shows which features are currently on. A few features have their own switch command, e.g. `-peek on`/`-peek off` for the crown peek command (needs `music_settings` permission). Servers without moderation always use the default settings.



## Features that need API keys

Some features use external APIs and won't work or only partly if you don't create an account and put the api key you receive into the environment file. Don't worry, all APIs that are used here are free services (except for GPT).


### Algebraic Computation

To let users be able to use the `-calc` command and receive computation results you need to connect the bot to WolframAlpha. For that create an account on WolframAlpha and then get on https://developer.wolframalpha.com/access an App ID. Add that to your `.env` file as follows:

> wolframalpha_id = `app ID`

Note that the API has a monthly limit of 2000 queries.


### Currency Exchange Rate Conversion

With the `-con` command you can not only convert metres to miles or fahrenheit to celsius, but also different currencies using daily updated exchange rates. If you only stick to the few most prominent currencies in the world such as the US Dollar, Euro or Yen, then the implemented web scraper will probably suffice, but if you want to be able to convert all kinds of currencies you can get an api key for the ExchangeRate-API here: https://www.exchangerate-api.com/
Make sure to add the key to your `.env` file as follows:

> exchangerate_key = `api key`


### Google Image Search

If you want to be able to search out image results via the google API with `-img`, you can head over to https://developers.google.com/custom-search/v1/overview and get an API key for that. Then continue to https://programmablesearchengine.google.com/u/1/controlpanel/all , create a search engine, enable "image search", "search the entire web" and perhaps also "safe search", and get the ID. Then add key and ID to your `.env` file as follows

> google_search_key = `api key`

> google_search_engine_id = `search engine ID`

Keep in mind that there is a daily limit of 100 queries.


### GPT

This is essentially a pay-walled feature for those who have an OpenAI account with API credits. (Sometimes OpenAI also gives out promotional free plans, but generally their services for applications are pay-locked.) Now, if you have such a plan, you can go to https://platform.openai.com/api-keys and create a `secret key` and add it to your `.env` file like

> openai_secret_key = `secret key`

The `openai` package is included in `requirements.txt`. Older versions of the `googletrans` package (used for `-tr`) required an old version of the httpx package that conflicts with openai. Since googletrans 4.0.2 this isn't a problem anymore, so make sure you have a recent version installed (`pip install --upgrade googletrans`) if you want to use both `-tr` and `-gpt`.


### LastFM

To fetch information from people's last.fm via `-fm` or `-fmx` you don't necessarily need the API, because the bot has an integrated web scraper, that may be a bit slower but is still able to fetch information. To fully use its potential (also in terms of fetching tags), use `-fakenowplaying` or all kinds of stats commands regarding users' scrobble data like `-whoknows`, you may want to create a last.fm API account here:

https://www.last.fm/api/account/create

You probably have to create a regular last.fm account first if you don't have one, and then create an API account within it. There you should receive an API key and a secret, as well as select a name for your application. Put these 4 things into the `.env` file as follows:

> lfm_app_name = `app name`

> lfm_api_key = `api key`

> lfm_shared_secret = `shared secret`

> lfm_registered_to = `your last.fm account name`

Per default the scrobbling commands in this bot are disabled. You can enable them via `-hostsetting scrobbling on` (or `import_scrobbles = on` in the `.env` file). Users then set their account via `-setfm <username>` and import their scrobbles via `-u`. If you want the bot to update everyone's scrobbles every hour, also use `-hostsetting scrobble auto update on`. When someone changes their account with `-setfm`, the bot asks whether to move the scrobbles of the old name to the new one, with the old name's crowns (for a renamed last.fm account: nothing to import again; only if the new name has no scrobbles in the database yet). Otherwise they stay in the database and are used again if someone sets that name. Mods can list these scrobbles without account with `-orphanedscrobbles` and remove them with `-removefm <name>`, which makes the cloud backup smaller and frees their space inside `fm.db` for new scrobbles (the file itself keeps its size). A transfer from version 3 can bring many of them.

With `-hostsetting music info auto fetch on` the bot looks up info of the scrobbled artists (tags from last.fm, genres and areas from MusicBrainz, of bands also their members, links and studio albums for `-membertimeline`, genres and images from Spotify if its keys are set) and albums (covers and tags from last.fm, genres and release dates from MusicBrainz, covers and release types from Spotify) in the background. By default every 5 minutes 100 entries with last.fm, 30 with MusicBrainz (about one request per second allowed, its runs take the longest) and 50 with Spotify (`-hostsetting music info batch lastfm <number>`, likewise `musicbrainz` and `spotify`, without a service for all three; `-hostsetting music info minutes <number>`), divided between artists and albums by how many of each are due. The services run at the same time, each with its own queue: entries the service never looked up come first (its gaps before refreshing old entries), among them the ones the fewest other services looked up, then the least recently looked up ones, the most scrobbled first. So within a run the services mostly look up different entries and more artists and albums get info from at least one source. Each service is only asked again after 180 days (`-hostsetting music info days <number>`), also if it found nothing; a request that failed (no connection, error answer) doesn't count, the entry stays due. When MusicBrainz answers that it's busy, a request is tried up to 5 times; after 3 lookups in a row that stayed busy, MusicBrainz is left out for 30 minutes (last.fm for an hour if it doesn't respond). The log line of each run counts the errors per service, e.g. `(31 errors: lastfm 11, musicbrainz 20)`. A found album cover is used for 365 days (`-hostsetting music cover days <number>`) before commands look it up again, as album covers rarely change. Without a recent enough last.fm or Spotify cover, a saved RateYourMusic cover (from the transferred v3 data or `rym.db`, RYM's "no cover" and blocked-art images left out) is used instead of a new lookup. `-tagstats` (mods with `music_settings` permission on the main server, and bot masters) shows how many artists, albums and tracks are in the scrobbles and the info tables, and how many of them have tags, images (artists), covers (albums) and lengths (tracks) from last.fm, MusicBrainz, RateYourMusic, Spotify or a custom image.

Mods can set custom images for artists and albums with `-setimage`. All other users can request images with `-requestimage`, the mods of the main server (`music_settings` permission) decide about them with `-imagequeue`. Until then only the user who requested an image sees it, in their own image charts (also `-blchart`), so the bot can post images there that no mod has seen yet. Denying the request ends that, and users can be blocked from requesting images with `-imagequeue block`. Requests are only possible from well-known image hosts (`IMAGE_HOSTS` in `cogs/utils/utl_defaults.py`), so no one can lead the bot to their own server. Once a day the bot reports the number of open requests in the notification channel of the main server, by default at 12:00 UTC (`-set imagereport <time>`). As the bot opens images from the internet, keep Pillow and the system up to date (`pip install --upgrade Pillow`, `sudo apt upgrade`).

With `-hostsetting genre caches on` the bot keeps two caches for the genre and plays commands (`-gp`, `-sgp`, `-ap`, `-sap`), which helps with large scrobble databases or a slow disk (e.g. a Raspberry Pi): a table of the plays per user, artist and month inside `fm.db` (totals and month or year graphs then don't read single scrobbles) and an index of the artists' genre tags in memory (a genre's artists are found without going through all artist info). Both are built a minute after start (or a minute after switching the setting on), the table can take a few minutes for millions of scrobbles (the genre index is built right after it). The table is kept exact with every scrobble change, which makes scrobble imports and removals slower (up to about 80% more time, roughly 0.5 ms per scrobble on a slow disk) (while the table is built, imports only ever wait a moment: it is counted in small steps, and if the database is busy the build continues a minute later); it takes roughly 40 MB per 10 million scrobbles and is left out of the cloud backup (each instance builds its own). The genre index is rebuilt within a minute when the bot saves changed tags, artists are added, a backup or the cloud backup is loaded, or tag bans or genre aliases change, and every 6 hours anyway (e.g. for tags edited directly in the database). While a cache is being built, the commands work as without it. `-hostsetting genre caches off` removes both (the space of the table inside `fm.db` is reused for new data).

The genre commands (`-noodles`, `-servernoodles`, `-genrewheel`, `-servergenrewheel`, `-g`, `-gp`, `-sgp`, `-t --genres`, `-year`) use the genres saved this way, so they get better the more the background lookup has done: `-noodles` shows how many of the scrobbles had genre data. They merge the genres of RateYourMusic (mostly of releases, which count in the noodles and genre wheels; of artists only from `rym.db`), MusicBrainz, Spotify (artists only: Spotify has no release genres) and last.fm (trusted in this order) and compare spellings by letters and digits only. Tags banned with `-tagban` don't count, nor do tags of only digits (e.g. `2023`) or of 2 letters or less (`r&b` counts: it is compared as `randb`); the last.fm tag of an artist's own name is left out (also spelled without accents or with `and` for `&`). Mods can make other spellings count as a genre with `-genrealias add <spelling> > <genre>` (e.g. `-genrealias add trve kvlt > black metal`), besides the built-in aliases like `prog rock` > `progressive rock` (an admin alias of one built-in spelling, e.g. `rnb`, only moves that spelling). Searched genres need at least 3 letters or digits. Aliases count both ways and also within tags (`-g drum and bass` finds `liquid dnb`, `-g prog rock` finds `symphonic progressive rock`), and short aliases like `ost` or `dnb` (or a short genre an alias means, like `pop` for `música popular`) only match whole words of a tag (so `ost` doesn't find post-rock). A year as timeframe (`-g metal 2023`, `-gp metal 2023`) goes from 2001 to the current year. The genre wheels can weigh by listening time (`minutes`: the track lengths saved in `info_tracks`, tracks without a known length count 3 minutes) and sum genres into parent genres (`parents`: a rough grouping by keywords in `utl_genres.PARENT_GENRES`, e.g. death metal and black metal count as metal, synthpop as pop; genres without such a keyword, like `experimental`, stay themselves).

Optional Cloud backup:

Every time the bot is restarted via `start_discordbot.sh` (and when you use `-makebackup`), it sends a zip with all databases to your bot notification channel. The scrobble data can get comparably large, often too large for discord, so it is excluded from these backups. In case you want to create regular backups of it as well go to https://www.dropbox.com/developers/apps and create a dropbox account as well as an application. Get `client id` and `client secret` and follow these instructions https://www.dropboxforum.com/t5/Dropbox-API-Support-Feedback/Get-refresh-token-from-access-token/td-p/596739 to get a `refresh token`. Then save these in the `.env`-file as follows:

> dropbox_key = `client id`

> dropbox_secret = `client secret`

> dropbox_refresh_token = `refresh token`

and install the python module (also included in `requirements.txt`)

> pip install dropbox

The upload is turned off by default, even if module and keys are provided. Turn it on with `-hostsetting cloud backup on` (separately for each instance), or use `-savecloud` for a single upload (this works regardless of the host setting). The scrobble database `fm.db` is then uploaded into the folder `scrobble_backup` of your dropbox app, together with a `time.txt` containing the time of the newest scrobble. To fit into the 2GB of a free dropbox account, the upload is gzip compressed and without the database indexes (they are rebuilt after a download), which makes it a fraction of the size. All instances share this one cloud backup: only the active instance uploads automatically, and only if its scrobble data changed since the last upload (also changes like aliases or custom images count, not only new scrobbles). `-savecloud force` overwrites the cloud backup anyway.

Keep in mind that the upload needs free disk space for a temporary copy of `fm.db` (plus the compressed file). The download needs about two to three times the size of `fm.db`: room for the unpacked copy, and while it is loaded into the local `fm.db` about the same again (twice that for an almost empty local one). `-loadcloud` checks this before loading and replaces nothing if there isn't enough space. The restart only happens after the upload is done (the bot keeps running in the meantime).

If `cloud backup` is on for the instance you switch to with `-switch`, it loads the scrobble data from the cloud in the background after becoming active, if it is newer than its own (it first waits until the previously active instance finished its upload, scrobble updates are blocked until then). To get the scrobble data from the cloud manually use `-loadcloud`: it replaces the local scrobble database with the cloud backup, if it is newer than the local data (add `force` to load it anyway). Rebuilding the indexes after the download can take a few minutes. The other databases can be restored by attaching a backup zip from the bot channel to `-loadbackup`.


### MusicBrainz

It can be nice to have the bot fetch genre tags from the MusicBrainz database, if it doesn't find tags on last.fm etc. The band member timelines (`-membertimeline`) also look the band up there (and take the members from there if the band's Wikipedia article has no timeline). You do not need an API key for that, in fact the feature probably already works without anything. However the devs over at MusicBrainz ask users to provide a contact e-mail address when using their services. For this reason it is probably nice if you'd provide a contact e-mail as follows in your environment file:

> contact_email = `e-mail address`

The bot will then automatically include it in the header of an api inquiry.


### Spotify

To get use of Spotify's Rich Presence and display what you are currently listening to with `-np` (or `-sp`) you don't need an API key. However, if you also want the bot to display genre tags and the monthly listener count via `-npx` (or `-spx`), as well as artist images in `-top` charts, you need an account at Spotify for Developers.

Visit https://developer.spotify.com/documentation/web-api/tutorials/getting-started and create an app and request an access token. You should get a client ID and client secret. Add these 2 keys to your `.env` file as follows:

> Spotify_ClientID = `client ID`

> Spotify_ClientSecret = `client secret`


### Weather

With `-weather` people can query the OpenWeatherMap API to get weather and temperature data of a given location. To enable this feature you need to head over to https://openweathermap.org/price#weather and select the free plan. The API key you receive then needs to be added to the environment file as follows:

> openweathermap_key = `api key`


### Wikipedia

The `-wiki` command and the band member timelines (`-membertimeline`, which redraw the timeline of a band's article) work without any key. Wikipedia also asks for a contact address in the requests: the member timelines send the `contact_email` from the MusicBrainz section above. If many people use it, you can get higher rate limits by creating an account on https://api.wikimedia.org/wiki/Getting_started_with_Wikimedia_APIs and getting an API key there. You will get an ID a Secret and a Token. You only need to add the token to your `.env`-file by writing:

> wikipedia_token = `Token`

---

## Niche features

Some features are optional, because we thought they are a bit more niche and require python modules you may not necessarily want to install. If the respective module is missing, only that feature is turned off (see `requirements.txt` for which module is needed for what):

- image charts (`-chart`, `-top`, `-sac`, `-uac`, `-blchart`), the genre noodles (`-noodles`, `-servernoodles`) and genre wheels (`-genrewheel`, `-servergenrewheel`), band member timelines (`-membertimeline`) and the plays graphs of `-ap`, `-abp`, `-atp`, `-gp` and their server versions `-sap` (also `-sapa`, bars split by album), `-sabp`, `-satp`, `-sgp` need `Pillow` (without it these plays commands send their text only; their graphs have bars per hour (up to 1 day), day (up to 24 days), week (up to 24 weeks), month (up to 24 months) or year (longer), for all time counted from the first scrobble)
- race charts (`-racechart`) need `pandas` and `bar_chart_race`, as well as ffmpeg on your system (`sudo apt install ffmpeg`); `-racechartexport` only needs `pandas`
- youtube downloads (`-ytdl`, `-ytmp3`) need `yt-dlp`, and ffmpeg for the conversion to mp3. They are turned off by default, the host can enable them via `-hostsetting youtube download <mode>`.
- metal archives and rateyourmusic info (`-metal`, `-rym`) need `beautifulsoup4` and need to be enabled via `-hostsetting metallum scraping on` / `-hostsetting rym scraping on`

---

# Customization

If you want to add your own commands copy the file `sandbox.py` in folder `other/templates` into the `cogs` folder and make your changes in there! This file will be git-ignored and not be synced when git pulling new versions of MDM bot. If there is no `cogs/sandbox.py` the bot just starts without it (you can also disable it with `sandbox = false` in the `.env`-file).

It's not recommended, but you can disable entire cogs if you need to for whatever reason. To do so copy this

> instance_management 		= true

> servermoderation 		= true

> settings 			= true

> eventresponse 		= true

> timeloops 			= true

> general_utility 		= true

> general_help 			= true

> shenanigans 			= true

> music_exchanges 		= true

> music_fm 			= true

> music_info 			= true

> scrobble_utility 		= true

> scrobble_visualization 	= true

> roles 			= true

> reactionroles 		= true

> memo 				= true

> pingterest 			= true

> youtube_download 		= true

into your `.env`-file and set the ones you want to disable to `false`. The ones set to `true` or not mentioned here at all will be loaded as usual. Note that `scrobble_visualization` also contains the plays commands with graphs (`-ap`, `-abp`, `-atp`, `-gp` and their server versions `-sap`, `-sapa`, `-sabp`, `-satp`, `-sgp`).

### Console output

The console shows every command and event the bot handles (with time, user and server), the scrobble updates, and errors in commands, in the background tasks (time loops), during start-up and in the reboot messenger, with their details (tracebacks). For troubleshooting add

> debug = on

to your `.env`-file: then the console additionally shows the start-up steps, smaller errors the bot works around (e.g. a website that didn't answer, a message it wasn't allowed to send) and other debugging information (this is also read by the reboot messenger, so restart via `start_discordbot.sh` to apply it everywhere).

**Log files:** when the bot is started by the cronjob, its console output isn't shown anywhere. To check it later (e.g. for errors), switch on log files in the `.env`-file (they are off by default):

> log_period = month
>
> log_keep_days = 365

Then `start_discordbot.sh` writes the console output of the bot and of the reboot messenger into text files in the folder `logs` instead of the console, including the output of discord.py itself (connection problems, errors in events). Every restart adds a line `===== <time> bot start =====`. `log_period` is `month` (or `on`, `logs/2026-12.txt`), `day` (`logs/2026-12-17.txt`) or a number of days (`7` gives Monday to Sunday weeks, `logs/2026-12-14_to_2026-12-20.txt`; periods are counted from a fixed date, so restarts don't move them); without it, with `off` or any other value there are no log files. The script picks the file when it starts the bot, so with the daily restart a new period begins at the restart time (e.g. 5:06), not at midnight. Log files are kept forever, unless you set `log_keep_days`: then the script deletes log files that weren't written to for longer than that many days at each start (also after switching the log files off again). To watch the output live, use e.g. `tail -f logs/2026-12.txt`. Started directly with `python3 mdmbot.py` the bot always writes to the console and no log file. The log files contain user names and IDs and server and channel names, but no message contents.

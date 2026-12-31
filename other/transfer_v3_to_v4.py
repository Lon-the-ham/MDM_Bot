import os
import sqlite3
import sys
import datetime
import zipfile
from   pathlib import Path
#import shutil

# letters with diacritics as plain letters: the bot's own rules (cogs/utils/utl_trans.py, one folder up), so the keys are the ones the bot makes
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")))
from cogs.utils.utl_trans import TransformationUtils as _utl_t

backup   = True
wipe     = True
transfer = True

YEAR9999 = 253402210800 # v3 marked manually set images with this update time

###### getting old databases ######
def connect_v3(db_name):
    """opens v3 database read-only: never modifies old_v3_databases and fails if the file is missing"""
    path = os.path.join("old_v3_databases", db_name)
    if not os.path.isfile(path):
        raise FileNotFoundError(f"v3 database {path} not found. Copy all v3 databases into the old_v3_databases folder first.")
    return sqlite3.connect(f"file:{path}?mode=ro", uri=True)

if transfer:
    conAc = connect_v3('activity.db')
    curAc = conAc.cursor()
    conAf = connect_v3('aftermostchange.db')
    curAf = conAf.cursor()
    conB = connect_v3('botsettings.db')
    curB = conB.cursor()
    conC = connect_v3('cooldowns.db')
    curC = conC.cursor()
    conE = connect_v3('exchangerate.db')
    curE = conE.cursor()
    conM = connect_v3('memobacklog.db')
    curM = conM.cursor()
    conN = connect_v3('npsettings.db')
    curN = conN.cursor()
    conP = connect_v3('pingterest.db')
    curP = conP.cursor()
    conRa = connect_v3('robotactivity.db')
    curRa = conRa.cursor()
    conRo = connect_v3('roles.db')
    curRo = conRo.cursor()
    conSd = connect_v3('scrobbledata.db')
    curSd = conSd.cursor()
    conSm = connect_v3('scrobblemeta.db')
    curSm = conSm.cursor()
    conSs = connect_v3('scrobblestats.db')
    curSs = conSs.cursor()
    conSz = connect_v3('shenanigans.db')
    curSz = conSz.cursor()
    conTt = connect_v3('timetables.db')
    curTt = conTt.cursor()
    conUa = connect_v3('useractivity.db')
    curUa = conUa.cursor()
    conUd = connect_v3('userdata.db')
    curUd = conUd.cursor()

###### making backup ######

if backup:
    print("----BACKUP----\n(this can take a while depending on existing databases)")
    date = datetime.datetime.today().strftime('%Y-%m-%d_%H-%M-%S')
    src  = "../databases"
    dst  = f"backup/databases_backup_{date}"
    zf = zipfile.ZipFile("%s.zip" % (dst), "w", zipfile.ZIP_DEFLATED)
    abs_src = os.path.abspath(src)
    for dirname, subdirs, files in os.walk(src):
        for filename in files:
            print(f"Backing up {filename}")
            absname = os.path.abspath(os.path.join(dirname, filename))
            arcname = absname[len(abs_src) + 1:]
            zf.write(absname, arcname)
    zf.close()
    print("----      ----")

if wipe:
    print("----WIPE----")
    def findNremove(path,pattern,maxdepth=2):
        cpath=path.count(os.sep)
        for r,d,f in os.walk(path):
            if r.count(os.sep) - cpath < maxdepth:
                for files in f:
                    if files.endswith(pattern):
                        try:
                            print("Removing %s" % (os.path.join(r,files)))
                            os.remove(os.path.join(r,files))
                        except Exception as e:
                            print(e)
                        else:
                            print("%s removed" % (os.path.join(r,files)))

    path=os.path.join("../databases")
    findNremove(path,(".db", ".db-wal", ".db-shm")) # (with the WAL files of fm.db: an old -wal file would be applied to the new fm.db)
    print("----    ----")

###### write new databases ######

if transfer:
    print("----TRANSFER----")
    # Print iterations progress
    def printProgressBar (iteration, total, prefix = '', suffix = '', decimals = 1, length = 100, fill = '█', printEnd = "\r"):
        """
        Call in a loop to create terminal progress bar
        @params:
            iteration   - Required  : current iteration (Int)
            total       - Required  : total iterations (Int)
            prefix      - Optional  : prefix string (Str)
            suffix      - Optional  : suffix string (Str)
            decimals    - Optional  : positive number of decimals in percent complete (Int)
            length      - Optional  : character length of bar (Int)
            fill        - Optional  : bar fill character (Str)
            printEnd    - Optional  : end character (e.g. "\r", "\r\n") (Str)
        """
        if total == 0: # nothing to transfer
            iteration = total = 1
        percent = ("{0:." + str(decimals) + "f}").format(100 * (iteration / float(total)))
        filledLength = int(length * iteration // total)
        bar = fill * filledLength + '-' * (length - filledLength)
        print(f'\r{prefix} |{bar}| {percent}% {suffix}', end = printEnd)
        # Print New Line on Complete
        if iteration == total: 
            print()
    ############################################################################################################################################################
    # copy activity
    now  = int((datetime.datetime.utcnow() - datetime.datetime(1970, 1, 1)).total_seconds())
    date = datetime.datetime.today().strftime('%Y.%m.%d at %H:%M:%S')

    print("++++ Creating host data database")
    Path("../databases").mkdir(parents=True, exist_ok=True) # (not there yet in a new v4 folder: it isn't part of the repository)
    con0 = sqlite3.connect('../databases/0host.db')
    cur0 = con0.cursor()

    activity_list      = [item[0] for item in curAc.execute("SELECT value FROM activity").fetchall()]
    hostdata_list      = [[item[0], item[1], str(item[2] or "")+str(item[3] or "")] for item in curAc.execute("SELECT name, value, details, etc FROM hostdata").fetchall()]
    version_list       = [item[1] for item in curAc.execute("SELECT name, value FROM version").fetchall()]
    lastchange_list    = [item[1] for item in curAf.execute("SELECT name, value, details FROM lastchange").fetchall()]

    if len(activity_list) > 0:
        active = activity_list[-1]
        if active == "inactive":
            active = "no"
        else:
            active = "yes"
    else:
        active = "no"

    if len(version_list) > 0:
        version = version_list[-1]
    else:
        version = "?"

    if len(lastchange_list) > 0:
        try:
            last_change = int(lastchange_list[-1])
        except:
            last_change = 0
    else:
        last_change = 0

    print("Transfering meta data")
    cur0.execute('''CREATE TABLE IF NOT EXISTS meta (name text, value text)''')
    cur0.execute("INSERT INTO meta VALUES (?, ?)", ("active",      active))
    cur0.execute("INSERT INTO meta VALUES (?, ?)", ("version",     version))

    for item in hostdata_list:
        if item[0] == "reboot time":
            item[0] = "time reboot"
        elif item[0] == "daily update time":
            item[0] = "time update"

    # scrobbling was a server setting in v3 and is a host setting in v4
    scrobbling_list = [str(item[0]).lower().strip() for item in curB.execute("SELECT value FROM serversettings WHERE name = ?", ("scrobbling functionality",)).fetchall()]
    scrobbling      = "on" if (len(scrobbling_list) > 0 and scrobbling_list[-1] == "on") else "off"
    autoupdate_list = [str(item[0]).lower().strip() for item in curB.execute("SELECT value FROM serversettings WHERE name = ?", ("scrobbling update automation",)).fetchall()]
    autoupdate      = "on" if (len(autoupdate_list) > 0 and autoupdate_list[-1] == "on") else "off"

    hostdata_list.append(["metallum scraping","off", ""])
    hostdata_list.append(["scrobbling", scrobbling, ""])
    hostdata_list.append(["scrobble auto update", autoupdate, ""])
    # youtube download was a server setting in v3 (modes off, on, server_only, mod_only, dm_only, mod_or_dm) and is a host setting in v4
    ytdl_list = [str(item[0]).lower().strip() for item in curB.execute("SELECT value FROM serversettings WHERE name = ?", ("youtube download",)).fetchall()]
    ytdl_mode = ytdl_list[-1] if len(ytdl_list) > 0 and ytdl_list[-1] in ["off", "on", "server_only", "mod_only", "dm_only", "mod_or_dm"] else "off"
    hostdata_list.append(["youtube download", ytdl_mode, ""])

    hostdata_list.sort(key=lambda x: x[0])

    print("Transfering host settings")
    cur0.execute('''CREATE TABLE IF NOT EXISTS settings (name text, value text, details text)''')
    for item in hostdata_list:
        name    = item[0]
        value   = item[1]
        details = item[2]
        cur0.execute("INSERT INTO settings VALUES (?, ?, ?)", (name, value, details))

    con0.commit()

    ############################################################################################################################################################
    # combine botsettings->botsettings/emoji/mirrors, cooldowns->settings, robotactivity->gpt_setting, npsettings->unwanted_tags(_regex) || ignore aftermostchange
    lastedit_list    = [[item[0], item[1], item[2]] for item in curAf.execute("SELECT name, value, details FROM lastchange").fetchall()]
    botsettings_list = [[item[0], item[1], item[2], item[3]] for item in curB.execute("SELECT name, value, type, details FROM botsettings").fetchall()]
        #command restrictions weren't implemented yet
    emoji_list       = [[item[0], item[1], item[2], item[3]] for item in curB.execute("SELECT purpose, call, extra, alias FROM emojis").fetchall()]
    mirror_list      = [[item[0], item[1], item[2]] for item in curB.execute("SELECT service, url, priority FROM mirrors").fetchall()]
    
    cooldowns_list   = [[item[0], item[1], item[2], item[3], item[4], item[5]] for item in curC.execute("SELECT service, last_used, limit_seconds, limit_type, long_limit_seconds, long_limit_amount FROM cooldowns").fetchall()]
    v4_service_names = {"lastfm_update": "userupdate"} # v3 name -> v4 name (scrobble update requests)
    for item in cooldowns_list:
        item[0] = v4_service_names.get(str(item[0]).lower(), item[0])
    gpt_list         = [[item[0], item[1], item[2], item[3]] for item in curRa.execute("SELECT type, content, details, etc FROM gpt_setting").fetchall()]

    unwanted_tags    = [[item[0], item[1]] for item in curN.execute("SELECT tagname, bantype FROM unwantedtags").fetchall()]
    unwanted_regex   = [[item[0], item[1]] for item in curN.execute("SELECT regex, id FROM unwantedtags_regex").fetchall()]

    guild_id   = 0
    guild_name = "main server"
    mainserver_id = 0

    print("++++ Creating bot settings database")
    con1 = sqlite3.connect('../databases/botsettings.db')
    cur1 = con1.cursor()

    print("Transfering bot settings")
    cur1.execute('''CREATE TABLE IF NOT EXISTS bot_settings (name text, num integer, value text, details text)''')
    for item in botsettings_list:
        name     = item[0]
        value    = item[1]
        details  = item[2]
        num      = None
        if name == "version":
            continue
        elif name == "main server id":
            name    = "server id"
            num     = 0
            details = item[3]
            guild_id   = value
            guild_name = details
            mainserver_id = value
        elif name == "app id":
            try:
                num = int(item[3])
            except:
                num = None
        cur1.execute("INSERT INTO bot_settings VALUES (?, ?, ?, ?)", (name, num, value, details))

    print("Transfering emoji")
    cur1.execute('''CREATE TABLE IF NOT EXISTS emoji (name text, value text, fallback text, alt_name text)''')
    emoji_list.append(["arrow_forward", "", "▶️", ""])
    emoji_list.append(["arrow_backward", "", "◀️", ""])
    emoji_list.append(["arrow_forward_double", "", "⏩", ""])
    emoji_list.append(["arrow_backward_double", "", "⏪", ""])
    emoji_list.append(["arrow_circle", "", "🔄", ""])
    emoji_list.sort(key=lambda x: x[0])
    for item in emoji_list:
        name     = item[0]
        value    = item[1]
        fallback = item[2]
        alt_name = item[3]
        if name.endswith("2") or name.endswith("3"):
            name = name[0:-1]
        elif name.startswith("excited"):
            name = "excited"
        elif name == "hold_head":
            name = "ohno"
        elif name == "no_stonks":
            name = "stonks_down"
        cur1.execute("INSERT INTO emoji VALUES (?, ?, ?, ?)", (name, value, fallback, alt_name))

    print("Transfering mirrors")
    cur1.execute('''CREATE TABLE IF NOT EXISTS mirrors (service text, url text, priority integer, details text)''')
    for item in mirror_list:
        name     = item[0]
        url      = item[1]
        try:
            priority = int(item[2])
        except:
            priority = -1
        details  = ""
        cur1.execute("INSERT INTO mirrors VALUES (?, ?, ?, ?)", (name, url, priority, details))

    print("Transfering cooldown settings")
    cur1.execute('''CREATE TABLE IF NOT EXISTS cooldown_settings (service text, cd_user integer, cd_mod_t4 integer, cd_mod_t3 integer, cd_mod_t2 integer, cd_mod_t1 integer, cd_type text, cd_bot integer, botwide_timeframe integer, botwide_amount_limit integer)''')
    for item in gpt_list:
        name     = item[0]
        value    = item[1]
        if name == "user cooldown":
            # v3 user cooldown becomes the per user cooldown (hard: users get a message instead of waiting), the v3 bot-wide limits (long_limit_seconds/amount) stay
            for c_item in cooldowns_list:
                if c_item[0] == "gpt":
                    c_item[2] = value
                    c_item[3] = "hard"
                    break
            else:
                cooldowns_list.append(["gpt", "", value, "hard", "20", "10"])
        elif name == "user cooldown mod exempt":
            pass # replaced by mod tier cooldowns
        elif name == "systemrole":
            cur1.execute("INSERT INTO bot_settings VALUES (?, ?, ?, ?)", ("gpt systemrole", None, value, ""))
        elif name == "context":
            context = "on" if str(value).lower().strip() in ["enabled", "enable", "on"] else "off"
            cur1.execute("INSERT INTO bot_settings VALUES (?, ?, ?, ?)", ("gpt context", None, context, ""))

    cooldowns_list.sort(key=lambda x: x[0])

    for item in cooldowns_list: # change to deciseconds
        service     = item[0]
        limit_type  = item[3]
        cd_bot      = 10
        try:
            limitamount = int(item[5])
        except:
            limitamount = 10
        try:
            cd_user = int(item[2]) * 10
        except:
            cd_user = 10
        try:
            timeframe = int(item[4]) * 10
        except:
            timeframe = cd_user
        cur1.execute("INSERT INTO cooldown_settings VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", (service, cd_user, cd_user, cd_user, 10, 10, limit_type, cd_bot, timeframe, limitamount))

    print("Writing permissions")
    cur1.execute('''CREATE TABLE IF NOT EXISTS permissions (perm text, user bool, mod_t4 bool, mod_t3 bool, mod_t2 bool, mod_t1 bool)''')
    perm_list = ["ban", "kick", "mute", "ban_immunity", "kick_immunity", "mute_immunity", "server_settings", "music_settings", "purge", "verify", "userinfo", "booststatus", "manage_roles"]
    # editing botsettings requires to be a T1 mod of the main server or one of the hosts (todo: how to exchange that info automatically?)
    for perm in perm_list:
        p_u = False
        p_s = False # supporter? let's add that to protections in server_settings
        p_1 = True
        p_2 = True
        p_3 = True
        p_4 = True
        if perm in ["ban_immunity", "kick_immunity"]:
            p_s = True
        elif perm in ["kick"]:
            p_4 = False
        elif perm in ["ban"]:
            p_3 = False
            p_4 = False
        elif perm in ["server_settings", "manage_roles"]:
            p_2 = False
            p_3 = False
            p_4 = False
        cur1.execute("INSERT INTO permissions VALUES (?, ?, ?, ?, ?, ?)", (perm, p_u, p_4, p_3, p_2, p_1))

    print("Transfering tag black list")
    cur1.execute('''CREATE TABLE IF NOT EXISTS unwanted_tags (string text, compare_type text, details text)''')
    unwanted_tags.sort(key=lambda x: x[0])
    unwanted_tags.sort(key=lambda x: x[1], reverse=True)
    for item in unwanted_tags:
        string = item[0]
        comptype = item[1]
        if comptype == "tag":
            comptype = "exact"
        elif comptype == "phrase":
            comptype = "included"
        cur1.execute("INSERT INTO unwanted_tags VALUES (?, ?, ?)", (string, comptype, f"v3->v4 conversion - {date}"))
    for item in unwanted_regex:
        string = item[0]
        cur1.execute("INSERT INTO unwanted_tags VALUES (?, ?, ?)", (string, "regex", f"v3->v4 conversion - {date}"))
    cur1.execute('''CREATE TABLE IF NOT EXISTS genre_aliases (alias text, canonical text, details text)''') # (new in v4, nothing to transfer)

    con1.commit()

    ############################################################################################################################################################
    def forceinteger(s):
        try:
            i = int(s)
        except:
            i = 0
        return i

    def converthex(s):
        try:
            return int(s, 16)
        except:
            return 0

    def has_text(s) -> bool:
        return s is not None and str(s).strip() != ""

    def insert_row(cur, table: str, row: dict) -> None:
        """inserts the given columns (the others stay empty)"""
        cur.execute(f"INSERT INTO {table} ({', '.join(row)}) VALUES ({', '.join('?' for _ in row)})", list(row.values()))

    def album_preference(row: dict) -> tuple:
        """smaller is better: most data (cover, tags), then newest, then alphabetical (the same choice whatever the order of the v3 entries)"""
        return (-(has_text(row["lfm_cover"]) + has_text(row["lfm_tags"])), -(row["lfm_cover_updated"] or 0),
                *(str(row[column] or "") for column in ["artist_full", "album_full", "lfm_cover", "lfm_tags"]))

    # copy timetables
    print("++++ Creating time table database")
    recurring_list = [(item[0], item[1], forceinteger(item[2]), item[3], item[4], forceinteger(item[5]), item[6], item[7], item[8], forceinteger(guild_id), guild_name, forceinteger(item[9]), item[10], item[11], item[12]) for item in curTt.execute("SELECT reminder_id, username, userid, pinglist, interval, next_time, remindertitle, remindertext, adaptivelink, channel, channel_name, thumbnail, emoji FROM recurring").fetchall()]
    reminders_list = [(forceinteger(item[0]), item[1], forceinteger(item[2]), forceinteger(item[3]), item[4], forceinteger(guild_id), guild_name, forceinteger(item[5]), item[6], forceinteger(item[7]), forceinteger(item[8])) for item in curTt.execute("SELECT reminder_id, username, userid, utc_timestamp, remindertext, channel, channel_name, og_message, og_time FROM reminders").fetchall()]
    zcounter_list  = [item[0] for item in curTt.execute("SELECT num FROM zcounter").fetchall()]
    recurring_ids  = []
    conS = sqlite3.connect('../databases/schedule.db')
    curS = conS.cursor()
    print("Transfering recurring reminders")
    curS.execute('''CREATE TABLE IF NOT EXISTS recurring (reminder_id text, username text, user_id integer, pinglist text, interval text, next_time integer, remindertitle text, remindertext text, adaptivelink text, guild_id integer, guild_name text, channel_id integer, channel_name text, thumbnail text, emoji text)''')
    for item in recurring_list:
        recurring_ids.append(forceinteger(str(item[0]).replace("R", "")))
        curS.execute("INSERT INTO recurring VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", item)
    print("Transfering one-time reminders")
    curS.execute('''CREATE TABLE IF NOT EXISTS reminders (reminder_id integer, username text, user_id integer, utc_timestamp integer, remindertext text, guild_id integer, guild_name text, channel_id integer, channel_name text, og_message_id integer, og_time integer)''')
    for item in reminders_list:
        curS.execute("INSERT INTO reminders VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", item)
    print("Transfering markers")
    curS.execute('''CREATE TABLE IF NOT EXISTS taskmarker (type text, num integer)''')
    if len(recurring_list) > 0:
        curS.execute("INSERT INTO taskmarker VALUES (?, ?)", ("recurring", max(recurring_ids)+1))
    else:
        curS.execute("INSERT INTO taskmarker VALUES (?, ?)", ("recurring", 101))
    if len(zcounter_list) > 0:
        for item in zcounter_list:
            value = forceinteger(item)
            curS.execute("INSERT INTO taskmarker VALUES (?, ?)", ("reminders", value))
    else:
        curS.execute("INSERT INTO taskmarker VALUES (?, ?)", ("reminders", 101))
    conS.commit()

    ############################################################################################################################################################
    # combine cooldowns->last_used, robotactivity->raw_reaction_embed, useractivity, (robotactivity->gpt_usercooldown?), timetables->timeout
    print("++++ Creating cooldown and embed tracking database")
    conT = sqlite3.connect('../databases/tracking.db')
    curT = conT.cursor()

    gptcooldown_list  = [[item[0],item[1]] for item in curRa.execute("SELECT userid, last_time FROM gpt_usercooldown").fetchall()]
    timeout_list      = [[item[0],item[1],item[2],item[3]] for item in curTt.execute("SELECT username, userid, utc_timestamp, role_id_list FROM timeout").fetchall()]
    useractivity_list = [[item[0],item[1],item[2],item[3],item[4]] for item in curUa.execute("SELECT username, userid, last_active, join_time, previous_roles FROM useractivity").fetchall()]
    react_embed_list  = [[item[0],item[1],item[2],item[3],item[4],item[5],item[6],item[7],item[8]] for item in curRa.execute("SELECT embed_type, channel_name, guild_id, channel_id, message_id, app_id, called_by_id, called_by_name, utc_timestamp FROM raw_reaction_embeds").fetchall()]

    # tracking shall primarily occur within RAM
    print("Transfering cooldowns")
    curT.execute('''CREATE TABLE IF NOT EXISTS cooldowns (service text, user_id integer, utc_timestamp real)''') # only for LONG cooldowns
    curT.execute('''CREATE TABLE IF NOT EXISTS gpt_context (guild_id integer, channel_id integer, user_id integer, user_name text, message_id integer, role text, content text, utc_timestamp integer)''') # v3 context messages expire after 24h: not transferred

    for item in cooldowns_list:
        service   = item[0]
        last_used = max([forceinteger(x) for x in str(item[1] or "").split(",")]) # v3: comma separated list of times
        curT.execute("INSERT INTO cooldowns VALUES (?, ?, ?)", (service, 0, last_used))
        # can be deleted later

    for item in gptcooldown_list:
        service   = "gpt"
        user_id   = forceinteger(item[0])
        last_used = forceinteger(item[1])
        curT.execute("INSERT INTO cooldowns VALUES (?, ?, ?)", (service, user_id, last_used))
        # can be deleted later

    # exclusion_status: inactive, timeout, access wall 
    print("Transfering exclusions")
    curT.execute('''CREATE TABLE IF NOT EXISTS users_excluded (status text, guild_id integer, guild_name text, user_id integer, user_name text, role_id_list text, utc_timestamp integer)''') 
    
    for item in timeout_list:
        status   = "timeout"
        username = item[0]
        user_id  = forceinteger(item[1])
        utc_time = int(item[2]) if str(item[2]).strip().isdigit() else None # v3 "none": indefinite timeout
        role_id_list = str(item[3] or "").replace("[","").replace("]","").replace(", ", ";")
        curT.execute("INSERT INTO users_excluded VALUES (?, ?, ?, ?, ?, ?, ?)", (status, guild_id, guild_name, user_id, username, role_id_list, utc_time))

    print("Transfering activities")
    curT.execute('''CREATE TABLE IF NOT EXISTS user_activity (guild_id integer, guild_name text, user_id integer, user_name text, last_active integer, join_time integer, previous_roles text)''') 
    for item in useractivity_list:
        username   = item[0]
        user_id    = forceinteger(item[1])
        lastactive = forceinteger(item[2])
        join_time  = forceinteger(item[3])
        previous_roles = str(item[4] or "").replace(";;", ";")
        curT.execute("INSERT INTO user_activity VALUES (?, ?, ?, ?, ?, ?, ?)", (guild_id, guild_name, user_id, username, lastactive, join_time, previous_roles))

    print("Transfering raw reaction embeds")
    curT.execute('''CREATE TABLE IF NOT EXISTS reaction_embeds_multipage  (embed_type text, guild_id integer, channel_id integer, message_id integer, app_id integer, invoker_id integer, page integer, chapter integer, title text, url text, thumbnail text, color integer, content text, fields_titles text, fields_contents text, footer text, author_name text, author_url text, author_icon text, invoker_name text, guild_name text, channel_name text, utc_timestamp integer)''')
    curT.execute('''CREATE TABLE IF NOT EXISTS reaction_embeds_multipage_current (embed_type text, guild_id integer, channel_id integer, message_id integer, current_page integer, utc_timestamp integer)''')
    curT.execute('''CREATE TABLE IF NOT EXISTS reaction_embeds_singlepage (embed_type text, guild_id integer, channel_id integer, message_id integer, app_id integer, invoker_id integer, invoker_name text, guild_name text, channel_name text, utc_timestamp integer)''') 
    for item in react_embed_list:
        embed_type     = item[0]
        channel_name   = item[1]
        server_id      = forceinteger(item[2])
        if server_id == forceinteger(guild_id): # guild_id == 0 <=> direct_message
            servername = guild_name
        else:
            servername = ""
        channel_id     = forceinteger(item[3])
        message_id     = forceinteger(item[4])
        app_id         = forceinteger(item[5])
        called_by_id   = forceinteger(item[6])
        called_by_name = item[7]
        utc_timestamp  = forceinteger(item[8])
        curT.execute("INSERT INTO reaction_embeds_singlepage VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", (embed_type, server_id, channel_id, message_id, app_id, called_by_id, called_by_name, servername, channel_name, utc_timestamp))

    conT.commit()

    # combine userdata, npsettings->lastfm/npreactions/tagsettings, memobacklog
    print("++++ Creating user data database")
    conU = sqlite3.connect('../databases/userdata.db')
    curU = conU.cursor()

    locations_list   = [[item[0],item[1],item[2],item[3],item[4],item[5],item[6]] for item in curUd.execute("SELECT user_id, username, city, state, country, longitude, latitude FROM location").fetchall()]
    lastfm_list      = [[item[0],item[1],item[2],item[3]] for item in curN.execute("SELECT id, name, lfm_name, details FROM lastfm").fetchall()]
    tagsetting_list  = [[item[0],item[1],item[2],item[3],item[4],item[5],item[6],item[7],item[8],item[9],item[10],item[11],item[12],item[13],item[14],item[15],item[16]] for item in curN.execute("SELECT id, name, spotify_monthlylisteners, spotify_genretags, lastfm_listeners, lastfm_total_artistplays, lastfm_artistscrobbles, lastfm_albumscrobbles, lastfm_trackscrobbles, lastfm_rank, lastfm_tags, musicbrainz_tags, musicbrainz_area, musicbrainz_date, rym_genretags, rym_albumrating, redundancy_filter, crown FROM tagsettings").fetchall()]
    memobacklog_list = [[item[0],item[1],item[2],item[3],item[4]] for item in curM.execute("SELECT bgid, userid, username, backlog, details FROM memobacklog").fetchall()]
    npreactions_list = [[item[0],item[1],item[2],item[3],item[4],item[5],item[6],item[7]] for item in curN.execute("SELECT id, name, emoji1, emoji2, emoji3, emoji4, emoji5, details FROM npreactions").fetchall()]

    print("Transfering locations")
    curU.execute('''CREATE TABLE IF NOT EXISTS location (user_id integer, username text, city text, state text, country text, zip_code text, longitude text, latitude text)''')
    for item in locations_list:
        user_id     = forceinteger(item[0])
        username    = item[1]
        city        = item[2]
        state       = item[3]
        country     = item[4]
        zip_code    = ""
        longitude   = item[5]
        latitude    = item[6]
        curU.execute("INSERT INTO location VALUES (?, ?, ?, ?, ?, ?, ?, ?)", (user_id, username, city, state, country, zip_code, longitude, latitude))

    print("Transfering last.fm handles")
    curU.execute('''CREATE TABLE IF NOT EXISTS lastfm (user_id integer, username text, lfm_name text, details text)''')
    # the spelling of the account's v3 scrobble table (last.fm names ignore case, the scrobbles are looked up with the exact name)
    scrobble_tables = [str(table[0]) for table in curSd.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()] # (one per last.fm name)
    scrobble_names  = {name.lower(): name for name in scrobble_tables}
    for item in lastfm_list:
        user_id     = forceinteger(item[0])
        username    = item[1]
        lfm_name    = scrobble_names.get(str(item[2] or "").lower(), item[2])
        # v3 status: '', inactive, scrobble_banned, wk_banned, crown_banned, also with suffix _inactive (e.g. crown_banned_inactive)
        # v4 handles inactivity per server (inactivity role), so only the ban status is kept
        details     = str(item[3] or "").lower().strip().replace("_inactive", "").replace("inactive", "")
        curU.execute("INSERT INTO lastfm VALUES (?, ?, ?, ?)", (user_id, username, lfm_name, details))

    print("Rewriting tag settings")
    curU.execute('''CREATE TABLE IF NOT EXISTS tag_settings (user_id integer, username text, artist_scrobbles integer, album_scrobbles integer, track_scrobbles integer, server_rank integer, server_crown integer, server_artistplays integer, spotify_monthlylisteners integer, spotify_genretags integer, lastfm_listeners integer, lastfm_total_artistplays integer, lastfm_tags integer, musicbrainz_tags integer, musicbrainz_area integer, musicbrainz_date integer, rym_genretags integer, rym_area integer, rym_date integer, rym_releasetype integer, rym_average_rating integer, rym_individual_rating integer, redundancy_filter integer, metallum_tags integer)''')
    for item in tagsetting_list:
        user_id                  = forceinteger(item[0])
        username                 = str(item[1] or "").replace("\\_","_")

        # 1: always on, 0: standard, -1: always off
        # 2 for tags: standard or as substitute
        artist_scrobbles         = 1
        album_scrobbles          = 1
        track_scrobbles          = 1
        server_rank              = 1
        server_crown             = 1
        server_artist_scrobbles  = -1

        # standard: only when -sp
        spotify_monthlylisteners = 0 
        spotify_genretags        = 0
        # standard: only when -fm
        lastfm_listeners         = 0
        lastfm_total_artistplays = 0
        lastfm_tags              = 2
        # standard: ?
        musicbrainz_tags         = 2
        musicbrainz_area         = -1
        musicbrainz_date         = -1
        # standard: ?
        rym_genretags            = 2
        rym_area                 = -1
        rym_date                 = -1
        rym_releasetype          = -1
        rym_average_rating      = -1
        rym_individual_rating    = -1
        # standard: ?
        redundancy_filter        = 1 
        metallum_tags = 2 # (new in v4: substitute, see USER_DEFAULT_SETTINGS)
        curU.execute("INSERT INTO tag_settings VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", (user_id, username, artist_scrobbles, album_scrobbles, track_scrobbles, server_rank, server_crown, server_artist_scrobbles, spotify_monthlylisteners, spotify_genretags, lastfm_listeners, lastfm_total_artistplays, lastfm_tags, musicbrainz_tags, musicbrainz_area, musicbrainz_date, rym_genretags, rym_area, rym_date, rym_releasetype, rym_average_rating, rym_individual_rating, redundancy_filter, metallum_tags))
    
    print("Transfering now-playing reactions")
    curU.execute('''CREATE TABLE IF NOT EXISTS np_reactions (user_id integer, username text, emoji1 text, emoji2 text, emoji3 text, emoji4 text, emoji5 text, details text)''')
    for item in npreactions_list:
        user_id  = forceinteger(item[0])
        username = item[1]
        emojis   = [str(emoji or "") for emoji in item[2:7]]
        details  = item[7] or ""
        curU.execute("INSERT INTO np_reactions VALUES (?,?,?,?,?,?,?,?)", (user_id, username, *emojis, details))

    curU.execute('''CREATE TABLE IF NOT EXISTS rym_ratings (user_id integer, artist_key text, album_key text, rating integer)''') # (new in v4: filled by -rymimport)

    print("Transfering memo/backlog")
    curU.execute('''CREATE TABLE IF NOT EXISTS memo (memo_id text, user_id integer, username text, content text, category text, utc_timestamp integer)''')
    for item in memobacklog_list:
        memo_id  = item[0]
        user_id  = forceinteger(item[1])
        username = item[2] 
        content  = item[3]
        category = item[4]
        try:
            utc_timestamp = int(memo_id.split("_")[0])
        except:
            utc_timestamp = now
        curU.execute("INSERT INTO memo VALUES (?,?,?,?,?,?)", (memo_id, user_id, username, content, category, utc_timestamp))

    conU.commit()

    # copy exchangerates
    print("++++ Creating info database")
    conI = sqlite3.connect('../databases/info.db')
    curI = conI.cursor()

    exchangerates_list = [[item[0],item[1],item[2],item[3],item[4],item[5]] for item in curE.execute("SELECT code, value, currency, country, last_updated, time_stamp FROM USDexchangerate").fetchall()]

    print("Transfering exchangerates")
    curI.execute('''CREATE TABLE IF NOT EXISTS exchangerates_USD (code text, value text, currency text, country text, last_updated text, utc_timestamp integer)''')
    for item in exchangerates_list:
        code          = item[0]
        value         = item[1]
        currency      = item[2]
        country       = item[3] 
        last_updated  = item[4] 
        timestamp     = forceinteger(item[5])
        curI.execute("INSERT INTO exchangerates_USD VALUES (?,?,?,?,?,?)", (code, value, currency, country, last_updated, timestamp))

    conI.commit()

    # combine scrobblemeta, scrobblestats and <rym_scraping stuff> and <transformed raw stuff>
    albuminfo_list   = [[item[0],item[1],item[2],item[3],item[4],item[5],item[6],item[7]] for item in curSm.execute("SELECT artist, artist_filtername, album, album_filtername, tags, cover_url, last_update, details FROM albuminfo").fetchall()]
    artistinfo_list  = [[item[0],item[1],item[2],item[3],item[4],item[5],item[6],item[7]] for item in curSm.execute("SELECT artist, filtername, mbid, tags_lfm, spotify_id, thumbnail, tags_spotify, spotify_update FROM artistinfo").fetchall()]
    trackinfo_list   = []
    artistalias_list = [[item[0],item[1]] for item in curSm.execute("SELECT alias_name, artist_key FROM artist_aliases").fetchall()]
    artistmeta_list  = [[item[0],item[1],item[2],item[3]] for item in conSs.execute("SELECT artist, thumbnail, tags_lfm, last_update FROM artistinfo").fetchall()]

    print("++++ Creating scrobble database")
    Path("../databases/music").mkdir(parents=True, exist_ok=True)
    conFm = sqlite3.connect('../databases/music/fm.db')
    curFm = conFm.cursor()
    curFm.execute('''CREATE TABLE IF NOT EXISTS info_artists  (artist_key text, ambiguity_id integer, lfm_tags text, lfm_image text, lfm_listeners integer, lfm_plays integer, mb_area text, mb_tags text, mbid text, spotify_tags text, spotify_image text, spotify_followers integer, spotify_popularity integer, spotify_id text, spotify_monthly_listeners integer, rym_tags text, rym_area text, rym_id integer, artist_full text, ma_id integer, ma_match text, ma_tags text, lfm_image_updated integer, lfm_tags_updated integer, mb_area_updated integer, mb_tags_updated integer, spotify_image_updated integer, spotify_tags_updated integer, spotify_monthly_listeners_updated integer, rym_area_updated integer, rym_tags_updated integer, ma_tags_updated integer)''')
    curFm.execute('''CREATE TABLE IF NOT EXISTS info_releases (artist_key text, ambiguity_id integer, album_key text, album_extra text, lfm_listeners integer, lfm_plays integer, lfm_cover text, lfm_tags text, mb_tags text, mb_year integer, mb_date integer, mbid text, mb_release_type text, spotify_release_type text, spotify_cover text, spotify_tags text, spotify_popularity integer, spotify_id text, rym_release_type text, rym_cover text, rym_tags_1 text, rym_tags_2 text, rym_descriptors text, rym_year integer, rym_date integer, rym_image text, rym_avg_score text, rym_voters integer, rym_artist_id integer, rym_album_id integer, artist_full text, album_full text, ma_release_type text, ma_year integer, lfm_cover_updated integer, lfm_tags_updated integer, mb_date_updated integer, mb_tags_updated integer, mb_release_type_updated integer, spotify_cover_updated integer, spotify_tags_updated integer, rym_rating_updated integer, rym_tags_1_updated integer, rym_tags_2_updated integer, rym_descriptors_updated integer, rym_tracks_updated integer, ma_release_type_updated integer)''')
    curFm.execute('''CREATE TABLE IF NOT EXISTS info_tracks   (artist_key text, album_key text, track_key text, ambiguity_id integer, album_extra text, track_extra text, lfm_tags text, lfm_duration_sec integer, mbid text, mb_duration_sec integer, spotify_id text, spotify_popularity integer, spotify_duration_ms integer, rym_duration_sec integer, rym_avg_score text, rym_voters text, artist_full text, album_full text, track_full text)''')
    curFm.execute('''CREATE TABLE IF NOT EXISTS namealias_artists  (artist_alias text, artist_key text, ambiguity_id integer, details text, utc_timestamp integer)''')
    curFm.execute('''CREATE TABLE IF NOT EXISTS namealias_releases (artist_key text, ambiguity_id integer, album_alias text, album_key text, album_extra text, details text, utc_timestamp integer)''')
    curFm.execute('''CREATE TABLE IF NOT EXISTS scrobbles (lfm_name text, utc_time integer, artist_key text, album_key text, track_key text, ambiguity_id integer, album_extra text, track_extra text, artist_full text, album_full text, track_full text)''')
    curFm.execute('''CREATE TABLE IF NOT EXISTS custom_images (artist_key text, album_key text, image_url text, artist_full text, album_full text, details text, utc_timestamp integer)''') # album_key '' for artist images
    curFm.execute('''CREATE TABLE IF NOT EXISTS nsfw_releases (artist_key text, album_key text, artist_full text, album_full text, details text, utc_timestamp integer)''')
    curFm.execute('''CREATE TABLE IF NOT EXISTS image_requests (request_id integer PRIMARY KEY AUTOINCREMENT, artist_key text, album_key text, image_url text, artist_full text, album_full text, denied_by text, utc_timestamp integer, queue_timestamp integer)''')
    curFm.execute('''CREATE TABLE IF NOT EXISTS image_request_users (request_id integer, user_id integer, username text, utc_timestamp integer, UNIQUE (request_id, user_id))''')
    curFm.execute('''CREATE TABLE IF NOT EXISTS image_request_blocks (user_id integer PRIMARY KEY, username text, blocked_by text, utc_timestamp integer)''')
    curFm.execute('''CREATE TABLE IF NOT EXISTS alias_queue (number integer PRIMARY KEY, artist_key text, album_key text, suggestion text, dismissed_by text, utc_timestamp integer, UNIQUE (artist_key, album_key))''') # (filled by the bot)
    curFm.execute('''CREATE TABLE IF NOT EXISTS info_bands    (mbid text, artist_full text, page text, releases text, wikipedia text, page_updated integer, releases_updated integer, wikipedia_updated integer)''') # (filled by the bot)
    
    print("Transfering artist aliases")
    for item in artistalias_list:
        artist_alias  = item[0]
        artist_key    = item[1]
        details       = "transfer v3->v4"
        utc_timestamp = now
        ambiguity_id  = 0
        curFm.execute("INSERT INTO namealias_artists VALUES (?,?,?,?,?)", (artist_alias, artist_key, ambiguity_id, details, utc_timestamp))
    conFm.commit()

    print("Creating album aliases")
    if True:
        artist_key    = "DEATH"
        album_alias   = "SOUNDOFPERSERVERENCE"
        album_key     = "SOUNDOFPERSEVERANCE"
        album_extra   = ""
        details       = "github"
        ambiguity_id  = 0
        utc_timestamp = 1767222000
        curFm.execute("INSERT INTO namealias_releases VALUES (?,?,?,?,?,?,?)", (artist_key, ambiguity_id, album_alias, album_key, album_extra, details, utc_timestamp))
    conFm.commit()

    def diacritic_uppercase_translation(old_string):
        return _utl_t.diacritic_uppercase_translation(old_string)

    def compactaliasconvert(input_string):
        alias_list = [item[0] for item in curFm.execute("SELECT artist_key FROM namealias_artists WHERE artist_alias = ?", (input_string,)).fetchall()]

        if len(alias_list) == 0:
            return input_string
        else:
            result_string = alias_list[-1]
            return result_string

    def compactaddendumfilter(input_string, *info):
        intermediate_string = input_string

        if len(info) > 0 :
            if info[0] == "artist":
                if input_string.endswith(" - Topic"):
                    intermediate_string = input_string.replace(" - Topic", "")
            elif info[0] == "album":
                if input_string.endswith(" - EP"):
                    intermediate_string = input_string.replace(" - EP", "")
                elif input_string.endswith(" - Reissue"):
                    intermediate_string = input_string.replace(" - Reissue", "")
                elif input_string.endswith(" - Remaster"):
                    intermediate_string = input_string.replace(" - Remaster", "")
                elif input_string.endswith(" - Remastered"):
                    intermediate_string = input_string.replace(" - Remastered", "")
                elif input_string.endswith(" - Re-Recorded"):
                    intermediate_string = input_string.replace(" - Re-Recorded", "")
                #elif input_string.endswith(" - Single"):
                #    intermediate_string = input_string.replace(" - Single", "")

                if " | Live in " in input_string and len(input_string.split(" | Live in ")[0]) > 3:
                    intermediate_string = input_string.split(" | Live in ")[0]

        if "(" in intermediate_string and not intermediate_string.startswith("("):
            intermediate_string = intermediate_string.split("(",1)[0]
        if "[" in intermediate_string and not intermediate_string.startswith("["):
            intermediate_string = intermediate_string.split("[",1)[0]

        return intermediate_string

    def compactnamefilter(input_string, *info):
        # https://en.wikipedia.org/wiki/List_of_Latin-script_letters
        # get rid of bracket info
        if input_string is None or input_string == "":
            return ""

        edited_string = ""
        try:
            # upper case and remove brackets etc
            if len(info) > 0:
                edited_string = compactaddendumfilter(input_string, info[0]).upper()
            else:
                edited_string = input_string.upper()

            # replace & with AND
            if " & " in edited_string:
                edited_string = edited_string.replace(" & ", " AND ")

            # get rid of starting THE/A/AN
            if edited_string.startswith("THE "):
                if len(edited_string) > 4:
                    edited_string = edited_string[4:]
            elif edited_string.startswith("A "):
                if len(edited_string) > 2:
                    edited_string = edited_string[2:]
            elif edited_string.startswith("AN "):
                if len(edited_string) > 3:
                    edited_string = edited_string[3:]

            # get rid of non-alphanumeric
            filtered_string = ''.join([x for x in edited_string if x.isalnum()])

            if filtered_string == "":
                return edited_string
            else:
                edited_string = filtered_string

            # adapt accents
            edited_string = diacritic_uppercase_translation(edited_string)

            if len(info) > 1 and info[0] == "artist" and info[1] == "alias":
                edited_string = compactaliasconvert(edited_string)

            return edited_string

        except Exception as e:
            print(f"Error: {e}")
            return edited_string

    def getbracketinfo(input_string):
        found_bracket = False
        bracket_stuff = ""
        if len(input_string) > 0:
            for i in input_string[1:]:
                if i in ["(","[","{"]:
                    found_bracket = True
                if found_bracket:
                    bracket_stuff += i
        result = ''.join([e for e in bracket_stuff.strip() if e.isalpha() or e.isnumeric()])
        return result

    def getalbumextra(album_full):
        """extra information of an album name: content of brackets (primary case) and suffixes like ' - EP' or ' - Remastered' (mostly from AppleMusic tags)"""
        if album_full is None or album_full == "":
            return ""

        bracket_info = getbracketinfo(album_full).upper()

        suffix_info  = ""
        for separator in [" - ", " | "]:
            if separator in album_full:
                suffix = album_full.split(separator)[-1].split("(")[0].split("[")[0].split("{")[0].strip().upper() # bracket content is already in bracket_info
                if suffix in ["EP", "REISSUE", "REMASTER", "REMASTERED", "RE-RECORDED"] or suffix.startswith(("LIVE IN ","REISSUE ","REMASTER ", "REMASTERED ", "RE-RECORDED ")):
                    suffix_info = ''.join([x for x in suffix if x.isalnum()])
                break

        return bracket_info + suffix_info

    ########################################################################################

    print("Combining last.fm and spoofy data")
    i = 0
    p = 1
    n = len(artistmeta_list)
    printProgressBar(0, n, prefix = 'Progress:', suffix = 'Complete', length = 50) ############# 1
    lfm_dict = {}
    for item in artistmeta_list:
        i += 1
        artist_full     = item[0]
        artist_key      = compactnamefilter(artist_full,"artist","alias")
        lfm_dict[artist_key] = (item[1], item[2], item[3])
        try:
            if (i/n > p/100):
                printProgressBar(i, n, prefix = 'Progress:', suffix = 'Complete', length = 50) # 2
                p += 1
        except:
            pass
    printProgressBar(n, n, prefix = 'Progress:', suffix = 'Complete', length = 50) ############# 3

    checked_artists = set()
    i = 0
    p = 1
    n = len(artistinfo_list)
    print("Transfering artist info")
    printProgressBar(0, n, prefix = 'Progress:', suffix = 'Complete', length = 50) ################# 1
    for item in artistinfo_list:
        i += 1
        artist_full     = item[0]
        artist_key      = compactnamefilter(artist_full,"artist","alias")
        ambiguity_id    = 0
        if artist_key in checked_artists:
            continue
        checked_artists.add(artist_key)
        mbid, lfm_tags, spotify_id, spotify_image, spotify_tags, spotify_update = item[2], item[3], item[4], item[5], item[6], item[7]
        # last.fm: tags of scrobblemeta (no update time) or else of scrobblestats (with update time of thumbnail and tags)
        lfm_image, stats_updated, lfm_tags_updated = None, None, None
        if artist_key in lfm_dict:
            lfm_image, stats_tags, last_update = lfm_dict[artist_key]
            stats_updated = forceinteger(last_update) or None
            if not has_text(lfm_tags) and has_text(stats_tags):
                lfm_tags, lfm_tags_updated = stats_tags, stats_updated
        # spotify: one update time of thumbnail and tags, year 9999 marks a manually set image (v3 setimage) which becomes a custom image
        manual_image = forceinteger(spotify_update) == YEAR9999
        spotify_time = None if manual_image else forceinteger(spotify_update) or None
        insert_row(curFm, "info_artists", {"artist_key": artist_key, "ambiguity_id": ambiguity_id, "lfm_tags": lfm_tags, "lfm_image": lfm_image, "mbid": mbid,
                                           "spotify_tags": spotify_tags, "spotify_image": spotify_image, "spotify_id": spotify_id, "artist_full": artist_full,
                                           "lfm_image_updated": stats_updated, "lfm_tags_updated": lfm_tags_updated,
                                           "spotify_image_updated": spotify_time, "spotify_tags_updated": spotify_time if has_text(spotify_tags) else None})
        if manual_image and spotify_image:
            curFm.execute("INSERT INTO custom_images VALUES (?,?,?,?,?,?,?)", (artist_key, "", spotify_image, artist_full, "", "transfer v3->v4", now))
        try:
            if (i/n > p/100):
                printProgressBar(i, n, prefix = 'Progress:', suffix = 'Complete', length = 50) ##### 2
                p += 1
        except:
            pass
    conFm.commit()
    printProgressBar(n, n, prefix = 'Progress:', suffix = 'Complete', length = 50) ################# 3

    albums      = {} # (artist_key, album_key, album_extra) -> row
    real_albums = set() # albums with their own v3 entry (the others only stand in for the album without edition)
    nsfw_albums, custom_cover_albums = set(), set()
    i = 0
    p = 1
    n = len(albuminfo_list)
    print("Converting album info")
    printProgressBar(0, n, prefix = 'Progress:', suffix = 'Complete', length = 50) ################# 1
    for item in albuminfo_list:
        i += 1
        artist_full  = item[0]
        album_full   = item[2] or ""
        artist_key   = compactnamefilter(artist_full,"artist","alias")
        album_key    = compactnamefilter(album_full, "album")
        album_extra  = getalbumextra(album_full)
        ambiguity_id = 0
        tags, cover, last_update, details = item[4], item[5], item[6], item[7]

        # NSFW markings and manually set covers (v3 setnsfw/setimage, year 9999 as update time) get their own tables, once per album (not per edition or spelling)
        manual_cover = forceinteger(last_update) == YEAR9999
        if str(details or "").lower().strip() == "nsfw" and (artist_key, album_key) not in nsfw_albums:
            nsfw_albums.add((artist_key, album_key))
            curFm.execute("INSERT INTO nsfw_releases VALUES (?,?,?,?,?,?)", (artist_key, album_key, artist_full, album_full, "transfer v3->v4", now))
        if manual_cover and cover and (artist_key, album_key) not in custom_cover_albums:
            custom_cover_albums.add((artist_key, album_key))
            curFm.execute("INSERT INTO custom_images VALUES (?,?,?,?,?,?,?)", (artist_key, album_key, cover, artist_full, album_full, "transfer v3->v4", now))

        # one update time of cover and tags
        album_updated = None if manual_cover else forceinteger(last_update) or None
        row = {"artist_key": artist_key, "ambiguity_id": ambiguity_id, "album_key": album_key, "album_extra": album_extra, "lfm_cover": cover, "lfm_tags": tags,
               "artist_full": artist_full, "album_full": album_full, "lfm_cover_updated": album_updated, "lfm_tags_updated": album_updated if has_text(tags) else None}
        # several v3 entries can become the same album (e.g. other spelling): the best one is kept, a real entry always replaces a stand-in
        key = (artist_key, album_key, album_extra)
        if key not in real_albums or album_preference(row) < album_preference(albums[key]):
            albums[key] = row
        real_albums.add(key)
        # an edition (e.g. deluxe) also stands in for the album without edition, if that has no entry of its own
        plain = (artist_key, album_key, "")
        if album_extra != "" and plain not in real_albums and (plain not in albums or album_preference(row) < album_preference(albums[plain])):
            albums[plain] = {**row, "album_extra": ""}
        try:
            if (i/n > p/100):
                printProgressBar(i, n, prefix = 'Progress:', suffix = 'Complete', length = 50) ##### 2
                p += 1
        except:
            pass
    printProgressBar(n, n, prefix = 'Progress:', suffix = 'Complete', length = 50)  ################ 3

    i = 0
    p = 1
    n = len(albums)
    print("Filling in album info")
    printProgressBar(0, n, prefix = 'Progress:', suffix = 'Complete', length = 50)
    for key in sorted(albums):
        i += 1
        insert_row(curFm, "info_releases", albums[key])
        try:
            if (i/n > p/100):
                printProgressBar(i, n, prefix = 'Progress:', suffix = 'Complete', length = 50)
                p += 1
        except:
            pass
    conFm.commit()
    printProgressBar(n, n, prefix = 'Progress:', suffix = 'Complete', length = 50)

    # the v3 scrobbles (one table per last.fm name) are read table by table while writing: all at once they would need several GB of memory
    print("Write optimised scrobbles")
    i = 0
    p = 1
    n = sum(curSd.execute(f"SELECT COUNT(*) FROM [{lfm_name}]").fetchone()[0] for lfm_name in scrobble_tables)
    printProgressBar(0, n, prefix = 'Progress:', suffix = 'Complete', length = 50)
    for lfm_name in scrobble_tables:
        for artist_full, album_full, track_full, date_uts in conSd.execute(f"SELECT artist_name, album_name, track_name, date_uts FROM [{lfm_name}]"):
            i += 1
            utc_time      = forceinteger(date_uts)

            artist_key    = compactnamefilter(artist_full,"artist","alias")
            album_key     = compactnamefilter(album_full, "album")
            track_key     = compactnamefilter(track_full, "track")
            album_extra   = getalbumextra(album_full)
            track_extra   = getbracketinfo(track_full or "")
            ambiguity_id  = 0

            curFm.execute("INSERT INTO scrobbles VALUES (?,?,?,?,?,?,?,?,?,?,?)", (lfm_name, utc_time, artist_key, album_key, track_key, ambiguity_id, album_extra, track_extra, artist_full, album_full, track_full))

            try:
                if (i/n > p/100):
                    printProgressBar(i, n, prefix = 'Progress:', suffix = 'Complete', length = 50)
                    p += 1
            except:
                pass
    conFm.commit()
    printProgressBar(n, n, prefix = 'Progress:', suffix = 'Complete', length = 50)

    # the indexes of the bot (FM_INDEXES in cogs/utils/utl_defaults.py), sqlite can't report progress within one index, so the bar moves per index
    print("Indexing fm.db (this may take a while)")
    fm_indexes = [
        '''CREATE INDEX IF NOT EXISTS scrobbles_user_artist_time ON scrobbles (lfm_name, artist_key, utc_time, album_key, track_key)''', # (the time before album/track: graphs and timeframes of an artist or genre without reading rows)
        '''CREATE INDEX IF NOT EXISTS scrobbles_artist      ON scrobbles (artist_key, lfm_name)''',
        '''CREATE INDEX IF NOT EXISTS scrobbles_user_time   ON scrobbles (lfm_name, utc_time)''',
        '''CREATE INDEX IF NOT EXISTS scrobbles_album       ON scrobbles (album_key)''',
        '''CREATE INDEX IF NOT EXISTS scrobbles_track       ON scrobbles (track_key)''',
        '''CREATE INDEX IF NOT EXISTS info_artists_key      ON info_artists (artist_key)''',
        '''CREATE INDEX IF NOT EXISTS info_releases_key     ON info_releases (artist_key, album_key)''',
        '''CREATE INDEX IF NOT EXISTS info_tracks_key       ON info_tracks (artist_key, album_key, track_key)''',
        '''CREATE INDEX IF NOT EXISTS custom_images_key     ON custom_images (artist_key, album_key)''',
    ]
    printProgressBar(0, len(fm_indexes), prefix = 'Progress:', suffix = f'Complete (index 1/{len(fm_indexes)})', length = 50)
    for i, statement in enumerate(fm_indexes, start = 1):
        curFm.execute(statement)
        conFm.commit()
        suffix = 'Complete' + (f' (index {i+1}/{len(fm_indexes)})' if i < len(fm_indexes) else '          ')
        printProgressBar(i, len(fm_indexes), prefix = 'Progress:', suffix = suffix, length = 50)

    ##########################################################################################################################################################
    ###### server-specific
    print("++++ Creating directories")
    servers = []
    curSs.execute("SELECT name FROM sqlite_master WHERE type='table';")
    for table in curSs.fetchall():
        if table[0].startswith("crowns_"):
            server_id = str(table[0]).replace("crowns_", "")
            crowns_artists = [item[0] for item in curSs.execute(f"SELECT artist FROM crowns_{server_id}").fetchall()]
            if len(crowns_artists) > 0:
                servers.append(server_id)
                Path(f"../databases/{server_id}").mkdir(parents=True, exist_ok=True)
    Path(f"../databases/{mainserver_id}").mkdir(parents=True, exist_ok=True)

    print("++++ Creating server specific databases")
    reactionrole_list   = [[item[0],item[1],item[2],item[3],item[4],item[5],item[6],item[7],item[8]] for item in curB.execute("SELECT name, turn, type, msg_id, rankorder, embed_header, embed_text, embed_footer, embed_color FROM reactionrolesettings").fetchall()]
    specialroles_list   = [[item[0],item[1]] for item in curB.execute("SELECT name, role_id FROM specialroles").fetchall()]
    roles_list          = [[item[0],item[1],item[2],item[3],item[4],item[5],item[6]] for item in curRo.execute("SELECT id, name, assignable, category, permissions, color, details FROM roles").fetchall()]
    protections_list    = [[item[0],item[1],item[2],item[3],item[4],item[5]] for item in curRo.execute("SELECT id_type, id, name, ban, kick, mute FROM protections").fetchall()]
    serversettings_list = [[item[0],item[1],item[2],item[3]] for item in curB.execute("SELECT name, value, details, etc FROM serversettings").fetchall()]

    # combine roles, shenanigans, botsettings->reactionrolesettings/serversettings/specialroles (deprecate command_restrictions, moderators?)
    conS = sqlite3.connect(f'../databases/{mainserver_id}/serversettings.db')
    curS = conS.cursor() # create table channels

    print("Copying roles")
    curS.execute('''CREATE TABLE IF NOT EXISTS roles (role_id integer, name text, assignable bool, color integer, category text, emoji text, permissions text)''')
    for item in roles_list:
        role_id     = forceinteger(item[0])
        name        = item[1]
        assignable  = (str(item[2]).lower().strip() == "true")
        category    = str(item[3] or "none").lower() # role categories are case insensitive
        permissions = item[4]
        color       = converthex(str(item[5] or "").replace("#", "0x"))
        emoji       = item[6]
        curS.execute("INSERT INTO roles VALUES (?,?,?,?,?,?,?)", (role_id, name, assignable, color, category, emoji, permissions))

    print("Transfering reaction role settings")
    curS.execute('''CREATE TABLE IF NOT EXISTS reaction_role_settings (role_category text, active bool, radiobutton bool, msg_id integer, rank integer, embed_header text, embed_text text, embed_footer text, embed_color integer, access_wall bool, wall_msg_id integer)''')
    reactionrole_list.sort(key=lambda x: (forceinteger(x[4]) if str(x[4] or "").strip().isdigit() else 999999))
    for i, item in enumerate(reactionrole_list):
        role_category = str(item[0] or "").lower()
        active        = (str(item[1]).lower().strip() == "on")
        radiobutton   = (str(item[2]).lower().strip() in ["radiobutton", "r"])
        msg_id        = forceinteger(item[3])
        rank          = i + 1 # re-numbered without gaps
        embed_header  = item[5] or ""
        embed_text    = item[6] or ""
        embed_footer  = item[7] or ""
        embed_color   = converthex(str(item[8] or "").replace("#", "0x")) if str(item[8] or "").strip() != "" else None
        curS.execute("INSERT INTO reaction_role_settings VALUES (?,?,?,?,?,?,?,?,?,?,?)", (role_category, active, radiobutton, msg_id, rank, embed_header, embed_text, embed_footer, embed_color, False, -1))

    print("Transfering special roles")
    curS.execute('''CREATE TABLE IF NOT EXISTS special_roles (role_key text, role_id integer, role_name text)''')
    specialroles_list.sort(key=lambda x: x[0])
    specialroles_list += [["t1_moderator", -1],["t2_moderator", -1],["t3_moderator", -1],["t4_moderator", -1],["bot_admin", -1]]
    for item in specialroles_list:
        name    = item[0] #.replace("role", "").strip()
        role_id = forceinteger(item[1])
        if role_id == 0:
            role_id = -1
        role_name = ""
        curS.execute("INSERT INTO special_roles VALUES (?,?,?)", (name, role_id, role_name))

    print("Transfering ban/kick/mute protections")
    curS.execute('''CREATE TABLE IF NOT EXISTS protections (id_type text, name text, obj_id integer, ban integer, kick integer, mute integer)''')
    for item in protections_list:
        id_type = item[0]
        obj_id  = forceinteger(item[1])
        name    = item[2]
        enumdict = {"none": 0, "soft": 1, "hard": 2}
        ban     = enumdict.get(str(item[3]).lower().strip(), 0)
        kick    = enumdict.get(str(item[4]).lower().strip(), 0)
        mute    = enumdict.get(str(item[5]).lower().strip(), 0)
        curS.execute("INSERT INTO protections VALUES (?,?,?,?,?,?)", (id_type, name, obj_id, ban, kick, mute))

    curS.execute('''CREATE TABLE IF NOT EXISTS special_channels (channel_key text, channel_id integer, channel_name text)''')
    curS.execute('''CREATE TABLE IF NOT EXISTS notifications (name text, active bool, channel_id integer, channel_name text)''')
    curS.execute('''CREATE TABLE IF NOT EXISTS functionalities (name text, active bool, param_1 text, param_2 text)''')
    channels_list   = []
    notifications   = []
    functionalities = []
    turing_reaction = ""
    turing_msg_id   = ""

    print("Assorting server settings")
    for item in serversettings_list:
        name = item[0]
        val  = item[1]
        det  = item[2]
        etc  = item[3]
        if name.endswith("channel id"):
            if name.startswith("rules"):
                channel_key  = "turing channel"
            else:
                channel_key  = name.replace("channel id", "channel")
            channel_id   = forceinteger(val)
            channels_list.append([channel_key, channel_id])

        elif name.endswith("notification") or name.endswith("reporting"):
            notif_name = name.replace("notification", "").strip()
            active     = (str(val).lower().strip() == "on")
            notifications.append([notif_name, active])

        else:
            if name == "rules first reaction":
                turing_reaction = val
            elif name == "rules message id":
                turing_msg_id = val
            else:
                functionalities.append(item)

    channels_list.sort(key=lambda x: x[0])
    notifications.sort(key=lambda x: x[0])
    functionalities.sort(key=lambda x: x[0])

    print("Transfering channel settings")
    for item in channels_list:
        curS.execute("INSERT INTO special_channels VALUES (?,?,?)", (item[0], item[1], ""))

    print("Transfering notification settings")
    for item in notifications:
        curS.execute("INSERT INTO notifications VALUES (?,?,?,?)", (item[0], item[1], 0, "default"))

    print("Transfering functionality settings")
    for item in functionalities:
        name   = item[0]
        active = (item[1] == "on")
        param1 = item[2]
        param2 = item[3]
        if name == "turing test":
            param1 = turing_reaction
            param2 = turing_msg_id
        curS.execute("INSERT INTO functionalities VALUES (?,?,?,?)", (name, active, param1, param2))

    conS.commit()

    # combine pingterest, crowns
    print("Transfering pingterests")
    conCm = sqlite3.connect(f'../databases/{mainserver_id}/community.db')
    curCm = conCm.cursor()
    curCm.execute('''CREATE TABLE IF NOT EXISTS pingterests (name text, user_id integer, username text, details text)''')
    pingterest_list = [[item[0],item[1],item[2],item[3]] for item in curP.execute("SELECT pingterest, userid, username, details FROM pingterests").fetchall()]
    pingterest_list.sort(key=lambda x: x[0])
    
    for item in pingterest_list:
        name     = item[0]
        user_id  = forceinteger(item[1])
        username = item[2]
        details  = item[3]
        curCm.execute("INSERT INTO pingterests VALUES (?,?,?,?)", (name, user_id, username, details))
    conCm.commit()
    conCm.close()

    print("Transfering shenanigans")
    conSh = sqlite3.connect(f'../databases/{mainserver_id}/shenanigans.db')
    curSh = conSh.cursor()
    curSh.execute('''CREATE TABLE IF NOT EXISTS custom  (custom_id integer, trigger_text text, trigger_type text, response text, response_type text)''')
    curSh.execute('''CREATE TABLE IF NOT EXISTS inspire (quote_id  integer, quote text, author text, link text)''')
    curSh.execute('''CREATE TABLE IF NOT EXISTS mrec    (mrec_id   integer, subcommand text, alias text, link text)''')
    curSh.execute('''CREATE TABLE IF NOT EXISTS sudo    (sudo_id   integer, command text, response1 text, response2 text)''')

    custom_shenanigan_list  = [(forceinteger(item[0]),item[1],item[2],item[3],item[4]) for item in curSz.execute("SELECT custom_id, trigger_text, trigger_type, response, response_type FROM custom").fetchall()]
    inspire_shenanigan_list = [(forceinteger(item[0]),item[1],item[2],item[3]) for item in curSz.execute("SELECT quote_id, quote, author, link FROM inspire").fetchall()]
    mrec_shenanigan_list    = [(forceinteger(item[0]),item[1],item[2],item[3]) for item in curSz.execute("SELECT mrec_id, subcommand, alias, link FROM mrec").fetchall()]
    sudo_columns            = [item[1] for item in curSz.execute("PRAGMA table_info(sudo)").fetchall()]
    sudo_id_column          = "sudo_id" if "sudo_id" in sudo_columns else "rowid" # older v3 sudo tables have no id column
    sudo_shenanigan_list    = [(forceinteger(item[0]),item[1],item[2],item[3]) for item in curSz.execute(f"SELECT {sudo_id_column}, command, response1, response2 FROM sudo").fetchall()]

    for item in custom_shenanigan_list:
        curSh.execute("INSERT INTO custom VALUES (?,?,?,?,?)", item)

    for item in inspire_shenanigan_list:
        curSh.execute("INSERT INTO inspire VALUES (?,?,?,?)", item)

    for item in mrec_shenanigan_list:
        curSh.execute("INSERT INTO mrec VALUES (?,?,?,?)", item)

    for item in sudo_shenanigan_list:
        curSh.execute("INSERT INTO sudo VALUES (?,?,?,?)", item)

    conSh.commit()

    ######################################################################

    conT.commit()

    print("Transfering scrobble crowns")
    for server_id in servers:
        print(f"--server: {server_id}")
        tablename = f"crowns_{server_id}"
        conCm = sqlite3.connect(f'../databases/{server_id}/community.db')
        curCm = conCm.cursor()
        crowns_list = [[item[0],item[1],item[2],item[3]] for item in curSs.execute(f"SELECT artist, crown_holder, discord_name, playcount FROM {tablename}").fetchall()]
        curCm.execute('''CREATE TABLE IF NOT EXISTS scrobble_crowns (artist_full text, artist_key text, crown_holder text, discord_name text, playcount integer, details text)''')
        curCm.execute('''CREATE TABLE IF NOT EXISTS pingterests (name text, user_id integer, username text, details text)''')
        for item in crowns_list:
            artist_full  = item[0]
            artist_key   = compactnamefilter(artist_full,"artist","alias")
            crown_holder = item[1] 
            discord_name = item[2] 
            playcount    = forceinteger(item[3])
            details      = "transfer"
            curCm.execute("INSERT INTO scrobble_crowns VALUES (?,?,?,?,?,?)", (artist_full, artist_key, crown_holder, discord_name, playcount, details))
        conCm.commit()
        conCm.close()


    print("----      ----")

print("END.")
#########################
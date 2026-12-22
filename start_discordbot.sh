#!/bin/bash
# starts the bot (via cron: daily and @reboot): reboot messenger, stop the old bot, start the new one
# optionally the console output of both goes into log files in logs/, see 'Console output' in documentation.md
#   .env  log_period    = month (or on) | day | <number of days>: write log files (default: off, no log files)
#   .env  log_keep_days = <number>: delete log files not written to for longer than that (default: keep forever)



# value of a .env entry ('key = value', spaces and Windows line endings removed), empty if not set
env_value() {
    grep -E "^[[:space:]]*$1[[:space:]]*=" .env 2>/dev/null | head -n 1 | cut -d= -f2- | tr -d ' \t\r'
}



# log file for the given period setting and local date (YYYY-MM-DD), empty if logging is off (missing, 'off' or invalid value)
# periods of x days are counted from Monday 2000-01-03 (day 10959 since 1970), so they don't move with restarts: 7 = Monday to Sunday
log_file_name() {
    local period="${1,,}" today="$2"
    case "$period" in
        month|on|true|yes) echo "logs/${today:0:7}.txt" ;;
        day)               echo "logs/$today.txt" ;;
        *)
            if [[ "$period" =~ ^[0-9]+$ ]] && (( 10#$period > 0 )); then
                period=$(( 10#$period ))
                if (( period == 1 )); then echo "logs/$today.txt"; return; fi
                local day start
                day=$(( $(date -u -d "$today" +%s) / 86400 ))
                start=$(( day - (day - 10959) % period ))
                echo "logs/$(date -u -d "@$(( start * 86400 ))" +%Y-%m-%d)_to_$(date -u -d "@$(( (start + period - 1) * 86400 ))" +%Y-%m-%d).txt"
            fi
            ;;
    esac
}



# deletes log files not written to for more than the given number of days (nothing if empty, 0 or not a number)
clean_up_logs() {
    local keep="$1"
    if [[ "$keep" =~ ^[0-9]+$ ]] && (( 10#$keep > 0 )); then
        find logs -maxdepth 1 -type f -name '*.txt' -mtime +"$(( 10#$keep ))" -delete 2>/dev/null
    fi
}



# runs the command, its output appended to the log file (if logging is on)
logged() {
    if [ -n "$LOGFILE" ]; then
        "$@" >> "$LOGFILE" 2>&1
    else
        "$@"
    fi
}



# (the functions above can be sourced for tests without starting anything)
if [[ "${BASH_SOURCE[0]}" == "$0" ]]; then
    source ~/.bashrc
    BASEDIR=$(dirname "$0")
    cd "$BASEDIR"
    # use the virtual environment's python if there is one, else the system python
    PYTHON="$HOME/.env/bin/python"
    [ -x "$PYTHON" ] || PYTHON=/usr/bin/python3

    LOGFILE=$(log_file_name "$(env_value log_period)" "$(date +%Y-%m-%d)")
    [ -n "$LOGFILE" ] && mkdir -p logs
    clean_up_logs "$(env_value log_keep_days)" # (also with logging switched off again)

    # -u: unbuffered, otherwise the last lines before 'pkill -9' would be lost
    logged echo "===== $(date '+%Y-%m-%d %H:%M:%S') restart: reboot messenger ====="
    logged "$PYTHON" -u "$BASEDIR/other/reboot_messenger.py"
    pkill -9 -f mdmbot.py
    sleep 10
    logged echo "===== $(date '+%Y-%m-%d %H:%M:%S') bot start ====="
    logged "$PYTHON" -u "$BASEDIR/mdmbot.py"
fi

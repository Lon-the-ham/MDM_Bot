# MDM_Bot

This discord bot is meant for actively moderating your servers and providing additional QoL features that you can also use on other servers. Host it on your own device or web service to have full control over your discord server moderation without having to rely on proprietary bots with undisclosed source code.

One server is your main server (where the bot is set up), but you can enable moderation on as many other servers as you like. On servers without moderation the bot just provides its QoL features (music, reminders, utility commands etc).

The main difference to other discord bots is that you can host multiple instances of this app on multiple devices and switch between them in case one instance/device has connection issues or breaks etc, but of course you can still use this bot just with one instance on one device like most other discord applications. For more information what's all possible with this bot read the documentation.md. Additionally, this bot responds to prefix commands instead of slash commands like the bots from the good 'ol times.

---

# How to setup this bot on your raspberry pi:

The description in the following assumes you use Ubuntu (or the Ubuntu console for Windows) on your PC. The steps should be the same on other terminals, but the commands might be called differently.

### First time pi installs:

After you had the raspberry pi imager configure the SD card and you successfully connected it to your wifi, ssh into your raspi and use the update commands to update your system and python to the latest version by using these commands in your console:

> sudo apt-get update

> sudo apt-get upgrade

> sudo apt install python3-pip

### Install packages:

All python packages the application uses are listed in `requirements.txt`. After you got the code onto your device (see below), change directory into the folder containing `requirements.txt` and use

> pip install -r requirements.txt

In case the install fails due to "environment is externally managed", you can run the command with an additional "--break-system-packages" behind, i.e. `pip install -r requirements.txt --break-system-packages`.

Only the first 5 packages in that file are required. All others are optional: if one of them is missing (or fails to install on your device), only the respective feature is turned off and the rest of the bot works as usual. The file says which package is needed for which feature, so you can also remove the lines of features you don't want before installing.

Some features additionally need packages of your system:

> sudo apt install ffmpeg

(needed for the race chart videos and for converting youtube downloads to mp3)

> sudo apt-get install libopenblas-dev

(on raspberry pis pandas may need this, pandas is used for the race charts)


### Create a discord application

Visit https://discord.com/developers/applications and create an account for your application. Make sure to note down the `application ID` as well as the `token` somewhere, you will need them later. Also make sure to disable the check on "Public Bot", while enabling all "Privileged Gateway Intents", i.e. enable all 3: Presence Intent, Server Members Intent, Message Content Intent.

While you're on the developer portal you can also add your new bot to the servers you want to have it on. Make sure that the bot has all necessary permissions to be able to do what it needs to do (basically all permissions on the servers you want it to moderate, and standard read/write/react permissions on servers it's just for its QoL features). You CAN use this app JUST for its QoL features, but it still needs a place where you can set it up and configure it, so you'd need to designate some discord server as your main server anyway (possibly just a private one just for yourself) then. Note your main server's `server ID` down, as well as the `channel ID` for the channel the bot should send notifications to (or be configured in), and your own discord `user ID`.

### Get the code onto your device

Download the latest release version of this bot and extract the files (while preserving the folder structure) into some directory of your choice on your raspberry pi, e.g. `home/bots/MDM_Bot/`. Now you need to create an environment file called `.env` (that's the entire name) in the same folder that contains `mdmbot.py` and `start_discordbot.sh`. And add the following 8 lines

> application_id = `application ID`
>
> bot_instance = 1
>
> discord_token = `token`
>
> prefix = -
>
> guild_id = `server ID`
>
> bot_channel_id = `channel ID`
>
> host_user_id = `user ID`
>
> reboot = none

where you insert the IDs and the token you wrote down earlier. The prefix can be any command prefix of your choice, we personally use a hyphen. The bot_instance number is only really important if you want to host this on multiple devices, just choose "1" for the first device, "2" for the second (if there is one) and so on. Every instance needs a different number, it's the number you later switch to it with (e.g. `-switch 2`). The host_user_id is the discord user ID of the person hosting the bot (probably you): the host can use the host settings and is always a bot master (bot masters can change bot-wide settings, switch instances and enable moderation on servers). For reboot you can just put "none" for now (or leave this line out entirely), we will come back to this later.

Optionally you can add the line `debug = on` to get detailed output in the console (start-up steps etc.) when something doesn't work as expected. Without it the console only shows which commands and events the bot handles, the scrobble updates, and errors in commands and background tasks (with their details).

If everything is set in place changing directory (e.g. with `cd home/bots/MDM_Bot/`) to the folder containing `mdmbot.py` you should be able to start the bot locally by using the command

> python3 mdmbot.py

On start the bot creates all databases it needs (in the folder `databases`) by itself. When the bot successfully logged in, it will send a message to the bot_channel you provided in the `.env` file.
(Use CTRL+C in your console to halt the script.)

### Let the device run the app automatically

The next step is to let your raspberry pi run the application on its own. For that you first need to change some permissions on the shell files, so change directory into the folder containing `mdmbot.py` and use

> chmod +x start_discordbot.sh

and perhaps also

> chmod +x stop_bot.sh

but that latter one is optional. Now test if the bot starts running if you use the command

> ./start_discordbot.sh

If this doesn't work you may need to run the command

> sed -i -e 's/\r$//' start_discordbot.sh

and also

> sed -i -e 's/\r$//' stop_bot.sh

Now you should be able to start the bot using the shell script. (When the cronjob below starts the bot, its console output isn't shown anywhere. If you want to check it later, e.g. for errors, add the line `log_period = month` to your `.env` file: then the script writes the output into log files in the folder `logs`, one per month, e.g. `logs/2026-12.txt`. See "Console output" in the documentation for other periods and for deleting old log files.)
Next we will set up a cronjob, basically a recurring task that the raspberry pi will do. For that use command

> sudo nano /etc/crontab

and it should open the crontab file. There you can write two lines at the bottom of the file

> 6  5    * * *   pi    /home/pi/bots/MDM_Bot/start_discordbot.sh
>
> @reboot pi    sleep 10;  /home/pi/bots/MDM_Bot/start_discordbot.sh

Just make sure the path matches the path the file has in your case and replace the "pi" with whatever name you gave your device (per default it's usually "pi" though).

The first line will restart the bot every day at 5:06 AM (device's local time), and the second line will restart the bot when you start your device. You can ofc change the time it updates or even change it to "only restarting once a week" or something, but we recommend restarting the script every once in a while in case the device loses connection and is unable to reconnect afterwards or for whatever other issues may happen.

(Remember the "reboot" part in the `.env` file? You *can* put your chosen daily reboot time in the form `HH:MM Country/City` (as in pytz) in the place of "none". This will stop certain background tasks and commands from executing when they are too close to the reboot time, for data safety reasons. At the moment this only affects scrobble updates related to the last.fm features. If you don't use those, you can just leave the "none" in the `.env`-file. If you use them, you can probably still ignore this without much problems? It is just a safety mechanism just in case! You can also change it later within discord via `-hostsetting reboot time`.)

If all that is done you can un- and replug your device and the app should get going!

### Last steps

Now that your raspberry is setup successfully, the only remaining thing is to configure the application itself within discord.

IMPORTANT: A new instance starts as inactive, i.e. it only responds to a few administrative commands. Use `-switch 1` (or whatever number you gave it as bot_instance) on your main server to set it to active.

Then you can use `-setup` if you want to be guided through a few of the bigger moderation settings, or just use `-set` to see what kinds of settings you can adapt manually. To moderate another server as well, use `-moderation on` on that server (needs bot master permissions). The documentation.md may help you with all the features this application provides and deciding which ones you want to enable/disable.

---

# Upgrading from version 3

Version 4 uses a new database structure. To keep your data (settings, roles, reminders, memos, last.fm accounts, scrobbles, crowns etc), the script `other/transfer_v3_to_v4.py` transfers your v3 databases:

1. Stop the bot (e.g. with `./stop_bot.sh`).
2. Copy all `.db` files of your v3 `databases` folder into `other/old_v3_databases/` (they are only read, never changed).
3. Change directory into the `other` folder and run `python3 transfer_v3_to_v4.py` (or run `other/start_transfer.sh` from the bot's folder).

The script first saves a zip of your current v4 databases (if there are any) in `other/backup/`, then removes them and writes the new ones from your v3 data. Depending on the amount of scrobbles this can take a while. Afterwards start the bot as usual and use `-reloaddbs` once, so that the name aliases count for all scrobbles.

---

Note: We are updating this application every now and then, so if you want the new features and bug fixes you may want to update the .py files on your device every now and then as well. Just make sure to preserve the database folder containing all your server/user specific information and the `.env` file, everything else can then be replaced. Missing tables and settings of new features are added automatically when the bot starts.

from   discord.ext                   import commands
from   cogs.utils.utl_checks         import ComCheckUtils        as utl_c
from   cogs.general.fnc_messaging    import MessagingFunctions   as fnc_msg
from   cogs.general.fnc_roll         import RollFunctions        as fnc_rll
from   cogs.general.fnc_translation  import TranslationFunctions as fnc_trl
from   cogs.general.fnc_conversion   import ConversionFunctions  as fnc_con
from   cogs.general.fnc_reminders    import ReminderFunctions    as fnc_rem
from   cogs.general.fnc_server_tools import ServerToolFunctions  as fnc_srv
from   cogs.general.fnc_location     import LocationFunctions    as fnc_loc
from   cogs.general.fnc_websearch    import WebSearchFunctions   as fnc_web
from   cogs.general.fnc_gpt          import GPTFunctions         as fnc_gpt

# COG for broad utility features



class General_Utility(commands.Cog):
    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot



    def cog_check(self, ctx) -> bool:
        # every command of this cog only runs on the active instance
        return utl_c.check_is_active(ctx)



    #########################################################################################################
    ##                                          messaging                                                  ##
    #########################################################################################################



    @commands.command(name='say', aliases = ['msg'])
    @commands.guild_only()
    @commands.has_permissions(manage_guild=True)
    async def _say(self, ctx: commands.Context, *, args: str = ""):
        """🔒 Messages given text

        Write `<prefix>say <channel name> <message>` to send an embedded message to this channel.
        Use `<prefix>say <channel name> [<header>] <message>` to give it a title as well.
        """
        await fnc_msg.say(ctx, args)



    @commands.command(name='react', aliases = ['reaction', 'reactions'])
    @commands.guild_only()
    @commands.has_permissions(manage_guild=True)
    async def _react(self, ctx: commands.Context, *, args: str = ""):
        """🔒 Add reactions

        Write `<prefix>react <channel> <message id> <reactions>` to add reactions to a message.
        """
        await fnc_msg.react(ctx, args.split())



    @commands.command(name='quickpoll', aliases = ['qp'])
    async def _qp(self, ctx: commands.Context, *, args: str = ""):
        """Quickpoll

        Default adds 2 reacts: yes/no.
        With `<prefix>qp <question> options: <list of things separated by commas>` you can create an embed with up to 20 options.

        (🔒 By making the 1st argument a #channel mention you can send it over to that channel.)
        """
        await fnc_msg.quickpoll(ctx, args.split())



    #########################################################################################################
    ##                                            roll                                                     ##
    #########################################################################################################



    @commands.command(name='roll', aliases = ['rng', 'die', 'random', 'dice', 'choose'])
    async def _dice(self, ctx: commands.Context, *, args: str = ""):
        """RNG command

        `<prefix>roll 20`: random number from 1 to 20 (without argument 1 to 6)
        `<prefix>roll pizza; sushi; tacos`: picks one option
        `<prefix>roll bl`: random item from your backlog
        `<prefix>roll 2D6+3`: dice rolls, e.g. `4D6k3` keeps the 3 highest, `1D20+5 Initiative` adds a label

        Many more dice modifiers (exploding, rerolls, successes, Fate dice, ...) are in the command reference.
        """
        await fnc_rll.roll(ctx, args.split())



    #########################################################################################################
    ##                                          translate                                                  ##
    #########################################################################################################



    @commands.command(name="translate", aliases = ["tr", "trans"])
    async def _translate(self, ctx, *, args: str = ""):
        """Translate

        `<prefix>tr <language code> <text>`, e.g. `<prefix>tr de good morning`
        `<prefix>tr from <language> to <language> <text>` to set the source language too.
        """
        await fnc_trl.translate(ctx, args, False)



    @commands.command(name="trx", aliases = ["translatex"])
    async def _translate_x(self, ctx, *, args: str = ""):
        """㊙️ Translate (with detection info)

        Translates a word or sentence, first argument must be the destination language code.

        If GoogleTranslate is enabled, you can use `<prefix>languages` to see which languages are supported.
        If not the command will use LibreTranslate instead.
        """
        await fnc_trl.translate(ctx, args, True)



    @commands.command(name="ltr", aliases = ["libretranslate", "ltranslate"])
    async def _libretranslate(self, ctx, *, args: str = ""):
        """㊙️ Translates using LibreTranslate

        Use `<prefix>ltrx` to also get information about the detected language of your query and the translator's confidence.
        """
        await fnc_trl.libre_translate(ctx, args, False)



    @commands.command(name="ltrx", aliases = ["libretranslatex", "ltranslatex"])
    async def _libretranslatex(self, ctx, *, args: str = ""):
        """㊙️ Translates using LibreTranslate (with detection info)
        """
        await fnc_trl.libre_translate(ctx, args, True)



    @commands.command(name='languages', aliases = ['language'])
    @commands.check(fnc_trl.check_googletrans_enabled)
    async def _translate_languages(self, ctx):
        """list of supported translation languages

        (`<prefix>tr languages` shows it as well)
        """
        await fnc_trl.show_language_list(ctx)



    #########################################################################################################
    ##                                          conversion                                                 ##
    #########################################################################################################



    @commands.command(name='convert', aliases = ['con','conv'])
    async def _convert(self, ctx, *, args: str = ""):
        """Converts units

        `<prefix>con 75F`, `<prefix>con 180 cm`, `<prefix>con 5'11`, `<prefix>con 10 pounds`: converts to the metric/imperial counterpart
        `<prefix>con 100 USD to EUR, CHF`: currencies (without "to": USD, EUR, GBP and JPY)

        Supports temperature, length, speed, weight, volume, area, time and currencies (see `<prefix>currencies`).
        """
        await fnc_con.convert(ctx, args.split())



    @commands.command(name='currencies', aliases = ['supportedcurrencies'])
    async def _supportedcurrencies(self, ctx):
        """Shows the supported currencies for exchangerate conversion"""
        await fnc_con.supported_currencies(ctx)



    #########################################################################################################
    ##                                          reminders                                                  ##
    #########################################################################################################



    @commands.group(name="remind", aliases = ["remindme"], invoke_without_command=True, case_insensitive=True)
    @commands.guild_only()
    async def _remind(self, ctx, *, args: str = ""):
        """Sets a reminder

        `<prefix>remind in 5 hours <text>` or `<prefix>remind 1.5h <text>`
        `<prefix>remind at <UNIX timestamp> <text>`

        `<prefix>reminders` shows and removes your reminders.
        With manage server permission `<prefix>remind <@user> in 5 hours <text>` reminds someone else.
        """
        await fnc_rem.remind(ctx, args)



    @_remind.command(name="recurring", aliases = ["repeating", "recurringly", "repeatingly", "repeatedly"])
    @commands.guild_only()
    @commands.has_permissions(manage_guild=True)
    async def _remind_recurring(self, ctx, *, args: str = ""):
        """🔒 set a recurring reminder

        `<prefix>remind recurring <first time> ;; <interval> ;; <channel> ;; <title> ;; <text>`
        first time as UNIX timestamp, interval e.g. `weekly`, `monthly on 17th` or `every 30 days`, only those two are needed.
        e.g. `<prefix>remind recurring 2023668360 ;; weekly ;; ;; ;; weekly reminder text`

        More arguments (links, thumbnail, pings, emoji) are in the command reference.
        """
        await fnc_rem.remind_recurring(ctx, args)



    @commands.group(name="reminders", aliases = ["reminder"], invoke_without_command=True, case_insensitive=True)
    @commands.guild_only()
    async def _reminders(self, ctx):
        """Show the reminders you have in this channel

        `<prefix>reminders remove <id>` removes one, `<prefix>reminders all` shows those of all channels.
        """
        await fnc_rem.list_channel(ctx)



    @_reminders.command(name="remove", aliases = ["delete"])
    @commands.guild_only()
    async def _reminders_remove(self, ctx, *, args: str = ""):
        """Remove reminder given by id number

        Users with manage server permission can also remove recurring reminders of this server (IDs starting with R).
        """
        await fnc_rem.remove(ctx, args.split())



    @_reminders.command(name="all", aliases = ["allchannels", "every", "everywhere"])
    @commands.guild_only()
    async def _reminders_allchannels(self, ctx):
        """Show your reminders in ALL channels of this server
        """
        await fnc_rem.list_server(ctx)



    @_reminders.command(name="recurring", aliases = ["allrecurring"])
    @commands.guild_only()
    @commands.has_permissions(manage_guild=True)
    async def _reminders_recurring(self, ctx):
        """🔒 Show all recurring reminders on this server
        """
        await fnc_rem.list_recurring(ctx)



    #########################################################################################################
    ##                                         server tools                                                ##
    #########################################################################################################



    @commands.command(name="selfmute", aliases = ["selftimeout"])
    @commands.guild_only()
    @commands.check(utl_c.check_is_moderated_server)
    async def _selfmute(self, ctx, *, args: str = ""):
        """Mutes you for given amount of time

        e.g. `<prefix>selfmute 2 hours`
        """
        await fnc_srv.selfmute(ctx, args)



    @commands.command(name='threads', aliases = ['thread'])
    @commands.guild_only()
    async def _threadsinfo(self, ctx: commands.Context, *, args: str = ""):
        """Shows the open threads for each publicly readable channel of a server.

        Provide channel id, name or mention as argument to get a list of all threads of that channel.
        Provide argument `a` to get an alphabetical list of all open threads of public channels.
        🔒 Provide argument `mod` to get all open threads for non-publicly readable channels (needs manage server permission).
        """
        await fnc_srv.threads(ctx, args.split())



    #########################################################################################################
    ##                                    location: time and weather                                       ##
    #########################################################################################################



    @commands.group(name="timezone", aliases = ["time","tz"], invoke_without_command=True, case_insensitive=True)
    async def _timezone_by_location(self, ctx, *, args: str = ""):
        """Show time of given location

        Give argument `<city>` or `<city>, <country>` or `<city>, <state>, <country>`.
        You can also use `<zip code>, <country>`

        You can also set your location with `<prefix>tz set <location>` and remove it with `<prefix>tz remove`.
        """
        await fnc_loc.timezone(ctx, args)



    @commands.group(name="weather", aliases = ["we","wth", "ww"], invoke_without_command=True, case_insensitive=True)
    async def _weather_by_location(self, ctx, *, args: str = ""):
        """Show weather of given location

        Give argument `<city>` or `<city>, <country>` or `<city>, <state>, <country>`.
        You can also use `<zip code>, <country>`

        You can also set your location with `<prefix>we set <location>` and remove it with `<prefix>we remove`.
        """
        await fnc_loc.weather(ctx, args, False)



    @commands.command(name="weatherforecast", aliases = ["wf"])
    async def _weatherforecast_by_location(self, ctx, *, args: str = ""):
        """Show weather forecast of given location

        Give argument `<city>` or `<city>, <country>` or `<city>, <state>, <country>`.
        You can also use `<zip code>, <country>`

        You can also set your location with `<prefix>we set <location>` and remove it with `<prefix>we remove`.
        """
        await fnc_loc.weather(ctx, args, True)



    @_weather_by_location.command(name="set")
    async def _set_location_w(self, ctx, *, args: str = ""):
        """Set location for weather and timezone command"""
        await fnc_loc.set_location(ctx, args)



    @_timezone_by_location.command(name="set")
    async def _set_location_t(self, ctx, *, args: str = ""):
        """Set location for weather and timezone command"""
        await fnc_loc.set_location(ctx, args)



    @_weather_by_location.command(name="remove")
    async def _remove_location_w(self, ctx):
        """Remove location for weather and timezone command"""
        await fnc_loc.remove_location(ctx)



    @_timezone_by_location.command(name="remove")
    async def _remove_location_t(self, ctx):
        """Remove location for weather and timezone command"""
        await fnc_loc.remove_location(ctx)



    #########################################################################################################
    ##                                         web search                                                  ##
    #########################################################################################################



    @commands.command(name='img', aliases = ['image'])
    async def _imagesearch(self, ctx: commands.Context, *, args: str = ""):
        """Google image search

        (the API allows only 100 queries per day)
        """
        await fnc_web.image_search(ctx, args)



    @commands.command(name='calc', aliases = ['calculate', "wolframalpha", "woa", "query", "tellme", "mirrormirroronthewall"])
    async def _calculate(self, ctx: commands.Context, *, args: str = ""):
        """Computation via WolframAlpha

        This command can be used to make simple calculations, but also to query other things that WolframAlpha can handle such as "How far is Tokyo from Osaka".
        """
        await fnc_web.calculate(ctx, args)



    @commands.command(name='gpt', aliases = ['chatgpt'])
    @commands.check(fnc_gpt.check_gpt_enabled)
    async def _gpt_query(self, ctx: commands.Context, *, args: str = ""):
        """Query Chat GPT

        Note that this command makes an OpenAI query without any information about the user that the bot otherwise has.
        Previous conversation is only included if the bot master turned context on (then your GPT queries and answers of the past day in this channel, and a message you reply to).
        """
        await fnc_gpt.gpt(ctx, args)



    @commands.command(name='gptset', aliases = ['setgpt'])
    @commands.check(utl_c.check_is_bot_master)
    @commands.check(fnc_gpt.check_gpt_enabled)
    async def _setgpt(self, ctx: commands.Context, *, args: str = ""):
        """🔒 GPT settings of bot (for all servers)

        Use arg `context` with `on` or `off` to enable/disable context messages.
        Use arg `systemrole` to set "personality" of the AI respondent.
        Use arg `model` to set the OpenAI model.

        Use without argument to see settings.
        """
        await fnc_gpt.gpt_settings(ctx, args)



    @commands.command(name='wiki', aliases = ['wikipedia'])
    async def _wikipedia(self, ctx: commands.Context, *, args: str = ""):
        """Queries wikipedia for information

        Shows the beginning of the Wikipedia article with that title (English Wikipedia, Japanese for Japanese queries).
        """
        await fnc_web.wikipedia(ctx, args)



async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(General_Utility(bot))

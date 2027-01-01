import asyncio
import csv
import discord
import io
import sqlite3

from cogs.utils.utl_general  import GeneralUtils        as utl_g
from cogs.utils.utl_pages    import FIRST, BACK, FORWARD, LAST
from cogs.utils.utl_simple   import SimpleUtils         as utl_s
from cogs.utils.utl_trans    import TransformationUtils as utl_t

CONFIRM_EMOJI = "✅"
CANCEL_EMOJI  = "❌"

# discord error 60003: the server requires 2FA for moderator actions (Server Settings > Safety Setup) and the account owning the bot application has none
# affects everything needing manage roles/messages/channels/threads/server, kick, ban or timeout members, every such action fails the same way
MFA_ERROR_CODE  = 60003
MFA_EXPLANATION = ("Discord requires two-factor authentication for this (error 60003): the server requires 2FA for moderator actions, "
                   "but the account that owns this bot's application (Discord Developer Portal, for a team: the team owner) has none. "
                   "Enable 2FA on that account, no restart needed.")
MFA_REPORT_INTERVAL = 6*60*60 # seconds between botspam notifications per server (events like reaction roles would fail again and again)
MFA_REPORTED = {} # server id -> time of the last notification
STATUS_ACTIVITIES = {"c": (discord.ActivityType.competing, "COMPETING IN"), "l": (discord.ActivityType.listening, "LISTENING TO"),
                     "p": (discord.ActivityType.playing, "PLAYING"), "w": (discord.ActivityType.watching, "WATCHING")}
STREAM_URL        = "https://www.twitch.tv/mdmbot/home"



class DiscordUtils():

    #########################################################################################################
    ##                                       servers, members, roles                                       ##
    #########################################################################################################


    async def get_server(bot, guild_id = None):
        if guild_id is None:
            guild_id = bot.main_guild_id
        server = bot.get_guild(guild_id)
        if server is None:
            server = await bot.fetch_guild(guild_id)
        return server



    def find_text_channel(server, arg: str):
        """text channel of given server by mention, ID or name (also written as #name), None if not found"""
        if server is None:
            return None
        arg = arg.lower().strip()
        for channel in server.text_channels:
            if arg in [f"<#{channel.id}>", str(channel.id)]:
                return channel
        for channel in server.text_channels:
            if str(channel.name).lower() == arg.removeprefix("#"):
                return channel
        return None



    def fetch_member_and_colour(ctx, args: list[str]):
        """first mentioned member (via mention or ID) or the author, their colour and the remaining arguments
        (further mentioned members and mentions of non-members are left out, a bare ID of a non-member stays an argument)"""
        member    = None
        rest_list = []
        for arg in args:
            arg_clean = utl_t.clean_text(arg)
            user_id   = utl_s.user_id(arg_clean, plain=len(arg_clean) >= 17)
            other     = ctx.guild.get_member(user_id) if (ctx.guild is not None and user_id is not None) else None

            if other is not None:
                member = member or other
            elif not arg_clean.startswith("<@"):
                rest_list.append(arg_clean)

        if member is None:
            member = ctx.author

        try:
            colour = member.color
        except Exception:
            colour = 0xffffff

        return member, colour, rest_list



    def get_reference_role(bot, server):
        """baseline role for 'public' permissions: on moderated servers the verified role (access wall on) or community role (access wall off), otherwise @everyone"""
        if bot.is_moderated_server(server.id):
            role = DiscordUtils.get_special_role(server, "verified role" if utl_g.functionality_enabled(server.id, "access wall") else "community role")
            if role is not None:
                return role
        return server.default_role



    def get_special_role(server, role_key: str):
        """role saved in the server settings (e.g. bot display role, timeout role), None if not set or not found"""
        role_id = utl_g.get_db_role_id(server.id, role_key)
        return server.get_role(role_id) if role_id is not None else None



    def is_fixed_role(role) -> bool:
        """roles that cannot be removed by the bot: @everyone, booster role, integration/bot roles"""
        return role.is_default() or role.managed or role.is_premium_subscriber()



    def has_only_role(member, role) -> bool:
        """True if role is the member's only role apart from fixed ones: that's how the bot leaves muted and inactive members
        (mods who give themselves every role are neither), False if role is None"""
        return role is not None and role in member.roles and all(other == role or DiscordUtils.is_fixed_role(other) for other in member.roles)



    def get_special_channel(server, channel_key: str):
        """channel saved in the server settings (e.g. botspam channel, general channel), None if not set or not found"""
        channel_id = utl_g.get_db_channel_id(server.id, channel_key)
        return server.get_channel(channel_id) if channel_id is not None else None



    #########################################################################################################
    ##                                           message sending                                           ##
    #########################################################################################################


    async def safe_reply(ctx, content: str = None, **kwargs) -> discord.Message:
        """like ctx.reply (without pinging the author unless mention_author=True is given), but if the command message
        was deleted in the meantime the message is sent to the channel without reference instead of failing with 'Unknown message'"""
        kwargs.setdefault("mention_author", False)
        reference = ctx.message.to_reference(fail_if_not_exists=False)
        return await ctx.send(content, reference=reference, **kwargs)



    async def reply_to(message: discord.Message, content: str = None, fallback: bool = True, **kwargs):
        """like message.reply (without pinging the author unless mention_author=True is given) for any message (e.g. outside commands)
        if the message was deleted in the meantime: fallback sends to its channel without reference, otherwise nothing is sent and None returned"""
        kwargs.setdefault("mention_author", False)
        if fallback:
            return await message.channel.send(content, reference=message.to_reference(fail_if_not_exists=False), **kwargs)
        try:
            return await message.reply(content, **kwargs)
        except discord.HTTPException as e:
            if e.code == 50035 and "message_reference" in str(e): # (Invalid Form Body, In message_reference: Unknown message)
                return None
            raise



    async def bot_channel(bot):
        """the bot channel (bot_channel_id in .env), fetched if it isn't cached"""
        return bot.get_channel(bot.bot_channel_id) or await bot.fetch_channel(bot.bot_channel_id)



    async def notification_send(bot, server_id: int, title: str, text: str) -> None:
        """sends notification to the botspam channel of the given (moderated) server,
        falls back to the bot channel for server_id None/0 or if no such channel is set"""
        footer  = ""
        channel = None
        if server_id is not None and server_id > 0:
            server  = bot.get_guild(server_id)
            channel = DiscordUtils.get_special_channel(server, "botspam channel") if server is not None else None
            if channel is None:
                utl_s.debug(f"Error (utl_d.notification_send): botspam channel not set or not found for server with ID {server_id}.")
                footer = f"Error: This message was supposed to be sent to the botspam channel of server with ID {server_id}."

        if channel is None:
            channel = await DiscordUtils.bot_channel(bot)
        await DiscordUtils.send_embed_message(channel, title, text, footer, None)



    async def send_error(bot, server_id, error, info = None):
        """always sent (not limited like report_mfa_error): for errors of actions someone just started"""
        detail = DiscordUtils.error_text(error) if DiscordUtils.is_mfa_error(error) else f"`{error}`"
        await DiscordUtils.notification_send(bot, server_id, "⚠️ Error", f"{info or 'An error occurred'}: {detail}")



    #########################################################################################################
    ##                                   2FA requirement (error 60003)                                     ##
    #########################################################################################################


    def is_mfa_error(error) -> bool:
        """whether discord refused an action because the bot owner's account has no 2FA (see MFA_EXPLANATION)
        (also for errors wrapped by the command framework, CommandInvokeError.original)"""
        error = getattr(error, "original", error)
        return getattr(error, "code", None) == MFA_ERROR_CODE or f"error code: {MFA_ERROR_CODE}" in str(error)



    def error_text(error) -> str:
        """text of an error for messages: the explanation for the 2FA requirement, otherwise the error itself"""
        return MFA_EXPLANATION if DiscordUtils.is_mfa_error(error) else str(error)



    async def report_mfa_error(bot, server_id, info: str = None) -> None:
        """notification about the missing 2FA in the botspam channel, at most every MFA_REPORT_INTERVAL per server
        for failures that can repeat often and nobody sees otherwise: reaction roles, letmeout
        (failures that name a member and need a manual follow-up, e.g. joins, turing test, unmuting, send their own notification with error_text every time)"""
        key = server_id or 0
        now = utl_s.utcnow()
        if now - MFA_REPORTED.get(key, 0) < MFA_REPORT_INTERVAL:
            return
        MFA_REPORTED[key] = now
        text = f"{info}:\n{MFA_EXPLANATION}" if info else MFA_EXPLANATION
        try:
            await DiscordUtils.notification_send(bot, server_id, "⚠️ Two-factor authentication needed", text + "\n\n-# Until then, all moderator actions of the bot (roles, kicks, bans, deleting messages) fail. "
                                                 f"This notice repeats at most every {MFA_REPORT_INTERVAL // 3600:g} hours.")
        except Exception as e:
            utl_s.debug(f"Could not send 2FA notification: {e}")



    async def send_embed_message(channel, header: str, text: str, footer: str, colour: int) -> None:
        header = utl_s.shorten(header, 256)
        text   = utl_s.shorten(text, 4096)
        footer = utl_s.shorten(footer, 1024)

        embed = discord.Embed(title=header, description=text, color=colour)
        if footer.strip() != "":
            embed.set_footer(text=footer)
        await channel.send(embed=embed)



    async def multi_embed_message(ctx, header: str, text_list: list[str], colour: int, footer: str, channel=None):
        """sends the lines of text_list in as many embeds as needed (description limit), returns last message"""
        if len(text_list) == 0:
            utl_s.debug("error: text list empty")
            return None

        if channel is None:
            channel = ctx.channel

        embedtexts = DiscordUtils.chunk_text(text_list, 4000)
        footer     = utl_s.shorten(footer, 1544) # (title 256 + description 4000 + footer 1544: within the 6000 characters an embed may have in total)

        n = len(embedtexts)
        for i, description in enumerate(embedtexts, start=1):
            if i == 1:
                counter = f" (1/{n})" if n > 1 and header else ""
                title   = utl_s.shorten(header, 256 - len(counter)) + counter
            else:
                title   = ""
            embed = discord.Embed(title=title, description=description, color=colour)
            if footer.strip() != "" and i == n:
                embed.set_footer(text=footer)
            last_message = await channel.send(embed=embed)

        return last_message



    def chunk_text(parts: list[str], limit: int, separator: str = "\n") -> list[str]:
        """parts joined into texts of at most limit characters (for message/embed limits): parts aren't split, only cut if longer than limit"""
        texts = []
        for part in parts:
            part = part[:limit]
            if texts and len(texts[-1]) + len(separator) + len(part) <= limit:
                texts[-1] += separator + part
            else:
                texts.append(part)
        return texts



    def line_pages(lines: list[str], length: int, separator: str = "\n", empty: str = "-", room: int = None) -> list[str]:
        """lines joined into pages of <length> lines each (for embed_pages), with room of at most that many characters (then fewer lines if they are long)"""
        if room is not None:
            pages = []
            for line in lines:
                if pages and len(pages[-1]) < length and len(separator.join(pages[-1] + [line])) <= room:
                    pages[-1].append(line)
                else:
                    pages.append([line])
            return [separator.join(page) for page in pages] or [empty]
        return [separator.join(lines[i:i+length]) for i in range(0, len(lines), length)] or [empty]



    async def embed_pages(ctx, header: str, description_list: list[str], colour: int, footer: str, reply: bool = False) -> None:
        """embed with one page per description, the invoking user can browse the pages via reactions for 60 seconds"""
        pages = len(description_list)
        if pages == 0:
            await ctx.send("Error: empty pages")
            return

        header    = utl_s.shorten(header, 256)
        smalltext = f" - {footer[:1000]}" if footer else ""

        def page_embed(page: int):
            embed = discord.Embed(title=header, description=description_list[page-1][:4096], color=colour)
            embed.set_footer(text=f"Page {page}/{pages}{smalltext}")
            return embed

        cur_page = 1
        if reply:
            message = await DiscordUtils.safe_reply(ctx, embed=page_embed(cur_page))
        else:
            message = await ctx.send(embed=page_embed(cur_page))

        if pages == 1:
            return

        buttons = [FIRST, BACK, FORWARD, LAST] if pages > 2 else [BACK, FORWARD]
        for button in buttons:
            await message.add_reaction(button)

        def check(reaction, user):
            # only the command invoker can browse
            return message.id == reaction.message.id and user == ctx.author and str(reaction.emoji) in buttons

        while True:
            try:
                reaction, user = await ctx.bot.wait_for("reaction_add", timeout=60, check=check)
            except asyncio.TimeoutError:
                for button in buttons:
                    try:
                        await message.remove_reaction(button, ctx.bot.user)
                    except Exception:
                        pass
                return

            new_page = {FIRST: 1, BACK: max(cur_page - 1, 1), FORWARD: min(cur_page + 1, pages), LAST: pages}[str(reaction.emoji)]
            if new_page != cur_page:
                cur_page = new_page
                await message.edit(embed=page_embed(cur_page))
            try:
                await message.remove_reaction(reaction, user)
            except Exception:
                pass



    def file_limit(ctx) -> int:
        """maximum size of an uploaded file in bytes (server limit, 10MB in DMs)"""
        return ctx.guild.filesize_limit if ctx.guild is not None else 10 * 1024 * 1024



    #########################################################################################################
    ##                                             table files                                             ##
    #########################################################################################################
    # imports/exports of lists: TAB-delimited .txt or semicolon-delimited .csv files


    def table_format(args: list[str], default: str = "txt"):
        """'txt' or 'csv' from the arguments (default if none given), None for any other format"""
        fileformat = ''.join(args).lower().replace(".", "") or default
        return fileformat if fileformat in ["txt", "csv"] else None



    def table_format_text(fileformat: str) -> str:
        return "`;`-delimited `.csv`" if fileformat == "csv" else "`tab`-delimited `.txt`"



    def decode_text(data: bytes) -> str:
        """text of a file: UTF-8 (with or without BOM), UTF-16 with BOM, else as saved by older Windows programs"""
        encoding = "utf-16" if data.startswith((b"\xff\xfe", b"\xfe\xff")) else "utf-8-sig" # (-sig: without the BOM of e.g. Excel files)
        try:
            text = data.decode(encoding)
        except UnicodeDecodeError:
            text = data.decode("cp1252", errors="replace")
        return text.replace("\0", "")



    def csv_cells(line: str) -> list[str]:
        """cells of a line of a .csv file, a single | belongs to the text (as a quote it would swallow the following cells and lines)"""
        if line.count("|") % 2:
            return line.split(";")
        return next(csv.reader([line], delimiter=";", quotechar='|'), [])



    async def read_table_attachment(ctx, max_rows: int, min_columns: int = 1, max_bytes: int = 5_000_000):
        """rows (cells stripped, empty rows and rows with fewer than min_columns cells left out) of the attached .txt or .csv file,
        None (after sending a message) if not usable"""
        attachment = ctx.message.attachments[0] if ctx.message.attachments else None
        filename   = attachment.filename.lower() if attachment is not None else ""
        if not filename.endswith((".txt", ".csv")):
            await ctx.send("Attach a `.txt` or `.csv` file.\n(Make sure that your .txt file is TAB delimited or your .csv file is semicolon delimited.)")
            return None
        if attachment.size > max_bytes:
            await ctx.send("Error: File is too large.")
            return None
        lines = DiscordUtils.decode_text(await attachment.read()).splitlines()
        rows  = [DiscordUtils.csv_cells(line) if filename.endswith(".csv") else line.split("\t") for line in lines]
        rows = [[cell.strip() for cell in row] for row in rows if len(row) >= min_columns and any(cell.strip() for cell in row)]
        if len(rows) > max_rows:
            await ctx.send(f"Error: File is too large (more than {max_rows} lines).")
            return None
        return rows



    def table_file(rows: list[list[str]], fileformat: str, name: str) -> discord.File:
        if fileformat == "csv":
            buffer = io.StringIO()
            csv.writer(buffer, delimiter=';', quotechar='|', quoting=csv.QUOTE_MINIMAL, lineterminator="\n").writerows(rows)
            content = buffer.getvalue()
        else:
            content = '\n'.join('\t'.join(str(cell).replace("\t", " ") for cell in row) for row in rows)
        return discord.File(io.BytesIO(content.encode("utf-8")), filename=f"{name}.{fileformat}")



    #########################################################################################################
    ##                                             confirmation                                            ##
    #########################################################################################################


    def answer_check(ctx):
        """check for wait_for('message'): a message of the same user in the same channel"""
        return lambda m: m.author == ctx.author and m.channel == ctx.channel



    async def confirmation_check(ctx, question_text: str, cancelled: str = None) -> bool:
        """Asks for confirmation whether an action should continue: the user answers `yes`/`y` or clicks ✅ (❌ or any other answer cancels)
        cancelled: what is sent when cancelled (default 'Cancelled action.'), also after 'Action timed out.' if given
        the bot removes its two reactions once there is an answer (or none came in time)"""

        def reaction_check(payload):
            # a click on any message after the command counts, not only on this question:
            # commands that reach all instances (e.g. switch) ask once per instance, one click confirms for all like one `yes`
            return payload.user_id == ctx.author.id and payload.channel_id == ctx.channel.id and payload.message_id > ctx.message.id and str(payload.emoji) in [CONFIRM_EMOJI, CANCEL_EMOJI]

        question = await ctx.send(question_text[:2000])
        try:
            await question.add_reaction(CONFIRM_EMOJI)
            await question.add_reaction(CANCEL_EMOJI)
        except Exception as e:
            utl_s.debug(f"Could not add confirmation reactions: {e}") # answering with `yes` still works

        # raw reaction event: also for the questions of other instances, which aren't in this instance's cache
        waiting = [asyncio.create_task(ctx.bot.wait_for('message', check=DiscordUtils.answer_check(ctx))),
                   asyncio.create_task(ctx.bot.wait_for('raw_reaction_add', check=reaction_check))]
        try:
            async with ctx.typing():
                done, _ = await asyncio.wait(waiting, timeout=30.0, return_when=asyncio.FIRST_COMPLETED) # how long bot waits for an answer (in seconds)
        finally:
            for task in waiting:
                task.cancel()
            for emoji in [CONFIRM_EMOJI, CANCEL_EMOJI]:
                try:
                    await question.remove_reaction(emoji, ctx.bot.user)
                except Exception as e:
                    utl_s.debug(f"Could not remove confirmation reaction: {e}")

        if len(done) == 0:
            await ctx.send("Action timed out." + (f"\n{cancelled}" if cancelled else ""))
            return False

        response = done.pop().result()
        if isinstance(response, discord.Message):
            confirmed = response.content.lower().strip().rstrip("!.") in ["yes", "y"] # also e.g. 'Yes!'
        else:
            confirmed = str(response.emoji) == CONFIRM_EMOJI
        if not confirmed:
            await ctx.send(cancelled or "Cancelled action.")
        return confirmed



    #########################################################################################################
    ##                                              cooldowns                                              ##
    #########################################################################################################


    async def cooldown(ctx, bot, service: str) -> int:
        """waits for or checks the cooldown of a (3rd party) service
            == 0 : went through
            >  0 : stopped (see cooldown_message)
        """
        if ctx is None: # bot internal requests not related to commands
            return await DiscordUtils.cooldown_process(service, bot.cooldown_settings, 0, "bot")

        from cogs.utils.utl_checks import ComCheckUtils as utl_c # here, as utl_checks imports this module
        tier = utl_c.get_mod_tier(bot, ctx.author) # moderators can have shorter cooldowns
        async with ctx.typing():
            return await DiscordUtils.cooldown_process(service, bot.cooldown_settings, ctx.author.id, f"mt{tier}" if tier > 0 else "usr")



    async def cooldown_check(ctx, service: str, notify: bool = True) -> bool:
        """True if the request can go through, otherwise (if notify) tells the user about the cooldown"""
        error_code = await DiscordUtils.cooldown(ctx, ctx.bot, service)
        if error_code > 0:
            if notify:
                await DiscordUtils.cooldown_message(ctx, error_code, service)
            return False
        return True



    def cooldown_text(error_code: int, service: str) -> str:
        """message for an error code of cooldown_process, '' if it went through"""
        if error_code == 12:
            return f"Command on cooldown, please wait a bit. {utl_g.emoji('shy')}"
        if error_code == 21:
            return f"Too many requests at the moment ({service}), please try again in a minute. {utl_g.emoji('shy')}"
        if error_code > 0:
            return f"Error with 3rd party service request ({service}): cooldown error {error_code}. {utl_g.emoji('panic')}"
        return ""



    async def cooldown_message(ctx, error_code: int, service: str) -> None:
        text = DiscordUtils.cooldown_text(error_code, service)
        if text:
            await ctx.send(text)



    async def cooldown_process(service: str, cooldown_settings: dict, user_id: int, user_type: str) -> int:
        """ == 0 : went through
            >  0 : stopped
        """
        try:
            service_cooldown_sec  = cooldown_settings[service][user_type] # already in seconds
            cooldown_type         = cooldown_settings[service]["tpe"]     # True: soft (wait), False: hard (refuse)
            botwide_timeframe_sec = cooldown_settings[service]["btf"]
            botwide_amount_limit  = cooldown_settings[service]["bal"]
            precision             = cooldown_settings[service]["pre"]
        except Exception:
            utl_s.debug(f"Cooldown Warning: Service '{service}' or user type '{user_type}' not known by cooldown dictionary.")
            service_cooldown_sec  = 1.0
            cooldown_type         = True
            botwide_timeframe_sec = 20
            botwide_amount_limit  = 10
            precision             = False

        error_code = await DiscordUtils.cooldown_user(service, cooldown_type, service_cooldown_sec, user_id, precision)
        if error_code > 0:
            return error_code

        error_code = await DiscordUtils.cooldown_botwide(service, cooldown_type, botwide_timeframe_sec, botwide_amount_limit, precision)
        if error_code > 0:
            return error_code

        DiscordUtils.cooldown_insert(service, user_id, precision)
        return 0



    def cooldown_connect(precision: bool):
        """sub-second cooldowns are tracked in memory (deciseconds), others in tracking.db (seconds, to one decimal place)"""
        if precision:
            con = sqlite3.connect('file::memory:?cache=shared', uri=True)
            return con, con.cursor(), "utc_timestamp_ds", 10
        con = sqlite3.connect('databases/tracking.db')
        return con, con.cursor(), "utc_timestamp", 1



    def cooldown_now() -> float:
        return utl_s.utcnow_deciseconds() / 10



    async def cooldown_user(service: str, cooldown_type: bool, service_cooldown_sec: float, user_id: int, precision: bool) -> int:
        """the user's own cooldown since their last request: waits (soft) or refuses (hard)"""
        try:
            con, cur, column, factor = DiscordUtils.cooldown_connect(precision)
            last_invoked = cur.execute(f"SELECT {column} FROM cooldowns WHERE user_id = ? AND service = ? ORDER BY {column} DESC", (user_id, service)).fetchone()
        except Exception as e:
            utl_s.debug(f"Error while trying to fetch timestamp of {service} command last used: {e}")
            return 0

        if last_invoked is None:
            return 0

        waiting_time = DiscordUtils.cooldown_now() - (last_invoked[0] / factor)

        if waiting_time < 0:
            return 11 # error code for negative time
        if waiting_time < service_cooldown_sec:
            if not cooldown_type:
                return 12 # warning code for user cooldown (hard)
            await asyncio.sleep(service_cooldown_sec - waiting_time)
        return 0



    async def cooldown_botwide(service: str, cooldown_type: bool, botwide_timeframe_sec: float, botwide_amount_limit: int, precision: bool) -> int:
        """the limit of requests of all users within the timeframe: waits until there is room (soft) or refuses (hard)"""
        def get_invocation_list() -> list[float]:
            """times (in seconds) of invocations within the bot-wide timeframe"""
            threshold = DiscordUtils.cooldown_now() - botwide_timeframe_sec
            try:
                con, cur, column, factor = DiscordUtils.cooldown_connect(precision)
                return [item[0] / factor for item in cur.execute(f"SELECT {column} FROM cooldowns WHERE service = ? AND {column} > ?", (service, threshold * factor)).fetchall()]
            except Exception as e:
                utl_s.debug(f"Error while trying to fetch invoker list of {service} command: {e}")
                return []

        list_invoked = get_invocation_list()
        if len(list_invoked) >= botwide_amount_limit and not cooldown_type:
            return 21 # warning code for botwide cooldown (hard)

        increment = 0.1 if precision else 1
        for _ in range(70 if precision else 20):
            if len(list_invoked) < botwide_amount_limit:
                return 0
            # wait until the oldest invocation leaves the timeframe
            oldest    = min(list_invoked)
            wait_time = max(oldest + botwide_timeframe_sec - DiscordUtils.cooldown_now(), increment)
            await asyncio.sleep(wait_time)
            list_invoked = get_invocation_list()

        return 22 # error code for exceeded number of tries



    def cooldown_insert(service: str, user_id: int, precision: bool):
        con, cur, _, _ = DiscordUtils.cooldown_connect(precision)
        now = utl_s.utcnow_deciseconds() if precision else utl_s.utcnow_deciseconds() / 10 # (whole seconds would let e.g. a 1 s cooldown pass after 0.1 s)
        cur.execute("INSERT INTO cooldowns VALUES (?,?,?)", (service, user_id, now))
        con.commit()



    def cooldown_garbage_collection(cooldown_settings: dict):
        """removes cooldown entries that are older than needed"""
        leeway = 1
        for precision in [True, False]:
            try:
                con, cur, column, factor = DiscordUtils.cooldown_connect(precision)
                for service, settings in cooldown_settings.items():
                    if settings["pre"] == precision:
                        threshold = DiscordUtils.cooldown_now() - (max(settings["btf"], settings["usr"], settings["bot"]) * (1 + leeway))
                        cur.execute(f"DELETE FROM cooldowns WHERE service = ? AND {column} < ?", (service, threshold * factor))
                con.commit()
            except Exception as e:
                utl_s.debug(f"Error during garbage collection for cooldown tracking ({'in memory' if precision else 'tracking.db'}): {e}")



    #########################################################################################################
    ##                                           bot status                                                ##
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

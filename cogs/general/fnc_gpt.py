import asyncio
import os
import sqlite3

from discord.ext import commands

from cogs.utils.utl_discord import DiscordUtils         as utl_d
from cogs.utils.utl_general import GeneralUtils         as utl_g
from cogs.utils.utl_simple  import SimpleUtils          as utl_s
from cogs.utils.utl_time    import DAY
from cogs.utils.utl_trans   import TransformationUtils  as utl_t

try:
    from openai import OpenAI
    openai_imported = True
except ImportError:
    utl_s.debug("Not importing OpenAI library")
    openai_imported = False



DEFAULT_SYSTEMROLE = "You are a helpful assistant."
DEFAULT_MODEL      = "gpt-6-luna"
CONTEXT_SECONDS    = DAY  # how long context messages are kept
CONTEXT_CHARACTERS = 2000 # max characters of query, system role and context messages
CONTEXT_MESSAGES   = 10   # max number of context messages



class GPTFunctions():

    #########################################################################################################
    ##                                            helper                                                   ##
    #########################################################################################################


    def check_gpt_enabled(ctx) -> bool:
        if not openai_imported or not (os.getenv("openai_secret_key") or "").strip():
            raise commands.CheckFailure("This functionality is turned off.")
        return True



    def context_enabled() -> bool:
        return utl_g.get_bot_setting("gpt context", "off").lower().strip() == "on"



    def get_context(ctx, query: str, systemrole: str, extra_characters: int = 0) -> list[dict]:
        """recent messages of this user in this channel (within character and message limits, extra_characters: e.g. a replied-to message)"""
        conT = sqlite3.connect('databases/tracking.db')
        curT = conT.cursor()
        curT.execute("DELETE FROM gpt_context WHERE utc_timestamp < ?", (utl_s.utcnow() - CONTEXT_SECONDS,))
        conT.commit()

        guild_id = ctx.guild.id if ctx.guild is not None else 0
        messages = curT.execute("SELECT role, content, message_id FROM gpt_context WHERE guild_id = ? AND channel_id = ? AND user_id = ? ORDER BY utc_timestamp ASC, rowid ASC", (guild_id, ctx.channel.id, ctx.author.id)).fetchall()

        # newest messages first, until character limit is reached
        selected   = []
        char_count = len(query) + len(systemrole) + extra_characters
        for role, content, message_id in reversed(messages):
            content = str(content)[:1000]
            if char_count + len(content) > CONTEXT_CHARACTERS:
                break
            char_count += len(content)
            selected.insert(0, (role, content, message_id))

        return selected[-CONTEXT_MESSAGES:]



    def save_context(ctx, query: str, answer: str, answer_message_id: int) -> None:
        """query with the id of the user's message, answer with the id of the bot's reply (so replying to it doesn't add it twice)"""
        conT = sqlite3.connect('databases/tracking.db')
        curT = conT.cursor()
        guild_id = ctx.guild.id if ctx.guild is not None else 0
        now      = utl_s.utcnow()
        for role, content, message_id in [("user", query, ctx.message.id), ("assistant", answer, answer_message_id)]:
            curT.execute("INSERT INTO gpt_context VALUES (?, ?, ?, ?, ?, ?, ?, ?)", (guild_id, ctx.channel.id, ctx.author.id, str(ctx.author.name), message_id, role, content, now))
        conT.commit()



    def error_text(e: Exception) -> str:
        try:
            error_code = str(e).split(" - {")[0].strip()
            error_type = str(e).split("'type': '")[1].split("'")[0].replace("_", " ").strip()
            additional = "API limit reached." if error_type == "insufficient quota" else ""
            return f"Open AI Error: ```{error_code} - {error_type}```{additional}"
        except Exception:
            return f"Open AI Error: {e}"



    #########################################################################################################
    ##                                           commands                                                  ##
    #########################################################################################################


    async def gpt(ctx, query: str) -> None:
        if query.strip() == "":
            await ctx.send("Command needs prompt.")
            return

        if not await utl_d.cooldown_check(ctx, "gpt"):
            return

        async with ctx.typing():
            systemrole = utl_g.get_bot_setting("gpt systemrole", DEFAULT_SYSTEMROLE)
            messages   = [{"role": "system", "content": systemrole}]

            if GPTFunctions.context_enabled():
                # replied-to message as additional context (fetched first, so it counts towards the character limit)
                reference = ctx.message.reference
                replied   = None
                if reference is not None:
                    try:
                        message = await ctx.channel.fetch_message(reference.message_id)
                        replied = {"role": "assistant" if message.author.id == ctx.bot.user.id else "user", "content": str(message.content)[:1000]}
                    except Exception as e:
                        utl_s.debug("Could not fetch replied-to message for GPT context:", e) # e.g. deleted, the other context is still used

                try:
                    context = GPTFunctions.get_context(ctx, query, systemrole, len(replied["content"]) if replied else 0)
                    messages += [{"role": role, "content": content} for role, content, message_id in context]
                    if replied is not None and reference.message_id not in [message_id for role, content, message_id in context]:
                        messages.append(replied)
                except Exception as e:
                    utl_s.debug("Error while trying to assemble GPT context:", e)

            messages.append({"role": "user", "content": query})

            try:
                client     = OpenAI(api_key=os.getenv("openai_secret_key"))
                model      = utl_g.get_bot_setting("gpt model", DEFAULT_MODEL)
                completion = await asyncio.to_thread(client.chat.completions.create, model=model, messages=messages)
                answer     = str(completion.choices[0].message.content or "") # None e.g. for refusals
            except Exception as e:
                utl_s.debug("Open AI Error:", e)
                await ctx.send(GPTFunctions.error_text(e))
                return

        # discord messages are limited to 2000 characters
        chunks = [answer[i:i+2000] for i in range(0, len(answer), 2000)] or ["*(empty response)*"]
        reply = await utl_d.safe_reply(ctx, chunks[0])
        for chunk in chunks[1:]:
            await ctx.send(chunk)

        if GPTFunctions.context_enabled():
            GPTFunctions.save_context(ctx, query, answer, reply.id)



    async def gpt_settings(ctx, args: str) -> None:
        words = args.split()

        if len(words) == 0:
            systemrole = utl_t.clean_text(utl_g.get_bot_setting("gpt systemrole", DEFAULT_SYSTEMROLE)) # in a code block: no markdown escaping, only no backticks
            context    = "on" if GPTFunctions.context_enabled() else "off"
            model      = utl_g.get_bot_setting("gpt model", DEFAULT_MODEL)
            await ctx.send(f"GPT system role is set to```{systemrole[:1700]}```Context is set `{context}`.\nModel: `{model}`")

        elif words[0].lower() == "systemrole":
            new_systemrole = args.strip()[len(words[0]):].strip() or DEFAULT_SYSTEMROLE
            utl_g.set_bot_setting("gpt systemrole", new_systemrole)
            await ctx.send(f"GPT system role set to ```{utl_t.clean_text(new_systemrole)[:1900]}```")

        elif words[0].lower() == "context":
            switch = words[1].lower() if len(words) > 1 else ""
            if switch not in ["on", "enable", "enabled", "off", "disable", "disabled"]:
                await ctx.send("Error with provided arguments. Use `on` or `off`.")
                return
            turn = "on" if switch in ["on", "enable", "enabled"] else "off"
            utl_g.set_bot_setting("gpt context", turn)
            await ctx.send(f"GPT: context {'enabled' if turn == 'on' else 'disabled'}")

        elif words[0].lower() == "model":
            new_model = words[1] if len(words) > 1 else DEFAULT_MODEL
            utl_g.set_bot_setting("gpt model", new_model)
            await ctx.send(f"GPT model set to `{new_model}`")

        else:
            await ctx.send("Error: Command needs either argument `context`, `systemrole` or `model`, or no argument.")

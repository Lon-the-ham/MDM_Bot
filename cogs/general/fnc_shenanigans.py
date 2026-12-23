import discord
import os
import random
import re
import sqlite3

from cogs.utils.utl_discord import DiscordUtils         as utl_d
from cogs.utils.utl_general import GeneralUtils         as utl_g
from cogs.utils.utl_simple  import SimpleUtils          as utl_s
from cogs.utils.utl_trans   import TransformationUtils  as utl_t



TABLE_ALIASES = {
    "inspire" : ['inspire', 'inspi', 'inspiring', 'quote'],
    "mrec"    : ['rec', 'mrec', 'recommendation', 'recommendations', 'memerecommendation', 'memerecommendations'],
    "sudo"    : ['sudo', 'superuserdo', 'suedough'],
    "custom"  : ['custom', 'customresponse', 'customtext', 'customreply', 'customreact', 'customreacts', 'customreaction', 'customreactions'],
}
TEXT_RESPONSE_ALIASES = ['custom', 'customresponse', 'customtext', 'customreply'] # other custom aliases add reactions

# table of shenanigans.db -> (ID column, entry columns, their labels, name in messages)
TABLES = {
    "inspire": ("quote_id",  ["quote", "author", "link"],                                   ["Quote", "Author", "Link"],                                  "inspiring quote"),
    "mrec":    ("mrec_id",   ["subcommand", "alias", "link"],                               ["Filter/Subcommand", "Filteralias", "Link"],                 "mrec"),
    "sudo":    ("sudo_id",   ["command", "response1", "response2"],                         ["Command", "Response 1", "Response 2"],                      "sudo command/response"),
    "custom":  ("custom_id", ["trigger_text", "trigger_type", "response", "response_type"], ["Trigger", "Trigger type", "Response", "Response type"], "custom trigger/response"),
}
TRIGGER_TYPES = {"standard": "standard", "strict": "strict", "exact": "strict", "precise": "strict", "precisely": "strict", "include": "include", "includes": "include", "including": "include"}



class ShenaniganFunctions():

    #########################################################################################################
    ##                                            helper                                                   ##
    #########################################################################################################


    def get_server_id(ctx) -> int:
        """shenanigans are server specific, in DMs the main server's entries are used"""
        if ctx.guild is None:
            return ctx.bot.main_guild_id
        return ctx.guild.id



    def connect(server_id: int):
        utl_g.create_serverspecific_qol_databases(server_id)
        conSH = sqlite3.connect(f'databases/{server_id}/shenanigans.db')
        return conSH, conSH.cursor()



    def get_table(table_arg: str) -> str:
        """returns table name for given alias or None"""
        for table, aliases in TABLE_ALIASES.items():
            if table_arg.lower().strip() in aliases:
                return table
        return None



    def insert_entry(server_id: int, table: str, values: tuple, entry_id: int = None) -> int:
        """inserts an entry with the next free ID (first column), returns the ID
        with an entry_id the entry with that ID is replaced (edit)"""
        id_column    = TABLES[table][0]
        conSH, curSH = ShenaniganFunctions.connect(server_id)
        if entry_id is None:
            entry_id = max([utl_s.force_integer(item[0]) for item in curSH.execute(f"SELECT {id_column} FROM {table}").fetchall()], default=0) + 1
        else:
            curSH.execute(f"DELETE FROM {table} WHERE {id_column} = ?", (entry_id,))
        curSH.execute(f"INSERT INTO {table} VALUES ({', '.join('?' * (len(values) + 1))})", (entry_id, *values))
        conSH.commit()
        return entry_id



    def inspire_text(quote: str, author: str, link: str, user_id: int) -> str:
        is_url = str(link).startswith(("https://", "http://")) # as in add_quote

        # markdown escaped before inserting emojis (otherwise e.g. <:pepe_hands:123> would get a backslash), but not in the emoji names
        parts = re.split(r"(emoji:\w+)", quote)
        text  = ''.join(part if part.startswith("emoji:") else utl_t.clean_text_escape_markdown(part) for part in parts)
        text  = "*" + utl_g.custom_text_parse(text, user_id) + "*\n"

        if author.strip() != "":
            if is_url:
                text += f"-[{utl_t.escape_link_text(author.strip())}]({link.strip()})"
            else:
                text += f"-{author.strip()}"
        elif is_url:
            text += link.strip() # no author to put the link on

        if link.strip() != "" and not is_url:
            text += f" ({link})"

        return text.strip()



    def reactions(response: str, bot) -> list[str]:
        """emojis of a reaction response (separated by spaces, commas or semicolons), names like `emoji:wave` from the database"""
        return [utl_g.emoji_or_text(arg.removeprefix("emoji:"), bot) for arg in response.replace(",", " ").replace(";", " ").split()]



    def custom_responses_enabled(bot, server_id: int) -> bool:
        """servers that never had moderation: on (only server managers can add entries),
        otherwise the functionality setting (it stays in force after the moderation is turned off)"""
        if not bot.is_moderated_server(server_id) and not os.path.isfile(f'databases/{server_id}/serversettings.db'):
            return True
        return utl_g.functionality_enabled(server_id, "custom responses")



    #########################################################################################################
    ##                                         user commands                                               ##
    #########################################################################################################


    async def sudo(ctx, args: list[str]) -> None:
        conSH, curSH = ShenaniganFunctions.connect(ShenaniganFunctions.get_server_id(ctx))

        comstring = utl_t.clean_text(' '.join(args)).lower() # cleaned like the stored entries
        possible_outcomes = curSH.execute("SELECT response1, response2 FROM sudo WHERE LOWER(TRIM(command)) = ?", (comstring,)).fetchall()

        if len(possible_outcomes) == 0:
            await ctx.send("Sorry. Not in the mood.")
            return

        response1, response2 = random.choice(possible_outcomes)
        message_sent = False

        for response in [response1, response2]:
            message = utl_g.custom_text_parse(str(response or ""), ctx.author.id) # NULL in e.g. transferred entries
            if message.strip() != "":
                await ctx.send(message[:2000])
                message_sent = True

        if not message_sent:
            await ctx.send("Mhm yeah, not today.")



    async def inspire(ctx) -> None:
        conSH, curSH = ShenaniganFunctions.connect(ShenaniganFunctions.get_server_id(ctx))

        possible_outcomes = curSH.execute("SELECT quote, author, link FROM inspire").fetchall()

        if len(possible_outcomes) == 0:
            await ctx.send("Sorry. I am not inspired.")
            return

        quote, author, link = random.choice(possible_outcomes)

        if str(quote or "").strip() == "":
            await ctx.send("Mhm yeah, not today.")
            return

        text  = ShenaniganFunctions.inspire_text(str(quote), str(author or ""), str(link or ""), ctx.author.id)
        embed = discord.Embed(title="", description=text, color=0x63c5da)
        await ctx.send(embed=embed)



    async def mrec(ctx, args: list[str]) -> None:
        conSH, curSH = ShenaniganFunctions.connect(ShenaniganFunctions.get_server_id(ctx))

        comstring = utl_t.clean_text(''.join(args)).lower() # cleaned like the stored entries

        if comstring.strip() != "":
            possible_outcomes = [item[0] for item in curSH.execute("SELECT link FROM mrec WHERE REPLACE(LOWER(subcommand), ' ', '') = ? OR REPLACE(LOWER(alias), ' ', '') = ?", (comstring, comstring)).fetchall()]
        else:
            possible_subcommands = list(dict.fromkeys([item[0] for item in curSH.execute("SELECT subcommand FROM mrec").fetchall()]))
            if len(possible_subcommands) == 0:
                possible_outcomes = []
            else:
                subcommand = random.choice(possible_subcommands)
                possible_outcomes = [item[0] for item in curSH.execute("SELECT link FROM mrec WHERE subcommand IS ?", (subcommand,)).fetchall()] # IS: also NULL (e.g. transferred entries)

        if len(possible_outcomes) == 0:
            await ctx.send("Sorry. Nothing to recommend.")
            return

        url   = random.choice(possible_outcomes)
        emoji = utl_g.emoji("giggle")
        await ctx.send(f'I think you will enjoy this! {emoji}\n{url}')



    #########################################################################################################
    ##                                      management commands                                            ##
    #########################################################################################################


    async def add(ctx, args: str, entry_id: int = None) -> None:
        """<table> <arguments separated by ;;> (each table checks its number of arguments)
        with an entry_id that entry is replaced (edit), the old one is only removed if the new arguments are valid"""
        if args.strip() == "":
            await ctx.send("Command needs more arguments.")
            return

        table_raw = args.split()[0].split(";;")[0]
        rest      = args.strip().removeprefix(table_raw).strip().removeprefix(";;")
        table     = ShenaniganFunctions.get_table(table_raw)
        arguments = [utl_t.clean_text(arg.strip()) for arg in rest.split(";;")] # empty ones kept, so the later ones stay in their slot
        while arguments and arguments[-1] == "":
            arguments.pop()

        if table is None:
            await ctx.send("Pls provide valid table name.")
            return

        if table == "inspire":
            await ShenaniganFunctions.add_quote(ctx, arguments, entry_id)
        elif table == "mrec":
            await ShenaniganFunctions.add_mrec(ctx, arguments, entry_id)
        elif table == "sudo":
            await ShenaniganFunctions.add_sudo(ctx, arguments, entry_id)
        else:
            await ShenaniganFunctions.add_custom(ctx, arguments, "text" if table_raw.lower() in TEXT_RESPONSE_ALIASES else "reaction", entry_id)



    async def edit(ctx, args: str) -> None:
        """<table> <id> <arguments separated by ;;>: replaces the entry with that ID (keeps the ID)"""
        parts = args.strip().split(maxsplit=2)
        if len(parts) < 3:
            await ctx.send("Command needs more arguments.")
            return

        table_raw, id_raw, rest = parts
        table    = ShenaniganFunctions.get_table(table_raw)
        entry_id = utl_s.force_integer(utl_t.clean_text(id_raw))
        if table is None:
            await ctx.send("Pls provide valid table name.")
            return

        id_column, name = TABLES[table][0], TABLES[table][3]
        conSH, curSH = ShenaniganFunctions.connect(ctx.guild.id)
        if curSH.execute(f"SELECT {id_column} FROM {table} WHERE {id_column} = ?", (entry_id,)).fetchone() is None:
            await ctx.send(f"No such {name} with ID {entry_id}.")
            return

        await ShenaniganFunctions.add(ctx, f"{table_raw} {rest}", entry_id)



    async def send_preview(ctx, text: str, entry_id: int, colour: int = 0x000000) -> None:
        embed = discord.Embed(title="", description=text.strip(), color=colour)
        embed.set_footer(text=f"ID: {entry_id}")
        await ctx.send(embed=embed)



    async def add_quote(ctx, arguments: list[str], entry_id: int = None) -> None:
        """quote ;; author ;; link (a link as 2nd argument is taken as link)"""
        if len(arguments) < 1 or arguments[0] == "":
            await ctx.send("Pls provide valid quote arguments.")
            return
        quote, author, link = (arguments + ["", ""])[:3]
        if author.startswith("http"):
            author, link = "", author

        quote_id = ShenaniganFunctions.insert_entry(ctx.guild.id, "inspire", (quote, author, link), entry_id)
        await ctx.send(f"Successfully {'edited' if entry_id else 'added'} quote.\n\nPREVIEW:")
        await ShenaniganFunctions.send_preview(ctx, ShenaniganFunctions.inspire_text(quote, author, link, ctx.author.id), quote_id, 0x63c5da)



    async def add_mrec(ctx, arguments: list[str], entry_id: int = None) -> None:
        """link ;; filter name ;; filter alias"""
        if len(arguments) < 1 or arguments[0] == "":
            await ctx.send("Pls provide valid mrec arguments.")
            return
        link, filtername, filteralias = (arguments + ["", ""])[:3]

        mrec_id = ShenaniganFunctions.insert_entry(ctx.guild.id, "mrec", (filtername, filteralias, link), entry_id)
        await ctx.send(f"Successfully {'edited' if entry_id else 'added'} mrec.\n\nPREVIEW:")
        await ctx.send(f"I think you will enjoy this! {utl_g.emoji('giggle')}\n{link}\n(ID: {mrec_id})")



    async def add_sudo(ctx, arguments: list[str], entry_id: int = None) -> None:
        """command ;; response ;; optional second response"""
        if len(arguments) < 2 or "" in arguments[:2]:
            await ctx.send("Pls provide valid sudo arguments.")
            return
        commandname, response1, response2 = (arguments + [""])[:3]

        sudo_id = ShenaniganFunctions.insert_entry(ctx.guild.id, "sudo", (commandname, response1, response2), entry_id)
        await ctx.send(f"Successfully {'edited' if entry_id else 'added'} sudo command/response.")
        text = f"Command: {ctx.bot.prfx}sudo {commandname}\n"
        text += f"Response: {response1}" if response2 == "" else f"Response 1: {response1}\nResponse 2: {response2}"
        await ShenaniganFunctions.send_preview(ctx, text, sudo_id)



    async def add_custom(ctx, arguments: list[str], responsetype: str, entry_id: int = None) -> None:
        """trigger ;; response ;; trigger type (standard, strict or include), responsetype 'text' or 'reaction'"""
        if len(arguments) < 2 or "" in arguments[:2]:
            await ctx.send("Pls provide valid custom trigger and response.")
            return
        trigger, response = arguments[0], arguments[1]
        given_type  = arguments[2].lower() if len(arguments) >= 3 and arguments[2] != "" else "standard"
        triggertype = TRIGGER_TYPES.get(given_type, "standard")
        if given_type not in TRIGGER_TYPES:
            await ctx.send(f"Given trigger type `{given_type}` not recognised... changing it to `standard`.")

        custom_id = ShenaniganFunctions.insert_entry(ctx.guild.id, "custom", (trigger, triggertype, response, responsetype), entry_id)
        await ctx.send(f"Successfully {'edited' if entry_id else 'added'} custom command/response.")
        # preview as it will be sent
        trigger_shown = trigger.replace("<prefix>", ctx.bot.prfx).strip()
        if responsetype == "text":
            response_shown = utl_g.custom_text_parse(response, ctx.author.id).strip()
        else:
            response_shown = ' '.join(ShenaniganFunctions.reactions(response, ctx.bot))
        text = f"Trigger text ({triggertype}): {trigger_shown}\nResponse ({responsetype}): {response_shown}"
        await ShenaniganFunctions.send_preview(ctx, text, custom_id)



    async def remove(ctx, args: list[str]) -> None:
        if len(args) < 2:
            await ctx.send("Command needs more arguments.")
            return

        table    = ShenaniganFunctions.get_table(args[0])
        entry_id = utl_s.force_integer(utl_t.clean_text(args[1]))
        if table is None:
            await ctx.send("Pls provide valid table name.")
            return

        id_column, columns, labels, name = TABLES[table]
        conSH, curSH = ShenaniganFunctions.connect(ctx.guild.id)
        found = curSH.execute(f"SELECT {', '.join(columns)} FROM {table} WHERE {id_column} = ?", (entry_id,)).fetchone()
        if found is None:
            await ctx.send(f"No such {name} with ID {entry_id}.")
            return

        curSH.execute(f"DELETE FROM {table} WHERE {id_column} = ?", (entry_id,))
        conSH.commit()
        details = '\n'.join(f"{label}: {utl_t.clean_text(value or '')}" for label, value in zip(labels, found))
        await ctx.send(f"Removed entry:\n```{details}```"[:2000])



    async def show(ctx, args: list[str]) -> None:
        if len(args) == 0:
            await ctx.send("Command needs an argument, either: `inspire`, `mrec`, `sudo` or `custom`")
            return

        table_arg = args[0].lower()
        table     = ShenaniganFunctions.get_table(table_arg)
        if table is None:
            await ctx.send("Pls provide valid table name.")
            return

        def ct(s, n: int = 50) -> str: return utl_t.clean_text(s or "")[:n] # NULL in e.g. transferred entries
        def url(s) -> str: return f"<{ct(s).strip()}>"                     # without embed

        conSH, curSH = ShenaniganFunctions.connect(ctx.guild.id)

        if table == "inspire":
            header = "Inspiring quotes IDs"
            rows   = curSH.execute("SELECT quote_id, quote, author, link FROM inspire").fetchall()
            lines  = [(entry_id, f"{ct(quote)}; {ct(author)}; {url(link)}") for entry_id, quote, author, link in rows]

        elif table == "mrec":
            header = "Mrec IDs"
            rows   = curSH.execute("SELECT mrec_id, subcommand, alias, link FROM mrec").fetchall()
            lines  = [(entry_id, f"{ct(filtername)}; {ct(alias)}; {url(link)}") for entry_id, filtername, alias, link in rows]

        elif table == "sudo":
            header = "Sudo command/response IDs"
            rows   = curSH.execute("SELECT sudo_id, command, response1, response2 FROM sudo").fetchall()
            lines  = [(entry_id, f"{ct(command)}; {ct(response1)}; {ct(response2)}") for entry_id, command, response1, response2 in rows]

        else:
            # 'custom'/'customresponse' shows all, the text and reaction aliases only those
            header = "Custom trigger/response IDs"
            rows   = curSH.execute("SELECT custom_id, trigger_text, trigger_type, response, response_type FROM custom").fetchall()
            if table_arg not in ['custom', 'customresponse']:
                shown = "text" if table_arg in TEXT_RESPONSE_ALIASES else "reaction"
                rows  = [row for row in rows if row[4] == shown]
            lines  = [(entry_id, f"`[{ct(trigger_type, 20)}/{ct(response_type, 20)}]` {ct(trigger).replace('<prefix>', ctx.bot.prfx)} `--->` {ct(response)}")
                      for entry_id, trigger, trigger_type, response, response_type in rows]

        if len(lines) == 0:
            await ctx.send("No entries.")
            return

        lines.sort(key=lambda line: utl_s.force_integer(line[0]))
        await utl_d.multi_embed_message(ctx, header, [f"`{utl_s.force_integer(entry_id)}.` {text}" for entry_id, text in lines], 0xFFFFFF, "")



    #########################################################################################################
    ##                                            event                                                    ##
    #########################################################################################################


    async def custom_response(bot, message) -> None:
        server_id = message.guild.id

        if not os.path.isfile(f'databases/{server_id}/shenanigans.db'):
            return
        if not ShenaniganFunctions.custom_responses_enabled(bot, server_id):
            return

        conSH = sqlite3.connect(f'databases/{server_id}/shenanigans.db')
        curSH = conSH.cursor()
        item_list = curSH.execute("SELECT trigger_text, trigger_type, response, response_type FROM custom").fetchall()

        msg       = utl_t.clean_text(message.content).strip() # cleaned like the stored triggers (e.g. ’ and " become ')
        msg_lower = msg.lower()

        for trigger_text, trigger_type, response, response_type in item_list:
            trigger_text = str(trigger_text or "").replace("<prefix>", bot.prfx).strip()
            if trigger_text == "" or not response:
                continue # would match every message (include) or every message without text (standard)

            if trigger_type == "strict":
                triggered = (msg == trigger_text)
            elif trigger_type == "include":
                triggered = (trigger_text.lower() in msg_lower)
            else:
                triggered = (msg_lower == trigger_text.lower())

            if not triggered:
                continue

            utl_s.log(f"event custom response on {message.guild.name}: '{trigger_text[:50]}' by {message.author}")
            if response_type == 'text':
                await utl_d.reply_to(message, utl_g.custom_text_parse(response, message.author.id)[:2000])
            else:
                for arg in ShenaniganFunctions.reactions(response, bot):
                    try:
                        await message.add_reaction(arg)
                    except Exception:
                        utl_s.debug(f"Error with response reaction: {arg}")

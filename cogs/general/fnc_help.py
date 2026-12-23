import discord

from discord.ext import commands

from cogs.utils.utl_checks  import ComCheckUtils as utl_c
from cogs.utils.utl_discord import DiscordUtils as utl_d
from cogs.utils.utl_general import GeneralUtils as utl_g
from cogs.utils.utl_simple  import SimpleUtils  as utl_s



LIST_USER_ALIAS = ["memberview", "simple", "pleb", "user", "member"]
LIST_MOD_ALIAS  = ["mod", "mods", "moderator", "moderation", "moderators"]
LIST_COG_WORDS  = ["category", "cog", "cat"] # (longest first, `-help cog1` works as well)

# only listed for the host: these commands have no check of their own (every instance decides whether it is addressed)
HOST_COMMANDS   = ["hostsetting"]

# full command reference, the commands have a section with their full name as heading (e.g. `remind recurring`), except some short versions (see DOCS_SECTIONS)
DOCS_URL        = "https://github.com/Lon-the-ham/MDM_Bot/blob/main/commands.md"

# commands that are only a short version or variant of another command (e.g. with a fixed argument): their help links to the section of that command
DOCS_SECTIONS   = {
    "assign":         "role",
    "unassign":       "role",
    "fnp0":           "fakenowplaying",
    "fnpx":           "fakenowplaying",
    "n":              "nowplaying",
    "spx":            "spotify",
    "mx":             "musicbee",
    "apx":            "applemusic",
    "fmx":            "fm",
    "trx":            "translate",
    "ltrx":           "ltr",
    "sapa":           "sap",
    "streak history": "streaks",
    "bl add":         "add",
    "bl c":           "blc",
    "bl c roll":      "blc roll",
    "bl catedit":     "catedit",
    "bl catrename":   "catrename",
    "bl clearall":    "clearall",
    "bl clearcat":    "clearcat",
    "bl del":         "del",
    "bl edit":        "edit",
    "bl export":      "blex",
    "bl f":           "blf",
    "bl import":      "blim",
    "bl index":       "index",
    "bl ins":         "insert",
    "bl roll":        "blr",
    "bl search":      "search",
    "bl shift":       "shift",
    "bl showcats":    "showcats",
    "bl sort":        "blsort",
    "bl suggest":     "suggest",
    "bl swap":        "swap",
    "bl x":           "blx",
    "bl x roll":      "blx roll",
}

# fixed cog order: the cog numbers are the same for every user (no matter which commands they can run)
# member-facing cogs first, administration and help last, loaded cogs that are not listed come before administration
COG_ORDER       = [
    "General_Utility",
    "Memo",
    "Pingable_Interests",
    "Roles",
    "Music_NowPlaying",
    "Music_Scrobbling",
    "Music_Scrobbling_Visuals",
    "Music_Info",
    "Music_Exchange",
    "Shenanigans",
    "YouTube_Download",
    "*",
    "Administration_of_Server",
    "Administration_of_Settings",
    "Administration_of_Bot_Instance",
    "Help",
]



class HelpFunctions():

    #########################################################################################################
    ##                                            helper                                                   ##
    #########################################################################################################


    def first_help_line(command) -> str:
        if command is None or command.help is None:
            return ""
        return command.help.split("\n")[0]



    def is_hidden(command) -> bool:
        """hidden and future commands"""
        return str(command.help).startswith(("㊙️", "🔜"))



    def cog_numbers(bot) -> dict:
        """cog name -> number (from 1) of all loaded cogs with commands, in the order of COG_ORDER
        (also cogs with only hidden commands, so the numbers match the command reference)"""
        cog_names = [name for name, cog in bot.cogs.items() if len(cog.get_commands()) > 0]
        unlisted  = sorted(name for name in cog_names if name not in COG_ORDER)
        ordered   = []
        for name in COG_ORDER:
            if name == "*":
                ordered += unlisted
            elif name in cog_names:
                ordered.append(name)
        return {name: i + 1 for i, name in enumerate(ordered)}



    def cog_display_name(cog_name: str) -> str:
        return cog_name.replace("_", " ")



    def find_cog(bot, argument: str) -> str:
        """cog name from a number or name (optionally after `cog`/`cat`/`category`), None if there is no such cog"""
        argument = argument.lower().strip()
        for word in LIST_COG_WORDS:
            if argument.startswith(word):
                argument = argument[len(word):].strip()
                break

        numbers = HelpFunctions.cog_numbers(bot)
        if argument.isdigit():
            return next((name for name, number in numbers.items() if number == int(argument)), None)

        key = utl_s.alphanum(argument)
        return next((name for name in numbers if utl_s.alphanum(name.lower()) == key), None)



    def docs_link(command) -> str:
        """link to the command's section in the command reference (GitHub heading anchor of its full name),
        or to the section of the command it is a short version of (DOCS_SECTIONS)
        the headings start with ▶️: GitHub removes the emoji from the anchor, but keeps its invisible variation selector (%EF%B8%8F)"""
        section = DOCS_SECTIONS.get(command.qualified_name, command.qualified_name)
        return f"{DOCS_URL}#%EF%B8%8F-{section.lower().replace(' ', '-')}"



    def lock_filter(ctx, args: list[str]) -> tuple[bool, bool, list[str]]:
        """returns only_locks, ignore_locks and remaining args
        a filter word alone that is also a command name (e.g. `moderation`) means that command"""
        if len(args) == 0 or (len(args) == 1 and ctx.bot.get_command(args[0].lower()) is not None):
            return False, False, args
        if args[0].lower() in LIST_USER_ALIAS:
            return False, True, args[1:]
        if args[0].lower() in LIST_MOD_ALIAS:
            return True, False, args[1:]
        return False, False, args



    async def get_cogs_and_commands_dictionary(ctx, lower: bool, only_locks: bool, ignore_locks: bool) -> dict:
        """commands the invoking user can run in this context, grouped by cog and sorted alphabetically"""
        commands_dict = {}

        for command in ctx.bot.commands:
            help_text = str(command.help)

            if only_locks and not help_text.startswith("🔒"):
                continue
            if ignore_locks and help_text.startswith("🔒"):
                continue
            if HelpFunctions.is_hidden(command):
                continue
            if command.name in HOST_COMMANDS and not utl_c.is_host(ctx):
                continue

            # runs all checks: e.g. moderation commands are filtered out on servers without moderation
            try:
                can_run = await command.can_run(ctx)
            except commands.CommandError:
                can_run = False

            if not can_run:
                continue

            command_name = str(command.name)
            cog_name     = str(command.cog_name)
            if lower:
                command_name = command_name.lower()
                cog_name     = cog_name.lower()

            commands_dict.setdefault(cog_name, []).append(command_name)

        for cog in commands_dict:
            commands_dict[cog].sort()

        return commands_dict



    def command_text(command, prefix: str) -> str:
        """bold name with aliases (and parent command for subcommands), the help text,
        the visible subcommands of a group and a link to the full command reference"""
        text  = f"**{command.name}**"
        text += f"   [aliases: {', '.join(command.aliases)}]" if command.aliases else ""
        text += f"\nsubcommand of {command.full_parent_name}" if command.parent is not None else ""
        text += "\n\n"
        if command.help is None:
            return text + "`Error: dev forgot to add a description lmao`"
        text += command.help.replace("<prefix>", prefix).strip()

        if isinstance(command, commands.Group):
            subcommands = sorted(sub.name for sub in command.commands if not HelpFunctions.is_hidden(sub))
            if subcommands:
                text += f"\n\nSubcommands: {', '.join(f'`{name}`' for name in subcommands)}"
                text += f"\n(`{prefix}help {command.qualified_name} <subcommand>` for details)"

        text += f"\n\n[More options and examples]({HelpFunctions.docs_link(command)})"
        return text



    async def cog_description(ctx, argument: str, only_locks: bool, ignore_locks: bool) -> tuple[str, str]:
        """returns title and command list of given cog (by number or name), or None if there is no such cog"""
        prefix   = ctx.bot.prfx
        cog_name = HelpFunctions.find_cog(ctx.bot, argument)
        if cog_name is None:
            return None

        commands_dict = await HelpFunctions.get_cogs_and_commands_dictionary(ctx, False, only_locks, ignore_locks)
        if cog_name not in commands_dict:
            return None

        number      = HelpFunctions.cog_numbers(ctx.bot)[cog_name]
        title       = f"{number} · {HelpFunctions.cog_display_name(cog_name)}"
        description = ""
        for command_name in commands_dict[cog_name]:
            command      = ctx.bot.get_command(command_name)
            description += f"{prefix}{command_name} : {HelpFunctions.first_help_line(command)}\n".replace("<prefix>", prefix)
        description += f"\n`{prefix}help <command>` for details on a command"
        return title, description



    #########################################################################################################
    ##                                           commands                                                  ##
    #########################################################################################################


    async def help(ctx, args: list[str]) -> None:
        prefix = ctx.bot.prfx
        only_locks, ignore_locks, rest = HelpFunctions.lock_filter(ctx, args)

        if len(rest) == 0:
            # no command/cog argument: list all commands
            commands_dict = await HelpFunctions.get_cogs_and_commands_dictionary(ctx, False, only_locks, ignore_locks)
            numbers       = HelpFunctions.cog_numbers(ctx.bot)
            title         = "Commands"
            description   = ""

            for cog in sorted(commands_dict.keys(), key=lambda name: numbers.get(name, len(numbers) + 1)):
                number       = f"{numbers[cog]} · " if cog in numbers else ""
                description += f"__**{number}{HelpFunctions.cog_display_name(cog)}**__\n" + ', '.join(commands_dict[cog]) + "\n"

            description += f"\n`{prefix}help <number>` for a category, `{prefix}help <command>` for details on a command"

        else:
            argument = ' '.join(rest).lower()
            command  = ctx.bot.get_command(rest[0].lower())

            if command is not None and len(rest) == 1:
                # argument is a command
                title       = ""
                description = HelpFunctions.command_text(command, prefix)

            elif command is not None and rest[1].lower() != "cog":
                # argument is a subcommand (by name or alias, e.g. `remind recurring`)
                for arg in rest[1:]:
                    command = command.get_command(arg.lower()) if isinstance(command, commands.Group) else None
                    if command is None:
                        break
                if command is None:
                    title       = f"Error {utl_g.emoji('think')}"
                    description = "Don't think I got that subcommand, chief!"
                else:
                    title       = ""
                    description = HelpFunctions.command_text(command, prefix)

            else:
                # argument is a cog (by number or name)
                result = await HelpFunctions.cog_description(ctx, argument, only_locks, ignore_locks)
                if result is None:
                    title       = f"Error {utl_g.emoji('think')}"
                    description = "Don't think I got that command, chief!"
                else:
                    title, description = result

        await ctx.send(embed=discord.Embed(title=title, description=description[:4096]))



    async def help_cog(ctx, args: list[str]) -> None:
        only_locks, ignore_locks, rest = HelpFunctions.lock_filter(ctx, args)
        argument = ' '.join(rest).lower()

        if argument.strip() == "":
            await ctx.send("Command needs cog-argument.")
            return

        result = await HelpFunctions.cog_description(ctx, argument, only_locks, ignore_locks)

        if result is None:
            title       = "Error"
            description = f"Dunno 'bout that cog, chief. {utl_g.emoji('hmm')}"
        else:
            title, description = result

        await ctx.send(embed=discord.Embed(title=title, description=description[:4096]))



    async def serverinfo(ctx) -> None:
        server    = ctx.guild
        server_id = server.id

        # user breakdown: active/inactive members only on moderated servers with inactivity filter
        user_breakdown = None

        if ctx.bot.is_moderated_server(server_id) and utl_g.functionality_enabled(server_id, "inactivity filter"):
            inactivity_role    = utl_d.get_special_role(server, "inactivity role")

            if inactivity_role is not None:
                bot_count      = 0
                active_count   = 0
                inactive_count = 0
                for member in server.members:
                    if member.bot:
                        bot_count += 1
                    elif inactivity_role in member.roles: # (besides it only roles the bot can't remove, e.g. booster role)
                        inactive_count += 1
                    else:
                        active_count += 1
                user_breakdown = f"active: {active_count}, inactive: {inactive_count}, bots: {bot_count}"

        if user_breakdown is None:
            bot_count      = len([member for member in server.members if member.bot])
            user_breakdown = f"actual users: {len(server.members) - bot_count}, bots: {bot_count}"

        try:
            if server.owner.display_name.lower() != server.owner.name.lower():
                owner = f"{server.owner.display_name} ({server.owner.name})"
            else:
                owner = server.owner.name
        except Exception:
            owner = "*unknown*"

        description  = f"**Users:**\n{len(server.members)}\n({user_breakdown})\n\n"
        description += f"**Owner:**\n{owner}\n\n"
        description += f"**Server ID:**\n{server_id}\n\n"
        description += f"**created:**\n{server.created_at.strftime('%Y/%m/%d - %H:%M:%S')} UTC"
        embed = discord.Embed(title=f"Server info for {server.name}", description=description, color=0x000000)
        if server.icon is not None:
            embed.set_thumbnail(url=server.icon.url)

        await ctx.send(embed=embed)

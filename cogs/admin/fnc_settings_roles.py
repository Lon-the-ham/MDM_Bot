import asyncio
import discord
import sqlite3

from cogs.roles.utl_roles     import RoleUtils            as utl_r
from cogs.utils.utl_discord   import DiscordUtils         as utl_d
from cogs.utils.utl_general   import GeneralUtils         as utl_g
from cogs.utils.utl_simple    import SimpleUtils          as utl_s
from cogs.utils.utl_trans     import TransformationUtils  as utl_t



PROTECTION_LEVELS = {0: "none", 1: "soft", 2: "hard"}
SORTINGS          = {"rank": "by rank", "byrank": "by rank", "hierarchy": "by rank", "alphabetical": "alphabetical", "alpha": "alphabetical", "abc": "alphabetical"}
BUTTONTYPES       = {"f": False, "free": False, "r": True, "radio": True, "radiobutton": True}
TRUE_ARGS         = ["true", "t", "yes", "y", "on"]
FALSE_ARGS        = ["false", "f", "no", "n", "off"]

COLOUR_SUCCESS = 0x5DBB63
COLOUR_WARNING = 0xFFF200
COLOUR_FAILURE = 0xC21807



class SettingsRoleFunctions():

    #########################################################################################################
    ##                                            helper                                                   ##
    #########################################################################################################


    def connect(server_id: int):
        conS = sqlite3.connect(f'databases/{server_id}/serversettings.db')
        return conS, conS.cursor()



    def category_exists(server_id: int, category: str) -> bool:
        conS, curS = SettingsRoleFunctions.connect(server_id)
        return curS.execute("SELECT role_category FROM reaction_role_settings WHERE role_category = ?", (category,)).fetchone() is not None



    def find_category(server_id: int, text: str):
        """name of role category (reaction role categories and categories in roles table), None if not found"""
        conS, curS = SettingsRoleFunctions.connect(server_id)
        categories  = [str(item[0]) for item in curS.execute("SELECT role_category FROM reaction_role_settings").fetchall()]
        categories += [str(item[0]) for item in curS.execute("SELECT DISTINCT category FROM roles").fetchall()]
        for category in categories:
            if category.lower() == text.lower() or utl_s.alphanum(category) == utl_s.alphanum(text):
                return category
        return None



    def category_roles(server, category: str) -> list:
        """existing roles of the category (categories are case insensitive)"""
        conS, curS = SettingsRoleFunctions.connect(server.id)
        role_ids   = [utl_s.force_integer(item[0]) for item in curS.execute("SELECT role_id FROM roles WHERE LOWER(category) = ?", (category.lower(),)).fetchall()]
        return [role for role in [server.get_role(role_id) for role_id in role_ids] if role is not None]



    def set_role_categories(server_id: int, roles: list, category: str) -> None:
        conS, curS = SettingsRoleFunctions.connect(server_id)
        for role in roles:
            curS.execute("UPDATE roles SET category = ? WHERE role_id = ?", (category, role.id))
        conS.commit()



    async def ask_buttontype(ctx, category: str):
        """asks user whether new reaction role category is free or radiobutton, None if cancelled"""
        def check(m):
            return m.author == ctx.author and m.channel == ctx.channel

        info = "\n\nFree categories allow users to select as many roles from the category as they want.\nRadiobutton categories allow only a maximum of 1 role of that category, i.e. recommended for name colour roles."
        await ctx.send(f"A category called `{category}` is not yet in the reaction role settings.\nTo configure it as `free` type `F`, to configure it as `radiobutton` type `R`. To leave and cancel this setting type anything else.{info}")
        try:
            async with ctx.typing():
                response = await ctx.bot.wait_for('message', check=check, timeout=30.0)
        except asyncio.TimeoutError:
            await ctx.send("Action timed out.")
            return None

        radiobutton = BUTTONTYPES.get(response.content.lower().strip(), None)
        if radiobutton is None:
            await ctx.send("Cancelled action.")
        return radiobutton



    #########################################################################################################
    ##                                    reaction role categories                                         ##
    #########################################################################################################


    async def set_reactrole_category(ctx, args: list[str]) -> None:
        if len(args) < 2:
            await ctx.send("Error: Command needs 1st argument that is the category name and 2nd argument that is either `on`, `off`, `rename` or `remove`.")
            return

        server     = ctx.guild
        category   = args[0].lower() # role categories are case insensitive
        subcommand = args[1].lower()
        conS, curS = SettingsRoleFunctions.connect(server.id)
        exists     = SettingsRoleFunctions.category_exists(server.id, category)

        if subcommand in ["on", "add", "off"]:
            active = (subcommand != "off")
            if exists:
                utl_r.save_reaction_category(server.id, category, active)
                message = f"Changed reaction role setting of `{category}` roles to `{'on' if active else 'off'}`."
            else:
                radiobutton = await SettingsRoleFunctions.ask_buttontype(ctx, category)
                if radiobutton is None:
                    return
                utl_r.save_reaction_category(server.id, category, active, radiobutton)
                message = f"Successfully added reaction role category `{category}`. Switch = `{'on' if active else 'off'}`, Buttontype = `{'radiobutton' if radiobutton else 'free'}`."

            if not active:
                await ctx.send(f"{message}\n(Assignability unchanged, to make these roles unassignable use `{ctx.bot.prfx}set assignability {category} off`.)")
                return

            # roles of active categories become assignable, except special roles and those with higher permissions
            utl_r.update_role_database(ctx.bot, server)
            _, skipped = SettingsRoleFunctions.change_assignability(ctx.bot, server, SettingsRoleFunctions.category_roles(server, category), True)
            await ctx.send(f"{message}\n(Assignability of these roles set to `true`. Use `{ctx.bot.prfx}rcupdate` to refresh the reaction embeds in the roles channel.)")

            if len(skipped) > 0:
                text = f"Some roles of that category are special roles or have higher permissions than the default role {utl_d.get_reference_role(ctx.bot, server).mention} and were NOT made assignable:\n\n" + ' '.join([role.mention for role in skipped])
                await ctx.send(embed=discord.Embed(title="⚠️ Warning", description=text[:4096], color=COLOUR_WARNING))

        elif subcommand == "remove":
            if not exists:
                await ctx.send(f"There is no category `{category}` in the reaction role settings.")
                return
            curS.execute("DELETE FROM reaction_role_settings WHERE role_category = ?", (category,))
            curS.execute("UPDATE roles SET category = ? WHERE LOWER(category) = ?", ("none", category))
            conS.commit()
            utl_r.rerank_reaction_categories(server.id)
            await ctx.send(f"Removed category `{category}`. Its roles were moved to category `none`.")

        elif subcommand in ["rename", "rename_to", "renameto"]:
            new_args = args[3:] if len(args) >= 4 and args[2].lower() == "to" else args[2:]
            if len(new_args) == 0:
                await ctx.send("Error: `rename` needs a 3rd argument for the new category name (no spaces, use underscores instead).")
                return
            new_category = new_args[0].lower()
            if not exists:
                await ctx.send(f"There is no category `{category}` in the reaction role settings.")
                return
            if SettingsRoleFunctions.category_exists(server.id, new_category):
                await ctx.send(f"Error: There already is a category `{new_category}`.")
                return
            curS.execute("UPDATE reaction_role_settings SET role_category = ? WHERE role_category = ?", (new_category, category))
            curS.execute("UPDATE roles SET category = ? WHERE LOWER(category) = ?", (new_category, category))
            conS.commit()
            await ctx.send(f"Renamed category `{category}` to `{new_category}`.")

        else:
            await ctx.send("Error: Faulty argument.\n1st argument is the category (write spaces as underscores), and 2nd argument needs to be `on`, `off`, `rename` or `remove`.")



    async def set_reactrole_order(ctx, args: list[str]) -> None:
        if len(args) < 2 or not utl_s.represents_integer(args[-1]):
            await ctx.send("Error: Command needs 1st argument that is the category name and 2nd argument that is the position (integer).")
            return

        category = '_'.join(args[:-1]).lower()
        if not SettingsRoleFunctions.category_exists(ctx.guild.id, category):
            await ctx.send("Error: Could not find such a reaction role category.")
            return

        utl_r.rerank_reaction_categories(ctx.guild.id, category, int(args[-1]))
        order = ', '.join([f"{setting['rank']}. {setting['category']}" for setting in utl_r.get_reaction_settings(ctx.guild.id, only_active=False)])
        await ctx.send(f"Reordered reaction role categories:```{order[:1900]}```")



    async def set_reactrole_sorting(ctx, args: list[str]) -> None:
        sorting = SORTINGS.get(utl_t.clean_text(''.join(args).lower()).replace(" ", ""), None) if len(args) > 0 else None
        if sorting is None:
            await ctx.send("Error: 1st argument needs to be `rank` or `alphabetical`.")
            return
        utl_g.set_functionality(ctx.guild.id, "reaction roles", param_1=sorting)
        await ctx.send(f"Changed sorting of roles within reaction role categories to `{sorting}`.")



    async def set_reactrole_type(ctx, args: list[str]) -> None:
        if len(args) < 2 or args[-1].lower() not in BUTTONTYPES:
            await ctx.send("Error: Command needs 1st arg category name and 2nd arg `f` (free) or `r` (radiobutton).")
            return

        category    = '_'.join(args[:-1]).lower()
        radiobutton = BUTTONTYPES[args[-1].lower()]
        if not SettingsRoleFunctions.category_exists(ctx.guild.id, category):
            await ctx.send("Error: Could not find such a reaction role category.")
            return

        conS, curS = SettingsRoleFunctions.connect(ctx.guild.id)
        curS.execute("UPDATE reaction_role_settings SET radiobutton = ? WHERE role_category = ?", (radiobutton, category))
        conS.commit()
        await ctx.send(f"Successfully changed buttontype of `{category}` to `{'radiobutton' if radiobutton else 'free'}`.")



    async def set_reactrole_accesswall(ctx, args: list[str]) -> None:
        """marks a reaction role category for the access wall role channel (members behind the access wall can give themselves its roles there)"""
        if len(args) < 2 or args[-1].lower() not in TRUE_ARGS + FALSE_ARGS:
            await ctx.send("Error: Command needs 1st arg category name and 2nd arg `on` or `off`.")
            return

        server   = ctx.guild
        prefix   = ctx.bot.prfx
        category = '_'.join(args[:-1]).lower()
        marked   = args[-1].lower() in TRUE_ARGS
        if not SettingsRoleFunctions.category_exists(server.id, category):
            await ctx.send("Error: Could not find such a reaction role category.")
            return

        utl_r.mark_access_wall_category(server.id, category, marked)
        text = f"Roles of category `{category}` are {'now' if marked else 'no longer'} in the access wall role channel."
        if marked:
            # roles that would let members behind the access wall see more channels are never handed out there
            revealing = [(role, utl_r.revealed_channels(server, role)) for role in SettingsRoleFunctions.category_roles(server, category)]
            revealing = [(role, channels) for role, channels in revealing if channels]
            if revealing:
                lines = [f"{role.mention}: {' '.join(channel.mention for channel in channels[:10])}" + (" ..." if len(channels) > 10 else "") for role, channels in revealing]
                await ctx.send(embed=discord.Embed(title="⚠️ Warning", description=("These roles let members behind the access wall see more channels, so the access wall role channel leaves them out:\n\n" + '\n'.join(lines))[:4096], color=COLOUR_WARNING))
            active  = any(setting["category"] == category and setting["active"] for setting in utl_r.get_reaction_settings(server.id, only_active=False))
            missing = [command for command, ready in [(f"`{prefix}set accesswall on`", utl_g.functionality_enabled(server.id, "access wall")),
                                                      (f"`{prefix}set accesswallroles on`", utl_g.functionality_enabled(server.id, "access wall reaction roles")),
                                                      (f"`{prefix}set accesswallrolechannel <#channel>`", utl_d.get_special_channel(server, "access wall role channel") is not None),
                                                      (f"`{prefix}set reactrolecat {category} on`", active)] if not ready]
            if missing:
                text += f"\n(Still needed: {' and '.join(missing)}.)"
        await ctx.send(text + f"\nUse `{prefix}rcupdate` to refresh the reaction embeds.")



    async def set_reactrole_embed(ctx, text: str) -> None:
        arguments = [arg.strip() for arg in text.split(";;")]
        if len(arguments) < 5:
            await ctx.send(f"Error: Command needs 5 positional arguments of the form:\n`{ctx.bot.prfx}set reactroleembed <category name> ;; <embed title> ;; <embed text> ;; <embed footer> ;; <embed HEX colour>`\n\nSee `{ctx.bot.prfx}help set reactroleembed` for more info.")
            return

        category = arguments[0].lower().replace(" ", "_")
        values   = {"embed_header": arguments[1][:256], "embed_text": arguments[2][:4096], "embed_footer": arguments[3][:2048]}
        colour   = arguments[4]

        if all(value == "" for value in list(values.values()) + [colour]):
            await ctx.send("Error: No arguments to change provided.")
            return
        if not SettingsRoleFunctions.category_exists(ctx.guild.id, category):
            await ctx.send("Error: Could not find such a reaction role category.")
            return

        conS, curS  = SettingsRoleFunctions.connect(ctx.guild.id)
        description = ""
        footer      = ""
        displaynames = {"embed_header": "title", "embed_text": "text", "embed_footer": "footer"}

        for column, value in values.items():
            if value == "":
                continue
            if value.lower() in ["remove", "delete"]:
                curS.execute(f"UPDATE reaction_role_settings SET {column} = ? WHERE role_category = ?", ("", category))
                description += f"Set embed {displaynames[column]} back to default.\n"
            else:
                curS.execute(f"UPDATE reaction_role_settings SET {column} = ? WHERE role_category = ?", (value, category))
                short = utl_t.clean_text(value)
                description += f"Set embed {displaynames[column]} to `{utl_s.shorten(short, 256)}`.\n"

        if colour.lower() in ["remove", "delete"]:
            curS.execute("UPDATE reaction_role_settings SET embed_color = ? WHERE role_category = ?", (None, category))
            description += "Set embed colour back to default.\n"
        elif colour != "":
            if utl_r.is_hexcolour(colour):
                curS.execute("UPDATE reaction_role_settings SET embed_color = ? WHERE role_category = ?", (utl_r.hexcolour_to_int(colour), category))
                description += f"Set embed colour to `#{colour.removeprefix('#').removeprefix('0x').upper()}`.\n"
            else:
                footer = "Error with colour argument: needs to be a HEX code like #A1B2C3."

        conS.commit()

        current_colour = curS.execute("SELECT embed_color FROM reaction_role_settings WHERE role_category = ?", (category,)).fetchone()[0]
        embed = discord.Embed(title=f"Changed reaction role embed settings for category {category}", description=description or "Nothing changed.", color=utl_s.force_integer(current_colour or 0))
        if footer:
            embed.set_footer(text=footer)
        await ctx.send(embed=embed)



    #########################################################################################################
    ##                                     role category and emoji                                         ##
    #########################################################################################################


    async def set_role_category(ctx, args: list[str]) -> None:
        if len(args) < 2:
            await ctx.send("Error: Command needs 1st arg role ID/name/mention and 2nd arg category name.")
            return

        server   = ctx.guild
        category = args[-1].lower() # role categories are case insensitive
        utl_r.update_role_database(ctx.bot, server)

        role_text = ' '.join(args[:-1])
        if len(args) >= 3 and all(arg.startswith("<@&") and arg.endswith(">") for arg in args[:-1]):
            roles = [server.get_role(role_id) for role_id in utl_r.role_mention_ids(role_text)]
        else:
            roles = [utl_r.find_role(server, role_text)]

        found = [role for role in roles if role is not None and not role.is_default()]
        if len(found) == 0:
            await ctx.send("Error: Could not find role.")
            return

        SettingsRoleFunctions.set_role_categories(server.id, found, category)

        text = f"Changed category of {', '.join([role.mention for role in found])} to `{category}`."
        if len(found) < len(roles):
            text += f"\n\nCould not find {len(roles) - len(found)} of the given roles."
        await ctx.send(embed=discord.Embed(title="", description=text[:4096], color=COLOUR_SUCCESS))



    async def set_role_category_between(ctx, args: list[str]) -> None:
        if len(args) < 3:
            await ctx.send(f"Error: This command needs 3 arguments!\nE.g. `{ctx.bot.prfx}set rolecat between <@role1> <@role2> <cat name>`")
            return

        server = ctx.guild
        role_1 = utl_r.find_role(server, args[0])
        role_2 = utl_r.find_role(server, args[1])
        if role_1 is None or role_2 is None:
            await ctx.send("Error with role arguments. Use role mentions or IDs.")
            return

        category = '_'.join(args[2:]).lower()
        top      = max(role_1.position, role_2.position)
        bottom   = min(role_1.position, role_2.position)
        roles    = [role for role in server.roles if bottom <= role.position <= top and not role.is_default() and not role.managed] # no bot/booster roles

        utl_r.update_role_database(ctx.bot, server)
        SettingsRoleFunctions.set_role_categories(server.id, roles, category)

        text = f"Changed category of {', '.join([role.mention for role in roles])} to `{category}`."
        await ctx.send(embed=discord.Embed(title="", description=text[:4096], color=COLOUR_SUCCESS))



    async def set_role_emoji(ctx, text: str) -> None:
        pairs = [pair.strip() for pair in text.split(";") if pair.strip() != ""]
        if len(pairs) == 0:
            await ctx.send(f"Error: Missing arguments.\nUse i.e. `{ctx.bot.prfx}set rolemoji <@role> <emoji>` or provide multiple role-emoji pairs separated by semicolons.\nUse `none` as emoji to remove a role's emoji.")
            return

        server = ctx.guild
        utl_r.update_role_database(ctx.bot, server)
        conS, curS = SettingsRoleFunctions.connect(server.id)

        successes      = []
        errors_parse   = []
        errors_role    = []
        errors_emoji   = []
        errors_used    = []

        for pair in pairs:
            # role mention/ID first, emoji last (also works without space between them)
            if pair.startswith("<@&") and ">" in pair:
                role_arg, emoji_arg = pair.split(">", 1)
                role_arg += ">"
            elif len(pair.split()) >= 2:
                role_arg, emoji_arg = ' '.join(pair.split()[:-1]), pair.split()[-1]
            else:
                digits    = len(pair) - len(pair.lstrip("0123456789"))
                role_arg  = pair[:digits]
                emoji_arg = pair[digits:]
            role_arg  = role_arg.strip()
            emoji_arg = emoji_arg.strip()

            if role_arg == "" or emoji_arg == "":
                errors_parse.append(pair)
                continue

            role = utl_r.find_role(server, role_arg)
            if role is None or role.is_default():
                errors_role.append(role_arg)
                continue

            if emoji_arg.lower() in ["none", "`none`", "remove", "delete"]:
                emoji_arg = ""
            elif not utl_r.is_usable_emoji(ctx.bot, emoji_arg):
                errors_emoji.append(emoji_arg)
                continue
            elif any(utl_r.same_emoji(emoji_arg, used) for (used,) in curS.execute("SELECT emoji FROM roles WHERE emoji != '' AND role_id != ?", (role.id,)).fetchall()):
                # compared like the reaction role check: custom emoji by ID (the text changes when it's renamed)
                errors_used.append(emoji_arg)
                continue

            curS.execute("UPDATE roles SET emoji = ? WHERE role_id = ?", (emoji_arg, role.id))
            successes.append(f"{role.mention} to {emoji_arg or '`none`'}")

        conS.commit()

        if len(successes) == 0:
            header, colour, lines = "Reaction role emoji change attempt", COLOUR_FAILURE, ["Action failed.\n"]
        else:
            header, colour, lines = "Reaction role emoji change", COLOUR_SUCCESS, ["Successfully changed ascribed emoji of"] + successes

        errors = [("Couldn't parse", errors_parse), ("Could not find role(s)", errors_role), ("Could not find emoji(s)", errors_emoji), ("Already used emoji(s)", errors_used)]
        if any(len(error_list) > 0 for _, error_list in errors):
            if len(successes) > 0:
                colour = COLOUR_WARNING
            lines.append("\nErrors:")
            lines += [f"{label}: {', '.join(error_list)}." for label, error_list in errors if len(error_list) > 0]

        footer = f"Use {ctx.bot.prfx}rcupdate to update the reaction embeds in the roles channel." if len(successes) > 0 else ""
        await utl_d.multi_embed_message(ctx, header, lines, colour, footer)



    #########################################################################################################
    ##                                          protection                                                 ##
    #########################################################################################################


    async def set_protection(ctx, args: list[str]) -> None:
        if len(args) == 0:
            await ctx.send(f"This command needs a user or role argument.\nUse `{ctx.bot.prfx}help set protection` to get more info.")
            return

        server  = ctx.guild
        targets = [] # [id_type, object]
        errors  = []
        options = []

        for arg in args:
            if arg.startswith("<@&") and arg.endswith(">"):
                role = server.get_role(utl_s.force_integer(arg[3:-1]))
                targets.append(["role", role]) if role is not None else errors.append(arg)
            elif utl_s.user_id(arg, plain=False) is not None:
                member = server.get_member(utl_s.user_id(arg, plain=False))
                targets.append(["user", member]) if member is not None else errors.append(arg)
            elif utl_s.represents_integer(arg) and len(arg) > 16:
                # role first, then member
                role = server.get_role(int(arg))
                if role is not None:
                    targets.append(["role", role])
                elif server.get_member(int(arg)) is not None:
                    targets.append(["user", server.get_member(int(arg))])
                else:
                    errors.append(arg)
            else:
                options += [utl_s.alphanum(term) for term in arg.replace(",", " ").replace("/", " ").replace(".", " ").replace(";", " ").split()]

        if len(targets) == 0:
            await ctx.send(f"No valid user or role argument.\nUse `{ctx.bot.prfx}help set protection` to get more info.")
            return

        actions = [action for action in ["ban", "kick", "mute"] if action in options] or ["ban", "kick", "mute"]
        level   = 2
        for option in options:
            if option == "soft":
                level = 1
            elif option == "hard":
                level = 2
            elif option in ["none", "remove", "delete"]:
                level = 0

        conS, curS = SettingsRoleFunctions.connect(server.id)
        messages   = []

        for id_type, obj in targets:
            found = curS.execute("SELECT ban, kick, mute FROM protections WHERE id_type = ? AND obj_id = ?", (id_type, obj.id)).fetchone()
            current = {"ban": 0, "kick": 0, "mute": 0} if found is None else {"ban": utl_s.force_integer(found[0]), "kick": utl_s.force_integer(found[1]), "mute": utl_s.force_integer(found[2])}
            for action in actions:
                current[action] = level

            curS.execute("DELETE FROM protections WHERE id_type = ? AND obj_id = ?", (id_type, obj.id))
            if sum(current.values()) == 0:
                messages.append(f"Removed {obj.mention} from any protection.")
                continue
            curS.execute("INSERT INTO protections VALUES (?, ?, ?, ?, ?, ?)", (id_type, str(obj.name), obj.id, current["ban"], current["kick"], current["mute"]))

            parts = [(f"`{PROTECTION_LEVELS[current[action]]}` {action} protection" if current[action] > 0 else f"no {action} protection") for action in ["ban", "kick", "mute"]]
            messages.append(f"{obj.mention} now has {', '.join(parts)}.")

        conS.commit()

        if len(errors) > 0:
            messages.append(f"\nCould not find: {', '.join(errors)}")
        await utl_d.multi_embed_message(ctx, "Ban/Kick/Mute protection", messages, 0xFCE205, "")



    #########################################################################################################
    ##                                         assignability                                               ##
    #########################################################################################################


    def parse_assignability(text: str):
        text = text.lower().replace("`", "").replace("'", "").strip()
        if text in TRUE_ARGS:
            return True
        if text in FALSE_ARGS:
            return False
        return None



    def change_assignability(bot, server, roles: list, assignable: bool) -> tuple[list, list]:
        """sets assignability of given roles, returns (changed roles, skipped roles)
        roles with higher permissions than the reference role and special roles are never made assignable"""
        baseline   = utl_r.baseline_permissions(bot, server)
        special    = utl_r.special_role_ids(server.id)
        conS, curS = SettingsRoleFunctions.connect(server.id)
        changed, skipped = [], []

        for role in roles:
            if role.is_default() or role.managed:
                continue
            if assignable and (role.id in special or len(utl_r.extra_permissions(role, baseline)) > 0):
                skipped.append(role)
                continue
            curS.execute("UPDATE roles SET assignable = ? WHERE role_id = ?", (assignable, role.id))
            changed.append(role)

        conS.commit()
        return changed, skipped



    async def send_assignability_result(ctx, changed: list, skipped: list, assignable: bool, subject: str = "") -> None:
        lines = []
        if len(changed) > 0:
            lines.append(f"Changed assignability of {subject}to `{assignable}`:")
            lines.append(' '.join([role.mention for role in changed]))
        else:
            lines.append("No assignability was changed.")
        if len(skipped) > 0:
            lines.append(f"\nSkipped (special roles or roles with more permissions than {utl_d.get_reference_role(ctx.bot, ctx.guild).mention}):")
            lines.append(' '.join([role.mention for role in skipped]))
        colour = COLOUR_SUCCESS if len(skipped) == 0 else COLOUR_WARNING
        await utl_d.multi_embed_message(ctx, "", lines, colour, "")



    async def set_assignability(ctx, args: list[str]) -> None:
        assignable = SettingsRoleFunctions.parse_assignability(args[-1]) if len(args) >= 2 else None
        if assignable is None:
            await ctx.send("Error: Command needs 1st arg role ID/mention/name or role category name, and 2nd argument `true` or `false`.")
            return

        server   = ctx.guild
        role_arg = ' '.join(args[:-1])
        utl_r.update_role_database(ctx.bot, server)

        role = utl_r.find_role(server, role_arg)
        if role is not None:
            changed, skipped = SettingsRoleFunctions.change_assignability(ctx.bot, server, [role], assignable)
            await SettingsRoleFunctions.send_assignability_result(ctx, changed, skipped, assignable)
            return

        category = SettingsRoleFunctions.find_category(server.id, role_arg)
        if category is not None:
            changed, skipped = SettingsRoleFunctions.change_assignability(ctx.bot, server, SettingsRoleFunctions.category_roles(server, category), assignable)
            await SettingsRoleFunctions.send_assignability_result(ctx, changed, skipped, assignable, f"all roles of category **{category}** ")
            return

        await ctx.send(f"Error with `{utl_t.clean_text(role_arg)}`: Could not find such a role or category of roles.")



    async def set_assignability_all(ctx, assignable: bool) -> None:
        server = ctx.guild
        if assignable:
            question = f"Are you sure you want to set the assignability of ALL roles with the same (or less) permissions than `@{utl_d.get_reference_role(ctx.bot, server).name}` to `true`?\n(Special roles such as the bot display role, timeout role, verified role, community role or inactivity role are exempt.)\nRespond with `yes` or click ✅ to confirm."
        else:
            question = "Are you sure you want to set the assignability of ALL roles to `false`?\nRespond with `yes` or click ✅ to confirm."
        if not await utl_d.confirmation_check(ctx, question):
            return

        utl_r.update_role_database(ctx.bot, server)
        changed, skipped = SettingsRoleFunctions.change_assignability(ctx.bot, server, list(server.roles), assignable)
        await SettingsRoleFunctions.send_assignability_result(ctx, changed, skipped, assignable, "all roles ")



    async def set_assignability_below(ctx, args: list[str]) -> None:
        assignable = SettingsRoleFunctions.parse_assignability(args[-1]) if len(args) >= 2 else None
        role       = utl_r.find_role(ctx.guild, ' '.join(args[:-1])) if len(args) >= 2 else None
        if assignable is None or role is None:
            await ctx.send("Error: Command needs 1st arg role ID/mention/name, and 2nd argument `true` or `false`.")
            return

        utl_r.update_role_database(ctx.bot, ctx.guild)
        roles = [r for r in ctx.guild.roles if r.position <= role.position]
        changed, skipped = SettingsRoleFunctions.change_assignability(ctx.bot, ctx.guild, roles, assignable)
        await SettingsRoleFunctions.send_assignability_result(ctx, changed, skipped, assignable, f"all roles up to {role.mention} ")

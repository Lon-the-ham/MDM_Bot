import discord
import re
import sqlite3

from cogs.admin.utl_inactivity import InactivityUtils     as utl_ia
from cogs.admin.utl_moderation import ModerationUtils     as utl_mod
from cogs.roles.utl_roles      import RoleUtils           as utl_r
from cogs.utils.utl_checks     import ComCheckUtils       as utl_c
from cogs.utils.utl_discord    import DiscordUtils        as utl_d
from cogs.utils.utl_general    import GeneralUtils        as utl_g
from cogs.utils.utl_simple     import SimpleUtils         as utl_s
from cogs.utils.utl_trans      import TransformationUtils as utl_t



ROLES_COLOUR      = 0xFF8C00
ASSIGNABLE_COLOUR = 0xFFA500
WARNING_COLOUR    = 0xFFD700
FAILURE_COLOUR    = 0xA91B0D

PENALTY_ROLE_ERROR = "Error: The timeout and inactivity role are only given via `{prefix}mute` and the inactivity filter (they save the roles members get back later)."
SAVED_ROLES_ERROR  = "Error: {who} muted or marked as inactive: the saved roles come back with the unmute or `{prefix}letmeout`, change the roles after that."



class RoleFunctions():

    #########################################################################################################
    ##                                            helper                                                   ##
    #########################################################################################################


    def can_manage_roles(ctx) -> bool:
        return ctx.bot.is_moderated_server(ctx.guild.id) and utl_c.has_permission(ctx.bot, ctx.author, "manage_roles")



    def parse_role_args(server, text: str) -> tuple[list, list, list[int]]:
        """roles (mentions, IDs or names separated by semicolons), unknown role arguments and mentioned user IDs"""
        user_ids = [int(x) for x in re.findall(r"<@!?(\d+)>", text)]
        text     = re.sub(r"<@!?\d+>", ";", text)
        roles    = [server.get_role(role_id) for role_id in utl_r.role_mention_ids(text)]
        text     = re.sub(r"<@&\d+>", ";", text)

        errors = []
        for term in text.split(";"):
            term = term.strip()
            if term == "":
                continue
            role = utl_r.find_role(server, term)
            if role is None:
                # maybe several role IDs separated by spaces
                parts = term.split()
                if len(parts) > 1 and all(utl_s.represents_integer(part) for part in parts):
                    for part in parts:
                        role = server.get_role(int(part))
                        roles.append(role) if role is not None else errors.append(part)
                    continue
                errors.append(term)
            else:
                roles.append(role)

        unique = []
        for role in roles:
            if role is not None and role not in unique and not role.is_default():
                unique.append(role)
        return unique, errors, user_ids



    def perms_embed(bot, server, title: str, permissions) -> discord.Embed:
        baseline = utl_r.baseline_permissions(bot, server)
        granted  = [perm for perm, value in permissions if value]
        low      = [perm for perm in granted if perm in baseline]
        high     = [perm for perm in granted if perm not in baseline]
        embed = discord.Embed(title=title, color=ROLES_COLOUR)
        embed.add_field(name="default permissions:", value=('```' + ', '.join(low)[:1000] + '```') if low else "none", inline=False)
        embed.add_field(name="higher permissions:",  value=('```' + ', '.join(high)[:1000] + '```') if high else "none", inline=False)
        return embed



    #########################################################################################################
    ##                                       assigning roles                                               ##
    #########################################################################################################


    async def target_members(ctx, user_ids: list[int], is_mod: bool) -> tuple[list, list[str], list[str]]:
        """(members whose roles can be changed, unknown users, muted or inactive users), no members after sending an error
        moderators: the given users except muted/inactive ones (their saved roles come back later), others: only the author"""
        server = ctx.guild
        if is_mod and len(user_ids) > 0:
            found        = [server.get_member(user_id) for user_id in user_ids]
            user_errors  = [f"<@{user_id}>" for user_id, member in zip(user_ids, found) if member is None]
            saved_errors = [member.mention for member in found if member is not None and utl_r.has_saved_roles(server, member)]
            members      = [member for member in found if member is not None and member.mention not in saved_errors]
            if len(members) == 0:
                await ctx.send(SAVED_ROLES_ERROR.format(who="These members are", prefix=ctx.bot.prfx) if saved_errors else "Error: Could not find the given user(s).")
            return members, user_errors, saved_errors

        if any(user_id != ctx.author.id for user_id in user_ids):
            await ctx.send(f"Error: Only moderators can change the roles of other users. {utl_g.emoji('pensive')}")
            return [], [], []
        blocker = utl_r.self_assign_blocker(server, ctx.author)
        if blocker is not None:
            reason = {"timeout":     "while you are muted",
                      "inactivity":  f"while you are marked as inactive, use `{ctx.bot.prfx}letmeout` first",
                      "access wall": "before you are verified"}[blocker]
            await ctx.send(f"You can't change your roles {reason}. {utl_g.emoji('pensive')}")
            return [], [], []
        return [ctx.author], [], []



    async def edit_member_roles(members: list, to_change: list, assign: bool, radio_removals: set) -> tuple[list[str], str]:
        """adds or removes the roles, radio_removals: IDs of roles removed when assigning; returns (members it failed for, why it stopped early or '')"""
        failed = []
        for i, member in enumerate(members):
            if assign:
                new_roles = [r for r in member.roles if r.id not in radio_removals or r in to_change]
                new_roles += [role for role in to_change if role not in new_roles]
            else:
                new_roles = [r for r in member.roles if r not in to_change]
            new_roles = [r for r in new_roles if not r.is_default()]
            try:
                if set(new_roles) != set(r for r in member.roles if not r.is_default()):
                    await member.edit(roles=new_roles)
            except Exception as e:
                utl_s.debug(f"Error while (un)assigning roles of {member.name}: {e}")
                if utl_d.is_mfa_error(e): # every further role edit would fail the same way: the rest isn't tried
                    return failed + [m.mention for m in members[i:]], utl_d.error_text(e)
                failed.append(member.mention)
        return failed, ""



    async def role_assigning(ctx, text: str, mode: str) -> None:
        """mode: 'assign', 'unassign' or 'toggle'"""
        server = ctx.guild
        if text.strip() == "":
            await ctx.send("Error: Command needs a role argument.")
            return

        is_mod = RoleFunctions.can_manage_roles(ctx)
        roles, role_errors, user_ids = RoleFunctions.parse_role_args(server, text)
        if len(roles) == 0:
            await ctx.send(f"Error: No valid role. {utl_g.emoji('pensive')}")
            return

        members, user_errors, saved_errors = await RoleFunctions.target_members(ctx, user_ids, is_mod)
        if len(members) == 0:
            return

        # assignability: regular users only roles set assignable (never special roles), moderators all roles without extra permissions
        utl_r.update_role_database(ctx.bot, server)
        rows     = utl_r.get_role_rows(server.id)
        special  = utl_r.special_role_ids(server.id)
        baseline = utl_r.baseline_permissions(ctx.bot, server)
        penalty  = utl_r.penalty_role_ids(server) # also not for mods: they go with mute and the inactivity filter, which save the roles
        assignability_errors = []
        to_change = []
        for role in roles:
            if role.managed or role.id in penalty or utl_r.extra_permissions(role, baseline) or (not is_mod and not utl_r.self_assignable(role, rows, special, baseline)):
                assignability_errors.append(role.mention)
            else:
                to_change.append(role)

        if len(to_change) == 0:
            await ctx.send(f"No assignable role provided. {utl_g.emoji('pensive')}\n-# See `{ctx.bot.prfx}roles` for all assignable roles.")
            return

        if mode == "toggle":
            assign = any(role not in member.roles for role in to_change for member in members)
        else:
            assign = (mode == "assign")

        # radiobutton categories: one role per category, the other roles of the category get removed
        radio_removals = set()
        if assign:
            radio = {}
            for role in to_change:
                category = rows.get(role.id, {}).get("category", "none")
                if category != "none" and utl_r.is_radiobutton_category(server.id, category):
                    radio.setdefault(category, []).append(role)
            doubles = [category for category, radio_roles in radio.items() if len(radio_roles) > 1]
            if doubles:
                await ctx.send(f"Error: Members can only have one role of category `{'`, `'.join(doubles)}` at a time. {utl_g.emoji('pensive')}")
                return
            for category, (role,) in radio.items():
                others = [server.get_role(role_id) for role_id, row in rows.items() if row["category"] == category and role_id != role.id]
                radio_removals |= {other.id for other in others if other is not None and utl_r.radio_removable(other, special, baseline)}

        failed, stopped = await RoleFunctions.edit_member_roles(members, to_change, assign, radio_removals)

        s = "s" if len(to_change) > 1 else ""
        if len(role_errors) + len(user_errors) + len(saved_errors) + len(assignability_errors) + len(failed) == 0:
            if assign:
                await ctx.send(f"Successfully assigned role{s}! {utl_g.emoji('yay')}")
            else:
                await ctx.send(f"Successfully unassigned role{s}! {utl_g.emoji('thumbs_up')}")
            return

        action, direction = ("assign", "to") if assign else ("unassign", "from")
        successful = [member.mention for member in members if member.mention not in failed]
        lines = [f"Successfully {action}ed {', '.join([role.mention for role in to_change])} {direction} {', '.join(successful)}"] if successful else [f"Command failed {utl_g.emoji('cry')}"]
        for label, errors in [("Unknown roles", role_errors), ("Roles that are not assignable", assignability_errors), ("Unknown users", user_errors),
                              ("Muted or inactive users (their saved roles come back later)", saved_errors), (f"Could not {action} {direction}", failed)]:
            if len(errors) > 0:
                lines += [f"\n{label}:", ', '.join(errors)]
        if stopped:
            lines += ["\nStopped:", stopped]
        await utl_d.multi_embed_message(ctx, f"Role {action}ing attempt", lines, WARNING_COLOUR if successful else FAILURE_COLOUR, "")



    async def designate(ctx, text: str) -> None:
        """assign/unassign any role (also with extra permissions) below the invoker's highest role"""
        server = ctx.guild
        roles, _, user_ids = RoleFunctions.parse_role_args(server, text)
        if len(roles) != 1 or len(user_ids) != 1:
            await ctx.send(f"Error: Command needs exactly one @user mention and one role.\ni.e. `{ctx.bot.prfx}designate @user <role>`")
            return

        role   = roles[0]
        member = server.get_member(user_ids[0])
        if member is None:
            await ctx.send("Error: Could not find this member.")
            return
        if role.managed:
            await ctx.send("Error: This role is managed by an integration and cannot be (un)assigned.")
            return
        if role.id in utl_r.penalty_role_ids(server):
            await ctx.send(PENALTY_ROLE_ERROR.format(prefix=ctx.bot.prfx))
            return
        if utl_r.has_saved_roles(server, member):
            await ctx.send(SAVED_ROLES_ERROR.format(who="This member is", prefix=ctx.bot.prfx))
            return
        if role >= ctx.author.top_role and ctx.author != server.owner:
            await ctx.send("Error: You can only designate roles below your own highest role.")
            return
        if role >= server.me.top_role:
            await ctx.send("Error: This role is above my highest role, I can't (un)assign it.")
            return

        higher = utl_r.extra_permissions(role, utl_r.baseline_permissions(ctx.bot, server))
        if len(higher) > 0 and role not in member.roles:
            if not await utl_d.confirmation_check(ctx, f"`Confirmation required:` This role has higher permissions such as {', '.join(higher)}.\nRespond with `yes` or click ✅ to continue."):
                return

        try:
            if role in member.roles:
                await member.remove_roles(role)
                await ctx.send(f"Successfully removed `{role.name}` from `{member.name}`! {utl_g.emoji('yay')}")
            else:
                await member.add_roles(role)
                await ctx.send(f"Successfully assigned `{role.name}` to `{member.name}`! {utl_g.emoji('yay')}")
        except Exception as e:
            await ctx.send(f"Error while trying to (un)assign `{role.name}`: {utl_d.error_text(e)}")



    async def mass_assign(ctx, text: str, assign: bool) -> None:
        server = ctx.guild
        role   = utl_r.find_role(server, text) if text.strip() else None
        if role is None or role.is_default() or role.managed:
            await ctx.send(f"Error: No valid role argument. {utl_g.emoji('pensive')}")
            return
        if role.id in utl_r.penalty_role_ids(server):
            await ctx.send(PENALTY_ROLE_ERROR.format(prefix=ctx.bot.prfx))
            return
        if role >= ctx.author.top_role and ctx.author != server.owner:
            await ctx.send("Error: You can only (un)assign roles below your own highest role.")
            return
        if role >= server.me.top_role:
            await ctx.send("Error: This role is above my highest role, I can't (un)assign it.")
            return

        higher = utl_r.extra_permissions(role, utl_r.baseline_permissions(ctx.bot, server))
        if "manage_guild" in higher or "administrator" in higher:
            await ctx.send(f"Error: I shall not {'make everyone basically a mod' if assign else 'remove a mod role from everyone'}. {utl_g.emoji('unleashed')}")
            return
        if assign and len(higher) > 0:
            await ctx.send(f"{utl_g.emoji('attention')} Warning: The role you are about to assign to everyone has higher permissions.```{' '.join(higher)}```"[:2000])

        # bots don't get it, and muted/inactive members neither (their saved roles come back later, the role would be mixed up with them)
        if assign:
            targets = [member for member in server.members if role not in member.roles and not member.bot and not utl_r.has_saved_roles(server, member)]
        else:
            targets = list(role.members)
        question = f"Are you sure you want to {'assign' if assign else 'unassign'} the role `{role.name}` {'to' if assign else 'from'} all {len(targets)} current members{' (except bots and muted or inactive members)' if assign else ''}? Respond with `yes` or click ✅ to confirm."
        if not await utl_d.confirmation_check(ctx, question):
            return

        errors = []
        async with ctx.typing():
            for member in targets:
                try:
                    await (member.add_roles if assign else member.remove_roles)(role)
                except Exception as e:
                    if utl_d.is_mfa_error(e): # every further role edit would fail the same way
                        await ctx.send(f"Stopped: {utl_d.error_text(e)}")
                        return
                    errors.append(member.name)

        text = f"Finished {'assigning' if assign else 'unassigning'} role {'to' if assign else 'from'} everyone"
        await ctx.send((f"{text}, except: {', '.join(errors)}" if errors else f"{text}.")[:2000])



    #########################################################################################################
    ##                                       role information                                              ##
    #########################################################################################################


    async def show_roles(ctx, all_roles: bool) -> None:
        server = ctx.guild
        utl_r.update_role_database(ctx.bot, server)
        rows     = utl_r.get_role_rows(server.id)
        special  = utl_r.special_role_ids(server.id)
        baseline = utl_r.baseline_permissions(ctx.bot, server)

        categories = {}
        for role in reversed(server.roles):
            row = rows.get(role.id)
            if row is None:
                continue
            if not all_roles and not utl_r.self_assignable(role, rows, special, baseline):
                continue
            categories.setdefault(row["category"], []).append(utl_t.clean_text(role.name))

        if len(categories) == 0:
            await ctx.send(f"There are no self-assignable roles. Mods would need to use `{ctx.bot.prfx}set assignability` to change that.")
            return

        if not all_roles:
            categories = {category: sorted(names, key=str.lower) for category, names in categories.items()}
        footer = "" if all_roles else f"Use {ctx.bot.prfx}role <role name> to assign/unassign a role."
        await utl_r.send_category_embeds(ctx, "All Server Roles" if all_roles else "Assignable Roles", categories, ROLES_COLOUR if all_roles else ASSIGNABLE_COLOUR)
        if footer:
            await ctx.send(f"-# {footer}")



    async def user_roles(ctx, args: list[str]) -> None:
        member = utl_mod.find_member(ctx.guild, args) if len(args) > 0 else ctx.author
        if member is None:
            await ctx.send("Could not find user :(")
            return
        roles = [role.mention for role in reversed(member.roles) if not role.is_default()]
        embed = discord.Embed(title=f"Roles of {utl_t.clean_text(member.display_name)}", description=(' '.join(roles) or "*no roles*")[:4096], color=member.colour.value or ROLES_COLOUR)
        await ctx.send(embed=embed)



    async def who_has_role(ctx, text: str) -> None:
        role = utl_r.find_role(ctx.guild, text) if text.strip() else None
        if role is None:
            await ctx.send("Role doesn't exist :(")
            return
        names = sorted([utl_t.clean_text_escape_markdown(member.name) for member in role.members], key=str.lower)
        embed = discord.Embed(title=f"Members with role {utl_t.clean_text(role.name)}:", description=('\n'.join(names) or "*nobody*")[:4096], color=role.colour.value or ROLES_COLOUR)
        embed.set_footer(text=f"found {len(names)} members")
        await ctx.send(embed=embed)



    async def who_has_no_role(ctx) -> None:
        # like the hourly role check: roles nobody can give or take (booster, integration roles) don't count, bots aren't listed
        names = sorted([utl_t.clean_text_escape_markdown(member.name) for member in ctx.guild.members if not member.bot and all(utl_d.is_fixed_role(role) for role in member.roles)], key=str.lower)
        embed = discord.Embed(title="Members without any role:", description=('\n'.join(names) or "*nobody*")[:4096], color=ROLES_COLOUR)
        embed.set_footer(text=f"found {len(names)} members")
        await ctx.send(embed=embed)



    async def show_permissions(ctx, text: str, kind: str) -> None:
        """kind: 'user', 'role' or 'any' (mention decides)"""
        server = ctx.guild
        text   = text.strip()
        if kind == "any":
            kind = "role" if text.startswith("<@&") else ("user" if text.startswith("<@") else "")
            if kind == "":
                await ctx.send("Command needs a @user or @role mention as argument.")
                return

        if kind == "role":
            role = utl_r.find_role(server, text) if text else None
            if role is None:
                await ctx.send("Could not find role :(")
                return
            embed = RoleFunctions.perms_embed(ctx.bot, server, f"Role permissions of {utl_t.clean_text(role.name)}", role.permissions)
            embed.set_footer(text=f"role id: {role.id}")
            await ctx.send(embed=embed)
        else:
            member = utl_mod.find_member(server, text.split()) if text else None
            if member is None:
                await ctx.send("Could not find user :(")
                return
            embed = RoleFunctions.perms_embed(ctx.bot, server, f"User permissions of {utl_t.clean_text(member.name)}", member.guild_permissions)
            embed.set_footer(text=f"user id: {member.id}")
            await ctx.send(embed=embed)



    #########################################################################################################
    ##                                       role management                                               ##
    #########################################################################################################


    async def role_update(ctx) -> None:
        utl_r.update_role_database(ctx.bot, ctx.guild)
        await ctx.send("Updated role database.")



    async def role_colour(ctx, args: list[str]) -> None:
        if len(args) < 2:
            await ctx.send(f"Error: Command needs 2 arguments.\nUse `{ctx.bot.prfx}rolecolour <role> #<HEX code>` (or just `#` for no colour).")
            return

        def is_colour(arg: str) -> bool:
            return arg == "#" or (arg.startswith("#") and utl_r.is_hexcolour(arg))

        if is_colour(args[-1]):
            role_text, colour_arg = ' '.join(args[:-1]), args[-1]
        elif is_colour(args[0]): # in case arguments were swapped
            role_text, colour_arg = ' '.join(args[1:]), args[0]
        else:
            await ctx.send("Error: No valid HEX colour argument. Make sure it has the format `#A1B2C3`.")
            return

        role = utl_r.find_role(ctx.guild, role_text)
        if role is None or role.is_default():
            await ctx.send(f"Error: No valid role argument. {utl_g.emoji('pensive')}")
            return
        if role >= ctx.author.top_role and ctx.author != ctx.guild.owner:
            await ctx.send("Error: You can only change roles below your own highest role.")
            return

        colour = 0 if colour_arg == "#" else utl_r.hexcolour_to_int(colour_arg)
        try:
            await role.edit(colour=discord.Colour(colour))
        except Exception as e:
            await ctx.send(f"Error while trying to change the colour: {utl_d.error_text(e)}")
            return

        utl_r.update_role_database(ctx.bot, ctx.guild)
        await ctx.send(embed=discord.Embed(description=f"Successfully changed colour of {role.mention} to `{colour_arg if colour else 'none'}`! {utl_g.emoji('yay')}", color=colour))



    async def new_role(ctx, args: list[str]) -> None:
        """<name> [#HEX] [category]"""
        if len(args) == 0:
            await ctx.send(f"Command needs arguments.\nUse `{ctx.bot.prfx}newrole <new role name> #<HEX colour> <category name>` to create a new role.\nColour and category are optional. HEX code must start with a `#` like `#FF0000` for red, or be just `#` for no colour.")
            return

        server   = ctx.guild
        colour   = 0
        category = "none"
        name_args = list(args)

        if len(args) >= 3 and args[-2].startswith("#"):
            colour_arg, category = args[-2], args[-1].lower()
            name_args = args[:-2]
        elif len(args) >= 2 and args[-1].startswith("#"):
            colour_arg = args[-1]
            name_args = args[:-1]
        else:
            colour_arg = ""

        if colour_arg not in ["", "#"]:
            if not utl_r.is_hexcolour(colour_arg):
                await ctx.send("Error: Invalid HEX colour, it needs to have the form `#A1B2C3`.")
                return
            colour = utl_r.hexcolour_to_int(colour_arg)

        role_name = ' '.join(name_args).strip()
        if role_name == "":
            await ctx.send("Error: Missing role name.")
            return
        if role_name.lower() in [r.name.lower() for r in server.roles]:
            await ctx.send(f"Role with this name already exists! {utl_g.emoji('surprised')}")
            return

        utl_r.update_role_database(ctx.bot, server)
        rows = utl_r.get_role_rows(server.id)
        category_rows = [row for row in rows.values() if row["category"] == category]
        reaction_categories = [setting["category"] for setting in utl_r.get_reaction_settings(server.id, only_active=False)]

        if category != "none" and len(category_rows) == 0 and category not in reaction_categories:
            existing = sorted(set(row["category"] for row in rows.values()) | set(reaction_categories))
            if not await utl_d.confirmation_check(ctx, f"The role category `{category}` doesn't exist yet. Respond with `yes` or click ✅ to create it.\nExisting categories:```{', '.join(existing)[:1800] or 'none'}```"):
                return

        # new roles are assignable if all other roles of their category are
        assignable = category != "none" and len(category_rows) > 0 and all(row["assignable"] for row in category_rows)

        try:
            role = await server.create_role(name=role_name, colour=discord.Colour(colour), permissions=discord.Permissions.none()) # without: discord's default permissions
        except Exception as e:
            await ctx.send(f"Error while trying to create role: {utl_d.error_text(e)}")
            return

        utl_r.update_role_database(ctx.bot, server)
        conS = sqlite3.connect(f'databases/{server.id}/serversettings.db')
        curS = conS.cursor()
        curS.execute("UPDATE roles SET category = ?, assignable = ? WHERE role_id = ?", (category, assignable, role.id))
        conS.commit()

        text = f"Created role: {role.mention}\nof category: `{category}`\nwith colour: `{colour_arg if colour else 'none'}`\nAssignability: `{assignable}`"
        await ctx.send(embed=discord.Embed(description=text, color=colour))



    async def remove_role(ctx, text: str) -> None:
        server = ctx.guild
        role   = utl_r.find_role(server, text) if text.strip() else None
        if role is None or role.is_default():
            await ctx.send("This role seems to not exist... :O")
            return
        if role >= ctx.author.top_role and ctx.author != server.owner:
            await ctx.send("Error: You can only delete roles below your own highest role.")
            return

        higher = utl_r.extra_permissions(role, utl_r.baseline_permissions(ctx.bot, server))
        question = f"Are you sure you want to delete {role.mention} ({len(role.members)} members)?"
        if len(higher) > 0:
            question = f"{utl_g.emoji('attention')} The role {role.mention} has higher permissions:```{', '.join(higher)}```" + question
        if not await utl_d.confirmation_check(ctx, question + "\nRespond with `yes` or click ✅ to delete."):
            return

        try:
            await role.delete()
        except Exception as e:
            await ctx.send(f"Error occurred while trying to delete role! {utl_g.emoji('cry')}\n`{utl_d.error_text(e)}`")
            return

        utl_r.update_role_database(ctx.bot, server)
        await ctx.send(f"The role `{role.name}` haveth been deleted! {utl_g.emoji('unleashed')}")



    #########################################################################################################
    ##                                        reaction roles                                               ##
    #########################################################################################################


    def reaction_role_problems(bot, server, categories: list[str] = None) -> dict:
        """problems with role emoji of roles in active reaction role categories (or the given ones): missing, unusable, duplicate
        only roles that get a react count (self-assignable ones, the embeds leave out the others)"""
        rows     = utl_r.get_role_rows(server.id)
        special  = utl_r.special_role_ids(server.id)
        baseline = utl_r.baseline_permissions(bot, server)
        active   = [setting["category"] for setting in utl_r.get_reaction_settings(server.id)]
        # roles in active categories, of these the risky ones and the ones that get a react, of these the ones in the given categories
        in_cats  = {role_id: row for role_id, row in rows.items() if row["category"] in active and server.get_role(role_id) is not None}
        risky    = [role_id for role_id in in_cats if utl_r.extra_permissions(server.get_role(role_id), baseline)]
        reacted  = {role_id: row for role_id, row in in_cats.items() if utl_r.self_assignable(server.get_role(role_id), rows, special, baseline)}
        relevant = {role_id: row for role_id, row in reacted.items() if categories is None or row["category"] in categories}
        if categories is not None:
            risky = [role_id for role_id in risky if in_cats[role_id]["category"] in categories]
            active = [category for category in active if category in categories]

        missing  = [role_id for role_id, row in relevant.items() if row["emoji"] == ""]
        unusable = [role_id for role_id, row in relevant.items() if row["emoji"] != "" and not utl_r.is_usable_emoji(bot, row["emoji"])]
        too_many = [category for category in active if len([row for row in relevant.values() if row["category"] == category]) > 20]

        duplicates = {}
        emoji_rows = [(role_id, row["emoji"]) for role_id, row in relevant.items() if row["emoji"] != ""]
        for role_id, emoji in emoji_rows:
            same = [r_id for r_id, other in emoji_rows if utl_r.same_emoji(emoji, other)]
            if len(same) > 1:
                duplicates[emoji] = same
        return {"missing": missing, "unusable": unusable, "duplicates": duplicates, "risky": risky, "too many": too_many}



    def problem_lines(server, problems: dict) -> list[str]:
        lines = []
        if problems["missing"]:
            lines += ["**Roles without emoji:**", ' '.join([f"<@&{r}>" for r in problems["missing"]])]
        if problems["unusable"]:
            rows = utl_r.get_role_rows(server.id)
            lines += ["**Roles with emoji I can't use:**"] + [f"<@&{r}>: {rows[r]['emoji']}" for r in problems["unusable"]]
        if problems["duplicates"]:
            lines += ["**Duplicate emoji:**"] + [f"{emoji}: {' '.join([f'<@&{r}>' for r in role_ids])}" for emoji, role_ids in problems["duplicates"].items()]
        if problems["risky"]:
            lines += ["**Roles with higher permissions (will not be assigned via react):**", ' '.join([f"<@&{r}>" for r in problems["risky"]])]
        if problems["too many"]:
            lines += ["**Categories with more than 20 roles (discord allows max. 20 reactions per message):**", ', '.join(problems["too many"])]
        return lines



    async def check_role_emoji(ctx) -> None:
        utl_r.update_role_database(ctx.bot, ctx.guild)
        problems = RoleFunctions.reaction_role_problems(ctx.bot, ctx.guild)
        lines    = RoleFunctions.problem_lines(ctx.guild, problems)
        if len(lines) == 0:
            await ctx.send(f"All good. {utl_g.emoji('thumbs_up')}")
            return
        await utl_d.multi_embed_message(ctx, "⚠️ Problems with reaction roles", lines, 0xFFC700, "Only roles of active reaction role categories were checked.")



    def reaction_embed_parts(setting: dict, roles: list, rows: dict) -> tuple[str, list[str], int, str]:
        """(header, lines, colour, footer) of the embed of one reaction role category (rows: role rows with the emoji)"""
        if setting["header"]:
            header = setting["header"]
        else:
            header = f"React to choose a {setting['category']} role!" if setting["radiobutton"] else f"React to choose {setting['category']} roles!"
        if setting["footer"]:
            footer = setting["footer"]
        else:
            footer = "A second react will automatically remove the role from your first react." if setting["radiobutton"] else "Remove react to remove role."
        lines  = [line for line in str(setting["text"] or "").replace("\\n", "\n").split("\n") if line.strip() != ""]
        lines += [f"{rows[role.id]['emoji']} {role.mention}" for role in roles]
        return header, lines, utl_s.force_integer(setting["colour"] or 0), footer



    async def reaction_role_embed(ctx, setting: dict, roles: list, rows: dict, channel) -> int:
        """sends embed of one reaction role category with reacts, returns message ID"""
        header, lines, colour, footer = RoleFunctions.reaction_embed_parts(setting, roles, rows)
        message = await utl_d.multi_embed_message(ctx, header, lines, colour, footer, channel)
        for role in roles:
            try:
                await message.add_reaction(rows[role.id]["emoji"])
            except Exception as e:
                utl_s.debug(f"Error while trying to add reaction {rows[role.id]['emoji']}: {e}")
        return message.id



    async def edit_reaction_embed(message, setting: dict, roles: list, rows: dict) -> bool:
        """updates an existing embed in place, so it keeps its reactions: only possible if the reactions keep their order (roles only added or removed at the end)
        and the embed still fits into one message, returns False if it has to be sent anew"""
        header, lines, colour, footer = RoleFunctions.reaction_embed_parts(setting, roles, rows)
        chunks = utl_d.chunk_text(lines, 4000)
        old    = [str(reaction.emoji) for reaction in message.reactions if reaction.me]
        new    = [rows[role.id]["emoji"] for role in roles]
        if len(chunks) != 1 or len(message.embeds) != 1 or not all(utl_r.same_emoji(a, b) for a, b in zip(old, new)):
            return False

        title, footer = utl_s.shorten(header, 256), utl_s.shorten(footer, 1544).strip() # (as in multi_embed_message)
        embed = message.embeds[0]
        if (embed.title or "", embed.description or "", embed.footer.text or "", embed.colour.value if embed.colour else 0) != (title, chunks[0], footer, colour):
            embed = discord.Embed(title=title, description=chunks[0], color=colour)
            if footer != "":
                embed.set_footer(text=footer)
            await message.edit(embed=embed)
        for emoji in new[len(old):]:
            await message.add_reaction(emoji)
        for emoji in old[len(new):]:
            try:
                await message.clear_reaction(emoji) # (role no longer in the list)
            except Exception as e:
                utl_s.debug(f"Could not clear reaction {emoji}: {e}")
        return True



    async def sync_reaction_embeds(ctx, channel, column: str, shown: list[tuple], removed: list[dict], provided: list[str], rows: dict) -> tuple[list[int], list[str], list[str]]:
        """brings the reaction role embeds of one channel up to date, keeping the existing embeds and their reactions where possible:
        an embed is edited if it is still in the right place and its reactions keep their order, otherwise it and all embeds after it are sent anew
        (new messages come last, so the order of the categories stays), the old message is deleted only after the new one was sent
        shown: (setting, roles) in the order of the categories, removed: settings whose embed goes (switched off, not shown here, no roles),
        provided: categories to update (None: all, the others are only sent anew if their place needs it)
        returns (message IDs of the embeds now in the channel, categories sent anew without being asked for, errors)"""
        conS = sqlite3.connect(f'databases/{ctx.guild.id}/serversettings.db')
        curS = conS.cursor()
        def save(category: str, message_id: int) -> None:
            curS.execute(f"UPDATE reaction_role_settings SET {column} = ? WHERE role_category = ?", (message_id, category)) # (column names only come from code)
            conS.commit()

        current, extra, failed = [], [], []
        in_order, last_id = True, 0
        for setting, roles in shown:
            category = setting["category"]
            asked    = provided is None or category in provided
            old      = await RoleFunctions.fetch_reaction_embed(channel, setting[column])
            if not asked and old is None:
                continue # (not asked for and not in the channel: stays away)
            try:
                if in_order and old is not None and old.id > last_id and (not asked or await RoleFunctions.edit_reaction_embed(old, setting, roles, rows)):
                    last_id = old.id
                    current.append(old.id)
                    continue
                in_order = False
                if not asked:
                    extra.append(category)
                message_id = await RoleFunctions.reaction_role_embed(ctx, setting, roles, rows, channel)
            except Exception as e:
                failed.append(f"`{category}` in {channel.mention}: {utl_d.error_text(e)}")
                if old is not None:
                    current.append(old.id) # (the old embed stays in use, also for the order of the ones after it)
                    if in_order:
                        last_id = old.id
                continue
            current.append(message_id)
            save(category, message_id)
            await RoleFunctions.delete_reaction_embed(old)

        for setting in removed:
            await RoleFunctions.delete_reaction_embed(await RoleFunctions.fetch_reaction_embed(channel, setting[column]))
            save(setting["category"], -1)
        return current, extra, failed



    async def delete_reaction_embed(message) -> None:
        """deletes an earlier reaction role embed (None: nothing to do)"""
        if message is None:
            return
        try:
            await message.delete()
        except Exception as e:
            utl_s.debug(f"Could not delete earlier reaction role embed {message.id}: {e}")



    async def fetch_reaction_embed(channel, message_id: int):
        """the earlier reaction role embed of a category, None without channel or if it's gone"""
        if channel is None or message_id <= 0:
            return None
        try:
            return await channel.fetch_message(message_id)
        except Exception:
            return None



    async def reaction_role_channels(ctx) -> tuple:
        """(role channel, access wall role channel or None, whether the latter is in use), role channel None after sending an error
        the access wall role channel shows the marked categories a second time, for members behind the access wall"""
        server, prefix = ctx.guild, ctx.bot.prfx
        role_channel = utl_d.get_special_channel(server, "role channel")
        if role_channel is None:
            await ctx.send(f"Error: No valid role channel set. Use `{prefix}set rolechannel <#channel>`.")
            return None, None, False

        wall_channel = utl_d.get_special_channel(server, "access wall role channel")
        wall_on      = utl_r.access_wall_features_on(server.id)
        if wall_on and wall_channel is None:
            await ctx.send(f"Warning: Access wall reaction roles are on, but no access wall role channel is set (`{prefix}set accesswallrolechannel <#channel>`). Only the role channel is updated.")
        if wall_channel is not None and wall_channel.id == role_channel.id:
            await ctx.send("Warning: The access wall role channel is the same as the role channel, reactions there would only count for the regular embeds. Only the role channel is updated.")
            wall_channel = None
        return role_channel, wall_channel, wall_on and wall_channel is not None



    async def rc_report(ctx, notes: list[str], too_many: list[str], skipped: list, wall_skipped: list, wall_channel, failed: list[str]) -> None:
        """the messages after an update of the reaction roles
        too_many: categories with more than 20 roles, skipped, wall_skipped: roles left out of the role channel and of the access wall role channel"""
        for note in notes:
            await ctx.send(note[:2000])
        if too_many:
            await ctx.send(f"Warning: Categories with more than 20 roles, only the first 20 get a reaction: {', '.join(too_many)}")
        if skipped:
            text = f"Left out special roles, roles with higher permissions and roles that aren't assignable: {' '.join(role.mention for role in skipped)}"
            await ctx.send(text[:1900] + f"\n-# Use `{ctx.bot.prfx}set assignability` to make roles assignable.", allowed_mentions=discord.AllowedMentions.none())
        revealing = [role for role in wall_skipped if role not in skipped]
        if revealing:
            text = f"Left out of {wall_channel.mention}, as they let members behind the access wall see more channels: {' '.join(role.mention for role in revealing)}"
            await ctx.send(text[:1900], allowed_mentions=discord.AllowedMentions.none())
        if failed:
            await ctx.send(("Error: Could not update these embeds:\n" + '\n'.join(failed))[:1900])
        await ctx.send("Done." if not failed else "Done, with errors.")



    async def rc_update(ctx, args: list[str]) -> None:
        server = ctx.guild
        prefix = ctx.bot.prfx

        if not utl_g.functionality_enabled(server.id, "reaction roles"):
            if not await utl_d.confirmation_check(ctx, "Reaction role feature is turned off. Enable it?\nRespond with `yes` or click ✅ to turn it on and continue."):
                return
            utl_g.set_functionality(server.id, "reaction roles", active=True)
            await ctx.send("Reaction role feature is turned on. Continuing...")

        role_channel, wall_channel, wall_on = await RoleFunctions.reaction_role_channels(ctx)
        if role_channel is None:
            return

        utl_r.update_role_database(ctx.bot, server)
        all_settings = utl_r.get_reaction_settings(server.id, only_active=False)
        active       = [setting for setting in all_settings if setting["active"]]
        provided     = None
        if len(args) > 0:
            provided = [arg.lower() for arg in args]
            unknown  = [cat for cat in provided if cat not in [setting["category"] for setting in active]]
            if len(unknown) > 0:
                await ctx.send(f"Error: Some of the role categories are not enabled in the reaction role settings:```{', '.join(unknown)}```Use `{prefix}set reactrolecat <category name> on`.")
                return
        if len(active) == 0:
            await ctx.send(f"There are no enabled reaction role categories. Use `{prefix}set reactrolecat <category name> on`.")
            return
        asked = lambda setting: provided is None or setting["category"] in provided

        # roles with problems would break the embeds
        problems = RoleFunctions.reaction_role_problems(ctx.bot, server, [setting["category"] for setting in active if asked(setting)])
        blocking = {key: value for key, value in problems.items() if key in ["missing", "unusable", "duplicates"]}
        if any(len(value) > 0 for value in blocking.values()):
            await utl_d.multi_embed_message(ctx, "Error: Problems with reaction roles", RoleFunctions.problem_lines(server, {**problems, "risky": [], "too many": []}), 0xFFC700, f"Fix these with {prefix}set rolemoji first.")
            return

        sorting    = (utl_g.get_functionality(server.id, "reaction roles")[1] or "by rank").lower()
        rows       = utl_r.get_role_rows(server.id)
        special    = utl_r.special_role_ids(server.id)
        baseline   = utl_r.baseline_permissions(ctx.bot, server)
        # (channel, message ID column, whether the category is shown there, whether a role is handed out there)
        targets = [(role_channel, "msg_id", lambda setting: True, lambda role: utl_r.self_assignable(role, rows, special, baseline)),
                   (wall_channel, "wall_msg_id", lambda setting: wall_on and setting["access_wall"], lambda role: utl_r.assignable_behind_wall(server, role, rows, special, baseline))]
        skipped, notes, failed, current = {"msg_id": [], "wall_msg_id": []}, [], [], {}

        async with ctx.typing():
            for channel, column, shows, handed_out in targets:
                shown, removed = [], [] # categories with their roles, categories whose earlier embed goes
                for setting in all_settings:
                    if setting["active"] and shows(setting):
                        category_roles = [role for role in reversed(server.roles) if rows.get(role.id, {}).get("category") == setting["category"]]
                        if sorting == "alphabetical":
                            category_roles.sort(key=lambda r: r.name.lower())
                        # only roles the reaction role process hands out get a react (not special, unassignable or risky ones)
                        roles = [role for role in category_roles if handed_out(role)][:20]
                        if asked(setting):
                            skipped[column] += [role for role in category_roles if not handed_out(role)]
                        if roles:
                            shown.append((setting, roles))
                            continue
                        if asked(setting):
                            notes.append(f"Skipped category `{setting['category']}` in {channel.mention}: no roles.")
                    if asked(setting):
                        removed.append(setting) # (switched off, not shown in this channel or without roles: the earlier embed goes)
                ids, extra, errors = await RoleFunctions.sync_reaction_embeds(ctx, channel, column, shown, removed, provided, rows) # (without channel: only resets the saved message IDs)
                if channel is role_channel or (channel is not None and wall_on): # (channels in use, the access wall role channel isn't with the feature off)
                    current[channel] = ids
                failed += errors
                if extra:
                    notes.append(f"Also sent anew in {channel.mention} to keep the order of the categories: {', '.join(f'`{category}`' for category in extra)}")

        # other messages (only for full update): the embeds that are in use stay, with their reactions
        if provided is None and await utl_d.confirmation_check(ctx, f"Delete all other messages (up to 100) in {' and '.join(channel.mention for channel in current)}? The reaction role embeds stay, with their reactions. Respond with `yes` or click ✅ to delete."):
            for channel, ids in current.items():
                try:
                    await channel.purge(limit=100, check=lambda message, ids=ids: message.id not in ids)
                except Exception as e:
                    notes.append(f"Failed to delete messages in {channel.mention}. :(\n```Error: {utl_d.error_text(e)}```")

        await RoleFunctions.rc_report(ctx, notes, problems["too many"], skipped["msg_id"], skipped["wall_msg_id"], wall_channel, failed)



    #########################################################################################################
    ##                                         inactivity                                                  ##
    #########################################################################################################


    async def let_me_out(ctx) -> None:
        server = ctx.guild
        member = ctx.author
        inactivity_role = utl_d.get_special_role(server, "inactivity role")

        if inactivity_role not in member.roles:
            await ctx.send("According to my check book you aren't marked as inactive.\nIf this is an error contact the mods.")
            return

        role_ids = utl_ia.previous_role_ids(server.id, member.id)
        previous = [role for role in [server.get_role(role_id) for role_id in role_ids] if role is not None and role != inactivity_role and not utl_d.is_fixed_role(role)]

        if len(previous) == 0:
            # fallback: verified/community role
            reference = utl_d.get_reference_role(ctx.bot, server)
            if not reference.is_default():
                previous = [reference]

        kept = [role for role in member.roles if role != inactivity_role and not role.is_default()] # (usually only fixed roles, all roles of a mod who has every role)
        try:
            await member.edit(roles=kept + [role for role in previous if role not in kept], reason="back from inactivity")
        except Exception as e:
            utl_s.debug(f"Error while restoring roles of {member.name}: {e}")
            if utl_d.is_mfa_error(e): # one by one would fail the same way: the mods need to know, the member can't fix it
                await utl_d.report_mfa_error(ctx.bot, server.id, f"{member.mention} could not get out of inactivity (`letmeout`)")
                await ctx.send("Error: I couldn't change your roles. Please contact the mods.")
                return
            try:
                await member.remove_roles(inactivity_role)
            except Exception:
                await ctx.send("Error: I couldn't change your roles. Please contact the mods.")
                return
            # one by one, so roles the bot can't give don't block the others
            for role in previous:
                try:
                    await member.add_roles(role)
                except Exception as e:
                    utl_s.debug(f"Error while restoring role {role.name} of {member.name}: {e}")

        utl_ia.set_activity_entry(server, member, utl_s.utcnow())

        try:
            await ctx.message.delete()
        except Exception:
            pass

        await utl_d.notification_send(ctx.bot, server.id, "", f"{member.mention} has broken out of inactivity! {utl_g.emoji('unleashed')}")

import asyncio
import discord
import sqlite3

from cogs.admin.fnc_settings  import SettingsFunctions    as fnc_set
from cogs.roles.utl_roles     import RoleUtils            as utl_r
from cogs.utils.utl_discord   import DiscordUtils         as utl_d
from cogs.utils.utl_general   import GeneralUtils         as utl_g
from cogs.utils.utl_simple    import SimpleUtils          as utl_s



# name: (colour, emoji)
COLOUR_ROLES = {
    "Dodger Blue":   (0x1E90FF, "🐳"),
    "Night Blue":    (0x1F3A93, "🫐"),
    "Aqua":          (0x7FDBFF, "❄️"),
    "Turquoise":     (0x40E0D0, "🦚"),
    "Rose":          (0xFF66A3, "🌺"),
    "Pink":          (0xFFB6C1, "🐷"),
    "Dark Pink":     (0xE75480, "💄"),
    "Violet":        (0x8F5BD7, "🍇"),
    "Bright Purple": (0xBF40BF, "🌌"),
    "Crimson Red":   (0xDC143C, "🦀"),
    "Orange":        (0xFF8C00, "🍊"),
    "Forest Green":  (0x228B22, "🥑"),
    "Light Green":   (0x90EE90, "🎍"),
    "Emerald Green": (0x50C878, "🎾"),
    "Amber":         (0xFFBF00, "🍯"),
    "Yellow":        (0xFFE135, "✨"),
    "Beige":         (0xE8D9B5, "🙊"),
    "Reddish Brown": (0xA0522D, "🧱"),
    "White":         (0xFFFFFF, "🐑"),
    "Black":         (0x010101, "🏴‍☠️"), # 0x000000 would be 'no colour'
}

PRONOUN_ROLES = {
    "Any/All":   "👤",
    "He/Him":    "♂️",
    "She/Her":   "♀️",
    "They/Them": "🧍",
}

TIMEOUT_SECONDS = 180



class SetupCancelled(Exception):
    pass



class SetupFunctions():

    #########################################################################################################
    ##                                       question helpers                                              ##
    #########################################################################################################


    async def ask(ctx, title: str, text: str):
        """sends question, returns answer text, None for skip, raises SetupCancelled on cancel/timeout"""
        def check(m):
            return m.author == ctx.author and m.channel == ctx.channel

        await ctx.send(f"**{title}**\n{text}\n-# (respond with `skip` to skip this step or `cancel` to end the setup)"[:2000])
        try:
            response = await ctx.bot.wait_for('message', check=check, timeout=TIMEOUT_SECONDS)
        except asyncio.TimeoutError:
            await ctx.send("Setup timed out.")
            raise SetupCancelled()

        answer = response.content.strip()
        if answer.lower() == "cancel":
            raise SetupCancelled()
        if answer.lower() == "skip":
            return None
        return answer



    async def ask_on_off(ctx, title: str, text: str):
        """True/False, None if skipped"""
        while True:
            answer = await SetupFunctions.ask(ctx, title, text + "\nRespond with `on` to enable, or `off` to disable.")
            if answer is None:
                return None
            if answer.lower() in ["on", "off"]:
                return answer.lower() == "on"
            text = "Error: Invalid input, respond with `on` or `off`."



    async def ask_yes_no(ctx, title: str, text: str) -> bool:
        answer = await SetupFunctions.ask(ctx, title, text + "\nRespond with `yes` or `no`.")
        return answer is not None and answer.lower() in ["yes", "y"]



    async def ask_channel(ctx, title: str, text: str, create_name: str, private: bool = False):
        """existing or newly created text channel, None if skipped"""
        while True:
            answer = await SetupFunctions.ask(ctx, title, text + " Respond with `create` to create a new one.")
            if answer is None:
                return None
            if answer.lower() == "create":
                overwrites = {}
                if private:
                    # hidden from @everyone, visible to the bot, the user running the setup and the moderator tier roles
                    overwrites = {ctx.guild.default_role: discord.PermissionOverwrite(view_channel=False), ctx.guild.me: discord.PermissionOverwrite(view_channel=True, send_messages=True), ctx.author: discord.PermissionOverwrite(view_channel=True)}
                    for role_id in ctx.bot.modtier_settings.get(ctx.guild.id, {}).values():
                        role = ctx.guild.get_role(utl_s.force_integer(role_id))
                        if role is not None:
                            overwrites[role] = discord.PermissionOverwrite(view_channel=True)
                try:
                    return await ctx.guild.create_text_channel(create_name, overwrites=overwrites)
                except Exception as e:
                    text = f"Error: Could not create channel ({e}). Try again, provide an existing channel or skip/cancel."
                    continue
            channel = utl_d.find_text_channel(ctx.guild, answer)
            if channel is not None and channel.permissions_for(ctx.guild.me).send_messages:
                return channel
            text = "Error: Could not find this channel or I can't write in it. Try again or skip/cancel."



    async def ask_role(ctx, title: str, text: str, create_name: str):
        """existing or newly created role, None if skipped"""
        while True:
            answer = await SetupFunctions.ask(ctx, title, text + " Respond with `create` to create a new one.")
            if answer is None:
                return None
            if answer.lower() == "create":
                try:
                    return await ctx.guild.create_role(name=create_name)
                except Exception as e:
                    text = f"Error: Could not create role ({utl_d.error_text(e)}). Try again, provide an existing role or skip/cancel."
                    continue
            role = utl_r.find_role(ctx.guild, answer)
            if role is not None and not role.is_default() and not role.managed:
                if role >= ctx.guild.me.top_role:
                    await ctx.send(f"Warning: `@{role.name}` is above my highest role, I won't be able to assign it. Move my role higher in the server settings.")
                return role
            text = "Error: Could not find this role. Try again, create or skip/cancel."



    #########################################################################################################
    ##                                       permission helpers                                            ##
    #########################################################################################################


    async def edit_overwrite(channel, target, **perms) -> bool:
        overwrite = channel.overwrites_for(target)
        overwrite.update(**perms)
        try:
            await channel.set_permissions(target, overwrite=overwrite)
            return True
        except Exception as e:
            utl_s.debug(f"Error while editing permissions of {channel.name}: {e}")
            if utl_d.is_mfa_error(e):
                raise # every further change would fail the same way: the command error handler explains it
            return False



    async def adjust_accesswall_permissions(ctx, accesswall_channel, verified_role, accesswall_role) -> None:
        """verified role gets what @everyone could do, @everyone loses access, access wall role only sees the access wall channel"""
        server   = ctx.guild
        everyone = server.default_role
        failed   = []

        snapshot = {channel.id: channel.permissions_for(everyone) for channel in server.channels} # before any change

        async with ctx.typing():
            for channel in server.channels:
                public = snapshot[channel.id]
                if channel != accesswall_channel and not public.view_channel:
                    continue # already hidden from @everyone (e.g. mod channels): nothing to change, and the bot doesn't need access
                # the bot first: without Administrator it would lose access to the channels together with @everyone
                # (and couldn't edit them anymore, send welcome messages etc.)
                if not await SetupFunctions.edit_overwrite(channel, server.me, view_channel=True, send_messages=True, read_message_history=True, add_reactions=True):
                    failed.append(channel.mention)
                    continue
                if channel == accesswall_channel:
                    results = [await SetupFunctions.edit_overwrite(channel, everyone, view_channel=False),
                               await SetupFunctions.edit_overwrite(channel, accesswall_role, view_channel=True, send_messages=True, read_message_history=True),
                               await SetupFunctions.edit_overwrite(channel, verified_role, view_channel=False)]
                else:
                    granted = {perm: True for perm in ["view_channel", "send_messages", "connect"] if getattr(public, perm)} # only add allows, keep other overwrites
                    results = [await SetupFunctions.edit_overwrite(channel, verified_role, **granted) if granted else True,
                               await SetupFunctions.edit_overwrite(channel, everyone, view_channel=False)]
                if not all(results):
                    failed.append(channel.mention)

        text = "Adjusted permissions."
        if len(failed) > 0:
            text += f"\nCould not change permissions of: {', '.join(failed)}"[:1800]
        await ctx.send(text + "\nMake sure to check and test the permissions! Especially **adjust channel categories** in case you add new channels later.")



    async def adjust_timeout_permissions(ctx, timeout_role) -> None:
        failed = []
        async with ctx.typing():
            for channel in ctx.guild.channels:
                if not await SetupFunctions.edit_overwrite(channel, timeout_role, view_channel=False, send_messages=False, send_messages_in_threads=False, add_reactions=False, connect=False):
                    failed.append(channel.mention)

        text = "Removed access of the timeout role to all channels."
        if len(failed) > 0:
            text += f"\nCould not change permissions of: {', '.join(failed)}"[:1800]
        # the role's channel overwrites also override what @everyone may see, but channels created later don't have them
        text += "\n⚠️ Note: Channels you create later need this as well (deny the timeout role access, or put them into a category that does and sync them)."
        await ctx.send(text)



    def rolechannel_verified_only(ctx) -> bool:
        """with access wall (and verified role) the roles channel is only for verified members: the access wall area stays apart (it can have its own roles channel)"""
        return utl_g.functionality_enabled(ctx.guild.id, "access wall") and utl_d.get_special_role(ctx.guild, "verified role") is not None



    async def adjust_rolechannel_permissions(ctx, role_channel) -> bool:
        """users can react but not write in the roles channel, with access wall only verified members see it, returns whether all permissions could be set"""
        server  = ctx.guild
        targets = [(server.me, {"view_channel": True, "send_messages": True, "add_reactions": True, "embed_links": True})] # (the bot first, so it keeps access)
        if SetupFunctions.rolechannel_verified_only(ctx):
            accesswall_role = utl_d.get_special_role(server, "access wall role")
            targets += [(server.default_role, {"view_channel": False})] + ([(accesswall_role, {"view_channel": False})] if accesswall_role is not None else [])
            targets += [(utl_d.get_special_role(server, "verified role"), {"view_channel": True, "send_messages": False, "add_reactions": True})]
        else:
            reference = utl_d.get_reference_role(ctx.bot, server)
            targets  += [(target, {"send_messages": False, "add_reactions": True}) for target in [server.default_role] + ([reference] if not reference.is_default() else [])]
        timeout_role = utl_d.get_special_role(server, "timeout role")
        if timeout_role is not None:
            targets.append((timeout_role, {"view_channel": False}))
        results = [await SetupFunctions.edit_overwrite(role_channel, target, **perms) for target, perms in targets]
        return all(results)



    async def adjust_accesswall_rolechannel_permissions(ctx, wall_channel) -> bool:
        """only members behind the access wall see it, and they can react but not write (verified members have the regular roles channel)"""
        server   = ctx.guild
        targets  = [(server.me, {"view_channel": True, "send_messages": True, "add_reactions": True, "embed_links": True, "read_message_history": True}),
                    (server.default_role, {"view_channel": False})]
        for key, perms in [("access wall role", {"view_channel": True, "send_messages": False, "add_reactions": True, "read_message_history": True}),
                           ("verified role", {"view_channel": False}), ("timeout role", {"view_channel": False})]:
            role = utl_d.get_special_role(server, key)
            if role is not None:
                targets.append((role, perms))
        results = [await SetupFunctions.edit_overwrite(wall_channel, target, **perms) for target, perms in targets] # (the bot first, so it keeps access)
        return all(results)



    #########################################################################################################
    ##                                         standard roles                                              ##
    #########################################################################################################


    async def create_standard_roles(ctx, category: str, roles: dict, radiobutton: bool, header: str) -> None:
        """roles: name -> (colour or None, emoji)"""
        server = ctx.guild
        conS   = sqlite3.connect(f'databases/{server.id}/serversettings.db')
        curS   = conS.cursor()
        used   = [str(item[0]) for item in curS.execute("SELECT emoji FROM roles WHERE emoji != ?", ("",)).fetchall()]

        created = []
        async with ctx.typing():
            for name, (colour, emoji) in roles.items():
                try:
                    role = await server.create_role(name=name, colour=discord.Colour(colour) if colour is not None else discord.Colour.default())
                    created.append([role, emoji if emoji not in used else ""])
                except Exception as e:
                    await ctx.send(f"Error while creating role {name}: {utl_d.error_text(e)}"[:2000])
                    break # the roles created so far are still saved below
        if len(created) == 0:
            return

        utl_r.update_role_database(ctx.bot, server)
        for role, emoji in created:
            curS.execute("UPDATE roles SET category = ?, emoji = ?, assignable = ? WHERE role_id = ?", (category, emoji, True, role.id))
        conS.commit()
        utl_r.save_reaction_category(server.id, category, True, radiobutton, header)
        await ctx.send(f"Created {category} roles!")



    #########################################################################################################
    ##                                            wizard                                                   ##
    #########################################################################################################


    async def setup(ctx) -> None:
        wizard = SetupWizard(ctx)
        try:
            await ctx.send(f"Starting setup of moderation features for **{ctx.guild.name}**. Each step waits up to {TIMEOUT_SECONDS // 60} minutes for your response.")
            await SetupFunctions.botspam_step(wizard)
            await SetupFunctions.welcome_steps(wizard)
            accesswall = await SetupFunctions.accesswall_steps(wizard)
            if not accesswall:
                await SetupFunctions.autorole_steps(wizard)
            if accesswall or utl_g.functionality_enabled(ctx.guild.id, "automatic role"):
                await SetupFunctions.timeout_steps(wizard)
            await SetupFunctions.reactionrole_steps(wizard)
            await ctx.send(f"-# Members with manage server permission count as tier 1 moderators. Use `{wizard.prefix}set modrole <1-4> <role>` to set moderator roles of the other tiers, and `{wizard.prefix}settings permissions` to see what each tier can do.")
            utl_r.update_role_database(ctx.bot, ctx.guild)
        except SetupCancelled:
            await ctx.send(f"Setup ended. Settings made so far are kept, see `{wizard.prefix}settings`.")
            return
        await ctx.send(f"✨Setup completed!✨\nThese are just the most important features. See `{wizard.prefix}settings` and `{wizard.prefix}help set` to find out about the other things you can enable/disable or customise!")



    async def botspam_step(w) -> None:
        channel = await SetupFunctions.ask_channel(w.ctx, w.title("Botspam channel"), "Please provide the channel where I will send notifications for moderators (joins/leaves, errors, etc.). It should only be visible to moderators.", "botspam", private=True)
        if channel is not None:
            await w.save_channel(channel, "botspam channel")



    async def welcome_steps(w) -> None:
        welcome = await SetupFunctions.ask_on_off(w.ctx, w.title("Welcome message"), "Do you want me to give new users a welcome message?\n(If you enable the access wall feature this will be the message that's being sent *after* verification of the user.)")
        if welcome is not None:
            await w.save_switch("welcome message", welcome)
        if not welcome:
            return
        await w.ctx.send("Make sure to disable Discord's own welcome messages:```Server Settings > Overview > System messages channel > Turn off 'Send a random welcome message when someone joins this server'```")
        channel = await SetupFunctions.ask_channel(w.ctx, w.title("General channel"), "Please provide your general channel (where welcome messages will be sent to).", "general")
        if channel is not None:
            await w.save_channel(channel, "general channel")



    async def accesswall_steps(w) -> bool:
        """access wall channel/roles, permissions and turing test, returns whether the access wall is on"""
        ctx, prefix = w.ctx, w.prefix
        accesswall = await SetupFunctions.ask_on_off(ctx, w.title("Access wall"), "Do you want to have an access wall on this server?\n(New users cannot see all channels. They get a role that makes them able to interact with mods in a dedicated access wall channel, and after being verified they lose the access wall role and get a verified role that gives them permissions to interact with the rest of the server.)")
        if accesswall is not None:
            await w.save_switch("access wall", accesswall)
        if not utl_g.functionality_enabled(w.server.id, "access wall"):
            return False

        accesswall_channel = await SetupFunctions.ask_channel(ctx, w.title("Access wall channel"), "Please provide the channel in which newcomers will be placed.", "access-wall")
        if accesswall_channel is not None:
            await w.save_channel(accesswall_channel, "access wall channel")
        verified_role = await SetupFunctions.ask_role(ctx, w.title("Verified role"), "Please provide the role for verified users.", "Verified")
        if verified_role is not None:
            await w.save_role(verified_role, "verified role")
        accesswall_role = await SetupFunctions.ask_role(ctx, w.title("Access wall role"), "Please provide the role for new, not yet verified users.", "Access Wall Dweller")
        if accesswall_role is not None:
            await w.save_role(accesswall_role, "access wall role")

        perms_adjusted = False
        if None not in [accesswall_channel, verified_role, accesswall_role]:
            text  = "Do you want me to try to automatically adjust the permissions of all channels?\n"
            text += f"1. {verified_role.mention} will get the permissions @everyone currently has\n"
            text += f"2. {accesswall_role.mention} will only be able to see and write in {accesswall_channel.mention}\n"
            text += "3. @everyone loses access to ALL channels (I keep access via my own channel permissions)"
            if await SetupFunctions.ask_yes_no(ctx, w.title("Adjust permissions?"), text):
                await SetupFunctions.adjust_accesswall_permissions(ctx, accesswall_channel, verified_role, accesswall_role)
                perms_adjusted = True
            else:
                await ctx.send("Make sure to adjust the permissions yourself!")
        await ctx.send(f"-# If members already joined, use `{prefix}verifyall` later to give them all the verified role.")

        await SetupFunctions.turing_steps(w, accesswall_role if perms_adjusted else None)
        return True



    async def turing_steps(w, accesswall_role) -> None:
        """accesswall_role: given if the permissions were adjusted, then it gets access to the turing test channel"""
        ctx, prefix = w.ctx, w.prefix
        turing = await SetupFunctions.ask_on_off(ctx, w.title("Turing test"), f"Do you want to have a mechanism that automatically removes obvious bot accounts?\n(Many bots try to bypass `check if you read the rules`-checks by just reacting with whatever the first react on a message is. The turing test kicks not yet verified users who react to a certain message, e.g. the last message in a #rules channel. Use `{prefix}set turingaction ban` to ban them instead. ||Make sure to mention in the rules to NOT react to the rules message before being verified, because it will get them removed.||)")
        if turing is not None:
            await w.save_switch("turing test", turing)
        if not turing:
            return
        channel = await SetupFunctions.ask_channel(ctx, w.title("Turing test channel"), "Please provide the channel with the permanent message for the turing test (a channel with the server rules is recommended).", "rules")
        if channel is None:
            return
        await w.save_channel(channel, "turing channel")
        if accesswall_role is not None:
            await SetupFunctions.edit_overwrite(channel, accesswall_role, view_channel=True, send_messages=False, add_reactions=True, read_message_history=True)
        await fnc_set.calibrate_turing_test(ctx, []) # tells how to calibrate later if the channel has no message yet



    async def autorole_steps(w) -> None:
        autorole = await SetupFunctions.ask_on_off(w.ctx, w.title("Automatic community role"), "Do you want new members to automatically get a member/community role?\n(This is needed to use the timeout system without access wall.)")
        if autorole is not None:
            await w.save_switch("automatic role", autorole)
        if autorole:
            role = await SetupFunctions.ask_role(w.ctx, w.title("Community role"), "Please provide the community role.", "Community")
            if role is not None:
                await w.save_role(role, "community role")



    async def timeout_steps(w) -> None:
        ctx = w.ctx
        timeout = await SetupFunctions.ask_on_off(ctx, w.title("Timeout system"), f"Do you want to enable a timeout system to mute users for a specified amount of time?\n(Muted users lose their roles and get a timeout role instead, e.g. with `{w.prefix}mute @user 2 hours`.)")
        if timeout is not None:
            await w.save_switch("timeout system", timeout)
        if not timeout:
            return
        timeout_role = await SetupFunctions.ask_role(ctx, w.title("Timeout role"), "Please provide the timeout role that muted users will get.", "Timeout")
        if timeout_role is None:
            return
        await w.save_role(timeout_role, "timeout role")
        if await SetupFunctions.ask_yes_no(ctx, w.title("Adjust permissions?"), "Do you want me to remove the access of this role to all channels? (Respond `no` if you want to adjust them yourself, e.g. to give muted users a dedicated channel.)"):
            await SetupFunctions.adjust_timeout_permissions(ctx, timeout_role)
        else:
            await ctx.send("Make sure to adjust the permissions yourself!")



    async def reactionrole_steps(w) -> None:
        ctx, prefix = w.ctx, w.prefix
        reactionroles = await SetupFunctions.ask_on_off(ctx, w.title("Reaction roles"), "Do you want to enable a reaction role system so that users can assign roles to themselves by reacting to a message in a roles channel?")
        if reactionroles is not None:
            await w.save_switch("reaction roles", reactionroles)
        if not reactionroles:
            return

        role_channel = await SetupFunctions.ask_channel(ctx, w.title("Roles channel"), "Please provide the channel for the reaction roles.", "roles")
        if role_channel is not None:
            await w.save_channel(role_channel, "role channel")
            hidden = " and visible only to verified members, not behind the access wall" if SetupFunctions.rolechannel_verified_only(ctx) else ""
            if await SetupFunctions.ask_yes_no(ctx, w.title("Adjust permissions?"), f"Do you want me to make {role_channel.mention} read-only (reactions allowed) for members{hidden}?"):
                if not await SetupFunctions.adjust_rolechannel_permissions(ctx, role_channel):
                    await ctx.send("Could not change all permissions of this channel, make sure to adjust them yourself!")

        if await SetupFunctions.ask_yes_no(ctx, w.title("Colour roles"), "Do you want me to create name colour roles (20 roles, members can pick one)?"):
            await SetupFunctions.create_standard_roles(ctx, "color", COLOUR_ROLES, True, "React to choose a name colour!")
        if await SetupFunctions.ask_yes_no(ctx, w.title("Pronoun roles"), "Do you want me to create pronoun roles?"):
            await SetupFunctions.create_standard_roles(ctx, "pronoun", {name: (None, emoji) for name, emoji in PRONOUN_ROLES.items()}, False, "React to choose your pronouns!")
        if utl_g.functionality_enabled(w.server.id, "access wall"):
            await SetupFunctions.accesswall_reactionrole_steps(w)

        text  = "To create (more) reaction role categories:\n"
        text += f"1. use `{prefix}set rolecat` to set role categories of a selection of roles\n"
        text += f"2. use `{prefix}set rolemoji` to set the reaction emojis of the roles\n"
        text += f"3. use `{prefix}set reactrolecat` to enable role categories as reaction roles\n"
        text += f"4. (optional: use `{prefix}set reactroletype <category> r` to allow users to only have one role of this category)\n"
        text += f"5. (optional: use `{prefix}set reactroleembed` to customise the embed containing the role reactions for each category)\n"
        if utl_g.functionality_enabled(w.server.id, "access wall reaction roles"):
            text += f"6. (optional: use `{prefix}set accesswallcat <category> on` to also offer a category to members behind the access wall)\n"
        text += f"\nAt the end use `{prefix}rcupdate` to send the embed messages for each reaction role category into the roles channel."
        await ctx.send(text)



    async def accesswall_reactionrole_steps(w) -> None:
        """second roles channel for members behind the access wall (only roles that don't show them any more channels)"""
        ctx, prefix = w.ctx, w.prefix
        wall_roles = await SetupFunctions.ask_on_off(ctx, w.title("Access wall reaction roles"), "Do you want members behind the access wall to be able to pick some roles already (e.g. pronouns) in a second roles channel that only they can see?\n(Only roles that don't let them see any more channels are handed out there. Verified members keep using the regular roles channel, their reactions in the second one are removed when they get verified.)")
        if wall_roles is not None:
            await w.save_switch("access wall reaction roles", wall_roles)
        if not wall_roles:
            return

        wall_channel = await SetupFunctions.ask_channel(ctx, w.title("Access wall roles channel"), "Please provide the second roles channel, for members behind the access wall.", "access-wall-roles")
        if wall_channel is not None:
            if wall_channel.id == utl_g.get_db_channel_id(w.server.id, "role channel"):
                await ctx.send(f"Error: This is the regular roles channel, the second one needs to be another channel. Set it later via `{prefix}set accesswallrolechannel <#channel>`.")
                wall_channel = None
            else:
                await w.save_channel(wall_channel, "access wall role channel")
        if wall_channel is not None:
            if utl_d.get_special_role(w.server, "access wall role") is None:
                await ctx.send(f"No access wall role is set, so I can't adjust the permissions of {wall_channel.mention}. Set it via `{prefix}set accesswallrole <role>` and adjust them yourself!")
            elif await SetupFunctions.ask_yes_no(ctx, w.title("Adjust permissions?"), f"Do you want me to make {wall_channel.mention} visible only to members behind the access wall (reactions allowed, no messages), hidden from verified members and @everyone?"):
                if not await SetupFunctions.adjust_accesswall_rolechannel_permissions(ctx, wall_channel):
                    await ctx.send("Could not change all permissions of this channel, make sure to adjust them yourself!")
            else:
                await ctx.send("Make sure to adjust the permissions yourself!")

        if any(setting["category"] == "pronoun" for setting in utl_r.get_reaction_settings(w.server.id)):
            if await SetupFunctions.ask_yes_no(ctx, w.title("Pronoun roles behind the access wall"), "Do you want the pronoun roles to be in the access wall roles channel too?"):
                utl_r.mark_access_wall_category(w.server.id, "pronoun", True)
                await ctx.send("Pronoun roles are in the access wall roles channel too!")



class SetupWizard():
    """one run of the setup: numbers the steps and saves the answers (with a confirmation message)"""

    def __init__(self, ctx) -> None:
        self.ctx    = ctx
        self.server = ctx.guild
        self.prefix = ctx.bot.prfx
        self.step   = 0

    def title(self, name: str) -> str:
        self.step += 1
        return f"Setup step {self.step}: {name}"

    async def save_channel(self, channel, key: str) -> None:
        utl_g.set_db_channel(self.server.id, key, channel.id, channel.name)
        await self.ctx.send(f"Set {key} to {channel.mention}!")

    async def save_role(self, role, key: str) -> None:
        utl_g.set_db_role(self.server.id, key, role.id, role.name)
        await self.ctx.send(f"Set {key} to `@{role.name}`!")

    async def save_switch(self, name: str, active: bool) -> None:
        utl_g.set_functionality(self.server.id, name, active=active)
        await self.ctx.send(f"{name.capitalize()} set `{'on' if active else 'off'}`!")
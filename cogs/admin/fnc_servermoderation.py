import discord

from cogs.admin.utl_moderation import ModerationUtils     as utl_mod
from cogs.roles.utl_roles      import RoleUtils           as utl_r
from cogs.utils.utl_defaults   import DEFAULT_WELCOME_VERIFIED
from cogs.utils.utl_discord    import DiscordUtils        as utl_d
from cogs.utils.utl_general    import GeneralUtils        as utl_g
from cogs.utils.utl_simple     import SimpleUtils         as utl_s
from cogs.utils.utl_time       import DAY
from cogs.utils.utl_trans      import TransformationUtils as utl_t



# messages if a user is protected/immune: action -> (immune, hard protection)
PROTECTION_MESSAGES = {
    "ban":  ("I- I really do not want to ban this user. {pleading}",  "I will defend this user! {unleashed}"),
    "kick": ("I- I really do not want to kick this user. {pleading}", "Imma protect this user! {unleashed}"),
    "mute": ("I- I really do not want to mute this user. {pleading}", "This user is protected by meee. {unleashed}"),
}



class ServerModerationFunctions():

    #########################################################################################################
    ##                                            helper                                                   ##
    #########################################################################################################


    async def get_penalty_target(ctx, args: list[str], action: str, scope: str = "first"):
        """user ID and reason after checking immunity and protections, None if the action should not happen
        kick and mute need a member of the server (checked before asking to confirm a protected user's penalty)"""
        if len(args) < 1:
            await ctx.send("Error: Missing arguments.")
            return None

        try:
            user_id, reason = utl_mod.parse_user_id(args, scope)
        except ValueError as e:
            await ctx.send(f"Error while trying to fetch user: {e}")
            return None

        if action != "ban" and ctx.guild.get_member(user_id) is None:
            await ctx.send("Error: User is not a member of this server.")
            return None

        immune_message, hard_message = PROTECTION_MESSAGES[action]
        emojis = {"pleading": utl_g.emoji("pleading"), "unleashed": utl_g.emoji("unleashed")}

        if utl_mod.is_immune(ctx.bot, ctx.guild, user_id, action):
            await ctx.send(immune_message.format(**emojis))
            return None

        member = ctx.guild.get_member(user_id) # (users who aren't on the server can only be banned, by ID)
        if member is not None and not utl_mod.outranks(ctx.author, member):
            await ctx.send(f"Error: You can only {action} members whose highest role is below your own.")
            return None

        protection = utl_mod.protection_level(ctx.guild, user_id, action)
        if protection >= 2:
            await ctx.send(hard_message.format(**emojis))
            return None
        if protection == 1:
            if not await utl_d.confirmation_check(ctx, f"This user is protected. Are you sure you want to {action} this user? Respond with `yes` or click ✅ to confirm."):
                return None

        return user_id, reason



    def reason_string(reason: str) -> str:
        return "" if reason.strip() == "" else "\nReason: " + reason.strip()



    #########################################################################################################
    ##                                       ban, kick, unban                                              ##
    #########################################################################################################


    async def ban(ctx, args: list[str]) -> None:
        target = await ServerModerationFunctions.get_penalty_target(ctx, args, "ban")
        if target is None:
            return
        user_id, reason = target

        # notify before banning: afterwards the bot might not share a server with the user anymore (retracted if the ban fails)
        notification = None
        if utl_mod.penalty_notification_enabled(ctx.bot, ctx.guild, user_id):
            notification = await utl_mod.notify_user(ctx.bot, user_id, f"You have been banned from {ctx.guild.name}.{ServerModerationFunctions.reason_string(reason)}")

        try:
            user = await ctx.bot.fetch_user(user_id)
            await ctx.guild.ban(user, reason=reason, delete_message_seconds=0)
        except Exception as e:
            await utl_mod.retract_notification(notification)
            await ctx.send(f'Error: {utl_d.error_text(e)}')
            return

        embed = discord.Embed(title="Permanent ban", description=f"Banned <@{user_id}>. {utl_g.emoji('ban')}{ServerModerationFunctions.reason_string(reason)}", color=0xB80F0A)
        await ctx.send(embed=embed)



    async def kick(ctx, args: list[str]) -> None:
        target = await ServerModerationFunctions.get_penalty_target(ctx, args, "kick")
        if target is None:
            return
        user_id, reason = target
        member = ctx.guild.get_member(user_id)

        notification = None
        if utl_mod.penalty_notification_enabled(ctx.bot, ctx.guild, user_id):
            notification = await utl_mod.notify_user(ctx.bot, user_id, f"You have been kicked from {ctx.guild.name}.{ServerModerationFunctions.reason_string(reason)}")

        try:
            await ctx.guild.kick(member, reason=reason)
        except Exception as e:
            await utl_mod.retract_notification(notification)
            await ctx.send(f'Error: {utl_d.error_text(e)}')
            return

        embed = discord.Embed(title="Server kick", description=f"Kicked <@{user_id}>. {utl_g.emoji('gun')}{ServerModerationFunctions.reason_string(reason)}", color=0xB80F0A)
        await ctx.send(embed=embed)



    async def unban(ctx, args: list[str]) -> None:
        if len(args) < 1:
            await ctx.send("Error: Missing arguments.")
            return
        try:
            user_id, reason = utl_mod.parse_user_id(args, "first")
            await ctx.guild.unban(discord.Object(id=user_id), reason=reason.strip() or None) # reason shows in the audit log
        except Exception as e:
            await ctx.send(f'Error: {utl_d.error_text(e)}')
            return

        embed = discord.Embed(title="Account unban", description=f"Unbanned <@{user_id}>. {utl_g.emoji('celebrate')}", color=0x4CBB17)
        await ctx.send(embed=embed)



    async def batchban(ctx, reason: str) -> None:
        if len(ctx.message.attachments) == 0:
            await ctx.send("Error: Attach a .txt file with 1 user ID per row.")
            return

        try:
            content = (await ctx.message.attachments[0].read()).decode("utf-8", errors="ignore")
        except Exception as e:
            await ctx.send(f"Error while trying to read attachment: {e}")
            return

        successful   = []
        unsuccessful = []
        reason       = reason or None # reason shows in the audit log
        mfa_error    = None

        async with ctx.typing():
            for line in content.splitlines():
                line = line.strip()
                if line == "":
                    continue
                if not utl_s.represents_integer(line):
                    unsuccessful.append(line)
                    continue
                user_id = int(line)
                # no confirmations in batch mode: protected users (and members not below the invoker) are skipped
                member = ctx.guild.get_member(user_id)
                if (utl_mod.is_immune(ctx.bot, ctx.guild, user_id, "ban") or utl_mod.protection_level(ctx.guild, user_id, "ban") > 0
                        or (member is not None and not utl_mod.outranks(ctx.author, member))):
                    unsuccessful.append(line)
                    continue
                try:
                    # by ID: no extra request per user (unknown IDs fail at the ban itself)
                    await ctx.guild.ban(discord.Object(id=user_id), reason=reason, delete_message_seconds=0)
                    successful.append(line)
                except Exception as e:
                    if utl_d.is_mfa_error(e):
                        mfa_error = e # every further ban would fail the same way
                        break
                    unsuccessful.append(line)

        if mfa_error is not None:
            await ctx.send(f"Batch ban stopped after {len(successful)} ban(s): {utl_d.error_text(mfa_error)}"[:2000])
            return
        successful   = list(dict.fromkeys(successful))
        unsuccessful = list(dict.fromkeys(unsuccessful))
        await ctx.send(f"Batch ban finished.\nSuccessfully banned: {len(successful)}\nUnsuccessful attempts: {len(unsuccessful)}")
        if len(unsuccessful) > 0:
            await ctx.send(("IDs of unsuccessful attempts (or protected users, members not below you):\n" + '\n'.join(unsuccessful))[:2000])



    #########################################################################################################
    ##                                         mute, unmute                                                ##
    #########################################################################################################


    async def mute(ctx, args: list[str]) -> None:
        prefix = ctx.bot.prfx

        if not utl_g.functionality_enabled(ctx.guild.id, "timeout system"):
            await ctx.send(f"Enable timeout system before muting users this way.\nUse `{prefix}help set timeout` for more info.")
            return

        target = await ServerModerationFunctions.get_penalty_target(ctx, args, "mute", "all")
        if target is None:
            return
        user_id, rest = target
        member = ctx.guild.get_member(user_id)

        # time (no time given: indefinite timeout, everything is the reason) and timeout role
        details = await utl_mod.timeout_details(ctx, member, rest, indefinite=True)
        if details is None:
            return
        until, timetext, reason, timeout_role = details

        # check before muting: notification depends on the member's roles
        notify = utl_mod.penalty_notification_enabled(ctx.bot, ctx.guild, user_id)

        error = await utl_mod.apply_timeout(member, timeout_role, until)
        if error:
            await ctx.send(f"Error while trying to change roles: {error}"[:2000])
            return

        timespec    = "indefinitely" if until is None else f"for {timetext}"
        description = f"Muted <@{user_id}> {timespec}. {utl_g.emoji('mute')}{ServerModerationFunctions.reason_string(reason)}"
        await ctx.send(embed=discord.Embed(title="Timeout", description=description, color=0xB80F0A))

        if notify:
            timespec = "" if until is None else f" for {timetext}"
            await utl_mod.notify_user(ctx.bot, user_id, f"You have been muted in {ctx.guild.name}{timespec}.{ServerModerationFunctions.reason_string(reason)}")



    async def unmute(ctx, args: list[str]) -> None:
        prefix = ctx.bot.prfx

        if not utl_g.functionality_enabled(ctx.guild.id, "timeout system"):
            await ctx.send(f"Timeout functionality was turned off. Enable timeout system to use `{prefix}mute` and `{prefix}unmute`.\nUse `{prefix}help set timeout` for more info.")
            return

        if len(args) < 1:
            await ctx.send("Error: Missing arguments.")
            return

        async with ctx.typing():
            try:
                user_id, _ = utl_mod.parse_user_id(args, "first")
            except ValueError as e:
                await ctx.send(f"Error with provided user id: {e}")
                return

            member = ctx.guild.get_member(user_id)
            if member is None:
                await ctx.send('Error: User is not a member of this server.')
                return

            timeout_role = utl_d.get_special_role(ctx.guild, "timeout role")
            if timeout_role is None:
                await ctx.send("Error: Could not find Timeout role.")
                return

            if timeout_role not in member.roles:
                await ctx.send(f"User was not muted. {utl_g.emoji('think')}")
                return

            role_ids = utl_mod.pop_timeout_roles(ctx.guild, user_id)
            if role_ids is None:
                # no saved roles: at least give back access past the access wall
                verified_role = utl_d.get_special_role(ctx.guild, "verified role")
                if utl_g.functionality_enabled(ctx.guild.id, "access wall") and verified_role is not None:
                    role_ids = [verified_role.id]
                    await ctx.send("Issue while trying to fetch old roles from Timeout database: Giving user at least verified role.\n...continuing unmute...")
                else:
                    role_ids = []
                    await ctx.send("Issue while trying to fetch old roles from Timeout database: No roles to assign back.\n...continuing unmute anyway...")

            error = await utl_mod.end_timeout(member, timeout_role, role_ids)
            if error:
                # the saved roles are already removed from the database, so they are listed for the manual unmute
                await ctx.send(embed=discord.Embed(description=f"Error while trying to remove Timeout role: {error}\nRoles before the timeout: {utl_mod.role_list(role_ids)}"[:4096], color=0xB80F0A))
                return

        await ctx.send(embed=discord.Embed(title="Timeout ended", description=f"Unmuted <@{user_id}>. {utl_g.emoji('unleashed_mild')}", color=0x4CBB17))



    #########################################################################################################
    ##                                            purge                                                    ##
    #########################################################################################################


    async def purge(ctx, args: list[str]) -> None:
        if len(args) == 0:
            await ctx.send("Command needs integer argument.")
            return

        arguments = [arg.lower().strip() for arg in args]
        nonbulk   = any(arg in arguments for arg in ["nonbulk", "nb", "non-bulk"])
        arguments = [arg for arg in arguments if arg not in ["nonbulk", "nb", "non-bulk"]]

        user_specified = []
        numbers        = []
        for arg in arguments:
            user_id = utl_s.user_id(arg, plain=len(arg) >= 17) # user IDs have at least 17 digits, shorter numbers are the message limit
            if user_id is not None:
                user_specified.append(user_id)
            else:
                numbers.append(arg)

        if not numbers or not utl_s.represents_integer(numbers[0]) or int(numbers[0]) < 1:
            await ctx.send("Error: The number of messages must be an integer > 0.")
            return
        limit = min(int(numbers[0]), 1000 if nonbulk else 100)

        await ctx.message.delete()

        if nonbulk:
            # one by one (also older than 14 days, shows up in message deletion notifications)
            messages = [msg async for msg in ctx.channel.history(limit=limit) if len(user_specified) == 0 or msg.author.id in user_specified]
            for message in reversed(messages):
                await message.delete()
        elif len(user_specified) == 0:
            await ctx.channel.purge(limit=limit)
        else:
            await ctx.channel.purge(limit=limit, check=lambda m: m.author.id in user_specified)



    #########################################################################################################
    ##                                         access wall                                                 ##
    #########################################################################################################


    async def verify(ctx, args: list[str]) -> None:
        prefix = ctx.bot.prfx
        server = ctx.guild

        no_msg_args = ["nomsg", "nomessage", "nom"]
        no_msg      = any(arg.lower() in no_msg_args for arg in args)
        args        = [arg for arg in args if arg.lower() not in no_msg_args]

        # replied-to message: the user's introduction, its author is the user if none is given
        replied = None
        if ctx.message.reference is not None:
            try:
                replied = await ctx.channel.fetch_message(ctx.message.reference.message_id)
            except Exception as e:
                utl_s.debug("Error while fetching replied-to message:", e)
                if len(args) == 0:
                    await ctx.send("Error: Could not load the message you replied to.")
                    return

        if len(args) == 0 and replied is not None:
            if replied.author.bot: # e.g. the bot's greeting in the access wall channel
                await ctx.send("Error: That's a message of a bot. Reply to a message of the user or mention them.")
                return
            args = [str(replied.author.id)]

        if len(args) < 1:
            await ctx.send(f"Error: Missing arguments. {utl_g.emoji('pout')}")
            return

        if not utl_g.functionality_enabled(server.id, "access wall"):
            await ctx.send(f"Access wall is turned off. Enable via `{prefix}set accesswall on`.")
            return

        try:
            user_id, _ = utl_mod.parse_user_id(args, "first")
        except ValueError as e:
            await ctx.send(f"Error while trying to fetch user ID: {e}")
            return

        member = server.get_member(user_id)
        if member is None:
            await ctx.send('Error: User is not a member of this server.')
            return

        if utl_r.has_saved_roles(server, member):
            await ctx.send(f"Error: User is muted or marked as inactive. Verify them after the unmute or `{prefix}letmeout`.")
            return

        verified_role       = utl_d.get_special_role(server, "verified role")
        accesswall_role     = utl_d.get_special_role(server, "access wall role")
        if verified_role is None or accesswall_role is None:
            await ctx.send('Error while trying to fetch verified role and access wall role.')
            return

        additional_notes = ""
        botspam_channel  = utl_d.get_special_channel(ctx.guild, "botspam channel")
        if botspam_channel is None:
            botspam_channel   = ctx.channel
            additional_notes += "-check on botspam channel in settings\n"

        # SWAP ROLES (verified role first: if that fails, the member is still behind the access wall)

        newly_verified = verified_role not in member.roles
        if newly_verified:
            await member.add_roles(verified_role)
        else:
            await botspam_channel.send(f"{member.display_name} did already have the `{verified_role.name}` role. {utl_g.emoji('think_smug')}")

        if accesswall_role in member.roles:
            await member.remove_roles(accesswall_role)
        else:
            await botspam_channel.send(f"{member.display_name} did not have `{accesswall_role.name}` role. {utl_g.emoji('shrug')}")

        if newly_verified:
            await ctx.send(f'Verified {member.display_name}!')
        else:
            await ctx.send(f'{member.display_name} was already verified. Uh... welcome anyway? {utl_g.emoji("derpy_playful")}')
        # their reactions in the access wall role channel (only there) go, the roles stay
        await utl_r.remove_access_wall_reactions(server, [member.id])

        # WELCOME MESSAGE

        if no_msg:
            await botspam_channel.send(f'Verified <@{user_id}> without welcome message.')
        elif newly_verified:
            welcome_active, _, welcome_text = utl_g.get_functionality(server.id, "welcome message")
            if welcome_active:
                general_channel = utl_d.get_special_channel(ctx.guild, "general channel")
                if general_channel is None:
                    general_channel   = ctx.channel
                    additional_notes += "-check on general channel in settings\n"

                welcome_text = utl_g.custom_text_parse(welcome_text if welcome_text.strip() else DEFAULT_WELCOME_VERIFIED, user_id)
                try:
                    await general_channel.send(welcome_text[:2000])
                except Exception as e:
                    additional_notes += f"-could not send the welcome message to {general_channel.mention}: {e}\n"

                if replied is not None and replied.author.id == member.id:
                    try:
                        await ServerModerationFunctions.forward_introduction(replied, member, general_channel)
                    except Exception as e:
                        utl_s.debug("Error while forwarding introduction:", e)

        if additional_notes != "":
            await botspam_channel.send(f"@MODS There were errors that need inspection:\n{additional_notes}"[:2000])



    async def forward_introduction(message, member, general_channel) -> None:
        """shows the introduction (text and images) in general channel, nothing if there is neither (e.g. discord's join message)"""
        images = [attachment for attachment in message.attachments if str(attachment.content_type).startswith("image")]
        if message.content == "" and len(images) == 0:
            return
        embed = discord.Embed(title=f"Introducing {member.display_name} {utl_g.emoji('yay')}", description=message.content[:4000], color=0xFFFFFF)
        embed.set_footer(text=f"- {member.name}")
        await general_channel.send(embed=embed)
        if len(images) > 0: # (separately: the text is there even if the images are too large)
            await general_channel.send(files=[await image.to_file(spoiler=image.is_spoiler()) for image in images])



    async def verify_all(ctx) -> None:
        verified_role    = utl_d.get_special_role(ctx.guild, "verified role")
        if verified_role is None:
            await ctx.send('Error while trying to fetch verified role.')
            return

        # members behind the access wall are waiting for their verification, muted/inactive ones get their saved roles back later: they don't get the role
        accesswall_role = utl_d.get_special_role(ctx.guild, "access wall role")
        members         = [member for member in ctx.guild.members if verified_role not in member.roles and (accesswall_role is None or accesswall_role not in member.roles)
                           and not utl_r.has_saved_roles(ctx.guild, member)]

        if not await utl_d.confirmation_check(ctx, f"Are you sure you want to give the verified role to all {len(members)} current members without it (except muted, inactive and the ones behind the access wall)? Respond with `yes` or click ✅ to confirm."):
            return

        failed = []
        async with ctx.typing():
            for member in members:
                try:
                    await member.add_roles(verified_role)
                except Exception as e:
                    utl_s.debug(f"Error while trying to verify {member}: {e}")
                    if utl_d.is_mfa_error(e):
                        await ctx.send(f"Stopped: {utl_d.error_text(e)}")
                        return
                    failed.append(member.mention)

        if failed:
            await ctx.send(f"Finished, but could not assign the role to {len(failed)} member(s): {', '.join(failed)}"[:2000])
        else:
            await ctx.send("Finished assigning role to everyone.")



    async def yeet_access_wall(ctx, args: list[str]) -> None:
        prefix = ctx.bot.prfx
        server = ctx.guild

        if not utl_g.functionality_enabled(server.id, "access wall"):
            await ctx.send(f"Access wall is turned off. Enable via `{prefix}set accesswall on`.")
            return

        day_threshold = 7
        if len(args) > 0:
            try:
                day_threshold = float(args[0])
            except ValueError:
                day_threshold = -1
            if not day_threshold >= 0: # (also true for 'nan')
                day_threshold = 7
                await ctx.send("argument is not a valid number of days, setting 7 days")

        accesswall_role    = utl_d.get_special_role(server, "access wall role")
        verified_role      = utl_d.get_special_role(server, "verified role")
        if accesswall_role is None or verified_role is None:
            await ctx.send("Access wall role or verified role not found :(")
            return

        now         = discord.utils.utcnow()
        to_kick     = []
        anomalies   = [] # access wall role and verified role
        too_young   = []
        not_yeeted  = []
        for member in accesswall_role.members:
            days = (now - member.joined_at).total_seconds() / DAY if member.joined_at is not None else 0
            if days <= day_threshold:
                too_young.append(member)
            elif verified_role in member.roles:
                anomalies.append(member)
            else:
                to_kick.append(member)

        for member in list(to_kick):
            if utl_mod.is_immune(ctx.bot, server, member.id, "kick") or utl_mod.protection_level(server, member.id, "kick") > 0:
                not_yeeted.append(member)
                to_kick.remove(member)

        reason = f"not introducing for over {day_threshold:g} days"
        if len(to_kick) > 0 and not await utl_d.confirmation_check(ctx, f"This kicks {len(to_kick)} member(s) who are behind the access wall for over {day_threshold:g} days. Respond with `yes` or click ✅ to confirm."):
            return
        for member in to_kick:
            try:
                await server.kick(member, reason=reason)
                await ctx.send(f'Yeeted `{member.name}`/<@{member.id}> (for {reason}) {utl_g.emoji("gun")}')
            except Exception as e:
                if utl_d.is_mfa_error(e):
                    await ctx.send(f"Stopped: {utl_d.error_text(e)}")
                    return
                await ctx.send(f'Error while trying to yeet {member.display_name} ({member.name}) {utl_g.emoji("ohno")}')

        if len(too_young) + len(anomalies) + len(not_yeeted) > 0:
            embed = discord.Embed(title='Not yeeted', color=0x000000)
            for title, members in [(f"Users who haven't been here for {day_threshold:g} days", too_young),
                                   ("Anomalies with users who have both Access Wall and Verified role", anomalies),
                                   ("Immune or protected users", not_yeeted)]:
                if len(members) > 0:
                    embed.add_field(name=title, value='\n'.join([member.mention for member in members])[:1024], inline=False)
            await ctx.send(embed=embed)



    #########################################################################################################
    ##                                             info                                                    ##
    #########################################################################################################


    async def userinfo(ctx, args: list[str]) -> None:
        member = utl_mod.find_member(ctx.guild, args) if len(args) > 0 else ctx.author

        if member is None:
            await ctx.send(f"Could not find such a member. {utl_g.emoji('sad')}")
            return

        now          = ctx.message.created_at
        roles        = member.roles[-1:0:-1]
        names        = [name for name in dict.fromkeys([str(member.name), str(member.display_name), str(member.nick)]) if name not in ["", "None"]]
        created_on   = f"{member.created_at.strftime('%d %b %Y %H:%M')}\n({(now - member.created_at).days} days ago)"
        if member.joined_at is not None:
            joined_on = f"{member.joined_at.strftime('%d %b %Y %H:%M')}\n({(now - member.joined_at).days} days ago)"
        else:
            joined_on = "Unknown"
        member_number = sorted(ctx.guild.members, key=lambda m: m.joined_at or now).index(member) + 1

        # embed fields are limited to 1024 characters
        role_str = None
        if roles:
            role_str = ", ".join([role.mention for role in roles])
            if len(role_str) > 1024:
                continuation = "and {} more roles not displayed due to embed limits."
                available    = 1024 - len(continuation) - 5
                shown        = []
                for role in roles:
                    if len(role.mention) + 2 < available:
                        available -= len(role.mention) + 2
                        shown.append(role.mention)
                role_str = ", ".join(shown) + ", " + continuation.format(len(roles) - len(shown))

        status = ', '.join([utl_t.clean_text_escape_markdown(activity.name) for activity in member.activities if activity.name]) or "None"

        embed = discord.Embed(description=f"Status: {status}", colour=member.colour)
        embed.add_field(name="Joined Discord on", value=created_on)
        embed.add_field(name="Joined this server on", value=joined_on)
        if role_str is not None:
            embed.add_field(name="Roles", value=role_str, inline=False)
        if names:
            embed.add_field(name="Names", value=", ".join(names), inline=False)
        embed.set_footer(text=f"Member #{member_number} | User ID: {member.id}")

        if member.avatar:
            embed.set_author(name=f"{member.display_name}'s user info", icon_url=member.avatar)
            embed.set_thumbnail(url=member.avatar)
        else:
            embed.set_author(name=f"{member} ~ {member.nick}" if member.nick else str(member))

        await ctx.send(embed=embed)



    async def booststatus(ctx) -> None:
        server = ctx.guild
        boosts = server.premium_subscription_count

        if boosts >= 14:
            level = 3
        elif boosts >= 7:
            level = 2
        elif boosts >= 2:
            level = 1
        else:
            level = 0

        description = f"Number of boosts: **{boosts}**\nLevel (w/o perks): {level}"
        if boosts > 0:
            description += "\n\nServer booster(s):\n" + ", ".join([f"<@{donor.id}> ({donor.name})" for donor in server.premium_subscribers])

        embed = discord.Embed(title=f"Boost status of {server.name}", description=description[:4096], colour=0xf47fff)
        embed.set_thumbnail(url="https://i.imgur.com/5DJaIX2.png")
        await ctx.send(embed=embed)

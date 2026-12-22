import datetime
import discord
import sqlite3

from cogs.admin.utl_moderation import ModerationUtils     as utl_mod
from cogs.utils.utl_checks     import ComCheckUtils       as utl_c
from cogs.utils.utl_discord    import DiscordUtils        as utl_d, MFA_EXPLANATION
from cogs.utils.utl_general    import GeneralUtils        as utl_g
from cogs.utils.utl_simple     import SimpleUtils         as utl_s
from cogs.utils.utl_time       import DAY



class InactivityFunctions():

    #########################################################################################################
    ##                                            helper                                                   ##
    #########################################################################################################


    def get_inactivity_days(server_id: int) -> int:
        _, param_1, _ = utl_g.get_functionality(server_id, "inactivity filter")
        days = utl_s.force_integer(param_1) if utl_s.represents_integer(str(param_1).strip()) else 180
        return max(days, 7)



    def is_exempt(bot, member) -> bool:
        """bots, moderators and users in timeout are never put into inactivity"""
        return member.bot or utl_c.get_mod_tier(bot, member) > 0 or utl_mod.timeout_entry_exists(member.guild.id, member.id)



    #########################################################################################################
    ##                               activity tracking (tracking.db: user_activity)                        ##
    #########################################################################################################


    def save_activity(server, member, timestamp: int, min_interval: int = 0) -> None:
        """keeps the latest activity time per member and server
        min_interval: only written if it is that many seconds newer than the saved one (keeps database writes low)"""
        conT  = sqlite3.connect('databases/tracking.db')
        curT  = conT.cursor()
        found = curT.execute("SELECT last_active FROM user_activity WHERE guild_id = ? AND user_id = ?", (server.id, member.id)).fetchone()
        if found is None:
            join_time = int(member.joined_at.timestamp()) if getattr(member, "joined_at", None) is not None else timestamp
            curT.execute("INSERT INTO user_activity VALUES (?, ?, ?, ?, ?, ?, ?)", (server.id, str(server.name), member.id, str(member.name), timestamp, join_time, ""))
        elif utl_s.force_integer(found[0]) + min_interval < timestamp:
            curT.execute("UPDATE user_activity SET last_active = ?, user_name = ? WHERE guild_id = ? AND user_id = ?", (timestamp, str(member.name), server.id, member.id))
        else:
            return
        conT.commit()



    def set_activity_entry(server, member, last_active: int, previous_roles: str = "", join_time: int = None) -> None:
        """replaces the member's entry (join_time None: keeps the saved one, otherwise the member's join time)"""
        conT = sqlite3.connect('databases/tracking.db')
        curT = conT.cursor()
        if join_time is None:
            found = curT.execute("SELECT join_time FROM user_activity WHERE guild_id = ? AND user_id = ?", (server.id, member.id)).fetchone()
            join_time = utl_s.force_integer(found[0]) if found else (int(member.joined_at.timestamp()) if getattr(member, "joined_at", None) is not None else last_active)
        curT.execute("DELETE FROM user_activity WHERE guild_id = ? AND user_id = ?", (server.id, member.id))
        curT.execute("INSERT INTO user_activity VALUES (?, ?, ?, ?, ?, ?, ?)", (server.id, str(server.name), member.id, str(member.name), last_active, join_time, previous_roles))
        conT.commit()



    def remove_activity(server_id: int, user_id: int) -> None:
        conT = sqlite3.connect('databases/tracking.db')
        conT.cursor().execute("DELETE FROM user_activity WHERE guild_id = ? AND user_id = ?", (server_id, user_id))
        conT.commit()



    def saved_activity(server_id: int) -> dict:
        """user_id -> (last active, join time) from tracking.db"""
        conT = sqlite3.connect('databases/tracking.db')
        rows = conT.cursor().execute("SELECT user_id, last_active, join_time FROM user_activity WHERE guild_id = ?", (server_id,)).fetchall()
        return {utl_s.force_integer(u): (utl_s.force_integer(a), utl_s.force_integer(j)) for u, a, j in rows}



    def join_timestamp(member, saved_join_time: int = 0) -> int:
        """latest known join: discord's join date (None in some cases) or the one saved in tracking.db (on_member_join), whichever is newer
        0 if neither is known"""
        joined = int(member.joined_at.timestamp()) if getattr(member, "joined_at", None) is not None else 0
        return max(joined, utl_s.force_integer(saved_join_time))



    def is_new_member(server, member, activity: dict, now: int, days: int) -> bool:
        """joined within the inactivity days: never put into inactivity
        no join time known at all (no discord join date, no entry): counts as new and gets an entry, so counting starts now"""
        if member.id not in activity and getattr(member, "joined_at", None) is None:
            InactivityFunctions.set_activity_entry(server, member, now, join_time=now)
            activity[member.id] = (now, now)
            return True
        joined = InactivityFunctions.join_timestamp(member, activity.get(member.id, (0, 0))[1])
        return now - joined < days * DAY



    def previous_role_ids(server_id: int, user_id: int) -> list[int]:
        """role IDs saved when the member was put into inactivity"""
        conT  = sqlite3.connect('databases/tracking.db')
        found = conT.cursor().execute("SELECT previous_roles FROM user_activity WHERE guild_id = ? AND user_id = ?", (server_id, user_id)).fetchone()
        return [utl_s.force_integer(x) for x in str(found[0] if found else "").replace(";;", ";").split(";") if utl_s.represents_integer(x.strip())]



    #########################################################################################################
    ##                                            inactivity                                               ##
    #########################################################################################################



    def server_blocking_reason(server, inactivity_role) -> str:
        """why the bot can't put anyone on the server into inactivity ('' if it can): checked once before going through the members
        (2FA can't be checked beforehand, see put_into_inactivity)"""
        me = server.me
        permissions = getattr(me, "guild_permissions", None)
        if permissions is not None and not permissions.manage_roles:
            return "I'm missing the Manage Roles permission."
        if inactivity_role >= me.top_role:
            return "The inactivity role is not below my highest role, I can't assign it."
        return ""



    def blocking_reason(server, member, inactivity_role) -> str:
        """why the bot can't replace the member's roles ('' if it can): discord refuses the whole role edit
        if a single role to remove is at or above the bot's highest role, and for the server owner
        (server-wide reasons: server_blocking_reason)"""
        me = server.me
        if member.id == getattr(server, "owner_id", None):
            return "server owner"
        too_high = [role for role in member.roles if not utl_mod.is_fixed_role(role) and role != inactivity_role and role >= me.top_role]
        if too_high:
            return f"{', '.join(role.mention for role in too_high)} {'is' if len(too_high) == 1 else 'are'} not below my highest role"
        return ""



    async def put_into_inactivity(server, member, inactivity_role) -> str:
        """replaces roles of member with the inactivity role, saves previous roles
        returns '' if done, otherwise the reason it failed"""
        reason = InactivityFunctions.blocking_reason(server, member, inactivity_role)
        if reason:
            return reason
        removable = [role for role in member.roles if not utl_mod.is_fixed_role(role) and role != inactivity_role]
        fixed     = [role for role in member.roles if utl_mod.is_fixed_role(role) and not role.is_default()]
        try:
            await member.edit(roles=fixed + [inactivity_role], reason="inactivity filter")
        except Exception as e:
            utl_s.debug(f"Error while putting {member.name} into inactivity: {e}")
            if utl_d.is_mfa_error(e):
                return MFA_EXPLANATION
            return f"Discord error: {str(e).strip() or type(e).__name__}"[:200]

        InactivityFunctions.set_activity_entry(server, member, 0, ';'.join([str(role.id) for role in removable]))
        return ""



    #########################################################################################################
    ##                                          inactivity check                                           ##
    #########################################################################################################


    async def channels_with_messages(server, cutoff) -> list:
        """everything members can write in: text channels, text chats of voice/stage channels,
        active threads (incl. forum posts) and threads archived after the cutoff"""
        channels = list(server.text_channels) + list(server.voice_channels) + list(server.stage_channels) + list(server.threads)
        known    = {channel.id for channel in channels}
        for parent in list(server.text_channels) + list(server.forums):
            if not parent.permissions_for(server.me).read_message_history:
                continue
            try:
                async for thread in parent.archived_threads(limit=None): # newest archived first
                    if thread.archive_timestamp is not None and thread.archive_timestamp < cutoff:
                        break
                    if thread.id not in known:
                        channels.append(thread)
                        known.add(thread.id)
            except Exception as e:
                utl_s.debug(f"Error while fetching archived threads of {parent.name}: {e}")
        return channels



    async def inactivity_check(ctx, args: list[str]) -> None:
        server = ctx.guild
        prefix = ctx.bot.prfx

        try:
            utl_c.ensure_inactivity_filter(ctx)
        except ValueError as e:
            await ctx.send(f"Error: {str(e).capitalize()}.\nThe inactivity filter (`{prefix}set inactivityfilter on`) and inactivity role (`{prefix}set inactivityrole`) are needed to check for inactivity.")
            return

        inactivity_role    = utl_d.get_special_role(server, "inactivity role")
        inactivity_channel = utl_d.get_special_channel(server, "inactivity channel")
        if inactivity_channel is None:
            await ctx.send(f"Error: You need to set an inactivity channel via `{prefix}set inactivitychannel`!")
            return
        blocked = InactivityFunctions.server_blocking_reason(server, inactivity_role)
        if blocked:
            await ctx.send(f"Error: {blocked}")
            return

        days = int(args[0]) if len(args) > 0 and utl_s.represents_integer(args[0]) else InactivityFunctions.get_inactivity_days(server.id)
        if days < 7: # same minimum as the inactivity filter days: fewer would put almost everyone into inactivity
            await ctx.send("Error: The number of days should be at least 7.")
            return
        if not await utl_d.confirmation_check(ctx, f"Go through the messages of the past {days} days and put all members without messages into {inactivity_channel.mention}?\nThis *can* take a long time and might slow down the bot in the meantime.\nRespond with `yes` or click ✅ to continue."):
            return

        now    = utl_s.utcnow()
        cutoff = datetime.datetime.fromtimestamp(now - days * DAY, tz=datetime.timezone.utc)

        unchecked = {member.id: member for member in server.members if not InactivityFunctions.is_exempt(ctx.bot, member)}
        channels  = await InactivityFunctions.channels_with_messages(server, cutoff)

        progress = await ctx.send(f"Starting check of {len(channels)} channels and threads...")
        errors   = []

        async with ctx.typing():
            for i, channel in enumerate(channels, start=1):
                if len(unchecked) == 0:
                    break
                if not channel.permissions_for(server.me).read_message_history:
                    errors.append(channel.mention)
                    continue

                # only members who can see the channel can be found in it
                looking_for = {user_id for user_id, member in unchecked.items() if channel.permissions_for(member).view_channel}
                if len(looking_for) == 0:
                    continue

                try:
                    async for msg in channel.history(limit=None, after=cutoff, oldest_first=False):
                        if msg.author.id in looking_for:
                            looking_for.discard(msg.author.id)
                            member = unchecked.pop(msg.author.id)
                            InactivityFunctions.save_activity(server, member, int(msg.created_at.timestamp()))
                            if len(looking_for) == 0:
                                break
                except Exception as e:
                    utl_s.debug(f"Error while checking {channel.name}: {e}")
                    errors.append(channel.mention)

                if i % 10 == 0:
                    try:
                        await progress.edit(content=f"Checked {i}/{len(channels)} channels and threads...")
                    except Exception:
                        pass

        # members without messages: exempt new members, put the others into inactivity

        inactive, new, failed, stopped = 0, 0, [], ""
        activity = InactivityFunctions.saved_activity(server.id) # for the saved join times (discord's join date can be missing)
        for member in unchecked.values():
            if inactivity_role in member.roles:
                continue
            if InactivityFunctions.is_new_member(server, member, activity, now, days):
                new += 1
                continue
            reason = await InactivityFunctions.put_into_inactivity(server, member, inactivity_role)
            if reason == MFA_EXPLANATION:
                stopped = reason # every further role edit would fail the same way
                break
            if reason:
                failed.append(f"{member.mention}: {reason}")
            else:
                inactive += 1

        if stopped:
            text  = f"Inactivity check stopped after putting {inactive} members into {inactivity_channel.mention}: {stopped}"
        else:
            text  = f"Inactivity check done. {inactive} members put into {inactivity_channel.mention}.\n({new} new members exempt)"
        if len(failed) > 0:
            text += "\n\nCould not change roles of:\n" + '\n'.join(failed)
        if len(errors) > 0:
            text += f"\n\nCould not read: {' '.join(errors)}"
        text += f"\n\nMake sure there's a message in {inactivity_channel.mention} that tells inactive members to use `{prefix}letmeout` to get back to being active."
        await ctx.send(embed=discord.Embed(title="Inactivity check", description=text[:4096], color=0x468284))

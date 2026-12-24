import datetime
import discord

from cogs.admin.utl_inactivity import InactivityUtils as utl_ia
from cogs.utils.utl_checks     import ComCheckUtils   as utl_c
from cogs.utils.utl_discord    import DiscordUtils    as utl_d, MFA_EXPLANATION
from cogs.utils.utl_simple     import SimpleUtils     as utl_s
from cogs.utils.utl_time       import DAY



class InactivityFunctions():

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
        blocked = utl_ia.server_blocking_reason(server, inactivity_role)
        if blocked:
            await ctx.send(f"Error: {blocked}")
            return

        days = int(args[0]) if len(args) > 0 and utl_s.represents_integer(args[0]) else utl_ia.get_inactivity_days(server.id)
        if days < 7: # same minimum as the inactivity filter days: fewer would put almost everyone into inactivity
            await ctx.send("Error: The number of days should be at least 7.")
            return
        if not await utl_d.confirmation_check(ctx, f"Go through the messages of the past {days} days and put all members without messages into {inactivity_channel.mention}?\nThis *can* take a long time and might slow down the bot in the meantime.\nRespond with `yes` or click ✅ to continue."):
            return

        now    = utl_s.utcnow()
        cutoff = datetime.datetime.fromtimestamp(now - days * DAY, tz=datetime.timezone.utc)

        unchecked = {member.id: member for member in server.members if not utl_ia.is_exempt(ctx.bot, member)}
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
                            utl_ia.save_activity(server, member, int(msg.created_at.timestamp()))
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
        activity = utl_ia.saved_activity(server.id) # for the saved join times (discord's join date can be missing)
        for member in unchecked.values():
            if inactivity_role in member.roles:
                continue
            if utl_ia.is_new_member(server, member, activity, now, days):
                new += 1
                continue
            reason = await utl_ia.put_into_inactivity(server, member, inactivity_role)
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

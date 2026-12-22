import asyncio
import datetime
import discord
import re

from discord.ext                 import commands
from urllib.parse                import urlparse
from cogs.admin.fnc_inactivity   import InactivityFunctions as fnc_ia
from cogs.admin.utl_moderation   import ModerationUtils     as utl_mod
from cogs.userown.fnc_memo       import MemoFunctions       as fnc_m
from cogs.userown.fnc_pingterest import PingterestFunctions as fnc_pi
from cogs.roles.utl_roles        import RoleUtils           as utl_r
from cogs.utils.utl_discord      import DiscordUtils        as utl_d
from cogs.utils.utl_general      import GeneralUtils        as utl_g
from cogs.utils.utl_pages        import PageUtils           as utl_p
from cogs.utils.utl_simple       import SimpleUtils         as utl_s
from cogs.utils.utl_time         import TimeUtils           as utl_tm
from cogs.utils.utl_trans        import TransformationUtils as utl_t

# PROCESS FOR REACTING TO SERVER EVENTS
# notifications, access wall, turing test, auto role and welcome messages only on moderated servers (each with its own settings and botspam channel)
# reaction embeds (recommendations, pingterests) on all servers



GREEN  = 0x3CB043
RED    = 0xD30000
BLUE   = 0x0E4C92

TURING_BAN_REASON  = "Failed the Turing Test (auto-ban)"
TURING_KICK_REASON = "Failed the Turing Test (auto-kick)"
TAG_REMINDER_DOMAINS = ["spotify.com", "spotify.link", "soundcloud.com", "youtube.com", "youtu.be", "music.apple.com", "bandcamp.com", "tidal.com", "deezer.com"] # with all subdomains
TAG_REMINDER_PATTERN = re.compile(r"\b(genres?|ffo)\b") # tagged posts: e.g. 'genre: ...', 'genres:', 'FFO ...'
ACTIVITY_UPDATE_INTERVAL = 12*60*60



class EventResponse(commands.Cog):
    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot
        self.turing_removed = set() # (server id, user id) of turing test kicks/bans, so the leave isn't notified twice
        self.turing_pending = set() # (server id, user id) of turing tests waiting to kick/ban, so a second react doesn't start another one



    #########################################################################################################
    ##                                            helper                                                   ##
    #########################################################################################################


    def moderated(self, server) -> bool:
        """events are only handled by the active instance and on moderated servers"""
        return server is not None and self.bot.is_active() and self.bot.is_moderated_server(server.id)



    async def notify(self, server, topic, title: str, text: str, footer: str = "", image: str = "", author=None, colour: int = 0x000000) -> None:
        """embed to the botspam channel of the server if notification topic is enabled (topic None: always)
        servers without botspam channel get no notifications"""
        if topic is not None and not utl_g.notification_enabled(server.id, topic):
            return
        utl_s.log(f"event on {server.name}: {title or ''} {text}".replace("\n", " ")[:200])
        channel = utl_d.get_special_channel(server, "botspam channel")
        if channel is None:
            return

        embed = discord.Embed(title=title[:256], description=text[:4096], color=colour, timestamp=datetime.datetime.now(datetime.timezone.utc))
        embed.set_footer(text=footer[:2048] if footer.strip() else '​')
        if image:
            embed.set_thumbnail(url=image)
        if author is not None:
            embed.set_author(name=author.name, icon_url=author.display_avatar.url)
        try:
            await channel.send(embed=embed)
        except Exception as e:
            utl_s.debug(f"Error while sending notification to server {server.id}: {e}")



    def is_suppressed_botspam(self, server, channel) -> bool:
        """edits/deletions in the botspam channel itself can be suppressed"""
        return channel.id == utl_g.get_db_channel_id(server.id, "botspam channel") and utl_g.functionality_enabled(server.id, "suppress botspam edit/delete")



    def is_music_link_domain(self, url: str) -> bool:
        domain = (urlparse(url).hostname or "").lower()
        return any(domain == base or domain.endswith("." + base) for base in TAG_REMINDER_DOMAINS)



    def account_age(self, user) -> str:
        try:
            age = utl_s.utcnow() - int(user.created_at.timestamp())
            return utl_tm.seconds_to_readable_time(age)
        except Exception as e:
            utl_s.debug(f"Error while calculating account age: {e}")
            return "error"



    #########################################################################################################
    ##                                       members joining/leaving                                       ##
    #########################################################################################################


    @commands.Cog.listener()
    async def on_member_join(self, member):
        server = member.guild
        if not self.moderated(server):
            return
        utl_s.log(f"event member join on {server.name}: {member} ({member.id})")
        now = utl_s.utcnow()

        # inactivity filter: count from join
        if utl_g.functionality_enabled(server.id, "inactivity filter"):
            try:
                fnc_ia.set_activity_entry(server, member, now, join_time=now)
            except Exception as e:
                utl_s.debug(f"Error while tracking join of {member.name}: {e}")

        # rejoining during a timeout: back into timeout
        timeout_role = utl_d.get_special_role(server, "timeout role")
        if timeout_role is not None and utl_mod.timeout_entry_exists(server.id, member.id, active_only=True):
            try:
                await member.add_roles(timeout_role, reason="rejoined during timeout")
                await self.notify(server, None, "Muted member rejoined", f"{member.mention} rejoined during their timeout and got the timeout role again.", f"NAME: {member.name}, ID: {member.id}", member.display_avatar.url, None, BLUE)
            except Exception as e:
                await self.notify(server, None, "⚠️ Error", f"Could not give {member.mention} (rejoined during timeout) the timeout role: {utl_d.error_text(e)}")

        elif member.bot:
            pass # bot accounts are added by admins: no access wall, automatic role or welcome message

        elif utl_g.functionality_enabled(server.id, "access wall"):
            # access wall role and greeting in the access wall channel
            accesswall_role    = utl_d.get_special_role(server, "access wall role")
            accesswall_channel = utl_d.get_special_channel(server, "access wall channel")
            try:
                if accesswall_role is None or accesswall_channel is None:
                    raise ValueError("access wall role or channel not set")
                await member.add_roles(accesswall_role, reason="access wall")
                text = utl_g.get_functionality(server.id, "access wall")[2]
                if text.strip() == "":
                    text = f'Welcome <@{member.id}>!\nGive us a little intro about yourself and a moderator will verify and grant you access to the rest of the server as soon as possible.'
                else:
                    text = utl_g.custom_text_parse(text, member.id)
                await accesswall_channel.send(text[:2000])
            except Exception as e:
                await self.notify(server, None, "⚠️ Error", f"Error while trying to put {member.mention} into the access wall: {utl_d.error_text(e)}")

        else:
            if utl_g.functionality_enabled(server.id, "automatic role"):
                community_role = utl_d.get_special_role(server, "community role")
                try:
                    if community_role is None:
                        raise ValueError("community role not set")
                    await member.add_roles(community_role, reason="automatic role")
                except Exception as e:
                    await self.notify(server, None, "⚠️ Error", f"Error while trying to assign community role to {member.mention}: {utl_d.error_text(e)}")

            # with access wall the welcome message is sent on verification instead
            if utl_g.functionality_enabled(server.id, "welcome message"):
                general_channel = utl_d.get_special_channel(server, "general channel")
                try:
                    text = utl_g.get_functionality(server.id, "welcome message")[1]
                    text = f'Welcome <@{member.id}>! {utl_g.emoji("yay")}' if text.strip() == "" else utl_g.custom_text_parse(text, member.id)
                    if general_channel is not None:
                        await general_channel.send(text[:2000])
                except Exception as e:
                    utl_s.debug(f"Error while trying to send welcome message: {e}")

        await self.notify(server, "join/leave server", "Member joined", f"{member.mention}\nAccount Age: {self.account_age(member)}", f"NAME: {member.name}, ID: {member.id}", member.display_avatar.url, None, GREEN)



    @commands.Cog.listener()
    async def on_raw_member_remove(self, payload):
        server = self.bot.get_guild(payload.guild_id)
        if not self.moderated(server):
            return
        user = payload.user

        try:
            fnc_ia.remove_activity(server.id, user.id)
        except Exception as e:
            utl_s.debug(f"Error while removing activity entry of {user.name}: {e}")
        # their reactions in the access wall role channel (only there: the regular role channel keeps its reactions)
        await utl_r.remove_access_wall_reactions(server, [user.id])

        if (server.id, user.id) in self.turing_removed:
            self.turing_removed.discard((server.id, user.id))
            return # turing test already sent a notification
        if not utl_g.notification_enabled(server.id, "join/leave server"):
            return
        try:
            await server.fetch_ban(user)
            return # banned: on_member_ban sends the notification
        except Exception:
            pass # not banned (or no permission to check)

        await self.notify(server, None, "Member left", user.mention, f"NAME: {user.name}, ID: {user.id}", user.display_avatar.url, None, RED)



    @commands.Cog.listener()
    async def on_member_update(self, before, after):
        server = after.guild
        if not self.moderated(server):
            return

        if before.nick != after.nick and utl_g.notification_enabled(server.id, "user name change"):
            before_nick = utl_t.clean_text(before.nick) if before.nick else "*none*"
            after_nick  = utl_t.clean_text(after.nick) if after.nick else "*none*"
            await self.notify(server, None, "", f"{after.mention} changed nickname from {before_nick} to {after_nick}.", f"ID: {after.id}", "", after, BLUE)

        if before.roles != after.roles and utl_g.notification_enabled(server.id, "assign role"):
            added   = [role.mention for role in after.roles if role not in before.roles]
            removed = [role.mention for role in before.roles if role not in after.roles]
            text = ""
            if added:
                text += f"{after.mention} was given the role{'s' if len(added) > 1 else ''}: {', '.join(added)}\n"
            if removed:
                text += f"{after.mention} was removed from the role{'s' if len(removed) > 1 else ''}: {', '.join(removed)}\n"
            if text:
                await self.notify(server, None, "", text, f"ID: {after.id}", "", after, BLUE)

        # inactivity role taken away (letmeout or by hand): active from now on, the saved roles are obsolete
        # (otherwise last active stays 0 from put_into_inactivity and the next daily filter run puts them right back)
        # not when it was replaced by the timeout role: muting saves it with the other roles, the unmute gives it back (and letmeout still needs the saved roles)
        if before.roles != after.roles and utl_g.functionality_enabled(server.id, "inactivity filter"):
            inactivity_role = utl_d.get_special_role(server, "inactivity role")
            timeout_role    = utl_d.get_special_role(server, "timeout role")
            muted           = timeout_role is not None and timeout_role in after.roles
            if inactivity_role is not None and inactivity_role in before.roles and inactivity_role not in after.roles and not muted:
                try:
                    fnc_ia.set_activity_entry(server, after, utl_s.utcnow())
                except Exception as e:
                    utl_s.debug(f"Error while resetting activity of {after.name}: {e}")

        # discord's own timeout feature is always worth a notification
        if before.timed_out_until is None and after.timed_out_until is not None:
            remaining = int(after.timed_out_until.timestamp()) - utl_s.utcnow()
            await self.notify(server, None, "", f"{after.mention} was timed out via the discord internal time out feature.\nRemaining: {utl_tm.seconds_to_readable_time(remaining)} (until <t:{int(after.timed_out_until.timestamp())}:f>)", f"ID: {after.id}", "", after, BLUE)



    @commands.Cog.listener()
    async def on_member_ban(self, server, user):
        # notification setting checked here already (not via notify): saves fetching the ban entry
        if not self.moderated(server) or not utl_g.notification_enabled(server.id, "join/leave server"):
            return
        try:
            ban_entry = await server.fetch_ban(user)
            if ban_entry.reason == TURING_BAN_REASON:
                return # turing test already sent a notification
        except Exception as e:
            utl_s.debug(f"Could not fetch ban entry: {e}")

        await self.notify(server, None, "Member banned", f"{user.mention} {utl_g.emoji('ban')}", f"NAME: {user.name}, ID: {user.id}", user.display_avatar.url, None, RED)



    @commands.Cog.listener()
    async def on_member_unban(self, server, user):
        if not self.moderated(server):
            return
        await self.notify(server, "join/leave server", "Member unbanned", f"{user.mention} {utl_g.emoji('ban')}", f"NAME: {user.name}, ID: {user.id}", user.display_avatar.url, None, BLUE)



    #########################################################################################################
    ##                                            messages                                                 ##
    #########################################################################################################


    @commands.Cog.listener()
    async def on_message_edit(self, before, after):
        server = before.guild
        if before.author.bot or not self.moderated(server) or not utl_g.notification_enabled(server.id, "edit message"):
            return
        if self.is_suppressed_botspam(server, before.channel):
            return
        if utl_s.utcnow() - int(before.created_at.timestamp()) > 2*60*60:
            return # ignore edits of older messages (e.g. embeds loading late)
        if before.content == after.content and before.attachments == after.attachments:
            return

        text  = f"**Before**:\n{utl_t.clean_text(before.content[:1024])}{'...' if len(before.content) > 1024 else ''}"
        text += f"\n\n**After**:\n{utl_t.clean_text(after.content[:1024])}{'...' if len(after.content) > 1024 else ''}"
        await self.notify(server, None, f"Message edited: {before.jump_url}", text, f"NAME: {before.author.name}, ID: {before.author.id}", "", before.author, BLUE)



    @commands.Cog.listener()
    async def on_message_delete(self, message):
        server = message.guild
        if message.author.bot or not self.moderated(server) or not utl_g.notification_enabled(server.id, "edit message"):
            return
        if self.is_suppressed_botspam(server, message.channel):
            return

        text = f"in {message.channel.mention}:\n{utl_t.clean_text(message.content[:2048])}{'...' if len(message.content) > 2048 else ''}"
        if len(message.attachments) > 0:
            text += f"\n\n-# {len(message.attachments)} attachment(s): " + ', '.join([utl_t.clean_text(a.filename) for a in message.attachments])[:500]
        image = message.attachments[0].url if len(message.attachments) > 0 and str(message.attachments[0].content_type).startswith("image") else ""
        await self.notify(server, None, "Message deleted", text, f"NAME: {message.author.name}, ID: {message.author.id}", image, message.author, RED)



    @commands.Cog.listener()
    async def on_bulk_message_delete(self, messages):
        if len(messages) == 0:
            return
        server  = messages[0].guild
        channel = messages[0].channel
        if not self.moderated(server) or not utl_g.notification_enabled(server.id, "edit message") or self.is_suppressed_botspam(server, channel):
            return
        await self.notify(server, None, "Bulk message delete", f"{len(messages)} messages deleted in {channel.mention}", "", "", None, RED)



    @commands.Cog.listener()
    async def on_message(self, message):
        server = message.guild
        if message.author.bot or not self.moderated(server):
            return

        # 1 USER ACTIVITY TRACKING (FOR INACTIVITY FILTER)
        if utl_g.functionality_enabled(server.id, "inactivity filter"):
            try:
                fnc_ia.save_activity(server, message.author, int(message.created_at.timestamp()), ACTIVITY_UPDATE_INTERVAL)
            except Exception as e:
                utl_s.debug(f"Error while tracking user activity: {e}")

        # 2 MODS MODS MODS (text checked first, so most messages need no database read)
        if "modsmodsmods" in ''.join(c for c in message.content if c.isalpha()).lower() and utl_g.notification_enabled(server.id, "mods mods mods"):
            await self.notify(server, None, "Mods were called 👀", f"User: {message.author.mention}\nMessage link: {message.jump_url}", "", "", None, BLUE)
            try:
                await message.add_reaction("👀")
            except Exception:
                pass

        # 3 GENRE TAG REMINDER (only messages with links)
        if "http" in message.content and utl_g.functionality_enabled(server.id, "genre tag reminder"):
            try:
                await self.genre_tag_reminder(message)
            except Exception as e:
                utl_s.debug(f"Error with genre tag reminder: {e}")



    async def genre_tag_reminder(self, message) -> None:
        channel_ids = [x for x in utl_g.get_functionality(message.guild.id, "genre tag reminder")[2].split(";;") if x.strip() != ""]
        if str(message.channel.id) not in channel_ids:
            return

        if not any(self.is_music_link_domain(url) for url in re.findall(r'https?://[^\s]+', message.content)):
            return
        if TAG_REMINDER_PATTERN.search(message.content.lower()):
            return

        text  = "Have you properly tagged your post with a genre, sound description and/or FFO?\nIf yes, react with ✅. If no, pls add that and then react with ✅."
        utl_s.log(f"event genre tag reminder on {message.guild.name}: {message.author} in #{message.channel}")
        reminder = await utl_d.reply_to(message, embed=discord.Embed(title="Tag Reminder", description=text, color=0xFFF700), fallback=False, mention_author=True)
        if reminder is None: # post already deleted (e.g. by a mod or automod): nothing to tag
            return
        utl_p.save_single(self.bot, "tag reminder", reminder, message.author)
        await reminder.add_reaction("✅")



    #########################################################################################################
    ##                                       server structure                                              ##
    #########################################################################################################


    @commands.Cog.listener()
    async def on_guild_role_create(self, role):
        if self.moderated(role.guild):
            await self.notify(role.guild, "create/delete role", "Role created", f"{utl_t.clean_text(role.name)}\n{role.mention}", "", "", None, GREEN)



    @commands.Cog.listener()
    async def on_guild_role_delete(self, role):
        if self.moderated(role.guild):
            await self.notify(role.guild, "create/delete role", "Role deleted", utl_t.clean_text(role.name), f"ID: {role.id}", "", None, RED)



    @commands.Cog.listener()
    async def on_guild_role_update(self, before, after):
        if not self.moderated(after.guild):
            return
        text = ""
        if before.name != after.name:
            text += f"Updated name from `{utl_t.clean_text(before.name)}` to `{utl_t.clean_text(after.name)}`.\n"
        if before.colour != after.colour:
            text += f"Updated colour from `{before.colour}` to `{after.colour}`.\n"
        if before.permissions != after.permissions:
            gained = [perm for perm, value in after.permissions if value and not getattr(before.permissions, perm)]
            lost   = [perm for perm, value in before.permissions if value and not getattr(after.permissions, perm)]
            text += "Updated permissions."
            if gained:
                text += f"\n+ {', '.join(gained)}"
            if lost:
                text += f"\n- {', '.join(lost)}"
        if text:
            await self.notify(after.guild, "create/delete role", "Role updated", f"{after.mention}\n{text}", "", "", None, after.colour.value)



    @commands.Cog.listener()
    async def on_scheduled_event_create(self, event):
        if self.moderated(event.guild):
            await self.notify(event.guild, "scheduled event", "Event was created", utl_t.clean_text(event.name), "", "", None, GREEN)



    @commands.Cog.listener()
    async def on_scheduled_event_delete(self, event):
        if self.moderated(event.guild):
            await self.notify(event.guild, "scheduled event", "Event was deleted", utl_t.clean_text(event.name), "", "", None, RED)



    @commands.Cog.listener()
    async def on_scheduled_event_update(self, before, after):
        if not self.moderated(after.guild):
            return
        changes = []
        if before.name != after.name:
            changes.append(f"changed name from `{utl_t.clean_text(before.name)}` to `{utl_t.clean_text(after.name)}`")
        if before.description != after.description:
            changes.append("changed description")
        if before.start_time != after.start_time and after.start_time is not None:
            changes.append(f"changed start time to <t:{int(after.start_time.timestamp())}:f>")
        if before.location != after.location:
            changes.append(f"changed location to `{utl_t.clean_text(str(after.location or 'none'))}`")
        if before.status != after.status:
            changes.append(f"status is now `{getattr(after.status, 'name', after.status)}`") # scheduled, active (started), completed, cancelled
        if changes:
            await self.notify(after.guild, "scheduled event", "Event was updated", utl_t.clean_text(after.name) + "\n" + "\n".join(changes), "", "", None, BLUE)



    @commands.Cog.listener()
    async def on_invite_create(self, invite):
        server = invite.guild
        if not isinstance(server, discord.Guild) or not self.moderated(server):
            return
        if invite.expires_at is None:
            expiration = "Permanent invite."
        else:
            expiration = f"Expires <t:{int(invite.expires_at.timestamp())}:R>."
        inviter = invite.inviter
        text = f"Invite with code `{invite.code}` created by {inviter.mention if inviter else 'unknown'}.\n{expiration}"
        await self.notify(server, "invite", "Invite created", text, f"user: {inviter.name if inviter else '?'}, channel: {getattr(invite.channel, 'name', '?')}", "", None, BLUE)



    @commands.Cog.listener()
    async def on_guild_channel_create(self, channel):
        if self.moderated(channel.guild):
            await self.notify(channel.guild, "create/delete channel", "Channel created", f"Channel {channel.mention} (`{utl_t.clean_text(channel.name)}`) has been created.", "", "", None, GREEN)



    @commands.Cog.listener()
    async def on_guild_channel_delete(self, channel):
        if self.moderated(channel.guild):
            await self.notify(channel.guild, "create/delete channel", "Channel deleted", f"Channel `{utl_t.clean_text(channel.name)}` has been deleted.", "", "", None, RED)



    @commands.Cog.listener()
    async def on_guild_channel_update(self, before, after):
        if not self.moderated(after.guild):
            return
        changes = []
        if before.name != after.name:
            changes.append(f"changed name from `{utl_t.clean_text(before.name)}` to `{utl_t.clean_text(after.name)}`")
        if getattr(before, "nsfw", None) != getattr(after, "nsfw", None):
            changes.append(f"changed nsfw status to `{getattr(after, 'nsfw', None)}`")
        if changes:
            await self.notify(after.guild, "create/delete channel", "Channel updated", f"{after.mention} " + ", ".join(changes), "", "", None, BLUE)



    @commands.Cog.listener()
    async def on_thread_create(self, thread):
        if self.moderated(thread.guild):
            parent = f"\nin channel <#{thread.parent_id}>" if thread.parent_id else ""
            await self.notify(thread.guild, "create/delete thread", "Thread created", f"{utl_t.clean_text(thread.name)} aka {thread.mention}{parent}", "", "", None, GREEN)



    @commands.Cog.listener()
    async def on_raw_thread_delete(self, payload):
        # raw: also for threads that aren't cached (e.g. archived ones), on_thread_delete would miss those
        # (archiving a thread or the bot losing access to it is no deletion and not notified)
        server = self.bot.get_guild(payload.guild_id)
        if self.moderated(server):
            name   = utl_t.clean_text(payload.thread.name) if payload.thread is not None else f"thread with ID {payload.thread_id}"
            parent = f"\nin channel <#{payload.parent_id}>" if payload.parent_id else ""
            await self.notify(server, "create/delete thread", "Thread deleted", f"{name}{parent}", "", "", None, RED)



    @commands.Cog.listener()
    async def on_voice_state_update(self, member, before, after):
        server = member.guild
        if not self.moderated(server) or before.channel == after.channel:
            return
        if before.channel is None:
            text, colour = f"{member.mention} joined VoiceChat {after.channel.mention}.", GREEN
        elif after.channel is None:
            text, colour = f"{member.mention} left VoiceChat {before.channel.mention}.", RED
        else:
            text, colour = f"{member.mention} switched from VoiceChat {before.channel.mention} to {after.channel.mention}.", BLUE
        await self.notify(server, "join/leave voicechat", "", text, f"NAME: {member.name}, ID: {member.id}", "", member, colour)



    #########################################################################################################
    ##                                            reactions                                                ##
    #########################################################################################################


    @commands.Cog.listener()
    async def on_raw_reaction_add(self, payload):
        if not self.bot.is_active() or payload.user_id == self.bot.user.id:
            return
        if payload.member is not None and payload.member.bot:
            return

        try:
            if await utl_p.handle_reaction(self.bot, payload):
                return # multi page embed
        except Exception as e:
            utl_s.debug(f"Error with multi page embed: {e}")

        try:
            await self.reaction_embed_response(payload)
        except Exception as e:
            utl_s.debug(f"Error with reaction embed response: {e}")

        if payload.guild_id is None:
            return
        server = self.bot.get_guild(payload.guild_id)
        if not self.moderated(server):
            return
        try:
            await self.turing_test(server, payload)
        except Exception as e:
            utl_s.debug(f"Error with turing test: {e}")



    async def reaction_embed_response(self, payload) -> None:
        """reactions to bot embeds: recommendations (add to memo), pingterests (join/leave), tag reminders (dismiss)"""
        found = utl_p.find_single(payload.channel_id, payload.message_id)
        if found is None:
            return
        embed_type, invoker_id = found
        react = str(payload.emoji)

        if (embed_type, react) not in [("recommendation", "📝"), ("pingterest", "✅"), ("pingterest", "🚫"), ("tag reminder", "✅")]:
            return

        channel = self.bot.get_channel(payload.channel_id) or await self.bot.fetch_channel(payload.channel_id)
        message = await channel.fetch_message(payload.message_id)
        user    = payload.member or await self.bot.fetch_user(payload.user_id)

        if embed_type == "tag reminder":
            # only the reminded user or someone who can manage messages can dismiss the reminder
            member = payload.member
            if payload.user_id == invoker_id or (member is not None and channel.permissions_for(member).manage_messages):
                utl_s.log(f"event reaction: genre tag reminder dismissed by {user} in #{channel}")
                await message.delete()
                utl_p.delete_single(payload.channel_id, payload.message_id)
            return

        if not message.embeds:
            return
        embed = message.embeds[0]
        name  = utl_t.clean_text(getattr(user, "display_name", user.name))[:20].strip()

        if embed_type == "recommendation":
            if payload.guild_id is not None and not utl_g.functionality_enabled(payload.guild_id, "backlog functionality"):
                return
            entries = fnc_m.recommendation_entries(str(embed.description))
            if len(entries) == 0:
                return # e.g. older recommendations without real items
            fnc_m.append_entries(user, entries)
            await self.append_footer(message, embed, f"-added to {name}'s backlog")

        elif embed_type == "pingterest":
            if payload.guild_id is None or not utl_g.functionality_enabled(payload.guild_id, "pingable interests functionality"):
                return
            pingterest = fnc_pi.find(payload.guild_id, str(embed.title).lower().split("pingterest: ")[-1].strip())
            if pingterest is None:
                return
            joined = user.id in fnc_pi.subscriber_ids(payload.guild_id, pingterest)

            if react == "✅":
                if joined:
                    await self.append_footer(message, embed, f"-{name} already joined")
                    return
                fnc_pi.add_subscriber(payload.guild_id, pingterest, user)
                footer_text = f"-{name} joined!"
            else:
                if not joined:
                    await self.append_footer(message, embed, f"-{name} already unjoined")
                    return
                fnc_pi.remove_subscriber(payload.guild_id, pingterest, user.id)
                footer_text = f"-{name} left..."
            await self.append_footer(message, embed, footer_text)



    async def append_footer(self, message, embed, line: str) -> None:
        """reaction embed responses (recommendations, pingterests): the result is noted in the footer"""
        utl_s.log(f"event reaction on '{embed.title}': {line.lstrip('-')}")
        footer = (str(embed.footer.text) if embed.footer and embed.footer.text else "") + "\n" + line
        embed.set_footer(text=footer.strip()[-2048:])
        try:
            await message.edit(embed=embed)
        except Exception as e:
            utl_s.debug(f"Error while editing embed footer: {e}")



    async def turing_test(self, server, payload) -> None:
        """kicks (default) or bans not yet verified users who react with the trigger emoji to the turing test message"""
        if not (utl_g.functionality_enabled(server.id, "access wall") and utl_g.functionality_enabled(server.id, "turing test")):
            return
        if payload.channel_id != utl_g.get_db_channel_id(server.id, "turing channel"):
            return
        _, trigger_emoji, message_id = utl_g.get_functionality(server.id, "turing test")
        if not utl_s.represents_integer(str(message_id).strip()) or payload.message_id != int(message_id) or not trigger_emoji:
            return
        if not utl_r.same_emoji(str(payload.emoji), trigger_emoji):
            return

        member          = payload.member or server.get_member(payload.user_id)
        accesswall_role = utl_d.get_special_role(server, "access wall role")
        verified_role   = utl_d.get_special_role(server, "verified role")
        if member is None or accesswall_role is None or accesswall_role not in member.roles or (verified_role is not None and verified_role in member.roles):
            return
        ban = utl_g.functionality_enabled(server.id, "turing test ban")
        if utl_mod.is_immune(self.bot, server, member.id, "ban" if ban else "kick"):
            return

        key = (server.id, member.id)
        if key in self.turing_pending or key in self.turing_removed:
            return # second react: the first one already takes care of it
        self.turing_pending.add(key)
        try:
            await asyncio.sleep(10)
            # verified or gone in the meantime?
            member = server.get_member(member.id)
            if member is None or accesswall_role not in member.roles or (verified_role is not None and verified_role in member.roles):
                return
            await self.turing_remove(server, member, ban)
        finally:
            self.turing_pending.discard(key)



    async def turing_remove(self, server, member, ban: bool) -> None:
        """kicks/bans the member who failed the turing test (with the ban message DM if set)"""
        if utl_g.functionality_enabled(server.id, "turing ban message"):
            text = utl_g.get_functionality(server.id, "turing ban message")[1].strip()
            if text:
                try:
                    await member.send(embed=discord.Embed(title="", description=utl_g.custom_text_parse(text, member.id)[:4096], color=0xB80F0A))
                except Exception as e:
                    utl_s.debug(f"Error while trying to DM user banned by turing test: {e}")

        self.turing_removed.add((server.id, member.id))
        try:
            if ban:
                await server.ban(member, reason=TURING_BAN_REASON, delete_message_seconds=0)
            else:
                await server.kick(member, reason=TURING_KICK_REASON)
        except Exception as e:
            self.turing_removed.discard((server.id, member.id))
            if not utl_d.is_mfa_error(e):
                raise
            await self.notify(server, None, "⚠️ Error", f"Could not {'ban' if ban else 'kick'} {member.mention} (failed Turing Test): {utl_d.error_text(e)}")
            return
        await self.notify(server, None, "Failed Turing Test", f"{'Banned' if ban else 'Kicked'} {member.mention} {utl_g.emoji('ban')}", f"NAME: {member.name}, ID: {member.id}", member.display_avatar.url, None, RED)

        accesswall_channel = utl_d.get_special_channel(server, "access wall channel")
        if accesswall_channel is not None:
            try:
                await accesswall_channel.send(f"Bye <@{member.id}>! {utl_g.emoji('bye')}")
            except Exception:
                pass



async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(EventResponse(bot))

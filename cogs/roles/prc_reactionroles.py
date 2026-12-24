from discord.ext            import commands
from cogs.roles.utl_roles   import RoleUtils    as utl_r
from cogs.utils.utl_discord import DiscordUtils as utl_d
from cogs.utils.utl_general import GeneralUtils as utl_g
from cogs.utils.utl_simple  import SimpleUtils  as utl_s

# PROCESS FOR ASSIGNING ROLES VIA REACTIONS IN THE ROLES CHANNEL OF MODERATED SERVERS



class ReactionRoles(commands.Cog):
    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot



    def find_reaction_role(self, payload, adding: bool):
        """(server, role, radiobutton, category rows: role_id -> role row, in access wall role channel) for a reaction on an active reaction role embed, None otherwise
        embeds are in the role channel and (access wall reaction roles on, marked categories) in the access wall role channel"""
        if payload.guild_id is None or not self.bot.is_active() or not self.bot.is_moderated_server(payload.guild_id):
            return None
        if payload.user_id == self.bot.user.id:
            return None

        server = self.bot.get_guild(payload.guild_id)
        if server is None or not utl_g.functionality_enabled(server.id, "reaction roles"):
            return None
        if payload.channel_id == utl_g.get_db_channel_id(server.id, "role channel"):
            wall = False
        elif payload.channel_id == utl_g.get_db_channel_id(server.id, "access wall role channel") and utl_g.functionality_enabled(server.id, "access wall reaction roles"):
            wall = True
        else:
            return None

        message_key = "wall_msg_id" if wall else "msg_id"
        setting = next((s for s in utl_r.get_reaction_settings(server.id) if s[message_key] == payload.message_id and (s["access_wall"] or not wall)), None)
        if setting is None:
            return None

        rows     = utl_r.get_role_rows(server.id)
        category = {role_id: row for role_id, row in rows.items() if row["category"] == setting["category"]}
        role_id  = next((role_id for role_id, row in category.items() if row["emoji"] and utl_r.same_emoji(row["emoji"], str(payload.emoji))), None)
        role     = server.get_role(role_id) if role_id is not None else None

        # never hand out roles with higher permissions, special roles (verified, timeout, inactivity, moderator tiers...) or unassignable roles via react,
        # behind the access wall also no roles that show more channels (but they can always be given back: that never shows more)
        if role is not None:
            special  = utl_r.special_role_ids(server.id)
            baseline = utl_r.baseline_permissions(self.bot, server)
            if wall and adding:
                allowed = utl_r.access_wall_features_on(server.id) and utl_r.assignable_behind_wall(server, role, rows, special, baseline)
            else:
                allowed = utl_r.self_assignable(role, rows, special, baseline)
            if not allowed:
                utl_s.debug(f"Reaction role {role.name} on server {server.id} can't be handed out {'behind the access wall' if wall else 'via react'}, ignoring react.")
                role = None
        return server, role, setting["radiobutton"], category, wall



    @commands.Cog.listener()
    async def on_raw_reaction_add(self, payload):
        found = self.find_reaction_role(payload, adding=True)
        if found is None:
            return
        server, role, radiobutton, category, wall = found

        member = payload.member or server.get_member(payload.user_id)
        if member is None or member.bot:
            return

        # react that doesn't belong to a role, or member that can't give themselves roles right now (muted, inactive, not verified: except in the access wall role channel)
        blocker = utl_r.self_assign_blocker(server, member)
        if role is None or (blocker is not None and not (wall and blocker == "access wall")):
            await self.remove_reactions(payload, member, [payload.emoji])
            return

        utl_s.log(f"event reaction role on {server.name}: {member} gets {role.name}")
        try:
            if radiobutton:
                special  = utl_r.special_role_ids(server.id)
                baseline = utl_r.baseline_permissions(self.bot, server)
                replaced = [r for r in member.roles if r.id in category and r != role and utl_r.radio_removable(r, special, baseline)]
                new_roles = [r for r in member.roles if r not in replaced and not r.is_default()] + ([role] if role not in member.roles else [])
                await member.edit(roles=new_roles, reason="reaction role")
                # their reacts for the replaced roles, so the embed shows the current choice (the remove event then finds the role already gone)
                await self.remove_reactions(payload, member, [category[r.id]["emoji"] for r in replaced if category[r.id]["emoji"]])
            elif role not in member.roles:
                await member.add_roles(role, reason="reaction role")
        except Exception as e:
            utl_s.debug(f"Could not assign role {role.name} to {member.name} on server {server.id}: {e}")
            if utl_d.is_mfa_error(e): # otherwise nobody would notice: members just don't get their roles
                await utl_d.report_mfa_error(self.bot, server.id, "Reaction roles can't be given")



    async def remove_reactions(self, payload, member, emojis: list) -> None:
        """removes the member's reactions with the given emojis from the reaction role message"""
        if len(emojis) == 0:
            return
        try:
            channel = self.bot.get_channel(payload.channel_id)
            message = await channel.fetch_message(payload.message_id)
            for emoji in emojis:
                await message.remove_reaction(emoji, member)
        except Exception as e:
            utl_s.debug(f"Could not remove reaction: {e}")



    @commands.Cog.listener()
    async def on_raw_reaction_remove(self, payload):
        found = self.find_reaction_role(payload, adding=False)
        if found is None:
            return
        server, role, _, _, wall = found
        if role is None:
            return

        member = server.get_member(payload.user_id) # payload.member is None for removed reactions
        if member is None or member.bot or role not in member.roles:
            return
        # the access wall role channel only counts for members behind the access wall: verified members keep their roles when their reactions there are cleared
        if wall and utl_r.self_assign_blocker(server, member) != "access wall":
            return

        utl_s.log(f"event reaction role on {server.name}: {member} loses {role.name}")
        try:
            await member.remove_roles(role, reason="reaction role")
        except Exception as e:
            utl_s.debug(f"Could not unassign role {role.name} from {member.name} on server {server.id}: {e}")
            if utl_d.is_mfa_error(e):
                await utl_d.report_mfa_error(self.bot, server.id, "Reaction roles can't be removed")



async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(ReactionRoles(bot))

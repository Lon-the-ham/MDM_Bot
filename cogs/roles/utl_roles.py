import discord
import os
import re
import sqlite3

from cogs.utils.utl_discord import DiscordUtils as utl_d
from cogs.utils.utl_general import GeneralUtils as utl_g
from cogs.utils.utl_simple  import SimpleUtils  as utl_s
from cogs.utils.utl_simple  import is_emoji



class RoleUtils():

    #########################################################################################################
    ##                                         role database                                               ##
    #########################################################################################################


    def update_role_database(bot, server) -> None:
        """syncs roles table of the server with its actual roles:
        adds new roles (unassignable, category none), removes deleted roles, updates names, colours and extra permissions"""
        if not os.path.isfile(f'databases/{server.id}/serversettings.db'):
            return

        baseline = RoleUtils.baseline_permissions(bot, server)
        conS = sqlite3.connect(f'databases/{server.id}/serversettings.db')
        curS = conS.cursor()
        known_ids    = [utl_s.force_integer(item[0]) for item in curS.execute("SELECT role_id FROM roles").fetchall()]
        existing_ids = [role.id for role in server.roles]

        for role_id in known_ids:
            if role_id not in existing_ids:
                curS.execute("DELETE FROM roles WHERE role_id = ?", (role_id,))

        for role in server.roles:
            if role.is_default():
                continue
            perms = ', '.join(RoleUtils.extra_permissions(role, baseline))
            if role.id in known_ids:
                curS.execute("UPDATE roles SET name = ?, color = ?, permissions = ? WHERE role_id = ?", (str(role.name), role.colour.value, perms, role.id))
            else:
                curS.execute("INSERT INTO roles VALUES (?, ?, ?, ?, ?, ?, ?)", (role.id, str(role.name), False, role.colour.value, "none", "", perms))
        conS.commit()



    def get_role_rows(server_id: int) -> dict:
        """role_id -> {name, assignable, category, emoji} from roles table, empty for servers without moderation database"""
        if not os.path.isfile(f'databases/{server_id}/serversettings.db'):
            return {}
        conS = sqlite3.connect(f'databases/{server_id}/serversettings.db')
        curS = conS.cursor()
        rows = curS.execute("SELECT role_id, name, assignable, category, emoji FROM roles").fetchall()
        return {utl_s.force_integer(item[0]): {"name": str(item[1]), "assignable": bool(item[2]), "category": str(item[3] or "none").lower(), "emoji": str(item[4] or "").strip()} for item in rows}



    def special_role_ids(server_id: int) -> list[int]:
        """IDs of the special roles (verified, timeout, inactivity, moderator tiers...): never self-assignable,
        also if they were assignable before they became special roles"""
        if not os.path.isfile(f'databases/{server_id}/serversettings.db'):
            return []
        conS = sqlite3.connect(f'databases/{server_id}/serversettings.db')
        return [utl_s.force_integer(item[0]) for item in conS.cursor().execute("SELECT role_id FROM special_roles").fetchall()]



    #########################################################################################################
    ##                                  permissions and assignability                                      ##
    #########################################################################################################


    def baseline_permissions(bot, server) -> set:
        """permissions of @everyone and the reference role (verified/community role), i.e. what every full member has anyway"""
        perms = {perm for perm, value in server.default_role.permissions if value}
        perms |= {perm for perm, value in utl_d.get_reference_role(bot, server).permissions if value}
        return perms



    def extra_permissions(role, baseline: set) -> list[str]:
        """permissions of role that go beyond the baseline permissions"""
        return [perm for perm, value in role.permissions if value and perm not in baseline]



    def has_extra_permissions(bot, server, role) -> bool:
        return len(RoleUtils.extra_permissions(role, RoleUtils.baseline_permissions(bot, server))) > 0



    def self_assignable(bot, server, role, rows: dict, special: list[int]) -> bool:
        """whether members can give themselves this role (role command, reaction roles)"""
        return (rows.get(role.id, {}).get("assignable", False) and role.id not in special and not role.managed and not role.is_default()
                and not RoleUtils.has_extra_permissions(bot, server, role))



    def radio_removable(bot, server, role, special: list[int]) -> bool:
        """roles a radiobutton choice may take away (other roles of the category): never special roles, integration roles or roles with extra permissions"""
        return role.id not in special and not role.managed and not role.is_default() and not RoleUtils.has_extra_permissions(bot, server, role)



    def penalty_role_ids(server) -> list[int]:
        """timeout and inactivity role: they replace the member's roles and give the saved ones back later (unmute, letmeout),
        so they must only be given via mute and the inactivity filter"""
        roles = [utl_d.get_special_role(server, key) for key in ["timeout role", "inactivity role"]]
        return [role.id for role in roles if role is not None]



    def self_assign_blocker(server, member):
        """why the member can't give themselves roles right now, None if they can:
        'timeout' (muted) or 'inactivity': their saved roles come back later, new roles would be mixed up with them,
        'access wall': not verified yet (roles can give access to channels)"""
        role_ids = [role.id for role in member.roles]
        for key in ["timeout", "inactivity"]:
            role = utl_d.get_special_role(server, f"{key} role")
            if role is not None and role.id in role_ids:
                return key
        if utl_g.functionality_enabled(server.id, "access wall"):
            role = utl_d.get_special_role(server, "access wall role")
            if role is not None and role.id in role_ids:
                return "access wall"
        return None



    def can_view(server, channel, roles: list) -> bool:
        """whether a member with only these roles (and @everyone) can see the channel: role permissions, then the overwrites of @everyone and of the roles (allow beats deny)"""
        roles = [server.default_role] + [role for role in roles if role != server.default_role]
        if any(role.permissions.administrator for role in roles):
            return True
        visible    = any(role.permissions.view_channel for role in roles)
        overwrites = channel.overwrites
        if server.default_role in overwrites:
            allow, deny = overwrites[server.default_role].pair()
            visible = (visible and not deny.view_channel) or allow.view_channel
        pairs = [overwrites[role].pair() for role in roles[1:] if role in overwrites]
        if any(deny.view_channel for _, deny in pairs):
            visible = False
        if any(allow.view_channel for allow, _ in pairs):
            visible = True
        return visible



    def revealed_channels(server, role) -> list:
        """channels a member behind the access wall (@everyone and access wall role) would see with this role, but can't see without it"""
        wall_role = utl_d.get_special_role(server, "access wall role")
        base = [wall_role] if wall_role is not None else []
        return [channel for channel in server.channels if RoleUtils.can_view(server, channel, base + [role]) and not RoleUtils.can_view(server, channel, base)]



    def access_wall_features_on(server_id: int) -> bool:
        return all(utl_g.functionality_enabled(server_id, name) for name in ["access wall", "reaction roles", "access wall reaction roles"])



    def assignable_behind_wall(bot, server, role, rows: dict, special: list[int]) -> bool:
        """self-assignable and doesn't let members behind the access wall see any more channels (members there should only see the access wall area until verified)"""
        return RoleUtils.self_assignable(bot, server, role, rows, special) and not RoleUtils.revealed_channels(server, role)



    def access_wall_reaction_roles(bot, server) -> list:
        """roles the access wall role channel hands out (feature on, with access wall and reaction roles): roles of the marked categories that are assignable behind the access wall"""
        if not RoleUtils.access_wall_features_on(server.id):
            return []
        rows       = RoleUtils.get_role_rows(server.id)
        special    = RoleUtils.special_role_ids(server.id)
        categories = [setting["category"] for setting in RoleUtils.get_reaction_settings(server.id) if setting["access_wall"]]
        return [role for role in server.roles if rows.get(role.id, {}).get("category") in categories and RoleUtils.assignable_behind_wall(bot, server, role, rows, special)]



    async def remove_access_wall_reactions(server, user_ids: list[int]) -> None:
        """removes the reactions of these users (verified or left the server) from the embeds in the access wall role channel only:
        the regular role channel keeps its reactions (they show how popular the roles are), the roles themselves stay"""
        channel = utl_d.get_special_channel(server, "access wall role channel")
        ids     = set(user_ids)
        if channel is None or not ids:
            return
        for setting in RoleUtils.get_reaction_settings(server.id, only_active=False):
            if setting["wall_msg_id"] <= 0:
                continue
            try:
                message = await channel.fetch_message(setting["wall_msg_id"])
            except Exception:
                continue # (already gone)
            for reaction in message.reactions:
                try:
                    async for user in reaction.users():
                        if user.id in ids:
                            await message.remove_reaction(reaction.emoji, user)
                except Exception as e:
                    utl_s.debug(f"Could not remove access wall reaction {reaction.emoji} on server {server.id}: {e}")



    def has_saved_roles(server, member) -> bool:
        """muted or marked as inactive: unmute/letmeout give back the saved roles, roles given in the meantime would get lost"""
        return RoleUtils.self_assign_blocker(server, member) in ["timeout", "inactivity"]



    #########################################################################################################
    ##                                            parsing                                                  ##
    #########################################################################################################


    def find_role(server, text: str):
        """role by mention, ID, exact name or alphanumeric name (case insensitive), None if not found"""
        text = text.strip()
        role_id_text = text[3:-1] if (text.startswith("<@&") and text.endswith(">")) else text
        if utl_s.represents_integer(role_id_text):
            role = server.get_role(int(role_id_text))
            if role is not None or role_id_text != text:
                return role
            # not an ID: names can be numbers too (e.g. a role called '2024')

        for role in server.roles:
            if role.name.lower() == text.lower():
                return role
        compact = utl_s.alphanum(text)
        if compact == "":
            return None
        return next((role for role in server.roles if utl_s.alphanum(role.name) == compact), None)



    def role_mention_ids(text: str) -> list[int]:
        """IDs of all role mentions in text"""
        return [int(x) for x in re.findall(r"<@&(\d+)>", text)]



    def is_hexcolour(text: str) -> bool:
        return re.fullmatch(r"#?(0x)?[0-9a-fA-F]{6}", text.strip()) is not None



    def hexcolour_to_int(text: str) -> int:
        return int(text.strip().removeprefix("#").removeprefix("0x"), 16)



    #########################################################################################################
    ##                                             emoji                                                   ##
    #########################################################################################################


    def is_usable_emoji(bot, text: str) -> bool:
        """unicode emoji or custom emoji the bot has access to"""
        return is_emoji(text) or text in [str(e) for e in bot.emojis]



    def custom_emoji_id(text: str):
        """ID of custom emoji string like <:name:123>, None for unicode emoji"""
        match = re.fullmatch(r"<a?:[\w~]+:(\d+)>", text.strip()) # '~' as in 'name~1' (emojis with the same name)
        return int(match.group(1)) if match else None



    def same_emoji(a: str, b: str) -> bool:
        """unicode emoji by string, custom emoji by ID (so renamed custom emoji still match)"""
        a, b = str(a).strip(), str(b).strip()
        if a == b:
            return True
        id_a, id_b = RoleUtils.custom_emoji_id(a), RoleUtils.custom_emoji_id(b)
        return id_a is not None and id_a == id_b



    #########################################################################################################
    ##                                            embeds                                                   ##
    #########################################################################################################


    async def send_category_embeds(ctx, header: str, categories: dict, colour: int) -> None:
        """categories: name -> list of lines, sent as embed fields (max 25 fields / 6000 characters per embed)"""
        embeds  = [discord.Embed(title=header, color=colour)]
        for category in sorted(categories):
            for i, chunk in enumerate(utl_d.chunk_text(categories[category], 1024)): # field value limit
                name = category if i == 0 else f"{category} (cont.)"
                if len(embeds[-1].fields) >= 25 or len(embeds[-1]) + len(name) + len(chunk) > 5800:
                    embeds.append(discord.Embed(title="", color=colour))
                embeds[-1].add_field(name=name, value=chunk, inline=True)
        for embed in embeds:
            await ctx.send(embed=embed)



    #########################################################################################################
    ##                                        reaction roles                                               ##
    #########################################################################################################


    def get_reaction_settings(server_id: int, only_active: bool = True) -> list[dict]:
        """all settings of the reaction role categories (categories are saved in lower case), ordered by rank"""
        conS = sqlite3.connect(f'databases/{server_id}/serversettings.db')
        curS = conS.cursor()
        rows = curS.execute("SELECT role_category, active, radiobutton, msg_id, rank, embed_header, embed_text, embed_footer, embed_color, access_wall, wall_msg_id FROM reaction_role_settings ORDER BY rank").fetchall()
        keys = ["category", "active", "radiobutton", "msg_id", "rank", "header", "text", "footer", "colour", "access_wall", "wall_msg_id"]
        settings = [dict(zip(keys, row)) for row in rows]
        for setting in settings:
            setting["category"]    = str(setting["category"]).lower()
            setting["active"]      = bool(setting["active"])
            setting["radiobutton"] = bool(setting["radiobutton"])
            setting["msg_id"]      = utl_s.force_integer(setting["msg_id"])
            setting["access_wall"] = bool(setting["access_wall"])
            setting["wall_msg_id"] = utl_s.force_integer(setting["wall_msg_id"])
            setting["rank"]        = utl_s.force_integer(setting["rank"])
        return [setting for setting in settings if setting["active"] or not only_active]



    def is_radiobutton_category(server_id: int, category: str) -> bool:
        return any(setting["category"] == category.lower() and setting["radiobutton"] for setting in RoleUtils.get_reaction_settings(server_id, only_active=False))



    def save_reaction_category(server_id: int, category: str, active: bool, radiobutton: bool = False, header: str = "") -> bool:
        """switches a reaction role category on/off, creates it (as last category) if it doesn't exist yet, returns True if it was created"""
        conS = sqlite3.connect(f'databases/{server_id}/serversettings.db')
        curS = conS.cursor()
        created = curS.execute("SELECT 1 FROM reaction_role_settings WHERE role_category = ?", (category,)).fetchone() is None
        if created:
            rank = len(RoleUtils.get_reaction_settings(server_id, only_active=False)) + 1
            curS.execute("INSERT INTO reaction_role_settings (role_category, active, radiobutton, msg_id, rank, embed_header, embed_text, embed_footer, embed_color, access_wall, wall_msg_id) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                         (category, active, radiobutton, -1, rank, header, "", "", None, False, -1))
        else:
            curS.execute("UPDATE reaction_role_settings SET active = ? WHERE role_category = ?", (active, category))
        conS.commit()
        return created



    def mark_access_wall_category(server_id: int, category: str, marked: bool) -> None:
        """roles of marked reaction role categories are also in the access wall role channel"""
        conS = sqlite3.connect(f'databases/{server_id}/serversettings.db')
        conS.execute("UPDATE reaction_role_settings SET access_wall = ? WHERE role_category = ?", (marked, category))
        conS.commit()



    def rerank_reaction_categories(server_id: int, first: str = None, position: int = None) -> None:
        """renumbers the ranks of the reaction role categories without gaps (1, 2, 3...)
        optionally puts category <first> at given position"""
        categories = [setting["category"] for setting in RoleUtils.get_reaction_settings(server_id, only_active=False)]
        if first is not None and first in categories:
            categories.remove(first)
            position = max(1, min(position, len(categories) + 1))
            categories.insert(position - 1, first)

        conS = sqlite3.connect(f'databases/{server_id}/serversettings.db')
        curS = conS.cursor()
        for i, category in enumerate(categories, start=1):
            curS.execute("UPDATE reaction_role_settings SET rank = ? WHERE role_category = ?", (i, category))
        conS.commit()

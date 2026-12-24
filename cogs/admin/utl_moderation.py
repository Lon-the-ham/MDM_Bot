import discord
import os
import sqlite3

from pathlib import Path

from cogs.admin.utl_admin   import AdministrationUtils as utl_a
from cogs.utils.utl_checks  import ComCheckUtils        as utl_c
from cogs.utils.utl_discord import DiscordUtils         as utl_d
from cogs.utils.utl_general import GeneralUtils         as utl_g
from cogs.utils.utl_simple  import SimpleUtils          as utl_s
from cogs.utils.utl_time    import TimeUtils            as utl_tm



PROTECTION_ACTIONS = ["ban", "kick", "mute"]



class ModerationUtils():

    #########################################################################################################
    ##                                        moderated servers                                            ##
    #########################################################################################################


    def get_moderated_servers() -> list[int]:
        """IDs of all servers with moderation enabled, main server (num 0) first"""
        try:
            conB = sqlite3.connect('databases/botsettings.db')
            curB = conB.cursor()
            server_ids = [utl_s.force_integer(item[0]) for item in curB.execute("SELECT value FROM bot_settings WHERE name = ? ORDER BY num ASC", ("server id",)).fetchall()]
            return [server_id for server_id in server_ids if server_id > 0]

        except Exception as e:
            utl_s.debug(f"Error while trying to get all moderated servers from settings: {e}")
            result = []
            for dir_name in [name for name in os.listdir("./databases") if os.path.isdir(f"./databases/{name}")]:
                if utl_s.represents_integer(dir_name):
                    if os.path.isfile(f"./databases/{dir_name}/serversettings.db") and not os.path.isfile(f"./databases/{dir_name}/unmoderate.txt"):
                        result.append(utl_s.force_integer(dir_name))
            return result



    def add_moderated_server(server_id: int, server_name: str = "", main: bool = False) -> bool:
        """registers server for moderation (the main server with num 0 if free, so it comes first), returns False if it already was registered"""
        if server_id in ModerationUtils.get_moderated_servers():
            return False

        conB = sqlite3.connect('databases/botsettings.db')
        curB = conB.cursor()
        num_list = [utl_s.force_integer(item[0]) for item in curB.execute("SELECT num FROM bot_settings WHERE name = ?", ("server id",)).fetchall()]
        num      = 0 if (main or len(num_list) == 0) and 0 not in num_list else max(num_list) + 1
        curB.execute("INSERT INTO bot_settings VALUES (?, ?, ?, ?)", ("server id", num, str(server_id), server_name))
        conB.commit()

        utl_g.create_serverspecific_mod_database(server_id)
        if os.path.isfile(f"databases/{server_id}/unmoderate.txt"):
            os.remove(f"databases/{server_id}/unmoderate.txt")
        return True



    def remove_moderated_server(server_id: int) -> bool:
        """unregisters server from moderation (its serversettings.db is kept), returns False if it wasn't registered"""
        conB = sqlite3.connect('databases/botsettings.db')
        curB = conB.cursor()
        curB.execute("DELETE FROM bot_settings WHERE name = ? AND value = ?", ("server id", str(server_id)))
        conB.commit()

        if curB.rowcount == 0:
            return False

        if os.path.isdir(f"databases/{server_id}"):
            Path(f"databases/{server_id}/unmoderate.txt").touch()
        return True



    def load_modtier_settings(bot) -> None:
        """caches the moderator tier role IDs (1 to 4, -1 if not set) of every moderated server in bot.modtier_settings"""
        for server_id in bot.moderated_server_ids:
            tx_mod_ids = [-1, -1, -1, -1]
            try:
                conS = sqlite3.connect(f'databases/{server_id}/serversettings.db')
                curS = conS.cursor()
                for role_key, role_id in curS.execute("SELECT role_key, role_id FROM special_roles").fetchall():
                    if role_key.endswith("_moderator"):
                        num = utl_s.force_integer(role_key[1])
                        if num > 0 and num < 5:
                            tx_mod_ids[num-1] = role_id
            except Exception as e:
                utl_s.debug(f"Error while trying to find moderator role settings in server with ID {server_id}: {e}")

            bot.modtier_settings[server_id] = {i+1: tx_mod_ids[i] for i in range(4)}



    def enable_moderation(bot, server_id: int, server_name: str = "") -> bool:
        """returns False if moderation was already enabled"""
        if not ModerationUtils.add_moderated_server(server_id, server_name):
            return False
        bot.moderated_server_ids = ModerationUtils.get_moderated_servers()
        ModerationUtils.load_modtier_settings(bot)
        return True



    def disable_moderation(bot, server_id: int) -> bool:
        """returns False if moderation was not enabled, the main server can't be unmoderated"""
        if server_id == bot.main_guild_id:
            return False
        if not ModerationUtils.remove_moderated_server(server_id):
            return False
        bot.moderated_server_ids = ModerationUtils.get_moderated_servers()
        bot.modtier_settings.pop(server_id, None)
        return True



    #########################################################################################################
    ##                                         finding users                                               ##
    #########################################################################################################


    def parse_user_id(args: list[str], scope: str = "first") -> tuple[int, str]:
        """user ID from mention or ID in the first argument (scope 'first') or any argument (scope 'all')
        returns user ID and the remaining text, raises ValueError if none found"""

        if len(args) == 0:
            raise ValueError("No user provided.")

        candidates = args[:1] if scope == "first" else args
        for i, arg in enumerate(candidates):
            # anywhere in the text (scope 'all') a bare number is only an ID with at least 17 digits: e.g. `until 1735771908` is a time
            user_id = utl_s.user_id(arg, plain=(scope == "first" or len(arg) >= 17))
            if user_id is not None:
                return user_id, ' '.join(args[:i] + args[i+1:])

        raise ValueError("No valid user ID or user mention found.")



    def find_member(server, args: list[str]):
        """member by ID/mention, exact name, exact display name or alphanumeric name, None if not found"""
        if len(args) == 0:
            return None
        try:
            user_id, rest = ModerationUtils.parse_user_id(args, "first")
            member = server.get_member(user_id)
            if member is not None:
                return member
        except ValueError:
            pass

        name     = '_'.join(args).lower()
        nickname = ' '.join(args).lower()
        compact  = utl_s.alphanum(' '.join(args))

        for check in [lambda m: str(m.name).lower() == name,
                      lambda m: str(m.display_name).lower() == nickname,
                      lambda m: compact != "" and utl_s.alphanum(m.name) == compact]:
            for member in server.members:
                if check(member):
                    return member
        return None



    #########################################################################################################
    ##                                    immunity and protections                                         ##
    #########################################################################################################


    def is_immune(bot, server, user_id: int, action: str) -> bool:
        """bot accounts, bot masters, members with manage server permission and moderator tiers with <action>_immunity cannot be punished"""
        if user_id in utl_a.app_ids() + [bot.user.id] or user_id in bot.bot_master_ids:
            return True

        member = server.get_member(user_id)
        if member is None:
            return False
        if member.guild_permissions.manage_guild or member.guild_permissions.administrator:
            return True
        if utl_c.get_mod_tier(bot, member) > 0 and utl_c.has_permission(bot, member, f"{action}_immunity"):
            return True
        return False



    def role_list(role_ids: list[int]) -> str:
        """mentions of the roles, 'none' without any"""
        return ', '.join(f"<@&{role_id}>" for role_id in role_ids) or "none"



    def outranks(invoker, member) -> bool:
        """whether the invoker's highest role is above the member's (the server owner outranks everyone), like discord's own moderation"""
        return invoker == member.guild.owner or invoker.top_role > member.top_role



    def protection_level(server, user_id: int, action: str) -> int:
        """protection of user (directly or via role) against action: 0 none, 1 soft (needs confirmation), 2 hard"""
        if action not in PROTECTION_ACTIONS or not os.path.isfile(f"databases/{server.id}/serversettings.db"):
            return 0

        conS = sqlite3.connect(f'databases/{server.id}/serversettings.db')
        curS = conS.cursor()
        levels = [utl_s.force_integer(item[0]) for item in curS.execute(f"SELECT {action} FROM protections WHERE id_type = ? AND obj_id = ?", ("user", user_id)).fetchall()]

        member = server.get_member(user_id)
        if member is not None:
            role_ids = [role.id for role in member.roles]
            levels  += [utl_s.force_integer(level) for obj_id, level in curS.execute(f"SELECT obj_id, {action} FROM protections WHERE id_type = ?", ("role",)).fetchall() if utl_s.force_integer(obj_id) in role_ids]

        return max(levels, default=0)



    #########################################################################################################
    ##                                     penalty notification                                            ##
    #########################################################################################################


    def penalty_notification_enabled(bot, server, user_id: int) -> bool:
        """users get a DM about their ban/kick/mute if the notification is enabled and they are full members (have the reference role)"""
        if not utl_g.notification_enabled(server.id, "user mute/ban/kick"):
            return False

        member = server.get_member(user_id)
        return member is not None and utl_d.get_reference_role(bot, server) in member.roles



    async def notify_user(bot, user_id: int, text: str):
        """returns the sent DM (None if it couldn't be sent), so it can be retracted if the penalty fails"""
        try:
            user = await bot.fetch_user(user_id)
            return await user.send(embed=discord.Embed(title="", description=text, color=0xB80F0A))
        except Exception as e:
            utl_s.debug(f"Error while trying to DM user {user_id}: {e}")
            return None



    async def retract_notification(message) -> None:
        if message is None:
            return
        try:
            await message.delete()
        except Exception as e:
            utl_s.debug(f"Error while trying to retract penalty notification: {e}")



    #########################################################################################################
    ##                                            timeout                                                  ##
    #########################################################################################################


    def is_fixed_role(role) -> bool:
        """roles that cannot be removed by the bot: @everyone, booster role, integration/bot roles"""
        return role.is_default() or role.managed or role.is_premium_subscriber()



    async def timeout_details(ctx, member, text: str, indefinite: bool):
        """(end time or None, readable time, reason, timeout role) for muting member, sends the error and returns None if that's not possible
        text: time period followed by the reason, indefinite: without time the timeout is indefinite (otherwise an error)"""
        now = utl_s.utcnow()
        try:
            seconds, timetext, reason = utl_tm.timeparse(text, now)
        except (ValueError, OverflowError):
            await ctx.send("Error: Given time is too far in the future.") # dates after the year 9999 (as with reminders)
            return None
        except Exception as e:
            await ctx.send(f"Error while trying to fetch time: {e}")
            return None

        if seconds is None and not indefinite:
            await ctx.send(f"Could not properly parse time. {utl_g.emoji('cover_eyes')}")
            return None
        if seconds is not None and seconds < 0:
            await ctx.send("Error: Given time is negative.")
            return None
        if seconds is not None and seconds < 60:
            await ctx.send("Timeout time is too short for me to act.")
            return None

        timeout_role = utl_d.get_special_role(ctx.guild, "timeout role")
        if timeout_role is None:
            await ctx.send("Error: Could not find Timeout role. Mods need to set it first.")
            return None
        if timeout_role in member.roles:
            await ctx.send(f"User already muted. {utl_g.emoji('think')}")
            return None
        return (None if seconds is None else now + seconds), timetext, reason, timeout_role



    async def apply_timeout(member, timeout_role, until) -> str:
        """saves member's roles (for unmuting), replaces them with the timeout role
        until: UNIX timestamp of the end of the timeout or None for indefinite
        returns '' if done, otherwise why the roles could not be changed"""
        server          = member.guild
        removable_roles = [role for role in member.roles if not ModerationUtils.is_fixed_role(role) and role != timeout_role]
        fixed_roles     = [role for role in member.roles if ModerationUtils.is_fixed_role(role) and not role.is_default()]

        conT = sqlite3.connect('databases/tracking.db')
        curT = conT.cursor()
        curT.execute("INSERT INTO users_excluded VALUES (?, ?, ?, ?, ?, ?, ?)", ("timeout", server.id, str(server.name), member.id, str(member.name), ';'.join([str(role.id) for role in removable_roles]), until))
        conT.commit()

        try:
            await member.edit(roles=fixed_roles + [timeout_role])
            return ""
        except Exception as e:
            utl_s.debug(f"Error while trying to edit roles for timeout: {e}")
            if utl_d.is_mfa_error(e): # one by one would fail the same way
                ModerationUtils.remove_timeout_entries(server.id, member.id)
                return utl_d.error_text(e)

        # one by one: timeout role first, so if that fails the member still has all roles (and the entry isn't needed)
        try:
            await member.add_roles(timeout_role)
        except Exception as e:
            utl_s.debug(f"Error while trying to add timeout role: {e}")
            ModerationUtils.remove_timeout_entries(server.id, member.id) # not muted, so no entry for auto-unmute/rejoin
            return utl_d.error_text(e)
        for role in removable_roles:
            try:
                await member.remove_roles(role)
            except Exception:
                utl_s.debug(f"Error with: {role}, {role.id}")
        return ""



    def pop_timeout_roles(server, user_id: int):
        """role IDs saved at the (latest) timeout of the user, removes the user's timeout entries
        returns None if there was no timeout entry"""
        conT = sqlite3.connect('databases/tracking.db')
        rows = conT.cursor().execute("SELECT role_id_list FROM users_excluded WHERE status = ? AND guild_id = ? AND user_id = ? ORDER BY rowid", ("timeout", server.id, user_id)).fetchall()
        if len(rows) == 0:
            return None
        ModerationUtils.remove_timeout_entries(server.id, user_id)
        return [utl_s.force_integer(x) for x in str(rows[-1][0] or "").replace(",", ";").split(";") if x.strip() != ""]



    def timeout_entry_exists(server_id: int, user_id: int, active_only: bool = False) -> bool:
        """whether a timeout of the user on the server is saved (active_only: one that hasn't expired yet, indefinite timeouts have no end time)"""
        query  = "SELECT 1 FROM users_excluded WHERE status = ? AND guild_id = ? AND user_id = ?"
        params = ["timeout", server_id, user_id]
        if active_only:
            query += " AND (utc_timestamp IS NULL OR utc_timestamp > ?)"
            params.append(utl_s.utcnow())
        conT = sqlite3.connect('databases/tracking.db')
        return conT.cursor().execute(query, params).fetchone() is not None



    def remove_timeout_entries(server_id: int, user_id: int) -> None:
        conT = sqlite3.connect('databases/tracking.db')
        conT.cursor().execute("DELETE FROM users_excluded WHERE status = ? AND guild_id = ? AND user_id = ?", ("timeout", server_id, user_id))
        conT.commit()



    async def end_timeout(member, timeout_role, role_ids: list[int]) -> str:
        """removes timeout role and gives back the roles with given IDs (keeping roles the bot can't remove)
        returns '' if done, otherwise why the timeout role could not be removed"""
        server      = member.guild
        old_roles   = [role for role in [server.get_role(role_id) for role_id in role_ids] if role is not None and not ModerationUtils.is_fixed_role(role) and role != timeout_role]
        fixed_roles = [role for role in member.roles if ModerationUtils.is_fixed_role(role) and not role.is_default()]

        try:
            await member.edit(roles=fixed_roles + old_roles)
            return ""
        except Exception as e:
            utl_s.debug(f"Error while trying to edit roles for unmute: {e}")
            if utl_d.is_mfa_error(e): # one by one would fail the same way
                return utl_d.error_text(e)

        try:
            await member.remove_roles(timeout_role)
        except Exception as e:
            utl_s.debug(f"Error while trying to remove timeout role: {e}")
            return utl_d.error_text(e)
        for role in old_roles:
            try:
                await member.add_roles(role)
            except Exception:
                utl_s.debug(f"Error with: {role}, {role.id}")
        return ""

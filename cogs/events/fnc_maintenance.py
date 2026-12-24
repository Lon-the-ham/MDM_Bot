import asyncio
import sqlite3

from cogs.admin.utl_inactivity import InactivityUtils as utl_ia
from cogs.admin.utl_moderation import ModerationUtils as utl_mod
from cogs.roles.utl_roles      import RoleUtils       as utl_r
from cogs.utils.utl_checks     import ComCheckUtils   as utl_c
from cogs.utils.utl_discord    import DiscordUtils    as utl_d, MFA_EXPLANATION
from cogs.utils.utl_general    import GeneralUtils    as utl_g
from cogs.utils.utl_simple     import SimpleUtils     as utl_s
from cogs.utils.utl_time       import DAY

# REGULAR MAINTENANCE TASKS (called by the time loops, the ones of the music features: fnc_music_maintenance)
# every task returns a list of notifications (title, message, success, server_id or None for the bot-wide channel), only unmuting sends them one by one

ROLE_CHECK_GRACE     = 10*60 # seconds after joining before a member without roles counts (the join event may still be giving the role)
REPORTED_ROLE_ISSUES = {} # (server id, issue) -> member IDs found last time: only new cases are reported, not the same ones every hour



class MaintenanceFunctions():

    #########################################################################################################
    ##                                            emoji check                                              ##
    #########################################################################################################


    def fixed_emoji(value: str, available: dict):
        """None if the value is fine, otherwise the corrected value ('' if the custom emoji isn't usable anymore)"""
        emoji_id = utl_r.custom_emoji_id(str(value or ""))
        if emoji_id is None:
            return None # unicode emoji or name: nothing to check
        current = available.get(emoji_id)
        if current is None:
            return ""
        return current if current != value else None



    def repair_column(cur, table: str, key_column: str, column: str, available: dict) -> list[tuple]:
        """repairs/removes the custom emojis of one column, returns [(key, removed emoji)]"""
        removed = []
        for key, value in cur.execute(f"SELECT {key_column}, {column} FROM {table} WHERE {column} IS NOT NULL AND {column} != ''").fetchall():
            new = MaintenanceFunctions.fixed_emoji(value, available)
            if new is None:
                continue
            cur.execute(f"UPDATE {table} SET {column} = ? WHERE {key_column} = ? AND {column} = ?", (new, key, value))
            if new == "":
                removed.append((key, value))
        return removed



    def check_emoji_tables(available: dict, server_ids: list[int]) -> dict:
        """repairs/removes custom emojis in the databases, returns {server_id or None: [removed descriptions]}"""
        removed = {}
        repair  = MaintenanceFunctions.repair_column

        # bot emojis (botsettings.db)
        conB = sqlite3.connect('databases/botsettings.db')
        gone = repair(conB.cursor(), "emoji", "name", "value", available)
        conB.commit()
        removed.setdefault(None, []).extend(f"{value} :: bot emoji `{name}` (fallback is used now)" for name, value in gone)

        # np reactions (userdata.db)
        conU = sqlite3.connect('databases/userdata.db')
        curU = conU.cursor()
        np_removed = set()
        for column in ["emoji1", "emoji2", "emoji3", "emoji4", "emoji5"]:
            np_removed |= {value for _, value in repair(curU, "np_reactions", "user_id", column, available)}
        conU.commit()
        if np_removed:
            removed[None].append(f"{', '.join(sorted(np_removed))} :: np reactions")

        # recurring reminders (schedule.db), reported to the reminder's server
        conS = sqlite3.connect('databases/schedule.db')
        curS = conS.cursor()
        gone = repair(curS, "recurring", "reminder_id", "emoji", available)
        conS.commit()
        guild_ids = dict(curS.execute("SELECT reminder_id, guild_id FROM recurring").fetchall())
        for reminder_id, value in gone:
            removed.setdefault(guild_ids.get(reminder_id), []).append(f"{value} :: recurring reminder `{reminder_id}`")

        # role emojis (serversettings.db of each moderated server)
        for server_id in server_ids:
            try:
                conR = sqlite3.connect(f'databases/{server_id}/serversettings.db')
                gone = repair(conR.cursor(), "roles", "role_id", "emoji", available)
                conR.commit()
                removed.setdefault(server_id, []).extend(f"{value} :: role <@&{role_id}>" for role_id, value in gone)
            except Exception as e:
                utl_s.debug(f"Error while checking role emojis of server {server_id}: {e}")
        return {server_id: lines for server_id, lines in removed.items() if lines}



    async def emoji_check(bot) -> list[tuple]:
        """repairs custom emojis whose name changed and removes the ones the bot can't use anymore"""
        if len(bot.guilds) == 0 or any(guild.unavailable for guild in bot.guilds):
            utl_s.debug("Skipping emoji check: not all servers are available.")
            return []
        available = {emoji.id: str(emoji) for emoji in bot.emojis}
        removed = await asyncio.to_thread(MaintenanceFunctions.check_emoji_tables, available, utl_mod.get_moderated_servers())
        if not removed:
            utl_s.debug("Successful emoji check: all good!")
            return []
        notifications = []
        for server_id, lines in removed.items():
            notifications.append(("Removed emojis that are no longer usable", '\n'.join(lines)[:4096], False, server_id))
        return notifications



    #########################################################################################################
    ##                                         inactivity filter                                           ##
    #########################################################################################################


    async def inactivity_filter(bot) -> list[tuple]:
        """puts members of moderated servers that weren't active for the set number of days into inactivity"""
        notifications = []
        now = utl_s.utcnow()
        for server_id in utl_mod.get_moderated_servers():
            server = bot.get_guild(server_id)
            if server is None or not utl_g.functionality_enabled(server_id, "inactivity filter"):
                continue

            role    = utl_d.get_special_role(server, "inactivity role")
            blocked = "The inactivity role is not set." if role is None else utl_ia.server_blocking_reason(server, role)
            if blocked:
                notifications.append(("Inactivity Filter", f"The inactivity filter is on, but: {blocked} No action was taken.", False, server_id))
                continue

            days = utl_ia.get_inactivity_days(server_id)
            _, _, start = utl_g.get_functionality(server_id, "inactivity filter")
            if not utl_s.represents_integer(str(start).strip()) or utl_s.force_integer(start) <= 0:
                # no start of counting known (e.g. after transfer): start now instead of judging everyone without data as inactive
                utl_g.set_functionality(server_id, "inactivity filter", param_2=str(now))
                continue
            start     = utl_s.force_integer(start)
            threshold = now - days * DAY
            if start > threshold:
                continue # not counting long enough yet

            activity = await asyncio.to_thread(utl_ia.saved_activity, server_id)
            moved, failed, stopped = [], [], ""
            for member in server.members:
                if role in member.roles or utl_ia.is_exempt(bot, member):
                    continue
                # joined within the set days (discord's or the saved join time, unknown join: counting starts now)
                if utl_ia.is_new_member(server, member, activity, now, days):
                    continue
                last_active = activity.get(member.id, (0, 0))[0]
                if max(last_active, start) > threshold:
                    continue
                reason = await utl_ia.put_into_inactivity(server, member, role)
                if reason == MFA_EXPLANATION:
                    stopped = reason # every further role edit would fail the same way
                    break
                if reason:
                    failed.append(f"{member.mention}: {reason}")
                else:
                    moved.append(member.mention)
                    await asyncio.sleep(1) # only after role edits (no request when the edit isn't possible)

            if moved or failed or stopped:
                text = ""
                if moved:
                    text += f"Put {len(moved)} user(s) into inactivity (no activity for {days} days):\n{' '.join(moved)}\n"
                if stopped:
                    text += f"\nStopped, no further members were checked: {stopped}\n"
                if failed:
                    text += f"\nCould not put {len(failed)} inactive user(s) into inactivity:\n" + '\n'.join(failed)
                notifications.append(("Inactivity Filter", text.strip()[:4096], not (failed or stopped), server_id))
        return notifications



    #########################################################################################################
    ##                                            role check                                               ##
    #########################################################################################################


    def role_issues(bot, server) -> dict:
        """issue -> members with inconsistent roles (bots, moderators and members still in membership screening aren't checked: moderators often give themselves every role)
        'no roles': no roles at all, although new members get one (access wall or automatic community role on)
        'timeout'/'inactivity'/'access wall': the timeout/inactivity/access wall role together with other roles (for the access wall: except roles of the access wall role channel)
        'unverified': with access wall on, other roles but neither the access wall role nor the verified role (and no penalty role, which replaces all roles)
        roles the bot can't give or take (@everyone, booster role, integration roles) don't count"""
        now     = utl_s.utcnow()
        members = [member for member in server.members if not member.bot and not member.pending and utl_c.get_mod_tier(bot, member) == 0]
        issues  = {}

        def other_roles(member, *exceptions) -> bool:
            return any(not utl_mod.is_fixed_role(role) and role not in exceptions for role in member.roles)

        access_wall = utl_g.functionality_enabled(server.id, "access wall")
        if access_wall or utl_g.functionality_enabled(server.id, "automatic role"):
            issues["no roles"] = [member for member in members if not other_roles(member)
                                  and (member.joined_at is None or now - member.joined_at.timestamp() > ROLE_CHECK_GRACE)]

        # timeout, inactivity and access wall role replace all other roles (the saved ones come back with unmute/letmeout, verifying gives the verified role),
        # except the roles of the access wall role channel (if on), which members behind the access wall can give themselves
        special    = {issue: utl_d.get_special_role(server, f"{issue} role") for issue in ["timeout", "inactivity", "access wall"]}
        wall_roles = utl_r.access_wall_reaction_roles(bot, server) if access_wall else []
        for issue, role in special.items():
            if role is not None and (issue != "access wall" or access_wall):
                allowed = [role] + (wall_roles if issue == "access wall" else [])
                issues[issue] = [member for member in members if role in member.roles and other_roles(member, *allowed)]

        verified_role = utl_d.get_special_role(server, "verified role")
        if access_wall and special["access wall"] is not None and verified_role is not None:
            penalty_roles = [role for role in [special["timeout"], special["inactivity"]] if role is not None]
            issues["unverified"] = [member for member in members if other_roles(member)
                                    and not any(role in member.roles for role in [special["access wall"], verified_role] + penalty_roles)]
        return issues



    async def role_check(bot) -> list[tuple]:
        """reports members of moderated servers with inconsistent roles (see role_issues) to the mods
        each case only once (and again if it comes back after it was fixed), not every hour"""
        texts = {
            "no roles": "{} member(s) have no roles at all, although new members get one (access wall or automatic role is on). Did giving them the role fail, or was a role removed or deleted?",
            "timeout":    "{} member(s) have the timeout role together with other roles. Was the mute incomplete (e.g. a role above my highest role), or did they get roles during the timeout?",
            "inactivity": "{} member(s) have the inactivity role together with other roles. Couldn't all roles be removed (e.g. a role above my highest role), or did they get roles while inactive?",
            "access wall": "{} member(s) have the access wall role together with other roles. Was the access wall role not removed when they were verified, or did they get roles before being verified?",
            "unverified": "{} member(s) have roles, but neither the access wall role nor the verified role. Was the access wall role removed by hand instead of verifying them, or did they join before the access wall was set up (see verifyall)?",
        }
        notifications = []
        for server_id in utl_mod.get_moderated_servers():
            server = bot.get_guild(server_id)
            if server is None:
                continue
            lines = []
            for issue, members in MaintenanceFunctions.role_issues(bot, server).items():
                reported = REPORTED_ROLE_ISSUES.get((server_id, issue), set())
                REPORTED_ROLE_ISSUES[(server_id, issue)] = {member.id for member in members}
                new = [member.mention for member in members if member.id not in reported]
                if new:
                    lines.append(texts[issue].format(len(new)) + "\n" + ' '.join(new))
            if lines:
                notifications.append(("Role check", '\n\n'.join(lines)[:4096], False, server_id))
        return notifications



    #########################################################################################################
    ##                                               unmuting                                              ##
    #########################################################################################################


    async def unmuting(bot, notify) -> None:
        """ends the timeouts that are over, notify: function (title, message, success, server_id) for the results"""
        now  = utl_s.utcnow()
        conT = sqlite3.connect('databases/tracking.db')
        curT = conT.cursor()
        # indefinite timeouts have no timestamp (NULL) and are never selected
        timeout_list = curT.execute("SELECT guild_id, user_id, role_id_list FROM users_excluded WHERE status = ? AND utc_timestamp <= ? ORDER BY utc_timestamp", ("timeout", now)).fetchall()
        unmute_count = 0 # max 20 role changes per loop

        for guild_id, user_id, role_id_list in timeout_list:
            title = "Auto-Unmute"

            # SERVER AND TIMEOUT ROLE

            server = bot.get_guild(guild_id)
            if server is None:
                await notify(title, f"Could not find server with ID {guild_id}. Unmuting <@{user_id}> was cancelled.", False)
                utl_mod.remove_timeout_entries(guild_id, user_id)
                continue
            if server.unavailable:
                continue # its roles and members may not be loaded: tried again later

            timeout_role = utl_d.get_special_role(server, "timeout role")
            if timeout_role is None:
                # the saved roles are removed from the database, so they are listed for the manual unmute
                role_ids    = utl_mod.pop_timeout_roles(server, user_id) or []
                saved_roles = ', '.join(f"<@&{role_id}>" for role_id in role_ids) or "none"
                await notify(title, f"Could not find Timeout role. Unmuting <@{user_id}> was cancelled. Please unmute manually.\nRoles before the timeout: {saved_roles}", False, guild_id)
                continue

            # MEMBER

            member = server.get_member(user_id)
            if member is None:
                # not on the server (anymore) and the timeout is over: nothing to undo, a rejoin is handled by on_member_join
                utl_mod.remove_timeout_entries(guild_id, user_id)
                continue

            if timeout_role not in member.roles:
                # timeout role removed by hand (not via unmute, which removes the entry): the saved roles would be lost otherwise
                role_ids = utl_mod.pop_timeout_roles(server, user_id) or []
                missing  = [role for role in [server.get_role(role_id) for role_id in role_ids] if role is not None and role not in member.roles and not utl_mod.is_fixed_role(role)]
                failed, mfa = [], ""
                for role in missing:
                    try:
                        await member.add_roles(role, reason="timeout over")
                    except Exception as e:
                        failed.append(role.mention)
                        if utl_d.is_mfa_error(e):
                            mfa = utl_d.error_text(e)
                text = f"The timeout role of <@{user_id}> was already removed by hand. {utl_g.emoji('think')}"
                if missing:
                    text += f"\nGave back their roles from before the timeout: {', '.join(role.mention for role in missing if role.mention not in failed) or 'none'}"
                if failed:
                    text += f"\nCould not give back: {', '.join(failed)}"
                if mfa:
                    text += f"\n{mfa}"
                await notify(title, text, not failed, guild_id)
                continue

            unmute_count += 1
            if unmute_count > 20:
                return
            await asyncio.sleep(1)

            # RESTORE ROLES (keeping roles the bot can't remove, e.g. booster role)

            role_ids = utl_mod.pop_timeout_roles(server, user_id) or []
            error = await utl_mod.end_timeout(member, timeout_role, role_ids)
            if error:
                # the saved roles are already removed from the database, so they are listed for the manual unmute
                saved_roles = ', '.join(f"<@&{role_id}>" for role_id in role_ids) or "none"
                await notify(title, f"Error while trying to remove Timeout role from <@{user_id}>: {error}\nPlease unmute manually.\nRoles before the timeout: {saved_roles}", False, guild_id)
                continue

            await notify(f"{title}: Timeout ended", f"Unmuted <@{user_id}>. {utl_g.emoji('unleashed_mild')}", True, guild_id)



    #########################################################################################################
    ##                                          database clean up                                          ##
    #########################################################################################################


    def clear_databases() -> None:
        """removes reaction embed data older than a year"""
        threshold = utl_s.utcnow() - 365*DAY
        conT = sqlite3.connect('databases/tracking.db')
        curT = conT.cursor()
        for table in ["reaction_embeds_singlepage", "reaction_embeds_multipage", "reaction_embeds_multipage_current"]:
            curT.execute(f"DELETE FROM {table} WHERE utc_timestamp < ?", (threshold,))
        conT.commit()

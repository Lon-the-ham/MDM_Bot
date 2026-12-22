import asyncio
import discord
import os
import sqlite3

from cogs.music.fnc_whoknows   import CROWN_MIN_PLAYS
from cogs.music.utl_music      import MusicUtils          as utl_m
from cogs.music.utl_scrobbles  import ScrobbleUtils       as utl_sc
from cogs.utils.utl_discord    import DiscordUtils        as utl_d
from cogs.utils.utl_general    import GeneralUtils        as utl_g
from cogs.utils.utl_simple     import SimpleUtils         as utl_s
from cogs.utils.utl_trans      import TransformationUtils as utl_t

# CROWN LISTS AND MODERATION
# crowns are per server, user statuses (crown/wk/scrobble bans) are bot-wide in userdata.db -> lastfm.details

CROWN_COLOUR   = 0x9d2933
PAGE_LENGTH    = 15
DEFAULT_TOP    = 100
# a stronger ban includes the weaker ones
BAN_STRENGTH   = {"crown_banned": 1, "wk_banned": 2, "scrobble_banned": 3}
BAN_NAMES      = {"crown_banned": "crown banned", "wk_banned": "who-knows banned", "scrobble_banned": "scrobble banned"}



class CrownFunctions():

    #########################################################################################################
    ##                                           utility                                                   ##
    #########################################################################################################


    def server_ids_with_crowns() -> list[int]:
        """IDs of all server folders with a community database"""
        result = []
        for name in os.listdir("databases"):
            if name.isdigit() and os.path.isfile(f"databases/{name}/community.db"):
                result.append(int(name))
        return result



    def eligible_members(server) -> dict:
        """lfm_name -> member of server members who can hold crowns"""
        return utl_m.server_lfm_members(server, ["wk_banned", "crown_banned"])



    def server_crowns(server_id: int) -> list[tuple]:
        """(artist_full, artist_key, holder, discord name, playcount) of all crowns of a server"""
        conC = sqlite3.connect(f'databases/{server_id}/community.db')
        curC = conC.cursor()
        return [(str(a or ""), str(k or ""), str(h or ""), str(d or ""), utl_s.force_integer(p)) for a, k, h, d, p in curC.execute("SELECT artist_full, artist_key, crown_holder, discord_name, playcount FROM scrobble_crowns").fetchall()]



    def remove_crowns_of(lfm_name: str) -> int:
        """removes the crowns of a last.fm user on all servers, returns number of removed crowns"""
        removed = 0
        for server_id in CrownFunctions.server_ids_with_crowns():
            try:
                conC = sqlite3.connect(f'databases/{server_id}/community.db')
                curC = conC.cursor()
                curC.execute("DELETE FROM scrobble_crowns WHERE UPPER(crown_holder) = ?", (lfm_name.upper(),))
                conC.commit()
                if curC.rowcount > 0:
                    removed += curC.rowcount
            except Exception as e:
                utl_s.debug(f"Error while removing crowns of {lfm_name} on server {server_id}: {e}")
        return removed



    def move_crowns(old_name: str, new_name: str) -> int:
        """gives the crowns of a last.fm user on all servers to another last.fm name (e.g. a renamed account), returns number of moved crowns"""
        moved = 0
        for server_id in CrownFunctions.server_ids_with_crowns():
            try:
                conC = sqlite3.connect(f'databases/{server_id}/community.db')
                curC = conC.cursor()
                curC.execute("UPDATE scrobble_crowns SET crown_holder = ? WHERE UPPER(crown_holder) = ?", (new_name, old_name.upper()))
                conC.commit()
                moved += max(curC.rowcount, 0)
            except Exception as e:
                utl_s.debug(f"Error while moving crowns of {old_name} to {new_name} on server {server_id}: {e}")
        return moved



    def clean_up_crowns() -> int:
        """recalculates the artist keys of all crowns (e.g. after alias changes) and keeps only the highest crown per artist, returns number of changed rows"""
        aliases = utl_sc.artist_alias_dict()
        changed = 0
        for server_id in CrownFunctions.server_ids_with_crowns():
            try:
                crowns  = CrownFunctions.server_crowns(server_id)
                best    = {}
                rekeyed = 0
                for artist_full, artist_key, holder, discord_name, playcount in crowns:
                    key = utl_m.compact_name(artist_full, "artist") if artist_full else artist_key
                    key = aliases.get(key, key)
                    rekeyed += key != artist_key
                    if key not in best or playcount > best[key][4]:
                        best[key] = (artist_full, key, holder, discord_name, playcount)
                if rekeyed == 0 and len(best) == len(crowns):
                    continue
                conC = sqlite3.connect(f'databases/{server_id}/community.db')
                curC = conC.cursor()
                curC.execute("DELETE FROM scrobble_crowns")
                curC.executemany("INSERT INTO scrobble_crowns VALUES (?,?,?,?,?,'')", list(best.values()))
                conC.commit()
                changed += rekeyed + len(crowns) - len(best)
            except Exception as e:
                utl_s.debug(f"Error while cleaning up crowns of server {server_id}: {e}")
        return changed



    def current_ban(status: str) -> str:
        """ban part of a status ('' if none)"""
        for ban in BAN_STRENGTH:
            if status.startswith(ban):
                return ban
        return ""



    def set_status(user_id: int, status: str) -> None:
        conU = sqlite3.connect('databases/userdata.db')
        curU = conU.cursor()
        curU.execute("UPDATE lastfm SET details = ? WHERE user_id = ?", (status, user_id))
        conU.commit()



    #########################################################################################################
    ##                                          crown lists                                                ##
    #########################################################################################################


    async def crowns(ctx, args: list[str]) -> None:
        member, _, _ = utl_d.fetch_member_and_colour(ctx, args)
        account = utl_m.lfm_account(member.id)
        if account is None:
            await ctx.send(embed=discord.Embed(description=f"Error: Could not find lastfm user name of {member.mention}.", color=0x000000))
            return
        lfm_name = account[0]

        crowns = [c for c in await asyncio.to_thread(CrownFunctions.server_crowns, ctx.guild.id) if c[2].lower() == lfm_name.lower()]
        crowns.sort(key=lambda c: c[4], reverse=True)
        lines  = [f"`{i}.` {utl_t.clean_text_escape_markdown(c[0].strip()[:100])} - **{c[4]}** plays" for i, c in enumerate(crowns, start=1)]
        if not lines:
            lines = [f"no crowns yet {utl_g.emoji('disappointed')}"]
        header = f"{utl_g.emoji('crown')} crowns of {lfm_name} on {ctx.guild.name}"
        await utl_d.embed_pages(ctx, header, utl_d.line_pages(lines, PAGE_LENGTH), CROWN_COLOUR, f"{len(crowns)} crowns in total", True)



    async def server_crowns_leaderboard(ctx) -> None:
        members = CrownFunctions.eligible_members(ctx.guild)
        lower   = {name.lower(): name for name in members}
        counts  = {}
        for _, _, holder, _, _ in await asyncio.to_thread(CrownFunctions.server_crowns, ctx.guild.id):
            name = lower.get(holder.lower())
            if name is not None:
                counts[name] = counts.get(name, 0) + 1
        ranking = sorted(counts.items(), key=lambda x: x[1], reverse=True)
        lines   = [f"`{i}.` [{utl_t.escape_link_text(members[name].name)}](https://www.last.fm/user/{name}) - **{n}** crowns" for i, (name, n) in enumerate(ranking, start=1)]
        if not lines:
            lines = ["no crowns on this server yet"]
        header = f"{utl_g.emoji('crown')} crowns on {ctx.guild.name}"
        await utl_d.embed_pages(ctx, header, utl_d.line_pages(lines, PAGE_LENGTH), CROWN_COLOUR, f"{sum(counts.values())} crowns in total", True)



    def top_artists(lfm_names: list[str], top: int) -> list[tuple]:
        """(artist_key, artist_full, plays, listeners) of the most scrobbled artists of these users"""
        if not lfm_names:
            return []
        conFm = utl_m.fm_connection()
        curFm = conFm.cursor()
        placeholders = ','.join('?' for _ in lfm_names)
        query = f"SELECT artist_key, COUNT(*), COUNT(DISTINCT lfm_name) FROM scrobbles WHERE lfm_name IN ({placeholders}) AND artist_key != '' GROUP BY artist_key ORDER BY COUNT(*) DESC, COUNT(DISTINCT lfm_name) DESC"
        if top > 0:
            query += f" LIMIT {int(top)}"
        rows  = curFm.execute(query, lfm_names).fetchall()
        names = utl_m.artist_spellings([row[0] for row in rows], lfm_names)
        return [(str(k), names.get(k, str(k)), utl_s.force_integer(p), utl_s.force_integer(l)) for k, p, l in rows]



    async def server_artist_crowns(ctx, args: list[str]) -> None:
        top = DEFAULT_TOP
        if args:
            if args[0].lower() in ["all", "a"]:
                top = 0
            elif utl_s.force_integer(args[0]) > 0:
                top = utl_s.force_integer(args[0])

        async with ctx.typing():
            members = utl_m.server_lfm_members(ctx.guild, ["wk_banned"])
            artists = await asyncio.to_thread(CrownFunctions.top_artists, list(members), top)
            crowns  = {c[1]: c for c in await asyncio.to_thread(CrownFunctions.server_crowns, ctx.guild.id)}
            lower   = {name.lower(): name for name in members}

        lines = []
        for i, (artist_key, artist_full, plays, listeners) in enumerate(artists, start=1):
            line  = f"`{i}.` **{utl_t.clean_text_escape_markdown(artist_full)} :**  {plays} plays - {listeners} listeners"
            crown = crowns.get(artist_key)
            if crown is not None and crown[2].lower() in lower:
                holder = lower[crown[2].lower()]
                line += f" - [{utl_t.escape_link_text(members[holder].name)}](https://www.last.fm/user/{holder}) ({crown[4]} plays)"
            else:
                line += " - `<it's free real estate>`"
            lines.append(line)
        if not lines:
            lines = ["no scrobbles on this server yet"]
        header = f"Top artists and crowns on {ctx.guild.name} {utl_g.emoji('crown')}"
        await utl_d.embed_pages(ctx, header, utl_d.line_pages(lines, PAGE_LENGTH), CROWN_COLOUR, "", True)



    def best_listeners(lfm_names: list[str], min_plays: int, only_keys: list[str] = None) -> dict:
        """artist_key -> (lfm_name, plays, artist_full) of the top listener among these users (ties: who reached the count first)"""
        if not lfm_names:
            return {}
        conFm = utl_m.fm_connection()
        curFm = conFm.cursor()
        placeholders = ','.join('?' for _ in lfm_names)
        query  = f"SELECT artist_key, lfm_name, COUNT(*), MAX(utc_time) FROM scrobbles WHERE lfm_name IN ({placeholders}) AND artist_key != ''"
        params = list(lfm_names)
        if only_keys is not None:
            if not only_keys:
                return {}
            query  += f" AND artist_key IN ({','.join('?' for _ in only_keys)})"
            params += only_keys
        query += f" GROUP BY artist_key, lfm_name HAVING COUNT(*) >= {int(min_plays)}"
        best = {}
        for key, name, count, last in curFm.execute(query, params).fetchall():
            count, last = utl_s.force_integer(count), utl_s.force_integer(last)
            if key not in best or count > best[key][1] or (count == best[key][1] and last < best[key][2]):
                best[key] = (str(name), count, last)
        names = utl_m.artist_spellings(list(best), lfm_names)
        return {k: (v[0], v[1], names.get(k, str(k))) for k, v in best.items()}



    def own_artists(lfm_name: str, min_plays: int) -> list[str]:
        conFm = utl_m.fm_connection()
        curFm = conFm.cursor()
        return [str(k) for (k,) in curFm.execute(f"SELECT artist_key FROM scrobbles WHERE lfm_name = ? AND artist_key != '' GROUP BY artist_key HAVING COUNT(*) >= {int(min_plays)}", (lfm_name,)).fetchall()]



    async def crown_peek(ctx, args: list[str]) -> None:
        """crowns the user would get by running who knows on artists they are the top listener of"""
        member, _, _ = utl_d.fetch_member_and_colour(ctx, args)
        account = utl_m.lfm_account(member.id)
        if account is None:
            await ctx.send(f"Error: Could not find lastfm user name of {member.mention}.", allowed_mentions=discord.AllowedMentions.none())
            return
        lfm_name, status = account
        if status.startswith(("crown_banned", "wk_banned", "scrobble_banned")):
            await ctx.send(f"{member.name} can't participate in the crown game. {utl_g.emoji('shrug')}")
            return

        async with ctx.typing():
            members = CrownFunctions.eligible_members(ctx.guild)
            if lfm_name not in members:
                await ctx.send(f"{member.name} can't hold crowns on this server at the moment (e.g. because of the inactivity role). {utl_g.emoji('shrug')}")
                return
            keys   = await asyncio.to_thread(CrownFunctions.own_artists, lfm_name, CROWN_MIN_PLAYS)
            best   = await asyncio.to_thread(CrownFunctions.best_listeners, list(members), CROWN_MIN_PLAYS, keys)
            crowns = {c[1]: c for c in await asyncio.to_thread(CrownFunctions.server_crowns, ctx.guild.id)}

        lines = []
        for key, (holder, plays, artist_full) in sorted(best.items(), key=lambda x: x[1][1], reverse=True):
            if holder != lfm_name:
                continue
            crown = crowns.get(key)
            if crown is not None and crown[2].lower() == lfm_name.lower():
                continue
            if crown is not None and crown[2]:
                lines.append(f"{utl_t.clean_text_escape_markdown(artist_full)} - **{plays}** plays (yoink from {utl_t.clean_text_escape_markdown(crown[3])}: {crown[4]} plays)")
            else:
                lines.append(f"{utl_t.clean_text_escape_markdown(artist_full)} - **{plays}** plays (free)")
        lines  = [f"`{i}.` {line}" for i, line in enumerate(lines, start=1)] or [f"no crowns to claim at the moment {utl_g.emoji('shrug')}"]
        header = f"{utl_g.emoji('crown')} crowns {member.name} could claim on {ctx.guild.name}"
        footer = f"use {ctx.bot.prfx}wk <artist> to claim a crown"
        await utl_d.embed_pages(ctx, header, utl_d.line_pages(lines, PAGE_LENGTH), CROWN_COLOUR, footer, True)



    #########################################################################################################
    ##                                          moderation                                                 ##
    #########################################################################################################


    def seed_crowns(server, reset: bool) -> tuple[int, int]:
        """gives crowns to the top listeners (only free crowns or crowns of users who can't hold them, all with reset)
        returns (number of new/changed crowns, number of removed crowns)"""
        members = CrownFunctions.eligible_members(server)
        best    = CrownFunctions.best_listeners(list(members), CROWN_MIN_PLAYS)
        crowns  = {c[1]: c for c in CrownFunctions.server_crowns(server.id)}
        lower   = {name.lower() for name in members}

        new_rows = []
        changed  = 0
        for key, (holder, plays, artist_full) in best.items():
            crown = crowns.get(key)
            valid = crown is not None and crown[2].lower() in lower
            if reset or not valid:
                new_rows.append((artist_full, key, holder, members[holder].name, plays, ""))
                if crown is None or crown[2].lower() != holder.lower() or crown[4] != plays:
                    changed += 1
            else:
                new_rows.append(crown + ("",))
        # crowns of artists nobody qualifies for anymore: removed on reset, otherwise kept if their holder can still hold crowns
        removed = 0
        for key, crown in crowns.items():
            if key not in best:
                if reset or crown[2].lower() not in lower:
                    removed += 1
                else:
                    new_rows.append(crown + ("",))

        conC = sqlite3.connect(f'databases/{server.id}/community.db')
        curC = conC.cursor()
        curC.execute("DELETE FROM scrobble_crowns")
        curC.executemany("INSERT INTO scrobble_crowns VALUES (?,?,?,?,?,?)", new_rows)
        conC.commit()
        return changed, removed



    async def crown_seed(ctx, args: list[str]) -> None:
        reset = len(args) > 0 and args[0].lower() in ["reset", "all", "full"]
        question = ("Recalculate **all** crowns of this server from scratch? Current crown holders that aren't the top listener anymore will lose their crowns."
                    if reset else "Give all free crowns (and crowns of users who can't hold them anymore) on this server to the respective top listeners? Crowns of users who can't hold them anymore are removed if nobody else qualifies.")
        if not await utl_d.confirmation_check(ctx, f"{question} Respond with `yes` or click ✅ to continue."):
            return
        if not await utl_sc.acquire_pipe(ctx, f"crown seed by {ctx.author.name}", "crown seeding"):
            return
        try:
            async with ctx.typing():
                changed, removed = await asyncio.to_thread(CrownFunctions.seed_crowns, ctx.guild, reset)
        finally:
            utl_sc.unblock_update()
        text = f"Done! {changed} crowns were handed out or changed hands" + (f", {removed} crowns were removed" if removed else "") + f". {utl_g.emoji('crown')}"
        await ctx.send(text)



    async def crown_remove(ctx, args: list[str]) -> None:
        if not args:
            await ctx.send("Error: Command needs argument (last.fm name, user mention/ID or `all`).")
            return

        if len(args) == 1 and args[0].lower() == "all":
            if not await utl_d.confirmation_check(ctx, "Are you sure you want to remove **all crowns on all servers**? Respond with `yes` or click ✅ to continue."):
                return
            servers = []
            for server_id in CrownFunctions.server_ids_with_crowns():
                try:
                    conC = sqlite3.connect(f'databases/{server_id}/community.db')
                    curC = conC.cursor()
                    curC.execute("DELETE FROM scrobble_crowns")
                    conC.commit()
                    if curC.rowcount > 0:
                        server = ctx.bot.get_guild(server_id)
                        servers.append(server.name if server else str(server_id))
                except Exception as e:
                    await ctx.send(f"Error while trying to remove all crowns from server {server_id}: {e}")
            if servers:
                await ctx.send(f"Successfully removed all crowns from {len(servers)} servers. {utl_g.emoji('unleashed')}\nServers: {', '.join(servers)}"[:2000])
            else:
                await ctx.send(f"Couldn't remove any crowns. {utl_g.emoji('disappointed')}")
            return

        for arg in args:
            account = utl_m.find_lfm_account(arg.replace("\\", ""))
            lfm_name = account[1] if account is not None else arg.replace("\\", "") # crowns of removed accounts can be removed by last.fm name
            removed = await asyncio.to_thread(CrownFunctions.remove_crowns_of, lfm_name)
            await ctx.send(f"Removed {removed} crowns of `{lfm_name}`.")



    async def set_ban(ctx, args: list[str], ban: str, active: bool) -> None:
        """crown/wk/scrobble (un)ban of users given as mentions, IDs or last.fm names"""
        if not args:
            await ctx.send("Command needs user arguments!")
            return

        for arg in args:
            account = utl_m.find_lfm_account(arg)
            if account is None:
                await ctx.send(embed=discord.Embed(description=f"user `{utl_t.clean_text(arg)}` not found in database", color=0x000000))
                continue
            user_id, lfm_name, status = account
            current = CrownFunctions.current_ban(status)

            if active:
                if current and BAN_STRENGTH[current] >= BAN_STRENGTH[ban]:
                    await ctx.send(embed=discord.Embed(description=f"<@{user_id}> is already {BAN_NAMES[current]}. No action taken.", color=0x000000))
                    continue
                extra = ""
                if ban == "scrobble_banned":
                    count, _ = await asyncio.to_thread(utl_sc.scrobble_stats, lfm_name)
                    if not await utl_d.confirmation_check(ctx, f"Scrobble banning <@{user_id}> deletes all their {count:,} scrobbles (`{lfm_name}`) and crowns. Respond with `yes` or click ✅ to continue."):
                        continue
                    if not await utl_sc.acquire_pipe(ctx, f"mod action by {ctx.author.name}", "deleting the scrobbles"):
                        continue
                    try:
                        deleted = await asyncio.to_thread(utl_sc.delete_scrobbles, lfm_name, -1)
                    finally:
                        utl_sc.unblock_update()
                    extra = f"\nDeleted {deleted:,} scrobbles."
                # the previous status is kept behind the ban, so lifting this ban restores it (statuses are checked with startswith)
                CrownFunctions.set_status(user_id, f"{ban};{status}" if status else ban)
                if ban in ["wk_banned", "scrobble_banned"]:
                    removed = await asyncio.to_thread(CrownFunctions.remove_crowns_of, lfm_name)
                    extra += f"\nRemoved {removed} crowns." if removed else ""
                elif ban == "crown_banned":
                    extra += f"\nUse `{ctx.bot.prfx}crownremove {lfm_name}` to also remove their existing crowns."
                await ctx.send(embed=discord.Embed(description=f"{BAN_NAMES[ban].capitalize()} <@{user_id}>. {utl_g.emoji('ban')}{extra}", color=0xff0000))
            else:
                if current != ban:
                    await ctx.send(embed=discord.Embed(description=f"<@{user_id}> is not {BAN_NAMES[ban]}" + (f" (but {BAN_NAMES[current]})" if current else "") + ". No action taken.", color=0x000000))
                    continue
                # the status before this ban comes back (e.g. a crown ban that was given before a scrobble ban)
                previous = status.split(";", 1)[1] if ";" in status else ""
                CrownFunctions.set_status(user_id, previous)
                extra = "\nIf this user previously had crowns, they would have to reclaim them again." if ban != "scrobble_banned" else f"\nThey can fetch their scrobbles again via `{ctx.bot.prfx}u`."
                if CrownFunctions.current_ban(previous):
                    extra += f"\nThey are still {BAN_NAMES[CrownFunctions.current_ban(previous)]} (from before)."
                await ctx.send(embed=discord.Embed(description=f"Lifted the {BAN_NAMES[ban].removesuffix(' banned')} ban of <@{user_id}>. {utl_g.emoji('thumbs_up')}{extra}", color=0x00A36C))

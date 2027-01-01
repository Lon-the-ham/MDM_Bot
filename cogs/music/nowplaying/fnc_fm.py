import asyncio
import discord
import re
import sqlite3

from cogs.music.core.utl_current_track import CurrentTrackUtils   as utl_ct
from cogs.music.core.utl_music         import MusicUtils          as utl_m
from cogs.music.core.utl_music         import LFM_UNREACHABLE, LastfmKeyError, LastfmUnavailable
from cogs.music.core.utl_scrobbles     import ScrobbleUtils       as utl_sc
from cogs.music.stats.utl_crowns       import CrownUtils          as utl_cr
from cogs.utils.utl_discord            import DiscordUtils        as utl_d
from cogs.utils.utl_general            import GeneralUtils        as utl_g
from cogs.utils.utl_simple             import SimpleUtils         as utl_s
from cogs.utils.utl_simple             import is_emoji
from cogs.utils.utl_trans              import TransformationUtils as utl_t



LFM_NAME_PATTERN = re.compile(r"[A-Za-z][A-Za-z0-9_\-]{1,14}")
SERVICE_STYLES = {
    "spotify":    ("Spoofy",           0x1F8B4C, "https://i.imgur.com/NHQO2SW.png"),
    "musicbee":   ("Music Bee",        0x000000, "https://i.imgur.com/7YXIimO.png"),
    "applemusic": ("Apple Music",      0xFE647B, "https://i.imgur.com/4Ims0Ed.png"),
    "lastfm":     ("LastFM",           0xFFFFFF, "https://i.imgur.com/tpowQld.jpeg"),
}
ORPHANS_PAGE_LENGTH = 15 # (lines per page of the scrobbles without account)



class FmFunctions():

    #########################################################################################################
    ##                                         server playing                                              ##
    #########################################################################################################


    def is_excluded(server, member) -> bool:
        """members in access wall, timeout or inactivity (not mods who have these roles together with all the others)"""
        for feature, role_key in [("inactivity filter", "inactivity role"), ("timeout system", "timeout role")]:
            if utl_g.functionality_enabled(server.id, feature) and utl_d.has_only_role(member, utl_d.get_special_role(server, role_key)):
                return True
        # (behind the access wall members can have roles from the access wall role channel, but not the verified role)
        return (utl_g.functionality_enabled(server.id, "access wall") and utl_d.get_special_role(server, "access wall role") in member.roles
                and utl_d.get_special_role(server, "verified role") not in member.roles)



    async def server_playing(ctx, args: list[str]) -> None:
        server = ctx.guild
        words  = [a.lower() for a in args]
        compact = [utl_s.alphanum(a) for a in args]
        include_all = any(w in ["all"] for w in compact)
        include_inactive = include_all or any(w in ["inc", "include", "inactive", "active"] for w in compact)
        lfm_substitute = include_all or any(w in ["+fm", "+lfm", "lfm+", "fm+"] for w in words) or any(w in ["add", "plus", "additional"] for w in compact)
        # compared with the words as written: alphanumerically '+fm' would be 'fm' as well
        lfm_only = any(w in ["fm", "lfm", "lastfm", "fmonly", "onlyfm", "lfmonly", "lastfmonly", "onlylfm", "onlylastfm"] for w in words)
        if lfm_only:
            lfm_substitute = False

        listeners = {"spotify": [], "musicbee": [], "applemusic": [], "lastfm": []}
        with_presence = set()
        lfm_note = "" # (last.fm not reachable: its users are left out, which is said)
        members = [m for m in server.members if not m.bot and (include_inactive or not FmFunctions.is_excluded(server, m))]

        if not lfm_only:
            for member in members:
                for name, reader in [("spotify", utl_ct.spotify_track), ("musicbee", utl_ct.musicbee_track), ("applemusic", utl_ct.applemusic_track)]:
                    data = reader(member)
                    if data is not None and data["service"] != "unspecified":
                        listeners[name].append((member, data))
                        with_presence.add(member.id)

        if lfm_substitute or lfm_only:
            async with ctx.typing():
                for user_id, (lfm_name, status) in utl_m.lfm_accounts().items():
                    member = server.get_member(user_id)
                    if member is None or member not in members or user_id in with_presence or status.startswith("scrobble_banned"):
                        continue
                    try:
                        rjson = await utl_m.lfm_get(ctx, {'method': 'user.getRecentTracks', 'user': lfm_name, 'limit': "1"}, cooldown=False)
                        tjson = utl_m.latest_track(rjson)
                        if str(tjson.get('@attr', {}).get('nowplaying', "")) != "true":
                            continue
                        listeners["lastfm"].append((member, utl_ct.track("lastfm", tjson['artist']['#text'], tjson['album']['#text'], tjson['name'], url=tjson['url'])))
                    except (LastfmKeyError, LastfmUnavailable) as e:
                        utl_s.debug(f"Stopped fetching now playing from last.fm: {e}") # (the same for every other user, each would wait for the timeout)
                        lfm_note = f"{LFM_UNREACHABLE}, so last.fm users without Discord status couldn't be checked."
                        break
                    except Exception as e:
                        utl_s.debug(f"Error while fetching now playing of {lfm_name}: {e}")

        if not any(listeners.values()):
            text = f"No one is listening to music right now.. {utl_g.emoji('pensive')}"
            if not (lfm_substitute or lfm_only):
                text += "\n(or they just too shy to show this on discord)"
            await utl_d.safe_reply(ctx, text + (f"\n\n{lfm_note}" if lfm_note else ""))
            return

        for service, entries in listeners.items():
            if not entries:
                continue
            label, colour, icon = SERVICE_STYLES[service]
            entries.sort(key=lambda x: x[0].display_name.lower())
            description, unmentioned = "", 0
            for member, data in entries:
                if data["song"] or data["artist"]:
                    song = f"[{utl_t.escape_link_text(data['song'])}]({data['url']})" if data["url"] else utl_t.clean_text_escape_markdown(data["song"])
                    line = f"{member.mention}: {song} by **{utl_t.clean_text_escape_markdown(data['artist'])}**\n"
                else:
                    line = f"{member.mention}: _error_\n"
                if len(description) + len(line) < 4000:
                    description += line
                else:
                    unmentioned += 1
            embed = discord.Embed(description=description.strip(), color=colour)
            if len(entries) == 1:
                embed.set_author(name=f"Lonesome {label} listener..", icon_url=icon)
            else:
                embed.set_author(name=f"Server {label} listeners", icon_url=icon)
                embed.set_footer(text=f"{len(entries)} listeners" + (f", {unmentioned} unmentioned ones" if unmentioned else ""))
            await ctx.send(embed=embed)
        if lfm_note:
            await ctx.send(lfm_note)



    async def activities(ctx, args: list[str]) -> None:
        """debug: activities of a member as discord sends them"""
        member, colour, _ = utl_d.fetch_member_and_colour(ctx, args)
        lines = []
        for i, activity in enumerate(getattr(member, "activities", []) or [], start=1):
            line = f"`{i}.` **{utl_t.clean_text(getattr(activity, 'name', '?'))}**"
            for attribute in ["type", "details", "state"]:
                value = getattr(activity, attribute, None)
                if value is not None:
                    line += f"\n[{attribute}: {utl_t.clean_text(str(value))}]"
            lines.append(line)
        embed = discord.Embed(description=('\n\n'.join(lines) or "None")[:4096], color=colour)
        embed.set_author(name=f"{member.display_name}'s activities", icon_url=member.display_avatar.url)
        await ctx.send(embed=embed)



    #########################################################################################################
    ##                                       last.fm account                                               ##
    #########################################################################################################


    async def set_fm(ctx, args: list[str]) -> None:
        if len(args) == 0:
            await ctx.send("Command needs your last.fm username as argument!")
            return

        name = utl_t.clean_text('_'.join(args)).replace("\\", "").strip("<>").strip()
        if name.startswith("https://www.last.fm/user/"):
            name = name.removeprefix("https://www.last.fm/user/").strip("/")
        if not LFM_NAME_PATTERN.fullmatch(name):
            await ctx.send("Error: Invalid name. Needs to start with a letter, be between 2 and 15 characters long and can only contain letters, numbers, `-` and `_`.")
            return

        # last.fm names ignore case, the scrobbles in the database don't: their spelling is taken (otherwise e.g. orphaned scrobbles would be imported a second time)
        name = await asyncio.to_thread(utl_sc.saved_lfm_name, name) or name

        user = ctx.author
        conU = sqlite3.connect('databases/userdata.db')
        curU = conU.cursor()
        taken = curU.execute("SELECT user_id FROM lastfm WHERE LOWER(lfm_name) = ? AND user_id != ?", (name.lower(), user.id)).fetchone()
        if taken is not None:
            text = f"Error: This name is taken by <@{utl_s.force_integer(taken[0])}>. If this is your account ask mods to `{ctx.bot.prfx}removefm` that lastfm account from the database first."
            await ctx.send(embed=discord.Embed(description=text, color=0xFF0000), allowed_mentions=discord.AllowedMentions.none())
            return

        current = curU.execute("SELECT lfm_name FROM lastfm WHERE user_id = ?", (user.id,)).fetchone()
        if current is None:
            curU.execute("INSERT INTO lastfm VALUES (?, ?, ?, ?)", (user.id, str(user.name), name, ""))
            text = f"Added your LastFM account: `{name}`!\n\nIf you want your scrobbles to be imported into the bot use `{ctx.bot.prfx}u`. This is a one-time thing and the bot will automatically update your scrobbles after that."
        elif str(current[0]).lower() == name.lower():
            await ctx.send("That's already your lastfm account.")
            return
        else:
            if not await utl_d.confirmation_check(ctx, f"You are about to change your lastfm account from `{current[0]}` to `{name}`. Respond with `yes` or click ✅ to continue."):
                return
            curU.execute("UPDATE lastfm SET lfm_name = ?, username = ? WHERE user_id = ?", (name, str(user.name), user.id))
            text = f"Changed your LastFM account to `{name}`."
        conU.commit()
        await ctx.send(text)

        # the scrobbles of the previous account can move to the new name (a renamed last.fm account: nothing to import again), with its crowns;
        # otherwise they are kept (e.g. for switching back) and the bot-wide data is noted in the main server's botspam channel
        # its crowns are kept on purpose then (unlike removefm and scrobble bans)
        if current is not None:
            old_name = str(current[0])
            count, _ = await asyncio.to_thread(utl_sc.scrobble_stats, old_name)
            if count > 0 and await FmFunctions.move_old_scrobbles(ctx, old_name, name, count):
                return
            if count > 0:
                notice  = f"<@{user.id}> (`{utl_t.clean_text(user.name)}`) changed their last.fm account from `{old_name}` to `{name}`.\n"
                notice += f"The {count:,} scrobbles of `{old_name}` are kept in the database, but now belong to no user (orphaned scrobble data set). They are used again if someone sets `{old_name}` as their account. "
                notice += f"Mods can remove them with `{ctx.bot.prfx}removefm {old_name}`."
                await utl_d.notification_send(ctx.bot, ctx.bot.main_guild_id, "Orphaned scrobble data", notice)



    async def move_old_scrobbles(ctx, old_name: str, new_name: str, count: int) -> bool:
        """asks whether the count scrobbles of old_name should move to new_name (only if new_name has none in the database yet), moves them and the crowns,
        True if they were moved"""
        new_count, _ = await asyncio.to_thread(utl_sc.scrobble_stats, new_name)
        if new_count > 0: # (e.g. switching back to an earlier account: its scrobbles are still there)
            return False
        question = (f"Do you want to move the {count:,} scrobbles of `{old_name}` to `{new_name}`? Do this if you renamed your last.fm account, then they don't need to be imported again. "
                    f"Respond with `yes` or click ✅ to move them, `no` or ❌ to keep them under `{old_name}`.")
        # (no command moves them later: switching back to the old name and to the new one again asks again)
        retry = f"To move them later, use `{ctx.bot.prfx}setfm {old_name}` and then `{ctx.bot.prfx}setfm {new_name}` again."
        if not await utl_d.confirmation_check(ctx, question, f"The scrobbles stay under `{old_name}`. Use `{ctx.bot.prfx}u` to import the scrobbles of `{new_name}`. {retry}"):
            return False
        if not await utl_sc.acquire_pipe(ctx, f"setfm of {ctx.author.name}", "moving the scrobbles"):
            await ctx.send(retry)
            return False
        try:
            async with ctx.typing():
                moved  = await asyncio.to_thread(utl_sc.move_scrobbles, old_name, new_name)
                crowns = await asyncio.to_thread(utl_cr.move_crowns, old_name, new_name)
        except Exception as e:
            utl_s.debug(f"Error while moving the scrobbles of {old_name} to {new_name}: {e}")
            await ctx.send(f"Error while moving the scrobbles: {e}\n{retry}")
            return False
        finally:
            utl_sc.unblock_update()
        await ctx.send(f"Moved {moved:,} scrobbles" + (f" and {crowns:,} crowns" if crowns else "") + f" from `{old_name}` to `{new_name}`.")
        return True



    async def remove_fm(ctx, text: str) -> None:
        """removes a last.fm account and all its scrobbles (by last.fm name, user mention or ID),
        or scrobbles that belong to no account (orphaned scrobble data, by last.fm name)"""
        text = text.strip()
        if len(text) < 2:
            await ctx.send("Argument is too short! Needs to be discord user ID/mention or last.fm name!")
            return

        account = utl_m.find_lfm_account(text)
        if account is None:
            orphan = await asyncio.to_thread(utl_sc.saved_lfm_name, text)
            if orphan is None:
                await ctx.send("Could not find such a last.fm name, or a last.fm account of this user ID/mention.. :(")
                return
            account = (None, orphan, "")

        user_id, lfm_name, _ = account
        count, _ = await asyncio.to_thread(utl_sc.scrobble_stats, lfm_name)
        if user_id is None:
            question = f"`{lfm_name}` is no one's lastfm account, but has {count:,} scrobbles in the database (orphaned scrobble data). Are you sure you want to delete them and their crowns? Respond with `yes` or click ✅ to continue."
        else:
            question = f"Are you sure you want to remove the lastfm account `{lfm_name}` of <@{user_id}> and delete all its {count:,} scrobbles and crowns? Respond with `yes` or click ✅ to continue."
        if not await utl_d.confirmation_check(ctx, question):
            return
        # blocked only now: an update could have started while waiting for the confirmation
        if not await utl_sc.acquire_pipe(ctx, f"mod action by {ctx.author.name}", "removing the account"):
            return
        try:
            async with ctx.typing():
                await asyncio.to_thread(utl_sc.delete_scrobbles, lfm_name, -1)
                if user_id is not None:
                    conU = sqlite3.connect('databases/userdata.db')
                    conU.cursor().execute("DELETE FROM lastfm WHERE user_id = ? AND lfm_name = ?", (user_id, lfm_name))
                    conU.commit()
                # the crowns would belong to an account without scrobbles (as with a scrobble ban)
                crowns = await asyncio.to_thread(utl_cr.remove_crowns_of, lfm_name)
        finally:
            utl_sc.unblock_update()
        removed = f"Removed lastfm account `{lfm_name}` and its scrobble data" if user_id is not None else f"Removed the orphaned scrobble data of `{lfm_name}`"
        await utl_d.safe_reply(ctx, removed + (f" and {crowns} crowns." if crowns else "."))



    def orphaned_scrobbles() -> list[tuple[str, int, int]]:
        """(last.fm name, number of scrobbles, time of the newest) of the scrobbles that belong to no account, most scrobbles first
        (no account: no saved last.fm name like it, ignoring case, as removefm looks them up)"""
        conU     = sqlite3.connect('databases/userdata.db')
        accounts = {str(name).lower() for (name,) in conU.execute("SELECT lfm_name FROM lastfm").fetchall() if name}
        conU.close()
        orphans  = [(name, *utl_sc.scrobble_stats(name)) for name in utl_sc.all_lfm_names() if name.lower() not in accounts]
        return sorted(orphans, key=lambda orphan: -orphan[1])



    async def list_orphaned_scrobbles(ctx) -> None:
        """the scrobbles without account (e.g. of previous accounts after a change with setfm), which removefm can remove"""
        async with ctx.typing():
            orphans = await asyncio.to_thread(FmFunctions.orphaned_scrobbles)
        lines  = [f"`{name}` - **{count:,}** scrobble{'' if count == 1 else 's'}" + (f", newest <t:{latest}:D>" if latest else "") for name, count, latest in orphans] or ["All scrobbles belong to an account."]
        footer = f"{len(orphans)} names, {sum(count for _, count, _ in orphans):,} scrobbles. Remove with {ctx.bot.prfx}removefm <name>" if orphans else ""
        await utl_d.embed_pages(ctx, "Scrobbles without account", utl_d.line_pages(lines, ORPHANS_PAGE_LENGTH), SERVICE_STYLES["lastfm"][1], footer, True)



    #########################################################################################################
    ##                                         np reactions                                                ##
    #########################################################################################################


    def find_emoji(bot, text: str, main_server_id: int):
        """emoji string from emoji, custom emoji ID or :name: (main server emojis preferred), None if not found"""
        if is_emoji(text):
            return text
        custom = sorted(bot.emojis, key=lambda e: e.guild_id != main_server_id)
        name = text.strip(":")
        for emoji in custom:
            if text in [str(emoji), str(emoji.id)]:
                return str(emoji)
        for emoji in custom:
            if emoji.name == name:
                return str(emoji)
        return None



    async def set_reacts(ctx, text: str) -> None:
        prefix = ctx.bot.prfx
        if text.strip() == "":
            await ctx.send(f"With this command you can add up to 5 reaction emojis to your `{prefix}np`, `{prefix}npx`, `{prefix}fm`, `{prefix}spotify`, `{prefix}musicbee`, `{prefix}applemusic`. \nUse `{prefix}help reacts` for more info.")
            return

        user = ctx.author
        conU = sqlite3.connect('databases/userdata.db')
        curU = conU.cursor()
        if text.strip().lower() in ["clear", "remove", "delete"]:
            curU.execute("DELETE FROM np_reactions WHERE user_id = ?", (user.id,))
            conU.commit()
            await ctx.send("Cleared your np reacts!")
            return

        parts = text.replace("><", "> <").replace(":<", ": <").replace(">:", "> :").split()
        valid, invalid = [], []
        for part in parts:
            emoji = FmFunctions.find_emoji(ctx.bot, part, ctx.bot.main_guild_id)
            if emoji is None:
                invalid.append(part)
            elif emoji not in valid:
                valid.append(emoji)

        if len(valid) == 0:
            await ctx.send(f"None of the given emojis are valid. {utl_g.emoji('disappointed')}\nAre you sure I am on the server these emojis are on?\n(Also make sure that there are spaces between the emoji.)")
            return

        reacts = (valid[:5] + ["", "", "", "", ""])[:5]
        curU.execute("DELETE FROM np_reactions WHERE user_id = ?", (user.id,))
        curU.execute("INSERT INTO np_reactions VALUES (?, ?, ?, ?, ?, ?, ?, ?)", (user.id, str(user.name), *reacts, ""))
        conU.commit()

        text = "Successfully set your reacts to:\n" + ' '.join(valid[:5])
        if len(valid) > 5:
            text += "\n\nOnly up to 5 reacts allowed, so could not add:\n" + ' '.join(valid[5:])
        if invalid:
            text += "\n\nDid not understand the following emojis:\n" + ' '.join(invalid) + "\n(Make sure that there are spaces between the emoji.)"
        await ctx.send(embed=discord.Embed(description=text[:4096], color=user.colour.value if isinstance(user, discord.Member) else 0))

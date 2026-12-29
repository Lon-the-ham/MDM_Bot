import asyncio
import re
import discord

from cogs.music.core.utl_music        import MusicUtils          as utl_m, LFM_UNREACHABLE, LastfmAccountError, LastfmKeyError, LastfmUnavailable
from cogs.music.core.utl_scrobbles    import ScrobbleUtils       as utl_sc
from cogs.music.external.utl_metallum import MetallumUtils       as utl_ma
from cogs.music.stats.utl_crowns      import CrownUtils          as utl_cr
from cogs.utils.utl_discord           import DiscordUtils        as utl_d
from cogs.utils.utl_general           import GeneralUtils        as utl_g
from cogs.utils.utl_simple            import SimpleUtils         as utl_s
from cogs.utils.utl_time              import TimeUtils           as utl_tm
from cogs.utils.utl_time              import DAY, TIMEFRAMES
from cogs.utils.utl_trans             import TransformationUtils as utl_t

FORCE_DEFAULT_SEC = 14*DAY
DONE_COLOUR       = 0x00A36C
PROGRESS_COLOUR   = 0x000000
EDIT_INTERVAL_SEC = 2



class ScrobbleUpdateFunctions():

    def own_lfm_name(ctx):
        """(lfm_name, error text)"""
        account = utl_m.lfm_account(ctx.author.id)
        error   = utl_m.account_error(ctx, account)
        return (None, error) if error else (account[0], "")



    def parse_force(args: list[str]):
        """(force_after or None, readable time text, error text) from arguments like `--force 2 weeks` (2 weeks without time) or `--force all`"""
        if not args or args[0].lower() not in ["--force", "-force", "force", "-f"]:
            return None, "", ""
        rest = ' '.join(args[1:]).strip().lower()
        if rest in ["everything", "scratch"] or (rest in TIMEFRAMES and TIMEFRAMES[rest] is None):
            return -1, "everything", ""
        now = utl_s.utcnow()
        if not rest:
            return now - FORCE_DEFAULT_SEC, "2 weeks", ""
        if rest in TIMEFRAMES: # the timeframe words of the other scrobble commands (week, month, ...)
            return now - TIMEFRAMES[rest], utl_tm.seconds_to_readable_time(TIMEFRAMES[rest]), ""
        seconds, timetext, unread = utl_tm.timeparse(rest, now)
        if seconds is None or seconds <= 0 or unread.strip():
            return None, "", f"Could not read the time `{utl_t.clean_text(rest)[:50]}`. Use e.g. `--force 2 weeks`, or `--force all` to reload everything."
        if seconds >= now:
            return -1, "everything", ""
        return now - int(seconds), timetext, ""



    #########################################################################################################
    ##                                            commands                                                 ##
    #########################################################################################################


    async def scrobble_update(ctx, args: list[str]) -> None:
        lfm_name, error = ScrobbleUpdateFunctions.own_lfm_name(ctx)
        if lfm_name is None:
            await utl_d.safe_reply(ctx, error)
            return
        previous_count, _ = await asyncio.to_thread(utl_sc.scrobble_stats, lfm_name)
        force_after, timetext, error = ScrobbleUpdateFunctions.parse_force(args)
        if error:
            await utl_d.safe_reply(ctx, error)
            return
        from_scratch = previous_count == 0 or force_after == -1
        if not await utl_sc.acquire_pipe(ctx, ctx.author.name, "scrobble update", 60 if from_scratch else 2):
            return

        try:
            loading = utl_g.emoji("load")
            if force_after == -1:
                description = f"Forcing update from scratch...\nFetching scrobble information {loading}\n\n"
            elif force_after is not None:
                description = f"Forcing update from <t:{force_after}:f> ({timetext} ago)...\nFetching scrobble information {loading}\n\n"
            else:
                description = f"Fetching scrobble information {loading}\n\n"
            message = await utl_d.safe_reply(ctx, embed=discord.Embed(description=description + utl_sc.loadingbar(0), color=PROGRESS_COLOUR))

            state = {"percent": 0, "edited": utl_s.utcnow()}
            async def progress(percent: int):
                now = utl_s.utcnow()
                if percent > state["percent"] and now - state["edited"] >= EDIT_INTERVAL_SEC:
                    state["percent"], state["edited"] = percent, now
                    try:
                        await message.edit(embed=discord.Embed(description=description + utl_sc.loadingbar(percent), color=PROGRESS_COLOUR))
                    except Exception as e:
                        utl_s.debug(f"Error while editing scrobble update progress: {e}")

            try:
                async with ctx.typing():
                    count = await utl_sc.update_user(ctx.bot, ctx, lfm_name, force_after, progress)
            except Exception as e:
                rate_limit = re.fullmatch(r"rate limit \((\d+)\)", str(e))
                if rate_limit:
                    text = utl_d.cooldown_text(int(rate_limit.group(1)), "last.fm")
                elif isinstance(e, (LastfmKeyError, LastfmUnavailable)):
                    utl_s.log(f"Error during scrobble update of {lfm_name}: {e}")
                    text = f"{LFM_UNREACHABLE}, so your scrobbles can't be updated. Please try again later."
                elif isinstance(e, LastfmAccountError):
                    utl_s.log(f"Error during scrobble update of {lfm_name}: {e}")
                    text = str(e) # already written for users
                else:
                    utl_s.log(f"Error during scrobble update of {lfm_name}: {e}")
                    text = f"Error: {e}"
                if force_after is not None:
                    text += "\n\nYour saved scrobbles were not changed."
                await message.edit(embed=discord.Embed(description=text[:4096], color=0xD30000))
                return

            if count == 0:
                text = f"The database is up to date. {utl_g.emoji('powerful')}\n(No new scrobbles to add to database.)"
            else:
                text = f"Done! Updated {count} {'entry' if count == 1 else 'entries'}. {utl_g.emoji('yay')}"
            await message.edit(embed=discord.Embed(description=f"{text}\n\n{utl_sc.loadingbar(100)}", color=DONE_COLOUR))
        finally:
            utl_sc.unblock_update()



    async def scrobble_debug(ctx) -> None:
        """recalculates the name keys of the user's scrobbles and removes duplicates"""
        lfm_name, error = ScrobbleUpdateFunctions.own_lfm_name(ctx)
        if lfm_name is None:
            await utl_d.safe_reply(ctx, error)
            return
        if not await utl_sc.acquire_pipe(ctx, ctx.author.name, "resyncing scrobble data", 15):
            return

        try:
            await ctx.send(f"This will take a moment... {utl_g.emoji('load')}")
            async with ctx.typing():
                checked, changed = await asyncio.to_thread(utl_sc.rekey_scrobbles, lfm_name)
                before, after, _ = await asyncio.to_thread(utl_sc.remove_duplicates, lfm_name, 0)
            text = f"Done! Checked {checked} scrobbles: {changed} had outdated name keys"
            text += f", {before - after} duplicates were removed." if before != after else " and no duplicates were found."
            await utl_d.safe_reply(ctx, text)
        except Exception as e:
            utl_s.log(f"Error during scrobble debug of {lfm_name}: {e}")
            await ctx.send(f"Error: {e}")
        finally:
            utl_sc.unblock_update()



    async def reload_scrobble_databases(ctx, args: list[str]) -> None:
        """recalculates the name keys of all scrobbles, with arg `full` also removes duplicates of all users"""
        full = len(args) > 0 and args[0].lower() == "full"
        if not await utl_sc.acquire_pipe(ctx, f"mod action by {ctx.author.name}", "reloading scrobble databases", 120 if full else 90):
            return

        try:
            await ctx.send(f"Warning: This might take a while! {utl_g.emoji('load')}")
            async with ctx.typing():
                removed = 0
                if full:
                    for lfm_name in await asyncio.to_thread(utl_sc.all_lfm_names):
                        before, after, _ = await asyncio.to_thread(utl_sc.remove_duplicates, lfm_name, 0)
                        if before != after:
                            utl_s.log(f"removed {before - after} duplicate scrobbles of {lfm_name}")
                        removed += before - after
                # tables that store only keys first (aliases, metallum.db): the rekeys below look up the aliases
                key_only_changed = await asyncio.to_thread(utl_sc.retranslate_alias_tables)
                key_only_changed += await asyncio.to_thread(utl_ma.retranslate_keys)
                checked, changed = await asyncio.to_thread(utl_sc.rekey_scrobbles, None)
                other_changed    = await asyncio.to_thread(utl_sc.rekey_artist_tables, None)
                crowns_changed   = await asyncio.to_thread(utl_cr.clean_up_crowns)
            text = f"Done! Checked {checked} scrobbles, {changed} had outdated name keys."
            if key_only_changed:
                text += f"\nUpdated {key_only_changed} name aliases and Metallum entries to the current letter rules."
            if other_changed:
                text += f"\nUpdated {other_changed} entries of artist info, custom images and NSFW marks."
            if crowns_changed:
                text += f"\nCleaned up {crowns_changed} crown entries (outdated artist names or duplicates)."
            if full:
                text += f"\nRemoved {removed} duplicate scrobbles."
            await ctx.send(text)
        except Exception as e:
            utl_s.log(f"Error while reloading scrobble databases: {e}")
            await ctx.send(f"Error: {e}")
        finally:
            utl_sc.unblock_update()

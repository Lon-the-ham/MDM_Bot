import asyncio
import discord
import sqlite3
import time

from cogs.music.charts.utl_charts  import ChartUtils          as utl_ch
from cogs.music.core.utl_music     import MusicUtils          as utl_m
from cogs.music.core.utl_music     import TAG_SEPARATOR
from cogs.music.core.utl_scrobbles import ScrobbleUtils       as utl_sc
from cogs.music.core.utl_scrobbles import MIN_VALID_TIME
from cogs.music.core.utl_suggest   import SuggestionKeys
from cogs.music.core.utl_suggest   import SuggestUtils        as utl_su
from cogs.music.core.utl_targets   import TargetUtils         as utl_tg
from cogs.music.stats.utl_crowns   import CROWN_MIN_PLAYS
from cogs.utils.utl_general        import GeneralUtils        as utl_g
from cogs.utils.utl_simple         import SimpleUtils         as utl_s
from cogs.utils.utl_time           import TIMEFRAMES
from cogs.utils.utl_trans          import TransformationUtils as utl_t

# WHO KNOWS (ranking of users by plays of an artist/album/track) AND CROWNS
# crowns (per server, databases/<server id>/community.db) are only claimed via artist who knows on a server

WK_COLOUR            = 0x800000
WK_LIST_LENGTH       = 15
FIRST_LIST_LENGTH    = 3
SUGGEST_WAIT_SEC     = 3    # the "no one listened" answer waits this long for the suggestion to send both at once (with millions of scrobbles about 1s, the first one after a restart longer: SuggestionKeys)
SUGGEST_MAX_SEC      = 10   # a suggestion that took longer is dropped (it would come too late to be helpful)
IMAGE_WAIT_SEC       = 5    # who knows waits this long for an artist image from spotify
SUGGEST_TIMEOUT_SEC  = 60  # the ✅ of a suggestion can be clicked this long
SUGGEST_EMOJI        = "✅"



class WhoKnowsFunctions():

    #########################################################################################################
    ##                                        participants / plays                                         ##
    #########################################################################################################


    def participants(server, scope: str) -> dict:
        """lfm_name -> {member (None if not on server), status, private, inactive}
        server scope: members of the server without wk/scrobble bans and inactivity role
        global scope: everyone without scrobble ban, wk banned and users not on this server are shown as private"""
        result = {}
        if scope == "server":
            accounts = utl_m.lfm_accounts()
            for lfm_name, member in utl_m.server_lfm_members(server, ["wk_banned"]).items():
                status = accounts.get(member.id, ("", ""))[1]
                result[lfm_name] = {"member": member, "status": status, "private": False, "inactive": False}
            return result

        active = utl_m.server_lfm_members(server, ["wk_banned"]) if server is not None else {}
        for user_id, (lfm_name, status) in utl_m.lfm_accounts().items():
            if status.startswith("scrobble_banned") or lfm_name in result:
                continue
            member = server.get_member(user_id) if server is not None else None
            private  = member is None or status.startswith("wk_banned")
            inactive = member is not None and not private and lfm_name not in active
            result[lfm_name] = {"member": member, "status": status, "private": private, "inactive": inactive}
        return result



    def plays_per_user(target: dict, lfm_names: list[str], since=None, until=None) -> dict:
        """lfm_name -> (plays, last time, first valid time or None), of the scrobbles after since up to until (None: no limit)"""
        cond, params = utl_m.condition(target)
        times, time_params = utl_sc.time_condition(since, until)
        cond, params = cond + times, params + time_params
        conFm = utl_m.fm_connection()
        curFm = conFm.cursor()
        result = {}
        for placeholders, chunk in utl_m.name_chunks(lfm_names):
            rows = curFm.execute(f"SELECT lfm_name, COUNT(*), MAX(utc_time), MIN(CASE WHEN utc_time >= {MIN_VALID_TIME} THEN utc_time END) FROM scrobbles WHERE {cond} AND lfm_name IN ({placeholders}) GROUP BY lfm_name", params + chunk).fetchall()
            for name, count, last, first in rows:
                result[str(name)] = (utl_s.force_integer(count), utl_s.force_integer(last), utl_s.force_integer(first) if first is not None else None)
        return result



    #########################################################################################################
    ##                                   spelling suggestions (did you mean)                               ##
    #########################################################################################################


    async def offer_suggestion(ctx, suggested, wk_type: str, scope: str) -> None:
        """'Did you mean ...?' with a ✅: a click of the command author within SUGGEST_TIMEOUT_SEC runs the who knows again with that spelling,
        otherwise the ✅ is removed"""
        shown, argument = suggested
        message = await ctx.send(f"Did you mean **{utl_t.clean_text_escape_markdown(utl_m.addendum_filter(shown, wk_type).strip())}**?", allowed_mentions=discord.AllowedMentions.none())
        try:
            await message.add_reaction(SUGGEST_EMOJI)
        except Exception as e:
            utl_s.debug(f"Could not add suggestion reaction: {e}")
            return

        def check(payload):
            return payload.message_id == message.id and payload.user_id == ctx.author.id and str(payload.emoji) == SUGGEST_EMOJI
        try:
            await ctx.bot.wait_for("raw_reaction_add", timeout=SUGGEST_TIMEOUT_SEC, check=check)
        except asyncio.TimeoutError:
            try:
                await message.remove_reaction(SUGGEST_EMOJI, ctx.bot.user)
            except Exception as e:
                utl_s.debug(f"Could not remove suggestion reaction: {e}")
            return
        await WhoKnowsFunctions.whoknows(ctx, argument, wk_type, scope, suggest=False)



    #########################################################################################################
    ##                                            crowns                                                   ##
    #########################################################################################################


    def set_crown(server_id: int, artist_full: str, artist_key: str, lfm_name: str, discord_name: str, playcount: int) -> None:
        conC = sqlite3.connect(f'databases/{server_id}/community.db')
        curC = conC.cursor()
        curC.execute("DELETE FROM scrobble_crowns WHERE artist_key = ?", (artist_key,))
        curC.execute("INSERT INTO scrobble_crowns VALUES (?,?,?,?,?,?)", (artist_full, artist_key, lfm_name, discord_name, playcount, ""))
        conC.commit()



    def crown_update(server, target: dict, holder: str, member, playcount: int) -> str:
        """updates the crown of the artist, returns text for the embed"""
        previous = utl_m.crown_row(server.id, target["artist_key"])
        WhoKnowsFunctions.set_crown(server.id, target["artist"], target["artist_key"], holder, member.name, playcount)
        if previous is None or not previous[0]:
            return f"Crown claimed by {utl_t.clean_text_escape_markdown(member.name)} with {playcount} plays! {utl_g.emoji('thumbs_up')}"
        if previous[0].lower() == holder.lower():
            if playcount > previous[2]:
                return f"(Updated crown playcount from {previous[2]} to {playcount}. {utl_g.emoji('stonks')})"
            return ""
        return f"{utl_t.clean_text_escape_markdown(member.name)} yoinked crown (with {playcount} plays) from {utl_t.clean_text_escape_markdown(previous[1])} ({previous[2]} plays)! {utl_g.emoji('unleashed')}"



    #########################################################################################################
    ##                                            commands                                                 ##
    #########################################################################################################


    async def target_plays(ctx, argument: str, wk_type: str, scope: str, since=None, until=None):
        """(participants, target, plays per participant) for who knows and first scrobblers, target None if not found (message already sent)
        album/track without artist: the artist with the most plays among the participants, with '--all' all matching artists combined
        since, until: only the plays after since up to until (None: no limit; the artist of an album/track without artist is still the one with the most plays of all time)"""
        argument, combine = utl_m.split_all_flag(argument)
        people = WhoKnowsFunctions.participants(ctx.guild, scope)
        target = await utl_tg.find_target(ctx, argument, wk_type, None if combine else [list(people)])
        if target is None:
            return people, None, {}
        plays = await asyncio.to_thread(WhoKnowsFunctions.plays_per_user, target, list(people), since, until)
        return people, target, plays



    def time_option(argument: str, wk_type: str) -> tuple:
        """(timeframe: seconds, ('year', 2023) or None for all time, argument without it) of a who knows argument
        a timeframe or year counts as first or last word (or anywhere with two hyphens), not if the words form something scrobbled (see utl_sc.split_artist_options)
        raises ValueError for a year without scrobbles given with two hyphens ('--1999')"""
        given, combine = utl_m.split_all_flag(argument)
        words = given.split()
        if not any(w.lower().removeprefix("--") in TIMEFRAMES or utl_sc.calendar_year(w) is not None or (w.startswith("--") and utl_sc.year_error(w)) for w in words):
            return None, argument
        timelength, _, rest = utl_sc.split_artist_options(words, None, "c", wk_type, False, True)
        return timelength, ' '.join(rest) + (" --all" if combine else "")



    def crown_candidate(ranking: list, people: dict):
        """(lfm_name, plays) of the first one in the ranking with enough plays who isn't crown banned, else None"""
        for name, count, _ in ranking:
            if count < CROWN_MIN_PLAYS:
                return None
            if not people[name]["status"].startswith("crown_banned"):
                return name, count
        return None



    def ranking_lines(ranking: list, people: dict, own_lfm: str, crown_holder) -> list[str]:
        """the first WK_LIST_LENGTH places and the author's own"""
        crown_emoji = utl_g.emoji("crown")
        crown_shown = crown_emoji if utl_g.emoji_is_set("crown") else f"`{crown_emoji}`" # set emoji without backticks, fallback in code style like the numbers
        lines = []
        for i, (name, count, _) in enumerate(ranking, start=1):
            person = people[name]
            is_own = name == own_lfm
            if i > WK_LIST_LENGTH and not is_own:
                continue
            placing = crown_shown if crown_holder is not None and name == crown_holder[0] else f"`{i}.`"
            if person["private"]:
                shown = "*private user*"
            elif person["inactive"]:
                shown = f"{utl_t.clean_text_escape_markdown(person['member'].name)} ({utl_g.emoji('inactive')})"
            else:
                shown = f"[{utl_t.escape_link_text(person['member'].name)}](https://www.last.fm/user/{name})"
                if is_own:
                    shown = f"**{shown}**"
            lines.append(f"{placing} {shown} - **{count}** plays")
        return lines



    async def finish_suggestion(ctx, search, search_start: float, argument: str):
        """result of the running spelling search, None if it fails or takes longer than SUGGEST_MAX_SEC"""
        if not search.done():
            async with ctx.typing():
                await asyncio.wait({search}, timeout=max(SUGGEST_MAX_SEC - (time.monotonic() - search_start), 0))
        if not search.done():
            # (the thread can't be stopped: it finishes in the background, its result or error is dropped)
            search.add_done_callback(lambda task: task.cancelled() or task.exception())
            utl_s.debug(f"Dropped the spelling suggestion for '{argument}': search took longer than {SUGGEST_MAX_SEC}s")
            return None
        try:
            return search.result()
        except Exception as e:
            utl_s.debug(f"Error while searching a spelling suggestion: {e}")
            return None



    async def thumbnail(target: dict, listeners: int) -> str:
        """image of the target; for an artist without a saved one spotify is searched (at most IMAGE_WAIT_SEC, the result is saved), but not without listeners (e.g. misspelled names)"""
        if target["type"] == "artist" and not target["image"] and listeners > 0:
            try:
                target["image"] = await asyncio.wait_for(utl_ch.artist_image(target["artist"]), IMAGE_WAIT_SEC)
            except asyncio.TimeoutError:
                utl_s.debug(f"Spotify image search of {target['artist']} took longer than {IMAGE_WAIT_SEC}s")
        return utl_tg.thumbnail(target)



    async def whoknows(ctx, argument: str, wk_type: str, scope: str = "server", suggest: bool = True) -> None:
        """suggest: without listeners a possibly misspelled name gets a 'Did you mean' with the closest spelling the participants scrobbled"""
        search = None
        if suggest:
            SuggestionKeys.warm_up() # (usually done since start-up: the keys for a spelling suggestion)
        async with ctx.typing():
            try:
                timelength, argument = await asyncio.to_thread(WhoKnowsFunctions.time_option, argument, wk_type)
            except ValueError as e:
                await ctx.send(str(e))
                return
            bounds = ()
            if timelength is not None:
                bounds = utl_sc.top_bounds(timelength, utl_s.utcnow())[:2]
                suggest = False # (no listeners in a timeframe isn't a sign of a misspelled name)
            people, target, plays = await WhoKnowsFunctions.target_plays(ctx, argument, wk_type, scope, *bounds)
            if target is None:
                return

            # ranking [lfm_name, plays, last time], ties: who reached the count first
            ranking     = sorted([[name, count, last] for name, (count, last, _) in plays.items() if count > 0], key=lambda x: (-x[1], x[2]))
            listeners   = len(ranking)
            total_plays = sum(x[1] for x in ranking)
            own_lfm     = (utl_m.lfm_account(ctx.author.id) or (None, ""))[0]
            if own_lfm in people and own_lfm not in [x[0] for x in ranking] and not people[own_lfm]["private"]:
                ranking.append([own_lfm, 0, 0]) # always show the author

            kind     = target["type"]
            given, _ = utl_m.split_all_flag(argument)
            if listeners == 0 and suggest and given.strip():
                search = asyncio.create_task(asyncio.to_thread(utl_su.suggestion, given, wk_type, list(people)))
                search_start = time.monotonic()

            if listeners > 0:
                gives_crown  = scope == "server" and kind == "artist" and timelength is None # (crowns go by the plays of all time)
                crown_holder = WhoKnowsFunctions.crown_candidate(ranking, people) if gives_crown else None
                description  = '\n'.join(WhoKnowsFunctions.ranking_lines(ranking, people, own_lfm, crown_holder))
                if crown_holder is not None:
                    crown_text = await asyncio.to_thread(WhoKnowsFunctions.crown_update, ctx.guild, target, crown_holder[0], people[crown_holder[0]]["member"], crown_holder[1])
                    if crown_text:
                        description += f"\n{crown_text}"
            elif scope == "global":
                description = "Could not find any matches."
            else:
                description = f"No one here has listened to this {kind}{' in this timeframe' if timelength is not None else ''}."

            header = target["header"] + (" globally (within this bot)" if scope == "global" else f" in {ctx.guild.name}") + utl_sc.period_suffix(timelength)
            embed  = discord.Embed(title=header[:256], description=description[:4096], color=WK_COLOUR)
            stats  = f"{listeners} listener{'' if listeners == 1 else 's'} - {total_plays} plays" if listeners > 0 else ""
            if "without artist" in kind:
                artists = await asyncio.to_thread(utl_tg.matched_artists, target, [x[0] for x in ranking if x[1] > 0])
                footer  = utl_tg.matches_footer(kind, artists, stats)
            else:
                footer = TAG_SEPARATOR.join(utl_m.filter_genre_tags(target["tags"])) + (f"\n{kind} - {stats}" if stats else "")
                note   = utl_tg.match_note(target)
                if note:
                    footer += f"\n{note}"
            if footer.strip():
                embed.set_footer(text=footer.strip()[:2048])
            thumbnail = await WhoKnowsFunctions.thumbnail(target, listeners)
            if thumbnail:
                embed.set_thumbnail(url=thumbnail)
            if search is not None:
                await asyncio.wait({search}, timeout=SUGGEST_WAIT_SEC) # (a quick search: answer and suggestion at once, otherwise the answer first)
        await ctx.send(embed=embed)

        if search is not None:
            suggested = await WhoKnowsFunctions.finish_suggestion(ctx, search, search_start, given)
            if suggested:
                await WhoKnowsFunctions.offer_suggestion(ctx, suggested, wk_type, scope)



    async def first_scrobblers(ctx, argument: str, wk_type: str) -> None:
        async with ctx.typing():
            people, target, plays = await WhoKnowsFunctions.target_plays(ctx, argument, wk_type, "server")
            if target is None:
                return
            firsts  = sorted([(first, name) for name, (count, _, first) in plays.items() if count > 0 and first is not None])
            lines   = [f"{i}. [{utl_t.escape_link_text(people[name]['member'].name)}](https://www.last.fm/user/{name}) - <t:{first}:D>" for i, (first, name) in enumerate(firsts[:FIRST_LIST_LENGTH], start=1)]

            kind = target["type"]
            description = '\n'.join(lines) if lines else f"No one here has listened to this {kind}. {utl_g.emoji('disappointed')}"
            stats   = f"first scrobblers - {len(firsts)} listeners"
            artists = []
            if "without artist" in kind and lines:
                artists = await asyncio.to_thread(utl_tg.matched_artists, target, [name for _, name in firsts])

            header = f"{target['header']} : First {len(lines)} in {ctx.guild.name}"
            embed  = discord.Embed(title=header[:256], description=description[:4096], color=WK_COLOUR)
            note   = utl_tg.match_note(target)
            footer = utl_tg.matches_footer(kind, artists, stats, 2048 - len(note) - 1) or f"{kind} - {stats}"
            embed.set_footer(text=footer + (f"\n{note}" if note else ""))
            thumbnail = await WhoKnowsFunctions.thumbnail(target, len(firsts))
            if thumbnail:
                embed.set_thumbnail(url=thumbnail)
        await ctx.send(embed=embed)

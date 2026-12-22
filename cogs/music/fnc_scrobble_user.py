import asyncio
import datetime
import discord
import math
import random

from cogs.music.fnc_crowns         import CrownFunctions      as fnc_cr
from cogs.music.fnc_scrobble_info  import ScrobbleInfoFunctions as fnc_si
from cogs.music.fnc_whoknows       import WhoKnowsFunctions   as fnc_wk
from cogs.music.utl_genres         import GenreUtils          as utl_ge
from cogs.music.utl_music          import MusicUtils          as utl_m
from cogs.music.utl_scrobbles      import ScrobbleUtils       as utl_sc
from cogs.music.utl_scrobbles      import MIN_VALID_TIME
from cogs.utils.utl_discord        import DiscordUtils        as utl_d
from cogs.utils.utl_general        import GeneralUtils        as utl_g
from cogs.utils.utl_pages          import PageUtils           as utl_p
from cogs.utils.utl_simple         import SimpleUtils         as utl_s
from cogs.utils.utl_trans          import TransformationUtils as utl_t
from cogs.utils.utl_time           import DAY, TIMEFRAMES, TIMEFRAME_NAMES

# PERSONAL SCROBBLE STATISTICS: stats, overview, milestones, pace, streaks, taste comparison

TASTE_COLOUR        = 0xb06500
STREAK_MIN          = {"artist": 25, "album": 25, "track": 10}
STREAKS_PER_PAGE    = 5
OVERVIEW_DAYS       = 8
OVERVIEW_DAYS_MAX   = 100
OVERVIEW_DAYS_PER_PAGE = 4
OVERVIEW_ESTIMATE_SHARE = 0.1 # the listening time gets a '~' if more than 10% of the day's plays have no known track length
TASTE_MAX_ARTISTS   = 1000
TASTE_NAME_LENGTH   = 17
PACE_DEFAULT        = 28*DAY
TASTE_METHODS       = {"h": "harmonic mean", "g": "geometric mean", "a": "arithmetic mean", "q": "quadratic mean"}
TASTE_ARGS          = {"h": "h", "harmonic": "h", "harm": "h", "g": "g", "geometric": "g", "geom": "g", "a": "a", "arithmetic": "a", "arith": "a", "q": "q", "quadratic": "q", "quad": "q"}
TASTE_GENRES             = True  # genre page (🎼) next to the artist page (🎸) of the taste comparison
TASTE_GENRE_MIN_SHARE    = 0.005 # a shared genre needs at least 0.5% of both users' tagged plays
TASTE_GENRE_MIN_COVERAGE = 0.3   # below 30% tagged plays the overlap % isn't shown
# two separate scales: (minimum overlap in %, wording), first match from the top
# genres: wording in the genre page's description; genres are broad, so even different tastes share a good part of them
# listening time (`minutes` of the genre wheel and the listening clock, the overview's listening time)
UNKNOWN_LENGTH = 180 # seconds a scrobble counts with `minutes` if its track length isn't known (3 minutes)
MINUTE_WORDS   = ["minutes", "minute", "mins", "min", "duration", "length", "listeningtime"]
GENRE_COMPATIBILITY      = [(80, "practically twins"), (60, "very similar"), (40, "similar"), (25, "some common ground"), (10, "different"), (0, "worlds apart")]
# artists: footer of the artist page, for the play-weighted artist overlap, which stays far lower than the genre overlap
# (artists are much finer than genres: a few shared favourites already make a high overlap; not yet checked on real users)
ARTIST_COMPATIBILITY     = [(100, "perfect"), (75, "near perfect"), (60, "unreal"), (50, "extraordinary"), (40, "exceptional"), (30, "super high"), (25, "very high"), (20, "excellent"),
                            (15, "great"), (12, "super good"), (9, "very good"), (6, "good"), (3, "decent"), (1, "alright"), (0.3, "quite low"), (0, "low")]



def milestones(up_to: int) -> list[int]:
    """1, 10, 20, ..., 90, 100, 200, ..., then every 50k from 100k and every 100k from 1M"""
    result = [1]
    value  = 10
    while value <= up_to * 10 + 10:
        step = 10 ** (len(str(value)) - 1)
        if value >= 1000000:
            step = 100000
        elif value >= 100000:
            step = 50000
        result.append(value)
        value += step
    return result



class UserStatsFunctions():

    #########################################################################################################
    ##                                           utility                                                   ##
    #########################################################################################################


    async def no_scrobbles(ctx, member) -> None:
        await ctx.send(utl_m.no_scrobbles_text(ctx, member))



    def name(artist: str, other: str = "", kind: str = "artist") -> str:
        return utl_m.shown_name(other, kind) if other else utl_m.shown_name(artist)



    #########################################################################################################
    ##                                       stats and overview                                            ##
    #########################################################################################################


    def period_stats_fetch(lfm_name: str, period, now: int) -> dict:
        """the stats of a timeframe or calendar year ('year', 2023): total, artists, albums, tracks, first (first scrobble in it), new (artists first scrobbled in it),
        days (with scrobbles possible: from its start or the account's first scrobble up to its end or now), top (most played artist: name, plays), None as top if there are no plays"""
        since, until, _ = utl_sc.top_bounds(period, now)
        until = until if until is not None else now
        conFm = utl_m.fm_connection()
        curFm = conFm.cursor()
        total, artists, albums, tracks, first = curFm.execute("""SELECT COUNT(*), COUNT(DISTINCT artist_key), COUNT(DISTINCT CASE WHEN album_key != '' THEN artist_key || '|' || album_key END), COUNT(DISTINCT artist_key || '|' || track_key),
                                                                 MIN(utc_time) FROM scrobbles WHERE lfm_name = ? AND utc_time > ? AND utc_time <= ?""", (lfm_name, since, until)).fetchone()
        account_first = curFm.execute("SELECT MIN(utc_time) FROM scrobbles WHERE lfm_name = ? AND utc_time >= ?", (lfm_name, MIN_VALID_TIME)).fetchone()[0]
        new = curFm.execute("""SELECT COUNT(*) FROM (SELECT MIN(utc_time) AS first FROM scrobbles WHERE lfm_name = ? AND artist_key != '' AND utc_time >= ? GROUP BY artist_key)
                               WHERE first > ? AND first <= ?""", (lfm_name, MIN_VALID_TIME, since, until)).fetchone()[0]
        top = curFm.execute("SELECT artist_key, COUNT(*) FROM scrobbles WHERE lfm_name = ? AND artist_key != '' AND utc_time > ? AND utc_time <= ? GROUP BY artist_key ORDER BY COUNT(*) DESC LIMIT 1",
                            (lfm_name, since, until)).fetchone()
        top_name = utl_m.artist_spellings([top[0]], [lfm_name]).get(top[0], top[0]) if top else ""
        start = max(since + 1, utl_s.force_integer(account_first)) if account_first is not None else since + 1
        return {"total": utl_s.force_integer(total), "artists": utl_s.force_integer(artists), "albums": utl_s.force_integer(albums), "tracks": utl_s.force_integer(tracks),
                "first": utl_s.force_integer(first) if first is not None else None, "days": max((until - start + 1) / DAY, 1), "new": utl_s.force_integer(new),
                "top": (top_name, utl_s.force_integer(top[1])) if top else None}



    def period_stats_text(data: dict, period) -> str:
        """stats of a timeframe or year (see period_stats_fetch)"""
        within = utl_sc.timeframe_text(period)
        text  = f"**{data['total']:,}** scrobbles {within}\n"
        text += f"{data['artists']:,} artists - {data['albums']:,} albums - {data['tracks']:,} tracks\n"
        text += f"{data['new']:,} new artists (first scrobbled {within})\n\n"
        if data["first"] is not None:
            text += f"first scrobble {within}: <t:{data['first']}:D>\n"
        text += f"average: {data['total'] / data['days']:.2f} scrobbles per day\n"
        if data["top"] is not None:
            text += f"\ntop artist: **{UserStatsFunctions.name(data['top'][0])}** ({data['top'][1]:,} plays)"
        return text



    def stats_fetch(lfm_name: str, now: int) -> dict:
        conFm = utl_m.fm_connection()
        curFm = conFm.cursor()
        total, artists, albums, tracks, first = curFm.execute(f"""SELECT COUNT(*), COUNT(DISTINCT artist_key), COUNT(DISTINCT CASE WHEN album_key != '' THEN artist_key || '|' || album_key END), COUNT(DISTINCT artist_key || '|' || track_key),
                                                                 MIN(CASE WHEN utc_time >= {MIN_VALID_TIME} THEN utc_time END) FROM scrobbles WHERE lfm_name = ?""", (lfm_name,)).fetchone()
        week, month = curFm.execute("SELECT SUM(CASE WHEN utc_time > ? THEN 1 ELSE 0 END), SUM(CASE WHEN utc_time > ? THEN 1 ELSE 0 END) FROM scrobbles WHERE lfm_name = ?", (now - 7*DAY, now - 30*DAY, lfm_name)).fetchone()
        top = curFm.execute("SELECT artist_key, COUNT(*) FROM scrobbles WHERE lfm_name = ? AND artist_key != '' GROUP BY artist_key ORDER BY COUNT(*) DESC LIMIT 1", (lfm_name,)).fetchone()
        top_name = utl_m.artist_spellings([top[0]], [lfm_name]).get(top[0], top[0]) if top else ""
        return {"total": utl_s.force_integer(total), "artists": utl_s.force_integer(artists), "albums": utl_s.force_integer(albums), "tracks": utl_s.force_integer(tracks),
                "first": utl_s.force_integer(first) if first is not None else None, "week": utl_s.force_integer(week or 0), "month": utl_s.force_integer(month or 0),
                "top": (top_name, utl_s.force_integer(top[1])) if top else None}



    async def stats(ctx, args: list[str]) -> None:
        member, lfm_name, rest = await utl_m.user_and_lfm(ctx, args)
        if lfm_name is None:
            return
        now = utl_s.utcnow()
        period, rest = utl_sc.parse_timeframe(rest, None)
        if utl_sc.timeframe_error(rest):
            await ctx.send(utl_sc.timeframe_error(rest))
            return
        if period is not None:
            async with ctx.typing():
                data = await asyncio.to_thread(UserStatsFunctions.period_stats_fetch, lfm_name, period, now)
            if data["total"] == 0:
                await ctx.send(f"No scrobbles of {discord.utils.escape_markdown(member.display_name)} {utl_sc.timeframe_text(period)} {utl_g.emoji('disappointed')}")
                return
            embed = discord.Embed(description=UserStatsFunctions.period_stats_text(data, period), color=member.colour)
            embed.set_author(name=f"{member.display_name}'s scrobble stats{utl_sc.period_suffix(period)}", icon_url=member.display_avatar.url, url=f"https://www.last.fm/user/{lfm_name}")
            await ctx.send(embed=embed)
            return
        async with ctx.typing():
            data = await asyncio.to_thread(UserStatsFunctions.stats_fetch, lfm_name, now)
        if data["total"] == 0:
            await UserStatsFunctions.no_scrobbles(ctx, member)
            return

        text  = f"**{data['total']:,}** scrobbles\n"
        text += f"{data['artists']:,} artists - {data['albums']:,} albums - {data['tracks']:,} tracks\n\n"
        if data["first"] is not None:
            days = max((now - data["first"]) / DAY, 1)
            text += f"first scrobble: <t:{data['first']}:D>\n"
            text += f"average: {data['total'] / days:.2f} scrobbles per day\n"
        text += f"past 7 days: {data['week']:,} scrobbles\npast 30 days: {data['month']:,} scrobbles\n"
        if data["top"] is not None:
            text += f"\ntop artist: **{UserStatsFunctions.name(data['top'][0])}** ({data['top'][1]:,} plays)"
        if ctx.guild is not None:
            crowns = sum(1 for c in await asyncio.to_thread(fnc_cr.server_crowns, ctx.guild.id) if c[2].lower() == lfm_name.lower())
            text += f"\ncrowns on this server: {crowns} {utl_g.emoji('crown')}"

        embed = discord.Embed(description=text, color=member.colour)
        embed.set_author(name=f"{member.display_name}'s scrobble stats", icon_url=member.display_avatar.url, url=f"https://www.last.fm/user/{lfm_name}")
        await ctx.send(embed=embed)



    def overview_top(counts: dict):
        """(key, (plays, latest play time, names)) with the most plays, on ties the one played last, None if empty"""
        return max(counts.items(), key=lambda item: (item[1][0], item[1][1])) if counts else None



    def track_lengths(curFm, artist_keys: list[str]) -> tuple[dict, dict]:
        """track lengths in seconds from info_tracks: ({(artist_key, album_key, track_key): seconds}, {(artist_key, track_key): seconds} of any album)
        of each row the first length found of spotify, MusicBrainz, last.fm, rym"""
        exact, loose = {}, {}
        for i in range(0, len(artist_keys), 500):
            chunk = artist_keys[i:i+500]
            rows  = curFm.execute(f"""SELECT artist_key, album_key, track_key, spotify_duration_ms, mb_duration_sec, lfm_duration_sec, rym_duration_sec FROM info_tracks
                                      WHERE track_key != '' AND artist_key IN ({','.join('?' for _ in chunk)})""", chunk).fetchall()
            for artist_key, album_key, track_key, spotify_ms, mb, lfm, rym in rows:
                seconds = next((s for s in [utl_s.force_integer(spotify_ms) / 1000, utl_s.force_integer(mb), utl_s.force_integer(lfm), utl_s.force_integer(rym)] if s > 0), 0)
                if seconds:
                    exact.setdefault((artist_key, album_key, track_key), seconds)
                    loose.setdefault((artist_key, track_key), seconds)
        return exact, loose



    def length_of(lengths: tuple[dict, dict], artist_key, album_key, track_key):
        """seconds of a track from track_lengths' (exact, loose): of its album, else of any album, 0 if not known"""
        exact, loose = lengths
        return exact.get((artist_key, album_key, track_key)) or loose.get((artist_key, track_key), 0)



    def listening_text(minutes: float) -> str:
        """listening time in minutes as '45 min', '6.5 h', '1,234 h'"""
        if minutes < 60:
            return f"{round(minutes)} min"
        hours = minutes / 60
        return f"{hours:.1f} h" if hours < 10 else f"{round(hours):,} h"



    def overview_fetch(lfm_name: str, start: int) -> dict:
        """UTC day start -> {"plays", "seconds", "estimated", "artist", "album", "track", "genres"} for each day since start with scrobbles
        seconds: listening time from the track lengths, plays without a known length count with the day's average length (estimated: how many),
        artist/album/track: (name(s), plays) of the most played one (ties: the later play), None if there is none; genres: names of the top 3 genres"""
        conFm = utl_m.fm_connection()
        curFm = conFm.cursor()
        rows  = curFm.execute("""SELECT utc_time, artist_key, album_key, track_key, album_full, track_full FROM scrobbles
                                 WHERE lfm_name = ? AND utc_time >= ? AND artist_key != ''""", (lfm_name, start)).fetchall()
        lengths = UserStatsFunctions.track_lengths(curFm, list({str(row[1]) for row in rows}))
        days = {}
        for utc_time, artist_key, album_key, track_key, album_full, track_full in rows:
            utc_time = utl_s.force_integer(utc_time)
            day      = days.setdefault(start + (utc_time - start) // DAY * DAY, {"plays": 0, "known": 0, "seconds": 0, "artists": {}, "albums": {}, "tracks": {}})
            day["plays"] += 1
            seconds = UserStatsFunctions.length_of(lengths, artist_key, album_key, track_key)
            if seconds:
                day["known"]   += 1
                day["seconds"] += seconds
            for kind, key, name in [("artists", artist_key, ""), ("albums", (artist_key, album_key), album_full), ("tracks", (artist_key, track_key), track_full)]:
                if kind != "artists" and not key[1]:
                    continue # (no album)
                plays, latest, shown = day[kind].get(key, (0, 0, ""))
                day[kind][key] = (plays + 1, max(latest, utc_time), name if utc_time >= latest else shown) # (the spelling of the latest play)

        artist_keys = list({key for day in days.values() for key in day["artists"]})
        names = utl_m.artist_spellings(artist_keys, [lfm_name])
        tags  = fnc_si.artist_genre_sources(artist_keys, names)
        result = {}
        for day_start, day in days.items():
            entry = {"plays": day["plays"], "estimated": day["plays"] - day["known"],
                     "seconds": day["seconds"] * day["plays"] / day["known"] if day["known"] else 0} # (the unknown ones with the average of the known ones)
            artist = UserStatsFunctions.overview_top(day["artists"])
            entry["artist"] = (names.get(artist[0], artist[0]), artist[1][0]) if artist else None
            for kind, single in [("albums", "album"), ("tracks", "track")]:
                top = UserStatsFunctions.overview_top(day[kind])
                entry[single] = (names.get(top[0][0], top[0][0]), top[1][2], top[1][0]) if top else None
            shares, _, _, spellings = utl_ge.user_genre_shares({key: plays for key, (plays, _, _) in day["artists"].items()}, tags)
            entry["genres"] = [spellings.get(key, key) for key, _ in sorted(shares.items(), key=lambda x: (-x[1], x[0]))[:3]]
            result[day_start] = entry
        return result



    def overview_day(day: int, entry: dict) -> str:
        """one day of the overview: header line, genres and the top artist, album and track"""
        plays_text = lambda n: f"{n:,} play{'' if n == 1 else 's'}"
        date  = datetime.datetime.fromtimestamp(day, datetime.timezone.utc).strftime("%d %B %Y")
        if not entry:
            return f"**`{date}` — {plays_text(0)}**"
        time_text = ""
        if entry["seconds"]: # (left out if no play of the day has a known length)
            hours, minutes = divmod(round(entry["seconds"] / 60), 60)
            approx    = "~" if entry["estimated"] > entry["plays"] * OVERVIEW_ESTIMATE_SHARE else ""
            time_text = f"{approx}{hours}h{minutes:02d}m — " if hours else f"{approx}{minutes}m — "
        lines = [f"**`{date}` — {time_text}{plays_text(entry['plays'])}**"]
        if entry["genres"]:
            lines.append(f"-# *{' - '.join(utl_t.clean_text_escape_markdown(g) for g in entry['genres'])}*")
        if entry["artist"]:
            lines.append(f"{utl_m.shown_name(entry['artist'][0])} — *{plays_text(entry['artist'][1])}*")
        for kind in ["album", "track"]:
            if entry[kind]:
                artist, name, plays = entry[kind]
                lines.append(f"{utl_m.shown_name(artist)} - {utl_m.shown_name(name, kind)} — *{plays_text(plays)}*")
        return '\n'.join(lines)



    async def overview(ctx, args: list[str]) -> None:
        member, lfm_name, rest = await utl_m.user_and_lfm(ctx, args)
        if lfm_name is None:
            return
        days  = next((min(utl_s.force_integer(a), OVERVIEW_DAYS_MAX) for a in rest if a.isdigit() and utl_s.force_integer(a) > 0), OVERVIEW_DAYS)
        today = datetime.datetime.now(datetime.timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
        start = int(today.timestamp()) - (days - 1) * DAY
        async with ctx.typing():
            result = await asyncio.to_thread(UserStatsFunctions.overview_fetch, lfm_name, start)

        header = f"Daily overview for {member.display_name}"
        if not result:
            await utl_d.embed_pages(ctx, header, [f"no scrobbles in the past {days} days {utl_g.emoji('disappointed')}"], member.colour, "days in UTC", True)
            return

        # newest first, days without scrobbles included
        blocks = [UserStatsFunctions.overview_day(day, result.get(day)) for day in range(start + (days - 1) * DAY, start - 1, -DAY)]
        footer = f"{sum(entry['plays'] for entry in result.values()):,} plays - days in UTC"
        await utl_d.embed_pages(ctx, header, utl_d.line_pages(blocks, OVERVIEW_DAYS_PER_PAGE, "\n\n"), member.colour, footer, True)



    #########################################################################################################
    ##                                       milestone and pace                                            ##
    #########################################################################################################


    def nth_scrobble(lfm_name: str, n: int):
        conFm = utl_m.fm_connection()
        return conFm.cursor().execute("SELECT artist_full, album_full, track_full, utc_time FROM scrobbles WHERE lfm_name = ? ORDER BY utc_time ASC, rowid ASC LIMIT 1 OFFSET ?", (lfm_name, n - 1)).fetchone()



    async def milestone(ctx, args: list[str]) -> None:
        member, lfm_name, rest = await utl_m.user_and_lfm(ctx, args)
        if lfm_name is None:
            return
        total, _ = await asyncio.to_thread(utl_sc.scrobble_stats, lfm_name)
        if total == 0:
            await UserStatsFunctions.no_scrobbles(ctx, member)
            return

        footer = ""
        arg    = rest[0].lower() if rest else ""
        if arg == "":
            index = max(m for m in milestones(total) if m <= total)
        elif arg == "last":
            index = total
        elif arg in ["r", "rand", "rando", "random"]:
            index = random.randint(1, total)
        elif utl_s.represents_integer(arg):
            index = max(utl_s.force_integer(arg), 1)
            if index > total:
                footer = f"{index}? {'you don' if member.id == ctx.author.id else 'they don'}'t have that many scrobbles... yet"
                index  = total
        else:
            await ctx.send(f"(did not understand command argument {utl_g.emoji('cry')})")
            index = max(m for m in milestones(total) if m <= total)

        async with ctx.typing():
            item = await asyncio.to_thread(UserStatsFunctions.nth_scrobble, lfm_name, index)
            artist, album, track, uts = [str(x or "") for x in item[:3]] + [utl_s.force_integer(item[3])]
            cover, _ = await fnc_wk.album_cover(ctx, artist, album, track)
            cover = utl_m.thumbnail_cover(artist, album, cover)

        text = f"**{utl_t.clean_text_escape_markdown(track)}**\nby {utl_t.clean_text_escape_markdown(artist)}"
        if album.strip():
            text += f" | {utl_t.clean_text_escape_markdown(album)}"
        text += f"\n\nPlayed at <t:{uts}:f>" if uts >= MIN_VALID_TIME else "\n\nPlayed at an unknown time"
        embed = discord.Embed(description=text, color=member.colour)
        embed.set_author(name=f"{member.name}'s scrobble no. {index:,}", icon_url=member.display_avatar.url)
        if cover:
            embed.set_thumbnail(url=cover)
        if footer:
            embed.set_footer(text=footer)
        await ctx.send(embed=embed)



    def pace_fetch(lfm_name: str, since: int) -> tuple[int, int, int]:
        """(first valid scrobble time, total scrobbles, scrobbles since)"""
        conFm = utl_m.fm_connection()
        first, total, recent = conFm.cursor().execute(f"SELECT MIN(CASE WHEN utc_time >= {MIN_VALID_TIME} THEN utc_time END), COUNT(*), SUM(CASE WHEN utc_time > ? THEN 1 ELSE 0 END) FROM scrobbles WHERE lfm_name = ?", (since, lfm_name)).fetchone()
        return (utl_s.force_integer(first) if first is not None else None), utl_s.force_integer(total), utl_s.force_integer(recent or 0)



    async def pace(ctx, args: list[str]) -> None:
        member, lfm_name, rest = await utl_m.user_and_lfm(ctx, args)
        if lfm_name is None:
            return
        own  = member.id == ctx.author.id
        goal = next((utl_s.force_integer(a) for a in rest if utl_s.represents_integer(a)), None)
        timeframe = next((TIMEFRAMES[a.lower()] for a in rest if a.lower() in TIMEFRAMES), PACE_DEFAULT)
        all_time  = timeframe is None

        now = utl_s.utcnow()
        first, total, recent = await asyncio.to_thread(UserStatsFunctions.pace_fetch, lfm_name, now - (timeframe or 0))
        if first is None:
            await UserStatsFunctions.no_scrobbles(ctx, member)
            return
        total_seconds = max(now - first, 1)
        per_day_total = total * DAY / total_seconds
        footer = f"since first scrobble: {round(per_day_total, 2)} scrobbles per day"
        if all_time:
            timeframe, recent, footer = total_seconds, total, ""
            timeframe_text = "all your scrobbles" if own else "all their scrobbles"
        elif timeframe > total_seconds:
            # scrobbling for less time than the timeframe: the rate refers to the time since the first scrobble
            timeframe, footer = total_seconds, ""
            timeframe_text = f"{'your' if own else 'their'} scrobbles since <t:{first}:D>"
        else:
            timeframe_text = "the " + TIMEFRAME_NAMES.get(timeframe, "past 4 weeks")

        if recent == 0:
            await ctx.send(("You don't have any scrobbles in the given timeframe. " if own else f"No scrobbles of {member.name} found within given timeframe. ") + utl_g.emoji("sad"))
            return

        per_day = recent * DAY / timeframe
        target  = goal if goal is not None and goal > total else next(m for m in milestones(total) if m > total)
        if goal is not None and goal <= total:
            footer = f"{goal:,} scrobbles already reached, showing the next milestone instead" + (f"\n{footer}" if footer else "")
        reached = now + int((target - total) / (per_day / DAY))
        person, has, they = ("you", "have", "you") if own else (member.name, "has", "they")
        text  = f"Based on {timeframe_text}, {person} {has} about **{round(per_day, 2)}** scrobbles per day.\n"
        text += f"Keeping this pace {they} might reach {target:,} scrobbles on <t:{reached}:D>. (Currently {total:,} scrobbles)"
        embed = discord.Embed(description=text, color=member.colour)
        embed.set_author(name=f"{member.name}'s scrobble pace", icon_url=member.display_avatar.url)
        if footer:
            embed.set_footer(text=footer)
        await ctx.send(embed=embed)



    #########################################################################################################
    ##                                             streaks                                                 ##
    #########################################################################################################


    async def quiet_update(ctx, lfm_name: str):
        """updates the scrobbles if the update pipe is free, returns number of new scrobbles or None if skipped
        (not without scrobbles: the first import can take long and is only done via the update command)"""
        count, _ = await asyncio.to_thread(utl_sc.scrobble_stats, lfm_name)
        if count == 0 or utl_sc.close_to_reboot(2) or not utl_sc.block_update(ctx.author.name):
            return None
        try:
            new = await utl_sc.update_user(ctx.bot, ctx, lfm_name)
            return new
        except Exception as e:
            utl_s.log(f"Skipping scrobble update before streak: {e}")
            return None
        finally:
            utl_sc.unblock_update()



    def current_streak_fetch(lfm_name: str):
        """(artist, album, track, artist count, album count, track count, start time) of the newest scrobbles"""
        conFm = utl_m.fm_connection()
        cursor = conFm.cursor().execute("SELECT artist_key, album_key, track_key, artist_full, album_full, track_full, utc_time FROM scrobbles WHERE lfm_name = ? ORDER BY utc_time DESC, rowid DESC", (lfm_name,))
        first = cursor.fetchone()
        if first is None:
            return None
        counts = [0, 0, 0]
        going  = [True, True, True]
        start  = first[6]
        row    = first
        while row is not None:
            if row[0] != first[0]:
                break
            counts[0] += 1
            going[1] = going[1] and row[1] == first[1]
            going[2] = going[2] and row[2] == first[2]
            counts[1] += going[1]
            counts[2] += going[2]
            start = row[6]
            row = cursor.fetchone()
        return (str(first[3] or ""), str(first[4] or ""), str(first[5] or "")) + tuple(counts) + (utl_s.force_integer(start),)



    async def streak(ctx, args: list[str]) -> None:
        member, lfm_name, _ = await utl_m.user_and_lfm(ctx, args)
        if lfm_name is None:
            return
        async with ctx.typing():
            updated = await UserStatsFunctions.quiet_update(ctx, lfm_name) if member.id == ctx.author.id else None
            result  = await asyncio.to_thread(UserStatsFunctions.current_streak_fetch, lfm_name)
            if result is None:
                await UserStatsFunctions.no_scrobbles(ctx, member)
                return
            artist, album, track, artist_count, album_count, track_count, start = result
            cover, _ = await fnc_wk.album_cover(ctx, artist, album, track)
            cover = utl_m.thumbnail_cover(artist, album, cover)

        text = f"`Artist:` {UserStatsFunctions.name(artist)} - *{artist_count} play{'s' if artist_count != 1 else ''}*"
        if album_count > 1 and album:
            text += f"\n`Album:` {UserStatsFunctions.name(artist, album, 'album')} - *{album_count} plays*"
        if track_count > 1:
            text += f"\n`Track:` {UserStatsFunctions.name(artist, track, 'track')} - *{track_count} plays*"
        for threshold, fire in [(999, "🔥🔥🔥🔥🔥"), (499, "🔥🔥🔥🔥"), (99, "🔥🔥🔥"), (49, "🔥🔥"), (24, "🔥")]:
            if artist_count > threshold:
                text += f"\n{fire}"
                break
        if artist_count <= 1:
            text += "\nTry scrobbling multiple of the same artist, album or track in a row!"
        if start >= MIN_VALID_TIME:
            text += f"\nstarted <t:{start}:R>"

        embed = discord.Embed(description=text, color=member.colour)
        embed.set_author(name=f"{member.name}'s current streak 🔥", icon_url=member.display_avatar.url)
        if cover:
            embed.set_thumbnail(url=cover)
        if updated is not None:
            embed.set_footer(text=f"scrobbles updated in the process ({updated})" if updated > 0 else "scrobbles are up to date")
        await ctx.send(embed=embed)



    def streak_history_fetch(lfm_name: str, mode: str) -> list[dict]:
        """streaks in chronological order: {start, count, artist, album, album_count, track, track_count}
        mode artist: same artist in a row (with longest album/track run inside), album: same album in a row, track: same track in a row"""
        conFm = utl_m.fm_connection()
        cursor = conFm.cursor().execute("SELECT artist_key, album_key, track_key, artist_full, album_full, track_full, utc_time FROM scrobbles WHERE lfm_name = ? ORDER BY utc_time ASC, rowid ASC", (lfm_name,))
        group_of = {"artist": lambda r: r[0], "album": lambda r: (r[0], r[1]), "track": lambda r: (r[0], r[2])}[mode]

        streaks = []
        current = None
        def close(streak):
            if streak is not None and streak["count"] >= STREAK_MIN[mode] and (mode != "album" or streak["album_key"]):
                streaks.append(streak)

        for row in cursor:
            group = group_of(row)
            if current is None or group != current["group"]:
                close(current)
                current = {"group": group, "start": utl_s.force_integer(row[6]), "count": 0, "artist": str(row[3] or ""), "album_key": row[1],
                           "album": "", "album_count": 0, "track": "", "track_count": 0, "runs": {"album": [None, 0], "track": [None, 0]}}
            current["count"] += 1
            for kind, key, full in [("album", row[1], row[4]), ("track", row[2], row[5])]:
                run = current["runs"][kind]
                run[1] = run[1] + 1 if run[0] == key else 1
                run[0] = key
                if key and run[1] > current[f"{kind}_count"]:
                    current[f"{kind}_count"] = run[1]
                    current[kind] = str(full or "")
        close(current)
        return streaks



    async def streak_history(ctx, args: list[str]) -> None:
        member, lfm_name, rest = await utl_m.user_and_lfm(ctx, args)
        if lfm_name is None:
            return
        arg = ''.join(rest).lower().removeprefix("sortby").removeprefix("by")
        mode, order = "artist", "time"
        if arg in ["album", "release", "albums", "releases", "ab"]:
            mode, order = "album", "length"
        elif arg in ["track", "song", "tracks", "songs"]:
            mode, order = "track", "length"
        elif arg in ["artist", "plays", "play", "scrobble", "artists", "a", "length", "longest"]:
            order = "length"
        elif arg in ["chronological", "chron", "c"]:
            order = "chronological"

        async with ctx.typing():
            streaks = await asyncio.to_thread(UserStatsFunctions.streak_history_fetch, lfm_name, mode)
        if order == "time":
            streaks.reverse()
        elif order == "length":
            streaks.sort(key=lambda s: s["count"], reverse=True)

        entries = []
        for i, s in enumerate(streaks, start=1):
            start = f"<t:{s['start']}:f>" if s["start"] >= MIN_VALID_TIME else "*<unknown time>*"
            if mode == "artist":
                text = f"`{i}.` {start} **{UserStatsFunctions.name(s['artist'])}** - *{s['count']} plays*"
                if s["album"] and s["album_count"] > 1:
                    text += f"\n`longest album streak:` {UserStatsFunctions.name(s['artist'], s['album'], 'album')} - *{s['album_count']} plays*"
                if s["track"] and s["track_count"] > 1:
                    text += f"\n`longest track streak:` {UserStatsFunctions.name(s['artist'], s['track'], 'track')} - *{s['track_count']} plays*"
            elif mode == "album":
                text = f"`{i}.` {start} **{UserStatsFunctions.name(s['artist'])}**\n`album streak:` {UserStatsFunctions.name(s['artist'], s['album'], 'album')} - *{s['count']} plays*"
                if s["track"] and s["track_count"] > 1:
                    text += f"\n`longest track streak:` {UserStatsFunctions.name(s['artist'], s['track'], 'track')} - *{s['track_count']} plays*"
            else:
                text = f"`{i}.` {start} **{UserStatsFunctions.name(s['artist'])}**\n`track streak:` {UserStatsFunctions.name(s['artist'], s['track'], 'track')} - *{s['count']} plays*"
            entries.append(text)

        pages  = utl_d.line_pages(entries, STREAKS_PER_PAGE, "\n\n", "no streaks :(")
        spec   = "" if mode == "artist" and order != "length" else f"{mode} "
        header = f"{member.display_name}'s {spec}streaks 🔥"
        footer = f"{len(entries)} streaks (at least {STREAK_MIN[mode]} {mode} plays in a row)"
        await utl_d.embed_pages(ctx, header, pages, member.colour, footer, True)



    #########################################################################################################
    ##                                         taste comparison                                            ##
    #########################################################################################################


    def top_artists(lfm_name: str, number: int, since=None, until=None) -> dict:
        """artist_key -> (plays, None), optionally only of scrobbles after since and up to until
        (no spellings: they read a row of nearly every play, the comparison looks up only the names it shows)"""
        return {key: (plays, name) for key, name, plays in fnc_si.user_artists(lfm_name, since, number, until, False)}



    def taste_score(c1: float, c2: float, method: str) -> float:
        """ranking value of the mean (constant factors and roots left out, as only the order matters)"""
        if c1 + c2 == 0:
            return 0
        return {"h": c1 * c2 / (c1 + c2), "g": c1 * c2, "a": c1 + c2, "q": c1 * c1 + c2 * c2}[method]



    def taste_genres_fetch(top1: dict, top2: dict) -> tuple:
        """genre shares of both users (results of user_genre_shares) from the tags of their top artists
        (the same tag sources for both, like the genre command: rym, musicbrainz, spotify and last.fm, merged by trust)"""
        tags = fnc_si.artist_genre_sources(list(dict.fromkeys(list(top1) + list(top2))))
        return tuple(utl_ge.user_genre_shares({key: plays for key, (plays, _) in top.items()}, tags) for top in (top1, top2))



    def taste_pad(name: str) -> str:
        """name of a code block line of the taste comparison: padded to TASTE_NAME_LENGTH or shortened, without backticks"""
        name = name.replace("`", "'")
        return name.ljust(TASTE_NAME_LENGTH) if len(name) <= TASTE_NAME_LENGTH else name[:TASTE_NAME_LENGTH-1] + "."



    def taste_genre_summary(name1: str, name2: str, genres1: tuple, genres2: tuple, method: str):
        """what the genre page shows, None if neither user has genre data:
        coverage (of both users), names (genre key -> shown spelling), shared (ranked shared genres), low (text about the users with too little genre data, '' if none),
        overlap (in %) and wording (only without low coverage)"""
        shares1, tagged1, total1, names1 = genres1
        shares2, tagged2, total2, names2 = genres2
        if not tagged1 and not tagged2:
            return None
        coverage = (tagged1 / total1 if total1 else 0, tagged2 / total2 if total2 else 0)
        low      = [(utl_t.clean_text_escape_markdown(name), c) for name, c in zip((name1, name2), coverage) if c < TASTE_GENRE_MIN_COVERAGE]
        summary  = {
            "coverage": coverage,
            "names":    {**names2, **names1},
            "shared":   utl_ge.shared_genres(shares1, shares2, lambda s1, s2: UserStatsFunctions.taste_score(s1, s2, method), TASTE_GENRE_MIN_SHARE),
            "low":      ", ".join(f"{round(c * 100)}% of {name}'s plays tagged" for name, c in low),
        }
        if not low:
            summary["overlap"] = UserStatsFunctions.percent_down(utl_ge.genre_overlap(shares1, shares2))
            summary["wording"] = next(wording for threshold, wording in GENRE_COMPATIBILITY if summary["overlap"] >= threshold)
        return summary



    def taste_genre_lines(rows: list[tuple], names: dict) -> list[str]:
        """code block lines 'genre: 14.2% > 9.8%' of (genre key, share1, share2) rows"""
        if not rows:
            return []
        percent1 = [f"{s1 * 100:.1f}%" for _, s1, _ in rows]
        percent2 = [f"{s2 * 100:.1f}%" for _, _, s2 in rows]
        width1, width2 = max(len(p) for p in percent1), max(len(p) for p in percent2)
        lines = []
        for (key, s1, s2), p1, p2 in zip(rows, percent1, percent2):
            comparer = ">" if p1 != p2 and s1 > s2 else ("<" if p1 != p2 else "=")
            lines.append(f"{UserStatsFunctions.taste_pad(names.get(key, key))}: {p1.rjust(width1)} {comparer} {p2.rjust(width2)}")
        return lines



    def taste_genre_coverage_text(coverage1: float, coverage2: float) -> str:
        return f"genre data: {round(coverage1 * 100)}% / {round(coverage2 * 100)}% of the top artists' plays"



    def taste_genre_text(name1: str, name2: str, genres1: tuple, genres2: tuple, method: str, display_max: int):
        """(description, footer) of the genre page (🎼): overlap and top shared genres, None if neither user has genre data"""
        summary = UserStatsFunctions.taste_genre_summary(name1, name2, genres1, genres2, method)
        if summary is None:
            return None
        clean1, clean2 = utl_t.clean_text_escape_markdown(name1), utl_t.clean_text_escape_markdown(name2)
        text = f"**{clean1}** and **{clean2}**\n"
        if summary["low"]:
            text += f"There is not enough genre data for a genre overlap ({summary['low']}).\n"
        else:
            text += f"have a {summary['overlap']}% overlap of their genres ({summary['wording']}).\n"

        shared = summary["shared"]
        if shared:
            outro       = f"```(entries ranked by {TASTE_METHODS[method]})" if len(shared) > 1 else "```"
            lines       = UserStatsFunctions.taste_genre_lines(shared[:display_max], summary["names"])
            body, count = utl_s.fit_lines(lines, 4096 - 60 - len(text) - len(outro))
            intro = f"\nTop {count} genres they both listen to most:```" if count > 1 else "\nThe genre they both listen to most:```"
            text += intro + body + outro
        elif genres1[1] and genres2[1]: # (with no genre data of one of them the 'not enough genre data' line says it all)
            text += "\nThey have no genres in common.\n"
        footer = UserStatsFunctions.taste_genre_coverage_text(*summary["coverage"]) + " · shares of each user's plays with genre data"
        return text[:4096], footer



    async def taste(ctx, args: list[str]) -> None:
        display_max   = 15
        method        = "h"
        normalisation = False
        genre_mode    = False
        since = until = None
        time_text     = ""
        user_args     = []
        for arg in args:
            if utl_s.represents_integer(arg) and 0 < utl_s.force_integer(arg) <= 100 and len(arg) < 4:
                display_max = utl_s.force_integer(arg)
            elif arg.startswith("--") and len(arg) > 2:
                option = utl_s.alphanum(arg[2:])
                if option.removeprefix("n").startswith("gen"): # --genres, --genre, --gen (also --ngenres: genres are always compared as shares)
                    genre_mode = True
                    continue
                if option not in TASTE_ARGS and (arg[2:].lower() in TIMEFRAMES or (len(option) == 4 and option.isdecimal())): # --y, --month, --2024 (but --h, --q, --a are the means)
                    found = fnc_si.parse_genre_args([arg])
                    if found[2]:
                        since, until, time_text = found[:3]
                        continue
                    await ctx.send(utl_sc.year_error(option) or f"`{utl_t.clean_text(arg)}` isn't a valid timeframe.")
                    return
                if option.startswith("n") and option not in TASTE_ARGS:
                    normalisation = True
                    option = option[1:].removeprefix("orm").removeprefix("alised").removeprefix("alized")
                if option and option not in TASTE_ARGS:
                    await ctx.send(f"Unknown option `{utl_t.clean_text(arg)}`. Use `--h`, `--g`, `--a` or `--q` (with an `n` in front to normalise), `--genres`, or a timeframe like `--y`, `--month` or `--2024`.")
                    return
                method = TASTE_ARGS.get(option, method)
            else:
                user_args.append(arg)

        if not user_args:
            await ctx.send("You need to provide a user ID, mention or their lastfm-name.")
            return
        if len(user_args) > 2:
            await ctx.send("Too many arguments. :(")
            return

        accounts = []
        for arg in user_args:
            account = utl_m.find_lfm_account(arg)
            if account is None:
                await ctx.send(f"Could not find `{utl_t.clean_text(arg)}` in the database. :(")
                return
            accounts.append(account)
        if len(accounts) == 1:
            own = utl_m.lfm_account(ctx.author.id)
            if own is None:
                await ctx.send(f"Could not find your lastfm account. Use `{ctx.bot.prfx}setfm <your username>` first.")
                return
            accounts.insert(0, (ctx.author.id, own[0], own[1]))
        for user_id, lfm_name, status in accounts:
            if status.startswith("scrobble_banned"):
                await ctx.send(f"{'You are' if user_id == ctx.author.id else f'`{utl_t.clean_text(lfm_name)}` is'} scrobble banned, so there is no scrobble data to compare. welp.")
                return
        name1, name2 = accounts[0][1], accounts[1][1]
        if str(name1).lower() == str(name2).lower():
            await ctx.send("That's the same lastfm account twice, so the taste is a perfect match. Give a different user to compare. 🙃")
            return

        async with ctx.typing():
            top1, top2 = await asyncio.gather(*(asyncio.to_thread(UserStatsFunctions.top_artists, name, TASTE_MAX_ARTISTS, since, until) for name in (name1, name2))) # (each its own fm.db connection)
            empty  = [name for name, top in [(name1, top1), (name2, top2)] if not top]
            genres = await asyncio.to_thread(UserStatsFunctions.taste_genres_fetch, top1, top2) if (TASTE_GENRES or genre_mode) and not empty else None
        if empty:
            users = " and ".join(f"`{utl_t.clean_text(name)}`" for name in empty)
            await ctx.send(f"{users} {'have' if len(empty) > 1 else 'has'} no scrobbles{' in this timeframe' + time_text if time_text else ''}, so there is nothing to compare. :(")
            return

        genre_result = UserStatsFunctions.taste_genre_text(name1, name2, genres[0], genres[1], method, display_max) if genres else None
        if genre_mode and genre_result is None:
            await ctx.send(f"There is no genre data for the top artists of `{utl_t.clean_text(name1)}` and `{utl_t.clean_text(name2)}` yet. :(")
            return

        artist_page, artist_footer = await UserStatsFunctions.taste_artist_page(name1, name2, top1, top2, method, normalisation, display_max, time_text)
        if genre_result is None:
            if artist_footer:
                artist_page.set_footer(text=" · ".join(artist_footer))
            await utl_p.send(ctx, "taste comparison", [artist_page])
            return
        genre_page = discord.Embed(title=f"⚖️ genre taste comparison{time_text}", description=genre_result[0], color=TASTE_COLOUR)
        genre_page.set_footer(text=f"{genre_result[1]} · 🎸 artists")
        artist_page.set_footer(text=" · ".join(artist_footer + ["🎼 genres"]))
        # one page per chapter: 🎸 artists, 🎼 genres (stored in the database, so the buttons keep working after a reboot); --genres starts on the genre page
        pages, chapters = ([genre_page, artist_page], [2, 1]) if genre_mode else ([artist_page, genre_page], [1, 2])
        await utl_p.send(ctx, "taste comparison", pages, chapters=chapters)



    async def taste_artist_page(name1: str, name2: str, top1: dict, top2: dict, method: str, normalisation: bool, display_max: int, time_text: str) -> tuple:
        """(embed, footer parts) of the artist page (🎸): play-weighted overlap and share of artists in common, the top display_max shared artists ranked by the mean,
        the compatibility (of the weighted overlap) as footer part"""
        # with normalisation both the ranking and the shown values are each user's shares of their plays of the compared top artists (the same shares as the overlap)
        shares1, shares2 = UserStatsFunctions.artist_shares(top1), UserStatsFunctions.artist_shares(top2)
        overlap = []
        for key in top1:
            if key in top2:
                c1, c2 = (shares1[key], shares2[key]) if normalisation else (top1[key][0], top2[key][0])
                overlap.append((key, c1, c2, UserStatsFunctions.taste_score(c1, c2, method)))
        overlap.sort(key=lambda x: x[3], reverse=True)

        # (top1 and top2 hold at most TASTE_MAX_ARTISTS artists each; the share in common is of the longer list)
        compared = f"{len(top1)}/{len(top2)}" if len(top1) != len(top2) else str(len(top1))
        matching = UserStatsFunctions.percent_down(len(overlap) / max(len(top1), len(top2), 1))
        weighted = UserStatsFunctions.percent_down(utl_ge.genre_overlap(shares1, shares2)) # (weighted_artist_overlap with the shares already at hand)
        text = (f"**{utl_t.clean_text_escape_markdown(name1)}** and **{utl_t.clean_text_escape_markdown(name2)}**\nhave a {weighted}% overlap of their artist plays "
                f"({matching}% of their Top {compared} artists in common).\n")

        if overlap:
            shown  = overlap[:display_max]
            names  = await asyncio.to_thread(utl_m.artist_spellings, [x[0] for x in shown], [name1])
            values = [(f"{c1 * 100:.1f}%", f"{c2 * 100:.1f}%") if normalisation else (str(c1), str(c2)) for _, c1, c2, _ in shown]
            width1, width2 = max(len(v1) for v1, _ in values), max(len(v2) for _, v2 in values)
            lines  = []
            for (key, c1, c2, _), (v1, v2) in zip(shown, values):
                artist   = UserStatsFunctions.taste_pad(utl_m.addendum_filter(names.get(key, key), "artist").strip())
                comparer = "=" if v1 == v2 else (">" if c1 > c2 else "<") # (shares that look the same are '=')
                lines.append(f"{artist}: {v1.rjust(width1)} {comparer} {v2.rjust(width2)}")
            ranking     = ("normalised " if normalisation else "") + TASTE_METHODS[method] + (", shares of the top artists' plays" if normalisation else "")
            outro       = f"```(entries ranked by {ranking})" if len(overlap) > 1 else "```"
            body, count = utl_s.fit_lines(lines, 4096 - 60 - len(text) - len(outro))
            intro = f"Top {count} artists they both listen to most:```" if count > 1 else "The artist they both listen to most:```"
            text += intro + body + outro

        embed = discord.Embed(title=f"⚖️ taste comparison{time_text}", description=text[:4096], color=TASTE_COLOUR)
        footer = []
        if weighted > 0:
            compatibility = next(name for threshold, name in ARTIST_COMPATIBILITY if weighted >= threshold)
            footer.append(f"Compatibility is {compatibility}.")
        return embed, footer



    def artist_shares(top: dict) -> dict:
        """artist_key -> share of the user's plays of these (top) artists, adding up to 1 (empty without plays)"""
        total = sum(plays for plays, _ in top.values())
        return {key: plays / total for key, (plays, _) in top.items()} if total else {}



    def weighted_artist_overlap(top1: dict, top2: dict) -> float:
        """sum of the smaller share per shared artist (artist_shares): 1 for the same artists with the same play shares, 0 for no artist in common
        (the same math as the genre overlap: utl_genres.genre_overlap)"""
        return utl_ge.genre_overlap(UserStatsFunctions.artist_shares(top1), UserStatsFunctions.artist_shares(top2))



    def percent_down(fraction: float) -> float:
        """fraction in % with one decimal, rounded down (float noise of an exact value aside): 99.96% shows as 99.9%, not as a 100% that isn't one"""
        return math.floor(fraction * 1000 + 1e-6) / 10

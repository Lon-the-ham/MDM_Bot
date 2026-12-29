import asyncio
import discord

from cogs.music.charts.utl_charts   import ChartUtils          as utl_ch
from cogs.music.core.utl_genre_data import GenreDataUtils      as utl_gd
from cogs.music.core.utl_genres     import GenreUtils          as utl_ge
from cogs.music.core.utl_music      import MusicUtils          as utl_m
from cogs.music.core.utl_music      import NSFW_IMAGE, TAG_SEPARATOR, LFM_UNREACHABLE, LastfmKeyError, LastfmUnavailable
from cogs.music.core.utl_music_info import MusicInfoUtils      as utl_mi
from cogs.music.core.utl_scrobbles  import ScrobbleUtils       as utl_sc
from cogs.music.core.utl_suggest    import SuggestUtils        as utl_su
from cogs.music.core.utl_targets    import TargetUtils         as utl_tg
from cogs.utils.utl_discord         import DiscordUtils        as utl_d
from cogs.utils.utl_general         import GeneralUtils        as utl_g
from cogs.utils.utl_geo             import GeoUtils            as utl_geo
from cogs.utils.utl_simple          import SimpleUtils         as utl_s
from cogs.utils.utl_trans           import TransformationUtils as utl_t

# INFO FROM THE SCROBBLE DATABASE: spellings, covers, artist info, genres and areas of the artists a user listens to

INFO_COLOUR      = 0x880000
PAGE_LENGTH      = 15
GENRE_ARTISTS    = 500  # top artists of a user considered for genres
GENRE_LIST_MAX   = 50



class ScrobbleInfoFunctions():

    #########################################################################################################
    ##                                           utility                                                   ##
    #########################################################################################################


    def artist_areas(artist_keys: list[str]) -> dict:
        """artist_key -> areas from fm.db (musicbrainz + rym areas, artists without any area left out)"""
        conFm = utl_m.fm_connection()
        curFm = conFm.cursor()
        result = {}
        for placeholders, chunk in utl_m.name_chunks(artist_keys):
            rows  = curFm.execute(f"SELECT artist_key, mb_area, rym_area FROM info_artists WHERE artist_key IN ({placeholders})", chunk).fetchall()
            for key, mb_area, rym_area in rows:
                areas = [str(a).strip() for a in [mb_area, rym_area] if a and str(a).strip()]
                if areas:
                    result[str(key)] = list(dict.fromkeys(result.get(str(key), []) + areas))
        return result



    def named(lfm_name: str, artists: list[tuple]) -> list[tuple]:
        """(artist name, plays) of (artist_key, name or None, plays), the user's most scrobbled spelling where the name is None"""
        spellings = utl_m.artist_spellings([key for key, name, _ in artists if name is None], [lfm_name])
        return [(name if name is not None else spellings.get(key, key), plays) for key, name, plays in artists]



    #########################################################################################################
    ##                                         spellings, cover                                            ##
    #########################################################################################################


    def spellings_fetch(lfm_name: str, target: dict) -> list[tuple]:
        cond, params = utl_m.condition(target)
        kind    = target["type"].split()[0]
        columns = "artist_full" if kind == "artist" else f"artist_full, {kind}_full"
        conFm = utl_m.fm_connection()
        rows  = conFm.cursor().execute(f"SELECT {columns}, COUNT(*) FROM scrobbles WHERE lfm_name = ? AND {cond} GROUP BY {columns} ORDER BY COUNT(*) DESC", [lfm_name] + params).fetchall()
        return [(tuple(str(x or "") for x in row[:-1]), utl_s.force_integer(row[-1])) for row in rows]



    async def spellings(ctx, args: list[str], wk_type: str) -> None:
        member, lfm_name, rest = await utl_m.user_and_lfm(ctx, args)
        if lfm_name is None:
            return
        async with ctx.typing():
            target = await utl_tg.find_target(ctx, ' '.join(rest), wk_type, check_image=False)
            if target is None:
                return
            result = await asyncio.to_thread(ScrobbleInfoFunctions.spellings_fetch, lfm_name, target)

        lines = []
        for i, (names, plays) in enumerate(result, start=1):
            shown = f"**{utl_t.clean_text_escape_markdown(names[0])}**" + (f" - {utl_t.clean_text_escape_markdown(names[1])}" if len(names) > 1 else "")
            lines.append(f"`{i}.` {shown} : *{plays} plays*")
        if not lines:
            lines = [f"no matches {utl_g.emoji('disappointed')}"]
        footer = f"{len(result)} matches - {sum(x[1] for x in result)} plays"
        if "without artist" in target["type"]:
            footer += f" - {len({utl_m.artist_key(names[0]) for names, _ in result})} artists"
        title  = f"{target['header']} DB spellings"
        header = utl_m.user_header(member, title)
        await utl_d.embed_pages(ctx, header, utl_d.line_pages(lines, PAGE_LENGTH), member.colour, footer, True)



    def cover_users(ctx) -> list[list[str]]:
        """groups of lfm names whose plays decide the artist of an album without artist: the author, this server, all users of this bot"""
        accounts = utl_m.lfm_accounts()
        own      = accounts.get(ctx.author.id)
        groups   = [[own[0]]] if own else []
        if ctx.guild:
            groups.append(list(utl_m.server_lfm_members(ctx.guild, ["wk_banned"])))
        return groups + [[name for name, status in accounts.values() if not status.startswith("scrobble_banned")]]



    def hyphen_album(argument: str, artist_from: list[list[str]]) -> str:
        """'artist - album' of an album whose own name has a hyphen (it looks like artist and album), '' if it isn't one"""
        pair = utl_m.split_pair(argument)
        key  = utl_m.album_key(argument)
        if pair is None or utl_su.scrobbled(utl_m.fm_connection().cursor(), "artist_key = ? AND album_key = ?", [utl_m.artist_key(pair[0]), utl_m.album_key(pair[1])]):
            return ""
        found = utl_tg.top_matched_artist({"type": "album without artist", "name_key": key}, artist_from)
        return utl_su.suggested_pair(found[0], key, "album")[1] if found else ""



    async def cover(ctx, args: list[str]) -> None:
        """album without artist: the one of the artist with the most plays (see cover_users), without any match: the closest spelling"""
        argument, closest = ' '.join(args), None
        async with ctx.typing():
            artist_from = await asyncio.to_thread(ScrobbleInfoFunctions.cover_users, ctx)
            full_name   = await asyncio.to_thread(ScrobbleInfoFunctions.hyphen_album, argument, artist_from)
            target      = await utl_tg.find_target(ctx, full_name or argument, "album", artist_from)
            if target is None:
                return
            if "without artist" in target["type"] or not target["image"]: # (no suggestion if the album was scrobbled: it just has no cover)
                closest = await asyncio.to_thread(utl_su.suggestion, argument, "album", artist_from[-1], artist_from) if not full_name else None
                if closest:
                    target = await utl_tg.find_target(ctx, closest[1], "album")
                    if target is None:
                        return
        if "without artist" in target["type"]:
            await ctx.send("Could not find this album or a similar one in the scrobbles of this bot. Please specify the album as `<artist> - <album>`.")
            return
        image, spoiler = await asyncio.to_thread(utl_m.spoiler_cover, ctx.guild, target["artist"], target["name"], target["image"])
        if not image:
            await ctx.send(f"`was unable to find an album cover (on last.fm or saved in the bot)` {utl_g.emoji('disappointed')}")
            return
        await ctx.send(f"||{image}||" if spoiler else image)
        extra = "\n`(cover is marked as NSFW)`" if spoiler or image == NSFW_IMAGE else ""
        embed = discord.Embed(description=f"{utl_t.clean_text_escape_markdown(target['artist'])} - {utl_t.clean_text_escape_markdown(target['name'])}{extra}", color=INFO_COLOUR)
        if closest:
            embed.set_footer(text=utl_s.shorten(f"closest match to: {argument}", 2048))
        await ctx.send(embed=embed)



    #########################################################################################################
    ##                                           artist info                                               ##
    #########################################################################################################


    def server_artist_stats(server, artist_key: str) -> tuple[int, int]:
        """(listeners, plays) among server members"""
        ranking = utl_m.server_ranking(server, artist_key)
        return len(ranking), sum(x[2] for x in ranking)



    async def artist_info(ctx, args: list[str]) -> None:
        async with ctx.typing():
            target = await utl_tg.find_target(ctx, ' '.join(args), "artist", fetch_tags=False) # (artist.getInfo below saves the tags)
            if target is None:
                return
            lfm_missing = ""
            try:
                info = await utl_mi.lastfm_get(ctx, {"method": "artist.getInfo", "artist": target["artist"]}, cooldown=True)
                data = info.get("artist") if isinstance(info.get("artist"), dict) else {}
                fresh = await asyncio.to_thread(utl_mi.save_lastfm_tags, target["artist"], utl_mi.lastfm_tag_names(data), target["artist_key"]) # (also without tags: tried)
                target["tags"] = fresh or target["tags"]
            except Exception as e:
                utl_s.debug(f"last.fm artist.getInfo of {target['artist']} failed: {e}")
                data = {}
                if isinstance(e, (LastfmKeyError, LastfmUnavailable)): # (the rest comes from the database, only last.fm's own stats, similar artists and bio are missing)
                    lfm_missing = f"\n`{LFM_UNREACHABLE}: no last.fm stats, similar artists and bio`"
            areas = (await asyncio.to_thread(ScrobbleInfoFunctions.artist_areas, [target["artist_key"]])).get(target["artist_key"], [])
            if not target["image"]: # (nothing saved yet: look it up on spotify like the charts do, the result is saved with the genres)
                image = await asyncio.to_thread(utl_ch.spotify_artist_image, target["artist"])
                target["image"] = "" if utl_m.is_placeholder_image(image) else image

            own = utl_m.lfm_account(ctx.author.id)
            own_plays = await asyncio.to_thread(utl_m.plays, own[0], target["artist_key"]) if own else None
            server_stats = await asyncio.to_thread(ScrobbleInfoFunctions.server_artist_stats, ctx.guild, target["artist_key"]) if ctx.guild else None
            holder, _, crown_plays = (utl_m.crown_row(ctx.guild.id, target["artist_key"]) if ctx.guild else None) or (None, None, None)

        lines = []
        if areas:
            lines.append("area: " + ', '.join(f"{a} {utl_geo.flag(a)}".strip() for a in areas))
        stats = data.get("stats", {}) if isinstance(data.get("stats"), dict) else {}
        if stats:
            lines.append(f"last.fm: {utl_s.force_integer(stats.get('listeners')):,} listeners - {utl_s.force_integer(stats.get('playcount')):,} plays")
        if server_stats is not None:
            lines.append(f"this server: {server_stats[0]} listeners - {server_stats[1]:,} plays")
        if holder:
            lines.append(f"crown: {utl_g.emoji('crown')} {utl_t.clean_text_escape_markdown(utl_m.lfm_to_member_name(ctx.guild, holder))} ({crown_plays} plays)")
        if own_plays is not None:
            lines.append(f"your plays: **{own_plays:,}**")
        similar = [a.get("name", "") for a in data.get("similar", {}).get("artist", [])] if isinstance(data.get("similar"), dict) else []
        if similar:
            lines.append("\nsimilar: " + ', '.join(utl_t.clean_text_escape_markdown(s) for s in similar if s))
        bio = str(data.get("bio", {}).get("summary", "")) if isinstance(data.get("bio"), dict) else ""
        bio = bio.split("<a href", 1)[0].strip()
        if bio:
            lines.append(f"\n{bio}")
        if lfm_missing:
            lines.append(lfm_missing)

        embed = discord.Embed(title=target["header"][:256], description='\n'.join(lines)[:4096] or "no info found", url=str(data.get("url") or "") or None, color=INFO_COLOUR)
        tags = utl_m.filter_genre_tags(target["tags"])
        if tags:
            embed.set_footer(text=TAG_SEPARATOR.join(tags)[:2048])
        if target["image"]:
            embed.set_thumbnail(url=target["image"])
        await ctx.send(embed=embed)



    #########################################################################################################
    ##                                       genres and areas                                              ##
    #########################################################################################################


    def genres_fetch(lfm_name: str, since, until=None) -> tuple[list[tuple], int, int]:
        """(genre, plays, artists) sorted by plays, number of artists with tags, number of artists considered"""
        artists = utl_sc.user_artists(lfm_name, since, GENRE_ARTISTS, until, False)
        tags    = utl_gd.artist_genre_sources([a[0] for a in artists])
        counts, tagged, names = utl_ge.user_genre_counts({key: plays for key, _, plays in artists}, tags)
        return [(names.get(key, key), p, a) for key, p, a in counts], tagged, len(artists)



    async def genres(ctx, args: list[str]) -> None:
        """top genres of a user (optionally of a timeframe or year), or with a genre given: the user's top artists with a tag containing it
        several genres separated by commas: artists need to match all of them"""
        member, lfm_name, rest = await utl_m.user_and_lfm(ctx, args)
        if lfm_name is None:
            return
        error = next((utl_sc.year_error(a) for a in rest if a.startswith("--") and utl_sc.year_error(a)), None)
        if error:
            await ctx.send(error) # (--1999: without hyphens it could be part of a genre)
            return
        since, until, time_text, rest = utl_gd.parse_genre_args(rest)
        if ' '.join(rest).strip():
            await ScrobbleInfoFunctions.genre_artists(ctx, member, lfm_name, ' '.join(rest), since, until, time_text)
            return

        async with ctx.typing():
            result, tagged, considered = await asyncio.to_thread(ScrobbleInfoFunctions.genres_fetch, lfm_name, since, until)
        lines  = [f"`{i}.` **{utl_t.clean_text_escape_markdown(g)}** - *{p} plays* ({a} artist{'s' if a != 1 else ''})" for i, (g, p, a) in enumerate(result[:GENRE_LIST_MAX], start=1)]
        lines  = lines or [f"no genre information found for {'their' if member.id != ctx.author.id else 'your'} artists{' in this timeframe' if time_text else ''} {utl_g.emoji('disappointed')}"]
        header = f"{member.display_name}'s top genres{time_text}"
        footer = f"based on tags of {tagged} of {'their' if member.id != ctx.author.id else 'your'} top {considered} artists"
        await utl_d.embed_pages(ctx, header, utl_d.line_pages(lines, PAGE_LENGTH), member.colour, footer, True)



    def area_matching_artists(lfm_name: str, matches) -> list[tuple]:
        """(artist name, plays) of the user's artists whose areas match"""
        artists = utl_sc.user_artists(lfm_name, None, names=False)
        areas   = ScrobbleInfoFunctions.artist_areas([a[0] for a in artists])
        return ScrobbleInfoFunctions.named(lfm_name, [a for a in artists if a[0] in areas and matches(areas[a[0]])])



    def genre_matching_artists(lfm_name: str, genres: list[set], since=None, until=None) -> list[tuple]:
        """(artist name, plays) of the user's artists with a tag (of any source) containing each of the genres (their search_keys)
        names: as stored in info_artists (the user's own most scrobbled spelling would read nearly every play of these artists), else that spelling"""
        artists = utl_sc.user_artists(lfm_name, since, 0, until, False)
        sources = utl_gd.artist_genre_sources([a[0] for a in artists])
        matched = utl_gd.genre_matching_keys(sources, genres)
        artists = [a for a in artists if a[0] in matched]
        stored  = utl_m.stored_artist_names([a[0] for a in artists])
        return ScrobbleInfoFunctions.named(lfm_name, [(key, stored.get(key), plays) for key, _, plays in artists])



    async def genre_artists(ctx, member, lfm_name: str, genre_text: str, since, until, time_text: str) -> None:
        """the user's top artists with tags that contain the genre(s), e.g. 'metal' also matches 'metalcore' and 'death metal'
        (genre keys: spelling and aliases don't matter, e.g. 'post rock' finds 'post-rock', 'rnb' finds 'r&b', 'prog rock' finds 'progressive rock' and 'symphonic prog rock')"""
        problem = utl_gd.genre_problem(genre_text)
        if problem:
            await ctx.send(problem)
            return
        genres = utl_gd.genre_search(genre_text)

        async with ctx.typing():
            result = await asyncio.to_thread(ScrobbleInfoFunctions.genre_matching_artists, lfm_name, genres, since, until)
        lines  = [f"`{i}.` **{utl_m.shown_name(name)}** - *{plays} plays*" for i, (name, plays) in enumerate(result, start=1)]
        lines  = lines or [f"no artists with this genre found {utl_g.emoji('disappointed')}"]
        header = f"{member.display_name}'s top {utl_t.clean_text_escape_markdown(', '.join(utl_gd.genre_pieces(genre_text)))[:100]} artists{time_text}"
        footer = f"{len(result)} artists - {sum(x[1] for x in result)} plays (only artists with tag data, partial matches included)"
        await utl_d.embed_pages(ctx, header, utl_d.line_pages(lines, PAGE_LENGTH), member.colour, footer, True)



    async def artists_from(ctx, args: list[str]) -> None:
        member, lfm_name, rest = await utl_m.user_and_lfm(ctx, args)
        if lfm_name is None:
            return
        place = ' '.join(rest).strip()
        if not place:
            await ctx.send("Please specify a country or region.")
            return
        def words(text: str) -> list[str]:
            return ''.join(c if c.isalnum() else " " for c in text.lower()).split()

        place_words = words(place)
        place_code  = utl_geo.isocode(place)

        def matches(areas) -> bool:
            for area in areas:
                # whole words (e.g. 'Germany' in 'Berlin, Germany'), so 'US' doesn't match 'Australia' or 'UK' 'Ukraine'
                area_words = words(area)
                if place_words and any(area_words[i:i+len(place_words)] == place_words for i in range(len(area_words))):
                    return True
                if place_code != "ERROR" and len(place_code) == 2 and utl_geo.isocode(area) == place_code:
                    return True
            return False

        async with ctx.typing():
            result = await asyncio.to_thread(ScrobbleInfoFunctions.area_matching_artists, lfm_name, matches)
        flag   = utl_geo.flag(place)
        lines  = [f"`{i}.` **{utl_m.shown_name(name)}** - *{plays} plays*" for i, (name, plays) in enumerate(result, start=1)]
        lines  = lines or [f"no artists from there found {utl_g.emoji('disappointed')}"]
        header = f"{member.display_name}'s artists from {place[:100]} {flag}".strip()
        footer = f"{len(result)} artists - {sum(x[1] for x in result)} plays (only artists with known area)"
        await utl_d.embed_pages(ctx, header, utl_d.line_pages(lines, PAGE_LENGTH), member.colour, footer, True)

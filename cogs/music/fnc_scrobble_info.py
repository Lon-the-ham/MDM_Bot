import asyncio
import discord

from cogs.music.fnc_chart          import ChartFunctions      as fnc_ch
from cogs.music.fnc_whoknows       import WhoKnowsFunctions   as fnc_wk
from cogs.music.utl_caches         import CacheUtils          as utl_ca
from cogs.music.utl_genres         import GenreUtils          as utl_ge
from cogs.music.utl_genres         import SECONDARY_SUFFIX
from cogs.music.utl_metallum       import MetallumUtils       as utl_ma
from cogs.music.utl_music_info     import MusicInfoUtils      as utl_mi
from cogs.music.utl_music          import MusicUtils          as utl_m
from cogs.music.utl_music          import TAG_SEPARATOR, LFM_UNREACHABLE, LastfmKeyError, LastfmUnavailable
from cogs.music.utl_scrobbles      import ScrobbleUtils       as utl_sc
from cogs.music.utl_scrobbles      import FIRST_YEAR
from cogs.utils.utl_discord        import DiscordUtils        as utl_d
from cogs.utils.utl_general        import GeneralUtils        as utl_g
from cogs.utils.utl_geo            import GeoUtils            as utl_geo
from cogs.utils.utl_simple         import SimpleUtils         as utl_s
from cogs.utils.utl_trans          import TransformationUtils as utl_t
from cogs.utils.utl_time           import TIMEFRAMES, TIMEFRAME_NAMES
from cogs.utils.utl_time           import TimeUtils           as utl_tm

# INFO FROM THE SCROBBLE DATABASE: spellings, covers, artist info, genres and areas of the artists a user listens to

INFO_COLOUR      = 0x880000
PAGE_LENGTH      = 15
GENRE_ARTISTS    = 500  # top artists of a user considered for genres
GENRE_LIST_MAX   = 50
MIN_GENRE_LENGTH = 3    # letters and digits a searched genre needs (shorter ones would match almost every tag; every alias is longer, e.g. 'rnb')



class ScrobbleInfoFunctions():

    #########################################################################################################
    ##                                           utility                                                   ##
    #########################################################################################################


    def artist_areas(artist_keys: list[str]) -> dict:
        """artist_key -> areas from fm.db (musicbrainz + rym areas, artists without any area left out)"""
        conFm = utl_m.fm_connection()
        curFm = conFm.cursor()
        result = {}
        for i in range(0, len(artist_keys), 500):
            chunk = artist_keys[i:i+500]
            rows  = curFm.execute(f"SELECT artist_key, mb_area, rym_area FROM info_artists WHERE artist_key IN ({','.join('?' for _ in chunk)})", chunk).fetchall()
            for key, mb_area, rym_area in rows:
                areas = [str(a).strip() for a in [mb_area, rym_area] if a and str(a).strip()]
                if areas:
                    result[str(key)] = list(dict.fromkeys(result.get(str(key), []) + areas))
        return result



    def tag_cleaner():
        """function (artist name or None, rym, mb, spotify, lfm tag strings, Metal Archives tag string) -> {source: cleaned tags}, see artist_genre_sources
        (each distinct tag is checked only once per cleaner; source 'metallum' only with MA tags, and only if the host setting 'metallum data' is on)"""
        unwanted = utl_m.tag_bans()
        wanted   = {}
        use_ma   = utl_ma.data_enabled()

        def keep(tag: str) -> bool:
            if tag not in wanted:
                wanted[tag] = not utl_m.not_a_genre(tag) and not utl_m.is_unwanted(tag, unwanted)
            return wanted[tag]

        def clean(name, rym_tags, mb_tags, spotify_tags, lfm_tags, ma_tags=None, rym_secondary=None) -> dict:
            """rym_secondary: RYM's secondary genres of a release (source 'rym_secondary', only if given)"""
            lfm = utl_m.split_tags(lfm_tags)
            lfm = utl_mi.clean_lastfm_tags(name, lfm) if name else lfm
            found = {"rym": utl_m.split_tags(rym_tags), "musicbrainz": utl_m.split_tags(mb_tags), "spotify": utl_m.split_tags(spotify_tags), "lastfm": lfm}
            if use_ma and utl_m.split_tags(ma_tags):
                found["metallum"] = utl_m.split_tags(ma_tags)
            if rym_secondary is not None:
                found["rym" + SECONDARY_SUFFIX] = utl_m.split_tags(rym_secondary)
            return {source: [tag for tag in tags if keep(tag)] for source, tags in found.items()}
        return clean



    ARTIST_TAG_COLUMNS = "artist_key, artist_full, rym_tags, mb_tags, spotify_tags, lfm_tags, ma_tags"

    def artist_tags_of_rows(rows, fallback_names: dict = None) -> dict:
        """artist_key -> {source: cleaned tags} of info_artists rows (ARTIST_TAG_COLUMNS), several rows of one key (ambiguous artists) merged
        the last.fm own-name rule with the name stored in the row, else fallback_names (artist_key -> name, e.g. the scrobbled spelling)"""
        clean  = ScrobbleInfoFunctions.tag_cleaner()
        names  = fallback_names or {}
        result = {}
        for key, stored_name, *tags in rows:
            found  = clean(stored_name or names.get(str(key)), *tags)
            merged = result.setdefault(str(key), {source: [] for source in found})
            for source, kept in found.items():
                merged[source] = list(dict.fromkeys(merged.get(source, []) + kept)) # (a source only some rows have: 'metallum')
        return result



    def artist_genre_sources(artist_keys: list[str], fallback_names: dict = None) -> dict:
        """artist_key -> {source: cleaned tags ordered by relevance} of the sources rym, musicbrainz, spotify, lastfm and (only artists with MA tags) metallum (for utl_genres)
        cleaned: without unwanted (tag banned) tags and tags that aren't genres (utl_music.not_a_genre: 'r&b' is long enough, '2023' isn't a genre),
        last.fm tags also without the artist's own name (as stored in info_artists, else fallback_names: artist_key -> name)"""
        curFm = utl_m.fm_connection().cursor()
        def rows():
            for i in range(0, len(artist_keys), 500):
                chunk = artist_keys[i:i+500]
                yield from curFm.execute(f"SELECT {ScrobbleInfoFunctions.ARTIST_TAG_COLUMNS} FROM info_artists WHERE artist_key IN ({','.join('?' for _ in chunk)})", chunk).fetchall()
        return ScrobbleInfoFunctions.artist_tags_of_rows(rows(), fallback_names)



    def release_genre_sources(releases: list[tuple], fallback_names: dict = None) -> dict:
        """(artist_key, album_key) -> {source: cleaned tags ordered by relevance} of the releases' rows in info_releases (all editions merged),
        sources rym (primary genres), rym_secondary, musicbrainz and lastfm, cleaned like artist_genre_sources (own name: the artist name stored in the row, else fallback_names)
        (no spotify: spotify has no genres of releases, its column stays empty)
        releases without a row are left out"""
        wanted = {}
        for artist_key, album_key in releases:
            if artist_key and album_key:
                wanted.setdefault(str(artist_key), set()).add(str(album_key))
        conFm  = utl_m.fm_connection()
        curFm  = conFm.cursor()
        clean  = ScrobbleInfoFunctions.tag_cleaner()
        names  = fallback_names or {}
        result = {}
        artist_keys = list(wanted)
        for i in range(0, len(artist_keys), 500):
            chunk = artist_keys[i:i+500]
            rows  = curFm.execute(f"SELECT artist_key, album_key, artist_full, rym_tags_1, mb_tags, NULL, lfm_tags, rym_tags_2 FROM info_releases WHERE artist_key IN ({','.join('?' for _ in chunk)})", chunk).fetchall()
            for artist_key, album_key, artist_full, *tags in rows:
                artist_key, album_key = str(artist_key), str(album_key)
                if album_key not in wanted[artist_key]:
                    continue
                found  = clean(artist_full or names.get(artist_key), *tags[:4], rym_secondary=tags[4])
                merged = result.setdefault((artist_key, album_key), {source: [] for source in found})
                for source, kept in found.items():
                    merged[source] = list(dict.fromkeys(merged[source] + kept))
        return result



    def genre_pieces(genre_text: str) -> list[str]:
        """the genres of a text, separated by commas or semicolons (empty ones left out)"""
        return [g.strip() for g in genre_text.replace(";", ",").split(",") if utl_ge.normalise_tag(g, False)]



    def too_short(genre: str) -> bool:
        """whether a searched genre has fewer than MIN_GENRE_LENGTH letters and digits"""
        return len(utl_ge.normalise_tag(genre, False)) < MIN_GENRE_LENGTH



    def genre_search(genre_text: str) -> list[set]:
        """search keys (utl_genres.search_keys) of each genre of a text, several genres separated by commas or semicolons
        (too short ones left out: the commands answer with genre_problem before, this keeps a short one from matching every tag anyway)"""
        return [utl_ge.search_keys(g) for g in ScrobbleInfoFunctions.genre_pieces(genre_text) if not ScrobbleInfoFunctions.too_short(g)]



    def genre_problem(genre_text: str):
        """the answer if the genre text can't be searched (nothing given, a genre too short), else None"""
        pieces = ScrobbleInfoFunctions.genre_pieces(genre_text)
        if not pieces:
            return "Please specify a genre." if not genre_text.strip() else "Could not make sense of this genre."
        years = [w.removeprefix("--") for w in genre_text.split() if len(w.removeprefix("--")) == 4 and w.removeprefix("--").isdecimal()]
        if years: # (a year the timeframe options didn't take: outside the scrobble years, or within the genre words)
            return f"`{years[0]}` isn't a genre, and only years from {FIRST_YEAR} to now can be given as timeframe (as first or last word)."
        short = [g for g in pieces if ScrobbleInfoFunctions.too_short(g)]
        if short:
            return f"A genre needs at least {MIN_GENRE_LENGTH} letters or digits: `{utl_t.clean_text(short[0])[:50]}`"
        return None



    def genre_matching_keys(artist_tags: dict, genres: list[set]) -> set:
        """keys of the artists (artist_key -> {source: cleaned tags}) with a tag (any source) containing each of the genres (their search_keys)
        each distinct tag is matched only once (there are far fewer distinct tags than tags)"""
        distinct = {tag for source_tags in artist_tags.values() for tags in source_tags.values() for tag in tags}
        keys     = {tag: utl_ge.tag_keys(tag) for tag in distinct}
        matching = [{tag for tag in distinct if utl_ge.tag_matches(g, keys[tag])} for g in genres]
        result   = set()
        for key, source_tags in artist_tags.items():
            tags = {tag for tags in source_tags.values() for tag in tags}
            if tags and all(not tags.isdisjoint(m) for m in matching):
                result.add(key)
        return result



    def all_artist_tags() -> dict:
        """artist_key -> {source: cleaned tags} of all artists in info_artists (like artist_genre_sources)"""
        curFm = utl_m.fm_connection().cursor()
        return ScrobbleInfoFunctions.artist_tags_of_rows(curFm.execute(f"SELECT {ScrobbleInfoFunctions.ARTIST_TAG_COLUMNS} FROM info_artists WHERE artist_key != ''"))



    def genre_artist_keys(genres: list[set]) -> set:
        """artist keys of all artists in the database with tags that contain each of the genres (same matching as genre_matching_artists)
        from the genre tag index if the host setting 'genre caches' is on and it is built (see utl_caches), else from info_artists"""
        cached = utl_ca.genre_index_keys(genres)
        if cached is not None:
            return cached
        return ScrobbleInfoFunctions.genre_matching_keys(ScrobbleInfoFunctions.all_artist_tags(), genres)



    def user_artists(lfm_name: str, since, limit: int = 0, until=None, names: bool = True) -> list[tuple]:
        """(artist_key, artist name, plays) sorted by plays
        names False: name None (the spellings read a row of nearly every play, slow for heavy users: use named for the artists shown)"""
        conFm = utl_m.fm_connection()
        times, params = utl_sc.time_condition(since, until)
        query = f"SELECT artist_key, COUNT(*) FROM scrobbles WHERE lfm_name = ? AND artist_key != ''{times} GROUP BY artist_key ORDER BY COUNT(*) DESC" + (f" LIMIT {int(limit)}" if limit > 0 else "")
        rows  = conFm.cursor().execute(query, [lfm_name] + params).fetchall()
        if not names:
            return [(str(k), None, utl_s.force_integer(c)) for k, c in rows]
        spellings = utl_m.artist_spellings([row[0] for row in rows], [lfm_name])
        return [(str(k), spellings.get(k, str(k)), utl_s.force_integer(c)) for k, c in rows]



    def stored_artist_names(artist_keys: list[str]) -> dict:
        """artist_key -> name stored in info_artists (artists without a stored name left out)"""
        curFm  = utl_m.fm_connection().cursor()
        result = {}
        for i in range(0, len(artist_keys), 500):
            chunk = artist_keys[i:i+500]
            for key, name in curFm.execute(f"SELECT artist_key, artist_full FROM info_artists WHERE artist_key IN ({','.join('?' for _ in chunk)}) ORDER BY ambiguity_id", chunk).fetchall():
                if name and str(name).strip():
                    result.setdefault(str(key), str(name))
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
            target = await fnc_wk.find_target(ctx, ' '.join(rest), wk_type)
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



    async def cover(ctx, args: list[str]) -> None:
        """album without artist: the album of the artist with the most plays on this server (in DMs: your plays, then all users of this bot)"""
        async with ctx.typing():
            if ctx.guild:
                artist_from = [list(utl_m.server_lfm_members(ctx.guild, ["wk_banned"]))]
            else:
                accounts = utl_m.lfm_accounts()
                own = accounts.get(ctx.author.id)
                artist_from = ([[own[0]]] if own else []) + [[name for name, status in accounts.values() if not status.startswith("scrobble_banned")]]
            target = await fnc_wk.find_target(ctx, ' '.join(args), "album", artist_from)
            if target is None:
                return
        if "without artist" in target["type"]:
            await ctx.send(f"Could not find this album in the scrobbles {'of this server' if ctx.guild else 'of this bot'}. Please specify the album as `<artist> - <album>`.")
            return
        if not target["image"]:
            await ctx.send(f"`was unable to find an album cover (on last.fm or saved in the bot)` {utl_g.emoji('disappointed')}")
            return
        nsfw = await asyncio.to_thread(utl_m.is_nsfw, target["artist"], target["name"])
        await ctx.send(f"||{target['image']}||" if nsfw else target["image"])
        extra = "\n`(cover is marked as NSFW)`" if nsfw else ""
        await ctx.send(embed=discord.Embed(description=f"{utl_t.clean_text_escape_markdown(target['artist'])} - {utl_t.clean_text_escape_markdown(target['name'])}{extra}", color=INFO_COLOUR))



    #########################################################################################################
    ##                                           artist info                                               ##
    #########################################################################################################


    def server_artist_stats(server, artist_key: str) -> tuple[int, int]:
        """(listeners, plays) among server members"""
        ranking = utl_m.server_ranking(server, artist_key)
        return len(ranking), sum(x[2] for x in ranking)



    async def artist_info(ctx, args: list[str]) -> None:
        async with ctx.typing():
            target = await fnc_wk.find_target(ctx, ' '.join(args), "artist", fetch_tags=False) # (artist.getInfo below saves the tags)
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
                image = await asyncio.to_thread(fnc_ch.spotify_artist_image, target["artist"])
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


    def parse_genre_args(args: list[str]):
        """(since, until, timeframe text, genre words) from the arguments of the genre command
        a timeframe word (month, year, ...) or a specific year is only recognised as first or last word, single letters only if they are the only word
        with two preceding hyphens (--m, --year, --2021) they are recognised anywhere"""
        now = utl_s.utcnow()
        flagged = [i for i, a in enumerate(args) if a.startswith("--") and (a[2:].lower() in TIMEFRAMES or (len(a) == 6 and a[2:].isdecimal()))]
        for i in (flagged[:1] or ([len(args) - 1, 0] if args else [])):
            word = args[i].lower().removeprefix("--")
            rest = args[:i] + args[i+1:]
            if word in TIMEFRAMES and (len(word) > 1 or len(args) == 1 or args[i].startswith("--")):
                timelength = TIMEFRAMES[word]
                if timelength is None:
                    return None, None, " (all time)", rest
                return now - timelength, None, f" ({TIMEFRAME_NAMES[timelength]})", rest
            year = utl_sc.calendar_year(word) # (the same years as the plays commands: FIRST_YEAR up to now)
            if year is not None:
                since, until = utl_tm.year_bounds(year, now)
                return since, until, f" ({year})", rest
        return None, None, "", args



    def genres_fetch(lfm_name: str, since, until=None) -> tuple[list[tuple], int, int]:
        """(genre, plays, artists) sorted by plays, number of artists with tags, number of artists considered"""
        artists = ScrobbleInfoFunctions.user_artists(lfm_name, since, GENRE_ARTISTS, until, False)
        tags    = ScrobbleInfoFunctions.artist_genre_sources([a[0] for a in artists])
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
        since, until, time_text, rest = ScrobbleInfoFunctions.parse_genre_args(rest)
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
        artists = ScrobbleInfoFunctions.user_artists(lfm_name, None, names=False)
        areas   = ScrobbleInfoFunctions.artist_areas([a[0] for a in artists])
        return ScrobbleInfoFunctions.named(lfm_name, [a for a in artists if a[0] in areas and matches(areas[a[0]])])



    def genre_matching_artists(lfm_name: str, genres: list[set], since=None, until=None) -> list[tuple]:
        """(artist name, plays) of the user's artists with a tag (of any source) containing each of the genres (their search_keys)
        names: as stored in info_artists (the user's own most scrobbled spelling would read nearly every play of these artists), else that spelling"""
        artists = ScrobbleInfoFunctions.user_artists(lfm_name, since, 0, until, False)
        sources = ScrobbleInfoFunctions.artist_genre_sources([a[0] for a in artists])
        matched = ScrobbleInfoFunctions.genre_matching_keys(sources, genres)
        artists = [a for a in artists if a[0] in matched]
        stored  = ScrobbleInfoFunctions.stored_artist_names([a[0] for a in artists])
        return ScrobbleInfoFunctions.named(lfm_name, [(key, stored.get(key), plays) for key, _, plays in artists])



    async def genre_artists(ctx, member, lfm_name: str, genre_text: str, since, until, time_text: str) -> None:
        """the user's top artists with tags that contain the genre(s), e.g. 'metal' also matches 'metalcore' and 'death metal'
        (genre keys: spelling and aliases don't matter, e.g. 'post rock' finds 'post-rock', 'rnb' finds 'r&b', 'prog rock' finds 'progressive rock' and 'symphonic prog rock')"""
        problem = ScrobbleInfoFunctions.genre_problem(genre_text)
        if problem:
            await ctx.send(problem)
            return
        genres = ScrobbleInfoFunctions.genre_search(genre_text)

        async with ctx.typing():
            result = await asyncio.to_thread(ScrobbleInfoFunctions.genre_matching_artists, lfm_name, genres, since, until)
        lines  = [f"`{i}.` **{utl_m.shown_name(name)}** - *{plays} plays*" for i, (name, plays) in enumerate(result, start=1)]
        lines  = lines or [f"no artists with this genre found {utl_g.emoji('disappointed')}"]
        header = f"{member.display_name}'s top {utl_t.clean_text_escape_markdown(', '.join(ScrobbleInfoFunctions.genre_pieces(genre_text)))[:100]} artists{time_text}"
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

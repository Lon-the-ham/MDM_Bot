import asyncio
import re

from urllib.parse import urlparse

from cogs.music.utl_crowns        import CrownUtils          as utl_cr
from cogs.music.utl_current_track import CurrentTrackUtils   as utl_ct
from cogs.music.utl_music         import MusicUtils          as utl_m
from cogs.music.utl_nsfw          import NsfwUtils           as utl_ns
from cogs.music.utl_scrobbles     import ScrobbleUtils       as utl_sc
from cogs.utils.utl_discord       import DiscordUtils        as utl_d
from cogs.utils.utl_general       import GeneralUtils        as utl_g
from cogs.utils.utl_simple        import SimpleUtils         as utl_s
from cogs.utils.utl_trans         import TransformationUtils as utl_t

# BOT-WIDE MUSIC DATA MANAGEMENT: NSFW covers, artist aliases (name redirects) and custom artist/album images
# all of it lives in databases/music/fm.db and applies to every server

IMAGE_LINK_LENGTH = 2048 # (Discord's limit for links in embeds)
IMPORT_MAX_LINES  = 10000
IMPORT_EXAMPLES   = 5 # shown names of imported images no one has scrobbled

# -nsfwcheck (10 albums need to fit into the 4,096 characters of a page)
NSFW_COLOUR      = 0x880000
NSFW_PAGE_LENGTH = 10
NSFW_NAME_LENGTH = 60
NSFW_LINK_LENGTH = 220
NSFW_BUILD_LOCK  = asyncio.Lock() # (the table is only built once)

# tag stats (-tagstats): per info table the saved data (field -> service -> SQL condition 'has it'), services without such a column are left out
def has_text(*columns: str) -> str:
    return "(" + " OR ".join(f"TRIM(COALESCE({column}, '')) != ''" for column in columns) + ")"

def has_number(column: str) -> str:
    return f"(COALESCE({column}, 0) > 0)"

RYM_REAL_COVER = "(COALESCE(rym_cover, '') LIKE '%/i/%' AND rym_cover NOT LIKE '%/img/%')" # (same rule as utl_m.is_rym_placeholder: RYM's stand-in images don't count)

INFO_STAT_SERVICES = ["last.fm", "MusicBrainz", "RYM", "Spotify", "Metallum", "custom", "any"] # (custom: images set by mods, any: at least one of them)
INFO_STAT_COLUMNS  = {
    "artists": {"tags":   {"last.fm": has_text("lfm_tags"), "MusicBrainz": has_text("mb_tags"), "RYM": has_text("rym_tags"), "Spotify": has_text("spotify_tags"), "Metallum": has_text("ma_tags")},
                "image":  {"last.fm": has_text("lfm_image"), "Spotify": has_text("spotify_image")}},
    "albums":  {"tags":   {"last.fm": has_text("lfm_tags"), "MusicBrainz": has_text("mb_tags"), "RYM": has_text("rym_tags_1", "rym_tags_2"), "Spotify": has_text("spotify_tags")},
                "cover":  {"last.fm": has_text("lfm_cover"), "RYM": RYM_REAL_COVER, "Spotify": has_text("spotify_cover")}},
    "tracks":  {"tags":   {"last.fm": has_text("lfm_tags")},
                "length": {"last.fm": has_number("lfm_duration_sec"), "MusicBrainz": has_number("mb_duration_sec"), "RYM": has_number("rym_duration_sec"), "Spotify": has_number("spotify_duration_ms")}},
}
INFO_STAT_TABLES   = {"artists": ("info_artists", ["artist_key"]), "albums": ("info_releases", ["artist_key", "album_key"]), "tracks": ("info_tracks", ["artist_key", "track_key"])}
INFO_STAT_CUSTOM   = {"image": "COALESCE(album_key, '') = ''", "cover": "COALESCE(album_key, '') != ''"} # fields with custom images (custom_images rows of artists or albums)



class ScrobbleAdminFunctions():

    #########################################################################################################
    ##                                           utility                                                   ##
    #########################################################################################################


    def code(text: str) -> str:
        return f"`{utl_t.clean_text(text)}`"



    #########################################################################################################
    ##                                            info stats                                               ##
    #########################################################################################################


    def info_stats() -> dict:
        """kind ('artists', 'albums', 'tracks') -> {'scrobbled': distinct ones in the scrobbles, 'without info': of those without info row (None for tracks),
        'info': info entries, 'fields': {field ('tags', 'image', 'cover', 'length'): {service: number of scrobbled ones with it}}, 'tried': scrobbled ones already looked up (see info_tried)}: one entry per key (album editions and
        ambiguous artists merged), tracks per artist and track name (album rows of info_tracks without track left out), 'any' also with the custom images"""
        conFm  = utl_m.fm_connection() # (a new connection: the temp tables below are only on it)
        result = {}
        try:
            # one pass over the scrobbles for all three kinds (instead of one sorting pass each): their distinct artist/album/track combinations
            conFm.execute("CREATE TEMP TABLE stat_scrobbled AS SELECT DISTINCT artist_key, album_key, track_key FROM scrobbles WHERE artist_key != ''")
            for kind, (table, keys) in INFO_STAT_TABLES.items():
                key_list = ', '.join(keys)
                filled   = ' AND '.join(f"{key} != ''" for key in keys)
                # one pass over the info table: per entry (key) and field/service whether it has it, and per field whether any service has it
                pairs    = [(field, service, condition) for field, services in INFO_STAT_COLUMNS[kind].items() for service, condition in services.items()]
                columns  = [f"MAX({condition}) AS c{i}" for i, (_, _, condition) in enumerate(pairs)]
                columns += [f"MAX({' OR '.join(services.values())}) AS any_{field}" for field, services in INFO_STAT_COLUMNS[kind].items()]
                conFm.execute("DROP TABLE IF EXISTS stat_info")
                conFm.execute(f"CREATE TEMP TABLE stat_info AS SELECT {key_list}, {', '.join(columns)} FROM {table} WHERE {filled} GROUP BY {key_list}")
                scrobbled = f"SELECT DISTINCT {key_list} FROM stat_scrobbled WHERE {filled}"
                count     = conFm.execute(f"SELECT COUNT(*) FROM ({scrobbled})").fetchone()[0]
                without   = None if kind == "tracks" else conFm.execute(f"SELECT COUNT(*) FROM ({scrobbled} EXCEPT SELECT {key_list} FROM stat_info)").fetchone()[0]
                info      = conFm.execute("SELECT COUNT(*) FROM stat_info").fetchone()[0]
                # the numbers per service only count scrobbled ones (album lookups also save the tracks nobody played)
                conFm.execute(f"DELETE FROM stat_info WHERE ({key_list}) NOT IN ({scrobbled})")
                row       = conFm.execute(f"SELECT {', '.join(f'SUM(c{i})' for i in range(len(pairs)))} FROM stat_info").fetchone()
                fields    = {field: {} for field in INFO_STAT_COLUMNS[kind]}
                for i, (field, service, _) in enumerate(pairs):
                    fields[field][service] = row[i] or 0
                # any source (custom images also of entries without info row)
                for field in INFO_STAT_COLUMNS[kind]:
                    query = f"SELECT {key_list} FROM stat_info WHERE any_{field}"
                    if field in INFO_STAT_CUSTOM:
                        custom = f"SELECT DISTINCT {key_list} FROM custom_images WHERE {filled} AND {INFO_STAT_CUSTOM[field]} AND ({key_list}) IN ({scrobbled})"
                        fields[field]["custom"] = conFm.execute(f"SELECT COUNT(*) FROM ({custom})").fetchone()[0]
                        query += f" UNION {custom}"
                    fields[field]["any"] = conFm.execute(f"SELECT COUNT(*) FROM ({query})").fetchone()[0]
                result[kind] = {"scrobbled": count or 0, "without info": without, "info": info, "fields": fields, "tried": ScrobbleAdminFunctions.info_tried(conFm, kind, scrobbled)}
        finally:
            conFm.close()
        return result



    def info_tried(conFm, kind: str, scrobbled: str) -> int:
        """of the scrobbled ones (scrobbled: their query on stat_scrobbled) how many the lookups already tried, whatever they found:
        artists and albums with an update time of any service's tags, tracks whose album's track list was looked up (marker row) or that have a track row"""
        if kind == "tracks":
            looked_up = f"""SELECT DISTINCT artist_key, track_key FROM stat_scrobbled WHERE artist_key != '' AND track_key != ''
                            AND (artist_key, album_key) IN (SELECT artist_key, album_key FROM info_tracks WHERE track_key = '')
                            UNION SELECT artist_key, track_key FROM info_tracks WHERE artist_key != '' AND track_key != ''"""
            return conFm.execute(f"SELECT COUNT(*) FROM ({scrobbled} INTERSECT SELECT * FROM ({looked_up}))").fetchone()[0] # (own subquery: INTERSECT and UNION are done from left to right)
        table, keys = INFO_STAT_TABLES[kind]
        columns     = [str(column[1]) for column in conFm.execute(f"PRAGMA table_info({table})").fetchall() if "tags" in str(column[1]) and str(column[1]).endswith("_updated")]
        if not columns:
            return 0
        tried = f"SELECT {', '.join(keys)} FROM {table} WHERE {' OR '.join(f'COALESCE({column}, 0) > 0' for column in columns)}"
        return conFm.execute(f"SELECT COUNT(*) FROM ({scrobbled} INTERSECT {tried})").fetchone()[0]



    def info_stats_text(stats: dict) -> str:
        """the stats as text: per kind the counts and a table with a row per service and per field the number and the share of the scrobbled ones
        (services with no such data for any field of the kind are left out, e.g. custom for tracks)"""
        number  = lambda value: "–" if value is None else f"{value:,}"
        percent = lambda value, total: "–" if value is None else f"{100 * value / total:.1f}%" if total else "–"
        parts   = []
        for kind, entry in stats.items():
            line = f"**{kind.capitalize()}**: {number(entry['scrobbled'])} in the scrobbles, {number(entry['info'])} with info entry"
            if entry["without info"] is not None:
                line += f" ({number(entry['without info'])} scrobbled ones without)"
            fields = entry["fields"]
            rows   = [["source"] + [text for field in fields for text in (field, "share")]]
            for service in INFO_STAT_SERVICES:
                values = [fields[field].get(service) for field in fields]
                if all(value is None for value in values):
                    continue
                rows.append([service] + [text for value in values for text in (number(value), percent(value, entry["scrobbled"]))])
            widths = [max(len(row[i]) for row in rows) for i in range(len(rows[0]))]
            table  = '\n'.join(row[0].ljust(widths[0]) + ''.join("  " + row[i].rjust(widths[i]) for i in range(1, len(row))) for row in rows)
            parts.append(f"{line}\n```\n{table}\n```")
        tried = [f"{name} {number(stats[kind].get('tried'))} ({percent(stats[kind].get('tried'), stats[kind]['scrobbled'])})"
                 for kind, name in [("artists", "artist tags"), ("albums", "album tags"), ("tracks", "track lengths")] if kind in stats]
        if tried:
            parts.append(f"-# lookups tried: {', '.join(tried)}")
        return '\n'.join(parts)



    async def show_info_stats(ctx) -> None:
        """how many artists, albums and tracks are in the scrobbles and info tables and how many of them have tags, images, covers or lengths of each service"""
        async with ctx.typing():
            stats = await asyncio.to_thread(ScrobbleAdminFunctions.info_stats)
        await ctx.send(ScrobbleAdminFunctions.info_stats_text(stats)[:2000])



    #########################################################################################################
    ##                                               NSFW                                                  ##
    #########################################################################################################


    def mark_nsfw(artist: str, album: str, nsfw: bool, author: str) -> bool:
        """marks (or unmarks) an album cover, False if it already is (or isn't) marked"""
        artist_key, album_key = utl_m.artist_key(artist), utl_m.album_key(album)
        conFm = utl_m.fm_connection()
        if nsfw:
            changed = conFm.execute("INSERT INTO nsfw_releases SELECT ?,?,?,?,?,? WHERE NOT EXISTS (SELECT 1 FROM nsfw_releases WHERE artist_key = ? AND album_key = ?)",
                                    (artist_key, album_key, artist, album, f"by {author}", utl_s.utcnow(), artist_key, album_key)).rowcount > 0
        else:
            changed = conFm.execute("DELETE FROM nsfw_releases WHERE artist_key = ? AND album_key = ?", (artist_key, album_key)).rowcount > 0
        conFm.commit()
        return changed



    def not_scrobbled(names: list[tuple[str, str]]) -> list[tuple[str, str]]:
        """those of the (artist, album or '') no one has scrobbled"""
        curFm, missing = utl_m.fm_connection().cursor(), []
        for artist, album in names:
            condition, params = ("artist_key = ? AND album_key = ?", (utl_m.artist_key(artist), utl_m.album_key(album))) if album else ("artist_key = ?", (utl_m.artist_key(artist),))
            if curFm.execute(f"SELECT 1 FROM scrobbles WHERE {condition} LIMIT 1", params).fetchone() is None:
                missing.append((artist, album))
        return missing



    async def set_nsfw(ctx, text: str, nsfw: bool) -> None:
        """marks (or unmarks) semicolon-separated 'artist - album' pairs"""
        emoji     = utl_g.emoji("nsfw" if nsfw else "sfw")
        arguments = [a.strip() for a in text.split(";") if a.strip()]
        if not arguments:
            await ctx.send("Command needs `artist - album` as argument (several separated by semicolons).")
        for argument in arguments:
            pair = utl_m.split_pair(argument)
            if pair is None:
                await ctx.send(f"Error with {ScrobbleAdminFunctions.code(argument)}: Command needs hyphen-separated `artist - album` arguments.")
                continue
            artist, album = pair
            shown   = ScrobbleAdminFunctions.code(f"{artist} - {album}")
            changed = await asyncio.to_thread(ScrobbleAdminFunctions.mark_nsfw, artist, album, nsfw, ctx.author.name)
            if nsfw:
                note = "\n(Note: no one has scrobbled this album, check the spelling.)" if await asyncio.to_thread(ScrobbleAdminFunctions.not_scrobbled, [(artist, album)]) else ""
                await ctx.send((f"Successfully marked the {shown} album cover as NSFW. {emoji}" if changed else f"{shown} album cover already marked as NSFW. {emoji}") + note)
            else:
                await ctx.send(f"Successfully set the {shown} album cover to SFW. {emoji}" if changed else f"{shown} album cover is not marked as NSFW. No action taken. {emoji}")



    def nsfw_line(number: int, artist: str, album: str, plays: int, cover: str) -> str:
        """entry of the list, linked to the cover (or the album on last.fm), so the picture itself isn't shown"""
        link   = cover or utl_ct.lfm_link(artist, album=album)
        escape = utl_t.escape_link_text if len(link) <= NSFW_LINK_LENGTH else utl_t.clean_text_escape_markdown
        name   = " - ".join(escape(utl_s.shorten(x, NSFW_NAME_LENGTH)) for x in [artist, album])
        return f"`{number}.` " + (f"[{name}]({link})" if len(link) <= NSFW_LINK_LENGTH else name) + f" - {plays:,} play{'' if plays == 1 else 's'}"



    async def nsfw_check(ctx, args: list[str]) -> None:
        """albums blocked on RYM that mods haven't decided on yet, 'mark' or 'dismiss' with their numbers (the first call creates the table)"""
        action, numbers = args[0].lower() if args else "", args[1:]
        if args and (action not in ["mark", "dismiss"] or not numbers or not all(n.isdecimal() for n in numbers)):
            await ctx.send(f"Use `{ctx.bot.prfx}nsfwcheck` for the list, `{ctx.bot.prfx}nsfwcheck mark <numbers>` or `{ctx.bot.prfx}nsfwcheck dismiss <numbers>`.")
            return

        async with ctx.typing(), NSFW_BUILD_LOCK:
            if not await asyncio.to_thread(lambda: utl_ns.has_table(utl_m.fm_connection())):
                await ctx.send("Collecting the albums with covers blocked on RateYourMusic, this is only needed once and can take a few minutes...")
                await asyncio.to_thread(utl_ns.build)
                if args: # (no one has seen the numbers yet)
                    await ctx.send(f"Nothing {'marked' if action == 'mark' else 'dismissed'}, the list was only created now. Check the numbers with `{ctx.bot.prfx}nsfwcheck` first.")
                    return
            suggestions = await asyncio.to_thread(utl_ns.open_suggestions)

        if not args:
            if not suggestions:
                await ctx.send("There are no undecided albums with covers blocked on RateYourMusic.")
                return
            lines  = [ScrobbleAdminFunctions.nsfw_line(number, *entry) for number, entry in suggestions.items()]
            footer = f"{len(lines):,} albums blocked on RYM - {ctx.bot.prfx}nsfwcheck mark/dismiss <numbers>"
            await utl_d.embed_pages(ctx, "Possibly NSFW album covers", utl_d.line_pages(lines, NSFW_PAGE_LENGTH), NSFW_COLOUR, footer, True)
            return

        numbers = list(dict.fromkeys(int(n) for n in numbers))
        chosen  = [n for n in numbers if n in suggestions]
        unknown = [str(n) for n in numbers if n not in suggestions]
        if action == "mark":
            for n in chosen:
                await asyncio.to_thread(ScrobbleAdminFunctions.mark_nsfw, *suggestions[n][:2], True, ctx.author.name)
        else:
            await asyncio.to_thread(utl_ns.dismiss, chosen, ctx.author.name)
        lines = [f"{'Marked as NSFW' if action == 'mark' else 'Dismissed'}:"] + [f"`{n}.` {ScrobbleAdminFunctions.code(' - '.join(suggestions[n][:2]))}" for n in chosen] if chosen else []
        if unknown:
            lines.append(f"Not on the list (anymore): {', '.join(unknown)}")
        await ctx.send(utl_s.shorten('\n'.join(lines), 2000))



    #########################################################################################################
    ##                                             aliases                                                 ##
    #########################################################################################################


    def alias_key(name: str) -> str:
        """artist key of a name without applying aliases"""
        return utl_m.compact_name(name.strip(), "artist")



    def check_and_add_alias(alias_name: str, artist_name: str, author: str) -> tuple[bool, str]:
        """(added, message) for an alias rule alias -> artist"""
        alias, artist = ScrobbleAdminFunctions.alias_key(alias_name), ScrobbleAdminFunctions.alias_key(artist_name)
        rule = f"```{alias} ➡️ {artist}```"
        if alias == "" or artist == "":
            return False, f"🔴 Error with {ScrobbleAdminFunctions.code(alias_name + ', ' + artist_name)}: Cannot use artist/alias without alphanumerals."
        if alias == artist:
            return False, f"🟡 Note: Conversion rule {rule}won't do anything. No action taken."

        conFm = utl_m.fm_connection()
        curFm = conFm.cursor()
        existing = curFm.execute("SELECT artist_key FROM namealias_artists WHERE artist_alias = ?", (alias,)).fetchone()
        if existing is not None and existing[0] == artist:
            return False, f"🟡 Note: The conversion rule {rule}already exists in the database. No action taken."
        if existing is not None:
            return False, f"🔴 Error: The conversion rule ```{alias} ➡️ {existing[0]}```already exists in the database. You cannot redirect one alias to multiple names."
        target_is_alias = curFm.execute("SELECT artist_key FROM namealias_artists WHERE artist_alias = ?", (artist,)).fetchone()
        if target_is_alias is not None:
            return False, f"🔴 Error: An alias conversion rule ```{artist} ➡️ {target_is_alias[0]}```already exists in the database, and is in conflict with converting `{alias}` to `{artist}`. Redirect to `{target_is_alias[0]}` instead."
        alias_is_target = curFm.execute("SELECT artist_alias FROM namealias_artists WHERE artist_key = ?", (alias,)).fetchone()
        if alias_is_target is not None:
            return False, f"🔴 Error: An alias conversion rule ```{alias_is_target[0]} ➡️ {alias}```already exists in the database, and is in conflict with converting `{alias}` to `{artist}`. Remove it first."

        curFm.execute("INSERT INTO namealias_artists VALUES (?,?,?,?,?)", (alias, artist, 0, f"by {author}", utl_s.utcnow()))
        conFm.commit()
        return True, f"🟢 Successfully added alias conversion rule{rule}"



    def apply_alias_changes(artist_keys: list[str]) -> tuple[int, int]:
        """rekeys the affected scrobbles and the other artist based data (info, custom images, NSFW marks) and cleans up the crowns
        returns (changed scrobbles, changed crowns)"""
        if not artist_keys:
            return 0, 0
        keys = list(dict.fromkeys(artist_keys))
        _, changed = utl_sc.rekey_scrobbles(None, keys)
        utl_sc.rekey_artist_tables(keys)
        return changed, utl_cr.clean_up_crowns()



    async def run_blocking_alias_action(ctx, action) -> None:
        """runs an alias action while the scrobble update pipe is blocked"""
        if not await utl_sc.acquire_pipe(ctx, f"mod action by {ctx.author.name}", "alias changes", 15):
            return
        try:
            async with ctx.typing():
                await action()
        finally:
            utl_sc.unblock_update()



    async def add_aliases(ctx, pairs: list[tuple[str, str]]) -> None:
        async def action():
            changed_keys = []
            messages     = []
            for alias_name, artist_name in pairs:
                added, message = await asyncio.to_thread(ScrobbleAdminFunctions.check_and_add_alias, alias_name, artist_name, ctx.author.name)
                messages.append(message)
                if added:
                    changed_keys += [ScrobbleAdminFunctions.alias_key(alias_name), ScrobbleAdminFunctions.alias_key(artist_name)]
            if len(messages) <= 10:
                for message in messages:
                    await ctx.send(message[:2000])
            else:
                added = sum(1 for m in messages if m.startswith("🟢"))
                await ctx.send(f"Added {added} of {len(messages)} alias rules ({len(messages) - added} skipped because of conflicts, duplicates or invalid names).")
            if changed_keys:
                scrobbles, crowns = await asyncio.to_thread(ScrobbleAdminFunctions.apply_alias_changes, changed_keys)
                await ctx.send(f"Adjusted {scrobbles} scrobbles" + (f" and {crowns} crown entries" if crowns else "") + ".")
        await ScrobbleAdminFunctions.run_blocking_alias_action(ctx, action)



    async def add_alias(ctx, text: str) -> None:
        """'alias, official name' pairs separated by semicolons"""
        pairs = []
        for pair in [p.strip() for p in text.split(";") if p.strip()]:
            if pair.count(",") != 1:
                await ctx.send(f"🔴 Error with arg {ScrobbleAdminFunctions.code(pair)}. " + ("No comma to separate alias from official name." if "," not in pair else "Too many commas."))
                continue
            alias_name, artist_name = pair.split(",")
            pairs.append((alias_name, artist_name))
        if pairs:
            await ScrobbleAdminFunctions.add_aliases(ctx, pairs)



    def delete_alias_rules(names: list[str]) -> tuple[list[str], list[str]]:
        """removes the redirects from and to the names, returns (removed rules as text, artist keys of both sides)"""
        conFm = utl_m.fm_connection()
        curFm = conFm.cursor()
        removed, keys = [], []
        for name in names:
            key  = ScrobbleAdminFunctions.alias_key(name)
            rows = curFm.execute("SELECT artist_alias, artist_key FROM namealias_artists WHERE artist_alias = ? OR artist_key = ?", (key, key)).fetchall()
            for alias, artist in rows:
                removed.append(f"{alias} ➡️ {artist}")
                keys += [str(alias), str(artist)]
            curFm.execute("DELETE FROM namealias_artists WHERE artist_alias = ? OR artist_key = ?", (key, key))
        conFm.commit()
        return removed, keys



    async def remove_alias(ctx, text: str) -> None:
        """removes the redirects from and to the given names (separated by semicolons)"""
        names = [n.strip() for n in text.split(";") if n.strip()]
        if not names:
            await ctx.send("Please specify an alias or artist name.")
            return

        async def action():
            removed, keys = await asyncio.to_thread(ScrobbleAdminFunctions.delete_alias_rules, names)
            if not removed:
                await ctx.send("No matching alias or name found. Nothing to remove.")
                return
            scrobbles, crowns = await asyncio.to_thread(ScrobbleAdminFunctions.apply_alias_changes, keys)
            text = f"Removed alias rules:```{chr(10).join(removed)[:1800]}```Adjusted {scrobbles} scrobbles" + (f" and {crowns} crown entries" if crowns else "") + "."
            await utl_d.safe_reply(ctx, text)
        await ScrobbleAdminFunctions.run_blocking_alias_action(ctx, action)



    async def show_alias(ctx, text: str) -> None:
        if not text.strip():
            await ctx.send("Use this command with an artist name to check for aliases beyond alphanumerical matching.")
            return
        key     = ScrobbleAdminFunctions.alias_key(text)
        target  = utl_m.artist_alias(key)
        conFm   = utl_m.fm_connection()
        aliases = sorted(str(r[0]) for r in conFm.cursor().execute("SELECT artist_alias FROM namealias_artists WHERE artist_key = ?", (key,)).fetchall())
        lines = []
        if target != key:
            lines.append(f"`{key}` will be redirected to: `{target}`")
        if aliases:
            lines.append(f"Artist names that will be redirected to `{key}`: " + ', '.join(f"`{a}`" for a in aliases))
        await ctx.send('\n\n'.join(lines)[:2000] if lines else "No alias/redirect matches found.")



    async def export_alias(ctx, args: list[str]) -> None:
        fileformat = utl_d.table_format(args)
        if fileformat is None:
            await ctx.send("Error: Unknown file format. Use `txt` or `csv`.")
            return
        conFm = utl_m.fm_connection()
        rows  = [[str(a), str(k)] for a, k in conFm.cursor().execute("SELECT artist_alias, artist_key FROM namealias_artists ORDER BY artist_key, artist_alias").fetchall()]
        await ctx.send(f"Here is your alias export as {utl_d.table_format_text(fileformat)}-file! {utl_g.emoji('excited')}", file=utl_d.table_file(rows, fileformat, "alias_export"))



    async def import_alias(ctx) -> None:
        rows = await utl_d.read_table_attachment(ctx, IMPORT_MAX_LINES, 2)
        if rows is None:
            return
        pairs = [(row[0], row[1]) for row in rows if row[0] and row[1]]
        if not pairs:
            await ctx.send("No alias pairs found in the file.")
            return
        await ScrobbleAdminFunctions.add_aliases(ctx, pairs)



    #########################################################################################################
    ##                                          custom images                                              ##
    #########################################################################################################


    def parse_image_name(text: str):
        """(artist, album or '') from 'artist', 'artist;' (an artist with ' - ' in the name), 'artist; album' (the album may contain semicolons) or 'artist - album', None if invalid"""
        parts = [p.strip("; ") for p in text.split(";", 1)]
        if len(parts) == 1 and " - " in parts[0] and not parts[0].endswith(" - Topic"): # (' - Topic' belongs to the artist)
            parts = list(utl_m.split_pair(parts[0]) or parts)
        if not parts[0]:
            return None
        return parts[0], (parts[1] if len(parts) == 2 else "")



    def image_link(text: str) -> str:
        """the link without <>, '' if Discord couldn't use it (it refuses the whole message then)"""
        url = text.strip().removeprefix("<").removesuffix(">")
        try:
            parsed = urlparse(url)
            valid  = parsed.scheme in ["http", "https"] and re.fullmatch(r"([\w-]+\.)+[\w-]+", parsed.hostname or "") and parsed.port != 0
        except ValueError: # (also if the port isn't a number)
            return ""
        return parsed.geturl() if valid and len(url) <= IMAGE_LINK_LENGTH and url.isprintable() and not re.search(r"[\s<>]", url) else "" # (isprintable: no invisible characters)



    def parse_image_arguments(text: str):
        """(artist, album or '', link or '' if unusable) from a name (see parse_image_name) and a link, with or without semicolon in between, None if invalid"""
        start = re.search(r"<?https?://", text, re.I) # (everything from here on is the link, it may contain semicolons)
        if start is None:
            return None
        name = ScrobbleAdminFunctions.parse_image_name(text[:start.start()].strip().removesuffix(";").strip())
        return name and (*name, ScrobbleAdminFunctions.image_link(text[start.start():]))



    def image_keys(artist: str, album: str) -> tuple[str, str]:
        return utl_m.artist_key(artist), (utl_m.album_key(album) if album else "")



    def save_images(images: list[tuple[str, str, str]], author: str) -> tuple[int, list[tuple[str, str]]]:
        """(number of saved images, (artist, album) of those that didn't replace one) of (artist, album or '', link), the last one of each artist or album counts"""
        entries = {ScrobbleAdminFunctions.image_keys(artist, album): (url, artist, album) for artist, album, url in images}
        conFm   = utl_m.fm_connection()
        curFm   = conFm.cursor()
        added   = []
        for keys, values in entries.items():
            if not utl_m.delete_custom_image(curFm, *keys):
                added.append(values[1:])
            curFm.execute("INSERT INTO custom_images VALUES (?,?,?,?,?,?,?)", (*keys, *values, f"by {author}", utl_s.utcnow()))
        conFm.commit()
        return len(entries), added



    async def set_image(ctx, text: str) -> None:
        parsed = ScrobbleAdminFunctions.parse_image_arguments(text)
        if parsed is None:
            await utl_d.safe_reply(ctx, "This command needs a name and a link (starting with `https://`), separated by semicolons: `artist; link` for an artist image, `artist; album; link` for an album image.")
            return
        artist, album, url = parsed
        if not url:
            await utl_d.safe_reply(ctx, "This link can't be used. It has to be the last argument and complete, without spaces or invisible characters.")
            return
        problem = await utl_m.image_problem(url)
        if problem in ["gone", "no image"]:
            await utl_d.safe_reply(ctx, "This link is broken: the site says that there is no such image." if problem == "gone" else "This link leads to something else than an image Discord can show, e.g. a web page. Use the address of the image itself.")
            return
        _, added = await asyncio.to_thread(ScrobbleAdminFunctions.save_images, [(artist, album, url)], ctx.author.name)
        kind   = "album" if album else "artist"
        target = ScrobbleAdminFunctions.code(f"{artist} - {album}" if album else artist)
        note   = f"\n(Note: no one has scrobbled this {kind}, check the spelling.)" if await asyncio.to_thread(ScrobbleAdminFunctions.not_scrobbled, [(artist, album)]) else ""
        note  += {"discord":   "\n(Note: links to Discord attachments expire, so the image might disappear. Better use another image host.)",
                  "unchecked": "\n(Note: the site didn't confirm that this is an image, check whether the link works.)"}.get(problem, "")
        await utl_d.safe_reply(ctx, f"Successfully {'added' if added else 'replaced'} the {kind} image of {target}.{note}")



    def delete_image(artist: str, album: str) -> bool:
        """returns False if there was no such image"""
        conFm   = utl_m.fm_connection()
        removed = utl_m.delete_custom_image(conFm.cursor(), *ScrobbleAdminFunctions.image_keys(artist, album))
        conFm.commit()
        return removed



    async def remove_image(ctx, text: str) -> None:
        name = ScrobbleAdminFunctions.parse_image_name(text)
        if name is None:
            await utl_d.safe_reply(ctx, "This command needs a name: `artist` for an artist image, `artist; album` for an album image.")
            return
        artist, album = name
        removed = await asyncio.to_thread(ScrobbleAdminFunctions.delete_image, artist, album)
        kind    = "album" if album else "artist"
        target  = ScrobbleAdminFunctions.code(f"{artist} - {album}" if album else artist)
        if removed:
            await utl_d.safe_reply(ctx, f"Successfully removed the custom {kind} image of {target}.")
        else:
            await utl_d.safe_reply(ctx, f"There is no custom {kind} image of {target}. {utl_g.emoji('think')}")



    async def import_images(ctx) -> None:
        """rows: artist, album (empty for artist images), link (not requested: there can be thousands)
        rows with more columns are invalid: in a .csv file it's the rest of a link with a semicolon"""
        async with ctx.typing():
            rows = await utl_d.read_table_attachment(ctx, IMPORT_MAX_LINES)
            if rows is None:
                return
            images  = [(row[0], row[1], ScrobbleAdminFunctions.image_link(row[2])) for row in rows if len(row) >= 3 and not any(row[3:])]
            images  = [image for image in images if image[0] and image[2]]
            skipped = len(rows) - len(images)
            saved, added = await asyncio.to_thread(ScrobbleAdminFunctions.save_images, images, ctx.author.name)
            unknown = await asyncio.to_thread(ScrobbleAdminFunctions.not_scrobbled, added)
        text = f"Imported {saved} images ({saved - len(added)} of them replaced an existing one)."
        if saved:
            text += " The links weren't checked."
        if len(images) > saved:
            text += f"\n{len(images) - saved} lines were for the same artist or album as a later one."
        if unknown:
            examples = [ScrobbleAdminFunctions.code(utl_s.shorten(f"{artist} - {album}" if album else artist, 100)) for artist, album in unknown[:IMPORT_EXAMPLES]]
            text += f"\nNo one has scrobbled {len(unknown)} of the new ones, check the spelling: {', '.join(examples)}{' ...' if len(unknown) > len(examples) else ''}"
        if skipped:
            text += f"\nSkipped {skipped} invalid lines: each one needs exactly an artist, an album (can be empty) and a complete link, separated by {'semicolons' if ctx.message.attachments[0].filename.lower().endswith('.csv') else 'TABs'}."
        await ctx.send(text)



    async def export_images(ctx, args: list[str]) -> None:
        fileformat = utl_d.table_format(args)
        if fileformat is None:
            await ctx.send("Error: Unknown file format. Use `txt` or `csv`.")
            return
        conFm = utl_m.fm_connection()
        rows  = [[str(a or ""), str(b or ""), str(u or "")] for a, b, u in conFm.cursor().execute("SELECT artist_full, album_full, image_url FROM custom_images ORDER BY artist_key, album_key").fetchall()]
        await ctx.send(f"Here are the custom images as {utl_d.table_format_text(fileformat)}-file (artist, album, url)! {utl_g.emoji('excited')}", file=utl_d.table_file(rows, fileformat, "image_export"))

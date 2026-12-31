import asyncio
import discord
import re
import sqlite3

from urllib.parse import urlparse

from cogs.admin.utl_moderation                 import ModerationUtils     as utl_mod
from cogs.music.charts.utl_charts              import ChartUtils          as utl_ch
from cogs.music.core.utl_current_track         import CurrentTrackUtils   as utl_ct
from cogs.music.core.utl_music                 import MusicUtils          as utl_m
from cogs.music.core.utl_scrobbles             import ScrobbleUtils       as utl_sc
from cogs.music.core.utl_suggest               import SuggestionKeys
from cogs.music.maintenance.utl_alias_queue    import AliasQueueUtils     as utl_aq
from cogs.music.maintenance.utl_image_requests import ImageRequestUtils   as utl_ir
from cogs.music.maintenance.utl_image_requests import OPEN_LIMIT
from cogs.music.maintenance.utl_nsfw           import NsfwUtils           as utl_ns
from cogs.music.stats.utl_crowns               import CrownUtils          as utl_cr
from cogs.utils.utl_defaults                   import IMAGE_HOSTS
from cogs.utils.utl_discord                    import DiscordUtils        as utl_d
from cogs.utils.utl_general                    import GeneralUtils        as utl_g
from cogs.utils.utl_simple                     import SimpleUtils         as utl_s
from cogs.utils.utl_trans                      import TransformationUtils as utl_t

# BOT-WIDE MUSIC DATA MANAGEMENT: NSFW covers, artist aliases (name redirects) and custom artist/album images
# all of it lives in databases/music/fm.db and applies to every server

IMAGE_LINK_LENGTH = 2048 # (Discord's limit for links in embeds)
IMPORT_MAX_LINES  = 10000
IMPORT_EXAMPLES   = 5 # shown names of imported images no one has scrobbled

# why an image can't be drawn into a chart (see utl_ch.drawing_problem)
IMAGE_PROBLEMS = {
    "gone":      "the site says that there is no such image.",
    "no answer": "the site doesn't answer or blocks the bot. Try again later or use another image host.",
    "no image":  "it's damaged or not a JPEG, PNG, GIF or WebP image. Use the address of the image itself, not of a web page.",
    "size":      "it's larger than 5 MB or 25 million pixels.",
    "redirect":  "the link leads on to another site.",
}

IMAGE_USAGE = ("This command needs a name and a link (starting with `https://`), separated by semicolons: "
               "`artist; link` for an artist image, `artist; album; link` for an album image.")
IMAGE_SITES = (f"Only links (`https://`) to images on these sites can be used: {', '.join(IMAGE_HOSTS)}. "
               "Use the address of the image itself, not of a web page or album.")

# -requestimage and -imagequeue
REQUEST_LINK_LENGTH = 250 # (so that a list line with link stays short)
REQUEST_NAME_LENGTH = 200
QUEUE_COLOUR        = 0x468284
QUEUE_PAGE_LENGTH   = 10
QUEUE_NAME_LENGTH   = 60
QUEUE_RESULT_LENGTH = 50 # names in the answer to approve/deny/postpone (so that the results of all numbers fit in)
QUEUE_MAX_NUMBERS   = 10 # requests per approve/deny/postpone
QUEUE_USERS         = 2  # names shown per list line
QUEUE_BLOCKED       = 10 # shown blocked users
QUEUE_KINDS         = {"artists": "artist", "artist": "artist", "albums": "album", "album": "album"}

# -nsfwcheck (10 albums need to fit into the 4,096 characters of a page)
NSFW_COLOUR      = 0x880000
NSFW_PAGE_LENGTH = 10
NSFW_NAME_LENGTH = 60
NSFW_LINK_LENGTH = 220
NSFW_BUILD_LOCK  = asyncio.Lock() # (the table is only built once)

# -aliasqueue (names and links as in -nsfwcheck)
ALIAS_COLOUR      = 0x5B7FA6
ALIAS_PAGE_LENGTH = 10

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
            # (INDEXED BY: this index has all three keys, SQLite would choose one without them and look up each scrobble in the table; GROUP BY: sorted, which makes the steps below faster)
            conFm.execute("""CREATE TEMP TABLE stat_scrobbled AS SELECT artist_key, album_key, track_key FROM scrobbles INDEXED BY scrobbles_user_artist_time
                             WHERE artist_key != '' GROUP BY artist_key, album_key, track_key""")
            for kind, (table, keys) in INFO_STAT_TABLES.items():
                key_list = ', '.join(keys)
                filled   = ' AND '.join(f"{key} != ''" for key in keys)
                # one pass over the info table: per entry (key) and field/service whether it has it, and per field whether any service has it (NOT INDEXED: reads the table in one go)
                pairs    = [(field, service, condition) for field, services in INFO_STAT_COLUMNS[kind].items() for service, condition in services.items()]
                columns  = [f"MAX({condition}) AS c{i}" for i, (_, _, condition) in enumerate(pairs)]
                columns += [f"MAX({' OR '.join(services.values())}) AS any_{field}" for field, services in INFO_STAT_COLUMNS[kind].items()]
                conFm.execute("DROP TABLE IF EXISTS stat_info")
                conFm.execute(f"CREATE TEMP TABLE stat_info AS SELECT {key_list}, {', '.join(columns)} FROM {table} NOT INDEXED WHERE {filled} GROUP BY {key_list}")
                scrobbled = f"SELECT DISTINCT {key_list} FROM stat_scrobbled WHERE {filled}"
                count     = conFm.execute(f"SELECT COUNT(*) FROM ({scrobbled})").fetchone()[0]
                without   = None if kind == "tracks" else conFm.execute(f"SELECT COUNT(*) FROM ({scrobbled} EXCEPT SELECT {key_list} FROM stat_info)").fetchone()[0]
                info      = conFm.execute("SELECT COUNT(*) FROM stat_info").fetchone()[0]
                # the numbers per service only count scrobbled ones (album lookups also save the tracks nobody played)
                # (no NOT IN with several keys: SQLite would go through all scrobbled ones for each entry that isn't among them, which takes hours)
                conFm.execute(f"DELETE FROM stat_info WHERE rowid NOT IN (SELECT rowid FROM stat_info WHERE ({key_list}) IN ({scrobbled}))")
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
        artist_key, album_key = utl_m.release_keys(artist, album)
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
            condition, params = ("artist_key = ? AND album_key = ?", utl_m.release_keys(artist, album)) if album else ("artist_key = ?", (utl_m.artist_key(artist),))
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
        name = ScrobbleAdminFunctions.linked_name([artist, album], cover or utl_ct.lfm_link(artist, album=album))
        return f"`{number}.` {name} - {plays:,} play{'' if plays == 1 else 's'}"



    def linked_name(names: list[str], link: str) -> str:
        """'artist' or 'artist - album' for a list line, without the link if it's too long"""
        escape = utl_t.escape_link_text if len(link) <= NSFW_LINK_LENGTH else utl_t.clean_text_escape_markdown
        name   = " - ".join(escape(utl_s.shorten(x, NSFW_NAME_LENGTH)) for x in names)
        return f"[{name}]({link})" if len(link) <= NSFW_LINK_LENGTH else name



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
        """(whether to apply it, message) for an alias rule alias -> artist (an existing one is applied again: that could have failed)"""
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
            return True, f"🟡 Note: The conversion rule {rule}already exists in the database. It is only applied again."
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



    def apply_alias_changes(artist_keys: list[str], album_keys: list[str] = None) -> str:
        """applies changed aliases of these artists (or of these albums of an artist) to the scrobbles, the other artist based data
        (info, custom images, NSFW marks), the crowns and the spelling suggestions, returns the answer"""
        artist_keys        = list(dict.fromkeys(artist_keys))
        scrobbles, dropped = utl_sc.rekey_artists(artist_keys)
        crowns             = utl_cr.clean_up_crowns(artist_keys) if album_keys is None else 0
        SuggestionKeys.add_keys(*(("artist_key", artist_keys) if album_keys is None else ("album_key", album_keys)))
        return (f"Adjusted {scrobbles} scrobbles" + (f" and {crowns} crown entries" if crowns else "") + "."
                + (f"\nBoth names had custom images or NSFW marks: the newer ones were kept, {dropped} dropped." if dropped else ""))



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
                added  = sum(1 for m in messages if m.startswith("🟢"))
                failed = [ScrobbleAdminFunctions.code(utl_s.shorten(', '.join(pair), 100)) for pair, message in zip(pairs, messages) if message.startswith("🔴")]
                notes  = [f"{number} {what}" for number, what in [(len(failed), "skipped because of conflicts or invalid names"), (len(messages) - added - len(failed), "already existed or change nothing")] if number]
                text   = f"Added {added} of {len(messages)} alias rules" + (f" ({', '.join(notes)})" if notes else "") + "."
                if failed:
                    more  = len(failed) - IMPORT_EXAMPLES
                    text += f"\nConflicts or invalid names: {', '.join(failed[:IMPORT_EXAMPLES])}" + (f" and {more} more" if more > 0 else "")
                await ctx.send(text)
            if changed_keys:
                await ctx.send(await asyncio.to_thread(ScrobbleAdminFunctions.apply_alias_changes, changed_keys))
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
            answer = await asyncio.to_thread(ScrobbleAdminFunctions.apply_alias_changes, keys)
            await asyncio.to_thread(utl_sc.forget_merged_info, list(dict.fromkeys(keys)))
            text = f"Removed alias rules:```{chr(10).join(removed)[:1200]}```{answer}"
            albums = await asyncio.to_thread(ScrobbleAdminFunctions.album_alias_lines, keys)
            if albums: # (it isn't saved which name they were added for)
                text += "\nThese album aliases stay with the official artist:\n" + '\n'.join(albums)
            await utl_d.safe_reply(ctx, utl_s.shorten(text, 2000))
        await ScrobbleAdminFunctions.run_blocking_alias_action(ctx, action)



    def album_alias_lines(artist_keys: list[str]) -> list[str]:
        """'`artist`: `alias` ➡️ `album`' for the album aliases of these artists"""
        conFm = utl_m.fm_connection()
        return [f"`{key}`: `{alias}` ➡️ `{album}`" for key in dict.fromkeys(artist_keys)
                for alias, album in conFm.execute("SELECT album_alias, album_key FROM namealias_releases WHERE artist_key = ? ORDER BY album_key, album_alias", (key,))]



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
        albums = ScrobbleAdminFunctions.album_alias_lines([target])
        if albums:
            lines.append("Album names that will be redirected:\n" + '\n'.join(albums))
        await ctx.send('\n\n'.join(lines)[:2000] if lines else "No alias/redirect matches found.")



    def save_album_alias(artist: str, alias_name: str, album_name: str, author: str) -> tuple[bool, str]:
        """(whether to apply it, message) for an album alias rule of an artist (an existing one is applied again: that could have failed)"""
        artist_key, alias, album = utl_m.artist_key(artist), utl_m.album_key(alias_name), utl_m.album_key(album_name)
        if not artist_key or not alias or not album:
            return False, "🔴 Error: Cannot use names without alphanumerals."
        if alias == album:
            return False, f"🟡 Note: Both names are already the same album for the bot (`{alias}`). No action taken."
        conFm = utl_m.fm_connection()
        rules = dict(conFm.execute("SELECT album_alias, album_key FROM namealias_releases WHERE artist_key = ?", (artist_key,)).fetchall())
        if rules.get(alias) == album:
            return True, f"🟡 Note: The conversion rule ```{alias} ➡️ {album}```already exists for `{artist_key}`. It is only applied again."
        if alias in rules:
            return False, f"🔴 Error: The conversion rule ```{alias} ➡️ {rules[alias]}```already exists for `{artist_key}`. Remove it first to change it."
        if album in rules:
            return False, f"🔴 Error: `{album}` is itself an alias of `{rules[album]}`. Redirect to `{rules[album]}` instead."
        if alias in rules.values():
            return False, f"🔴 Error: Other names are redirected to `{alias}`, so it can't be an alias itself. Remove these rules first."
        conFm.execute("INSERT INTO namealias_releases VALUES (?,?,?,?,?,?,?)", (artist_key, 0, alias, album, "", f"by {author}", utl_s.utcnow()))
        conFm.commit()
        return True, f"🟢 Successfully added album alias conversion rule for `{artist_key}`:```{alias} ➡️ {album}```"



    async def add_album_alias(ctx, text: str) -> None:
        """'artist; alias album; official album'"""
        names = [name.strip() for name in text.split(";")]
        if len(names) != 3 or not all(names):
            await ctx.send(f"Use `{ctx.bot.prfx}addalbumalias <artist>; <alias album>; <official album>`.")
            return
        await ScrobbleAdminFunctions.save_and_apply_album_alias(ctx, *names)



    async def save_and_apply_album_alias(ctx, artist: str, alias: str, album: str) -> None:
        async def action():
            unknown        = await asyncio.to_thread(ScrobbleAdminFunctions.not_scrobbled, [(artist, album)])
            added, message = await asyncio.to_thread(ScrobbleAdminFunctions.save_album_alias, artist, alias, album, ctx.author.name)
            await ctx.send(message[:2000])
            if added:
                answer = await asyncio.to_thread(ScrobbleAdminFunctions.apply_alias_changes, [utl_m.artist_key(artist)], [utl_m.album_key(alias), utl_m.album_key(album)])
                note = f"\nNote: no one had scrobbled {ScrobbleAdminFunctions.code(album)} before, check the spelling. `{ctx.bot.prfx}removealbumalias` removes the alias again." if unknown else ""
                await ctx.send(answer + note)
        await ScrobbleAdminFunctions.run_blocking_alias_action(ctx, action)



    def delete_album_alias(artist_key: str, album: str) -> list[tuple]:
        """removes the redirects from and to the album name, returns the removed rules (alias, official key)"""
        key             = utl_m.album_key(album)
        condition       = "artist_key = ? AND (album_alias = ? OR album_key = ?)"
        with utl_m.fm_connection() as con:
            rules = con.execute(f"SELECT album_alias, album_key FROM namealias_releases WHERE {condition}", (artist_key, key, key)).fetchall()
            con.execute(f"DELETE FROM namealias_releases WHERE {condition}", (artist_key, key, key))
        return rules



    async def remove_album_alias(ctx, text: str) -> None:
        """'artist; album' (alias or official name)"""
        names = [name.strip() for name in text.split(";")]
        if len(names) != 2 or not all(names):
            await ctx.send(f"Use `{ctx.bot.prfx}removealbumalias <artist>; <album>`.")
            return

        async def action():
            artist_key = utl_m.artist_key(names[0])
            removed    = await asyncio.to_thread(ScrobbleAdminFunctions.delete_album_alias, artist_key, names[1])
            if not removed:
                await ctx.send("No matching album alias found. Nothing to remove.")
                return
            album_keys = list(dict.fromkeys(key for rule in removed for key in rule))
            answer     = await asyncio.to_thread(ScrobbleAdminFunctions.apply_alias_changes, [artist_key], album_keys)
            await asyncio.to_thread(utl_sc.forget_merged_info, [artist_key], album_keys)
            rules      = '\n'.join(f"{alias} ➡️ {album}" for alias, album in removed)
            await utl_d.safe_reply(ctx, f"Removed album alias rules:```{rules[:1700]}```{answer}")
        await ScrobbleAdminFunctions.run_blocking_alias_action(ctx, action)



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



    async def alias_queue_action(ctx, action, *args):
        """result of a queue function that may write to fm.db, None (with a message) if the database is locked, e.g. during -reloaddbs"""
        try:
            async with ctx.typing():
                return await asyncio.to_thread(action, *args)
        except sqlite3.OperationalError as e:
            if "locked" not in str(e):
                raise
            await ctx.send("The scrobble database is busy at the moment, please try again later.")



    async def alias_queue(ctx, text: str) -> None:
        """artists (or 'albums') in other scripts without alias; '<number> [official name]' (without name the suggested one) adds the alias, 'dismiss <numbers>' takes them off the list"""
        command      = f"{ctx.bot.prfx}aliasqueue"
        action, name = (text.split(maxsplit=1) + ["", ""])[:2]
        action, name = action.lower().rstrip(","), name.strip()
        if not action or (action in ["album", "albums"] and not name):
            kind = "album" if action else "artist"
            entries = await ScrobbleAdminFunctions.alias_queue_action(ctx, utl_aq.open_entries, kind == "album")
            if entries is None:
                return
            if not entries:
                await ctx.send(f"There are no {kind}s in other scripts without alias left to decide on.")
                return
            lines = []
            for number, artist, album, listeners, plays, suggestion in entries:
                line = f"`{number}.` {ScrobbleAdminFunctions.linked_name([artist, album] if album else [artist], utl_ct.lfm_link(artist, album=album))} - {listeners:,} listeners, {plays:,} plays"
                lines.append(line + (f" ➡️ {ScrobbleAdminFunctions.code(utl_s.shorten(suggestion, NSFW_NAME_LENGTH))}?" if suggestion else ""))
            footer = f"{len(lines):,} {kind}{'' if len(lines) == 1 else 's'} - {command} <number> <official name> or dismiss <numbers>"
            await utl_d.embed_pages(ctx, f"{kind.capitalize()}s in other scripts without alias", utl_d.line_pages(lines, ALIAS_PAGE_LENGTH, room=4096), ALIAS_COLOUR, footer, True)
            return

        numbers = name.replace(",", " ").split()
        if action == "dismiss" and numbers and all(n.isdecimal() for n in numbers):
            dismissed = await ScrobbleAdminFunctions.alias_queue_action(ctx, utl_aq.dismiss, [int(n) for n in numbers], ctx.author.name)
            if dismissed is None:
                return
            await ctx.send(utl_s.shorten(f"Dismissed: {', '.join(ScrobbleAdminFunctions.code(key) for key in dismissed)}" if dismissed else "None of these numbers is on the list (anymore).", 2000))
            return
        if not action.isdecimal():
            await ctx.send(f"Use `{command}` for the list of artists, `{command} albums` for the albums, `{command} <number> <official name>` to add an alias (without name: the suggested one) or `{command} dismiss <numbers>`.")
            return
        if numbers and all(n.isdecimal() for n in numbers): # (likely meant as several numbers)
            await ctx.send(f"Only one number at a time. If the official name really is a number, use `{ctx.bot.prfx}addalias` or `{ctx.bot.prfx}addalbumalias`.")
            return
        entry = await asyncio.to_thread(utl_aq.entry, int(action))
        if entry is None:
            await ctx.send(f"There is no entry with the number {action}.")
            return
        key, album_key, suggestion = entry
        name                       = name or suggestion
        if not name:
            await ctx.send(f"There is no suggestion for {ScrobbleAdminFunctions.code(key)}, add the official name: `{command} {action} <official name>`")
            return
        if album_key:
            await ScrobbleAdminFunctions.save_and_apply_album_alias(ctx, key, album_key, name)
            return
        unknown = await asyncio.to_thread(ScrobbleAdminFunctions.not_scrobbled, [(name, "")])
        await ScrobbleAdminFunctions.add_aliases(ctx, [(key, name)])
        if unknown and await asyncio.to_thread(utl_m.artist_alias, key) == ScrobbleAdminFunctions.alias_key(name):
            await ctx.send(f"Note: no one had scrobbled {ScrobbleAdminFunctions.code(name)} before, check the spelling. `{ctx.bot.prfx}removealias` removes the alias again.")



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
        """the link without <> (see direct_link), '' if Discord couldn't use it (it refuses the whole message then)"""
        url = text.strip().removeprefix("<").removesuffix(">")
        try:
            parsed = urlparse(url)
            valid  = parsed.scheme in ["http", "https"] and "@" not in parsed.netloc and "\\" not in url and re.fullmatch(r"([\w-]+\.)+[\w-]+", parsed.hostname or "") and parsed.port != 0
        except ValueError: # (also if the port isn't a number)
            return ""
        return utl_m.direct_link(url) if valid and len(url) <= IMAGE_LINK_LENGTH and url.isprintable() and not re.search(r"[\s<>]", url) else "" # (isprintable: no invisible characters)



    def parse_image_arguments(text: str):
        """(artist, album or '', link or '' if unusable) from a name (see parse_image_name) and a link, with or without semicolon in between, None if invalid"""
        start = re.search(r"<?https?://", text, re.I) # (everything from here on is the link, it may contain semicolons)
        if start is None:
            return None
        name = ScrobbleAdminFunctions.parse_image_name(text[:start.start()].strip().removesuffix(";").strip())
        return name and (*name, ScrobbleAdminFunctions.image_link(text[start.start():]))



    def save_images(images: list[tuple[str, str, str]], author: str) -> tuple[int, list[tuple[str, str]]]:
        """(number of saved images, (artist, album) of those that didn't replace one) of (artist, album or '', link), the last one of each artist or album counts"""
        entries = {utl_m.release_keys(artist, album): (url, artist, album) for artist, album, url in images}
        conFm   = utl_m.fm_connection()
        curFm   = conFm.cursor()
        added   = []
        for keys, values in entries.items():
            if not utl_m.save_custom_image(curFm, *keys, *values, f"by {author}"):
                added.append(values[1:])
            utl_ir.remove_requests(curFm, *keys, values[0])
        conFm.commit()
        return len(entries), added



    def known_hosts_only() -> bool:
        """whether mods can only set images from the sites in IMAGE_HOSTS too (host setting 'known image hosts')"""
        return utl_g.get_host_setting("known image hosts", "off").lower() == "on"



    async def set_image(ctx, text: str) -> None:
        parsed = ScrobbleAdminFunctions.parse_image_arguments(text)
        if parsed is None:
            await utl_d.safe_reply(ctx, IMAGE_USAGE)
            return
        artist, album, url = parsed
        if not url:
            await utl_d.safe_reply(ctx, "This link can't be used. It has to be the last argument and complete, without spaces or invisible characters.")
            return
        if ScrobbleAdminFunctions.known_hosts_only() and not utl_m.is_known_host(url):
            await utl_d.safe_reply(ctx, IMAGE_SITES)
            return
        async with ctx.typing():
            problem = await utl_ch.drawing_problem(url)
        _, added = await asyncio.to_thread(ScrobbleAdminFunctions.save_images, [(artist, album, url)], ctx.author.name)
        kind   = "album" if album else "artist"
        target = ScrobbleAdminFunctions.code(f"{artist} - {album}" if album else artist)
        note   = f"\n(Note: no one has scrobbled this {kind}, check the spelling.)" if await asyncio.to_thread(ScrobbleAdminFunctions.not_scrobbled, [(artist, album)]) else ""
        discord_file = utl_m.is_discord_file(url)
        if discord_file:
            note += "\n(Note: links to Discord attachments expire, so the image might disappear. Better use another image host.)"
        if problem:
            note += f"\n⚠️ This image can't be drawn into charts: {IMAGE_PROBLEMS[problem]}"
            if problem == "gone" and not discord_file:
                note += " The bot removes it again when someone looks up this artist or album, unless the link works by then."
        await utl_d.safe_reply(ctx, f"Successfully {'added' if added else 'replaced'} the {kind} image of {target}.{note}")



    def delete_image(artist: str, album: str) -> bool:
        """returns False if there was no such image"""
        conFm   = utl_m.fm_connection()
        removed = utl_m.delete_custom_image(conFm.cursor(), *utl_m.release_keys(artist, album))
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
            foreign = 0
            if ScrobbleAdminFunctions.known_hosts_only():
                known   = [image for image in images if utl_m.is_known_host(image[2])]
                foreign = len(images) - len(known)
                images  = known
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
        if foreign:
            text += f"\nSkipped {foreign} lines with links to other sites. {IMAGE_SITES}"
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



    #########################################################################################################
    ##                                          image requests                                             ##
    #########################################################################################################


    def request_name(artist: str, album: str, length: int = 2 * QUEUE_NAME_LENGTH) -> str:
        return ScrobbleAdminFunctions.code(utl_s.shorten(f"{artist} - {album}" if album else artist, length))



    def shown_link(url: str) -> str:
        """link that neither ends a masked link nor a spoiler early"""
        return url.replace("(", "%28").replace(")", "%29").replace("|", "%7C")



    async def request_image(ctx, text: str) -> None:
        """image suggested by a user: only if it can be drawn into the charts, mods decide about it (image_queue)"""
        parsed = ScrobbleAdminFunctions.parse_image_arguments(text)
        if parsed is None:
            await utl_d.safe_reply(ctx, ("Uploaded images can't be used, only links. " if ctx.message.attachments else "") + IMAGE_USAGE)
            return
        artist, album = [' '.join(name.split()) for name in parsed[:2]]
        url = parsed[2]
        if not url or len(ScrobbleAdminFunctions.shown_link(url)) > REQUEST_LINK_LENGTH:
            await utl_d.safe_reply(ctx, f"This link can't be used. It has to be the last argument and complete, without spaces or invisible characters, and at most {REQUEST_LINK_LENGTH} characters long.")
            return
        if not utl_m.is_known_host(url):
            await utl_d.safe_reply(ctx, IMAGE_SITES)
            return
        if max(len(artist), len(album)) > REQUEST_NAME_LENGTH:
            await utl_d.safe_reply(ctx, f"The names can't be longer than {REQUEST_NAME_LENGTH} characters.")
            return
        kind            = "album" if album else "artist"
        refused, number = await asyncio.to_thread(utl_ir.check_request, artist, album, url, ctx.author.id) # (before opening the link)
        if refused:
            await utl_d.safe_reply(ctx, ScrobbleAdminFunctions.request_answer(refused, number, kind))
            return
        if not await utl_d.cooldown_check(ctx, "imagerequest"):
            return

        async with ctx.typing():
            problem = await utl_ch.drawing_problem(url)
            if problem:
                await utl_d.safe_reply(ctx, f"This image can't be used: {IMAGE_PROBLEMS[problem]}")
                return
            result, number = await asyncio.to_thread(utl_ir.add_request, artist, album, url, ctx.author.id, ctx.author.name)
            unknown        = result in ["added", "joined"] and await asyncio.to_thread(ScrobbleAdminFunctions.not_scrobbled, [(artist, album)])
        name = f"Requested this {kind} image of {ScrobbleAdminFunctions.request_name(artist, album)} (number {number}). " if result == "added" else ""
        await utl_d.safe_reply(ctx, name + ScrobbleAdminFunctions.request_answer(result, number, kind) + (f"\n(Note: no one has scrobbled this {kind}, check the spelling.)" if unknown else ""))



    def request_answer(result: str, number: int, kind: str) -> str:
        """answer to a request (results of utl_ir.add_request)"""
        return {"added":   "Mods will decide about it, until then you already see it in your own charts.",
                "joined":  f"Someone else already requested this image (number {number}), added you to the request. Until mods decide about it, you already see it in your own charts.",
                "known":   f"You already requested this image (number {number}), mods haven't decided about it yet.",
                "custom":  f"This already is the image of this {kind}.",
                "denied":  f"Mods already denied this image for this {kind}.",
                "limit":   f"You already have {OPEN_LIMIT} open requests. Wait until mods have decided about some of them.",
                "blocked": "You can't request images anymore."}[result]



    async def image_queue(ctx, args: list[str]) -> None:
        """the image requests: overview, list of the artists or albums, one request, or an action of the mods"""
        args    = ' '.join(args).replace(",", " ").split() # ('1, 2' and '1,2')
        action  = args[0].lower() if args else ""
        numbers = all(arg.isdecimal() for arg in args[1:]) and len(args) > 1
        if not args:
            await ScrobbleAdminFunctions.queue_overview(ctx)
        elif action in QUEUE_KINDS and (len(args) == 1 or [arg.lower() for arg in args[1:]] == ["az"]):
            await ScrobbleAdminFunctions.queue_list(ctx, QUEUE_KINDS[action], len(args) == 2)
        elif action.isdecimal() and len(args) == 1:
            await ScrobbleAdminFunctions.queue_entry(ctx, int(action))
        elif action == "deny" and len(args) == 3 and args[1].lower() == "user":
            await ScrobbleAdminFunctions.queue_deny_user(ctx, args[2])
        elif action in ["block", "unblock"] and len(args) == 2:
            await ScrobbleAdminFunctions.queue_block(ctx, args[1], action == "block")
        elif action in ["approve", "deny", "postpone"] and numbers:
            await ScrobbleAdminFunctions.queue_decide(ctx, action, list(dict.fromkeys(int(n) for n in args[1:])))
        else:
            await ctx.send(f"Wrong arguments.\n{ScrobbleAdminFunctions.queue_usage(ctx)}")



    def queue_usage(ctx) -> str:
        command = f"{ctx.bot.prfx}imagequeue"
        return (f"`{command} artists` or `{command} albums`: the queue (with `az` sorted by artist)\n`{command} <number>`: one request with its image\n"
                f"`{command} approve <numbers>`, `{command} deny <numbers>`, `{command} postpone <numbers>`: decide about requests\n"
                f"`{command} deny user <@user>`: remove all open requests of a user\n`{command} block <@user>`, `{command} unblock <@user>`: whether a user can request images")



    async def queue_overview(ctx) -> None:
        counts  = await asyncio.to_thread(utl_ir.counts)
        blocked = await asyncio.to_thread(utl_ir.blocked_users)
        lines = [f"**Open image requests:** {utl_ir.count_text(*counts)}"]
        if blocked:
            names  = [f"{ScrobbleAdminFunctions.code(name)} ({user_id})" for user_id, name in blocked[:QUEUE_BLOCKED]]
            lines.append(f"**Blocked users:** {', '.join(names)}{f' +{len(blocked) - len(names)}' if len(blocked) > len(names) else ''}")
        await ctx.send('\n'.join(lines + [ScrobbleAdminFunctions.queue_usage(ctx)])[:2000])



    def queue_line(number: int, entry: dict) -> str:
        name    = ' - '.join(utl_t.escape_link_text(utl_s.shorten(name, QUEUE_NAME_LENGTH)) for name in [entry["artist"], entry["album"]] if name)
        users   = [utl_t.clean_text_escape_markdown(name) for _, name in entry["users"]]
        markers = [f"{len(entry['others']) + 1} images"] * bool(entry["others"]) + ["replaces"] * bool(entry["custom"]) + ["postponed"] * entry["postponed"]
        return (f"`{number}.` [{name}]({ScrobbleAdminFunctions.shown_link(entry['url'])}) - <t:{entry['added']}:d> - {', '.join(users[:QUEUE_USERS])}"
                + (f" +{len(users) - QUEUE_USERS}" if len(users) > QUEUE_USERS else "") + ''.join(f" `{marker}`" for marker in markers))



    async def queue_list(ctx, kind: str, by_name: bool) -> None:
        """the requests for artist or album images, oldest first or sorted by artist (and album)"""
        entries = [(number, entry) for number, entry in (await asyncio.to_thread(utl_ir.open_requests)).items() if bool(entry["album"]) == (kind == "album")]
        if not entries:
            await ctx.send(f"There are no open requests for {kind} images.")
            return
        if by_name:
            entries.sort(key=lambda item: (item[1]["artist"].lower(), item[1]["album"].lower()))
        lines  = [ScrobbleAdminFunctions.queue_line(number, entry) for number, entry in entries]
        footer = f"{len(lines)} request{'' if len(lines) == 1 else 's'} - {ctx.bot.prfx}imagequeue <number> or approve/deny/postpone <numbers>"
        await utl_d.embed_pages(ctx, f"Requested {kind} images", utl_d.line_pages(lines, QUEUE_PAGE_LENGTH, room=4096), QUEUE_COLOUR, footer, True)



    async def queue_entry(ctx, number: int) -> None:
        entry = (await asyncio.to_thread(utl_ir.open_requests, [number])).get(number)
        if entry is None:
            await ctx.send(f"Number {number} is not in the queue (anymore).")
            return
        users  = [f"{ScrobbleAdminFunctions.code(name)} ({user_id})" for user_id, name in entry["users"]]
        link   = ScrobbleAdminFunctions.shown_link(entry["url"])
        custom = f"<{entry['custom']}>" if len(entry["custom"]) <= 500 else "yes (long link)"
        hidden = entry["album"] and await asyncio.to_thread(utl_m.cover_mode, ctx.guild, entry["artist"], entry["album"]) == "disable" # (NSFW pictures turned off: no preview)
        denied = f", denied {ScrobbleAdminFunctions.code(entry['denied'])}" if entry["denied"] else ""
        lines  = [f"**Request {number}:** {'album' if entry['album'] else 'artist'} image of {ScrobbleAdminFunctions.request_name(entry['artist'], entry['album'])}",
                  f"Added <t:{entry['added']}:f>{', postponed' if entry['postponed'] else ''}{denied}",
                  f"Requested by {', '.join(users[:10])}{f' +{len(users) - 10}' if len(users) > 10 else ''}"]
        if entry["others"]:
            lines.append(f"Other requested images: {', '.join(str(n) for n in entry['others'][:20])}")
        if entry["custom"]:
            lines.append(f"Replaces the current custom image: {custom}")
        lines.append(f"Image: ||{f'<{link}>' if hidden else link}||") # (a spoiler: no one has checked the picture yet)
        await utl_d.safe_reply(ctx, '\n'.join(lines)[:2000], allowed_mentions=discord.AllowedMentions.none())



    async def queue_decide(ctx, action: str, numbers: list[int]) -> None:
        """approves, denies or postpones requests, one line per number"""
        if len(numbers) > QUEUE_MAX_NUMBERS:
            await ctx.send(f"At most {QUEUE_MAX_NUMBERS} requests at once.")
            return
        async with ctx.typing():
            entries = await asyncio.to_thread(utl_ir.open_requests, numbers)
            chosen  = [n for n in numbers if n in entries and (action == "approve" or not entries[n]["denied"])] # (denied by mistake: can still be approved)
            if action == "approve":
                results = await ScrobbleAdminFunctions.queue_approve(entries, chosen, ctx.author.name)
            else:
                done    = await asyncio.to_thread(utl_ir.deny, chosen, ctx.author.name) if action == "deny" else await asyncio.to_thread(utl_ir.postpone, chosen)
                results = {n: "denied" if action == "deny" else "moved to the end of the queue" for n in done}
        lines = []
        for n in numbers:
            result = results.get(n, "already denied" if n in entries and entries[n]["denied"] else "")
            lines.append(f"`{n}.` " + (f"{ScrobbleAdminFunctions.request_name(entries[n]['artist'], entries[n]['album'], QUEUE_RESULT_LENGTH)}: {result}" if result else "not in the queue (anymore)"))
        if action == "deny" and results:
            lines.append(f"-# Denied by mistake? {ctx.bot.prfx}imagequeue approve still works with these numbers.")
        if action == "approve" and any(entries[n]["album"] and results.get(n, "").startswith("approved") for n in chosen):
            lines.append(f"-# NSFW covers can be marked with {ctx.bot.prfx}setnsfw.")
        await utl_d.safe_reply(ctx, utl_s.shorten('\n'.join(lines), 2000))



    async def queue_approve(entries: dict, numbers: list[int], author: str) -> dict:
        """number -> result: sets the images that still can be drawn into the charts, the others stay in the queue"""
        names    = [entries[n]["keys"] for n in numbers]
        results  = {n: "not approved, only one image per artist or album can be set" for n in numbers if names.count(entries[n]["keys"]) > 1}
        checked  = [n for n in numbers if n not in results]
        problems = await asyncio.gather(*(utl_ch.drawing_problem(entries[n]["url"]) for n in checked))
        for n, problem in zip(checked, problems):
            if problem:
                results[n] = f"not approved, {IMAGE_PROBLEMS[problem]}"
                continue
            replaced = await asyncio.to_thread(utl_ir.approve, n, author, entries[n]["denied"])
            if replaced is not None: # (else someone else was faster)
                others     = entries[n]["others"]
                results[n] = f"approved{', replaced the old image' if replaced else ''}{f' (still open for it: ' + ', '.join(str(o) for o in others[:10]) + ')' if others else ''}"
        return results



    def queue_user(ctx, text: str, names: dict):
        """(user_id, name) of a mention or ID, also of users who left the server (names: user_id -> name of the requests), None if invalid"""
        try:
            user_id, _ = utl_mod.parse_user_id([text])
        except ValueError:
            return None
        user = ctx.bot.get_user(user_id)
        return user_id, user.name if user is not None else names.get(user_id, "unknown user")



    async def queue_deny_user(ctx, text: str) -> None:
        """removes all open requests of a user (e.g. spam) after a confirmation, the ones others made too stay for them"""
        entries = await asyncio.to_thread(utl_ir.open_requests)
        user    = ScrobbleAdminFunctions.queue_user(ctx, text, {user_id: name for entry in entries.values() for user_id, name in entry["users"]})
        if user is None:
            await ctx.send("This needs a user (mention or ID).")
            return
        numbers = [n for n, entry in entries.items() if user[0] in dict(entry["users"])]
        shown   = ScrobbleAdminFunctions.code(user[1])
        if not numbers:
            await ctx.send(f"There are no open requests by {shown}.")
            return
        albums  = sum(1 for n in numbers if entries[n]["album"])
        if not await utl_d.confirmation_check(ctx, f"Remove all open requests by {shown} ({utl_ir.count_text(len(numbers) - albums, albums)})? This can't be undone. Respond with `yes` or click ✅ to confirm."):
            return
        removed, left = await asyncio.to_thread(utl_ir.remove_user, user[0], numbers)
        await utl_d.safe_reply(ctx, f"Removed {removed} request{'' if removed == 1 else 's'} by {shown}."
                               + (f" {left} more stay{'s' if left == 1 else ''} in the queue, as others requested the same image, but without this user." if left else ""))



    async def queue_block(ctx, text: str, block: bool) -> None:
        """whether a user can request images, open requests stay"""
        entries = await asyncio.to_thread(utl_ir.open_requests)
        names   = {user_id: name for entry in entries.values() for user_id, name in entry["users"]} | dict(await asyncio.to_thread(utl_ir.blocked_users))
        user    = ScrobbleAdminFunctions.queue_user(ctx, text, names)
        if user is None:
            await ctx.send("This needs a user (mention or ID).")
            return
        user_id, shown = user[0], ScrobbleAdminFunctions.code(user[1])
        if not block:
            done = await asyncio.to_thread(utl_ir.unblock_user, user_id)
            await utl_d.safe_reply(ctx, f"{shown} can request images again." if done else f"{shown} isn't blocked.")
            return
        done  = await asyncio.to_thread(utl_ir.block_user, user_id, user[1], ctx.author.name)
        count = sum(1 for entry in entries.values() if user_id in dict(entry["users"]))
        note  = f"\nTheir {count} open request{' stays' if count == 1 else 's stay'} in the queue, remove all with `{ctx.bot.prfx}imagequeue deny user {user_id}`." if count else ""
        await utl_d.safe_reply(ctx, (f"{shown} can't request images anymore." if done else f"{shown} already is blocked.") + note)

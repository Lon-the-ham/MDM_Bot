import asyncio
import discord
import io
import re
import sqlite3

from cogs.music.core.utl_genres import GenreUtils          as utl_ge
from cogs.music.core.utl_genres import GENRE_ALIASES
from cogs.music.core.utl_music  import MusicUtils          as utl_m
from cogs.music.core.utl_music  import TAG_SETTINGS, USER_DEFAULT_SETTINGS
from cogs.utils.utl_simple      import SimpleUtils         as utl_s
from cogs.utils.utl_trans       import TransformationUtils as utl_t

# TAGS: banned tags, genre aliases and the tag settings of the now playing footer

TAG_VALUE_NAMES = {1: "on", 0: "standard", -1: "off", 2: "substitute", 3: "callable"}
TAG_VALUE_ARGS  = {"on": 1, "always": 1, "standard": 0, "std": 0, "default": 0, "off": -1, "never": -1, "substitute": 2, "sub": 2, "callable": 3, "call": 3, "called": 3}
STAT_SETTINGS   = ["artist_scrobbles", "album_scrobbles", "track_scrobbles", "server_rank", "server_crown", "server_artistplays", "redundancy_filter"]
RYM_SETTINGS    = ["rym_area", "rym_date", "rym_releasetype", "rym_average_rating", "rym_individual_rating"] # (not used yet)
GENRE_SOURCE    = "rym_genretags" # only on or off, for the genre commands (now playing shows no RYM tags)
GENRE_SETTINGS  = ["spotify_genretags", "lastfm_tags", "musicbrainz_tags", "metallum_tags"]



class TagFunctions():

    #########################################################################################################
    ##                                               tag bans                                              ##
    #########################################################################################################


    def remove_ban_entries(entries: list[tuple[str, str]]) -> None:
        """entries: (string, compare_type)"""
        conB = sqlite3.connect('databases/botsettings.db')
        conB.cursor().executemany("DELETE FROM unwanted_tags WHERE string = ? AND compare_type = ?", entries)
        conB.commit()



    def matching_bans(texts: list[str]) -> list[tuple[str, str]]:
        """(string, compare_type) of the exact/included bans matching one of the texts alphanumerically"""
        keys = {utl_s.alphanum(text) for text in texts}
        return [(s, t) for s, t in utl_m.unwanted_tags() if t != "regex" and utl_s.alphanum(s) in keys]



    def ban_entry(string: str, compare_type: str) -> None:
        """adds ban or changes its compare type (exact <-> included) if it exists"""
        if compare_type != "regex":
            TagFunctions.remove_ban_entries(TagFunctions.matching_bans([string]))
        conB = sqlite3.connect('databases/botsettings.db')
        conB.cursor().execute("INSERT INTO unwanted_tags VALUES (?, ?, ?)", (string, compare_type, f"added {utl_s.utcnow_string()}"))
        conB.commit()



    async def tag_ban(ctx, args: list[str]) -> None:
        if len(args) == 0:
            await ctx.send("Command needs arguments.")
            return
        phrase = args[0].lower() in ["p", "phrase"]
        items  = [x.strip() for x in ' '.join(args[1:] if phrase else args).split(";") if x.strip()]
        if not items:
            await ctx.send("Command needs a tag or phrase argument.")
            return

        compare_type = "included" if phrase else "exact"
        existing = {(utl_s.alphanum(s), t) for s, t in utl_m.unwanted_tags()}
        messages = []
        for item in items:
            if (utl_s.alphanum(item), compare_type) in existing:
                messages.append(f"{'Phrase' if phrase else 'Tag'} `{item}` is already banned.")
                continue
            changed = (utl_s.alphanum(item), "exact" if phrase else "included") in existing
            TagFunctions.ban_entry(item.lower(), compare_type)
            existing.add((utl_s.alphanum(item), compare_type))
            if changed:
                messages.append(f"Changed ban of `{item}` to {'entire phrase' if phrase else 'tag as is'}.")
            else:
                messages.append(f"Banned {'entire phrase' if phrase else 'tag'} `{item}`.")
        await ctx.send('\n'.join(messages)[:2000])



    async def tag_unban(ctx, text: str) -> None:
        items = [x for x in text.split(";") if x.strip()]
        if not items:
            await ctx.send("Command needs arguments.")
            return
        entries = TagFunctions.matching_bans(items)
        TagFunctions.remove_ban_entries(entries)
        await ctx.send(f"Removed {len(entries)} tag(s) from unwanted tags database.")



    async def tag_ban_regex(ctx, expression: str, ban: bool) -> None:
        expression = expression.strip()
        if expression == "":
            await ctx.send("Command needs a regular expression as argument.")
            return
        regexes = [s for s, t in utl_m.unwanted_tags() if t == "regex"]
        if ban:
            try:
                re.compile(expression)
            except re.error as e:
                await ctx.send(f"Error: This is not a valid regular expression: `{e}`")
                return
            if expression in regexes:
                await ctx.send("This regular expression is already in the database!")
                return
            TagFunctions.ban_entry(expression, "regex")
            await ctx.send(f"Banned regular expression.```{expression}```")
        else:
            if expression not in regexes:
                await ctx.send("This regular expression was not in the database!")
                return
            TagFunctions.remove_ban_entries([(expression, "regex")])
            await ctx.send(f"This regular expression was removed from the database!```{expression}```")



    async def test_tags(ctx, text: str) -> None:
        tags = [x.strip() for x in text.split(";") if x.strip()]
        if not tags:
            await ctx.send("Command needs arguments.")
            return
        bans = utl_m.tag_bans()
        kept = utl_m.filter_genre_tags(tags, bans)
        if not kept and not any(utl_m.is_unwanted(t, bans) for t in tags):
            await ctx.send(f"{'None of the tags are' if len(tags) > 1 else 'Tag not'} blocked, but {'they are' if len(tags) > 1 else 'it is'} too short or only digits, which is never shown as genre.")
        elif not kept:
            await ctx.send("All tags are blocked." if len(tags) > 1 else "Tag is blocked.")
        elif len(kept) == len(tags):
            await ctx.send(f"{'None of the tags are' if len(tags) > 1 else 'Tag not'} blocked.\n\nOutput:```{', '.join(kept)[:1900]}```")
        else:
            await ctx.send(f"Some of the tags were filtered out.\n\nOutput:```{', '.join(kept)[:1900]}```")



    async def tag_ban_import(ctx, compare_type: str) -> None:
        """compare_type: 'exact', 'included' or 'regex' (like tag_ban, exact and included bans of the same tag replace each other)"""
        if not ctx.message.attachments or not ctx.message.attachments[0].filename.lower().endswith(".txt"):
            await ctx.send("No .txt attachment found. Needs a .txt file with one entry per line.")
            return
        lines = [line.strip() for line in (await ctx.message.attachments[0].read()).decode("utf-8-sig", errors="replace").splitlines() if line.strip()]
        if len(lines) > 10000:
            await ctx.send("Error: File is too large for the tagban functionality.")
            return

        existing = {(utl_s.alphanum(s) if t != "regex" else s, t) for s, t in utl_m.unwanted_tags()}
        added, invalid = [], 0
        for line in lines:
            entry = line if compare_type == "regex" else line.lower()
            key   = (entry if compare_type == "regex" else utl_s.alphanum(entry), compare_type)
            if key in existing:
                continue
            if compare_type == "regex":
                try:
                    re.compile(entry)
                except re.error:
                    invalid += 1
                    continue
            existing.add(key)
            added.append(entry)

        if compare_type != "regex":
            TagFunctions.remove_ban_entries(TagFunctions.matching_bans(added))
        conB = sqlite3.connect('databases/botsettings.db')
        conB.cursor().executemany("INSERT INTO unwanted_tags VALUES (?, ?, ?)", [(entry, compare_type, f"import {utl_s.utcnow_string()}") for entry in added])
        conB.commit()
        await ctx.send(f"Added {len(added)} items to the tagban database ({compare_type})." + (f"\n{invalid} invalid regular expressions skipped." if invalid else ""))



    async def tag_ban_export(ctx) -> None:
        rows  = utl_m.unwanted_tags()
        files = []
        for compare_type, filename in [("exact", "tagban_norm.txt"), ("included", "tagban_phrases.txt"), ("regex", "tagban_regex.txt")]:
            entries = sorted(s.strip() for s, t in rows if t == compare_type)
            files.append(discord.File(io.BytesIO('\n'.join(entries).encode("utf-8")), filename=filename))
        await ctx.send("Here are the full lists of banned tags, banned phrases and regex match exclusions (left out of now playing and the genre stats).", files=files)



    #########################################################################################################
    ##                                            genre aliases                                            ##
    #########################################################################################################


    def split_alias(text: str):
        """(spelling, genre) of 'spelling > genre' (also '=', ';' or ' to '), None without a separator"""
        for separator in [">", "=", ";", " to "]:
            if separator in text:
                alias, canonical = [x.strip() for x in text.split(separator, 1)]
                return (alias, canonical) if alias and canonical else None
        return None



    def genre_alias_works(alias: str, canonical: str) -> bool:
        """whether the alias would make the spelling count as the genre (False if it would make a loop with the other aliases), changes nothing"""
        key   = utl_ge.normalise_tag(alias, False)
        pairs = [p for p in utl_m.genre_aliases() if utl_ge.normalise_tag(p[0], False) != key] + [(alias, canonical)]
        return utl_ge.alias_works(pairs, alias, canonical) # (on a copy: the aliases in use stay untouched meanwhile)



    def genre_alias_change(alias: str, canonical: str = None) -> int:
        """adds the alias (replacing one of the same spelling) or removes it (canonical None), reloads the aliases, returns the number of rows removed"""
        key  = utl_ge.normalise_tag(alias, False)
        conB = sqlite3.connect('databases/botsettings.db')
        curB = conB.cursor()
        same = [a for a, _ in utl_m.genre_aliases() if utl_ge.normalise_tag(a, False) == key]
        for spelling in same:
            curB.execute("DELETE FROM genre_aliases WHERE alias = ?", (spelling,))
        if canonical is not None:
            curB.execute("INSERT INTO genre_aliases VALUES (?, ?, ?)", (alias.lower(), canonical.lower(), f"added {utl_s.utcnow_string()}"))
        conB.commit()
        utl_m.load_genre_aliases()
        return len(same)



    async def genre_alias(ctx, text: str) -> None:
        words  = text.split(maxsplit=1)
        action = utl_s.alphanum(words[0]) if words else "list"
        rest   = words[1].strip() if len(words) > 1 else ""

        if action in ["add", "set", "new"]:
            pair = TagFunctions.split_alias(rest)
            if pair is None:
                await ctx.send(f"Use e.g. `{ctx.bot.prfx}genrealias add trve kvlt > black metal`.")
                return
            alias, canonical = pair
            alias_key = utl_ge.normalise_tag(alias, False)
            if len(alias_key) <= 2 or len(utl_ge.normalise_tag(canonical, False)) <= 2:
                await ctx.send("Spelling and genre need more than 2 letters or digits.")
                return
            # already the same genre, maybe through the opposite alias
            if utl_ge.normalise_tag(alias) == utl_ge.normalise_tag(canonical):
                reverse = [a for a, c in utl_m.genre_aliases() if utl_ge.normalise_tag(a, False) == utl_ge.normalise_tag(canonical, False)]
                hint = f" To turn an alias around, first remove `{utl_s.shorten(reverse[0], 50)}` with `{ctx.bot.prfx}genrealias remove {utl_s.shorten(reverse[0], 50)}`." if reverse else ""
                await ctx.send(f"These already count as the same genre.{hint}")
                return
            if not await asyncio.to_thread(TagFunctions.genre_alias_works, alias, canonical):
                await ctx.send(f"Error: `{utl_s.shorten(alias, 50)}` can't be an alias of `{utl_s.shorten(canonical, 50)}`, because this would make a loop with other aliases.")
                return
            replaced = await asyncio.to_thread(TagFunctions.genre_alias_change, alias, canonical)
            verb = "Changed" if replaced else "Added"
            await ctx.send(f"{verb} genre alias: `{utl_s.shorten(alias.lower(), 80)}` now counts as `{utl_s.shorten(canonical.lower(), 80)}`.")

        elif action in ["remove", "delete", "del", "rm"]:
            if not rest:
                await ctx.send(f"Use e.g. `{ctx.bot.prfx}genrealias remove trve kvlt`.")
                return
            alias   = (TagFunctions.split_alias(rest) or (rest,))[0]
            removed = await asyncio.to_thread(TagFunctions.genre_alias_change, alias)
            await ctx.send(f"Removed genre alias `{utl_s.shorten(alias.lower(), 80)}`." if removed else f"There is no genre alias `{utl_s.shorten(alias.lower(), 80)}`. (Built-in aliases can't be removed.)")

        elif action in ["list", "show", "all"]:
            aliases = await asyncio.to_thread(utl_m.genre_aliases)
            if not aliases:
                await ctx.send(f"No genre aliases added yet (only the {len(GENRE_ALIASES)} built-in ones). Add one with `{ctx.bot.prfx}genrealias add <spelling> > <genre>`.")
                return
            lines = [f"{alias} > {canonical}" for alias, canonical in aliases]
            text  = '\n'.join(lines)
            if len(text) > 1850:
                await ctx.send(f"{len(lines)} genre aliases (plus {len(GENRE_ALIASES)} built-in ones):", file=discord.File(io.BytesIO(text.encode("utf-8")), filename="genre_aliases.txt"))
            else:
                await ctx.send(f"{len(lines)} genre aliases (plus {len(GENRE_ALIASES)} built-in ones):```{text}```")
        else:
            await ctx.send("Use `add <spelling> > <genre>`, `remove <spelling>` or `list`.")



    #########################################################################################################
    ##                                             tag settings                                            ##
    #########################################################################################################


    def tag_settings_text(settings: dict) -> str:
        def value(name: str) -> str:
            v = settings[name]
            if name in STAT_SETTINGS:
                return {1: "on", 2: "only own"}.get(v, "off") if name == "server_crown" else ("on" if v == 1 else "off")
            if name == GENRE_SOURCE:
                return "off" if v == -1 else "on"
            return TAG_VALUE_NAMES.get(v, str(v))

        sections = [
            ("Your stats", STAT_SETTINGS[:6]),
            ("Spotify", ["spotify_genretags", "spotify_monthlylisteners"]),
            ("LastFM", ["lastfm_tags", "lastfm_listeners", "lastfm_total_artistplays"]),
            ("MusicBrainz", ["musicbrainz_tags", "musicbrainz_area", "musicbrainz_date"]),
            ("Metal Archives", ["metallum_tags"]),
            ("RateYourMusic (only for the genre commands)", [GENRE_SOURCE]),
            ("Other", ["redundancy_filter"]),
        ]
        text = ""
        for title, names in sections:
            text += f"**{title}**\n" + '\n'.join(f"`{name:<25}` {value(name)}" for name in names) + "\n\n"
        return text



    async def tag_settings(ctx, args: list[str]) -> None:
        prefix   = ctx.bot.prfx
        user     = ctx.author
        settings = utl_m.get_tag_settings(user.id, True)

        if len(args) == 0 or args[0].lower() in ["show", "list"]:
            help_text  = f"Change with `{prefix}tagsettings <setting> <value>`, reset with `{prefix}tagsettings reset`.\n"
            help_text += "Values for service tags: `on` (always), `standard` (only when you use that service, e.g. Spotify tags on -spx), `substitute` (standard + used when no other genre tags were found), `callable` (only with e.g. `-npx get: mb`), `off`.\n"
            help_text += "Values for your stats: `on` or `off` (server_crown also `own`: only show your own crowns)."
            embed = discord.Embed(title=f"Tag settings of {utl_t.clean_text(user.display_name)}", description=TagFunctions.tag_settings_text(settings), color=0x4A9FB1)
            embed.add_field(name="How to change", value=help_text[:1024], inline=False)
            embed.set_footer(text=f"These settings apply to {prefix}npx, {prefix}spx, {prefix}mbx, {prefix}apx, {prefix}fmx and {prefix}fnpx.")
            await ctx.send(embed=embed)
            return

        if args[0].lower() in ["reset", "default"]:
            utl_m.set_tag_settings(user, dict(USER_DEFAULT_SETTINGS))
            await ctx.send("Reset your tag settings to default.")
            return

        if len(args) < 2:
            await ctx.send(f"Use `{prefix}tagsettings <setting> <value>`, see `{prefix}tagsettings` for all settings.")
            return

        # name of the setting, also without underscores
        name = args[0].lower().replace("-", "_")
        candidates = [s for s in TAG_SETTINGS if s not in RYM_SETTINGS and (s == name or s.replace("_", "") == name.replace("_", ""))]
        if not candidates:
            await ctx.send(f"Unknown setting `{utl_t.clean_text(args[0])}`. See `{prefix}tagsettings` for all settings." + (f" (Of RYM only `{GENRE_SOURCE}` is available.)" if name.startswith("rym") else ""))
            return
        name = candidates[0]

        arg = args[1].lower()
        if name in STAT_SETTINGS + [GENRE_SOURCE]:
            if name == "server_crown" and arg in ["own", "onlyown", "only_own"]:
                new = 2
            elif arg in ["on", "always", "yes"]:
                new = 1
            elif arg in ["off", "never", "no"]:
                new = -1
            else:
                await ctx.send("Value needs to be `on` or `off`" + (" (or `own`)." if name == "server_crown" else "."))
                return
        else:
            if arg not in TAG_VALUE_ARGS:
                await ctx.send("Value needs to be `on`, `standard`, `substitute`, `callable` or `off`.")
                return
            new = TAG_VALUE_ARGS[arg]
            if new == 2 and name not in GENRE_SETTINGS:
                await ctx.send("`substitute` only works for genre tag settings. Use `standard` instead.")
                return

        settings[name] = new
        utl_m.set_tag_settings(user, settings)
        shown = {1: "on", 2: "own", -1: "off"}[new] if name in STAT_SETTINGS + [GENRE_SOURCE] else TAG_VALUE_NAMES.get(new)
        await ctx.send(f"Set `{name}` to `{shown}`.")

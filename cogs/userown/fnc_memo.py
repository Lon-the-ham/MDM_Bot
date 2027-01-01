import discord
import random
import re
import sqlite3

from datetime import datetime, timezone

from cogs.utils.utl_discord  import DiscordUtils        as utl_d
from cogs.utils.utl_general  import GeneralUtils        as utl_g
from cogs.utils.utl_pages    import PageUtils           as utl_p
from cogs.utils.utl_simple   import SimpleUtils         as utl_s
from cogs.utils.utl_trans    import TransformationUtils as utl_t



SEPARATOR_ITEM     = "--------------------------"
MAX_ITEM_LENGTH    = 4000
MAX_CATEGORY_LEN   = 30
MAX_IMPORT_ROWS    = 2000
IMPORT_CATEGORY    = "import" # for the items of files without a category column
CATDISPLAY_ARGS    = ["catdisplay", "displaycat", "categorydisplay", "catsdisplay", "displaycats", "categoriesdisplay"]
DATE_ARG           = "--date"            # lists: shown by date, export/import: with date column
DATE_FORMAT        = "%Y/%m/%d-%H:%M:%S" # UTC, in export/import
DISPLAY_ARGS       = CATDISPLAY_ARGS + [DATE_ARG] # arguments of the lists that are not categories
FORBIDDEN_CATEGORY = ["to", "last", "bottom", "category", "all", "except", "roll", "r", "random", "rand"] + DISPLAY_ARGS # index words (catedit), command arguments and subcommands of blc/blx
FORBIDDEN_CHARS    = [";", ","] # separators of items and of category arguments (quotes are already cleaned to ' before the check)



class MemoFunctions():

    #########################################################################################################
    ##                                       database helper                                               ##
    #########################################################################################################


    def connect():
        conU = sqlite3.connect('databases/userdata.db')
        return conU, conU.cursor()



    def get_memo(user_id: int) -> list[list]:
        """[memo_id, content, category, utc_timestamp] of user's memo in order"""
        conU, curU = MemoFunctions.connect()
        return [[str(item[0]), str(item[1]), str(item[2] or ""), utl_s.force_integer(item[3])] for item in curU.execute("SELECT memo_id, content, category, utc_timestamp FROM memo WHERE user_id = ? ORDER BY memo_id", (user_id,)).fetchall()]



    def entry_data(memo: list[list]) -> list[list]:
        """[content, category, utc_timestamp] of the entries, e.g. for rewrite_memo"""
        return [[content, category, timestamp] for _, content, category, timestamp in memo]



    def memo_id(timestamp: int, user_id: int, number: int) -> str:
        """IDs sort in memo order: time of the change, then the number within it"""
        return f"{timestamp}_{user_id}_{str(number).zfill(5)}"



    def new_memo_ids(user_id: int, n: int) -> list[str]:
        """n new memo IDs that sort after all existing entries of the user"""
        now      = utl_s.utcnow()
        existing = [entry[0] for entry in MemoFunctions.get_memo(user_id)]
        prefix   = f"{now}_{user_id}_"
        # highest number of this second (not the count: after a deletion the count would repeat an existing ID)
        offset   = max([utl_s.force_integer(memo_id.removeprefix(prefix)) for memo_id in existing if memo_id.startswith(prefix)], default=0)
        return [MemoFunctions.memo_id(now, user_id, offset + i) for i in range(1, n + 1)]



    def append_entries(user, entries: list[list]) -> None:
        """entries: [content, category] or [content, category, utc_timestamp] (e.g. imported, otherwise now), appended at the end of the memo"""
        ids  = MemoFunctions.new_memo_ids(user.id, len(entries))
        now  = utl_s.utcnow()
        conU, curU = MemoFunctions.connect()
        for memo_id, entry in zip(ids, entries):
            content, category = entry[:2]
            timestamp         = entry[2] if len(entry) > 2 and entry[2] else now
            curU.execute("INSERT INTO memo VALUES (?, ?, ?, ?, ?, ?)", (memo_id, user.id, str(user.name), content, category, timestamp))
        conU.commit()



    def rewrite_memo(user, entries: list[list]) -> None:
        """replaces the user's memo with entries [content, category, utc_timestamp] in the given order (timestamps as given, 0 = unknown)"""
        now  = utl_s.utcnow()
        conU, curU = MemoFunctions.connect()
        curU.execute("DELETE FROM memo WHERE user_id = ?", (user.id,))
        for i, (content, category, timestamp) in enumerate(entries, start=1):
            curU.execute("INSERT INTO memo VALUES (?, ?, ?, ?, ?, ?)", (MemoFunctions.memo_id(now, user.id, i), user.id, str(user.name), content, category, timestamp))
        conU.commit()



    def delete_ids(memo_ids: list[str]) -> None:
        conU, curU = MemoFunctions.connect()
        for memo_id in memo_ids:
            curU.execute("DELETE FROM memo WHERE memo_id = ?", (memo_id,))
        conU.commit()



    #########################################################################################################
    ##                                            parsing                                                  ##
    #########################################################################################################


    def category_name(text: str) -> str:
        """a category name written as stored (e.g. '[Rock Music]' -> 'rock_music'), without validity check (e.g. to find existing categories)"""
        name = utl_t.clean_text(text).replace("[", "").replace("]", "").strip().replace(" ", "_")
        return name.lower()[:MAX_CATEGORY_LEN]



    def valid_category(name: str) -> bool:
        """for a name as stored (see category_name)"""
        if name == "":
            return True
        if utl_s.represents_integer(name) or any(c in name for c in FORBIDDEN_CHARS):
            return False
        return name not in FORBIDDEN_CATEGORY



    def clean_category(text: str) -> str:
        """category as stored, '' for default/invalid names"""
        name = MemoFunctions.category_name(text)
        if name == "default" or not MemoFunctions.valid_category(name):
            return ""
        return name



    def checked_category(text: str) -> str:
        """category as stored, raises ValueError with the message for the user if the name is invalid"""
        category = MemoFunctions.clean_category(text)
        if category == "" and MemoFunctions.category_name(text) not in ["", "default"]:
            raise ValueError(f"`{utl_t.clean_text(text).strip()[:MAX_CATEGORY_LEN]}` is not a valid category.")
        return category



    def display_category(category: str) -> str:
        """lower case (also older stored names with capitals), 'default' for none"""
        return category.strip().lower() or "default"



    def is_separator(item: str) -> bool:
        """separator line: only dashes (also older ones of another length)"""
        return item.strip() != "" and set(item.strip()) == {"-"}



    def clean_item(text: str) -> str:
        """single line (line breaks would split the item in exports), '' or '-' as separator line"""
        item = ' '.join(utl_t.clean_text(text).split())
        if item in ["", "-"]:
            return SEPARATOR_ITEM
        return utl_s.shorten(item, MAX_ITEM_LENGTH)



    def parse_items(text: str, strict: bool = True) -> list[list[str]]:
        """items separated by semicolons, a [category] in front of an item applies to it and all following items
        strict: ValueError for an invalid category (otherwise the default category is used)"""
        entries  = []
        category = ""
        parts    = text.split(";")
        if len(parts) > 1 and parts[-1].strip() == "":
            parts.pop() # trailing semicolon (empty parts between semicolons stay separator lines)
        for part in parts:
            part = part.strip()
            if part.startswith("[") and "]" in part:
                category_text, part = part[1:].split("]", 1)
                if strict:
                    category = MemoFunctions.checked_category(category_text)
                else:
                    category = MemoFunctions.clean_category(category_text)
            entries.append([MemoFunctions.clean_item(part), category])
        return entries



    def parse_indices(args: list[str], length: int) -> tuple[list[int], str]:
        """indices (1-based) from arguments like '5', '1 4 17', '5 to 9', 'last', 'last 3', returns (indices, error)"""
        args = ' '.join(args).replace(",", " ").replace(";", " ").lower().split()
        if len(args) == 0:
            return [], "Command needs index arguments."
        if length == 0:
            return [], "The backlog is empty."

        def invalid_text(invalid: list[int]) -> str:
            return f"Invalid index: {', '.join(str(i) for i in invalid)} (your memo has {length} entries)."

        if args[0] in ["last", "bottom"]:
            if len(args) > 2:
                return [], "Argument error: after `last` there can only be one number, e.g. `last 3`."
            n = 1
            if len(args) == 2:
                if not utl_s.represents_integer(args[1]) or int(args[1]) < 1:
                    return [], "Argument error: after `last` there needs to be a positive integer."
                n = int(args[1])
            return list(range(max(1, length + 1 - n), length + 1)), ""

        if len(args) == 3 and args[1] == "to":
            if not (utl_s.represents_integer(args[0]) and utl_s.represents_integer(args[2])):
                return [], "Argument error: `to` needs integers around it, e.g. `5 to 9`."
            start, end = int(args[0]), int(args[2])
            invalid    = [i for i in [start, end] if i < 1 or i > length]
            if invalid:
                return [], invalid_text(invalid)
            if start > end:
                return [], "Argument error: the range needs to go from the smaller to the larger index, e.g. `5 to 9`."
            return list(range(start, end + 1)), ""

        if not all(utl_s.represents_integer(a) for a in args):
            return [], "Arguments need to be integers."
        indices = list(dict.fromkeys(int(a) for a in args))
        invalid = [i for i in indices if i < 1 or i > length]
        if invalid:
            return [], invalid_text(invalid)
        return indices, ""



    def position(word: str, last: int) -> int:
        """index for an integer, 'top' (also 'first', 'start') or 'bottom' (also 'last', 'end') = last, 0 if invalid"""
        word = word.lower()
        if word in ["top", "first", "start"]:
            return 1
        if word in ["bottom", "last", "end"]:
            return last
        return int(word) if utl_s.represents_integer(word) else 0



    def date_text(timestamp: int) -> str:
        """UTC date in DATE_FORMAT, '' if unknown"""
        if not timestamp:
            return ""
        return datetime.fromtimestamp(timestamp, timezone.utc).strftime(DATE_FORMAT)



    def parse_date(text: str):
        """UTC timestamp of a date in DATE_FORMAT, None if it isn't one"""
        try:
            return int(datetime.strptime(text.strip(), DATE_FORMAT).replace(tzinfo=timezone.utc).timestamp())
        except ValueError:
            return None



    def pages(lines: list[str], max_chars: int = 1500, max_lines: int = 15) -> list[str]:
        result = [""]
        count  = 0
        for line in lines:
            if result[-1] and (count >= max_lines or len(result[-1]) + len(line) > max_chars):
                result.append("")
                count = 0
            result[-1] += line + "\n"
            count += 1
        return result if result != [""] else ["*empty*"]



    def item_line(index: int, entry: list, display_cat: bool) -> str:
        content = utl_s.shorten(entry[1], 300)
        return f"`{index}`.  {content}" + (f" `[{MemoFunctions.display_category(entry[2])}]`" if display_cat else "")



    #########################################################################################################
    ##                                  list arguments                                                     ##
    #########################################################################################################


    def argument_words(rest: list[str]) -> list[str]:
        """arguments split at spaces and commas, lower case (e.g. to find displaycat or --date)"""
        return [word.lower() for word in re.split(r"[\s,]+", ' '.join(rest)) if word]



    def category_tokens(rest: list[str]) -> list[str]:
        """category arguments as written: separated by spaces or commas, a name in brackets as one (e.g. '[rock music]'),
        empty ones and display arguments (displaycat, --date) left out"""
        tokens = re.findall(r"\[[^\]]*\]|[^\s,]+", ' '.join(rest))
        return [token for token in tokens if token.strip("[] ") and token.lower() not in DISPLAY_ARGS]



    def category_parts(rest: list[str]) -> list[str]:
        """category arguments written like stored ones, [] if there are none"""
        return [MemoFunctions.category_name(token) for token in MemoFunctions.category_tokens(rest)]



    def category_args(rest: list[str]) -> list[str]:
        """category arguments written like stored ones (no category: 'default')"""
        return MemoFunctions.category_parts(rest) or ["default"]



    def selected(entry: list, categories: list[str], include: bool) -> bool:
        """whether the entry is shown/rolled: include None = all entries, True = only the categories (blc), False = all others (blx)"""
        if include is None:
            return True
        return (MemoFunctions.display_category(entry[2]) in categories) == include



    def shows_categories(rest: list[str]) -> bool:
        return any(word in CATDISPLAY_ARGS for word in MemoFunctions.argument_words(rest))



    def by_date(rest: list[str]) -> bool:
        return DATE_ARG in MemoFunctions.argument_words(rest)



    def display_order(memo: list[list], rest: list[str]) -> list[tuple[int, list]]:
        """(index, entry) of the memo, with argument --date by date (oldest first): only shown like that, the index stays the position in the memo"""
        numbered = list(enumerate(memo, start=1))
        if MemoFunctions.by_date(rest):
            numbered.sort(key=lambda pair: pair[1][3])
        return numbered



    #########################################################################################################
    ##                                            showing                                                  ##
    #########################################################################################################


    async def show(ctx, args: list[str], include: bool = None) -> None:
        """memo of the author (or mentioned member): include None = all (bl), True = only the given categories (blc), False = without them (blx)"""
        user, colour, rest = utl_d.fetch_member_and_colour(ctx, args)
        categories  = MemoFunctions.category_args(rest)
        display_cat = MemoFunctions.shows_categories(rest)
        memo = MemoFunctions.get_memo(user.id)
        name = utl_t.clean_text(user.display_name)

        lines = [MemoFunctions.item_line(i, entry, display_cat) for i, entry in MemoFunctions.display_order(memo, rest) if MemoFunctions.selected(entry, categories, include)]

        if include is None:
            header = f"Backlog/Memo of {name} ({len(memo)})"
        else:
            header = f"Backlog {'' if include else 'without '}[{'/'.join(categories)}] of {name} ({len(lines)}/{len(memo)})"
        if MemoFunctions.by_date(rest):
            header += " by date"
        await utl_d.embed_pages(ctx, header[:256], MemoFunctions.pages(lines), colour, "")



    async def show_full(ctx, args: list[str]) -> None:
        user, colour, rest = utl_d.fetch_member_and_colour(ctx, args)
        display_cat = MemoFunctions.shows_categories(rest)
        memo  = MemoFunctions.get_memo(user.id)
        lines = [MemoFunctions.item_line(i, entry, display_cat) for i, entry in MemoFunctions.display_order(memo, rest)] or ["*empty*"]
        header = f"Full memo of {utl_t.clean_text(user.display_name)} ({len(memo)})" + (" by date" if MemoFunctions.by_date(rest) else "")
        await utl_d.multi_embed_message(ctx, header[:256], lines, colour, "")



    async def show_index(ctx, args: list[str]) -> None:
        user, colour, rest = utl_d.fetch_member_and_colour(ctx, args)
        memo = MemoFunctions.get_memo(user.id)
        indices, error = MemoFunctions.parse_indices(rest, len(memo))
        if error:
            await ctx.send(f"Error: {error}")
            return

        name   = utl_t.clean_text(user.display_name)
        header = f"Memo of {name} at index{'es' if len(indices) > 1 else ''}: {', '.join(str(i) for i in indices)}"
        def details(entry) -> str:
            added = f"<t:{entry[3]}:f>" if entry[3] else "unknown" # discord timestamp: in the viewer's time zone
            return f"`[category: {MemoFunctions.display_category(entry[2])}]` added: {added}"
        contents = [f"`{i}`.  {memo[i-1][1][:4000]}\n{details(memo[i-1])}" for i in indices]
        await utl_d.embed_pages(ctx, header[:256], contents, colour, "")



    async def show_category_list(ctx, args: list[str]) -> None:
        user, colour, rest = utl_d.fetch_member_and_colour(ctx, args)
        memo   = MemoFunctions.get_memo(user.id)
        counts = {}
        for entry in memo:
            category = MemoFunctions.display_category(entry[2])
            counts[category] = counts.get(category, 0) + 1

        lines  = [f"{category}   ({counts[category]})" for category in sorted(counts, reverse=("reversed" in [a.lower() for a in rest]))]
        header = f"Backlog categories of {utl_t.clean_text(user.display_name)} ({len(counts)})"
        await utl_d.embed_pages(ctx, header[:256], MemoFunctions.pages(lines, 1000, 20), colour, f"with {len(memo)} items in total")



    async def search(ctx, args: list[str]) -> None:
        user, colour, rest = utl_d.fetch_member_and_colour(ctx, args)
        terms = [utl_s.alphanum(arg) for arg in rest]
        terms = [term for term in terms if term]
        if len(terms) == 0:
            await ctx.send(f"Use `{ctx.bot.prfx}search` with search terms to get a list of matching items from your backlog.")
            return

        memo  = MemoFunctions.get_memo(user.id)
        lines = [MemoFunctions.item_line(i, entry, True) for i, entry in enumerate(memo, start=1) if all(term in utl_s.alphanum(entry[1]) for term in terms)]
        header = f"Backlog search [{','.join(terms)}] of {utl_t.clean_text(user.display_name)} ({len(lines)}/{len(memo)})"
        await utl_d.embed_pages(ctx, header[:256], MemoFunctions.pages(lines), colour, "")



    async def roll(ctx, args: list[str], mode: str = None) -> None:
        """mode: None (all or given categories, 'except' as 1st arg excludes), 'blc' or 'blx'"""
        user, _, rest = utl_d.fetch_member_and_colour(ctx, args)
        tokens = MemoFunctions.category_tokens(rest) # (without display args, also for the mode: `blr --date` rolls from all)
        if mode is None:
            if len(tokens) == 0:
                mode = "all"
            elif tokens[0].lower() == "except": # (also 'except,')
                mode, tokens = "blx", tokens[1:]
            else:
                mode = "blc"
        include    = {"all": None, "blc": True, "blx": False}[mode]
        categories = MemoFunctions.category_args(tokens) # as shown by blc/blx

        memo       = MemoFunctions.get_memo(user.id)
        candidates = [(i, entry) for i, entry in enumerate(memo, start=1) if not MemoFunctions.is_separator(entry[1]) and MemoFunctions.selected(entry, categories, include)]
        if len(candidates) == 0:
            await ctx.send(f"Nothing to roll from... {utl_g.emoji('disappointed')}")
            return

        index, entry = random.choice(candidates)
        await ctx.send(f"🎲 D{len(candidates)}-bl roll says:\n`{utl_s.shorten(entry[1], 300)}`\n(index: {index}) | [cat: {MemoFunctions.display_category(entry[2])}]")



    #########################################################################################################
    ##                                            editing                                                  ##
    #########################################################################################################


    async def add(ctx, text: str) -> None:
        if text.strip() == "":
            await ctx.send("Command needs items to add (or `-` for a separator line).")
            return
        try:
            entries = MemoFunctions.parse_items(text)
        except ValueError as e:
            await ctx.send(f"Error: {e}")
            return
        MemoFunctions.append_entries(ctx.author, entries)
        if len(entries) == 1:
            item = entries[0][0]
            await ctx.send(f"Added `{utl_s.shorten(item, 1900)}` to backlog. {utl_g.emoji('yay')}")
        else:
            await ctx.send(f"Added `{len(entries)}` entries to backlog. {utl_g.emoji('yay')}")



    async def delete(ctx, args: list[str]) -> None:
        memo = MemoFunctions.get_memo(ctx.author.id)
        if len(memo) == 0:
            await ctx.send("You don't have any items in your backlog/memo to delete!")
            return
        indices, error = MemoFunctions.parse_indices(args, len(memo))
        if error:
            await ctx.send(f"Error: {error}")
            return
        if len(indices) >= len(memo) and len(memo) > 1:
            await ctx.send(f"{utl_g.emoji('shaking')} Are you sure you want to delete your entire backlog? {utl_g.emoji('attention')}\nI'm guessing this was unintentional... please use `{ctx.bot.prfx}clearall` if it wasn't.")
            return

        MemoFunctions.delete_ids([memo[i-1][0] for i in indices])
        if len(indices) == 1:
            await ctx.send(f"Deleted `{memo[indices[0]-1][1][:1900]}` from your backlog!")
        else:
            await ctx.send(f"Deleted `{len(indices)}` entries from your backlog!")



    async def edit(ctx, args: list[str]) -> None:
        memo = MemoFunctions.get_memo(ctx.author.id)
        if len(memo) == 0:
            await ctx.send("You don't have any items in your backlog/memo to edit!")
            return
        if len(args) == 0:
            await ctx.send("Missing argument.")
            return

        index = MemoFunctions.position(args[0], len(memo))
        if index < 1 or index > len(memo):
            await ctx.send(f"1st argument needs to be an index between 1 and {len(memo)} (or `last`).")
            return
        if len(args) == 1:
            await ctx.send("Command needs the new item text after the index (or `-` for a separator line).")
            return

        text = ' '.join(args[1:])
        if ";" in text or text.startswith("["):
            await ctx.send(f"Edit changes the text of one item: no `;` or `[category]` (use `{ctx.bot.prfx}catedit` for the category).")
            return

        new_item = MemoFunctions.clean_item(text)
        conU, curU = MemoFunctions.connect()
        curU.execute("UPDATE memo SET content = ? WHERE memo_id = ?", (new_item, memo[index-1][0]))
        conU.commit()
        await ctx.send(f"Updated `{memo[index-1][1][:900]}` ➡️ `{new_item[:900]}` {utl_g.emoji('note')}!")



    async def clear_all(ctx) -> None:
        memo = MemoFunctions.get_memo(ctx.author.id)
        if len(memo) == 0:
            await ctx.send("Your backlog is already empty.")
            return
        if not await utl_d.confirmation_check(ctx, f"Are you sure you want to clear all **{len(memo)}** entries from your backlog/memo? {utl_g.emoji('attention')}\nRespond with `yes` or click ✅ to delete everything."):
            return
        MemoFunctions.delete_ids([entry[0] for entry in memo])
        await ctx.send(f"Cleared entire backlog. {utl_g.emoji('unleashed')}")



    async def clear_categories(ctx, args: list[str]) -> None:
        categories = MemoFunctions.category_parts(args)
        if len(categories) == 0: # e.g. `clearcat []`: not the default category
            await ctx.send("Command needs category arguments.")
            return
        memo = MemoFunctions.get_memo(ctx.author.id)
        if "default" in categories:
            categories.append("")
        to_delete = [entry for entry in memo if entry[2].lower() in categories]
        if len(to_delete) == 0:
            await ctx.send("There are no entries of these categories in your backlog.")
            return

        shown = utl_s.shorten(', '.join(c for c in categories if c), 1500)
        if not await utl_d.confirmation_check(ctx, f"Are you sure you want to delete all **{len(to_delete)}** entries of categories `{shown}` from your backlog/memo? {utl_g.emoji('attention')}\nRespond with `yes` or click ✅ to delete them."):
            return
        MemoFunctions.delete_ids([entry[0] for entry in to_delete])
        await ctx.send(f"Cleared categories {shown}. {utl_g.emoji('unleashed')}\n({len(to_delete)} items)")



    async def suggest(ctx, text: str) -> None:
        text  = utl_t.clean_text(text).replace("▪️", " ")
        text  = re.sub(r"<@[!&]?\d+>", "", text) # user and role mentions (they would end up in backlogs)
        items, _, info = text.partition("|")
        items = items.strip()
        if items == "":
            await ctx.send("Command needs an item to recommend.")
            return
        if len(items) > 2000:
            await ctx.send("Error: The items can have at most 2000 characters (the extra info after `|` doesn't count).") # cut items would end up in backlogs
            return
        # one item per line, without empty parts and separators (they aren't added anyway, and each ; becomes 3 characters)
        items = " ;\n".join(part.strip() for part in items.split(";") if part.strip() not in ["", "-"])

        try:
            entries = [entry for entry in MemoFunctions.parse_items(items) if not MemoFunctions.is_separator(entry[0])] # as added by recommendation_entries
        except ValueError as e:
            await ctx.send(f"Error: {e}")
            return
        if len(entries) == 0:
            await ctx.send("Command needs an item to recommend (not only separators or a category).")
            return

        # the items are read back from this format by recommendation_entries
        description = f"**{items}**\n▪️"
        if len(description) > 4096: # (with at least one character per item at most about twice the 2000 typed characters)
            await ctx.send("Error: Too many items for one recommendation.")
            return
        info = info.strip()
        room = min(1500, 4096 - len(description) - len("\n [...]"))
        if info and room > 0:
            description += f"\n{info[:room]}" + (" [...]" if len(info) > room else "")

        embed = discord.Embed(title="Recommendation", description=description, color=0x30D5C8)
        embed.set_footer(text="React with 📝 to add it to your backlog.")
        embed.set_thumbnail(url="https://i.imgur.com/8IsAjV6.png")
        message = await ctx.send(embed=embed)

        utl_p.save_single(ctx.bot, "recommendation", message, ctx.author)
        await message.add_reaction("📝")



    def recommendation_entries(description: str) -> list[list[str]]:
        """[content, category] of the items of a recommendation embed (see suggest), parsed like added items"""
        items = description.split("▪️")[0].strip().removeprefix("**").removesuffix("**")
        return [entry for entry in MemoFunctions.parse_items(items, strict=False) if not MemoFunctions.is_separator(entry[0])]



    #########################################################################################################
    ##                                          reordering                                                 ##
    #########################################################################################################


    async def swap(ctx, args: list[str]) -> None:
        memo = MemoFunctions.get_memo(ctx.author.id)
        if len(memo) < 2:
            await ctx.send("Backlog too small for that.")
            return
        indices, error = MemoFunctions.parse_indices(args, len(memo))
        if error or len(indices) < 2:
            await ctx.send(f"Error: {error or 'Command needs at least 2 different indices.'}")
            return

        # rotate: entry at indices[k] moves to indices[k+1]
        entries = MemoFunctions.entry_data(memo)
        new     = list(entries)
        for k, i in enumerate(indices):
            j = indices[(k + 1) % len(indices)]
            new[j-1] = entries[i-1]
        MemoFunctions.rewrite_memo(ctx.author, new)
        await ctx.send("Swapped/rotated entries!")



    async def shift(ctx, args: list[str]) -> None:
        memo   = MemoFunctions.get_memo(ctx.author.id)
        length = len(memo)
        args   = [a.lower() for a in args]
        if length < 2:
            await ctx.send("Backlog too small for that.")
            return
        if len(args) < 3 or args[-2] != "to":
            await ctx.send(f"Error: Command needs item indices and exactly 1 target index, separated by a `to`.\ne.g. `{ctx.bot.prfx}shift 14 15 16 to 1`")
            return

        target = MemoFunctions.position(args[-1], length)
        if target < 1 or target > length:
            await ctx.send(f"Error: Target index invalid (needs to be `top`, `bottom` or an integer between 1 and {length}).")
            return
        indices, error = MemoFunctions.parse_indices(args[:-2], length)
        if error:
            await ctx.send(f"Error: {error}")
            return

        entries = MemoFunctions.entry_data(memo)
        bulk    = [entries[i-1] for i in indices]
        if target == length:
            target = length + 1 # 'bottom': all other entries stay above
        before  = [entry for i, entry in enumerate(entries, start=1) if i not in indices and i < target]
        after   = [entry for i, entry in enumerate(entries, start=1) if i not in indices and i >= target]
        MemoFunctions.rewrite_memo(ctx.author, before + bulk + after)
        await ctx.send(f"Shifted `{len(bulk)}` list item(s)!")



    async def sort_by_date(ctx) -> None:
        """reorders the memo by the date the items were added (oldest first), replacing the manual order"""
        memo = MemoFunctions.get_memo(ctx.author.id)
        if len(memo) < 2:
            await ctx.send("Backlog too small for that.")
            return
        if not await utl_d.confirmation_check(ctx, f"Are you sure you want to sort your backlog by date? Your own order of the **{len(memo)}** entries will be lost. {utl_g.emoji('attention')}\nRespond with `yes` or click ✅ to continue.\n-# (To only see it by date use `{ctx.bot.prfx}bl {DATE_ARG}`.)"):
            return
        memo = MemoFunctions.get_memo(ctx.author.id) # again: items may have been added while waiting for the confirmation
        MemoFunctions.rewrite_memo(ctx.author, sorted(MemoFunctions.entry_data(memo), key=lambda entry: entry[2])) # stable: same dates keep their order
        await ctx.send(f"Sorted your backlog by date! {utl_g.emoji('note')}")



    async def insert(ctx, args: list[str]) -> None:
        memo = MemoFunctions.get_memo(ctx.author.id)
        if len(args) < 1:
            await ctx.send("Error: Command needs arguments.")
            return

        index = MemoFunctions.position(args[0], len(memo) + 1) # 'bottom': after the last entry
        if index < 1 or index > len(memo) + 1:
            await ctx.send(f"Error: 1st argument needs to be `top`, `bottom` or an integer between 1 and {len(memo) + 1}.")
            return
        if len(args) == 1:
            await ctx.send("Error: Command needs items to insert after the index (or `-` for a separator line).")
            return

        try:
            items = MemoFunctions.parse_items(' '.join(args[1:]))
        except ValueError as e:
            await ctx.send(f"Error: {e}")
            return
        now     = utl_s.utcnow()
        new     = [[content, category, now] for content, category in items]
        entries = MemoFunctions.entry_data(memo)
        MemoFunctions.rewrite_memo(ctx.author, entries[:index-1] + new + entries[index-1:])
        await ctx.send(f"Inserted `{len(new)}` new entr{'y' if len(new) == 1 else 'ies'} into your backlog!")



    #########################################################################################################
    ##                                          categories                                                 ##
    #########################################################################################################


    async def category_edit(ctx, args: list[str]) -> None:
        """<indices> <category>, the category being everything after the last index argument"""
        memo = MemoFunctions.get_memo(ctx.author.id)
        args = [utl_t.clean_text(a) for a in args if a.strip()]
        if len(args) == 0:
            await ctx.send("Error: Command needs arguments.")
            return

        # the category starts with a bracket (e.g. '[top 10 albums]') or after the last integer/'last'/'to'/'bottom' argument
        split = next((k for k, arg in enumerate(args) if arg.startswith("[")), None)
        if split is None:
            split = max([k + 1 for k, arg in enumerate(args) if utl_s.represents_integer(arg) or arg.lower() in ["last", "to", "bottom"]], default=0)
        index_args, category_words = args[:split], args[split:]
        indices, error = MemoFunctions.parse_indices(index_args, len(memo))
        if error:
            await ctx.send(f"Error: {error}")
            return

        try:
            category = MemoFunctions.checked_category(' '.join(category_words))
        except ValueError as e:
            await ctx.send(f"Error: {e}")
            return

        conU, curU = MemoFunctions.connect()
        for i in indices:
            curU.execute("UPDATE memo SET category = ? WHERE memo_id = ?", (category, memo[i-1][0]))
        conU.commit()

        shown = MemoFunctions.display_category(category)
        if len(indices) == 1:
            await ctx.send(f"Changed category of `{memo[indices[0]-1][1][:1800]}` to `{shown}`!")
        else:
            await ctx.send(f"Changed category of {len(indices)} entries to `{shown}`!")



    async def category_rename(ctx, args: list[str]) -> None:
        tokens = MemoFunctions.category_tokens(args) # e.g. '[rock music] heavy metal': old 'rock_music', new 'heavy_metal'
        if len(tokens) < 2:
            await ctx.send("Error: Command needs 2 category arguments: old and new name.")
            return

        old        = MemoFunctions.category_name(tokens[0])
        old_values = ["", "default"] if old == "default" else [old]
        try:
            new = MemoFunctions.checked_category(' '.join(token.strip("[]") for token in tokens[1:]))
        except ValueError as e:
            await ctx.send(f"Error: {e}")
            return
        if MemoFunctions.display_category(new) == old:
            await ctx.send(f"Aren't those categories kinda the same...? {utl_g.emoji('hmm')}")
            return

        memo = [entry for entry in MemoFunctions.get_memo(ctx.author.id) if entry[2].lower() in old_values]
        if len(memo) == 0:
            await ctx.send(f"There is no item in your backlog with category `{old}` {utl_g.emoji('think_sceptic')}")
            return

        conU, curU = MemoFunctions.connect()
        for entry in memo:
            curU.execute("UPDATE memo SET category = ? WHERE memo_id = ?", (new, entry[0]))
        conU.commit()
        await ctx.send(f"Changed category `{old}` to `{MemoFunctions.display_category(new)}` ({len(memo)} items) {utl_g.emoji('nice')}")



    #########################################################################################################
    ##                                        import/export                                                ##
    #########################################################################################################


    def parse_file_options(args: list[str]) -> dict:
        args = [a.lower() for a in args]
        return {
            "naive":     any(a in ["simple", "naive"] for a in args),
            "sorting":   not any(a in ["unsorted", "raw", "unsort", "unsorting", "nonsort", "nosort"] for a in args),
            "header":    not any(a in ["noheader", "notitle", "headerless", "titleless"] for a in args),
            "overwrite": any(a in ["overwrite", "override", "overrule"] for a in args),
            "skip":      any(a in ["-y", "auto", "automatic", "-yes"] for a in args),
            "format":    "csv" if "csv" in args else "txt",
            "date":      DATE_ARG in args, # date column (DATE_FORMAT) as last column
        }



    def split_item(item: str) -> list[str]:
        """'first - second (extra)' -> [first, second, extra]"""
        first, sep, second = item.partition(" - ")
        parts = [first, second] if sep else [first, ""]
        k = 1 if sep else 0
        for open_char, close_char in [(" (", ")"), (" [", "]")]:
            if open_char in parts[k] and parts[k].endswith(close_char):
                parts[k], extra = parts[k].split(open_char, 1)
                return [parts[0].strip(), parts[1].strip(), extra[:-1].strip()]
        return [parts[0].strip(), parts[1].strip(), ""]



    async def import_file(ctx, args: list[str]) -> None:
        options = MemoFunctions.parse_file_options(args)
        rows    = await utl_d.read_table_attachment(ctx, MAX_IMPORT_ROWS, max_bytes=2_000_000)
        if rows is None:
            return
        has_header = len(rows) > 0 and len(rows[0]) >= 2 and rows[0][0].strip() == "CATEGORY" and rows[0][1].strip() in ["ITEM", "A"]
        if has_header:
            rows = rows[1:]
        uncategorised = not has_header and not any(any(row[1:]) for row in rows) # nothing behind the first column, e.g. the export of a chart
        if uncategorised:
            rows = [[IMPORT_CATEGORY, row[0]] for row in rows]

        if options["overwrite"]:
            if not options["skip"] and not await utl_d.confirmation_check(ctx, "Are you sure you want to overwrite your backlog? Respond with `yes` or click ✅ to continue."):
                return
            MemoFunctions.delete_ids([entry[0] for entry in MemoFunctions.get_memo(ctx.author.id)])
            await ctx.send("Cleared old backlog...")

        compared = lambda item: utl_s.alphanum(item) or item # (items of only symbols or emojis as they are)
        existing = {compared(entry[1]) for entry in MemoFunctions.get_memo(ctx.author.id)}
        entries  = []
        no_date  = 0
        for row in rows:
            cells = [utl_t.clean_text(cell).strip() for cell in row]
            timestamp = None
            if options["date"]:
                # the last column, if it is a date (or empty): without one the item gets the import time
                if len(cells) > 2 and (cells[-1] == "" or MemoFunctions.parse_date(cells[-1]) is not None):
                    timestamp = MemoFunctions.parse_date(cells.pop())
            if len(cells) > 1:
                category = MemoFunctions.clean_category(cells[0])
                if options["naive"]:
                    item = cells[1]
                else:
                    # columns A, B, X as 'A - B (X)' (as in the export)
                    a, b, x = (cells + ["", ""])[1:4]
                    item = a + (f" - {b}" if b else "") + (f" ({x})" if x else "")
            else:
                category, item = "", cells[0]
            if item.strip() == "":
                continue # e.g. a category without item (separators are written as dashes)
            item = MemoFunctions.clean_item(item)
            if compared(item) in existing and not MemoFunctions.is_separator(item):
                continue # no duplicates
            existing.add(compared(item))
            entries.append([item, category, timestamp])
            if options["date"] and timestamp is None:
                no_date += 1 # only added items (not skipped duplicates)

        MemoFunctions.append_entries(ctx.author, entries)
        note = f"\n({no_date} rows without readable date in the last column: these items got the import time)" if no_date else ""
        place = f" (category `{IMPORT_CATEGORY}`)" if uncategorised and entries else ""
        await ctx.send(f"Added {len(entries)} items to your backlog{place}.{note}")



    async def export_file(ctx, args: list[str]) -> None:
        options = MemoFunctions.parse_file_options(args)
        entries = [[MemoFunctions.display_category(entry[2]), entry[1], entry[3]] for entry in MemoFunctions.get_memo(ctx.author.id)]
        if options["sorting"]:
            entries.sort(key=lambda x: (x[0], x[1]))

        if options["naive"]:
            header = ["CATEGORY", "ITEM"]
            rows   = [[category, item] for category, item, _ in entries]
        else:
            header = ["CATEGORY", "A", "B", "X"]
            rows   = [[category] + MemoFunctions.split_item(item) for category, item, _ in entries]
        if options["date"]:
            header = header + ["DATE (UTC)"]
            rows   = [row + [MemoFunctions.date_text(timestamp)] for row, (_, _, timestamp) in zip(rows, entries)]
        if options["header"]:
            rows = [header] + rows

        text = f"Here is your memo/backlog export as {utl_d.table_format_text(options['format'])}-file! {utl_g.emoji('excited')}"
        await ctx.send(text, file=utl_d.table_file(rows, options["format"], f"memo_export_{ctx.author.id}"))

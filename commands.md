# MDM Bot commands

Full reference of all commands, with all arguments and options. In Discord, `-help` shows a short version of each, `-help <number>` the commands of a category and `-help <command>` a single command. The examples use the default prefix `-`. Commands marked with 🔒 are for moderators only, 🔒💻 only for the host of the bot.

Some commands depend on the bot's settings (API keys, server functionalities) and might not be available on every server.

1. [General Utility](#%EF%B8%8F-cog-1-general-utility)
2. [Memo](#%EF%B8%8F-cog-2-memo)
3. [Pingable Interests](#%EF%B8%8F-cog-3-pingable-interests)
4. [Roles](#%EF%B8%8F-cog-4-roles)
5. [Music NowPlaying](#%EF%B8%8F-cog-5-music-nowplaying)
6. [Music Scrobbling](#%EF%B8%8F-cog-6-music-scrobbling)
7. [Music Scrobbling Visuals](#%EF%B8%8F-cog-7-music-scrobbling-visuals)
8. [Music Info](#%EF%B8%8F-cog-8-music-info)
9. [Music Exchange](#%EF%B8%8F-cog-9-music-exchange)
10. [Shenanigans](#%EF%B8%8F-cog-10-shenanigans)
11. [YouTube Download](#%EF%B8%8F-cog-11-youtube-download)
12. [Administration of Server](#%EF%B8%8F-cog-12-administration-of-server)
13. [Administration of Settings](#%EF%B8%8F-cog-13-administration-of-settings)
14. [Administration of Bot Instance](#%EF%B8%8F-cog-14-administration-of-bot-instance)
15. [Help](#%EF%B8%8F-cog-15-help)

## ⚙️ Cog 1: General Utility

### ▶️ calc

aliases: `calculate`, `wolframalpha`, `woa`, `query`, `tellme`, `mirrormirroronthewall`

Computation via WolframAlpha

This command can be used to make simple calculations, but also to query other things that WolframAlpha can handle such as "How far is Tokyo from Osaka".

### ▶️ convert

aliases: `con`, `conv`

Converts units

Units always convert to their counterpart (Celsius ↔ Fahrenheit, km → miles, kg → pounds, ...), e.g. `-con 75F`, `-con 180 cm`, `-con 5'11`.

| Kind | Units |
|---|---|
| temperature | `C`, `F` |
| length/distance | `km`, `m`, `cm`, `mi`, `yd`, `ft`, `in` (also `5'11` notation) |
| speed | `kmh`, `mph` |
| weight/mass | `lbs`, `oz`, `kg`, `g` |
| volume | `gal`, `ukgal`, `fl oz` or `foz`, `cup`, `l`, `cl`, `ml` |
| area | `acre`, `sqm` or `m2` |
| time | `years`, `months`, `weeks`, `days`, `hours`, `minutes`, `seconds` (can be combined, e.g. `-con 1h 30min`) |

**Currencies** convert with "to" (or "in"): `-con 100 USD to EUR CHF`. Without "to" the bot converts to USD, EUR, GBP and JPY.
- Currencies can be given as code, symbol, name or country, e.g. `-con 100 taiwan dollar to japan`. If a name fits several currencies (e.g. `rupee`), the bot lists them, so you can choose one by its code.
- Several targets are best separated by commas, e.g. `-con 100 EUR to swiss franc, south africa` (at most 30 words after "to").
- `-currencies` lists the supported currencies.

**Numbers** can have thousands separators (`1'000'000.50`, `1,000,000.50` or `1.000.000,50`); a single dot is always a decimal point (`1.000` is 1).
`k`, `m` or `b` (or thousand, million, billion) count as magnitude if a unit follows (`-con 2.5k EUR`, `-con 33b JPY to USD`), if they are attached to a currency (`2.5k€`) or if the input starts with a currency (`-con $2.13m`). `5m` alone stays 5 meters.

### ▶️ currencies

aliases: `supportedcurrencies`

Shows the supported currencies for exchangerate conversion

### ▶️ gpt

aliases: `chatgpt`

Query Chat GPT

Note that this command makes an OpenAI query without any information about the user that the bot otherwise has.  
Previous conversation is only included if the bot master turned context on (then your GPT queries and answers of the past day in this channel, and a message you reply to).

### ▶️ gptset

aliases: `setgpt`

🔒 GPT settings of bot (for all servers)

Use arg `context` with `on` or `off` to enable/disable context messages.  
Use arg `systemrole` to set "personality" of the AI respondent.  
Use arg `model` to set the OpenAI model.

Use without argument to see settings.

### ▶️ img

aliases: `image`

Google image search

(the API allows only 100 queries per day)

### ▶️ languages

aliases: `language`

list of supported translation languages

(`-tr languages` shows it as well)

### ▶️ ltr

aliases: `libretranslate`, `ltranslate`

Translates using LibreTranslate

Use `-ltrx` to also get information about the detected language of your query and the translator's confidence.

### ▶️ ltrx

aliases: `libretranslatex`, `ltranslatex`

Translates using LibreTranslate (with detection info)

### ▶️ quickpoll

aliases: `qp`

Quickpoll

Default adds 2 reacts: yes/no.  
With `-qp <question> options: <list of things separated by commas>` you can create an embed with up to 20 options.

(🔒 By making the 1st argument a #channel mention you can send it over to that channel.)

### ▶️ react

aliases: `reaction`, `reactions`

🔒 Add reactions

Write `-react <channel> <message id> <reactions>` to add reactions to a message.

### ▶️ remind

aliases: `remindme`

Sets a reminder

First comes the time, then the reminder text:
- `in` and a time period: `-remind in 5 hours blablabla`
- `at` and a point in time in the future as UNIX timestamp: `-remind at 2023668360 blablabla`

`in`/`at` can also be left out, e.g. `-remind 5h blablabla`. Decimals like `1.5h` work too, and so do Discord timestamps like `<t:2023668360:f>`.

Members with manage server permission can set reminders for others by putting the user first: `-remind @user in 5 hours blablabla`. Only that user can then see and remove the reminder.

Use `-reminders` to see or remove your reminders. Mods can set recurring reminders with [`-remind recurring`](#%EF%B8%8F-remind-recurring).

### ▶️ remind recurring

aliases: `repeating`, `recurringly`, `repeatingly`, `repeatedly`

🔒 set a recurring reminder

`-remind recurring <unix timestamp> ;; <interval> ;; <channel> ;; <title> ;; <text> ;; <title link> ;; <thumbnail url> ;; <ping list> ;; <emoji>`

The arguments are separated with double-semicolons. Only the first two are needed:

| # | Argument | |
|---|---|---|
| 1 | first reminder | point in time in the future, as UNIX timestamp (required) |
| 2 | interval | `daily`, `weekly`, `fortnightly`, `monthly` (optionally `monthly on 17th`), `yearly` (optionally `yearly on march 5th`) or another time period like `every 30 days`, `every 2nd week`, `every 3rd month` (required) |
| 3 | channel | channel of this server |
| 4 | title | embed title |
| 5 | text | embed text, can contain `\n` for line breaks and `emoji:<name>` |
| 6 | title link | can contain blocks like `[month:last_week]` or `[year:this_month]`, which are replaced by that month/year number each time (a week counts as the month/year of its sunday) |
| 7 | thumbnail url | |
| 8 | ping list | comma-separated list of user IDs (or mentions) to ping |
| 9 | emoji | sent together with the pings |

With a given day (e.g. `monthly on 17th`) the next reminder after the first one is on the next such day.

Empty arguments still need their double-semicolon, e.g. `-remind recurring 2023668360 ;; weekly ;; ;; ;; hey this is a weekly reminder`. Double-semicolons at the end, where only empty arguments follow, can be left out, e.g. `-remind recurring 2023668360 ;; every 30 days`.

### ▶️ reminders

aliases: `reminder`

Show the reminders you have in this channel

Subcommands: [`all`](#%EF%B8%8F-reminders-all), [`remove`](#%EF%B8%8F-reminders-remove), 🔒 [`recurring`](#%EF%B8%8F-reminders-recurring)

### ▶️ reminders all

aliases: `allchannels`, `every`, `everywhere`

Show your reminders in ALL channels of this server

### ▶️ reminders recurring

aliases: `allrecurring`

🔒 Show all recurring reminders on this server

### ▶️ reminders remove

aliases: `delete`

Remove reminder given by id number

Users with manage server permission can also remove recurring reminders of this server (IDs starting with R).

### ▶️ roll

aliases: `rng`, `die`, `random`, `dice`, `choose`

RNG command

Without argument the bot gives out a random number between 1 and 6. Otherwise the argument can be:

- **a number** n &gt; 1: random number between 1 and n, e.g. `-roll 20`
- **options** separated by semicolons (or commas): picks one of them, e.g. `-roll pizza; sushi; tacos`
- **your backlog**: `bl`, `blc` or `blx`, optionally with category names behind (separated by spaces or commas). `blc` picks only from the given categories, `blx` from all others. Without categories `blc` picks from the default category, `blx` from all other categories and `bl` from the whole backlog. `bl except <categories>` works like `blx`.
- **dice**: `<n>D<x>` rolls `n` dice with `x` sides, e.g. `-roll 8D20`

#### Dice modifiers

Write modifiers and bonuses without spaces (`4D6k3`, not `4D6 k3`). In comparisons `>` means "at least" and `<` means "at most".

| Example | Meaning |
|---|---|
| `8D20d3` / `8D20dh3` | drop the 3 lowest / highest dice (`dl` works too) |
| `8D20k3` / `8D20kl3` | keep the 3 highest / lowest dice (`kh` works too); keeping more dice than there are keeps all, e.g. `2D6k3` |
| `4D6!` | exploding dice: an extra die for every 6; `4D6!>5` explodes on 5 or more |
| `4D6!!` | compounding: explosions are added into one die |
| `4D6!p` | penetrating: subtracts 1 from every extra die |
| `2D6!d2` | with exploding dice you can drop as many as rolled, so this only counts the extra dice |
| `2D8r<2` / `2D8ro<2` / `8D6r` | reroll 1s and 2s / reroll them only once / reroll 1s (a die is rerolled or explodes at most 100 times, more is an error) |
| `10D10>7` | count successes (dice of 7 or more, `>=7` works too); `10D10>7f1` also subtracts a success for every 1 |
| `4DF` | Fate/Fudge dice (-1, 0 or +1 each); `4DFr-1` rerolls the -1s (after `r`, `ro`, `!`, `!!`, `cs`, `cf` or `f`, `-1` means the -1s, so write `4DF! -1` for a malus) |
| `1D20cs>19cf<2` | mark crits and fumbles by the rolled faces (D20s mark natural 20s and 1s by themselves: `cs` only replaces the crits, `cf` only the fumbles; with success checks only given ones count) |
| `8D6s` / `8D6sd` / `8D6u` | show the dice lowest first / highest first (default) / unsorted in the order rolled (not together with keep/drop; sort modifiers go last, e.g. `4D6d1s`) |

#### Bonuses, math and groups

- `+`/`-` add a bonus/malus or add/subtract several dice rolls, e.g. `1D20+5` or `2D6+1D8-2`.
- Math: `*`, `/`, `%`, `**`, parentheses and `floor()`, `ceil()`, `round()`, `abs()`, e.g. `(1D8+3)*2` or `floor(1D6/2)`, also for the number of dice or sides, e.g. `(1+2)D6`. Computed numbers of dice and sides are rounded, written ones need to be whole numbers; negative numbers only take whole powers or fractions with an odd denominator, e.g. `(0-8)**(2/3)`.
- Groups: `{4D6+3D8}k4` keeps the 4 highest of all 7 dice, `{1D6!, 1D6!}k1` keeps the higher of the two totals, `{3D20+5}>21` counts each die +5 against 21.

#### Labels

Text after the formula describes the roll, e.g. `-roll 1D20+5 Initiative`, `1D20+5 - Stealth` or `20 Initiative`. Text in brackets describes the dice roll before it, e.g. `2D6[fire] + 1D8[cold]` (one label per roll). Start the label with `\` if it looks like a part of the formula.

### ▶️ say

aliases: `msg`

🔒 Messages given text

Write `-say <channel name> <message>` to send an embedded message to this channel.  
Use `-say <channel name> [<header>] <message>` to give it a title as well.

### ▶️ selfmute

aliases: `selftimeout`

Mutes you for given amount of time

e.g. `-selfmute 2 hours`

### ▶️ threads

aliases: `thread`

Shows the open threads for each publicly readable channel of a server.

Provide channel id, name or mention as argument to get a list of all threads of that channel.  
Provide argument `a` to get an alphabetical list of all open threads of public channels.  
🔒 Provide argument `mod` to get all open threads for non-publicly readable channels (needs manage server permission).

### ▶️ timezone

aliases: `time`, `tz`

Show time of given location

Give argument `<city>` or `<city>, <country>` or `<city>, <state>, <country>`.  
You can also use `<zip code>, <country>`

You can also set your location with `-tz set <location>` and remove it with `-tz remove`.

### ▶️ timezone remove

Remove location for weather and timezone command

### ▶️ timezone set

Set location for weather and timezone command

### ▶️ translate

aliases: `tr`, `trans`

Translate

Translates a word or sentence, first argument must be the destination language code, e.g. `-tr de good morning`. Alternatively use e.g.  
`-tr from <language 1> to <language 2> <text>`  
to force translation from a specific language.

Use `-trx` to also get information about the detected language of your query and the translator's confidence.

If GoogleTranslate is enabled, you can use `-languages` to see which languages are supported.  
If not (or if it refuses the request) the command will use LibreTranslate instead. You can also access the LibreTranslate translations if GoogleTranslate is enabled by using `-ltr` or `-ltrx`.

### ▶️ trx

aliases: `translatex`

Translate (with detection info)

Like [`-translate`](#%EF%B8%8F-translate), but also shows information about the detected language and the translator's confidence.

### ▶️ weather

aliases: `we`, `wth`, `ww`

Show weather of given location

Give argument `<city>` or `<city>, <country>` or `<city>, <state>, <country>`.  
You can also use `<zip code>, <country>`

You can also set your location with `-we set <location>` and remove it with `-we remove`.

### ▶️ weather remove

Remove location for weather and timezone command

### ▶️ weather set

Set location for weather and timezone command

### ▶️ weatherforecast

aliases: `wf`

Show weather forecast of given location

Give argument `<city>` or `<city>, <country>` or `<city>, <state>, <country>`.  
You can also use `<zip code>, <country>`

You can also set your location with `-we set <location>` and remove it with `-we remove`.

### ▶️ wiki

aliases: `wikipedia`

Queries wikipedia for information

Shows the beginning of the Wikipedia article with that title (English Wikipedia, Japanese for Japanese queries).

## ⚙️ Cog 2: Memo

Your memo/backlog is a numbered list of items (e.g. albums to listen to), optionally sorted into categories. It is saved per user, not per server, so it works on all servers and in DMs. Every command also exists as subcommand of `-bl`, e.g. `-add` and `-bl add`.

Items are addressed by their index number. Wherever several indices are possible, you can write them separated by spaces (`1 4 17`), as a range (`5 to 9`) or count from the end (`last`, `last 3`).

### ▶️ add

aliases: `bladd`

Add item to backlog

Adds items to the bottom of your backlog, several items are separated by a semicolon: `-add item one; item two`.

- **Category:** `-add [<category>] <item>`. The category needs to be in brackets in front of the item, and it applies to all following items as well (until the next category in brackets). Spaces in category names become underscores, quotes become `'`, semicolons and commas are not allowed. Without category the item goes into the default category.
- **Separator line:** write `-` as item.

### ▶️ bl

aliases: `backlog`, `memo`

Show backlog

- `-bl @user` shows another user's backlog.
- `-bl displaycat` displays the categories alongside the items.
- `-bl --date` shows the items by the date they were added. They are only shown like that, the index numbers stay the same; [`-blsort`](#%EF%B8%8F-blsort) sorts the backlog itself.

Related: [`-blc`](#%EF%B8%8F-blc) and [`-blx`](#%EF%B8%8F-blx) show only some categories, [`-showcats`](#%EF%B8%8F-showcats) lists your categories, [`-blf`](#%EF%B8%8F-blf) shows the whole backlog on one page.

### ▶️ bl add

Same as [`-add`](#%EF%B8%8F-add).

### ▶️ bl c

aliases: `category`, `cat`, `cats`

Same as [`-blc`](#%EF%B8%8F-blc).

### ▶️ bl c roll

aliases: `r`, `random`, `rand`

Same as [`-blc roll`](#%EF%B8%8F-blc-roll).

### ▶️ bl catedit

aliases: `categoryedit`, `editcat`, `editcategory`

Same as [`-catedit`](#%EF%B8%8F-catedit).

### ▶️ bl catrename

aliases: `categoryrename`, `catre`, `renamecat`, `renamecategory`

Same as [`-catrename`](#%EF%B8%8F-catrename).

### ▶️ bl chart

Same as [`-blchart`](#%EF%B8%8F-blchart).

### ▶️ bl clearall

aliases: `deleteall`

Same as [`-clearall`](#%EF%B8%8F-clearall).

### ▶️ bl clearcat

aliases: `deletecat`, `removecat`, `clearcategory`, `deletecategory`, `removecategory`, `delcat`, `clear`

Same as [`-clearcat`](#%EF%B8%8F-clearcat).

### ▶️ bl del

aliases: `delete`, `rem`, `remove`

Same as [`-del`](#%EF%B8%8F-del).

### ▶️ bl edit

aliases: `ed`

Same as [`-edit`](#%EF%B8%8F-edit).

### ▶️ bl export

aliases: `fileexport`

Same as [`-blex`](#%EF%B8%8F-blex).

### ▶️ bl f

aliases: `full`

Same as [`-blf`](#%EF%B8%8F-blf).

### ▶️ bl import

aliases: `fileimport`

Same as [`-blim`](#%EF%B8%8F-blim).

### ▶️ bl index

aliases: `i`, `indices`, `indexes`

Same as [`-index`](#%EF%B8%8F-index).

### ▶️ bl ins

aliases: `insert`, `in`

Same as [`-insert`](#%EF%B8%8F-insert).

### ▶️ bl roll

aliases: `r`, `random`, `rand`

Same as [`-blr`](#%EF%B8%8F-blr).

### ▶️ bl search

aliases: `match`

Same as [`-search`](#%EF%B8%8F-search).

### ▶️ bl shift

aliases: `sh`

Same as [`-shift`](#%EF%B8%8F-shift).

### ▶️ bl showcats

aliases: `sc`, `showc`, `showcat`, `catlist`, `catslist`

Same as [`-showcats`](#%EF%B8%8F-showcats).

### ▶️ bl sort

aliases: `sortbydate`

Same as [`-blsort`](#%EF%B8%8F-blsort).

### ▶️ bl suggest

aliases: `sug`, `rec`, `recommend`

Same as [`-suggest`](#%EF%B8%8F-suggest).

### ▶️ bl swap

aliases: `sw`, `rotate`

Same as [`-swap`](#%EF%B8%8F-swap).

### ▶️ bl x

aliases: `without`

Same as [`-blx`](#%EF%B8%8F-blx).

### ▶️ bl x roll

aliases: `r`, `random`, `rand`

Same as [`-blx roll`](#%EF%B8%8F-blx-roll).

### ▶️ blc

aliases: `backlogcat`, `backlogcats`, `backlogcategory`, `blcat`, `blcats`

Backlog, but only for given categories

- `-blc <category>` shows the items of that category, `-blc @user <category>` those of another user.
- Several categories are separated by spaces or commas. A category with spaces (stored with underscores) can be written as `rock_music` or `[rock music]`.
- `--date` shows the items by the date they were added.

### ▶️ blc roll

aliases: `r`, `random`, `rand`

Gives random entry from backlog of given categories, e.g. `-blc roll rock jazz`. Without categories it rolls from the default category.

### ▶️ blchart

aliases: `backlogchart`

Album cover chart of a backlog category

`-blchart <category>` shows the covers of all items of the form `artist - album` or `artist - album (optional info)` in that category, in the order of your backlog (change it with [`-shift`](#%EF%B8%8F-shift) or [`-swap`](#%EF%B8%8F-swap)). Other items are left out. You don't need a last.fm account for it.

| Argument | |
|---|---|
| category | one or several (separated by spaces or commas), without: the default category |
| user mention | the chart of that user's backlog |
| layout | `captions` (default), `sidebar`, `pyramid` or `list`, see below |
| `export` (or `csv`) | a file with the names instead of a picture, see below |
| size | `3x3`, `4x5` etc. (only for `captions`, `sidebar` and `export`), without: fitting the number of albums |
| `font: 150` | caption size in percent |
| `skip` | leave out albums without a cover |

| Layout | | At most |
|---|---|---|
| `captions` (or `grid`) | covers with the names on them, like [`-chart`](#%EF%B8%8F-chart) | 12x12 |
| `sidebar` (or `side`, `topsters`) | covers without text, the names of each row next to it | 6 columns, 12 rows |
| `pyramid` | numbered covers in the order of your backlog, the first places are larger | 50 albums |
| `list` | one row per album with its name and the optional info, two columns for more than 10 | 20 albums |

E.g. `-blchart example 5x4` or `-blchart example pyramid`. If there are more albums, the first ones are shown. If arguments don't fit together (e.g. two layouts, or a size for `pyramid`), the bot tells you what's wrong.

Categories that are named like an argument need brackets, e.g. `-blchart [skip]`; this also goes for all names of the layouts (also `grid`, `side` and `topsters`), `export` and `csv`.

`-blchart example export` gives a `.csv` file with all albums of the category as `artist - album`, one per line and separated by semicolons (semicolons in names become commas). Add a size to get only the first ones. `font`, `skip` and layouts can't be combined with it.

If no cover is found for an album, check its spelling in your backlog (`-edit <index> <item>`).

### ▶️ blex

aliases: `blexport`, `memoexport`, `blfileexport`, `memofileexport`

Exports backlog as .txt or .csv file

Per default the export is a TAB-delimited .txt file, with argument `csv` you get a semicolon-delimited .csv file instead.

Without further arguments column 1 is the category and the item is split into column 2 (artist), 3 (album) and 4 (other info): ` - ` separates columns 2 and 3, and text parts in parentheses or brackets at the end go into column 4, i.e. `artist name - album name (other info)`.

| Argument | |
|---|---|
| `csv` | semicolon-delimited .csv file instead of a TAB-delimited .txt file |
| `simple` | the item as a whole in column 2 (no splitting) |
| `headerless` | no header row |
| `unsorted` | does not sort the data |
| `--date` | adds the date each item was added as last column (format `YYYY/MM/DD-HH:MM:SS`, UTC) |

### ▶️ blf

aliases: `backlogfull`, `memofull`, `blfull`

Shows entire backlog without pages

Use argument `--date` to show the items by the date they were added.

### ▶️ blim

aliases: `blimport`, `memoimport`, `blfileimport`, `memofileimport`

Imports backlog from .txt or .csv file

Attach the file to the command message. .txt files need to be TAB-delimited, .csv files semicolon-delimited (the format of [`-blex`](#%EF%B8%8F-blex)).

Column 1 is the category, column 2 the item. The item can be divided into 3 parts (columns 2 to 4) and is then displayed as `column2 entry - column3 entry (column4 entry)`. Items that are already in your backlog are skipped.

If the file has only one column, e.g. an `export` of [`-chart`](#%EF%B8%8F-chart) or [`-blchart`](#%EF%B8%8F-blchart), its entries are the items and go into the category `import`. Exports with `num` are better avoided here: with the number of plays behind the name, albums that are already in your backlog aren't recognised.

| Argument | |
|---|---|
| `simple` | only use columns 1 and 2 |
| `overwrite` | clear your existing backlog and replace it with the file (`overwrite -y` skips the confirmation) |
| `--date` | the last column is read as the date the item was added (format `YYYY/MM/DD-HH:MM:SS`, UTC, as in the export with `--date`); items without a readable date get the import time |

### ▶️ blr

aliases: `blroll`, `blrandom`, `blrand`

Gives random entry from backlog

- `-blr` rolls from the whole backlog.
- `-blr <category> <category>` rolls from the given categories.
- `-blr except <category>` rolls from all other categories.

`-roll bl`, `-roll blc` and `-roll blx` work as well, see [`-roll`](#%EF%B8%8F-roll).

### ▶️ blsort

aliases: `backlogsort`, `memosort`, `sortbl`, `sortbacklog`

Sort backlog by date

Sorts your backlog by the date the items were added (oldest first). This replaces your own order of the items, so the bot asks for confirmation. To only see your backlog by date without changing it, use `-bl --date`.

### ▶️ blx

aliases: `backlogwithout`

Backlog without given categories

`-blx <category>` shows all items except those of the given categories (several separated by spaces or commas). Without categories it shows all but the default category. `--date` shows the items by the date they were added.

### ▶️ blx roll

aliases: `r`, `random`, `rand`

Gives random entry from backlog except given categories, e.g. `-blx roll rock`.

### ▶️ catedit

aliases: `categoryedit`, `editcat`, `editcategory`, `blcatedit`, `bleditcat`

Edit categories of items

- `-catedit <n1> <n2> ... <nk> <category>`
- `-catedit <n1> to <n2> <category>`
- `-catedit last <i> <category>` for the last i-many entries (without i only the last one)

Without category name the items are set back to the default category.

### ▶️ catrename

aliases: `categoryrename`, `catre`, `renamecat`, `renamecategory`, `blcatrename`, `blrenamecat`

Rename category

`-catrename <old name> <new name>`

### ▶️ clearall

aliases: `deleteall`

Clear entire backlog

### ▶️ clearcat

aliases: `deletecat`, `removecat`, `clearcategory`, `deletecategory`, `removecategory`, `delcat`, `bldelcat`, `blclearcat`, `bldeletecat`, `blremovecat`

Clear your backlog of all entries of given categories

`-clearcat <category>`

### ▶️ del

aliases: `delete`, `bldel`, `bldelete`, `remove`, `rem`, `blrem`, `blremove`

Delete from backlog

- `-del 5` deletes the fifth entry
- `-del 1 4 17 8` deletes several entries at once
- `-del 5 to 9` deletes entries 5 to 9
- `-del last` deletes the last entry, `-del last 3` the last 3 entries

### ▶️ edit

aliases: `ed`, `bled`, `bledit`

Edit item in backlog

`-edit <index> <new text>`: the 1st argument is the index number (or `last`), everything that follows is the new item text. The category stays the same, to change it use [`-catedit`](#%EF%B8%8F-catedit).

### ▶️ index

aliases: `i`, `bli`, `blindex`, `indices`, `indexes`, `blindices`, `blindexes`

Show item of index i

`-index <index number>` (also multiple indices, `5 to 9` or `last 3`) shows the full item with its category and the date it was added.

### ▶️ insert

aliases: `ins`, `in`, `blin`, `blins`, `blinsert`

Insert at index

`-ins 2 <item>` adds the item at position 2 of your backlog (also `top` or `bottom` instead of the index). Several items are separated by a semicolon.

### ▶️ search

aliases: `blsearch`, `match`, `blmatch`

Search backlog

`-search <search terms>` finds all backlog entries matching all of these terms.

### ▶️ shift

aliases: `sh`, `blshift`, `blsh`

Shift backlog entries

- `-shift <i1> to <i2>` moves entry i1 in front of the entry at position i2 (so when moving an entry down, it ends up one position above i2).
- `-shift <i1> to top` or `-shift <i1> to bottom`
- several entries: `-shift <i1> <i2> <i3> to <i4>` or `-shift last 3 to top`

In detail: every item that is not shifted and has an index < i4 stays above the shifted items, every other one ends up below. If however i4 is the largest index in your backlog or if you use `bottom`, all items that are not shifted stay above.

### ▶️ showcats

aliases: `sc`, `showc`, `showcat`, `catlist`, `catslist`, `blshowcats`, `blsc`

Show categories

`-showcats @user` shows the categories of another user, argument `reversed` reverses the order.

### ▶️ suggest

aliases: `sug`, `blrec`, `blsug`, `blsuggest`

Recommend a backlog item

Makes a recommendation message, e.g. `-suggest artist - album | great for rainy days`. Reacting with 📝 adds it to the reacting user's backlog.

- Several items are separated by a semicolon.
- Everything after a `|` is not added to the backlog, so use it for extra info.

### ▶️ swap

aliases: `sw`, `blsw`, `blswap`, `rotate`, `blrotate`

Swap backlog entries

`-swap <index> <index>` swaps 2 entries. With more than 2 index numbers the entries rotate in the given order.

## ⚙️ Cog 3: Pingable Interests

Pingable interests ("pingterests") are named lists of members per server that can be pinged all at once, e.g. everyone interested in a game or a music genre. They only work on servers. Names ignore case and spaces and cannot contain quotes, backticks, commas, colons, semicolons, `@` or `#`.

### ▶️ clearallpi

aliases: `clearallpis`, `clearallpingterest`, `clearallpingterests`

🔒 Removes all pingterests of this server

### ▶️ clearpi

aliases: `clearpingterest`

🔒 Removes given pingterest

`-clearpi <name>`

### ▶️ joinpi

aliases: `joinpingterest`

Join pingable interest

`-joinpi <name>`

### ▶️ leavepi

aliases: `leavepingterest`

Leave pingable interest

`-leavepi <name>`

### ▶️ listallpi

aliases: `listpi`, `listpis`, `listallpis`, `listallpingterests`, `listallpingterest`

Lists all pingterests of this server

Use `-listallpi compact` to not display entries one per line.

### ▶️ listmypi

aliases: `listmypis`, `listmypingterests`, `listmypingterest`

Lists your pingterests

Use `-listmypi compact` to not show each pingterest in a separate line.

### ▶️ ping

aliases: `pingall`

Pings members of PI

`-ping <name>` pings all members of the pingterest. Add a message after a comma: `-ping <name>, <message>`.

### ▶️ pingterest

aliases: `newpingterest`, `pingableinterest`, `createpi`, `newpi`, `pi`

(New) PI + message

`-pingterest <name>` creates the pingterest if it doesn't exist yet and sends a message for it: reacting with ✅ joins the pingterest, 🚫 leaves it. Members can also join any time with [`-joinpi`](#%EF%B8%8F-joinpi).

### ▶️ pisubs

aliases: `pisubscribers`

Lists subscribers of given pingterest

`-pisubs <name>`, use `-pisubs <name> compact` to not display entries one per line.

## ⚙️ Cog 4: Roles

Most role commands only work on moderated servers. `-userroles`, `-whohasrole` and `-whohasnorole` work on all servers. Roles can be given by name, ID or @mention.

### ▶️ assign

aliases: `assignrole`

Assign role

Same as [`-role`](#%EF%B8%8F-role), but only assigns.

### ▶️ assignall

aliases: `massassign`

🔒 Assign role to all members of the server

`-assignall <role>`. Only works for roles below your own highest role. Bots and muted or inactive members don't get the role.

### ▶️ checkrolemoji

aliases: `rolemojicheck`, `checkroleemoji`, `roleemojicheck`

🔒 Check reaction role emoji

Checks whether all assignable roles of active reaction role categories (the ones that get a react) have an emoji, that the bot can use these emoji and that there are no duplicates.

### ▶️ designate

aliases: `undesignate`

🔒 Assign/unassign role with perms

`-designate <@user mention> <role>` assigns the role, or unassigns it if the member already has it.

Only works for roles below your own highest role, not for the timeout and inactivity role and not on muted or inactive members.

### ▶️ letmeout

aliases: `imactive`, `illbeactiveipromise`, `letmein`

Break out from inactivity channel

Members marked as inactive by the inactivity filter get their roles back with this command.

### ▶️ newrole

aliases: `newrank`, `createrole`, `createrank`

🔒 Creates permissionless role

`-newrole <new role name> #<HEX colour> <category name>`

- Colour and category are optional, but to give a category you also need to give a colour (or just `#` for no colour).
- Categories cannot have spaces, use underscores instead.
- The new role is assignable if all other roles of its category are assignable.

### ▶️ perms

aliases: `permissions`

🔒 Permissions of a user/role

Combined command of [`-userperms`](#%EF%B8%8F-userperms) and [`-roleperms`](#%EF%B8%8F-roleperms), only works with @mention.

### ▶️ rcupdate

aliases: `rolechannelupdate`, `roleschannelupdate`, `rolechannelup`, `roleschannelup`

🔒 Update roles channel

- **Without arguments** the reaction role embeds of all active categories are brought up to date, and the bot offers to delete the other messages (up to 100) in the roles channel.
- **With category names** only the given categories are updated (and the ones after them sent anew, if their order requires it).

Existing embeds are kept with their reactions and just edited, as long as the order of their reactions stays (roles only added or removed at the end of the list) and the order of the categories too. Otherwise that embed and all embeds after it are sent anew. Embeds of categories that were switched off are removed.

With access wall reaction roles on ([`-set accesswallroles`](#%EF%B8%8F-set-accesswallroles)), the categories marked via [`-set accesswallcat`](#%EF%B8%8F-set-accesswallcat) are also sent to the access wall role channel, without the roles that would let members behind the access wall see more channels.

### ▶️ removerole

aliases: `removerank`, `deleterole`, `deleterank`

🔒 Deletes role

`-removerole <role>`. Only works for roles below your own highest role.

### ▶️ role

aliases: `rank`

Assign/unassign role

`-role <role>` assigns the role, or unassigns it if you already have it. Only roles that appear in [`-roles`](#%EF%B8%8F-roles) are assignable.

- **Several roles:** mentions/IDs, or role names separated by semicolons, e.g. `-role <role name1>; <role name2>; <role name3>`.
- **Moderators** (with manage_roles permission) can assign all roles without extra permissions, also to other users: `-role <@user mention> <role name>`. Roles with extra permissions are assigned with [`-designate`](#%EF%B8%8F-designate). The timeout and inactivity role are only given via [`-mute`](#%EF%B8%8F-mute) and the inactivity filter.
- **Radiobutton categories** (see reaction roles): only one role of the category can be assigned at a time.

Members can't change their own roles while they are muted, marked as inactive or not verified yet (access wall), also not via reactions. Behind the access wall only the reactions in the access wall role channel work, see [`-set accesswallroles`](#%EF%B8%8F-set-accesswallroles). The roles of muted and inactive members can't be changed by moderators either (they get their saved roles back later).

### ▶️ rolecolour

aliases: `rolecolor`, `rolecol`, `rankcol`, `rankcolor`, `rankcolour`

🔒 Change role colour

`-rolecolour <role> #<HEX code>`, write `#` without code for no colour. Only works for roles below your own highest role.

### ▶️ roleperms

aliases: `rankperms`, `rolepermissions`, `rankpermissions`

🔒 Permissions of a role

`-roleperms <role>` (@mention, ID or name)

### ▶️ roles

aliases: `ranks`

Shows assignable roles

These roles can be assigned/unassigned via [`-role <role name>`](#%EF%B8%8F-role).

### ▶️ roleupdate

aliases: `rankupdate`

🔒 Update role database

Adds missing roles, removes deleted roles and updates names, permissions and colours. (Usually happens automatically.)

### ▶️ serverroles

aliases: `serverranks`

🔒 Shows all roles by category

### ▶️ unassign

aliases: `unassignrole`

Unassign role

Same as [`-role`](#%EF%B8%8F-role), but only unassigns.

### ▶️ unassignall

aliases: `massunassign`

🔒 Unassign role from all members of the server

`-unassignall <role>`. Only works for roles below your own highest role.

### ▶️ userperms

aliases: `memberperms`, `userpermissions`, `memberpermissions`

🔒 Permissions of a user

`-userperms <user>` (@mention, ID or name)

### ▶️ userroles

aliases: `memberroles`

Roles of user

`-userroles <user>` (@mention, ID or name). Without argument shows your own roles.

### ▶️ whohasnorole

aliases: `whohasnorank`

Members without any role

### ▶️ whohasrole

aliases: `whohasrank`

Members with given role

`-whohasrole <role>` (@mention, name or ID)

## ⚙️ Cog 5: Music NowPlaying

Now playing commands show the track you (or a mentioned member) are listening to, with tags of the artist/track. Each comes in two versions, `-np` and `-fnp` also in a third one:

- without x (e.g. `-np`): standard tags
- with x (e.g. `-npx`): your customisable tags, see [`-tagsettings`](#%EF%B8%8F-tagsettings)
- `-n` (or `-np0`) and `-fnp0`: no tags at all

The tag bans and genre aliases apply to the whole bot, so they are managed on the main server.

### ▶️ activities

aliases: `activity`

Show activities

Shows the raw activity data Discord sends of you (or a mentioned member). Helpful when a music player isn't recognised.

### ▶️ applemusic

aliases: `apple`, `am`, `itunes`

NowPlaying for Apple Music

Cover and song link come from the iTunes search, if it finds the song. Otherwise the cover comes from Apple Music's search page, the bot's saved covers (last.fm, Spotify, RateYourMusic) or your player, and the link opens the Apple Music search.

Use [`-apx`](#%EF%B8%8F-apx) to get your customisable tags and info to the track you're playing.

### ▶️ apx

aliases: `applemusicx`, `applex`, `amx`, `itunesx`

NowPlaying for Apple Music with customisable tags

### ▶️ fakenowplaying

aliases: `fnp`, `fakenp`, `fakeplaying`, `fake`, `fp`

Now playing of any track

`-fnp <artist> - <track>` gives a now playing embed with standard tags. [`-fnpx`](#%EF%B8%8F-fnpx) uses your customisable tags, [`-fnp0`](#%EF%B8%8F-fnp0) shows no tags.

If last.fm doesn't know the track, the bot's scrobbles, MusicBrainz and Spotify are asked. If none of them knows it, the track is shown as written with the first image of a Google search as cover.

### ▶️ fm

aliases: `lastfm`, `lfm`

NowPlaying for last.fm

Use [`-fmx`](#%EF%B8%8F-fmx) to get your customisable tags and info to the track you're playing.

### ▶️ fmx

aliases: `lfmx`, `lastfmx`

NowPlaying for last.fm with customisable tags

### ▶️ fnp0

aliases: `fakenowplaying0`, `fakenp0`, `fakeplaying0`, `fake0`, `fp0`

Now playing of any track without tags, see [`-fakenowplaying`](#%EF%B8%8F-fakenowplaying).

### ▶️ fnpx

aliases: `fakenowplayingx`, `fakenpx`, `fakeplayingx`, `fakex`, `fpx`

Now playing of any track with customisable tags, see [`-fakenowplaying`](#%EF%B8%8F-fakenowplaying).

### ▶️ genrealias

aliases: `genrealiases`, `aliasgenre`

🔒 Merge genre spellings for genre stats

Makes the bot count a genre spelling as another genre in the genre commands ([`-noodles`](#%EF%B8%8F-noodles), [`-servernoodles`](#%EF%B8%8F-servernoodles), [`-genrewheel`](#%EF%B8%8F-genrewheel), [`-servergenrewheel`](#%EF%B8%8F-servergenrewheel), [`-g`](#%EF%B8%8F-g), [`-gp`](#%EF%B8%8F-gp), [`-sgp`](#%EF%B8%8F-sgp), [`-t`](#%EF%B8%8F-tastecomparison), [`-year`](#%EF%B8%8F-year)).

| Usage | |
|---|---|
| `-genrealias add <spelling> > <genre>` | e.g. `-genrealias add trve kvlt > black metal`: tags spelled `trve kvlt` then count as black metal (shown as written here, unless the genre already has a name from a built-in or earlier alias) |
| `-genrealias remove <spelling>` | removes an alias |
| `-genrealias list` (or no argument) | shows the aliases |

- Spellings are compared by letters and digits only (`post-rock` = `post rock`).
- There are also built-in aliases (like `prog rock` > `progressive rock`, `rnb` > `r&b`).
- Aliases also count within tags: `symphonic prog rock` is found as progressive rock, `liquid dnb` as drum and bass.
- Your aliases come first: an alias for one built-in spelling only moves that spelling (e.g. `rnb > soul` moves `rnb`, while `r&b` stays r&b), so alias the genre itself to move all of its spellings.

### ▶️ musicbee

aliases: `bee`, `mb`

NowPlaying for MusicBee

Use [`-mbx`](#%EF%B8%8F-mx) to get your customisable tags and info to the track you're playing.

### ▶️ mx

aliases: `musicbeex`, `beex`, `mbx`, `bx`

NowPlaying for MusicBee with customisable tags

### ▶️ n

aliases: `np0`, `nowplaying0`

NowPlaying without any tags, see [`-nowplaying`](#%EF%B8%8F-nowplaying).

### ▶️ nowplaying

aliases: `np`

NowPlaying

Goes through all integrated music services (Spotify, MusicBee, Apple Music, last.fm) until it finds a track you are listening to and displays it. Mention a user to see what they are listening to.

Use [`-npx`](#%EF%B8%8F-npx) to display your customisable tags (see [`-tagsettings`](#%EF%B8%8F-tagsettings)), or [`-n`](#%EF%B8%8F-n) to display without *any* tags.

### ▶️ npx

aliases: `nowplayingx`

NowPlaying with customisable tags

Like [`-np`](#%EF%B8%8F-nowplaying), but with the tags of your [`-tagsettings`](#%EF%B8%8F-tagsettings). Mention a user to see what they are listening to.

With `get:` followed by services (`spotify`, `lfm`, `mb`, `ma`) you can request tags that are set to *callable* in your tag settings, e.g. `-npx get: spotify mb`.

If the listener imported their RateYourMusic ratings with [`-rymimport`](#%EF%B8%8F-rymimport), their rating of the album is shown as stars (in all now playing commands with customisable tags, like `-fmx`, `-spx` or `-fnpx`).

### ▶️ orphanedscrobbles

aliases: `orphanedfm`, `orphans`

🔒 Lists scrobbles that belong to no account

E.g. the scrobbles of someone's previous last.fm account after they changed it with [`-setfm`](#%EF%B8%8F-setfm). They are used again when someone sets that name as their account. Remove them with [`-removefm`](#%EF%B8%8F-removefm) and the last.fm name.

### ▶️ removefm

aliases: `delfm`

🔒 Removes someone's last.fm account and scrobbles

`-removefm <user>` with @mention, user ID or last.fm name. E.g. when someone loses access to their Discord account and rejoins with a new one, remove the last.fm account from the first Discord account.

With a last.fm name it also removes scrobbles that belong to no account (e.g. of someone's previous account after [`-setfm`](#%EF%B8%8F-setfm), see [`-orphanedscrobbles`](#%EF%B8%8F-orphanedscrobbles)).

### ▶️ rymimport

aliases: `importrym`, `rymratings`, `rymupload`

Import your RateYourMusic ratings

Attach the `.csv` file of your RateYourMusic export (also works if it ends with `.txt`) to the command. The now playing commands with customisable tags like [`-npx`](#%EF%B8%8F-npx) then show your rating of the album as stars: 10 is ★★★★★, 7 is ★★★⯪☆.

- Only the artist and album names and the ratings are used. Albums without rating (only in your collection) and reviews are left out.
- The albums are recognised by name. If several albums can't be told apart by name and have different ratings, none is shown.
- RateYourMusic has only the original titles: Cyrillic and Greek ones are also recognised if your player sends them in Latin letters (`Этажи` as `Etazhi`), but not if it sends a translation. Titles in other scripts (e.g. Japanese) need to be the same.
- A new import replaces the old one, `-rymimport remove` removes your ratings.

The stars can be changed with [`-set emoji`](#%EF%B8%8F-set-emoji) (`star_full`, `star_half`, `star_empty`).

### ▶️ serverplaying

aliases: `playing`

Show what people on this server are listening to

Goes through the statuses of Spotify, MusicBee and Apple Music. Members in the access wall, in timeout and [inactive members](#%EF%B8%8F-set-inactivityrole) are excluded (if these features are enabled).

| Argument | |
|---|---|
| `inc` | also include inactive/muted/access wall members |
| `+fm` | also show last.fm listeners that do not have a music status at the moment |
| `lfm` | show all last.fm listeners regardless of their status |
| `all` | combination of `inc` and `+fm` |

### ▶️ setfm

aliases: `fmset`, `setlfm`, `setlastfm`, `lfmset`, `lastfmset`, `fmname`, `lfmname`, `lastfmname`, `fmacc`, `lfmacc`

Set your last.fm account name

`-setfm <last.fm name>`

When you change your account, the bot asks whether to move the scrobbles of your old name to the new one, together with its crowns (for a renamed last.fm account: nothing to import again). Otherwise they stay under the old name, and you import the new account with [`-u`](#%EF%B8%8F-u).

### ▶️ setreacts

aliases: `setreact`, `reacts`, `npreact`, `npreacts`, `fmreact`, `fmreacts`, `npemoji`, `npemojis`, `fmemoji`, `fmemojis`

Set np reacts

`-setreacts <emoji> <emoji> ...` sets up to 5 reaction emojis for your now playing commands, `-reacts clear` removes them.

Only unicode emojis and emojis of servers this bot is on are valid. If you do not have nitro but want to add emojis from other servers, you can use `:name:` or the emoji ID as well. Just keep in mind that `:name:` might not be unique and is therefore prone to errors.

### ▶️ spotify

aliases: `spoofy`, `sp`

NowPlaying for Spotify

Use [`-spx`](#%EF%B8%8F-spx) to get your customisable tags and info to the track you're playing.

### ▶️ spx

aliases: `spoofyx`, `spotifyx`

NowPlaying for Spotify with customisable tags

### ▶️ tagban

aliases: `bantag`, `bantags`, `blocktag`, `blocktags`

🔒 Blocks tags from now playing and the genre stats

Blocked tags are not shown in now playing (and other tag displays) and don't count in the genre commands (listed at [`-genrealias`](#%EF%B8%8F-genrealias)).

- `-tagban <tag>; <tag>` blocks tags, several separated by a semicolon.
- `-tagban p <phrase>` blocks entire phrases: any tag that contains this phrase is blocked.
- [`-tagbanregex`](#%EF%B8%8F-tagbanregex) blocks tags via regular expression, [`-tagbanimport`](#%EF%B8%8F-tagbanimport) imports a file of blocks.

Tags and phrases are compared without all non-alphanumeric characters. So banning phrases with few letters might be risky and block too many tags unintentionally. Check with [`-testtag`](#%EF%B8%8F-testtag).

### ▶️ tagbanexport

aliases: `exporttagbans`

🔒 Export .txt files with banned tags, phrases and regular expressions

### ▶️ tagbanimport

🔒 Import .txt file with tags to ban

Put one tag per line and use the command with the file attached. Use [`-tagbanimport p`](#%EF%B8%8F-tagbanimport-p) to import as phrase blocks, [`-tagbanimport regex`](#%EF%B8%8F-tagbanimport-regex) to import as regex blocks.

### ▶️ tagbanimport p

aliases: `phrase`, `phrases`

🔒 Import .txt file with phrases to ban

### ▶️ tagbanimport regex

🔒 Import .txt file with regular expressions to ban

### ▶️ tagbanregex

aliases: `bantagregex`, `bantagsregex`, `blocktagregex`, `blocktagsregex`, `banregex`, `blockregex`

🔒 Blocks tags via regular expression

`-tagbanregex <regular expression>`

### ▶️ tagsettings

aliases: `settags`, `tags`, `tagset`, `tag`

Configure your np tags

Without arguments shows your settings. `-tagsettings <setting> <value>` changes a setting, `-tagsettings reset` resets all.

These settings are used by the now playing commands with x ([`-npx`](#%EF%B8%8F-npx), [`-spx`](#%EF%B8%8F-spx), [`-fmx`](#%EF%B8%8F-fmx) etc.). The genre tag sources that aren't off are also the default sources of [`-noodles`](#%EF%B8%8F-noodles), [`-genrewheel`](#%EF%B8%8F-genrewheel), [`-year`](#%EF%B8%8F-year) and [`-rec`](#%EF%B8%8F-rec). `rym_genretags` (`on` or `off`) only counts for these genre commands, now playing shows no RateYourMusic tags.

### ▶️ tagunban

aliases: `unbantag`, `unbantags`, `unblocktag`, `unblocktags`

🔒 Unblocks tags (and phrases)

`-tagunban <tag>; <tag>`, several separated by a semicolon.

### ▶️ tagunbanregex

aliases: `unbantagregex`, `unbantagsregex`, `unblocktagregex`, `unblocktagsregex`, `unbanregex`, `unblockregex`

🔒 Removes a regular expression tag block

### ▶️ testtag

aliases: `tagtest`, `testtags`

🔒 Test whether tags would be blocked

`-testtag <tag>; <tag>` tests several tags at once. Combinations of tags may lead to different results than testing them one by one, because duplicates (e.g. singular and plural) are filtered out as well.

## ⚙️ Cog 6: Music Scrobbling

These commands work with the bot's own scrobble database: your last.fm scrobbles are imported with [`-u`](#%EF%B8%8F-u) (after setting your account with [`-setfm`](#%EF%B8%8F-setfm)). Scrobbles are stored bot-wide, so the commands that change other people's data (bans, aliases, images) are managed on the main server. The plays commands with graphs (`-ap`, `-abp`, `-atp`, `-gp` and their server versions) are in [cog 7](#%EF%B8%8F-cog-7-music-scrobbling-visuals).

### About timeframes

Many commands take a timeframe to only count the scrobbles of that time:

- `day`, `week`, `fortnight`, `month`, `quarter`, `half`, `year` or `alltime`: the past day, week, ... up to now
- a calendar year like `2023`

The timeframe goes before or after the name of the artist/album/track (as first or last word). If the name itself contains such a word, mark the timeframe with two hyphens: `--year`, `--2023` (this works anywhere in the arguments). Names that contain such a word (e.g. `Year of the Rabbit`) are often recognised by themselves if someone scrobbled them.

Some commands also take short forms with two hyphens (`--d`, `--w`, `--m`, `--q`, `--y`, ...), this is mentioned at the command.

### About album and track names

Commands for an album or track take `<artist> - <album>` (or `<artist> - <track>`), or just the album/track name: then the artist with the most plays of an album/track with this name is used (on this server for server commands, otherwise yours). Add `--all` to combine the plays of all artists with an album/track of this name. Without argument the command uses what you are listening to right now.

If no one listened to the given name, who knows commands suggest the closest spelling the server scrobbled: click ✅ within a minute to look that up instead.

### About server rankings

The server top lists ([`-sa`](#%EF%B8%8F-sa), [`-sab`](#%EF%B8%8F-sab), [`-st`](#%EF%B8%8F-st), [`-saa`](#%EF%B8%8F-saa), [`-sat`](#%EF%B8%8F-sat)) can be sorted by

- `score` (default): the sum of the square roots of each listener's plays, so many listeners count more than one listener with many plays
- `plays`
- `listeners`

The arrows show the rank compared to the previous period of the same length (for a year the year before, with the same sorting), 🆕 marks entries without plays then. There are no arrows for `alltime`.

### ▶️ aa

aliases: `artistalbums`

Your top albums of an artist

`-aa <artist>`, without artist uses the one you are listening to. Mention a user to see their album plays. Add a [timeframe](#about-timeframes), the default is all time.

### ▶️ abs

aliases: `dab`, `dbab`, `databasealbum`, `albumspelling`

All ways an album is spelled in your scrobbles

`-abs <artist> - <album>` or just `-abs <album>`, see [album and track names](#about-album-and-track-names). Mention a user to see the spellings in their scrobbles.

### ▶️ abt

aliases: `albumtracks`, `albumtrack`

Your track plays of each song on an album

`-abt <artist> - <album>` or just `-abt <album>` (see [album names](#about-album-and-track-names)). Mention a user to see their album track plays. Add a [timeframe](#about-timeframes), the default is all time.

### ▶️ addalbumalias

aliases: `newalbumalias`

🔒 Add album name alias/redirect

`-addalbumalias <artist>; <alias album>; <official album>`, e.g. `-addalbumalias Batushka; Литоургиiа; Litourgiya`. Album names with semicolons can't be used.

Scrobbles of the alias are counted as scrobbles of the official album from then on (also the already saved ones), in all statistics and charts. Tracks aren't changed. The album is shown with the name that was scrobbled most often. If both names have a custom image or an NSFW mark, only the newer one is kept. [`-showalias`](#%EF%B8%8F-showalias) shows the album aliases of an artist.

### ▶️ addalias

aliases: `newalias`

🔒 Add artist name alias/redirect

`-addalias <alias name>, <official name>` (leave out any commas in the artist names). Several pairs are separated by semicolons.

Scrobbles of the alias are counted as scrobbles of the official name from then on (also the already saved ones). Album aliases of the alias move to the official name. If two of them contradict each other, the one of the official name counts. If both names have a custom image or an NSFW mark, only the newer one is kept.

If the alias already exists, it is applied to the saved scrobbles again (e.g. if that failed before).

### ▶️ aliasexport

aliases: `exportalias`

🔒 Export artist name alias/redirect list

Per default a TAB-delimited .txt file, `-aliasexport csv` gives a semicolon-delimited .csv file.

### ▶️ aliasimport

aliases: `importalias`

🔒 Import artist name alias/redirect list

Attach a TAB-delimited .txt file or a semicolon-delimited .csv file: the left column is the alias, the right column the artist name it is redirected to. With more than 10 pairs the answer only names the first few that couldn't be added.

### ▶️ aliasqueue

aliases: `aq`

🔒 List of artists or albums in other scripts without alias

Scrobbled artists whose names aren't only in Latin letters (e.g. Cyrillic, Japanese or Korean) and that have no alias yet, most listeners first. Only artists with at least 2 listeners and 10 plays. Only on the main server, with `music_settings` permission.

- `-aliasqueue` shows the list. The names link to last.fm. A name after ➡️ is a suggestion: an artist in Latin letters with at least two albums of the same names. It can be wrong, so check it first.
- `-aliasqueue albums` shows the albums, with the same limits. Only albums where the artist has another scrobbled album in Latin letters that is likely the same one (similar title in Cyrillic or Greek, or common tracks). It is shown after ➡️, check it here as well. Add other albums with [`-addalbumalias`](#%EF%B8%8F-addalbumalias).
- `-aliasqueue <number> <official name>` adds the alias like [`-addalias`](#%EF%B8%8F-addalias), e.g. `-aliasqueue 12 Yorushika`. `-aliasqueue <number>` takes the suggested name. With the number of an album it adds an album alias.
- `-aliasqueue dismiss <numbers>` removes artists or albums from the list for good, e.g. if they are only scrobbled under this name or the entry is a collaboration.

Artists and albums keep their number (if two albums become the same one through an artist alias, one of the numbers remains). If an alias is removed with [`-removealias`](#%EF%B8%8F-removealias) or [`-removealbumalias`](#%EF%B8%8F-removealbumalias), the entry is on the list again.

### ▶️ as

aliases: `da`, `dba`, `databaseartist`, `artistspelling`, `spelling`

All ways an artist is spelled in your scrobbles

`-as <artist>`, without artist uses the one you are listening to. Mention a user to see the spellings in their scrobbles.

### ▶️ at

aliases: `artisttracks`, `favs`, `fav`

Your top tracks of an artist

`-at <artist>`, without artist uses the one you are listening to. Mention a user to see their track plays. Add a [timeframe](#about-timeframes), the default is all time.

### ▶️ crownban

aliases: `cwban`

🔒 Ban users from gaining crowns

`-crownban <users>` with mentions, IDs or last.fm names. Crown banned users can't take part in the crown game (on all servers). To also remove their existing crowns, use [`-crownremove`](#%EF%B8%8F-crownremove) next.

### ▶️ crownremove

aliases: `cwremove`

🔒 Remove crowns of users

`-crownremove <users>` removes the crowns (on all servers) of users given via mention, ID or last.fm name. `-crownremove all` removes all crowns on this bot.

### ▶️ crowns

aliases: `crown`

Shows crowns of a user on this server

Mention a user or use their ID to show their crowns.

### ▶️ crownseed

aliases: `seedcrowns`

🔒 Hands out crowns to the top listeners of this server

Without argument only free crowns (and crowns of users that can't hold them anymore) are handed out. `-crownseed reset` recalculates all crowns of this server from scratch.

### ▶️ crownunban

aliases: `cwunban`

🔒 Unban users from gaining crowns

`-crownunban <users>` with mentions, IDs or last.fm names. Crowns they had before need to be claimed again.

### ▶️ fmdebug

aliases: `scrobbledebug`

Resync your scrobble data

Recalculates how your scrobbled artist/album/track names are matched (e.g. after artist aliases were added) and removes duplicate scrobbles. You don't need a `-u --force <time>` for that, as nothing is fetched from last.fm again.

### ▶️ from

aliases: `fromcountry`

Your artists from a given place

`-from <country or region>`: your artists from (or associated with) that place, as far as the bot knows their area (e.g. from now playing with MusicBrainz area).

### ▶️ fwk

aliases: `firstartist`, `first`, `fw`

List of users who scrobbled this artist the earliest

`-fwk <artist>`, without artist uses the one you are listening to.

### ▶️ fwka

aliases: `firstalbum`, `fwa`

List of users who scrobbled this album the earliest

`-fwka <artist> - <album>` or just `-fwka <album>`, see [album names](#about-album-and-track-names).

### ▶️ fwkt

aliases: `firsttrack`, `fwt`

List of users who scrobbled this track the earliest

`-fwkt <artist> - <track>` or just `-fwkt <track>`, see [track names](#about-album-and-track-names).

### ▶️ g

aliases: `genres`, `genre`, `ga`, `genreartist`, `genreartists`

Your most listened genres, or your top artists of a genre

- `-g`: your top genres, based on the tags of your top 500 artists (as far as the bot knows them) from MusicBrainz, Spotify and last.fm (RYM's artist genres count too, for artists the bot has them of from [`rym.db`](documentation.md#host-and-bot-masters)). Different spellings of a genre count as one (e.g. post-rock and post rock, r&b and rnb), see [`-genrealias`](#%EF%B8%8F-genrealias).
- `-g <genre>`: your top artists with a tag containing it, e.g. `metal` also finds metalcore and death metal artists. Several genres separated with commas find artists matching all of them.
- Mention a user to see their genres.

Add a [timeframe](#about-timeframes) like `month`, `quarter` or `year`, or a year like `2021`, to see the top genres of that time. Short forms work with two hyphens: `--m`, `--q`, `--y`, ... (also full words and years, e.g. `--month`, `--2021`, anywhere in the arguments).

### ▶️ gwk

aliases: `gw`, `globalwhoknows`, `globalwhoknowsartist`

Who knows an artist among all users of this bot

Like [`-wk`](#%EF%B8%8F-wk), but with all users of this bot. Users outside of this server are shown as 'private user'. A [timeframe](#about-timeframes) or year like `2023` counts only those plays.

### ▶️ gwka

aliases: `globalwhoknowsalbum`, `gwa`

Who knows an album among all users of this bot

Like [`-wka`](#%EF%B8%8F-wka), but with all users of this bot. A [timeframe](#about-timeframes) or year like `2023` counts only those plays.

### ▶️ gwkt

aliases: `globalwhoknowstrack`, `gwt`

Who knows a track among all users of this bot

Like [`-wkt`](#%EF%B8%8F-wkt), but with all users of this bot. A [timeframe](#about-timeframes) or year like `2023` counts only those plays.

### ▶️ imageexport

aliases: `exportimages`

🔒 Export custom images as TXT or CSV

Per default a TAB-delimited .txt file (artist, album, url), `-imageexport csv` gives a semicolon-delimited .csv file.

### ▶️ imageimport

aliases: `importimages`

🔒 Import custom images from TXT or CSV

Attach a TAB-delimited .txt file or a semicolon-delimited .csv file: the first column is the artist, the second the album (empty if the image is for the artist themselves) and the third the URL of the image. At most 10,000 lines. Lines without artist or complete link or with more than three columns are skipped (in a .csv file put links and names with semicolons between two `|`). The bot shows how many of the new names no one has scrobbled. Unlike with [`-setimage`](#%EF%B8%8F-setimage) the bot doesn't check whether the links work. With the host setting `known image hosts` on (see [`-hostsetting`](#%EF%B8%8F-hostsetting)), lines with links to other sites are skipped.

### ▶️ imagequeue

aliases: `iq`

🔒 Decide about requested images

Artist and album images users requested with [`-requestimage`](#%EF%B8%8F-requestimage). Only on the main server, with `music_settings` permission.

| Command | |
|---|---|
| `-imagequeue` | number of open requests and blocked users |
| `-imagequeue artists`, `-imagequeue albums` | the queue, oldest first, with `az` sorted by artist |
| `-imagequeue <number>` | one request with its image (behind a spoiler, as no one has checked it yet) |
| `-imagequeue approve <numbers>` | sets the images, like [`-setimage`](#%EF%B8%8F-setimage) |
| `-imagequeue deny <numbers>` | removes the requests from the queue, the same image can't be requested again for this artist or album. Denied by mistake: `-imagequeue <number>` still shows the request and `-imagequeue approve <number>` still sets the image |
| `-imagequeue postpone <numbers>` | moves the requests to the end of the queue |
| `-imagequeue deny user <@user>` | removes all open requests of a user (e.g. spam); if others requested the same image, the request stays for them. The images can be requested again, also by this user unless you block them. This can't be undone |
| `-imagequeue block <@user>`, `-imagequeue unblock <@user>` | whether a user can request images, open requests stay |

At most 10 numbers at once, they never change. For users a mention or ID, also of users who left the server. The names in the list link to the images, followed by the date and who requested them. Marks: `2 images` (there are 2 requests with different images for this artist or album), `replaces` (there already is a custom image) and `postponed`. If the bot can't draw an image into a chart anymore, it can't be approved and stays in the queue. If a mod sets the requested image with [`-setimage`](#%EF%B8%8F-setimage) or [`-imageimport`](#%EF%B8%8F-imageimport), the request is removed.

The bot reports once a day how many requests are open, see [`-set imagereport`](#%EF%B8%8F-set-imagereport).

### ▶️ ms

aliases: `milestone`, `scrobble`

Shows scrobble/milestone

- `-ms`: your last milestone
- `-ms <n>`: your n-th scrobble
- `-ms last`: your last scrobble, `-ms rand`: a random scrobble

Mention a user to see their scrobbles.

### ▶️ nsfwcheck

aliases: `possiblensfw`

🔒 List of album covers that might be NSFW

Albums whose cover is blocked on RateYourMusic (RYM), as suggestions for [`-setnsfw`](#%EF%B8%8F-setnsfw). RYM also blocks covers with e.g. blood or violence, so nothing is marked automatically. Only for moderators of the main server (`music_settings` permission) and the host, because the marks count for all servers.

- `-nsfwcheck` lists the albums no one has decided on yet, most played first. The names link to the cover (or to the album on last.fm), the pictures themselves aren't shown.
- `-nsfwcheck mark <numbers>` marks albums as NSFW, e.g. `-nsfwcheck mark 1 3 5`
- `-nsfwcheck dismiss <numbers>` removes albums from the list for good

An album keeps its number, also when others are marked or dismissed. The list is collected when the command is used for the first time, which can take a few minutes. After that, new RYM data adds the newly blocked covers. The plays are from the time an album was added to the list.

### ▶️ o

aliases: `overview`

Shows a daily overview of your scrobbles

Listening time, plays, top 3 genres and top artist, album and track per day of the past 28 days. Give a number up to 100 for more or fewer days (4 days per page). Mention a user to see their overview.

### ▶️ pace

aliases: `pc`

Shows your scrobble pace

Per default your pace is based on the past 4 weeks. Give `d`, `w`, `f`, `m`, `q`, `h`, `y` or `a` (all scrobbles) to change the base timeframe. With a target scrobble number (e.g. `-pace 100000`) the bot calculates when you would reach that target. Mention a user to see their pace.

### ▶️ peek

aliases: `crownpeek`

Show which crowns you *could* get

Lists the artists you are the top listener of on this server (with at least 30 plays) without holding their crown yet. Mention a user to peek at their possible crowns.

This command needs to be turned on per server via [`-peek on`](#%EF%B8%8F-peek-on) (by users with music_settings permission, only on servers with moderation).

### ▶️ peek off

aliases: `disable`

🔒 Turn the crown peek command off for this server

### ▶️ peek on

aliases: `enable`

🔒 Turn the crown peek command on for this server

### ▶️ rec

aliases: `recommend`

Recommends albums you haven't scrobbled yet

`-rec` shows up to 100 albums that fit the genres you scrobble, and are well rated on RateYourMusic (at most 3 per artist). Mention a user anywhere in the command to see the recommendations for them. An album counts as heard with its first scrobble. This needs the RateYourMusic database [`rym.db`](documentation.md#host-and-bot-masters), and at least 30% of the plays need genres. Your genres come from the sources that aren't off in your [`-tagsettings`](#%EF%B8%8F-tagsettings).

There are three modes:

- `obvious` (default): albums that fit your genres, are well rated and well known
- `niche`: hidden gems, only the third of the albums with the fewest ratings (of those your options leave, so `-rec niche g:jazz` is niche among jazz albums), or up to `max:` ratings
- `curveball`: unusual genre combinations: a genre you know with one that is new to you (or that you hardly hear), or two you know but rarely hear together, e.g. "Melodic Death Metal (15%) meets Bluegrass (new)". Only genres of different kinds count (not two kinds of metal, or folk and folk rock)

Mode and options can be combined, e.g. `-rec niche g:black metal d:atmospheric 90s new`:

| Option | |
|---|---|
| `g:<genre>`, `-g:<genre>` | only / no albums with this genre (also within a genre: `g:black metal` finds atmospheric black metal) |
| `g1:<genre>`, `g2:<genre>` | only albums with it as primary / secondary genre |
| `d:<descriptor>`, `-d:<descriptor>` | only / no albums with this descriptor, e.g. `d:melancholic` |
| `new` | only artists you never scrobbled |
| `1994`, `2005-2025`, `90s`, `2010s` | release year, range of years or decade (also with `year:` in front) |
| `min:<number>`, `max:<number>` | number of ratings (`min:` can't go below the bot's own minimum, default 25) |
| `ep`, `all` | EPs only, or all release types (default: albums only) |
| `sort:<value>` | sort by `match` (how well the genres fit), `help` (the score below), `rating`, `votes` or `year` instead of the mode's own ranking, without the limit per artist |

Several genres can be separated by commas, the albums need all of them. If you ask for a genre or descriptor, albums without any genre you know are shown too, after the others. A genre or descriptor can have several words; if one of them is an option itself, connect them with a hyphen (`g:new-wave`).

The score of an album is its rating minus a margin of error, which is larger the fewer ratings it has: `3.99` = 4.30 − 0.31 with 25 ratings. The last line of each album shows which of your genres it fits (or its unusual combination), with their share of your plays; `Jazz Rap (jazz 28%)` means you know it through a related genre, jazz.

### ▶️ reloaddbs

aliases: `reloadscrobbles`, `reloadrwdb`

🔒 Resync the scrobble data of everyone

Recalculates how all scrobbled artist/album/track names are matched (e.g. after artist or album aliases were added, or after an update changed how names are compared, such as which letters with diacritics count as plain letters). The name aliases and the saved Metallum names are updated first. `-reloaddbs full` also removes duplicate scrobbles of all users. This might take a while and blocks scrobble updates in the meantime.

### ▶️ removealbumalias

aliases: `delalbumalias`

🔒 Remove album name alias/redirect

`-removealbumalias <artist>; <album>` with the alias or the official album name. All redirects from and to this name are removed. Custom images and NSFW marks that were dropped have to be set again, other saved info of these albums is looked up again (RateYourMusic data stays).

If the command failed halfway (e.g. because the bot was stopped), add the alias again and then remove it.

### ▶️ removealias

aliases: `delalias`

🔒 Remove artist name alias/redirect

`-removealias <name>` with the alias or redirect target name, several separated by semicolons. All redirects from and to these names are removed. Album aliases stay with the official name, the answer lists them.

Not everything is as before the alias: custom images and NSFW marks that were dropped have to be set again, the saved info of the artists and the albums both have (e.g. tags) is looked up again when it's needed or by `music info auto fetch` (RateYourMusic data of albums stays), and a crown can be free until the next [`-wk`](#%EF%B8%8F-wk).

If the command failed halfway (e.g. because the bot was stopped), add the alias again and then remove it.

### ▶️ removeimage

aliases: `delimage`

🔒 Remove custom artist or album image

`-removeimage <artist>` or `-removeimage <artist>; <album>`, with semicolons separating the arguments (`<artist> - <album>` works too). For an artist with ` - ` in the name put a semicolon after it: `-removeimage <artist>;`. Album names with semicolons only work in the form `<artist>; <album>`.

### ▶️ requestimage

aliases: `suggestimage`

Request an artist or album image

`-requestimage <artist>; <url>` or `-requestimage <artist>; <album>; <url>`, with the same rules for the names as [`-setimage`](#%EF%B8%8F-setimage). Mods decide whether everyone sees the image. Until then only you see it, in your own [`-chart`](#%EF%B8%8F-chart), [`-top`](#%EF%B8%8F-top), [`-userartistchart`](#%EF%B8%8F-userartistchart) and [`-blchart`](#%EF%B8%8F-blchart), also instead of an existing custom image.

- Only links (`https://`) to the image itself, at most 250 characters long, on these sites: imgur, freeimage.host, last.fm, Spotify, Apple Music, Bandcamp, RateYourMusic, Metal Archives, Discogs, Wikimedia and Cover Art Archive. Uploaded images can't be used. For imgur the page of an image (`imgur.com/<id>`) works too, but not an album (`imgur.com/a/...`, `imgur.com/gallery/...`): there open the image and copy its address.
- The bot has to be able to draw the image into a chart: JPEG, PNG, GIF (its first frame) or WebP, at most 5 MB and 25 million pixels.
- You can have 10 open requests. If someone else already requested the same image, you are added to their request.

### ▶️ sa

aliases: `serverartist`, `serverartists`

Serverwide top artists

`-sa <timeframe> <sorting>`: the default [timeframe](#about-timeframes) is `week`, the default sorting `score` (or `plays`/`listeners`, see [server rankings](#about-server-rankings)).

### ▶️ saa

aliases: `serverartistalbum`, `serverartistalbums`

Serverwide top albums of an artist

`-saa <artist>`, without artist uses the one you are listening to. The default [timeframe](#about-timeframes) is `alltime`, the default sorting `score` (or `plays`/`listeners`, see [server rankings](#about-server-rankings)). Timeframe and sorting go before or after the artist name; mark them with two hyphens (`--year`, `--plays`) if the artist name contains such a word and isn't recognised.

### ▶️ sab

aliases: `serveralbum`, `serveralbums`

Serverwide top albums

`-sab <timeframe> <sorting>`: the default [timeframe](#about-timeframes) is `week`, the default sorting `score` (or `plays`/`listeners`, see [server rankings](#about-server-rankings)).

### ▶️ sat

aliases: `serverartisttrack`, `serverartisttracks`

Serverwide top tracks of an artist

`-sat <artist>`, without artist uses the one you are listening to. The default [timeframe](#about-timeframes) is `alltime`, the default sorting `score` (or `plays`/`listeners`, see [server rankings](#about-server-rankings)). Timeframe and sorting go before or after the artist name; mark them with two hyphens (`--year`, `--plays`) if the artist name contains such a word and isn't recognised.

### ▶️ scban

aliases: `scrobbleban`

🔒 Ban users from having their scrobbles saved in this bot's database

`-scban <users>` with mentions, IDs or last.fm names. Deletes their scrobbles and crowns (after confirmation). Their now playing commands still work.

### ▶️ scunban

aliases: `scrobbleunban`

🔒 Unban users from having their scrobbles saved in this bot's database

`-scunban <users>` with mentions, IDs or last.fm names. They can fetch their scrobbles again with [`-u`](#%EF%B8%8F-u).

### ▶️ serverartistcrowns

aliases: `serverartistcrownholders`, `sach`, `servercrownholders`, `sch`, `artistcrowns`

Shows top 100 artists of this server + crown holders

Give a number X to see the top X artists, or `all` for all artists.

### ▶️ servercrowns

aliases: `servercrown`, `crownleaderboard`, `clb`, `crownsleaderboard`

Shows leaderboard of crowns per user on this server

### ▶️ setimage

aliases: `addimage`

🔒 Set artist or album image

`-setimage <artist>; <url>` or `-setimage <artist>; <album>; <url>`, with semicolons separating the arguments (`<artist> - <album>; <url>` works too). For an artist with ` - ` in the name use two semicolons: `-setimage <artist>; ; <url>`. Album names with semicolons only work in the form `<artist>; <album>; <url>`. The link has to lead to the image itself, not to a web page (except the imgur page of an image, `imgur.com/<id>`). The bot tries to draw the image like in a chart and warns if that doesn't work (e.g. a broken link, a damaged file, not a JPEG, PNG, GIF or WebP image, more than 5 MB or 25 million pixels), but sets it anyway. The bot notes if no one has scrobbled the artist or album (e.g. a misspelled name). Custom images are preferred over images from last.fm or Spotify.

When [`-cover`](#%EF%B8%8F-cover), [`-wk`](#%EF%B8%8F-wk), [`-wka`](#%EF%B8%8F-wka) or [`-ai`](#%EF%B8%8F-ai) come across a custom image whose link is broken, the bot removes it, with a message in the main server's bot channel. So a link that is already broken when you set it doesn't stay for long. This doesn't apply to links to Discord attachments, as they expire outside of Discord.

The host can limit the links to the sites of [`-requestimage`](#%EF%B8%8F-requestimage) (`known image hosts` in [`-hostsetting`](#%EF%B8%8F-hostsetting)). Users without permission can request images with [`-requestimage`](#%EF%B8%8F-requestimage).

### ▶️ setnsfw

aliases: `marknsfw`

🔒 Mark album covers as NSFW

`-setnsfw <artist> - <album>` sets an album cover as Not Safe For Work, several pairs separated by semicolons. You can leave out special characters (especially hyphens, as they might confuse the parser). The bot notes if no one has scrobbled the album (e.g. a misspelled name). [`-nsfwcheck`](#%EF%B8%8F-nsfwcheck) lists candidates. The marks count for all servers, how marked covers are shown is set per server with [`-set nsfw`](#%EF%B8%8F-set-nsfw): by default [`-cover`](#%EF%B8%8F-cover) and image charts spoiler them, and thumbnails (e.g. now playing, who knows) show a placeholder picture instead.

### ▶️ setsfw

aliases: `marksfw`, `unmarknsfw`

🔒 Remove the NSFW marking from album covers

`-setsfw <artist> - <album>`, several pairs separated by semicolons.

### ▶️ showalias

aliases: `alias`

Show artist and album name aliases/redirects of an artist

`-showalias <artist>` shows which names are counted as this artist, whether the artist itself is redirected to another name and which of its albums have aliases.

### ▶️ st

aliases: `servertrack`, `servertracks`

Serverwide top tracks

`-st <timeframe> <sorting>`: the default [timeframe](#about-timeframes) is `week`, the default sorting `score` (or `plays`/`listeners`, see [server rankings](#about-server-rankings)).

### ▶️ stats

aliases: `stat`, `scrobbles`

Shows your scrobble stats

Total scrobbles, number of artists/albums/tracks, average per day, top artist and crowns. Mention a user to see their stats.

With a [timeframe](#about-timeframes) (`day` to `year`) or a calendar year like `2023`, you get the stats of that time: scrobbles, artists/albums/tracks, new artists (first scrobbled then), average per day and top artist.

### ▶️ streak

aliases: `str`

Shows your current streak

Updates your scrobbles first (if no other update is running). Mention a user to see their current streak. [`-streaks`](#%EF%B8%8F-streaks) (or `-streak history`) shows your streak history.

### ▶️ streak history

aliases: `all`

Same as [`-streaks`](#%EF%B8%8F-streaks).

### ▶️ streaks

aliases: `streakhistory`

Shows your streak history

Streaks are at least 25 plays of the same artist in a row. Mention a user to see their streaks.

| Argument | |
|---|---|
| `time` | newest streaks first (default) |
| `chronological` | oldest streaks first |
| `artist` | sorted by artist streak length |
| `album` | album streaks (25+ plays of the same album in a row), sorted by length |
| `track` | track streaks (10+ plays of the same track in a row), sorted by length |

### ▶️ ta

aliases: `topartist`, `topartists`

Your top artists

Add a [timeframe](#about-timeframes), the default is `month`. Mention a user to see their top artists.

### ▶️ tab

aliases: `topalbum`, `topalbums`

Your top albums

Add a [timeframe](#about-timeframes), the default is `month`. Mention a user to see their top albums.

### ▶️ tagstats

aliases: `musicinfostats`

🔒 Shows how much music info the bot has saved

Counts the artists, albums and tracks in the scrobble database and in the info tables, and how many of the scrobbled ones have tags, images (artists), covers (albums) and lengths (tracks) from last.fm, MusicBrainz, RateYourMusic, Spotify and custom images. Counting goes through all scrobbles, so it can take a while with a large database.

Needs `music_settings` permission on the main server, or bot master permissions.

### ▶️ tastecomparison

aliases: `compare`, `comparison`, `taste`, `tastes`, `t`, `tastecompare`, `tc`

Compares most listened artists of 2 users

`-t <user>` compares your taste to that of the given user (ID, mention or last.fm name), `-t <user1> <user2>` compares these 2 users.

The answer has two pages, the buttons keep working after a reboot:

- 🎸 **Shared artists:** the algorithm compares the top 1000 artists of both users and shows the top 15 artists both are listening to. The overlap is weighted by plays (for each shared artist the smaller of the two users' shares of their plays of their top 1000 artists, added up), so a shared favourite counts more than a shared one-off. The plain share of artists in common is shown next to it (as Top N/M if your lists have different lengths). The artist compatibility uses the weighted overlap, on its own scale.
- 🎼 **Genres:** how much your genres overlap and the top shared genres, as share of each user's plays with genre data. The genres use the tags of the same top 1000 artists from MusicBrainz, Spotify and last.fm (in this order of trust; RYM's artist genres come first, for artists the bot has them of from [`rym.db`](documentation.md#host-and-bot-masters)), and each play is split across the artist's genres. The genre overlap is naturally much higher, so it has a separate scale.

| Argument | |
|---|---|
| a number n from 1 to 100 | shows the top n artists |
| `--h` | ranking by harmonic mean (default and recommended) |
| `--g` | geometric mean (how some other apps work) |
| `--a` | arithmetic mean (not recommended) |
| `--q` | quadratic mean (not recommended) |
| `--nh`, `--ng`, ... | normalise first: artists are ranked and shown by each user's share of their top 1000 artists' plays (the same shares as the overlap) |
| `--genres` | start on the genre page |
| a timeframe with two hyphens | compare only the scrobbles of that time, e.g. `--y`, `--month`, `--quarter`, `--2021` (`--h`, `--q` and `--a` are the means, so use `--half`, `--quarter` and `--all`) |

### ▶️ ts

aliases: `dt`, `dbt`, `dat`, `databasetrack`, `trackspelling`

All ways a track is spelled in your scrobbles

`-ts <artist> - <track>` or just `-ts <track>`, see [album and track names](#about-album-and-track-names). Mention a user to see the spellings in their scrobbles.

### ▶️ tt

aliases: `toptrack`, `toptracks`

Your top tracks

Add a [timeframe](#about-timeframes), the default is `month`. Mention a user to see their top tracks.

### ▶️ u

aliases: `update`, `fmu`, `fmupdate`, `scrobbleupdate`

Manually update your scrobbles

Fetches your new scrobbles from last.fm into this bot's database.

- `-u --force all` reloads ALL scrobbles from scratch.
- `-u --force 2 weeks` reloads everything after a given point in time (default 2 weeks).

### ▶️ wk

aliases: `w`, `whoknows`, `whoknowsartist`

List of users with most scrobbles of an artist

`-wk <artist>`, without argument uses the artist you are listening to. If no one listened to it, the bot suggests the closest spelling the server scrobbled.

The picture is the custom image of the artist ([`-setimage`](#%EF%B8%8F-setimage)), else the one from Spotify, else the band photo from Metal Archives.

The top listener with at least 30 plays gets the crown of this artist on this server. Crowns always go by the plays of all time, but you can add a [timeframe](#about-timeframes) or a calendar year like `2023` to count only those plays.

[`-gwk`](#%EF%B8%8F-gwk) also shows [inactive users](#%EF%B8%8F-set-inactivityrole) and users of this bot outside this server (as 'private user').

### ▶️ wka

aliases: `whoknowsalbum`, `wa`

List of users with most scrobbles of an album

`-wka <artist> - <album>` or just `-wka <album>`, see [album names](#about-album-and-track-names). Add a [timeframe](#about-timeframes) or a calendar year like `2023` to count only those plays. Crowns always go by the plays of all time.

[`-gwka`](#%EF%B8%8F-gwka) also shows [inactive users](#%EF%B8%8F-set-inactivityrole) and users of this bot outside this server (as 'private user').

### ▶️ wkban

aliases: `whoknowsban`

🔒 Ban users from being displayed on who knows lists

`-wkban <users>` with mentions, IDs or last.fm names. Also removes their crowns, and they can't gain new ones. In global who knows they're shown as 'private user'.

### ▶️ wkt

aliases: `whoknowstrack`, `wt`

List of users with most scrobbles of a track

`-wkt <artist> - <track>` or just `-wkt <track>`, see [track names](#about-album-and-track-names). Add a [timeframe](#about-timeframes) or a calendar year like `2023` to count only those plays. Crowns always go by the plays of all time.

[`-gwkt`](#%EF%B8%8F-gwkt) also shows [inactive users](#%EF%B8%8F-set-inactivityrole) and users of this bot outside this server (as 'private user').

### ▶️ wkunban

aliases: `whoknowsunban`

🔒 Unban users from being displayed on who knows lists

`-wkunban <users>` with mentions, IDs or last.fm names. Crowns they had before need to be claimed again.

### ▶️ year

aliases: `yearreview`, `review`, `yir`, `yearinreview`, `recap`, `wrapped`

Shows your year in review

`-year 2023`: your scrobble total of a calendar year, your top 10 genres and artists (page 1) and albums and tracks (page 2). Without a year it shows the current year from April on, the year before up to March. Mention a user to see their year.

- Each entry has an arrow for its rank compared to the year before (🆕: not listened to then).
- Each list shows the 3 biggest rises (into the top 15 by at least 5 ranks) and drops (out of the top 15 of the year before by at least 5 ranks).
- Genres count like [`-genrewheel`](#%EF%B8%8F-genrewheel): each scrobble is split across the genres of its release (or artist), with your own tag sources.

## ⚙️ Cog 7: Music Scrobbling Visuals

Charts, clocks and graphs of your scrobbles. They need optional modules on the bot's host (pandas, bar_chart_race, Pillow); without them the commands are turned off, except the plays commands, which then send their numbers without graph. The timeframes work as described in [About timeframes](#about-timeframes), album and track names as in [About album and track names](#about-album-and-track-names).

### About plays graphs

The plays commands ([`-ap`](#%EF%B8%8F-ap), [`-abp`](#%EF%B8%8F-abp), [`-atp`](#%EF%B8%8F-atp), [`-gp`](#%EF%B8%8F-gp) and the server versions [`-sap`](#%EF%B8%8F-sap), [`-sabp`](#%EF%B8%8F-sabp), [`-satp`](#%EF%B8%8F-satp), [`-sgp`](#%EF%B8%8F-sgp)) show a graph of the plays over time. Depending on the length of the timeframe, the bars are per hour (up to 1 day), day (up to 24 days), week (up to 24 weeks), month (up to 24 months) or year (longer). The default timeframe is `alltime`.

The server versions show the total plays and listeners, the top listeners and the plays of everyone (stacked bars of the top listeners and the others). They count the active members of the server: no [inactive members](#%EF%B8%8F-set-inactivityrole), no who knows/scrobble ban.

### About genre options

The genre commands ([`-noodles`](#%EF%B8%8F-noodles), [`-servernoodles`](#%EF%B8%8F-servernoodles), [`-genrewheel`](#%EF%B8%8F-genrewheel), [`-servergenrewheel`](#%EF%B8%8F-servergenrewheel)) count each scrobble once, split across the genres of its release (or of its artist if the release has none). The genres are merged from RateYourMusic (mostly releases), MusicBrainz, Spotify (artists only, Spotify has no release genres) and last.fm. Genre spellings are merged, see [`-genrealias`](#%EF%B8%8F-genrealias), and banned tags don't count, see [`-tagban`](#%EF%B8%8F-tagban).

| Option | |
|---|---|
| `src: rym, mb, spotify, lfm, ma` | only use these sources (`ma`: Metal Archives genres of metal bands; `rym`: mostly genres of releases, of artists only the ones from [`rym.db`](documentation.md#host-and-bot-masters)). Default for your own charts: the genre sources of your [`-tagsettings`](#%EF%B8%8F-tagsettings) that aren't off; for server charts: all five |
| `artist` | only use artist genres |
| `mix` | mix release and artist genres |
| `text` | the numbers as text instead of the image |

### ▶️ abp

aliases: `albumplays`, `alp`, `aap`

Your plays of an album

`-abp <artist> - <album>` or just `-abp <album>` (see [album names](#about-album-and-track-names)). Includes your plays in the past 7 days and a [graph](#about-plays-graphs) of your plays over time. Mention a user to see their plays. Add a [timeframe](#about-timeframes) for the plays and graph of that time.

### ▶️ ap

aliases: `artistplays`

Your plays of an artist

`-ap <artist>`, without artist uses the one you are listening to. Includes your plays in the past 7 days and a [graph](#about-plays-graphs) of your plays over time. Mention a user to see their plays. Add a [timeframe](#about-timeframes) for the plays and graph of that time.

### ▶️ atp

aliases: `trackplays`, `tp`

Your plays of a track

`-atp <artist> - <track>` or just `-atp <track>` (see [track names](#about-album-and-track-names)). Includes your plays in the past 7 days and a [graph](#about-plays-graphs) of your plays over time. Mention a user to see their plays. Add a [timeframe](#about-timeframes) for the plays and graph of that time.

### ▶️ chart

aliases: `c`, `albumchart`

Album cover chart of your recent music

| Argument | |
|---|---|
| timeframe | `day`, `week` (default), `fortnight`, `month`, `quarter`, `half`, `year`, `alltime`, a calendar year like `2023` or a time like `time: 3 months` |
| size | `3x3` (default), `4x5`, `10x10` etc. (up to 12x12, only for the layouts `captions` and `sidebar` and for `export`) |
| `top 16` | the number of albums instead of a size |
| layout | `captions` (default), `sidebar`, `pyramid` or `list`, see below |
| `export` (or `csv`) | a file with the names instead of a picture, see below |
| user mention | the chart of that user (or their ID) |
| `server` | a chart of this server |
| `local` | use this bot's scrobble database instead of last.fm (aliases are joined in both, with last.fm only among the entries loaded for the chart) |
| `font: 150` | caption size in percent |
| `num` (or `numbered`) | show the play counts in the top right corner of each cover (`pyramid`: below the name, `export`: in parentheses after the name) |
| `skip` | leave out albums without a cover (the next ones fill their places) |
| `r2025`, `r2015-2017`, `r90s` (or `release: 2025` etc.) | only albums released in that year, range of years or decade (`20s`: 2020-2029), of all your scrobbles unless you add a timeframe |
| `new` (or `discoveries`) | highlight the albums first played in the timeframe with a red frame, all others are darkened, with grey text |
| `newonly` (or `discoveriesonly`, `new_only`, `discoveries_only`) | only albums first played in the timeframe |

| Layout | | At most |
|---|---|---|
| `captions` (or `grid`) | covers with the names on them | 12x12 |
| `sidebar` (or `side`, `topsters`) | covers without text, the names of each row next to it | 6 columns, 12 rows |
| `pyramid` | numbered covers, the first places are larger | 50 albums (default 10) |
| `list` | one row per album with its name and plays, two columns for more than 10 | 20 albums (default 10) |

E.g. `-chart month 5x5 num`, `-chart year sidebar 5x5` or `-chart 2025 pyramid top 30`. The order of the arguments doesn't matter. If arguments are unknown or don't fit together (e.g. two timeframes, or a size for `pyramid`), the bot tells you what's wrong instead of drawing a chart.

`-chart 2025 top 50 export` gives a `.csv` file with the names of the same albums as `artist - album`, one per line and separated by semicolons (semicolons in names become commas), so you can add them to your backlog: attach the file to [`-blim`](#%EF%B8%8F-blim) or paste the text after [`-add`](#%EF%B8%8F-add). With `-top` it contains only the artists. Add `num` for the number of plays: `artist - album (194)`. Like the chart it has 9 entries without a size and at most 144. `font`, `skip`, `new` and layouts can't be combined with it.

`-chart 2025` shows what you played most in 2025, `-chart r2025` your most played albums that were released in 2025. The release years come from the bot's database (Metal Archives, MusicBrainz, RateYourMusic), albums without a saved year are left out.

`-chart 2025 new` highlights the albums you discovered in 2025. For a server chart these are the albums none of its members had played before. Whether an album is new depends on the scrobbles in the bot's database, so import yours with [`-u`](#%EF%B8%8F-u) first. All time charts have no discoveries.

If a cover can't be loaded (e.g. its site is down), the bot uses another saved cover of the album. If there is none that works, it shows a white star. Once no further cover has loaded for 10 seconds, the chart is posted without the missing ones. The reply then says how many images couldn't be loaded.

For a chart of albums of your choice see [`-blchart`](#%EF%B8%8F-blchart).

### ▶️ genrewheel

aliases: `wheel`, `genrepie`, `genrespie`, `gwheel`

Your genres of a timeframe as a wheel

Shows the share of each genre in your scrobbles of the timeframe as a wheel, with a list of the shares and plays. Mention a user, use their ID or their last.fm name to see their wheel (default: you).

| Argument | |
|---|---|
| timeframe | `day`, `week` (default: the past 7 days), `fortnight`, `month`, `quarter`, `half`, `year`, `all` or a calendar year like `2023` |
| `top: <3-8>` | genres with their own slice (default 8, the rest is `other`) |
| `minutes` | weigh by listening time instead of scrobbles (track lengths saved in the bot, unknown ones count 3 minutes) |
| `parents` | sum the genres into parent genres (e.g. death metal and black metal into metal, synthpop into pop; a rough grouping by keywords) |
| `src:`, `artist`, `mix`, `text` | see [genre options](#about-genre-options) |

E.g. `-genrewheel month` or `-wheel 2024, top: 5, src: mb, minutes, parents`.

### ▶️ gp

aliases: `genreplays`

Your plays of a genre

`-gp <genre>` counts your plays of all artists with a tag containing the genre (same matching as [`-g <genre>`](#%EF%B8%8F-g): `metal` also counts metalcore and death metal artists, spelling doesn't matter). Several genres separated with commas count only artists matching all of them.

Includes your plays in the past 7 days and a [graph](#about-plays-graphs) of your plays over time. Mention a user to see their plays. Add a [timeframe](#about-timeframes) before or after the genre.

### ▶️ listeningclock

aliases: `lc`, `clock`, `scrobbleclock`

Scrobbles per hour of the day as a clock

Mention a user (or use their ID) to see their clock (default: you).

| Argument | |
|---|---|
| timeframe | `day`, `week`, `fortnight`, `month`, `quarter`, `half`, `year`, `alltime`, a calendar year like `2023` or a time like `time: 3 months` (default: past 4 weeks) |
| `split` | two clocks next to each other: Monday to Friday and the weekend (for timeframes of at least a week) |
| `split4` (also `--split 4`, `split: 4`) | four clocks: Monday to Thursday, Friday, Saturday and Sunday (compared by scrobbles per day) |
| `--daystart 6` (or `daystart: 0`) | only with `split` or `split4`: for the split a day starts at 04:00 by default, so listening until 2 AM in the night to Saturday still counts to Friday (the bars stay at their real hour); 0 to 12, 0 = midnight |
| `minutes` | weigh by listening time (track lengths, 3 minutes if unknown) instead of scrobbles; a track that runs into the next hour counts to both hours by the part played in each, and lasts at most until the next scrobble (skipped tracks) |
| `--tz Europe/Berlin` (or `tz: america/new_york`, `--tz CET`, `--tz EST`, `--tz UTC+2`, `--tz UTC-5:30`, `utc`) | time zone of the hours; default: the zone of the user's location set with [`-weather set`](#%EF%B8%8F-weather-set), UTC if not set |

Abbreviations use the zone of their region incl. daylight saving time (e.g. EST and EDT both New York); IST is India, CST US Central, BST British Summer Time.

E.g. `-lc month, split`, `-lc split4 --tz CET --daystart 5` or `-lc year, minutes`.

### ▶️ noodles

aliases: `noodle`, `genrenoodles`, `noods`

Your top genres per week as lines

Shows the top genres of each of the past weeks and joins each genre's weeks with a line. A week is Monday to Sunday UTC, unless the host set another week start and time zone (e.g. Friday to Thursday like the music charts); the last column is the current week so far. Mention a user, use their ID or their last.fm name to see their noodles (default: you).

| Argument | |
|---|---|
| `weeks: <4-16>` | number of weeks (default 8) |
| `top: <5-12>` | genres per week (default 8) |
| `src:`, `artist`, `mix`, `text` | see [genre options](#about-genre-options) |

E.g. `-noodles weeks: 12, src: mb, spotify`.

### ▶️ racechart

aliases: `rc`, `barchartrace`, `bcr`

Create a race chart of your scrobbles

The arguments are separated by a comma or semicolon, e.g. `-bcr time: year, bars: 10, steps: 60` or `-bcr quarter, bars: 10, scope: server`.

| Argument | |
|---|---|
| `time:` | `day`, `week`, `fortnight`, `month`, `quarter`, `half`, `year`, `all` (default) or a calendar year like `2023` |
| `bars:` | 1 to 50 (default 10) |
| `steps:` | 7 to 200 |
| `scope:` | `server` or a user mention/ID (default: you) |

### ▶️ racechartexport

aliases: `rce`, `rcexport`, `bcre`

Export the race chart data of your scrobbles as .csv

Takes the same arguments as [`-racechart`](#%EF%B8%8F-racechart), e.g. `-rce time: year, steps: 60, scope: server`. The csv file is comma-delimited and contains all artists (not only the ones that would be shown in the race chart).

### ▶️ sabp

aliases: `serveralbumplays`

Plays of an album on this server

`-sabp <artist> - <album>` or just `-sabp <album>` (see [album names](#about-album-and-track-names)). Total plays and listeners, the top listeners and a [graph](#about-plays-graphs) of everyone's plays over time. Add a [timeframe](#about-timeframes).

### ▶️ sap

aliases: `serverartistplays`

Plays of an artist on this server

`-sap <artist>`, without artist uses the one you are listening to. Total plays and listeners, the top listeners and a [graph](#about-plays-graphs) of everyone's plays over time (stacked bars of the top 8 listeners and the others). Add a [timeframe](#about-timeframes).

`-sapa <artist>` (or `-sapr`, or `-sap <artist> --albums`) splits the graph's bars by album instead of by listener (the 8 albums with most plays, the rest as others).

### ▶️ satp

aliases: `servertrackplays`

Plays of a track on this server

`-satp <artist> - <track>` or just `-satp <track>` (see [track names](#about-album-and-track-names)). Total plays and listeners, the top listeners and a [graph](#about-plays-graphs) of everyone's plays over time. Add a [timeframe](#about-timeframes).

### ▶️ serverartistchart

aliases: `sac`

Chart of an artist's top albums on this server

`-sac <artist>`, without argument the chart of the artist you're currently listening to. Also shows the top 5 listeners of the artist on this server.

### ▶️ servergenrewheel

aliases: `swheel`, `sgenrewheel`, `servergenrepie`, `sgwheel`

The server's genres of a timeframe as a wheel

Like [`-genrewheel`](#%EF%B8%8F-genrewheel) (with the same arguments), for the scrobbles of all active members of this server together (no [inactive members](#%EF%B8%8F-set-inactivityrole), no who knows/scrobble ban). E.g. `-servergenrewheel month` or `-swheel year, top: 6, parents`.

### ▶️ servernoodles

aliases: `snoodles`, `servernoodle`, `servergenrenoodles`, `snoodle`, `servernoods`

The server's top genres per week as lines

Like [`-noodles`](#%EF%B8%8F-noodles) (with the same arguments), for the scrobbles of all active members of this server together (no [inactive members](#%EF%B8%8F-set-inactivityrole), no who knows/scrobble ban). E.g. `-servernoodles weeks: 12, top: 10`.

### ▶️ sgp

aliases: `servergenreplays`

Plays of a genre on this server

`-sgp <genre>` counts the plays of all artists with a tag containing the genre (same matching as [`-g <genre>`](#%EF%B8%8F-g), several genres separated by commas must all match). Total plays and listeners, the top listeners and a [graph](#about-plays-graphs) of everyone's plays over time. Add a [timeframe](#about-timeframes) before or after the genre.

### ▶️ top

aliases: `topartistchart`, `topchart`, `artistchart`

Artist image chart of your recent music

Takes the same arguments as [`-chart`](#%EF%B8%8F-chart): timeframe, size or `top 16`, layout or `export`, user mention or `server`, `local`, `font`, `num`, `skip`, `new`, `newonly` (but no release year).

### ▶️ userartistchart

aliases: `uac`, `myac`, `myartistchart`, `mac`, `artistalbumchart`, `aac`

Chart of an artist's top albums of you (or other users)

`-uac <artist>`, without argument the chart of the artist you're currently listening to. Mention users (or use their IDs) to see a chart made up from their scrobbles combined.

## ⚙️ Cog 8: Music Info

Info about artists, albums and genres from the bot's scrobble database, last.fm and other websites (Metal Archives, RateYourMusic, MusicBrainz, Wikipedia). Without argument, the commands use what you are listening to right now (Spotify, MusicBee, Apple Music or last.fm). The host can switch off the website lookups, see [`-hostsetting`](#%EF%B8%8F-hostsetting).

### ▶️ ai

aliases: `artistinfo`

Information about an artist

`-ai <artist>`: area, last.fm and server stats, crown, your plays, similar artists and a short bio. Without argument uses the artist you are listening to.

### ▶️ cover

aliases: `co`, `cov`, `albumart`, `albumcover`

Shows an album cover

`-cover <artist> - <album>`, or just `-cover <album>`, or without argument for the album you are listening to. Covers marked with [`-setnsfw`](#%EF%B8%8F-setnsfw) are spoilered (or as set with [`-set nsfw`](#%EF%B8%8F-set-nsfw)).

Without artist, the bot takes the artist you have the most plays of this album from. If you have none, the plays on this server count, then those of all users of this bot. If nobody has scrobbled the album, you get the one with the closest spelling (also for a misspelled `<artist> - <album>` without cover); the footer then says what it was matched to.

### ▶️ membertimeline

aliases: `mtl`, `lineup`, `bandtimeline`

Band member timeline

`-mtl <bandname>` gives an image of the band's line-up over time: one row per member with a bar for each period in the band, coloured by the member's role (vocals, guitar, bass, drums, ...), further roles as thin stripes inside the bar, and a vertical line for each studio album.

If the band name is not unique, you get a list of possible bands numbered from 1 to n. Then use `-mtl <bandname>; <index>` to get the timeline of that band, or `-mtl <bandname>; <country>` if that is a unique combination.

| Option | |
|---|---|
| `--live` | also show live and touring musicians (lighter bars) |
| `--eps` | also mark the EPs (thin lines) |
| `--source wp`, `--source ma`, `--source mb` | only use Wikipedia, Metal Archives or MusicBrainz |

**Where the data comes from:** the band is looked up on MusicBrainz. If its Wikipedia article (or the article's list of members) has a member timeline, the bot redraws that one: thin bars there mean a limited role (session, stand-in, hiatus). Otherwise the members come from the Metal Archives (the complete line-up saved by [`-ma`](#%EF%B8%8F-metal), or fetched for the band linked on its MusicBrainz page; years only), else from MusicBrainz. Bands with no members there can't be shown (they can be added on musicbrainz.org).

MusicBrainz data and the Wikipedia timeline of a band are saved (MusicBrainz data also by the background music info fetch) and reused for the host's `music info days`, and also later while the sites are too busy to answer.

### ▶️ metal

aliases: `metallum`, `ma`, `metalarchives`

Metal Archives info

`-ma <bandname>` gives a 4-page embed with general info, discography, band members and similar artists.

If the band name is not unique, you get a list of possible bands numbered from 1 to n. Then use `-ma <bandname>; <index>` to get the info of that band. You can also use the country name or its 2-letter code (or `int` for international) if that is a unique combination, e.g. `-ma <bandname>; de`.

Band pages are saved (with the complete line-up and similar artists) and shown from the saved data for the host's `music info days` without asking the site again. They are also shown while the Metal Archives don't answer (then also bands from an imported data dump, without members and similar artists).

### ▶️ rym

aliases: `rateyourmusic`, `sonemic`

RateYourMusic info

- `-rym <artist>`: an artist, optionally followed by `; <country or genre>` to narrow down the search
- `-rym <artist> - <album>`: an album
- `-rym genre: <genre name>`: a genre

Without argument the command searches for the album you are listening to.

RateYourMusic is quick to block network addresses that fetch from their site automatically, so hosts may disable this command instead of setting a higher rate limit.

## ⚙️ Cog 9: Music Exchange

Tools for music exchanges, e.g. secret-santa-style album exchanges or listening parties. The permutation commands take either a number n (then they use the numbers 1 to n) or a list of items separated by semicolons, e.g. `-permute anna; ben; chris; dana`.

### ▶️ countdown

aliases: `cd`

Starts countdown

`-cd <n>` counts down from n (1 to 10), without argument from 5. The bot doesn't count exact seconds, rather about 1.2 seconds per number.

### ▶️ cycle

aliases: `cyclepermute`, `circle`, `circlepermute`, `cyclic`, `cyclicpermute`, `cyclepermutation`, `circlepermutation`, `cyclicpermutation`

Cyclic permute

Gives out a random cyclic permutation: everyone gives to the next one in a single circle. `-cycle <n>` or `-cycle <item>; <item>; ...`

### ▶️ pairs

aliases: `pair`, `pairing`, `pairings`

Pairings

Gives out random pairs. With an odd number of entries, the first entry is paired twice. `-pairs <n>` or `-pairs <item>; <item>; ...`

### ▶️ permute

aliases: `rearrange`, `derange`, `derangement`, `permutate`, `permutation`

Permute without fixpoints

Gives out a random permutation without fixpoints (a derangement), so nobody ends up giving a present to themselves, as needed for secret-santa-type events like album exchanges. Unlike [`-cycle`](#%EF%B8%8F-cycle) it can consist of several smaller circles. `-permute <n>` or `-permute <item>; <item>; ...`

## ⚙️ Cog 10: Shenanigans

Fun commands and custom responses. The entries (quotes, recommendations, sudo responses, custom triggers) are added by mods with [`-shenaniganadd`](#%EF%B8%8F-shenaniganadd) and only apply to the server they were added on; in DMs the main server's entries are used.

### ▶️ inspire

aliases: `inspiration`

quote that may or may not be inspiring

### ▶️ mrec

aliases: `memerec`, `memerecommendation`

possibly great recommendation

`-mrec` gives a random recommendation, `-mrec <filter name>` one of the recommendations with that filter name or alias.

### ▶️ shenaniganadd

aliases: `addshenanigans`, `addshenanigan`, `shenanigansadd`

🔒 Adds DB entry

`-addshenanigan <table> <content>`: the first argument is the table the entry is added to, the following arguments are the content, separated by double-semicolons.

| Table | Arguments |
|---|---|
| `inspire` | quote; optional: author, link |
| `mrec` | link; optional: filter name, filter alias |
| `sudo` | command name, response 1; optional: response 2 |
| `customtext` | trigger text, response text; optional: trigger type |
| `customreact` | trigger text, response reaction(s); optional: trigger type |

**Custom responses** (`customtext`, `customreact`): the bot responds to messages with the trigger text, even without the command prefix (unless you include the prefix in the trigger). The trigger type is the last argument:

- `standard` (default): the message equals the trigger text, case insensitive
- `strict`: the message is EXACTLY the trigger text, including casing
- `include`: the message includes the trigger text, case insensitive

**Formatting:** line breaks in responses are written as `\n`, `emoji:<name>` inserts an emoji of the bot and `@user` mentions the user who triggered the response (also in sudo responses). A prefix in a trigger text can be written as `<prefix>`.

### ▶️ shenaniganedit

aliases: `editshenanigan`, `editshenanigans`, `shenanigansedit`

🔒 Replaces DB entry

`-editshenanigan <table> <id> <content>`: replaces the entry with that ID by the new content, the ID stays the same. The table and content work as in [`-shenaniganadd`](#%EF%B8%8F-shenaniganadd), the IDs are shown by [`-shenaniganshow`](#%EF%B8%8F-shenaniganshow). The old entry is only replaced if the new content is valid. For custom responses the table decides the response type, so `customreact` turns a text response into a reaction response and the other way round.

### ▶️ shenaniganremove

aliases: `removeshenanigans`, `shenanigansremove`, `removeshenanigan`, `deleteshenanigan`, `deleteshenanigans`, `shenanigandelete`, `shenanigansdelete`

🔒 Removes DB entry

`-removeshenanigan <table> <id>` with the table `inspire`, `mrec`, `sudo` or `custom`, e.g. `-removeshenanigan sudo 12`. The IDs are shown by [`-shenaniganshow`](#%EF%B8%8F-shenaniganshow).

### ▶️ shenaniganshow

aliases: `showshenanigan`, `showshenanigans`, `shenanigansshow`

🔒 Shows DB entries

`-shenaniganshow <table>` with the table `inspire`, `mrec`, `sudo` or `custom`.

### ▶️ sudo

aliases: `please`, `pls`

sudo do something

`-sudo <command>` answers with one of the responses added for that command.

## ⚙️ Cog 11: YouTube Download

Downloads of YouTube videos and their audio. They need the yt-dlp module on the bot's host, and the host decides who can use them (`youtube download` in [`-hostsetting`](#%EF%B8%8F-hostsetting)). Both commands are hidden from the command list.

The file is sent to Discord, so it needs to be small enough for Discord's upload limit. Livestreams can't be downloaded. The host can also use links of other sites.

### ▶️ ytdl

aliases: `youtubedownload`

Downloads a YouTube video

`-ytdl <YouTube video URL>`

### ▶️ ytmp3

aliases: `yta`, `yttmp3`, `youtubeaudio`, `youtubetomp3`, `youtube2mp3`, `yt2mp3`

Extracts the audio of a YouTube video

`-ytmp3 <YouTube video URL>`. The audio is converted to mp3 if ffmpeg is installed on the host, otherwise it's sent in its original format (usually m4a).

## ⚙️ Cog 12: Administration of Server

Moderation commands such as banning, kicking and muting. Who can use which command is set via the moderator tiers (see [moderator tiers](documentation.md#moderator-tiers)); members with manage server permission count as tier 1. Users are given by ID or @mention. Commands against members only work if their highest role is below yours. Users and roles can be protected from ban, kick and mute via [`-set protection`](#%EF%B8%8F-set-protection) (with confirmation or blocked completely).

### ▶️ ban

aliases: `userban`

🔒 ban user from server

`-ban <user> <reason>`: the 1st argument is the user ID or @mention, everything after it is the ban reason.

Members of the server can only be banned if their highest role is below yours (users who aren't on the server can be banned by ID). Use [`-set protection`](#%EF%B8%8F-set-protection) to protect certain users or users with certain roles from being banned by accident.

### ▶️ batchban

aliases: `userbatchban`

🔒 Bans multiple users

`-batchban <reason>` (the reason is optional) with a .txt file attached that has 1 user ID per row. Immune and protected users, and members whose highest role isn't below yours, are skipped.

Users banned via batchban do not get a notification, even if the [penalty notifier](#%EF%B8%8F-set-penaltynotifier) is on and they are full members.

### ▶️ booststatus

aliases: `boosts`

🔒 Shows boost status

Shows the number of boosts and the boosters.

### ▶️ kick

aliases: `userkick`

🔒 Kicks user

`-kick <user> <reason>`: the 1st argument is the user ID or @mention, everything after it is the kick reason. Only works for members whose highest role is below yours.

### ▶️ mute

aliases: `usermute`, `silence`, `timeout`

🔒 Mutes user

`-mute <user> <time> <reason>`: the 1st argument is the user ID or @mention, the time and reason are optional. Only works for members whose highest role is below yours.

- `-mute <user>` mutes indefinitely.
- `-mute <user> 2 hours` mutes for the given time. Valid time units are min, hour(s), day(s), week(s) and month(s); they can be combined, e.g. `-mute <user> 1 day 6 hours`.
- `-mute <user> until 1735771908` mutes until a point in time given as UNIX timestamp.

The member's roles are saved and given back with the unmute.

### ▶️ purge

aliases: `delmsg`

🔒 Deletes given number of messages from channel (Limit 100)

`-purge 5` deletes the last 5 messages.

| Argument | |
|---|---|
| `nonbulk` (or `nb`) | messages are deleted one by one, so all of them show up in the botspam channel if message deletion notifications are on. Non-bulk purges have a limit of 1000 instead of 100 |
| user @mentions or IDs | only delete messages of these users; the number is then the number of messages checked, not deleted |

Messages older than 14 days are deleted one by one in both modes, so purging those takes a while.

### ▶️ unban

aliases: `userunban`

🔒 Unbans user

`-unban <user ID>`

### ▶️ unmute

aliases: `unusermute`, `unsilence`

🔒 Unmutes user

`-unmute <user>`

### ▶️ userinfo

aliases: `memberinfo`

🔒 Show info about user

`-userinfo <user>`, the user has to be a member of the server. Without user it shows yourself.

### ▶️ verify

aliases: `verifying`

🔒 Verifies user

`-verify <user>` removes the access wall role, adds the verified role and posts a welcome message in the general channel.

- `-verify <user> nomsg` verifies without a welcome message.
- If the command is a reply to a message of the user, `<user>` can be left out: `-verify` or `-verify nomsg`.
- If the command is a reply to the user's introduction, its text and images are shown in the general channel after the welcome message (so not with `nomsg`, with [welcome messages](#%EF%B8%8F-set-welcome) off or if the user was already verified).
- Muted and inactive users can't be verified, only after the unmute or [`-letmeout`](#%EF%B8%8F-letmeout).

### ▶️ verifyall

aliases: `verifyingall`

🔒 Verifies all members

Handy when newly setting up an access wall, to verify all users who were members before. Members who have the access wall role are skipped, muted and inactive members as well.

### ▶️ yeetaccesswall

aliases: `yeetaw`, `awyeet`, `clearaccesswall`, `clearaw`, `awclear`, `purgeaccesswall`, `purgeaw`, `awpurge`, `winterspurge`, `gatepurge`, `wintersyeet`

🔒 Kick accesswall dwellers

`-yeetaw <days>` kicks all users who have been in the access wall for at least that many days without being verified (default 7). Immune and protected users are not kicked. The bot asks for confirmation before kicking.

## ⚙️ Cog 13: Administration of Settings

Server settings and bot-wide settings. Server settings need the `server_settings` permission (see [moderator tiers](documentation.md#moderator-tiers)), bot-wide settings need a bot master. The quickest start on a new server is [`-setup`](#%EF%B8%8F-setup), which walks through the most important settings step by step. [`-settings`](#%EF%B8%8F-showsettings) shows the current settings.

Channels and roles can be given by #mention/@mention, ID or name; `none` removes them. On/off switches take `on` or `off`, e.g. `-set welcome on`.

### ▶️ botmaster

aliases: `botmasters`

🔒 Show, add or remove bot masters

- `-botmaster` (or `-botmaster list`) shows all bot masters.
- `-botmaster add @user` makes a user a bot master, `-botmaster remove @user` removes them (only the host can add and remove).

Bot masters can change bot-wide settings, switch instances and enable moderation on servers. The host (`host_user_id` in the `.env` file) is always a bot master. Bot masters count for all instances: the other instances take changes over with the next sync or switch.

### ▶️ inactivitycheck

aliases: `checkinactive`, `checkinactives`

🔒 Check for members who haven't been active in x days

Goes through the messages of the past x days and puts all members without messages into the inactivity channel. x is the number of days set via [`-set inactivityfilter days`](#%EF%B8%8F-set-inactivityfilter-days), or give a number (at least 7), e.g. `-inactivitycheck 30`. Moderators, bots, muted members and members who joined within these days are exempt.

Needs the [inactivity filter](#%EF%B8%8F-set-inactivityfilter), the [inactivity role](#%EF%B8%8F-set-inactivityrole) and the [inactivity channel](#%EF%B8%8F-set-inactivitychannel).

### ▶️ moderation

aliases: `moderate`

🔒 Enables/disables moderation on this server

`-moderation on` or `-moderation off`, without argument shows whether this server is moderated. On servers without moderation only the QoL features are available. The main server is always moderated.

### ▶️ set

🔒 tweak settings

`-set` without subcommand lists all subcommands by category:

| Category | Subcommands |
|---|---|
| channels | [`botspamchannel`](#%EF%B8%8F-set-botspamchannel), [`generalchannel`](#%EF%B8%8F-set-generalchannel), [`rolechannel`](#%EF%B8%8F-set-rolechannel), [`accesswallchannel`](#%EF%B8%8F-set-accesswallchannel), [`accesswallrolechannel`](#%EF%B8%8F-set-accesswallrolechannel), [`turingchannel`](#%EF%B8%8F-set-turingchannel), [`inactivitychannel`](#%EF%B8%8F-set-inactivitychannel), [`genretagchannel`](#%EF%B8%8F-set-genretagchannel) |
| special roles | [`accesswallrole`](#%EF%B8%8F-set-accesswallrole), [`botdisplayrole`](#%EF%B8%8F-set-botdisplayrole), [`communityrole`](#%EF%B8%8F-set-communityrole), [`inactivityrole`](#%EF%B8%8F-set-inactivityrole), [`timeoutrole`](#%EF%B8%8F-set-timeoutrole), [`verifiedrole`](#%EF%B8%8F-set-verifiedrole), [`modrole`](#%EF%B8%8F-set-modrole) |
| feature on/off switches | [`accesswall`](#%EF%B8%8F-set-accesswall), [`accesswallroles`](#%EF%B8%8F-set-accesswallroles), [`autorole`](#%EF%B8%8F-set-autorole), [`botroleswitch`](#%EF%B8%8F-set-botroleswitch), [`customresponse`](#%EF%B8%8F-set-customresponse), [`genretagreminder`](#%EF%B8%8F-set-genretagreminder), [`inactivityfilter`](#%EF%B8%8F-set-inactivityfilter), [`memo`](#%EF%B8%8F-set-memo), [`nsfw`](#%EF%B8%8F-set-nsfw), [`pingterest`](#%EF%B8%8F-set-pingterest), [`reactionroles`](#%EF%B8%8F-set-reactionroles), [`reminders`](#%EF%B8%8F-set-reminders), [`suppressbotspam`](#%EF%B8%8F-set-suppressbotspam), [`timeout`](#%EF%B8%8F-set-timeout), [`turingtest`](#%EF%B8%8F-set-turingtest), [`turingaction`](#%EF%B8%8F-set-turingaction), [`turingbanmsg`](#%EF%B8%8F-set-turingbanmsg), [`turingmsg`](#%EF%B8%8F-set-turingmsg), [`welcome`](#%EF%B8%8F-set-welcome) |
| notification on/off switches | [`penaltynotifier`](#%EF%B8%8F-set-penaltynotifier), [`detailederrorreporting`](#%EF%B8%8F-set-detailederrorreporting), [`channelnotification`](#%EF%B8%8F-set-channelnotification), [`threadnotification`](#%EF%B8%8F-set-threadnotification), [`rolenotification`](#%EF%B8%8F-set-rolenotification), [`assignnotification`](#%EF%B8%8F-set-assignnotification), [`vcnotification`](#%EF%B8%8F-set-vcnotification), [`joinleavenotification`](#%EF%B8%8F-set-joinleavenotification), [`editnotification`](#%EF%B8%8F-set-editnotification), [`usernamenotification`](#%EF%B8%8F-set-usernamenotification), [`eventnotification`](#%EF%B8%8F-set-eventnotification), [`invitenotification`](#%EF%B8%8F-set-invitenotification), [`modsmodsmodsnotification`](#%EF%B8%8F-set-modsmodsmodsnotification) |
| text customisation | [`welcometext`](#%EF%B8%8F-set-welcometext), [`accesswalltext`](#%EF%B8%8F-set-accesswalltext), [`turingbantext`](#%EF%B8%8F-set-turingbantext) |
| roles and reaction roles | [`rolecat`](#%EF%B8%8F-set-rolecat), [`rolemoji`](#%EF%B8%8F-set-rolemoji), [`assignability`](#%EF%B8%8F-set-assignability), [`reactrolecat`](#%EF%B8%8F-set-reactrolecat), [`reactroleorder`](#%EF%B8%8F-set-reactroleorder), [`reactrolesorting`](#%EF%B8%8F-set-reactrolesorting), [`reactroletype`](#%EF%B8%8F-set-reactroletype), [`accesswallcat`](#%EF%B8%8F-set-accesswallcat), [`reactroleembed`](#%EF%B8%8F-set-reactroleembed) |
| moderation | [`protection`](#%EF%B8%8F-set-protection) |
| bot-wide settings (bot masters) | [`activity`](#%EF%B8%8F-set-activity), [`emoji`](#%EF%B8%8F-set-emoji), [`permission`](#%EF%B8%8F-set-permission) |

### ▶️ set accesswall

aliases: `wintersgate`

🔒 Enable/disable access wall

`-set accesswall on` or `off`.

With an access wall, newly joining users have to introduce themselves and be verified by a moderator (with [`-verify`](#%EF%B8%8F-verify)) before they can see and access the rest of the server. You need:

- a separate channel where new users land instead: [`-set accesswallchannel`](#%EF%B8%8F-set-accesswallchannel)
- a role for the newly joined members: [`-set accesswallrole`](#%EF%B8%8F-set-accesswallrole)
- a role for all verified members: [`-set verifiedrole`](#%EF%B8%8F-set-verifiedrole)

Also change the channel permissions: all channels except e.g. #rules, #roles, #announcements (which should be visible to all) need to be ONLY accessible to members with the verified role, and members with the access wall role need access to the access wall channel.

If you're newly setting up the access wall, use [`-verifyall`](#%EF%B8%8F-verifyall) to verify all members that have already joined. See also the [turing test](#%EF%B8%8F-set-turingtest) against bot accounts.

### ▶️ set accesswallcat

aliases: `accesswallcategory`, `wallcat`, `wallcategory`

🔒 Mark reaction role category for the access wall

`-set accesswallcat <category> on` or `off`. Roles of marked categories are also in the access wall role channel, where members behind the access wall can give them to themselves (see [`-set accesswallroles`](#%EF%B8%8F-set-accesswallroles)). Roles that would let members behind the access wall see any more channels are left out there.

### ▶️ set accesswallchannel

aliases: `wintersgatechannel`

🔒 Set the access wall channel

`-set accesswallchannel <#channel>`. With the [access wall](#%EF%B8%8F-set-accesswall) on, this channel is where new users are placed to introduce themselves before they are verified and get access to the (rest of the) server.

### ▶️ set accesswallrole

aliases: `accesswall_role`

🔒 Set the access wall role.

`-set accesswallrole <role>`, the role of new members behind the [access wall](#%EF%B8%8F-set-accesswall).

### ▶️ set accesswallrolechannel

aliases: `accesswallroleschannel`, `wallrolechannel`

🔒 Set the access wall roles channel

`-set accesswallrolechannel <#channel>`. With [`-set accesswallroles on`](#%EF%B8%8F-set-accesswallroles), this second role channel is where members behind the access wall can give themselves the roles of the categories marked via [`-set accesswallcat`](#%EF%B8%8F-set-accesswallcat). Only members behind the access wall should see this channel (like a second rules channel); the regular role channel stays for verified members.

### ▶️ set accesswallroles

aliases: `accesswallreactionroles`, `wallroles`

🔒 Enable/disable reaction roles behind the access wall

`-set accesswallroles on` or `off`.

Members behind the access wall can't give themselves roles, because roles can give access to channels. With this on, they can give themselves the roles of the categories marked via [`-set accesswallcat`](#%EF%B8%8F-set-accesswallcat) in the [access wall role channel](#%EF%B8%8F-set-accesswallrolechannel), via reactions only. Roles that would let them see any more channels are never handed out there. These roles also don't count for the role check of the access wall.

Needs the access wall and reaction roles to be on. Use [`-rcupdate`](#%EF%B8%8F-rcupdate) to send the embeds.

### ▶️ set accesswalltext

aliases: `accesswallmsg`

🔒 Set the initial message text in the access wall when new users join

`-set accesswalltext <text>`, without text it is set back to the default. Write `@user` to mention the new member and `emoji:<name>` for bot emoji.

### ▶️ set activity

aliases: `status`

🔒 Set the bot status displayed in the sidebar

`-set activity <type> <text>`, e.g. `-set activity l the new album`. The type is one of

- `c`: competing in
- `l`: listening to
- `p`: playing
- `s`: streaming
- `w`: watching
- `n`: no status

### ▶️ set assignability

aliases: `roleassignability`

🔒 Set assignability of roles

`-set assignability <role> true/false` or `-set assignability <category> true/false`. Assignable roles can be given to oneself with [`-role`](#%EF%B8%8F-role).

Roles with more permissions than the reference role (the verified role with access wall, the community role otherwise, else @everyone) and special roles (timeout role, verified role etc.) cannot be made assignable.

Subcommands: [`allon`](#%EF%B8%8F-set-assignability-allon), [`alloff`](#%EF%B8%8F-set-assignability-alloff), [`allbelow`](#%EF%B8%8F-set-assignability-allbelow).

### ▶️ set assignability allbelow

aliases: `under`, `below`

🔒 Set role assignability below certain role

`-set assignability allbelow <role> true/false` sets the assignability of that role and all roles below it in the role hierarchy.

### ▶️ set assignability alloff

aliases: `allfalse`

🔒 Sets all roles to NOT assignable

### ▶️ set assignability allon

aliases: `alltrue`, `all`

🔒 Sets all roles (with no extra perms) to assignable

Extra perms are those that go beyond the permissions of the reference role (and @everyone): the verified role with the access wall on, otherwise the community role (if set). Special roles such as the bot display role, timeout role, verified role, community role or inactivity role are exempt.

### ▶️ set assignnotification

aliases: `assignotification`

🔒 Enable/disable notifications for assigned/unassigned roles

### ▶️ set autorole

aliases: `automaticrole`, `communityrolefeature`

🔒 Enable/disable auto role assignment on join

`-set autorole on` or `off`. Without an access wall it can still make sense to give all new members a member or community role automatically. Set the role via [`-set communityrole`](#%EF%B8%8F-set-communityrole).

### ▶️ set botdisplayrole

aliases: `botdisplay_role`

🔒 Set the bot display role.

`-set botdisplayrole <role>`, the role for [`-set botroleswitch`](#%EF%B8%8F-set-botroleswitch).

### ▶️ set botroleswitch

aliases: `displayroleswitch`

🔒 Enable/disable switching display role

`-set botroleswitch on` or `off`. Only needed if the bot runs on multiple instances for redundancy: the bot then gives the [bot display role](#%EF%B8%8F-set-botdisplayrole) to the active instance and removes it from the inactive ones, so only the active instance is displayed in the sidebar.

### ▶️ set botspamchannel

aliases: `notification`, `notifications`, `notificationchannel`, `botspam`

🔒 Set the botspam/notifications channel

`-set botspam <#channel>`. This channel is used for all kinds of notifications from this bot.

### ▶️ set channelnotification

aliases: `channelsnotification`

🔒 Enable/disable notifications for created/deleted channels

### ▶️ set communityrole

aliases: `community_role`

🔒 Set the community role.

`-set communityrole <role>`, the role given automatically with [`-set autorole`](#%EF%B8%8F-set-autorole).

### ▶️ set customresponse

aliases: `customresponses`, `customcommand`, `customcommands`

🔒 Enable/disable custom responses

`-set customresponse on` or `off`. With this on, the bot matches all messages with the text triggers that mods set via [`-shenaniganadd`](#%EF%B8%8F-shenaniganadd) and answers with the set response (text and/or reaction).

### ▶️ set detailederrorreporting

aliases: `detailederrornotification`

🔒 Enable/disable detailed error reports in the botspam channel

### ▶️ set editnotification

aliases: `msgeditnotification`, `messageeditnotification`

🔒 Enable/disable notifications for edited and deleted messages

### ▶️ set emoji

aliases: `emojis`

🔒 Set emojis the bot uses in its messages

`-set emoji <name> <emoji>` with the emoji's short name as shown in `-settings emoji`.

### ▶️ set eventnotification

aliases: `scheduledeventnotification`, `eventsnotification`

🔒 Enable/disable notifications for scheduled events

### ▶️ set generalchannel

aliases: `general`

🔒 Set the general channel

`-set general <#channel>`. This channel is where welcome messages appear.

### ▶️ set genretagchannel

aliases: `genretagchannels`

🔒 Set the channels where the genre tag reminder is active

`-set genretagchannel add <#channels>`, `-set genretagchannel remove <#channels>` or `-set genretagchannel show`. Turn the reminder on with [`-set genretagreminder`](#%EF%B8%8F-set-genretagreminder).

### ▶️ set genretagreminder

aliases: `genrereminder`, `tagreminder`

🔒 Enable/disable genre tag reminder

`-set genretagreminder on` or `off`. Set the channels where it's active with [`-set genretagchannel`](#%EF%B8%8F-set-genretagchannel).

### ▶️ set imagereport

aliases: `imagerequestreport`

🔒 Set the time of the daily report of open image requests

`-set imagereport <hour>:<minute>` (24h), optionally followed by a time zone (default: UTC), e.g. `-set imagereport 18:00 Europe/Berlin`, or `on`/`off` (default: on, 12:00 UTC). Only on the main server. The bot then tells how many artist and album images are waiting in [`-imagequeue`](#%EF%B8%8F-imagequeue), in the channel of [`-set botspamchannel`](#%EF%B8%8F-set-botspamchannel) (else the bot channel) and only if there are any. If the bot was offline at that time, the report comes later that day.

### ▶️ set inactivitychannel

aliases: `slumberchannel`, `prunechannel`

🔒 Set the inactivity channel

`-set inactivitychannel <#channel>`. With the [inactivity filter](#%EF%B8%8F-set-inactivityfilter) on, users that have been inactive for X days (default: 180) are placed into this channel.

### ▶️ set inactivityfilter

aliases: `userfilter`, `userinactivityfilter`

🔒 Enable/disable inactivity filter

`-set inactivityfilter on` or `off`. With this on, users that haven't been active within the past X days are put into the [inactivity channel](#%EF%B8%8F-set-inactivitychannel) (with the [inactivity role](#%EF%B8%8F-set-inactivityrole)); they get out again with [`-letmeout`](#%EF%B8%8F-letmeout). Turning it on resets the activity tracking of this server.

Set X with [`-set inactivityfilter days <number>`](#%EF%B8%8F-set-inactivityfilter-days).

### ▶️ set inactivityfilter days

aliases: `day`, `time`, `triggertime`

🔒 Set after how many days members count as inactive

`-set inactivityfilter days <number>`, at least 7

### ▶️ set inactivityrole

aliases: `inactivity_role`

🔒 Set the inactivity role.

`-set inactivityrole <role>`, the role of members put into the inactivity channel by the [inactivity filter](#%EF%B8%8F-set-inactivityfilter).

Server statistics like [`-wk`](#%EF%B8%8F-wk) leave out inactive members: those whose only role is the inactivity role (booster and bot roles don't matter). Members who have other roles too, e.g. mods with every role, count as active.

### ▶️ set invitenotification

aliases: `invitationnotification`, `invitecreatenotification`

🔒 Enable/disable notifications for created invites

### ▶️ set joinleavenotification

aliases: `serverjoinleavenotification`

🔒 Enable/disable notifications for users joining/leaving the server

### ▶️ set memo

aliases: `backlog`, `memos`, `backlogs`

🔒 Enable/disable memo/backlog commands

`-set memo on` or `off`, see [cog 2](#%EF%B8%8F-cog-2-memo).

### ▶️ set modrole

aliases: `moderatorrole`, `tierrole`, `modtier`

🔒 Set the role of a moderator tier.

`-set modrole <tier> <role>` with tier `1` to `4` (1 being the highest), `none` as role removes it. What each tier is allowed to do is shown in `-settings permissions` and changed by bot masters with [`-set permission`](#%EF%B8%8F-set-permission). Members with manage server permission always count as tier 1.

### ▶️ set modsmodsmodsnotification

aliases: `modsmodsmods`

🔒 Enable/disable notifications for when users write 'mods mods mods'

### ▶️ set nsfw

aliases: `nsfwpictures`, `nsfwimages`, `nsfwcovers`

🔒 Set how album covers marked as NSFW are shown

`-set nsfw enable`, `blur` (default) or `disable`, without argument shows the current setting. In DMs and on servers without moderation it's always `blur`. Covers are marked with [`-setnsfw`](#%EF%B8%8F-setnsfw).

| Setting | Image charts and [`-cover`](#%EF%B8%8F-cover) | Thumbnails (e.g. now playing, who knows) |
|---|---|---|
| `enable` | shown normally | shown normally |
| `blur` | behind a spoiler | placeholder picture (thumbnails can't be blurred) |
| `disable` | placeholder picture | placeholder picture |

### ▶️ set penaltynotifier

aliases: `penaltynotification`, `usermutebankicknotification`

🔒 Enable/disable DM notifications to users who get banned/kicked/muted

`-set penaltynotifier on` or `off`. Only full members (with verified/community role, depending on settings) get notified.

### ▶️ set permission

aliases: `permissions`, `perm`, `perms`

🔒 Set what moderator tiers are allowed to do

`-set permission <permission> <who> on/off` with who being `user`, `t1` to `t4` or `mods` (all tiers), e.g. `-set permission ban t3 on`. See `-settings permissions` for all permissions. They apply to all servers.

### ▶️ set pingterest

aliases: `pingterests`, `pingableinterests`

🔒 Enable/disable pingable interests

`-set pingterest on` or `off`, see [cog 3](#%EF%B8%8F-cog-3-pingable-interests).

### ▶️ set protection

aliases: `protecc`, `protect`

🔒 Protect a role or user from ban/kick/mute

`-set protection <@role/user> <soft/hard/none> <ban/kick/mute>`, e.g. `-set protection @Staff soft ban`.

- `soft`: a ban/kick/mute of this user or role needs confirmation
- `hard` (default): a ban/kick/mute command is blocked for this user or role
- `none`: no protection
- `ban`, `kick` and/or `mute` narrow the protection to these commands (default: all three)

The role or user has to be mentioned. With only an ID, the bot first searches for a role with this ID, then for a user.

### ▶️ set reactionroles

aliases: `reactionrole`

🔒 Enable/disable reaction roles

`-set reactionroles on` or `off`. Members can then give themselves roles by reacting in the [roles channel](#%EF%B8%8F-set-rolechannel). Which roles are shown is set with [`-set reactrolecat`](#%EF%B8%8F-set-reactrolecat) and [`-set rolemoji`](#%EF%B8%8F-set-rolemoji), the embeds are sent with [`-rcupdate`](#%EF%B8%8F-rcupdate).

### ▶️ set reactrolecat

aliases: `reactionrolecategories`, `reactrolecategory`

🔒 Include/exclude role categories for reaction role feature

`-set reactrolecat <category> <action>` (write spaces in the category name as underscores):

| Action | |
|---|---|
| `on` / `off` | enable/disable the role reacts of this category (and add it to the database if it wasn't there before); use [`-rcupdate`](#%EF%B8%8F-rcupdate) to refresh the embeds in the roles channel |
| `rename <new name>` | rename the role category |
| `remove` | remove the role category from the database; its roles move to the default `none` category |

`on` also makes these roles assignable via [`-role`](#%EF%B8%8F-role) for users (except roles with extra permissions). Setting a category `off` does not revert that, use [`-set assignability`](#%EF%B8%8F-set-assignability) for that.

### ▶️ set reactroleembed

aliases: `reactionroleembed`

🔒 Set customised embed for reaction role category

By default every embed has a simple title, text, footer and black embed colour. Customise them via

`-set reactroleembed <category> ;; <title> ;; <text> ;; <footer> ;; <HEX colour>`

- Only the category is required, but empty arguments still need their double-semicolons, e.g. to only change the footer: `-set reactroleembed <category> ;; ;; ;; <footer> ;;`
- `remove` sets an entry back to the default, e.g. `-set reactroleembed <category> ;; ;; remove ;; ;; remove` removes the text and colour.

### ▶️ set reactroleorder

aliases: `reactionroleorder`, `reactionrolerank`, `reactrolerank`, `reactcatorder`, `reactcatrank`

🔒 Set the order of reaction role categories

`-set reactroleorder <category> <position>` (1 being the first; write spaces as underscores).

### ▶️ set reactrolesorting

aliases: `reactionrolesorting`, `reactrolesort`, `reactionrolesort`, `reactcatsort`, `reactcatsorting`

🔒 Set sorting of roles within reaction role categories

`-set reactrolesorting rank` orders the roles by role hierarchy (the order in the server's role settings), `-set reactrolesorting alphabetical` by name.

### ▶️ set reactroletype

aliases: `reactionroletype`, `reactrolebutton`, `reactbuttontype`

🔒 Set button type of roles within category

`-set reactroletype <category> f` (free): members can pick as many roles of the category as they want. `-set reactroletype <category> r` (radiobutton): at most 1 role of the category, e.g. for name colour roles.

### ▶️ set reminders

aliases: `reminder`, `reminderfunctionality`

🔒 Enable/disable reminders for non-mods

`-set reminders on` or `off`. If off, only users with manage server permission can create new reminders.

### ▶️ set rolecat

aliases: `rolecategory`

🔒 Set category for roles

`-set rolecat <role> <category>` with role ID, @mention or name (names aren't necessarily unique). Categories can't have spaces, use underscores instead.

- Several roles at once need @mentions: `-set rolecat <@role1> <@role2> <@role3> <category>`
- All roles between two roles (incl. the two) in the role hierarchy: [`-set rolecat between`](#%EF%B8%8F-set-rolecat-between)

### ▶️ set rolecat between

aliases: `amidst`

🔒 Set category for roles between 2 roles

`-set rolecat between <@role1> <@role2> <category>` puts all roles between the two (incl. the two) in the role hierarchy into the category.

### ▶️ set rolechannel

aliases: `roleschannel`

🔒 Set the roles channel

`-set rolechannel <#channel>`. This channel is where users can assign/unassign roles to themselves by reacting (see [`-set reactionroles`](#%EF%B8%8F-set-reactionroles)).

### ▶️ set rolemoji

aliases: `roleemoji`

🔒 Set emoji of roles (for reacts)

`-set rolemoji <role> <emoji>` sets the emoji for assigning/unassigning a role with a react in the roles channel (`none` removes it). Several pairs are separated by semicolons: `-set rolemoji <@role1> <emoji1>; <@role2> <emoji2>`.

- Update the roles channel embeds with [`-rcupdate`](#%EF%B8%8F-rcupdate) afterwards, otherwise the old emoji stays in the embed and doesn't work anymore.
- Only relevant for roles shown in the roles channel.
- An emoji can't be used for several roles. [`-checkrolemoji`](#%EF%B8%8F-checkrolemoji) checks this.

### ▶️ set rolenotification

aliases: `rolesnotification`

🔒 Enable/disable notifications for created/deleted roles

### ▶️ set suppressbotspam

aliases: `botspamsuppress`

🔒 Enable/disable suppression of edit/delete notifications in the botspam channel

### ▶️ set threadnotification

aliases: `threadsnotification`

🔒 Enable/disable notifications for created/deleted threads

### ▶️ set timeout

aliases: `muting`

🔒 Enable/disable timeout system

`-set timeout on` or `off`. Muting users (and [`-selfmute`](#%EF%B8%8F-selfmute)) gives them the [timeout role](#%EF%B8%8F-set-timeoutrole) instead of all their other roles.

### ▶️ set timeoutrole

aliases: `timeout_role`

🔒 Set the timeout role.

`-set timeoutrole <role>`, the role of muted members with the [timeout system](#%EF%B8%8F-set-timeout).

### ▶️ set turingaction

aliases: `turingban`, `turingkick`, `turingpenalty`

🔒 Set whether the turing test kicks or bans

`-set turingaction kick` (default) or `ban`. Kicked users can rejoin and try again, banned users can't.

### ▶️ set turingbanmsg

aliases: `turingbanmessage`

🔒 Enable/disable the DM to users kicked/banned by the turing test

`-set turingbanmsg on` or `off`. Set the text via [`-set turingbantext`](#%EF%B8%8F-set-turingbantext).

### ▶️ set turingbantext

aliases: `turingbanmsgtext`, `turingbanmessagetext`

🔒 Set the DM text for those failing the turing test (kicked or banned).

`-set turingbantext <text>`, without text the message is disabled.

### ▶️ set turingchannel

aliases: `turingtestchannel`

🔒 Set the turing test channel

`-set turingchannel <#channel>`. With the access wall and the [turing test](#%EF%B8%8F-set-turingtest) on, the turing test is done in this channel (the #rules channel is recommended).

### ▶️ set turingmsg

aliases: `turingcalibration`, `turingmessage`

🔒 Recalibrate turing test

`-set turingmsg` makes the last message in the [turing test channel](#%EF%B8%8F-set-turingchannel) the message of the [turing test](#%EF%B8%8F-set-turingtest). Give a message ID or link to pick another message.

### ▶️ set turingtest

aliases: `turing`

🔒 Enable/disable turing test

`-set turingtest on` or `off`, only available with the [access wall](#%EF%B8%8F-set-accesswall) on.

Many (malicious) bot accounts join servers and try to look human by reacting to the last few messages in the channels they can see (such as #roles and #rules). Most of them just pick the first reaction on these messages. So write into your #rules that users shall not react with the first reaction of this message until they are verified, because they'd be removed automatically.

The bot then kicks (or bans, see [`-set turingaction`](#%EF%B8%8F-set-turingaction)) anyone with the access wall role but no verified role who reacts to the message set via [`-set turingmsg`](#%EF%B8%8F-set-turingmsg) (the last message in the #rules channel is recommended). Set the channel with [`-set turingchannel`](#%EF%B8%8F-set-turingchannel).

### ▶️ set usernamenotification

aliases: `namechangenotification`

🔒 Enable/disable notifications for users changing their server name

### ▶️ set vcnotification

aliases: `voicechatnotification`

🔒 Enable/disable notifications for users joining/leaving voice chats

### ▶️ set verifiedrole

aliases: `verified_role`

🔒 Set the verified role.

`-set verifiedrole <role>`, the role of verified members with the [access wall](#%EF%B8%8F-set-accesswall).

### ▶️ set welcome

aliases: `welcoming`

🔒 Enable/disable welcome messages

`-set welcome on` or `off`. Welcome messages are sent to the [general channel](#%EF%B8%8F-set-generalchannel) on join, or with an access wall on verification. Change the text with [`-set welcometext`](#%EF%B8%8F-set-welcometext).

### ▶️ set welcometext

aliases: `welcomemsgtext`, `welcomemessagetext`

🔒 Set the welcome message text

`-set welcometext <text>`, without text it is set back to the default. With the access wall on and off, a different text is saved. Write `@user` to mention the new member and `emoji:<name>` for bot emoji.

### ▶️ setup

aliases: `botsetup`

🔒 Set up moderation features of this server

Step by step setup of the most important features: botspam channel, welcome message, access wall, turing test, automatic role, timeout system and reaction roles (also behind the access wall). Can also be used again later to change these settings. Answer `skip` to skip a step or `cancel` to end the setup at any point.

### ▶️ showsettings

aliases: `settings`

🔒 Shows bot settings

`-settings <part>`, without argument shows the general settings.

| Part | |
|---|---|
| `channels` | special channels |
| `emoji` | the emoji the bot uses |
| `features` | enabled/disabled functionality |
| `keys` | whether certain keys are provided |
| `mods` | moderators (tier roles and members with manage server permission) |
| `notifications` | enabled/disabled notifications |
| `permissions` | the permissions of the moderator tiers |
| `roles` | special roles |

## ⚙️ Cog 14: Administration of Bot Instance

Backups and the management of several bot instances. The bot can run on several bot accounts at once for redundancy: one instance is active and answers commands, the others wait (see [multiple instances](documentation.md#multiple-instances) and [backups and broken databases](documentation.md#backups-and-broken-databases)). With only one instance, mostly the backup commands matter.

These commands need a bot master on the main server, except [`-hostsetting`](#%EF%B8%8F-hostsetting), which is only for the host of an instance (see [host and bot masters](documentation.md#host-and-bot-masters)).

The database backups (`.zip` files in the bot channel) contain all `.db` files except `0host.db` and the scrobble data. The scrobble data is backed up separately to Dropbox ([`-savecloud`](#%EF%B8%8F-savecloud), [`-loadcloud`](#%EF%B8%8F-loadcloud)), which needs the dropbox module and the Dropbox keys in the `.env` file.

### ▶️ hostsetting

aliases: `hostcom`, `hostcommand`, `hostset`

🔒💻 Settings only for the host of a bot instance

`-hostsetting <instance> <setting> <value>`. Host settings are instance specific: put the instance number first, `0` changes all instances you host; without number the active instance is changed (in DMs: the instance you DM). E.g. `-hostsetting 2 reboot time 4:30 Europe/Berlin` or `-hostsetting 0 cloud backup on`.

| Setting | Value |
|---|---|
| `reboot time` | `<hour>:<minute>` (24h, no spaces) or `none`, optionally followed by a time zone (default: UTC) |
| `daily update` | `<hour>:<minute>` (UTC) |
| `rym scraping` | `on` or `off`, see [`-rym`](#%EF%B8%8F-rym) |
| `rym match` | (without value) matches the scrobbled albums to the RateYourMusic database `rym.db` and takes over its genres, descriptors, ratings etc. (also done daily), see [host and bot masters](documentation.md#host-and-bot-masters) |
| `rym min votes` | number of RateYourMusic ratings an album needs to be recommended by [`-rec`](#%EF%B8%8F-rec) (default: 25) |
| `rym rating sd` | assumed standard deviation of an album's single ratings, from 0.3 to 2.0 (default: 0.8): the higher, the more [`-rec`](#%EF%B8%8F-rec) distrusts albums with few ratings |
| `known image hosts` | `on` or `off`: whether mods can set images only from the sites users can request images from, see [`-requestimage`](#%EF%B8%8F-requestimage). Links to other sites show their owners the IP address of the bot. Applies to [`-setimage`](#%EF%B8%8F-setimage) and [`-imageimport`](#%EF%B8%8F-imageimport), images that are already set stay (default: off) |
| `metallum scraping` | `on` or `off`, see [`-ma`](#%EF%B8%8F-metal) |
| `metallum data` | `on` or `off`: the saved Metal Archives genre tags in the genre features and now playing, and the band photos as artist images, no requests (default: on) |
| `metallum import` | the path of a Metal Archives CSV dump on the bot's machine (its zip file or the folder with `metal_bands.csv` and `all_bands_discography.csv`): imports the bands and releases, then matches the scrobbled artists (by their MusicBrainz link, else by name if they already have a metal tag; several bands of that name: by country; else by their artist aliases) |
| `metallum match` | only matches the scrobbled artists again (also done daily) |
| `scrobbling` | `on` or `off` |
| `scrobble auto update` | `on` or `off`: hourly update of the scrobbles of all users, needs `scrobbling` on |
| `cloud backup` | `on` or `off`: upload of the scrobble data to Dropbox on restart and with [`-makebackup`](#%EF%B8%8F-makebackup), download when this instance becomes active via [`-switch`](#%EF%B8%8F-switch); needs the dropbox module and keys (default: off) |
| `genre caches` | `on` or `off`: faster genre and plays commands (e.g. [`-gp`](#%EF%B8%8F-gp), [`-sgp`](#%EF%B8%8F-sgp)). Keeps a table of plays per user, artist and month in the scrobble database, up to date with every scrobble change (which makes scrobble imports a bit slower), and an index of the genre tags in memory, updated with new tags; built a minute after start (default: off) |
| `week start` | a weekday, optionally followed by a time zone, e.g. `friday Europe/Berlin`: weeks of [`-noodles`](#%EF%B8%8F-noodles) then run from Friday 00:00 to Thursday 23:59:59 Berlin time, like the music charts, and the weekly bars of the plays graphs like [`-ap`](#%EF%B8%8F-ap) start on Friday (in UTC like their days and months; default: `monday UTC`) |
| `youtube download` | `off`, `on`, `dm_only`, `server_only` (main server), `mod_only` or `mod_or_dm`, see [cog 11](#%EF%B8%8F-cog-11-youtube-download) |
| `music info auto fetch` | `on` or `off`: looks up tags, genres, areas, dates, images and covers of the scrobbled artists and albums in the background, for each service the never looked up ones first, then the least recently looked up (default: off) |
| `music info minutes` | minutes between two lookup runs (default: 5) |
| `music info batch` | `lastfm`, `musicbrainz` or `spotify` and the number of artists and albums that service looks up per run (defaults: 100, 30, 50, divided by how many of each are due); without a service for all three |
| `music info days` | days after which an artist or album is looked up again, also if nothing was found (default: 180, also for the lookups of commands like who knows) |
| `music cover days` | days a found album cover is used before it is looked up again (default: 365, album covers rarely change; a missing cover is looked up again after `music info days`) |

Only `reboot time`, `rym scraping`, `metallum scraping` and `scrobbling` also have an entry in the `.env` file (`reboot`, `import_rym`, `import_metallum` and `import_scrobbles`), which overwrites the setting on start.

### ▶️ loadbackup

aliases: `loaddatabases`

🔒 Upload DBs and synchronise

Attach a .zip file with .db files (e.g. a backup from the bot channel): the bot replaces its databases with them. The current databases are backed up first.

- To only replace *some* files, upload a .zip with only those .db files; the other files stay.
- Server specific databases need to be in a folder named after the server ID (as in the backups).
- `0host.db` and the scrobble data are never replaced; for the scrobble data use [`-loadcloud`](#%EF%B8%8F-loadcloud).

### ▶️ loadcloud

aliases: `cloudload`

🔒 Retrieves the newest scrobble data from cloud

Replaces the local scrobble data with the cloud backup (shared by all instances), if it is newer than the local data. `-loadcloud force` loads the cloud backup even if the local data is newer. Scrobble updates are blocked while loading.

### ▶️ makebackup

aliases: `backup`, `makebackups`, `savebackup`, `savebackups`, `backups`

🔒 Backup of all databases

Makes a .zip of all .db files (except `0host.db` and the scrobble data) and posts it in the bot channel. On the active instance the scrobble data is also uploaded to the cloud, if the host setting `cloud backup` is on (see [`-hostsetting`](#%EF%B8%8F-hostsetting)).

### ▶️ savecloud

aliases: `cloudsave`

🔒 Uploads the scrobble data to cloud

Uploads the scrobble data of the active instance to Dropbox, also if the host setting `cloud backup` is off. All instances share one cloud backup, so nothing is uploaded if the cloud backup is newer than this instance's data; `-savecloud force` overwrites it anyway.

### ▶️ status

aliases: `instancestatus`

🔒 Shows bot instance's status

Shows for each instance whether it is active or inactive, and its version.

### ▶️ switch

aliases: `instance`, `instances`

🔒 Switches bot instance

`-switch <1/2/3/off>` sets the chosen instance active and the others inactive. Add `nosync` to skip the synchronisation with the last active instance's databases.

### ▶️ sync

aliases: `synchronise`, `synchronize`

🔒 Sync databases between instances

The active instance posts a current backup in the bot channel, and the inactive instances replace their databases with it (with the newest backup of the last active instance, if no active instance is online). The current databases of the inactive instances are backed up first. The scrobble data is not included, use [`-loadcloud`](#%EF%B8%8F-loadcloud) for that.

### ▶️ troubleshoot

aliases: `trouble`, `troubles`

🔒 Looks for problems and solutions with the database files

Checks all database files (incl. server specific ones) and tries to replace broken ones with the newest backups in the bot channel. `0host.db` and the scrobble data are not in these backups; for the scrobble data use [`-loadcloud`](#%EF%B8%8F-loadcloud).

## ⚙️ Cog 15: Help

Help and info about the bot and the server.

### ▶️ help

aliases: `halp`

shows command info

| Usage | |
|---|---|
| `-help` | all categories (cogs) with their number and commands |
| `-help <number>` | the commands of a category with a short description each, e.g. `-help 6`; also `-help cog 6`, `-help cog6` or `-help cog <name>` |
| `-help <command>` | the help of a command, with its aliases, subcommands and a link to its section here |
| `-help <command> <subcommand>` | the help of a subcommand, e.g. `-help remind recurring` |

The category numbers are the same as in this reference and the same for everyone. Users only see the commands they can use, so a category without such commands is left out of their list.

Mods can put `simple` (or `user`, `member`) in front to hide the mod commands (🔒), or `mod` to only show the mod commands, e.g. `-help mod` or `-help mod 12`.

### ▶️ help cog

aliases: `cat`, `category`

Shows commands of a cog

`-help cog <number or name>`, the same as `-help <number>`.

### ▶️ info

aliases: `serverinfo`

shows server information

Number of users (active/inactive with the inactivity filter on), owner, server ID and creation date.

### ▶️ test

check availability

The bot replies if it is online and active.

### ▶️ version

aliases: `v`

shows version of the bot

import asyncio
import datetime
import discord
import re
import sqlite3

from cogs.music.core.utl_genre_data    import GenreDataUtils      as utl_gd
from cogs.music.core.utl_music         import MusicUtils          as utl_m
from cogs.music.external.utl_recommend import RecommendUtils      as utl_rec, MIN_COVERAGE, NEW, OTHER_TYPE
from cogs.music.external.utl_rym       import RymUtils            as utl_rym
from cogs.utils.utl_discord            import DiscordUtils        as utl_d
from cogs.utils.utl_pages              import PageUtils           as utl_p
from cogs.utils.utl_simple             import SimpleUtils         as utl_s
from cogs.utils.utl_trans              import TransformationUtils as utl_t

# ALBUM RECOMMENDATIONS (rec command) from the RateYourMusic database rym.db (data and scores: utl_recommend)

ALBUMS_PER_PAGE = 5
NAME_LENGTH     = 100 # of artist and album each
LINK_LENGTH     = 300 # longer links are left out (5 albums need to fit into the 4,096 characters of a page)
GENRES_SHOWN    = 3
ARTIST_LIMIT    = 3   # albums per artist in the modes (not when sorted by a single value)
MODES           = ["obvious", "niche", "curveball"]
SORTS           = {"match": "match", "help": "help", "score": "help", "rating": "rating", "votes": "votes", "ratings": "votes", "year": "year"}
TYPE_WORDS      = {"ep": {1}, "eps": {1}, "all": {0, 1, OTHER_TYPE}}
OPTION          = re.compile(r"(-?)([a-z]+\d?):(.*)", re.IGNORECASE | re.DOTALL)
OPTION_NAMES    = {"g": "genres", "genre": "genres", "g1": "genres_1", "g2": "genres_2", "d": "descriptors", "descriptor": "descriptors", "-g": "not_genres", "-genre": "not_genres",
                   "-d": "not_descriptors", "-descriptor": "not_descriptors", "sort": "sort", "min": "min", "max": "max", "year": "years", "years": "years"}
DECADE          = re.compile(r"(\d{2}|\d{3}0)s", re.IGNORECASE)
YEARS           = re.compile(r"([0-9]{4})(?:\s*[-–]\s*([0-9]{4}))?") # 1994, 1990-1999
OPTIONS_TEXT    = "Modes: `obvious`, `niche`, `curveball`. Options: `g:<genre>`, `-g:<genre>`, `g1:<primary genre>`, `g2:<secondary genre>`, `d:<descriptor>`, `-d:<descriptor>`, `min:<votes>`, `max:<votes>`, `1994`, `1990-1999`, `90s`, `new`, `ep`, `all`, `sort:<match/help/rating/votes/year>`."



class RecommendFunctions():

    #########################################################################################################
    ##                                            arguments                                                ##
    #########################################################################################################


    def decade(word: str):
        """(first, last year) of '90s', '1990s' or '20s' (2020s), None for other words"""
        found = DECADE.fullmatch(word)
        if not found or not found.group(1).endswith("0"):
            return None
        start = int(found.group(1))
        if start < 100:
            start += 2000 if start <= 20 else 1900
        return start, start + 9



    def is_keyword(word: str) -> bool:
        return word.lower() in MODES + ["new"] or word.lower() in TYPE_WORDS or RecommendFunctions.decade(word) is not None or YEARS.fullmatch(word) is not None



    def split_options(words: list[str]) -> list[tuple]:
        """[(option name or keyword, value)]: a value runs until the next option or keyword ('g:black metal 90s'), its first word can be anything ('g:new wave')"""
        result = []
        for word in re.sub(r"(?<=\b[0-9]{4})\s*[-–]\s*(?=[0-9]{4}\b)", "-", " ".join(words)).split(): # ('1990 - 1999' as one word)
            found = OPTION.fullmatch(word)
            if found:
                name = (found.group(1) + found.group(2)).lower()
                if name not in OPTION_NAMES:
                    raise ValueError(f"Unknown option `{utl_s.shorten(name, 30)}:`. {OPTIONS_TEXT}")
                result.append((OPTION_NAMES[name], found.group(3).strip()))
            elif result and result[-1][1] is not None and (result[-1][1] == "" or not RecommendFunctions.is_keyword(word)):
                result[-1] = (result[-1][0], f"{result[-1][1]} {word}".strip())
            elif RecommendFunctions.is_keyword(word):
                result.append((word.lower(), None))
            else:
                raise ValueError(f"Unknown option `{utl_s.shorten(word, 30)}`. {OPTIONS_TEXT}")
        return result



    def number(name: str, value: str) -> int:
        if not re.fullmatch(r"[0-9]+|[0-9]{1,3}([.,][0-9]{3})+", value): # (1000, 1,000 or 1.000)
            raise ValueError(f"`{name}:` needs a number of ratings, e.g. `{name}:1000`.")
        return int(re.sub("[.,]", "", value))



    def years(value: str) -> tuple[int, int]:
        """(first, last year) of '90s', '1994' or '1990-1999'"""
        found = RecommendFunctions.decade(value)
        if found:
            return found
        found = YEARS.fullmatch(value)
        if not found or int(found.group(2) or found.group(1)) < int(found.group(1)):
            raise ValueError("The release years need to be a year, a range or a decade, e.g. `1994`, `1990-1999` or `90s`.")
        return int(found.group(1)), int(found.group(2) or found.group(1))



    def parse_args(words: list[str]) -> dict:
        """the options as given: names of genres and descriptors, see find_numbers; ValueError with a message for the user"""
        options = {"mode": MODES[0], "sort": None, "min": 0, "max": None, "types": {0}, "years": None, "new": False,
                   "genres": [], "genres_1": [], "genres_2": [], "not_genres": [], "descriptors": [], "not_descriptors": []}
        for name, value in RecommendFunctions.split_options(words):
            if value is None:
                if name in MODES:
                    options["mode"] = name
                elif name == "new":
                    options["new"] = True
                elif name in TYPE_WORDS:
                    options["types"] = TYPE_WORDS[name]
                else:
                    options["years"] = RecommendFunctions.years(name)
            elif name in ["min", "max"]:
                options[name] = RecommendFunctions.number(name, value)
            elif name == "years":
                options["years"] = RecommendFunctions.years(value)
            elif name == "sort":
                if value.lower() not in SORTS:
                    raise ValueError("`sort:` needs `match`, `help`, `rating`, `votes` or `year`.")
                options["sort"] = SORTS[value.lower()]
            elif name.endswith("descriptors"):
                found = [part.strip() for part in re.split("[,;]", value) if re.search(r"\w", part)]
                if not found:
                    raise ValueError("Please specify a descriptor, e.g. `d:atmospheric`.")
                options[name] += found
            else:
                year = re.search(r"\b[0-9]{4}\b", value)
                if year:
                    raise ValueError(f"`{year.group()}` isn't a genre. For the release year write it on its own, e.g. `g:jazz {year.group()}`.")
                problem = utl_gd.genre_problem(value)
                if problem:
                    raise ValueError(problem)
                options[name] += utl_gd.genre_pieces(value)
        if options["max"] is not None and options["max"] < options["min"]:
            raise ValueError("`max:` needs to be at least as large as `min:`.")
        return options



    def find_numbers(data: dict, options: dict) -> dict:
        """the options for utl_recommend.ranking: genres and descriptors as sets of numbers, min at least the host setting; ValueError if no album has a wanted one"""
        result = {**options, "min": max(options["min"], utl_rec.min_votes())}
        if options["max"] is not None and options["max"] < result["min"]:
            raise ValueError(f"The bot only recommends albums with at least {result['min']} ratings.")
        for name in ["genres", "genres_1", "genres_2", "not_genres", "descriptors", "not_descriptors"]:
            search = utl_rec.matching_descriptors if name.endswith("descriptors") else utl_rec.matching_genres
            found  = [search(data, text) for text in options[name]]
            if name.startswith("not_"): # (excluding something no album has is fine)
                result[name] = set().union(*found)
                continue
            missing = next((text for text, numbers in zip(options[name], found) if not numbers), None)
            if missing is not None:
                raise ValueError(f"No album has the {'descriptor' if name == 'descriptors' else 'genre'} `{utl_s.shorten(missing, 50)}`.")
            result[name] = found
        return result



    #########################################################################################################
    ##                                             output                                                  ##
    #########################################################################################################


    def percent(share: float) -> str:
        return f"{share:.0%}" if share >= 0.01 else "<1%"



    def reason(data: dict, i: int, profile: dict, familiar: list[tuple]) -> str:
        """the user's genres an album fits: 'black metal 12%, folk metal 3%' (share of their plays), '' if none"""
        numbers = data["genres"][data["genres_start"][i]:data["genres_start"][i + 1]]
        keys    = {familiar[number][1]: familiar[number][0] for number in sorted(numbers, key=lambda number: familiar[number][0]) if familiar[number][0] > 0}
        best    = sorted(keys, key=lambda key: (-profile["shares"][key], key))[:GENRES_SHOWN]
        return ", ".join(f"{utl_t.clean_text_escape_markdown(profile['names'].get(key, key))} {RecommendFunctions.percent(profile['shares'][key])}" for key in best)



    def unusual_reason(data: dict, pair: tuple, profile: dict, familiar: list[tuple]) -> str:
        """the genre combination of a curveball: 'black metal (12%) meets bossa nova (new)', a genre that is only familiar through a related one with that one: 'jazz rap (jazz 12%)'"""
        texts = []
        for number in pair[1:]:
            key, own = familiar[number][1], utl_rec.genre_keys(data)[number][0]
            share    = profile["shares"].get(key, 0)
            share    = ("" if key == own else utl_t.clean_text_escape_markdown(profile["names"].get(key, key)) + " ") + RecommendFunctions.percent(share) if share else "new"
            texts.append(f"{utl_t.clean_text_escape_markdown(data['genre_names'][number])} ({share})")
        return " meets ".join(texts) + (", a rare pair" if familiar[pair[2]][0] > NEW else "")



    def entry(place: int, result: dict, data: dict, profile: dict, familiar: list[tuple], sd: float, pair: tuple = None) -> str:
        """pair: the unusual genre combination of a curveball"""
        i       = result["index"]
        rating  = data["ratings"][i]
        score   = utl_rec.help_score(rating, data["votes"][i], sd)
        link    = utl_rym.full_url(result["rym_link"]).replace("(", "%28").replace(")", "%29")
        link    = link if len(link) <= LINK_LENGTH else ""
        escape  = utl_t.escape_link_text if link else utl_t.clean_text_escape_markdown
        name    = " – ".join(escape(utl_s.shorten(result[column], NAME_LENGTH)) for column in ["artist", "album"])
        if link:
            name = f"[{name}]({link})"
        kind    = utl_rym.type_name(result["release_type"])
        details = [str(part) for part in [data["years"][i] or "", "" if kind == "Album" else kind] if part]
        genres  = [genre for column in ["genres_1", "genres_2"] for genre in utl_rym.tag_list(result[column]).split(";") if genre][:GENRES_SHOWN]
        lines   = [f"`{place}.` **{name}**" + (f" ({', '.join(details)})" if details else ""),
                   f"`{score:.2f}` = {rating:.2f} − {rating - score:.2f} · {data['votes'][i]:,} ratings",
                   f"*{utl_t.clean_text_escape_markdown(', '.join(genres))}*"]
        reason  = RecommendFunctions.unusual_reason(data, pair, profile, familiar) if pair else RecommendFunctions.reason(data, i, profile, familiar)
        if reason:
            lines.append(f"-# {'' if pair else 'fits: '}{reason}")
        return "\n".join(lines)



    def pages(server, member, results: list[dict], data: dict, profile: dict, footer: str, familiar: list[tuple], unusual=None) -> list[discord.Embed]:
        sd, pages = utl_rec.rating_sd(), []
        for start in range(0, len(results), ALBUMS_PER_PAGE):
            shown = results[start:start + ALBUMS_PER_PAGE]
            text  = "\n\n".join(RecommendFunctions.entry(place, result, data, profile, familiar, sd, unusual(result["index"]) if unusual else None) for place, result in enumerate(shown, start + 1))
            embed = discord.Embed(title=utl_m.user_header(member, "album recommendations"), description=text[:4096], color=member.colour)
            cover = "" if utl_m.is_rym_placeholder(shown[0]["cover"]) else utl_rym.full_url(shown[0]["cover"])
            cover = utl_m.thumbnail_cover(server, shown[0]["artist"], shown[0]["album"], cover) # (custom covers, the NSFW picture if marked as NSFW)
            if cover:
                embed.set_thumbnail(url=cover)
            embed.set_footer(text=footer)
            pages.append(embed)
        return pages



    #########################################################################################################
    ##                                            command                                                  ##
    #########################################################################################################


    def footer(options: dict, ranked: list[tuple], profile: dict, last_update: int) -> str:
        """mode and sorting, number of albums, date of the data, what was left out for lack of data"""
        mode, sort = options["mode"], options["sort"]
        chosen = mode
        if mode == "niche" and ranked:
            chosen += f" (up to {max(votes for _, votes, _ in ranked):,} ratings)"
        if sort:
            chosen += f", sorted by {sort}"
        date  = f"{datetime.datetime.fromtimestamp(last_update, datetime.timezone.utc):%Y-%m-%d}" if last_update else "an unknown date"
        parts = [chosen, f"{len(ranked):,} albums to choose from", f"RYM data of {date}", "score = rating − margin of error"]
        if profile["descriptors"] is None and (sort == "match" or (not sort and mode != "curveball")):
            parts.append("without descriptors (too few of the plays have some)")
        if profile["genre_pairs"] is None and mode == "curveball":
            parts.append("only new or rarely heard genres (too few of the plays have RYM genres for rare pairs)")
        return " · ".join(parts)



    def fetch(user_id: int, lfm_name: str, options: dict) -> tuple:
        """(results, data, profile, footer, familiar, unusual), the arguments of pages; ValueError with a message for the user"""
        data, last_update = utl_rec.albums()
        options = RecommendFunctions.find_numbers(data, options)
        profile = utl_rec.profile(lfm_name, utl_gd.user_sources(user_id))
        if profile["coverage"] < MIN_COVERAGE:
            raise ValueError(f"There is not enough genre data for recommendations: only {profile['coverage']:.0%} of the plays have genres, at least {MIN_COVERAGE:.0%} are needed.")
        familiar = utl_rec.familiarity(data, profile)
        unusual  = utl_rec.unusual_pairs(data, profile, familiar) if options["mode"] == "curveball" else None
        ranked   = utl_rec.ranking(data, profile, options, familiar, unusual)
        try:
            results = utl_rec.named_results(data, profile, ranked, options["new"], None if options["sort"] else ARTIST_LIMIT)
        except (ValueError, sqlite3.Error) as e: # (the loaded albums have no names)
            utl_s.log(f"Error while reading the RYM albums: {e}")
            raise ValueError("The RateYourMusic data can't be read right now, please try again later.")
        return results, data, profile, RecommendFunctions.footer(options, ranked, profile, last_update), familiar, unusual



    async def recommend(ctx, args: list[str]) -> None:
        """albums of rym.db the user (or a mentioned one) hasn't scrobbled yet, see split_options for the options"""
        member, lfm_name, rest = await utl_m.user_and_lfm(ctx, args)
        if lfm_name is None:
            return
        try:
            options = RecommendFunctions.parse_args(rest)
            async with ctx.typing():
                results, *more = await asyncio.to_thread(RecommendFunctions.fetch, member.id, lfm_name, options)
                if not results:
                    raise ValueError("No fitting albums found with these options that haven't been scrobbled yet.")
                pages = await asyncio.to_thread(RecommendFunctions.pages, ctx.guild, member, results, *more)
        except ValueError as e:
            await utl_d.safe_reply(ctx, str(e))
            return
        await utl_p.send(ctx, "rym recommendation", pages, numbered=True)

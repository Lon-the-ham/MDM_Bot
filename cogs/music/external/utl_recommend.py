import array
import itertools
import math
import re
import threading

from cogs.music.core.utl_genre_data import GenreDataUtils as utl_gd
from cogs.music.core.utl_genres     import GenreUtils     as utl_ge, CUSTOM_MAPS, SECONDARY_WEIGHT
from cogs.music.core.utl_music      import MusicUtils     as utl_m
from cogs.music.core.utl_scrobbles  import ScrobbleUtils  as utl_sc
from cogs.music.external.utl_rym    import RymUtils       as utl_rym, TYPE_ORDER
from cogs.utils.utl_defaults        import RYM_DEFAULTS
from cogs.utils.utl_general         import GeneralUtils   as utl_g
from cogs.utils.utl_simple          import SimpleUtils    as utl_s

# ALBUM RECOMMENDATIONS FROM rym.db (plan: other/plans/rym_plan.md, section 6): the albums' numbers in memory, a user's taste profile, the scores
# the names of the albums aren't loaded, they're read from rym.db for the best results only

RELOAD_PAUSE       = 60*60 # changed data is loaded again at most once an hour (the scraper may write all the time)
RATING_MIN         = 0.5   # RYM's scale
RATING_MAX         = 5.0
RATING_SD_MIN      = 0.3   # assumed standard deviation at least: a handful of perfect ratings still gets a margin of error
CONFIDENCE         = 1.96  # 97.5% quantile of the normal distribution (95% confidence interval)
MIN_COVERAGE       = 0.3   # share of the plays that needs genres (else no recommendations) or descriptors (else they aren't used)
TOP_GENRES         = 50    # genres that contain one of the user's top genres (or the other way round) are partly familiar ...
RELATED_FAMILIAR   = 0.5   # ... at least this much of that genre's familiarity
FAMILIAR           = 0.25  # curveball: genres with at least this familiarity are familiar ...
NEW                = 0.05  # ... with at most this one new or rarely heard
UNKNOWN_MATCH      = 0.01  # match of albums without a familiar genre, if the user asked for a genre or descriptor
RARE_PAIR          = 0.01  # two familiar genres are an unusual pair below this share of the user's plays
NICHE_SHARE        = 1/3   # niche: the albums with the fewest votes
DESCRIPTORS_USED   = 8     # of the user's albums (charts don't have more)
DESCRIPTOR_WEIGHT  = 0.2   # of the match, the genres have the rest
CHART_DESCRIPTOR_WEIGHT = 0.1 # charts only show some of the descriptors
QUALITY_BASE       = 2.5   # an album with this help score is no recommendation, see obvious_score
VOTES_BONUS        = 0.1   # obvious: per power of ten of the votes
MAX_RESULTS        = 100
NAME_BATCH         = 200   # results whose names are read at once
OTHER_TYPE         = len(TYPE_ORDER) # type number of releases that are neither album (0) nor EP (1)
SCENES             = re.compile(r"\b(scene|sound)$|\b(straight edge|counterculture|h8000|rabm)\b", re.IGNORECASE) # RYM's scenes and movements among the genres, no part of an unusual combination (but Sound Collage is a genre)
LAST_DATE          = 4102444800 # (2100: larger numbers are no unix time in seconds)
WORDS              = re.compile(r"\w+")

DATA = {"albums": None, "last_update": None, "min_votes": None, "loaded": 0, "error": ""}
LOCK = threading.Lock() # (two commands at once don't load twice)



class RecommendUtils():

    #########################################################################################################
    ##                                         albums in memory                                            ##
    #########################################################################################################


    def min_votes() -> int:
        """host setting 'rym min votes'"""
        return utl_g.get_host_number("rym min votes", RYM_DEFAULTS["rym min votes"])



    def rating_sd() -> float:
        """host setting 'rym rating sd'"""
        try:
            return float(utl_g.get_host_setting("rym rating sd", ""))
        except ValueError:
            return RYM_DEFAULTS["rym rating sd"]



    def load(con, min_votes: int) -> dict:
        """the releases with enough ratings and genres as arrays of numbers (one entry per release);
        genres, descriptors and artists of all releases one after the other: those of release i from <name>_start[i] to <name>_start[i+1],
        its secondary genres from secondary_start[i]; genre_names, descriptor_names: number -> name"""
        data = {"ids": array.array("q"), "types": array.array("b"), "years": array.array("h"), "ratings": array.array("f"), "votes": array.array("i"), "chart": array.array("b"),
                "genres": array.array("H"), "genres_start": array.array("I", [0]), "secondary_start": array.array("I"),
                "descriptors": array.array("H"), "descriptors_start": array.array("I", [0]), "artists": array.array("q"), "artists_start": array.array("I", [0])}
        genres, descriptors, skipped = {}, {}, 0 # name -> number
        numbers = lambda text, known: [known.setdefault(name, len(known)) for name in utl_rym.tag_list(text).split(";") if name]
        query   = utl_rym.select(con, "releases", ["rym_id", "release_type", "year", "rating", "votes", "genres_source", "genres_1", "genres_2", "descriptors", "artist_ids"])
        for rym_id, release_type, year, rating, votes, source, genres_1, genres_2, found, artists in con.execute(f"{query} WHERE votes >= ? AND rating > 0 AND genres_1 != ''", (min_votes,)):
            rym_id, votes, rating = utl_rym.number(rym_id), utl_rym.number(votes, high=10**9), utl_rym.number(rating, RATING_MIN, RATING_MAX, float)
            if not (rym_id and votes and rating and utl_rym.tag_list(genres_1)):
                skipped += 1
                continue
            data["ids"].append(rym_id)
            data["types"].append(TYPE_ORDER.get(str(release_type or "").lower(), OTHER_TYPE))
            data["years"].append(utl_rym.number(year, high=9999))
            data["ratings"].append(rating)
            data["votes"].append(votes)
            data["chart"].append(source == "chart")
            data["genres"].extend(numbers(genres_1, genres))
            data["secondary_start"].append(len(data["genres"]))
            data["genres"].extend(numbers(genres_2, genres))
            data["genres_start"].append(len(data["genres"]))
            data["descriptors"].extend(numbers(found, descriptors))
            data["descriptors_start"].append(len(data["descriptors"]))
            data["artists"].extend(utl_rym.id_list(artists))
            data["artists_start"].append(len(data["artists"]))
        if skipped:
            utl_s.log(f"Left out {skipped} RYM albums with unusable values (rating, votes or genres).")
        data["genre_names"], data["descriptor_names"] = list(genres), list(descriptors)
        return data



    def albums() -> tuple[dict, int]:
        """(loaded albums, time of the data, 0 if unknown), loads them if needed: the first time, if rym.db has changed (at most once an hour), if 'rym min votes' was lowered
        ValueError if there are none; if rym.db can't be read, the loaded ones stay (logged once)"""
        with LOCK:
            now, min_votes = utl_s.utcnow(), RecommendUtils.min_votes()
            lowered = DATA["min_votes"] is not None and min_votes < DATA["min_votes"]
            if DATA["albums"] is None or lowered or DATA["loaded"] < now - RELOAD_PAUSE:
                try:
                    con = utl_rym.connection()
                    try:
                        con.execute("BEGIN") # (date and albums of the same state)
                        last_update = con.execute("SELECT value FROM meta WHERE key = 'last_update'").fetchone()[0]
                        if DATA["albums"] is None or lowered or last_update != DATA["last_update"]:
                            DATA.update({"albums": RecommendUtils.load(con, min_votes), "last_update": last_update, "min_votes": min_votes, "loaded": now})
                            utl_s.debug(f"loaded {len(DATA['albums']['ids'])} albums of rym.db")
                    finally:
                        con.close()
                    DATA["error"] = ""
                except Exception as e:
                    if str(e) != DATA["error"]:
                        utl_s.log(f"Error while loading the RYM albums: {e}")
                    DATA["error"] = str(e)
            if DATA["albums"] is None:
                raise ValueError("There is no RateYourMusic data to recommend albums from.")
            return DATA["albums"], utl_rym.number(DATA["last_update"], high=LAST_DATE)



    def word_text(name: str) -> str:
        """the words of a name between spaces, to look for whole words ('ska' isn't in 'skate punk', 'war' not in 'warm');
        without 'new wave of': the New Wave of British Heavy Metal is heavy metal, no new wave"""
        words = WORDS.findall(name.lower().replace("new wave of ", ""))
        return f" {' '.join(words)} "



    def genre_keys(data: dict) -> list[tuple]:
        """per genre number (key, tag keys) of utl_genres and word_text, computed again if the genre aliases changed"""
        if data.get("aliases") is not CUSTOM_MAPS["current"]:
            aliases = CUSTOM_MAPS["current"]
            data["genre_keys"] = [(utl_ge.normalise_tag(name), utl_ge.tag_keys(name), RecommendUtils.word_text(name)) for name in data["genre_names"]]
            data["aliases"]    = aliases
        return data["genre_keys"]



    #########################################################################################################
    ##                                          taste profile                                              ##
    #########################################################################################################


    def profile(lfm_name: str, sources: set) -> dict:
        """what a user has heard and likes:
        'pairs' ((artist key, album key)), 'artists' (artist keys), 'album_ids', 'artist_ids' (RYM IDs) of the scrobbles
        'shares' (genre key -> share of the plays with genres), 'names' (genre key -> shown name), 'coverage' (share of the plays with genres)
        'descriptors' (descriptor -> familiarity), 'genre_pairs' (two genre keys in alphabetical order -> share of the plays on albums with both),
        these two from RYM only and None if too few plays have some"""
        conFm = utl_m.fm_connection()
        rows  = conFm.execute("SELECT artist_key, album_key, COUNT(*) FROM scrobbles WHERE lfm_name = ? AND artist_key != '' GROUP BY artist_key, album_key", (lfm_name,)).fetchall()
        plays = {(str(a), str(b or "")): count for a, b, count in rows}
        total = sum(plays.values())
        found = {"pairs": set(plays), "artists": {artist_key for artist_key, _ in plays}, "album_ids": set(), "artist_ids": set()}

        # genres: the plays of each album divided among its genres
        vectors, found["names"] = utl_gd.entity_vectors([(*pair, "", count) for pair, count in plays.items()], sources, "release")
        genre_plays = {}
        for pair, vector in vectors.items():
            for key, weight in vector.items():
                genre_plays[key] = genre_plays.get(key, 0) + plays[pair] * weight
        tagged = sum(plays[pair] for pair in vectors)
        found["shares"]   = {key: count / tagged for key, count in genre_plays.items()}
        found["coverage"] = tagged / total if total else 0

        # RYM data of the scrobbled albums and artists
        album_descriptors, album_genres, keys = {}, {}, {} # (keys: genre name -> genre key, each computed once)
        for placeholders, chunk in utl_m.name_chunks(sorted(found["artists"])):
            for artist_key, album_key, rym_id, descriptors, *genres in conFm.execute(f"""SELECT artist_key, album_key, rym_album_id, rym_descriptors, rym_tags_1, rym_tags_2 FROM info_releases
                                                                                         WHERE artist_key IN ({placeholders}) AND (rym_album_id IS NOT NULL OR rym_descriptors != '' OR rym_tags_1 != '')""", chunk):
                if (artist_key, album_key) in plays:
                    if rym_id is not None:
                        found["album_ids"].add(rym_id)
                    if descriptors:
                        album_descriptors[(artist_key, album_key)] = utl_rym.tag_list(descriptors).split(";")[:DESCRIPTORS_USED]
                    names = [name for text in genres for name in utl_rym.tag_list(text).split(";") if name]
                    if names:
                        album_genres[(artist_key, album_key)] = sorted({keys.get(name) or keys.setdefault(name, utl_ge.normalise_tag(name)) for name in names})
            found["artist_ids"] |= {rym_id for (rym_id,) in conFm.execute(f"SELECT rym_id FROM info_artists WHERE artist_key IN ({placeholders}) AND rym_id IS NOT NULL", chunk)}
        conFm.close()

        # descriptors: relative to the most played one
        counts = {}
        for pair, descriptors in album_descriptors.items():
            for descriptor in descriptors:
                counts[descriptor] = counts.get(descriptor, 0) + plays[pair]
        enough = total and sum(plays[pair] for pair in album_descriptors) / total >= MIN_COVERAGE
        found["descriptors"] = {descriptor: count / max(counts.values()) for descriptor, count in counts.items()} if enough else None

        # genre pairs
        pair_plays, with_genres = {}, sum(plays[pair] for pair in album_genres)
        for pair, genres in album_genres.items():
            for genre_pair in itertools.combinations(genres, 2):
                pair_plays[genre_pair] = pair_plays.get(genre_pair, 0) + plays[pair]
        found["genre_pairs"] = {pair: count / with_genres for pair, count in pair_plays.items()} if total and with_genres / total >= MIN_COVERAGE else None
        return found



    def familiarity(data: dict, profile: dict) -> list[tuple]:
        """per genre number (familiarity from 0 to 1, genre key it comes from): the genre's share relative to the user's top genre,
        a genre whose name contains one of their top genres or is contained in it, as whole words ('atmospheric black metal', 'black metal'): at least RELATED_FAMILIAR of that one's"""
        shares = profile["shares"]
        if not shares:
            return [(0, None)] * len(data["genre_names"])
        most    = max(shares.values())
        top     = sorted(shares, key=lambda key: (-shares[key], key))[:TOP_GENRES]
        related = [(key, RELATED_FAMILIAR * shares[key] / most, RecommendUtils.word_text(profile["names"].get(key, key))) for key in top]
        result  = []
        for key, _, words in RecommendUtils.genre_keys(data):
            best = (shares.get(key, 0) / most, key)
            for other, value, other_words in related: # (most familiar first)
                if value <= best[0]:
                    break
                if other_words in words or words in other_words:
                    best = (value, other)
            result.append(best)
        return result



    #########################################################################################################
    ##                                             scores                                                  ##
    #########################################################################################################


    def help_score(rating: float, votes: int, sd: float) -> float:
        """lower bound of the 95% confidence interval of an album's rating: few ratings give a large margin of error
        sd: assumed standard deviation of its single ratings, at most the largest one possible for this average (Bhatia-Davis inequality)"""
        largest = math.sqrt(max((RATING_MAX - rating) * (rating - RATING_MIN), 0))
        return max(RATING_MIN, rating - CONFIDENCE * max(RATING_SD_MIN, min(sd, largest)) / math.sqrt(votes))



    def match_score(data: dict, i: int, genres: list, descriptors: list) -> float:
        """how well album i fits the user, 0 to 1: mean familiarity of its genres (the secondary ones count less) and of its descriptors
        genres, descriptors: familiarity per number (descriptors None: not used)"""
        start, middle, end = data["genres_start"][i], data["secondary_start"][i], data["genres_start"][i + 1]
        score  = sum(genres[g] for g in data["genres"][start:middle]) + SECONDARY_WEIGHT * sum(genres[g] for g in data["genres"][middle:end])
        score /= middle - start + SECONDARY_WEIGHT * (end - middle)
        found  = data["descriptors"][data["descriptors_start"][i]:data["descriptors_start"][i + 1]] if descriptors else None
        if found:
            weight = CHART_DESCRIPTOR_WEIGHT if data["chart"][i] else DESCRIPTOR_WEIGHT
            score  = (1 - weight) * score + weight * sum(descriptors[d] for d in found) / len(found)
        return score



    def mode_score(fit: float, help_score: float) -> float:
        """fitting and well rated (root of the fit: else the top genre alone fills the list)"""
        return math.sqrt(fit) * max(help_score - QUALITY_BASE, 0)



    def obvious_score(match: float, help_score: float, votes: int) -> float:
        """the user's genres, well rated, with a small bonus for well-known albums"""
        return RecommendUtils.mode_score(match, help_score) * (1 + VOTES_BONUS * math.log10(votes))



    def unusual_pairs(data: dict, profile: dict, familiar: list[tuple]):
        """function (index of an album) -> (score from 0 to 1, number of the familiar genre, number of the other genre) of its most unusual genre combination, None if it has none:
        a familiar genre with a new (or hardly heard) one, or two familiar ones the user rarely hears together; score: familiarity of the first × novelty of the combination
        both need different parent genres (death metal and jazz fusion, not death metal and groove metal), a genre and its subgenre (folk, folk rock) and scenes don't count"""
        shares, known = profile["genre_pairs"], {}
        most    = max(shares.values(), default=1) if shares else 1
        keys    = [key for key, _, _ in RecommendUtils.genre_keys(data)]
        words   = [text for _, _, text in RecommendUtils.genre_keys(data)]
        scenes  = {number for number, name in enumerate(data["genre_names"]) if SCENES.search(name)}
        parents = [utl_ge.parent_genre(key, name) for key, name in zip(keys, data["genre_names"])]

        def score(first: int, other: int) -> float:
            (value, origin), (other_value, other_origin) = familiar[first], familiar[other]
            related = origin == other_origin or words[first] in words[other] or words[other] in words[first] or parents[first] == parents[other]
            if other_value > value or related or first in scenes or other in scenes:
                return 0
            if other_value <= NEW:
                return value * (1 - other_value)
            if other_value < FAMILIAR or shares is None:
                return 0
            share = max(shares.get(tuple(sorted(pair)), 0) for pair in [(keys[first], keys[other]), (origin, other_origin)]) # (origin: the genre a related one is familiar through)
            return value * (1 - share / most) if share < RARE_PAIR else 0

        def unusual(i: int):
            best = (0, None, None)
            genres = data["genres"][data["genres_start"][i]:data["genres_start"][i + 1]]
            for pair in itertools.product([number for number in genres if familiar[number][0] >= FAMILIAR], genres):
                if pair not in known:
                    known[pair] = score(*pair)
                if known[pair] > best[0]:
                    best = (known[pair], *pair)
            return best if best[0] else None

        return unusual



    #########################################################################################################
    ##                                       filters and ranking                                           ##
    #########################################################################################################


    def matching_genres(data: dict, genre: str) -> set:
        """numbers of the genres that contain a searched one ('black metal' also finds atmospheric black metal, as -g)"""
        searched = utl_ge.search_keys(genre)
        return {number for number, (_, tag_keys, _) in enumerate(RecommendUtils.genre_keys(data)) if utl_ge.tag_matches(searched, tag_keys)}



    def matching_descriptors(data: dict, descriptor: str) -> set:
        """numbers of the descriptors with these whole words ('war' isn't in 'warm')"""
        return {number for number, name in enumerate(data["descriptor_names"]) if RecommendUtils.word_text(descriptor) in RecommendUtils.word_text(name)}



    def ranking(data: dict, profile: dict, options: dict, familiar: list[tuple], unusual=None) -> list[tuple]:
        """[(sort value, votes, index)] of the albums the options allow and the user hasn't heard (by RYM ID, the names are checked later), best first
        familiar: result of familiarity, unusual: function of unusual_pairs (only for the mode 'curveball')
        options: 'mode', 'sort' (value or None: the mode's score), 'min', 'max' (votes), 'types' (numbers), 'years' (from, to) or None, 'new' (only new artists),
        'genres'/'genres_1'/'genres_2'/'descriptors' (sets of numbers, one of each needed), 'not_genres', 'not_descriptors' (one set, none allowed)"""
        ids, votes, ratings, years, types = (data[name] for name in ["ids", "votes", "ratings", "years", "types"])
        genres, g_start, g_middle = data["genres"], data["genres_start"], data["secondary_start"]
        descriptors, d_start      = data["descriptors"], data["descriptors_start"]
        values    = [value for value, _ in familiar]
        liked     = [profile["descriptors"].get(name, 0) for name in data["descriptor_names"]] if profile["descriptors"] else None
        sd, sort, mode = RecommendUtils.rating_sd(), options["sort"], options["mode"]
        low, high = options["min"], options["max"] or math.inf
        first, last = options["years"] or (None, None)
        by_genre      = options["genres"] or options["genres_1"] or options["genres_2"] or options["not_genres"]
        by_descriptor = options["descriptors"] or options["not_descriptors"]
        asked = options["genres"] or options["genres_1"] or options["genres_2"] or options["descriptors"] # (then albums without a familiar genre count too, by their help score)
        result, all_votes = [], []
        for i, rym_id in enumerate(ids):
            # filters, the quick ones first (this runs for every album)
            if not low <= votes[i] <= high or types[i] not in options["types"] or rym_id in profile["album_ids"] or (first is not None and not first <= years[i] <= last):
                continue
            if by_genre:
                primary, secondary = set(genres[g_start[i]:g_middle[i]]), set(genres[g_middle[i]:g_start[i + 1]])
                both = primary | secondary
                if any(both.isdisjoint(wanted) for wanted in options["genres"]) or not options["not_genres"].isdisjoint(both):
                    continue
                if any(primary.isdisjoint(wanted) for wanted in options["genres_1"]) or any(secondary.isdisjoint(wanted) for wanted in options["genres_2"]):
                    continue
            if by_descriptor:
                found = set(descriptors[d_start[i]:d_start[i + 1]])
                if any(found.isdisjoint(wanted) for wanted in options["descriptors"]) or not options["not_descriptors"].isdisjoint(found):
                    continue
            if options["new"] and not profile["artist_ids"].isdisjoint(data["artists"][data["artists_start"][i]:data["artists_start"][i + 1]]):
                continue
            all_votes.append(votes[i])

            # sort value
            pair = unusual(i) if unusual else None
            if unusual and pair is None:
                continue
            if sort in ["rating", "votes", "year"]:
                value = {"rating": ratings, "votes": votes, "year": years}[sort][i]
            elif sort == "help":
                value = RecommendUtils.help_score(ratings[i], votes[i], sd)
            else:
                value = RecommendUtils.match_score(data, i, values, liked)
                if asked:
                    value = max(value, UNKNOWN_MATCH)
                if not sort:
                    score = RecommendUtils.help_score(ratings[i], votes[i], sd)
                    if mode == "obvious":
                        value = RecommendUtils.obvious_score(value, score, votes[i])
                    elif mode == "niche":
                        value = RecommendUtils.mode_score(value, score)
                    else:
                        value = RecommendUtils.mode_score(pair[0], score)
                if value <= 0 and not asked:
                    continue
            result.append((value, votes[i], i))
        if mode == "niche" and options["max"] is None and all_votes: # (niche among the albums the filters leave)
            ceiling = sorted(all_votes)[int((len(all_votes) - 1) * NICHE_SHARE)]
            result  = [entry for entry in result if entry[1] <= ceiling]
        result.sort(reverse=True)
        return result



    def named_results(data: dict, profile: dict, ranked: list[tuple], new: bool = False, artist_limit: int = None, limit: int = MAX_RESULTS) -> list[dict]:
        """the best results with their names, links and covers from rym.db ('index': their place in data), without albums the user has scrobbled under that name
        (editions, albums without a clear match, scrobbled since the last matching), new: without scrobbled artists; the same album (artists and name) only once, at most artist_limit albums per artist"""
        aliases, seen, per_artist, results = utl_sc.artist_alias_dict(), set(), {}, []
        album_aliases = utl_m.album_alias_dict(aliases)
        columns = ["rym_id", "artist", "album", "artist_ids", "release_type", "year", "genres_1", "genres_2", "rym_link", "cover"]
        con     = utl_rym.connection()
        try:
            pages = bool(utl_rym.table_columns(con, "artists"))
            for start in range(0, len(ranked), NAME_BATCH):
                batch = [i for _, _, i in ranked[start:start + NAME_BATCH]]
                rows  = utl_rym.rows_by_id(con, "releases", "rym_id", columns, {data["ids"][i] for i in batch})
                names = utl_rym.rows_by_id(con, "artists", "rym_artist_id", ["rym_artist_id", "name"], {artist_id for row in rows.values() for artist_id in utl_rym.id_list(row["artist_ids"])}) if pages else {}
                for i in batch:
                    row = rows.get(data["ids"][i])
                    if row is None: # (gone since the albums were loaded)
                        continue
                    credits     = [row["artist"]] + [names[artist_id]["name"] for artist_id in utl_rym.id_list(row["artist_ids"]) if artist_id in names]
                    artist_keys = {aliases.get(key, key) for name in credits for key in utl_rym.name_keys(name, "artist")}
                    album_keys  = utl_rym.name_keys(row["album"], "album")
                    same        = (frozenset(artist_keys), frozenset(album_keys), row["artist_ids"])
                    if same in seen or (new and artist_keys & profile["artists"]) or any((artist_key, album_aliases.get((artist_key, album_key), album_key)) in profile["pairs"] for artist_key in artist_keys for album_key in album_keys):
                        continue
                    seen.add(same)
                    per_artist[same[0]] = per_artist.get(same[0], 0) + 1
                    if artist_limit is not None and per_artist[same[0]] > artist_limit:
                        continue
                    results.append({**row, "index": i})
                    if len(results) >= limit:
                        return results
            return results
        finally:
            con.close()

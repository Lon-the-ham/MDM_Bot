import re
import unicodedata

from cogs.utils.utl_trans import TransformationUtils as utl_t

# GENRE MATH: turning (cleaned) tags of several sources and plays into genre shares, comparing two users' genre shares
# pure functions without discord or database access (plans: other/plans/taste_genres_plan.md, other/plans/noodles_plan.md)

GENRE_TAGS_PER_SOURCE = 5 # tags further down are mostly noise ("seen live", countries)

# trust of the tag sources when they are merged (the names are the source keys of the tag dictionaries)
SOURCE_TRUST = {
    "rym":         1.0, # curated, voted genre taxonomy
    "musicbrainz": 0.9, # curated genre list, voted
    "spotify":     0.7, # consistent but coarse, many micro-genres
    "lastfm":      0.6, # user tags, noisy
    "metallum":    0.95, # Metal Archives: set per band by its editors, not voted, only metal bands (saved data, see utl_metallum)
}

# secondary genres of a source (e.g. RYM's secondary genres of a release) are the source key with this suffix,
# merged into the vector of the source itself with this weight
SECONDARY_SUFFIX = "_secondary"
SECONDARY_WEIGHT = 0.4

# release before artist (noodles): 'release' uses the release's genres if it has any (else the artist's), 'artist' only the artist's,
# 'mix' RELEASE_MIX × release + (1 - RELEASE_MIX) × artist (only the artist's without release genres)
DEFAULT_ENTITY_MODE = "release"
RELEASE_MIX         = 0.7

# genre keys (see normalise_tag) of other spellings -> key of the genre they mean
GENRE_ALIASES = {
    "rnb":               "randb",
    "rhythmnblues":      "randb",
    "rhythmandblues":    "randb",
    "dandb":             "drumandbass",
    "drumnbass":         "drumandbass",
    "dnb":               "drumandbass",
    "rockandroll":       "rocknroll",
    "musicapopular":     "pop",
    "progrock":          "progressiverock",
    "progmetal":         "progressivemetal",
    "progpop":           "progressivepop",
    "altrock":           "alternativerock",
    "altmetal":          "alternativemetal",
    "altcountry":        "alternativecountry",
    "edm":               "electronicdancemusic",
    "intelligentdancemusic": "idm",
    "psychedelictrance": "psytrance",
    "dsbm":              "depressiveblackmetal",
    "depressivesuicidalblackmetal": "depressiveblackmetal",
    "nwobhm":            "newwaveofbritishheavymetal",
    "ukg":               "ukgarage",
    "ost":               "soundtrack",
    "soundtracks":       "soundtrack",
    "vgm":               "videogamemusic",
    "hiphoprap":         "hiphop",
    "singersongwriters": "singersongwriter",
    "chiptunes":         "chiptune",
}

# genre key -> fixed shown name, for every genre that GENRE_ALIASES merges into (other genres show their most used spelling)
GENRE_NAMES = {
    "randb":                      "r&b",
    "drumandbass":                "drum and bass",
    "rocknroll":                  "rock'n'roll",
    "pop":                        "pop",
    "progressiverock":            "progressive rock",
    "progressivemetal":           "progressive metal",
    "progressivepop":             "progressive pop",
    "alternativerock":            "alternative rock",
    "alternativemetal":           "alternative metal",
    "alternativecountry":         "alternative country",
    "electronicdancemusic":       "electronic dance music",
    "idm":                        "idm",
    "psytrance":                  "psytrance",
    "depressiveblackmetal":       "depressive black metal",
    "newwaveofbritishheavymetal": "nwobhm",
    "ukgarage":                   "uk garage",
    "soundtrack":                 "soundtrack",
    "videogamemusic":             "video game music",
    "hiphop":                     "hip hop",
    "singersongwriter":           "singer-songwriter",
    "chiptune":                   "chiptune",
}

# parent genres (genre wheel with `parents`): the first parent with a keyword that is part of a genre key counts, so the order decides
# ('symphonic metal' is metal, not classical; 'hardcore techno' electronic, not punk; 'pop punk' punk, not pop), genres without a parent stay themselves
# keywords of SHORT_ALIAS_LENGTH letters or less ('emo', 'rap', 'ska', 'dub', 'rnb') only count as a whole word of the genre ('emo' isn't in 'demo' or 'emotional')
# a rough grouping by keywords, not a genre tree: it doesn't know genres that contain none of the words (e.g. 'shoegaze' is listed, 'experimental' isn't)
PARENT_GENRES = [
    ("metal",      ["metal", "deathcore", "grindcore", "grind", "mathcore", "djent", "sludge", "thrash", "doom", "melodeath", "blackgaze", "nwothm", "usbm", "rabm"]),
    ("pop",        ["synthpop", "electropop", "dancepop", "baroquepop", "shibuyakei", "idol"]),
    ("electronic", ["techno", "hardstyle", "gabber", "happyhardcore", "speedcore", "drumandbass", "liquidfunk", "jungle", "dubstep", "brostep", "riddim", "breakbeat",
                    "breakcore", "nightcore", "trance", "house", "electronicdancemusic", "idm", "synthwave", "vaporwave", "chiptune", "cyberpunk", "electro"]),
    ("punk",       ["punk", "hardcore", "emo", "emocore", "emoviolence", "screamo", "crust", "powerviolence", "nyhc", "youthcrew", "straightedge", "queercore"]),
    ("rock",       ["rock", "grunge", "shoegaze", "britpop", "newwave", "permanentwave", "madchester", "slowcore", "psychedelic", "visualkei", "aor"]),
    ("hiphop",     ["hiphop", "rap", "rapcore", "trap", "grime", "drill", "boombap", "phonk", "horrorcore"]),
    ("jazz",       ["jazz", "swing", "bebop", "bossanova"]),
    ("blues",      ["blues"]),
    ("country",    ["country", "bluegrass", "americana"]),
    ("folk",       ["folk", "singersongwriter"]),
    ("classical",  ["classical", "baroque", "opera", "orchestral", "symphon", "impressionism", "minimalism"]),
    ("soundtrack", ["soundtrack", "videogamemusic", "vgm", "score"]),
    ("electronic", ["electronic", "tronica", "synth", "ambient", "downtempo", "chillout", "chillstep", "triphop", "dance", "industrial", "darkwave", "coldwave",
                    "ebm", "glitch", "futurebass", "newage"]),
    ("pop",        ["pop"]),
    ("randb",      ["randb", "rnb", "soul", "funk", "disco", "motown", "gospel"]),
    ("reggae",     ["reggae", "ska", "dub", "dancehall"]),
]
PARENT_NAMES = {"metal": "metal", "electronic": "electronic", "punk": "punk & hardcore", "rock": "rock", "hiphop": "hip hop", "jazz": "jazz", "blues": "blues",
                "country": "country", "folk": "folk", "classical": "classical", "soundtrack": "soundtrack & game music", "pop": "pop", "randb": "r&b, soul & funk",
                "reggae": "reggae & ska"}

# aliases added by admins (-genrealias, genre_aliases table of botsettings.db), set via GenreUtils.set_custom_aliases:
# (genre key -> genre key (applied before and after GENRE_ALIASES), genre key -> shown name of the genres they merge into)
# replaced as one new tuple, never changed in place: each lookup sees either the old or the new aliases (a command running during a change may see both)
CUSTOM_MAPS = {"current": ({}, {})}

# keys this short that come from an alias (e.g. 'ost', 'dnb', or 'pop' of 'música popular') only match whole words of a tag when searched,
# not any part of it ('ost' is in 'postrock', 'pop' in 'synthpop')
SHORT_ALIAS_LENGTH = 3
ALIAS_RUN_WORDS    = 4 # longest run of words of a tag looked up as an alias ('rhythm and blues', 'new wave of british heavy metal' as a whole tag)
WORD_SPLIT         = re.compile(r"[\s\-_/\\,;|+.:]+") # (not '&' or apostrophes: 'r&b' and "drum'n'bass" stay one word)



class GenreUtils():

    def resolve_alias(key: str, aliases: dict = None) -> str:
        """key after the admin aliases and GENRE_ALIASES (also chained, e.g. an admin alias to 'prog rock' ends at 'progressiverock')
        aliases: admin aliases to use instead of the current ones (e.g. to try out a new one)"""
        aliases = CUSTOM_MAPS["current"][0] if aliases is None else aliases
        seen = set()
        while key not in seen:
            seen.add(key)
            new = aliases.get(key, key)
            new = GENRE_ALIASES.get(new, new)
            if new == key:
                break
            key = new
        return key



    def custom_alias_maps(pairs: list) -> tuple[dict, dict]:
        """(genre key -> genre key, genre key -> shown name) of these (alias, canonical) pairs of genre names, changes nothing:
        the alias means the canonical genre, which is shown with this spelling (unless GENRE_NAMES has a fixed name for it);
        pairs with empty keys or that would make a loop are left out"""
        aliases, names = {}, {}
        for alias, canonical in pairs:
            alias_key     = GenreUtils.normalise_tag(alias, False)
            canonical_key = GenreUtils.normalise_tag(canonical, aliases=aliases) # (with the aliases so far: chains end at the final genre)
            if not alias_key or not canonical_key or canonical_key == alias_key:
                continue
            aliases[alias_key] = canonical_key
            if GenreUtils.resolve_alias(alias_key, aliases) != canonical_key: # (a loop: leave this pair out)
                del aliases[alias_key]
                continue
            names.setdefault(canonical_key, str(canonical).strip().lower())
        return aliases, names



    def set_custom_aliases(pairs: list) -> None:
        """replaces the admin aliases by these (alias, canonical) pairs (see custom_alias_maps), in one step"""
        CUSTOM_MAPS["current"] = GenreUtils.custom_alias_maps(pairs)



    def alias_works(pairs: list, alias: str, canonical: str) -> bool:
        """whether with these admin aliases (pairs) the alias spelling counts as the canonical genre (False if it made a loop), changes nothing"""
        aliases, _ = GenreUtils.custom_alias_maps(pairs)
        return GenreUtils.normalise_tag(alias, aliases=aliases) == GenreUtils.normalise_tag(canonical, aliases=aliases)



    def shown_name(key: str):
        """fixed name of a genre key (GENRE_NAMES, else the admin alias target), None if it has none"""
        return GENRE_NAMES.get(key) or CUSTOM_MAPS["current"][1].get(key)



    def normalise_tag(tag, alias: bool = True, aliases: dict = None) -> str:
        """comparison key of a genre: lower case letters and digits only, '&' as 'and', latin letters with diacritics as plain letters (utl_trans, then any accents left), then the alias map (unless alias is False)
        e.g. 'Post-Rock', 'post rock' and 'postrock' -> 'postrock', 'R&B' and 'RnB' -> 'randb', 'prog rock' -> 'progressiverock', 'Nü-Metal' -> 'numetal', 'Rock & Roll' -> 'rocknroll'"""
        plain = utl_t.diacritic_uppercase_translation(str(tag).upper()).lower() # (Æ -> ae, Ø -> o, Ł -> l, which have no decomposition)
        letters = []
        for c in unicodedata.normalize("NFKD", plain.replace("&", "and")):
            if unicodedata.combining(c) and letters and letters[-1].isascii():
                continue # (accents of other scripts stay, e.g. the dakuten of katakana)
            letters.append(c)
        key = ''.join(c for c in unicodedata.normalize("NFC", ''.join(letters)) if c.isalnum())
        return GenreUtils.resolve_alias(key, aliases) if alias and key else key



    def word_key(word: str) -> str:
        """key of a single word for whole-word matches: '=dnb=' (the marks keep it from matching within a word)"""
        return f"={word}="



    def search_keys(text) -> set:
        """the keys of a searched genre with and without the alias map, for substring searches of tag keys (see tag_keys)
        keys of an alias that are SHORT_ALIAS_LENGTH or shorter only count as a whole word of a tag (see word_key):
        'ost' -> {'=ost=', 'soundtrack'}, 'música popular' -> {'musicapopular', '=pop='}"""
        raw, resolved = GenreUtils.normalise_tag(text, False), GenreUtils.normalise_tag(text)
        if raw == resolved:
            return {raw} - {""}
        return {GenreUtils.word_key(k) if len(k) <= SHORT_ALIAS_LENGTH else k for k in (raw, resolved) if k}



    def tag_words(tag) -> list[str]:
        """keys (without the alias map) of the words of a tag, e.g. 'Liquid D&B' -> ['liquid', 'dandb']"""
        return [key for key in (GenreUtils.normalise_tag(w, False) for w in WORD_SPLIT.split(str(tag))) if key]



    def tag_keys(tag) -> set:
        """the keys of a tag that searched genres (search_keys) are matched against:
        the whole tag with and without the alias map, the tag with aliases of its words replaced ('symphonic prog rock' -> 'symphonicprogressiverock',
        'liquid dnb' -> 'liquiddrumandbass'), and each word and alias run as a whole word (see word_key)"""
        words = GenreUtils.tag_words(tag)
        keys  = {GenreUtils.normalise_tag(tag, False), GenreUtils.normalise_tag(tag)} - {""}
        for word in words: # (every word, also within an alias run: 'pop' of 'prog pop')
            keys |= {GenreUtils.word_key(word), GenreUtils.word_key(GenreUtils.resolve_alias(word))}
        replaced, i = [], 0
        while i < len(words):
            for j in range(min(len(words), i + ALIAS_RUN_WORDS), i, -1): # (longest run first)
                raw = ''.join(words[i:j])
                resolved = GenreUtils.resolve_alias(raw)
                if resolved != raw or j == i + 1:
                    replaced.append(resolved)
                    keys |= {GenreUtils.word_key(raw), GenreUtils.word_key(resolved)}
                    i = j
                    break
        if replaced:
            keys.add(''.join(replaced))
        return keys



    def tag_matches(searched: set, tag_keys: set) -> bool:
        """whether a key of the searched genre (search_keys) is part of a key of the tag (tag_keys, or search_keys)"""
        return any(s in t for s in searched for t in tag_keys)



    def parent_genre(key: str, name: str = None) -> str:
        """key of the parent genre of a genre key (see PARENT_GENRES), the key itself if it has none
        name: a spelling of the genre with its words (e.g. 'midwest emo'), for the short keywords (default: the key as one word)"""
        words = set(GenreUtils.tag_words(name)) if name else {key}
        found = lambda word: word in words if len(word) <= SHORT_ALIAS_LENGTH else word in key
        return next((parent for parent, keywords in PARENT_GENRES if any(found(word) for word in keywords)), key)



    def parent_amounts(amounts: dict, shown: dict) -> tuple[dict, dict]:
        """(parent key -> summed amount, parent key -> shown name) of genre key -> amount (e.g. plays), genres without parent kept as they are"""
        result, names = {}, {}
        for key, amount in amounts.items():
            parent = GenreUtils.parent_genre(key, shown.get(key))
            result[parent] = result.get(parent, 0) + amount
            names.setdefault(parent, PARENT_NAMES.get(parent) or shown.get(key, key))
        return result, names



    def ranked_keys(tags: list[str], limit: int = GENRE_TAGS_PER_SOURCE, exclude=()) -> list[str]:
        """the first limit distinct genre keys of the tags (spellings of the same key count once, at their first position), without the excluded keys"""
        keys = []
        for tag in tags or []:
            key = GenreUtils.normalise_tag(tag)
            if key and key not in keys and key not in exclude:
                keys.append(key)
        return keys[:limit]



    def artist_vector(tags: list[str], limit: int = GENRE_TAGS_PER_SOURCE, secondary: list[str] = None) -> dict:
        """genre key -> weight (adding up to 1) of one source's tags of an artist or release, ordered by relevance (already cleaned, e.g. with filter_genre_tags):
        the first tags count most (1, 1/2, 1/3, ...), at most limit tags, spellings of the same key count once (at their first position)
        secondary: the source's secondary genres (e.g. RYM's), ranked the same way but × SECONDARY_WEIGHT, normalised together with the main ones"""
        keys    = GenreUtils.ranked_keys(tags, limit)
        weights = {key: 1 / (i + 1) for i, key in enumerate(keys)}
        for i, key in enumerate(GenreUtils.ranked_keys(secondary, limit, weights)):
            weights[key] = SECONDARY_WEIGHT / (i + 1)
        total   = sum(weights.values())
        return {key: w / total for key, w in weights.items()} if total else {}



    def sources(tags) -> dict:
        """source -> tags: a plain tag list counts as a single source"""
        if isinstance(tags, dict):
            return tags
        return {"tags": list(tags or [])}



    def merged_vector(source_tags) -> dict:
        """genre key -> weight (adding up to 1) of an artist, merged from the vectors of its sources (source -> cleaned tags) with their SOURCE_TRUST
        a source without tags doesn't count, so a single source with tags gets all the weight; genres several sources agree on add up"""
        merged  = {}
        sources = GenreUtils.sources(source_tags)
        for source, tags in sources.items():
            if source.endswith(SECONDARY_SUFFIX):
                if source[:-len(SECONDARY_SUFFIX)] in sources:
                    continue # (merged with its main source)
                source, tags, secondary = source[:-len(SECONDARY_SUFFIX)], [], tags
            else:
                secondary = sources.get(source + SECONDARY_SUFFIX)
            trust = SOURCE_TRUST.get(source, 1.0)
            for key, weight in GenreUtils.artist_vector(tags, secondary=secondary).items():
                merged[key] = merged.get(key, 0) + trust * weight
        total = sum(merged.values())
        return {key: w / total for key, w in merged.items()} if total else {}



    def only_sources(source_tags, enabled) -> dict:
        """the tags of the enabled sources only (secondary genres belong to their main source), all of them if enabled is None"""
        sources = GenreUtils.sources(source_tags)
        if enabled is None:
            return dict(sources)
        base = lambda s: s[:-len(SECONDARY_SUFFIX)] if s.endswith(SECONDARY_SUFFIX) else s
        return {source: tags for source, tags in sources.items() if base(source) in enabled}



    def entity_vector(release_tags, artist_tags, mode: str = DEFAULT_ENTITY_MODE) -> dict:
        """genre key -> weight (adding up to 1) of a scrobble's release and artist (both: source -> cleaned tags, or None), see DEFAULT_ENTITY_MODE"""
        artist = GenreUtils.merged_vector(artist_tags or {})
        if mode == "artist":
            return artist
        release = GenreUtils.merged_vector(release_tags or {})
        if not release:
            return artist
        if mode != "mix" or not artist:
            return release
        mixed = {key: RELEASE_MIX * w for key, w in release.items()}
        for key, w in artist.items():
            mixed[key] = mixed.get(key, 0) + (1 - RELEASE_MIX) * w
        return mixed



    def add_spellings(spellings: dict, source_tags, vector: dict, amount: float) -> None:
        """adds amount × genre weight to spellings[key][tag] for each tag spelling of the artist's genres"""
        for tags in GenreUtils.sources(source_tags).values():
            for tag in tags:
                key = GenreUtils.normalise_tag(tag)
                if key in vector:
                    options = spellings.setdefault(key, {})
                    options[tag] = options.get(tag, 0) + amount * vector[key]



    def shown_names(spellings: dict) -> dict:
        """genre key -> fixed name of GENRE_NAMES, else the most used spelling (the alphabetically first on ties)"""
        return {key: GenreUtils.shown_name(key) or max(sorted(options), key=lambda s: options[s]) for key, options in spellings.items()}



    def user_genre_shares(artist_plays: dict, artist_tags: dict) -> tuple[dict, int, int, dict]:
        """(genre key -> share of the user's tagged plays (adding up to 1), tagged plays, all plays, genre key -> shown spelling)
        artist_plays: artist_key -> plays, artist_tags: artist_key -> cleaned tags (a list, or source -> list) ordered by relevance (missing or empty: untagged)
        each play counts once in total, split across the artist's genres, untagged artists are left out of the shares"""
        plays_per_genre = {}
        spellings       = {}
        tagged = total  = 0
        for artist_key, plays in artist_plays.items():
            total += plays
            tags   = artist_tags.get(artist_key) or []
            vector = GenreUtils.merged_vector(tags)
            if not vector or plays <= 0:
                continue
            tagged += plays
            for key, weight in vector.items():
                plays_per_genre[key] = plays_per_genre.get(key, 0) + plays * weight
            GenreUtils.add_spellings(spellings, tags, vector, plays)
        shares = {key: p / tagged for key, p in plays_per_genre.items()} if tagged else {}
        return shares, tagged, total, GenreUtils.shown_names(spellings)



    def user_genre_counts(artist_plays: dict, artist_tags: dict) -> tuple[list[tuple], int, dict]:
        """([(genre key, plays, artists)] sorted by plays (ties alphabetically), number of tagged artists, genre key -> shown spelling)
        genres of an artist: the genres of its merged vector, each gets all of the artist's plays (plays of artists with this genre)"""
        genres    = {}
        spellings = {}
        tagged    = 0
        for artist_key, plays in artist_plays.items():
            tags   = artist_tags.get(artist_key) or []
            vector = GenreUtils.merged_vector(tags)
            if not vector:
                continue
            tagged += 1
            for key in vector:
                p, a = genres.get(key, (0, 0))
                genres[key] = (p + plays, a + 1)
            GenreUtils.add_spellings(spellings, tags, vector, plays)
        result = sorted(((key, p, a) for key, (p, a) in genres.items()), key=lambda x: (-x[1], x[0]))
        return result, tagged, GenreUtils.shown_names(spellings)



    def genre_overlap(shares1: dict, shares2: dict) -> float:
        """sum of the smaller share per genre: 1 for the same genre mix, 0 for no genre in common"""
        return float(sum(min(share, shares2[key]) for key, share in shares1.items() if key in shares2))



    def shared_genres(shares1: dict, shares2: dict, score, min_share: float = 0) -> list[tuple]:
        """(genre key, share1, share2) of the genres both have at least min_share of, ranked by score(share1, share2) (ties alphabetically)"""
        shared = [(key, share, shares2[key]) for key, share in shares1.items() if key in shares2 and share >= min_share and shares2[key] >= min_share]
        return sorted(shared, key=lambda x: (-score(x[1], x[2]), x[0]))



    #########################################################################################################
    ##                                     weekly genres (noodles)                                         ##
    #########################################################################################################


    def weekly_genre_plays(rows, vectors: dict, weeks: int) -> list[dict]:
        """per week: {"plays": genre key -> plays, "tagged": plays with genres, "total": all plays}
        rows: (week index, entity, plays), vectors: entity -> genre vector (adding up to 1, missing or empty: untagged)
        each play counts once in total, split across the entity's genres (rows of weeks outside 0..weeks-1 are left out)"""
        result = [{"plays": {}, "tagged": 0, "total": 0} for _ in range(weeks)]
        for week, entity, plays in rows:
            if not 0 <= week < weeks or plays <= 0:
                continue
            data = result[week]
            data["total"] += plays
            vector = vectors.get(entity)
            if not vector:
                continue
            data["tagged"] += plays
            for key, weight in vector.items():
                data["plays"][key] = data["plays"].get(key, 0) + plays * weight
        return result



    def weekly_ranking(week_plays: dict, top: int, min_plays: float = 1.0) -> list[tuple]:
        """[(genre key, plays)] of one week: the top genres with at least min_plays, most plays first (ties alphabetically)"""
        ranked = sorted(((key, plays) for key, plays in week_plays.items() if round(plays, 9) >= min_plays), key=lambda x: (-round(x[1], 9), x[0]))
        return ranked[:top]



    def noodle_lines(rankings: list[list[tuple]]) -> list[tuple]:
        """the lines of a noodle chart: (genre key, [(week index, rank index), ...]) for each run of neighbouring weeks a genre is in the ranking
        (a genre that drops out and comes back gets a new line), ordered by first week, then rank"""
        lines = []
        open_lines = {} # genre key -> its line of the previous week
        for week, ranking in enumerate(rankings):
            current = {}
            for rank, (key, _) in enumerate(ranking):
                line = open_lines.get(key)
                if line is None:
                    line = (key, [])
                    lines.append(line)
                line[1].append((week, rank))
                current[key] = line
            open_lines = current
        return sorted(lines, key=lambda line: line[1][0])

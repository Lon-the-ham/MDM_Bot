import re
import sqlite3

from cogs.music.core.utl_caches       import CacheUtils          as utl_ca
from cogs.music.core.utl_genres       import GenreUtils          as utl_ge
from cogs.music.core.utl_genres       import SECONDARY_SUFFIX, SOURCE_TRUST
from cogs.music.core.utl_music        import MusicUtils          as utl_m
from cogs.music.core.utl_music_info   import MusicInfoUtils      as utl_mi
from cogs.music.core.utl_scrobbles    import ScrobbleUtils       as utl_sc
from cogs.music.core.utl_scrobbles    import FIRST_YEAR
from cogs.music.external.utl_metallum import MetallumUtils       as utl_ma
from cogs.utils.utl_simple            import SimpleUtils         as utl_s
from cogs.utils.utl_time              import TimeUtils           as utl_tm
from cogs.utils.utl_time              import TIMEFRAMES, TIMEFRAME_NAMES
from cogs.utils.utl_trans             import TransformationUtils as utl_t

# GENRE DATA from the scrobble database: genre tags of artists and releases per source, genre searches, sources a user wants
# (the genre math without database access is in utl_genres)

MIN_GENRE_LENGTH = 3   # letters and digits a searched genre needs (shorter ones would match almost every tag; every alias is longer, e.g. 'rnb')
LOW_COVERAGE     = 0.5 # below this share of scrobbles with genres the image notes that the background info fetch fills the gaps

# source names in arguments -> source keys of utl_genres, and their shown names
SOURCE_WORDS = {"rym": "rym", "rateyourmusic": "rym", "mb": "musicbrainz", "musicbrainz": "musicbrainz", "spotify": "spotify", "spoofy": "spotify", "sp": "spotify",
                "lfm": "lastfm", "lastfm": "lastfm", "fm": "lastfm", "ma": "metallum", "metallum": "metallum", "metalarchives": "metallum"}
SOURCE_LIST  = "`rym`, `mb`, `spotify`, `lfm` and/or `ma`" # (for the error messages)
# tag settings (-tagsettings) that switch a source on or off for a user's noodles: on unless set to 'off' (-1)
SOURCE_SETTINGS = {"rym": "rym_genretags", "musicbrainz": "musicbrainz_tags", "spotify": "spotify_genretags", "lastfm": "lastfm_tags", "metallum": "metallum_tags"}
MODE_WORDS   = {"release": "release", "releases": "release", "album": "release", "albums": "release",
                "artist": "artist", "artists": "artist", "mix": "mix", "mixed": "mix"}



class GenreDataUtils():

    #########################################################################################################
    ##                                              genre tags                                             ##
    #########################################################################################################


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
        clean  = GenreDataUtils.tag_cleaner()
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
            for placeholders, chunk in utl_m.name_chunks(artist_keys):
                yield from curFm.execute(f"SELECT {GenreDataUtils.ARTIST_TAG_COLUMNS} FROM info_artists WHERE artist_key IN ({placeholders})", chunk).fetchall()
        return GenreDataUtils.artist_tags_of_rows(rows(), fallback_names)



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
        clean  = GenreDataUtils.tag_cleaner()
        names  = fallback_names or {}
        result = {}
        for placeholders, chunk in utl_m.name_chunks(list(wanted)):
            rows  = curFm.execute(f"SELECT artist_key, album_key, artist_full, rym_tags_1, mb_tags, NULL, lfm_tags, rym_tags_2 FROM info_releases WHERE artist_key IN ({placeholders})", chunk).fetchall()
            for artist_key, album_key, artist_full, *tags in rows:
                artist_key, album_key = str(artist_key), str(album_key)
                if album_key not in wanted[artist_key]:
                    continue
                found  = clean(artist_full or names.get(artist_key), *tags[:4], rym_secondary=tags[4])
                merged = result.setdefault((artist_key, album_key), {source: [] for source in found})
                for source, kept in found.items():
                    merged[source] = list(dict.fromkeys(merged[source] + kept))
        return result



    def all_artist_tags() -> dict:
        """artist_key -> {source: cleaned tags} of all artists in info_artists (like artist_genre_sources)"""
        curFm = utl_m.fm_connection().cursor()
        return GenreDataUtils.artist_tags_of_rows(curFm.execute(f"SELECT {GenreDataUtils.ARTIST_TAG_COLUMNS} FROM info_artists WHERE artist_key != ''"))



    #########################################################################################################
    ##                                             genre search                                            ##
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



    def genre_pieces(genre_text: str) -> list[str]:
        """the genres of a text, separated by commas or semicolons (empty ones left out)"""
        return [g.strip() for g in genre_text.replace(";", ",").split(",") if utl_ge.normalise_tag(g, False)]



    def too_short(genre: str) -> bool:
        """whether a searched genre has fewer than MIN_GENRE_LENGTH letters and digits"""
        return len(utl_ge.normalise_tag(genre, False)) < MIN_GENRE_LENGTH



    def genre_search(genre_text: str) -> list[set]:
        """search keys (utl_genres.search_keys) of each genre of a text, several genres separated by commas or semicolons
        (too short ones left out: the commands answer with genre_problem before, this keeps a short one from matching every tag anyway)"""
        return [utl_ge.search_keys(g) for g in GenreDataUtils.genre_pieces(genre_text) if not GenreDataUtils.too_short(g)]



    def genre_problem(genre_text: str):
        """the answer if the genre text can't be searched (nothing given, a genre too short), else None"""
        pieces = GenreDataUtils.genre_pieces(genre_text)
        if not pieces:
            return "Please specify a genre." if not genre_text.strip() else "Could not make sense of this genre."
        years = [w.removeprefix("--") for w in genre_text.split() if len(w.removeprefix("--")) == 4 and w.removeprefix("--").isdecimal()]
        if years: # (a year the timeframe options didn't take: outside the scrobble years, or within the genre words)
            return f"`{years[0]}` isn't a genre, and only years from {FIRST_YEAR} to now can be given as timeframe (as first or last word)."
        short = [g for g in pieces if GenreDataUtils.too_short(g)]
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



    def genre_artist_keys(genres: list[set]) -> set:
        """artist keys of all artists in the database with tags that contain each of the genres (same matching as genre_matching_artists)
        from the genre tag index if the host setting 'genre caches' is on and it is built (see utl_caches), else from info_artists"""
        cached = utl_ca.genre_index_keys(genres)
        if cached is not None:
            return cached
        return GenreDataUtils.genre_matching_keys(GenreDataUtils.all_artist_tags(), genres)



    #########################################################################################################
    ##                                         sources and weights                                         ##
    #########################################################################################################


    def parse_sources(text: str) -> set:
        sources = set()
        for word in re.split(r"[,+/&\s]+", text):
            word = utl_s.alphanum(word)
            if not word:
                continue
            if word not in SOURCE_WORDS:
                raise ValueError(f"Unknown source `{utl_s.shorten(word, 30)}`. Use {SOURCE_LIST}, e.g. `src:rym,mb`.")
            sources.add(SOURCE_WORDS[word])
        if not sources:
            raise ValueError(f"`src` needs at least one source: {SOURCE_LIST}, e.g. `src:rym,mb`.")
        return sources



    def user_sources(user_id: int) -> set:
        """sources of a user's own tag settings (-tagsettings): all except those set to 'off', all of them without own settings"""
        try:
            settings = utl_m.get_tag_settings(user_id, True)
        except sqlite3.Error:
            return set(SOURCE_TRUST)
        sources = {source for source, setting in SOURCE_SETTINGS.items() if settings.get(setting, 1) != -1}
        return sources or set(SOURCE_TRUST)



    def entity_vectors(rows, sources: set, mode: str) -> tuple[dict, dict]:
        """(entity (artist_key, album_key) -> genre vector, genre key -> shown name) of rows (artist_key, album_key, artist name, plays)
        the genres of each release (or of its artist, see utl_genres.ENTITY modes) from the given sources, spellings weighted by the plays
        (also for the genre wheel)"""
        names    = {}
        entities = {}
        for artist_key, album_key, artist_full, count in rows:
            artist_key, album_key = str(artist_key or ""), str(album_key or "")
            names.setdefault(artist_key, str(artist_full or ""))
            entities[(artist_key, album_key)] = entities.get((artist_key, album_key), 0) + count

        artist_tags  = GenreDataUtils.artist_genre_sources(list(names), names) # (own name of the last.fm rule: the stored name as in -g and -t, else the scrobbled one)
        release_tags = GenreDataUtils.release_genre_sources(list(entities), names) if mode != "artist" else {}
        vectors   = {}
        spellings = {}
        for entity, plays in entities.items():
            release = utl_ge.only_sources(release_tags.get(entity) or {}, sources)
            artist  = utl_ge.only_sources(artist_tags.get(entity[0]) or {}, sources)
            vector  = utl_ge.entity_vector(release, artist, mode)
            if vector:
                vectors[entity] = vector
                utl_ge.add_spellings(spellings, {**{f"a_{s}": t for s, t in artist.items()}, **{f"r_{s}": t for s, t in release.items()}}, vector, plays)
        return vectors, utl_ge.shown_names(spellings)

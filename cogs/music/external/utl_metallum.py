import csv
import io
import json
import os
import re
import sqlite3
import urllib.parse
import zipfile

from cogs.music.core.utl_music import MusicUtils          as utl_m
from cogs.utils.utl_general    import GeneralUtils        as utl_g
from cogs.utils.utl_geo        import GeoUtils            as utl_geo
from cogs.utils.utl_simple     import SimpleUtils         as utl_s
from cogs.utils.utl_trans      import TransformationUtils as utl_t

# ENCYCLOPAEDIA METALLUM (METAL ARCHIVES) DATA (plan: other/plans/metallum_plan.md)
# the MA bands and releases in their own database (metallum.db, not backed up: it can be imported again), filled from a CSV dump (host command
# '-hostsetting metallum import <path>') and later from the pages -ma scrapes; the scrobbled artists are matched to MA bands and get the genre tags
# (info_artists.ma_tags, the tag source 'metallum') and the release types of their albums (info_releases.ma_release_type, ma_year) copied into fm.db,
# so the commands don't read metallum.db themselves (except for -ma and the band photos)
# matching: the MA link of the artist's MusicBrainz page, else the name if the artist already has a metal tag of another source
# (one MA band of that name, or exactly one of them from the artist's country), else the same with the names of its artist aliases, else none; manual matches stay

MA_DB          = 'databases/music/metallum.db'
MA_TABLES      = [
    "ma_bands    (ma_id integer, name text, name_key text, aka text, country text, location text, status text, formed text, years_active text, genre text, themes text, label text, photo_url text, lineup text, similar text, source text, band_updated integer, lineup_updated integer, similar_updated integer, link text)",
    "ma_releases (ma_id integer, release_id integer, name text, album_key text, type text, year integer, review_count integer, review_average integer, source text, utc_timestamp integer, link text)",
]
MA_INDEXES     = [
    "CREATE INDEX IF NOT EXISTS ma_bands_id       ON ma_bands (ma_id)",
    "CREATE INDEX IF NOT EXISTS ma_bands_name     ON ma_bands (name_key)",
    "CREATE INDEX IF NOT EXISTS ma_releases_band  ON ma_releases (ma_id, album_key)",
]
DUMP_FILES     = {"bands": "metal_bands.csv", "releases": "all_bands_discography.csv"} # (the dump's label files aren't used)
DUMP_BATCH     = 5000
MAX_ID         = 2**62 # (larger "IDs" are broken rows of the dump, sqlite takes at most 2**63 - 1)
MA_TAG_LIMIT   = 5 # tags per band (as GENRE_TAGS_PER_SOURCE of utl_genres)
METAL_WORD     = "metal" # a name match needs a tag of another source containing this
DATA_SETTING   = "metallum data" # host switch (default on): off leaves the saved MA data out of the tags (also the import and matching still work)
MA_LINK        = re.compile(r"metal-archives\.com/bands?/[^/?#]*/(\d+)", re.IGNORECASE)
# last words that make a part of a genre a genre of its own ('Heavy/Thrash Metal': 'heavy' isn't, it gets 'metal' of the next part)
GENRE_NOUNS    = {"metal", "rock", "punk", "hardcore", "grindcore", "grind", "crust", "noise", "ambient", "electronica", "electronic", "pop", "jazz", "blues",
                  "wave", "music", "synthpop", "drone", "industrial", "darkwave", "shoegaze", "neofolk", "roll"} # (not 'folk': 'Folk/Black Metal' is folk metal)
YEAR_RANGE     = re.compile(r"(\d{4}|\?)\s*(-\s*(\d{4}|\?|present))?", re.IGNORECASE) # (one part of a lineup row's years)
# release types (lower case): several releases with the same album key (a demo and a full-length of the same name): the first type of this order
TYPE_ORDER     = ["full-length", "ep", "live album", "compilation", "split", "single", "demo", "boxed set", "collaboration", "video", "split video", "unknown type"]



class MetallumUtils():

    #########################################################################################################
    ##                                          database                                                   ##
    #########################################################################################################


    def connection():
        return sqlite3.connect(MA_DB, timeout=30)



    def create_database() -> None:
        utl_g.create_database(MA_DB, MA_TABLES, MA_INDEXES)
        # (links of the pages: added after the first version)
        utl_g.add_missing_columns(MA_DB, "ma_bands", ["link text"])
        utl_g.add_missing_columns(MA_DB, "ma_releases", ["link text"])



    def has_bands() -> bool:
        """whether MA bands were imported or saved"""
        if not os.path.isfile(MA_DB):
            return False
        try:
            con = MetallumUtils.connection()
            found = con.execute("SELECT 1 FROM ma_bands LIMIT 1").fetchone() is not None
            con.close()
            return found
        except sqlite3.Error:
            return False



    def data_enabled() -> bool:
        """host switch 'metallum data' (default on): whether the saved MA tags are used"""
        return str(utl_g.get_host_setting(DATA_SETTING, "on") or "on").lower() != "off"



    #########################################################################################################
    ##                                       genres, types, links                                          ##
    #########################################################################################################


    def genre_tags(genre: str, limit: int = MA_TAG_LIMIT) -> list[str]:
        """tags of MA's genre string, lower case: eras ('(early)', '(later)', '(1990-1995)', split at ';') the latest first,
        within one split at ',' and '/', a part without a genre noun gets the last word of the next part with two or more words
        ('Atmospheric Black/Folk Metal' -> 'atmospheric black metal', 'folk metal'), 'X with Y influences' -> X, Y"""
        tags = []
        eras = [re.sub(r"\([^)]*\)", " ", era) for era in str(genre or "").split(";")]
        for era in reversed(eras):
            era = re.sub(r"\s+with\s+", ",", era, flags=re.IGNORECASE)
            era = re.sub(r"\s+influences?\b", " ", era, flags=re.IGNORECASE)
            for group in era.split(","):
                parts = [' '.join(part.split()).lower() for part in group.split("/")]
                parts = [part for part in parts if part]
                for i, part in enumerate(parts):
                    last = part.split()[-1]
                    if last not in GENRE_NOUNS and not last.endswith("core"):
                        noun = next((p.split()[-1] for p in parts[i + 1:] if len(p.split()) > 1), None)
                        if noun is not None and (noun in GENRE_NOUNS or noun.endswith("core")):
                            part = f"{part} {noun}"
                    tags.append(part)
        return list(dict.fromkeys(tags))[:limit]



    def release_type(text: str) -> str:
        return ' '.join(str(text or "").split()).lower()



    def type_rank(release_type: str) -> int:
        return TYPE_ORDER.index(release_type) if release_type in TYPE_ORDER else len(TYPE_ORDER)



    def year(text):
        value = str(text or "").strip()
        return int(value) if value.isdecimal() and 1000 < int(value) < 3000 else None



    def reviews(text: str) -> tuple:
        """(count, average percent) of the dump's review column ('No Reviews', '3 (77%)'), (0, None) without"""
        found = re.match(r"\s*(\d+)\s*\((\d+)%\)", str(text or ""))
        return (int(found.group(1)), int(found.group(2))) if found else (0, None)



    def ma_id_of_link(url: str):
        """MA band ID of a band page link (https://www.metal-archives.com/bands/Metallica/125), None if it isn't one"""
        found = MA_LINK.search(str(url or ""))
        return int(found.group(1)) if found else None



    def ma_id_of_relations(relations: list):
        """MA band ID of the url relations of a MusicBrainz artist page (also the saved band pages), None without such a link"""
        for relation in relations or []:
            ma_id = MetallumUtils.ma_id_of_link(((relation or {}).get("url") or {}).get("resource", ""))
            if ma_id is not None:
                return ma_id
        return None



    def name_key(name: str) -> str:
        """compared name: the artist key without the bot's name aliases"""
        return utl_m.compact_name(name, "artist")



    def retranslate_keys() -> int:
        """applies the current letter rules (utl_trans, e.g. after they were extended) to the saved name keys of metallum.db (band names, release names),
        as ScrobbleUtils.retranslate_alias_tables does for the aliases; nothing if there is no metallum.db, returns the number of changed rows"""
        if not os.path.exists(MA_DB):
            return 0
        conMa   = MetallumUtils.connection()
        changed = 0
        try:
            for table, column in [("ma_bands", "name_key"), ("ma_releases", "album_key")]:
                for (key,) in conMa.execute(f"SELECT DISTINCT {column} FROM {table}").fetchall():
                    new = utl_t.diacritic_uppercase_translation(str(key or ""))
                    if key is not None and new != key:
                        changed += conMa.execute(f"UPDATE {table} SET {column} = ? WHERE {column} = ?", (new, key)).rowcount
            conMa.commit()
        except Exception:
            conMa.rollback()
            raise
        finally:
            conMa.close()
        return changed



    #########################################################################################################
    ##                                           dump import                                               ##
    #########################################################################################################


    def dump_rows(path: str, kind: str):
        """rows (dicts) of a dump file, path: the dump's zip file or the folder of its CSV files"""
        name = DUMP_FILES[kind]
        csv.field_size_limit(10**8)
        if zipfile.is_zipfile(path):
            with zipfile.ZipFile(path) as archive:
                member = next((m for m in archive.namelist() if m.replace("\\", "/").rsplit("/", 1)[-1] == name), None)
                if member is None:
                    raise FileNotFoundError(f"{name} isn't in the zip file")
                with archive.open(member) as raw:
                    yield from csv.DictReader(io.TextIOWrapper(raw, encoding="utf-8", newline=""))
            return
        file_path = os.path.join(path, name)
        if not os.path.isfile(file_path):
            raise FileNotFoundError(f"{name} isn't in the folder")
        with open(file_path, encoding="utf-8", newline="") as file:
            yield from csv.DictReader(file)



    def import_dump(path: str) -> dict:
        """imports the dump's bands and releases (source 'dump') into metallum.db: earlier dump rows are replaced, bands saved from scraped pages
        (source 'page') keep their data and releases, returns counts {'bands', 'releases', 'kept'}"""
        if not os.path.exists(path):
            raise FileNotFoundError("no such file or folder")
        MetallumUtils.create_database()
        con = MetallumUtils.connection()
        cur = con.cursor()
        scraped = {int(i) for (i,) in cur.execute("SELECT ma_id FROM ma_bands WHERE source = 'page'").fetchall()}
        cur.execute("DELETE FROM ma_bands WHERE source = 'dump'")
        cur.execute("DELETE FROM ma_releases WHERE source = 'dump'")

        counts, seen, batch = {"bands": 0, "releases": 0, "kept": len(scraped)}, set(), []
        def flush(query: str):
            cur.executemany(query, batch)
            batch.clear()

        band_query = "INSERT INTO ma_bands (ma_id, name, name_key, country, status, genre, photo_url, link, source, band_updated, lineup_updated, similar_updated) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'dump', 0, 0, 0)"
        for row in MetallumUtils.dump_rows(path, "bands"):
            ma_id = utl_s.force_integer(row.get("Band ID"))
            if not 0 < ma_id < MAX_ID or ma_id in seen or ma_id in scraped: # (the dump repeats some bands)
                continue
            seen.add(ma_id)
            name = str(row.get("Name") or "").strip()
            batch.append((ma_id, name, MetallumUtils.name_key(name), str(row.get("Country") or "").strip(), str(row.get("Status") or "").strip(),
                          str(row.get("Genre") or "").strip(), str(row.get("Photo_URL") or "").strip(),
                          str(row.get("URL") or "").strip() if MetallumUtils.ma_id_of_link(row.get("URL")) == ma_id else "")) # (only a real band page link)
            counts["bands"] += 1
            if len(batch) >= DUMP_BATCH:
                flush(band_query)
        flush(band_query)

        release_query = "INSERT INTO ma_releases (ma_id, release_id, name, album_key, type, year, review_count, review_average, source, utc_timestamp) VALUES (?, NULL, ?, ?, ?, ?, ?, ?, 'dump', 0)"
        for row in MetallumUtils.dump_rows(path, "releases"):
            ma_id = utl_s.force_integer(row.get("Band ID"))
            if not 0 < ma_id < MAX_ID or ma_id in scraped:
                continue
            name = str(row.get("Album Name") or "").strip()
            batch.append((ma_id, name, utl_m.album_key(name), MetallumUtils.release_type(row.get("Type")), MetallumUtils.year(row.get("Year")), *MetallumUtils.reviews(row.get("Reviews"))))
            counts["releases"] += 1
            if len(batch) >= DUMP_BATCH:
                flush(release_query)
        flush(release_query)
        con.commit()
        con.close()
        return counts



    #########################################################################################################
    ##                                     matching the scrobbled artists                                  ##
    #########################################################################################################


    def has_metal_tag(*tag_texts) -> bool:
        return any(METAL_WORD in tag for text in tag_texts for tag in utl_m.split_tags(text))



    def country_code(name: str) -> str:
        """ISO code of a country name or code, '' if it isn't one (e.g. a city as MusicBrainz area)"""
        code = utl_geo.isocode(str(name or "")) if str(name or "").strip() else ""
        return "" if code == "ERROR" else code



    def choose_band(candidates: list, artist_codes: list):
        """(ma_id, how) of the MA bands with the artist's name [(ma_id, country code)]: the only one ('name'), or the only one from the artist's country
        (the first known of its country codes: MusicBrainz area, saved band page) ('country'), None if not clear"""
        if len(candidates) == 1:
            return candidates[0][0], "name"
        code = next((c for c in artist_codes if c), "")
        same = [ma_id for ma_id, band_code in candidates if code and band_code == code]
        return (same[0], "country") if len(same) == 1 else None



    def match_artists() -> dict:
        """matches the artists of info_artists to MA bands and saves ma_id, ma_match, ma_tags (and ma_tags_updated when they change),
        then the release types of their albums (fill_release_types); returns counts {'mb', 'name', 'country', 'manual', 'none', 'changed'}"""
        counts = {"mb": 0, "name": 0, "country": 0, "manual": 0, "none": 0, "changed": 0}
        if not os.path.isfile(MA_DB):
            return counts

        # MA bands: name key -> [(ma_id, country code)], the same for the official names of artist aliases, ma_id -> genre
        conMa   = MetallumUtils.connection()
        conFm   = utl_m.fm_connection()
        curFm   = conFm.cursor()
        aliases = dict(curFm.execute("SELECT artist_alias, artist_key FROM namealias_artists").fetchall())
        codes  = {} # (country name -> code, each looked up once)
        def code(name: str) -> str:
            if name not in codes:
                codes[name] = MetallumUtils.country_code(name)
            return codes[name]
        by_name, by_alias, genres = {}, {}, {}
        for ma_id, key, country, genre in conMa.execute("SELECT ma_id, name_key, country, genre FROM ma_bands"):
            if key:
                by_name.setdefault(str(key), []).append((int(ma_id), code(country)))
                if key in aliases:
                    by_alias.setdefault(str(aliases[key]), []).append((int(ma_id), code(country)))
            genres[int(ma_id)] = genre or ""
        conMa.close()
        if not genres:
            conFm.close()
            return counts

        # saved MusicBrainz pages: mbid -> (linked MA band, country)
        pages = {}
        for mbid, page in curFm.execute("SELECT mbid, page FROM info_bands WHERE page IS NOT NULL AND page != ''"):
            try:
                found = json.loads(page)
            except ValueError:
                continue
            pages[str(mbid)] = (MetallumUtils.ma_id_of_relations(found.get("relations")), str(found.get("country") or ""))

        # each artist: kept match, else link, else name, else its aliases
        now, updates, matched = utl_s.utcnow(), [], {}
        rows = curFm.execute("SELECT rowid, artist_key, rym_tags, mb_tags, spotify_tags, lfm_tags, mb_area, mbid, ma_id, ma_match, ma_tags FROM info_artists WHERE artist_key != ''").fetchall()
        for rowid, artist_key, rym, mb, spotify, lfm, area, mbid, old_id, old_how, old_tags in rows:
            page_id, page_country = pages.get(str(mbid or ""), (None, ""))
            if old_how in ["manual", "mb"] and old_id: # (set by a host or by the MusicBrainz lookup, see save_musicbrainz_link)
                found = (int(old_id), old_how)
            elif page_id is not None:
                found = (page_id, "mb")
            elif MetallumUtils.has_metal_tag(rym, mb, spotify, lfm):
                countries = [code(area or ""), code(page_country)]
                found     = next(filter(None, (MetallumUtils.choose_band(bands.get(str(artist_key), []), countries) for bands in [by_name, by_alias])), None)
            else:
                found = None
            ma_id, how = found if found else (None, None)
            tags = ';'.join(MetallumUtils.genre_tags(genres.get(ma_id, ""))) if ma_id else None
            counts[how or "none"] += 1
            if ma_id:
                matched[str(artist_key)] = ma_id
            if (old_id or None, old_how or None, old_tags or None) != (ma_id, how, tags or None):
                updates.append((ma_id, how, tags or None, now, rowid))
        if updates:
            curFm.executemany("UPDATE info_artists SET ma_id = ?, ma_match = ?, ma_tags = ?, ma_tags_updated = ? WHERE rowid = ?", updates)
            conFm.commit()
            utl_m.artist_tags_changed()
        counts["changed"] = len(updates)
        counts["releases"] = MetallumUtils.fill_release_types(conFm, matched)
        conFm.close()
        return counts



    def fill_release_types(conFm, matched: dict, clear_unmatched: bool = True) -> int:
        """saves ma_release_type and ma_year of the info_releases rows of the matched artists (artist_key -> ma_id) whose album key is one of the band's
        releases (several of one key: the first type of TYPE_ORDER), clears them of rows without (any more); returns the number of changed rows
        clear_unmatched: also clears the types of all artists not in matched (False: matched are only some of the artists, e.g. one band's)"""
        curFm, now, updates = conFm.cursor(), utl_s.utcnow(), []
        conMa = MetallumUtils.connection()
        names = {} # (artist key, album key) -> its aliases (the MA data has the keys of the original names)
        for artist_key, alias, album_key in curFm.execute("SELECT artist_key, album_alias, album_key FROM namealias_releases").fetchall():
            names.setdefault((artist_key, album_key), []).append(alias)
        for placeholders, chunk in utl_m.name_chunks(list(matched)):
            ids      = sorted({matched[key] for key in chunk})
            releases = {} # ma_id -> album_key -> (type, year)
            for ma_id, album_key, release_type, year in conMa.execute(f"SELECT ma_id, album_key, type, year FROM ma_releases WHERE ma_id IN ({','.join('?' for _ in ids)})", ids):
                best = releases.setdefault(int(ma_id), {}).get(album_key)
                if best is None or MetallumUtils.type_rank(release_type) < MetallumUtils.type_rank(best[0]):
                    releases[int(ma_id)][album_key] = (release_type, year)
            for rowid, artist_key, album_key, old_type, old_year in curFm.execute(f"SELECT rowid, artist_key, album_key, ma_release_type, ma_year FROM info_releases WHERE artist_key IN ({placeholders})", chunk).fetchall():
                band = releases.get(matched[str(artist_key)], {})
                new_type, new_year = next((band[key] for key in [album_key, *names.get((artist_key, album_key), [])] if key in band), (None, None))
                if (old_type or None, old_year or None) != (new_type or None, new_year or None):
                    updates.append((new_type, new_year, now, rowid))
        conMa.close()
        # rows of artists that aren't matched (any more)
        for rowid, artist_key in (curFm.execute("SELECT rowid, artist_key FROM info_releases WHERE ma_release_type IS NOT NULL").fetchall() if clear_unmatched else []):
            if str(artist_key) not in matched:
                updates.append((None, None, now, rowid))
        if updates:
            curFm.executemany("UPDATE info_releases SET ma_release_type = ?, ma_year = ?, ma_release_type_updated = ? WHERE rowid = ?", updates)
            conFm.commit()
        return len(updates)



    def save_musicbrainz_link(artist_key: str, relations: list) -> None:
        """the MA band of an artist's MusicBrainz page (its url relations): saved as match 'mb' (manual matches stay), the tags follow with the next matching"""
        ma_id = MetallumUtils.ma_id_of_relations(relations)
        if ma_id is None or not artist_key:
            return
        try:
            conFm = utl_m.fm_connection()
            conFm.execute("UPDATE info_artists SET ma_id = ?, ma_match = 'mb' WHERE artist_key = ? AND COALESCE(ma_match, '') != 'manual' AND (COALESCE(ma_id, 0) != ? OR COALESCE(ma_match, '') != 'mb')",
                          (ma_id, artist_key, ma_id))
            conFm.commit()
        except Exception as e:
            utl_s.debug(f"Error while saving the Metal Archives link of {artist_key}: {e}")



    #########################################################################################################
    ##                                 lineups, saved pages of -ma                                         ##
    #########################################################################################################


    def years_text(text: str) -> bool:
        """whether a text in parentheses of a lineup row is years ('1983-present', '1986, 1992', '?-1990'), not a role detail ('lead')"""
        parts = [p.strip() for p in str(text).split(",")]
        return bool(parts) and all(YEAR_RANGE.fullmatch(p) for p in parts)



    def parse_years(text: str) -> list:
        """[[start, end]] of a lineup row's years, end None for 'present', an unknown ('?') side as the known one, both unknown left out"""
        result = []
        for part in str(text).split(","):
            found = YEAR_RANGE.fullmatch(part.strip())
            if not found:
                continue
            start, end = found.group(1), found.group(3) if found.group(2) else found.group(1)
            start = int(start) if start.isdecimal() else None
            end   = None if end == "present" else (int(end) if end.isdecimal() else "?")
            if start is None and end in [None, "?"]:
                continue
            if start is None:
                start = end
            if end == "?":
                end = start
            result.append([start, end])
        return result



    def split_roles(text: str) -> list[str]:
        """roles of a text, separated by commas outside parentheses: 'Guitars (lead, rhythm), Vocals' -> ['Guitars (lead, rhythm)', 'Vocals']"""
        roles, depth, current = [], 0, ""
        for c in str(text):
            depth += (c == "(") - (c == ")")
            if c == "," and depth == 0:
                roles.append(current)
                current = ""
            else:
                current += c
        roles.append(current)
        return [' '.join(r.split()) for r in roles if r.strip(" ,")]



    def role_stints(text: str, live: bool = False) -> list[dict]:
        """stints [{'roles', 'years', 'live'}] of a lineup row's role text: each group of roles ends with its years in parentheses,
        'Guitars (lead), Vocals (backing) (1983-present)' -> one stint, 'Drums (1981-1982), Guitars (1983)' -> two"""
        stints, start = [], 0
        for found in re.finditer(r"\(([^()]*)\)", str(text)):
            if MetallumUtils.years_text(found.group(1)):
                stints.append({"roles": MetallumUtils.split_roles(text[start:found.start()]), "years": MetallumUtils.parse_years(found.group(1)), "live": live})
                start = found.end()
        rest = MetallumUtils.split_roles(str(text)[start:])
        if rest: # (roles without years)
            stints.append({"roles": rest, "years": [], "live": live})
        return stints



    def link_id(url: str, kind: str):
        """MA ID at the end of a link of the kind ('bands', 'artists', 'albums'), None if it isn't one"""
        found = re.search(rf"metal-archives\.com/{kind}/(?:[^?#]*/)?(\d+)/?(?:[?#].*)?$", str(url or ""), re.IGNORECASE)
        return int(found.group(1)) if found else None



    def saved_band(ma_id) -> dict:
        """the saved row of an MA band as dict (lineup and similar as lists/dicts, None if not saved), None if there is none"""
        if not ma_id or not os.path.isfile(MA_DB):
            return None
        try:
            con = MetallumUtils.connection()
            con.row_factory = sqlite3.Row
            row = con.execute("SELECT * FROM ma_bands WHERE ma_id = ? ORDER BY source = 'page' DESC LIMIT 1", (int(ma_id),)).fetchone()
            if row is None:
                con.close()
                return None
            band = dict(row)
            band["releases"] = [dict(r) for r in con.execute("SELECT * FROM ma_releases WHERE ma_id = ? ORDER BY COALESCE(year, 9999), rowid", (int(ma_id),)).fetchall()]
            con.close()
        except sqlite3.Error as e:
            utl_s.debug(f"Error while reading the saved Metal Archives band {ma_id}: {e}")
            return None
        for key in ["lineup", "similar"]:
            try:
                band[key] = json.loads(band[key]) if band.get(key) else None
            except ValueError:
                band[key] = None
        return band



    def saved_search(search: str) -> list[dict]:
        """saved bands for a search term (like -ma's search results: link, name, akas, genre, country, ma_id): the same name key or a.k.a. name,
        and the MA band matched to the artist of that name"""
        key = MetallumUtils.name_key(search)
        if not key or not os.path.isfile(MA_DB):
            return []
        ids = []
        try:
            for (ma_id,) in utl_m.fm_connection().execute("SELECT ma_id FROM info_artists WHERE artist_key = ? AND ma_id IS NOT NULL", (utl_m.artist_key(search),)).fetchall():
                ids.append(int(ma_id))
        except sqlite3.Error:
            pass
        con = MetallumUtils.connection()
        rows = con.execute("SELECT ma_id, name, aka, genre, country, link, source FROM ma_bands WHERE name_key = ? OR aka LIKE ? OR ma_id IN (" + ','.join('?' for _ in ids) + ")",
                           [key, f"%{search.strip()}%"] + ids).fetchall()
        con.close()
        bands = {}
        for ma_id, name, aka, genre, country, link, source in rows:
            akas = [a.strip() for a in str(aka or "").split(";") if a.strip()]
            if int(ma_id) not in ids and MetallumUtils.name_key(name) != key and not any(MetallumUtils.name_key(a) == key for a in akas):
                continue # (an a.k.a. name only containing the search)
            if int(ma_id) in bands and source != "page":
                continue
            bands[int(ma_id)] = {"link": link or MetallumUtils.band_link(name, ma_id), "name": name, "akas": akas, "genre": genre or "", "country": country or "", "ma_id": int(ma_id)}
        return sorted(bands.values(), key=lambda b: (b["ma_id"] not in ids, b["ma_id"]))



    def band_link(name: str, ma_id) -> str:
        return f"https://www.metal-archives.com/bands/{urllib.parse.quote(str(name).replace(' ', '_'))}/{ma_id}"



    def save_scraped(info: dict, band: dict, releases, similar) -> bool:
        """saves a band page -ma scraped (info as parsed by utl_metallum_pages, with 'lineup'), its discography (releases, None: not fetched, the saved ones stay)
        and similar artists (None: not fetched, the saved ones stay) as source 'page', and updates the tags and release types of the artists matched to it;
        returns whether it was saved (not without band ID)"""
        ma_id = utl_s.force_integer(info.get("id"))
        if ma_id <= 0:
            return False
        MetallumUtils.create_database()
        def value(key: str) -> str:
            text = str(info.get(key) or "").strip()
            return "" if text == "?" else text
        old = MetallumUtils.saved_band(ma_id) or {}
        now = utl_s.utcnow()
        similar_json = json.dumps(similar) if similar is not None else (json.dumps(old["similar"]) if old.get("similar") is not None else None)
        picture = value("photo") if "photo" in info else value("picture") # (the band's own photo, not the picture -ma shows instead)
        con = MetallumUtils.connection()
        con.execute("DELETE FROM ma_bands WHERE ma_id = ?", (ma_id,))
        con.execute("INSERT INTO ma_bands (ma_id, name, name_key, aka, country, location, status, formed, years_active, genre, themes, label, photo_url, lineup, similar, source, "
                    "band_updated, lineup_updated, similar_updated, link) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'page', ?, ?, ?, ?)",
                    (ma_id, value("name") or band.get("name", ""), MetallumUtils.name_key(value("name") or band.get("name", "")), '; '.join(band.get("akas") or []),
                     value("country"), value("location"), value("status"), value("formed"), value("years"), value("genre"), value("themes"), value("label"), picture,
                     json.dumps(info.get("lineup")) if info.get("lineup") is not None else None, similar_json, now, now,
                     now if similar is not None else (old.get("similar_updated") or 0), band.get("link") or ""))
        if releases is not None:
            con.execute("DELETE FROM ma_releases WHERE ma_id = ?", (ma_id,))
            con.executemany("INSERT INTO ma_releases (ma_id, release_id, name, album_key, type, year, review_count, review_average, source, utc_timestamp, link) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'page', ?, ?)",
                            [(ma_id, MetallumUtils.link_id(r.get("link"), "albums"), r.get("name", ""), utl_m.album_key(r.get("name", "")), MetallumUtils.release_type(r.get("type")),
                              MetallumUtils.year(r.get("year")), *MetallumUtils.reviews(r.get("reviews")), now, r.get("link") or "") for r in releases])
        con.commit()
        con.close()
        MetallumUtils.refresh_band(ma_id)
        return True



    def refresh_band(ma_id: int) -> None:
        """tags and release types of the artists matched to the band again (after its saved data changed)"""
        band = MetallumUtils.saved_band(ma_id)
        if band is None:
            return
        try:
            conFm = utl_m.fm_connection()
            rows  = conFm.execute("SELECT rowid, artist_key, ma_tags FROM info_artists WHERE ma_id = ? AND COALESCE(ma_match, '') != ''", (int(ma_id),)).fetchall()
            tags  = ';'.join(MetallumUtils.genre_tags(band.get("genre"))) or None
            changed = [(tags, utl_s.utcnow(), rowid) for rowid, _, old in rows if (old or None) != tags]
            if changed:
                conFm.executemany("UPDATE info_artists SET ma_tags = ?, ma_tags_updated = ? WHERE rowid = ?", changed)
                conFm.commit()
                utl_m.artist_tags_changed()
            if rows:
                MetallumUtils.fill_release_types(conFm, {str(key): int(ma_id) for _, key, _ in rows}, clear_unmatched=False)
            conFm.close()
        except sqlite3.Error as e:
            utl_s.debug(f"Error while updating the artists of the Metal Archives band {ma_id}: {e}")



    def saved_tags(artist: str) -> list[str]:
        """the saved MA tags of an artist (by name, all rows of its key), [] without or if the host setting 'metallum data' is off"""
        artist_key = utl_m.artist_key(artist)
        if not artist_key or not MetallumUtils.data_enabled():
            return []
        try:
            rows = utl_m.fm_connection().execute("SELECT ma_tags FROM info_artists WHERE artist_key = ? AND COALESCE(ma_tags, '') != ''", (artist_key,)).fetchall()
        except sqlite3.Error as e:
            utl_s.debug(f"Error while reading the Metal Archives tags of {artist}: {e}")
            return []
        return list(dict.fromkeys(tag for (text,) in rows for tag in utl_m.split_tags(text)))



    def band_photo(artist_key: str) -> str:
        """photo of the MA band the artist is matched to, '' without or if the host setting 'metallum data' is off"""
        if not os.path.isfile(MA_DB) or not MetallumUtils.data_enabled():
            return ""
        try:
            found = utl_m.fm_connection().execute("SELECT ma_id FROM info_artists WHERE artist_key = ? AND ma_id > 0", (artist_key,)).fetchone()
            if found is None:
                return ""
            con   = MetallumUtils.connection()
            photo = con.execute("SELECT photo_url FROM ma_bands WHERE ma_id = ? AND photo_url LIKE '%metal-archives.com/%' ORDER BY source = 'page' DESC LIMIT 1", found).fetchone() # (not -ma's default picture)
            con.close()
        except sqlite3.Error as e:
            utl_s.debug(f"Error while reading the Metal Archives photo of {artist_key}: {e}")
            return ""
        return photo[0] if photo else ""



    def import_and_match(path: str) -> str:
        """the host command's work (in a thread): import, matching, the answer"""
        counts  = MetallumUtils.import_dump(path)
        matches = MetallumUtils.match_artists()
        text  = f"Imported {counts['bands']:,} bands and {counts['releases']:,} releases of the Metal Archives dump"
        text += f" ({counts['kept']:,} bands saved from -ma pages kept)." if counts["kept"] else "."
        text += (f"\nMatched artists: {matches['mb']:,} by MusicBrainz link, {matches['name']:,} by name, {matches['country']:,} by name and country"
                 + (f", {matches['manual']:,} manual" if matches["manual"] else "") + f"; {matches['none']:,} without match."
                 f"\nChanged {matches['changed']:,} artists and {matches.get('releases', 0):,} album rows.")
        if not MetallumUtils.data_enabled():
            text += "\n⚠️ The host setting `metallum data` is off: the tags aren't used until it's on."
        return text

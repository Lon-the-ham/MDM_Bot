import asyncio
import json
import os

from cogs.music.core.utl_genres       import GenreUtils    as utl_ge
from cogs.music.core.utl_music        import MusicUtils    as utl_m
from cogs.music.external.utl_metallum import MetallumUtils as utl_ma
from cogs.utils.utl_general           import GeneralUtils  as utl_g
from cogs.utils.utl_simple            import SimpleUtils   as utl_s

# ARTIST AND ALBUM INFO BY NAME (last.fm, MusicBrainz, Spotify): used by np, whoknows, the charts, the scrobble info and the automatic music info fetch
# every completed lookup saves its update times, also if nothing was found (then it counts as tried), the values only if something was found (earlier ones stay),
# errors and rate limits raise: nothing is saved, so the entry is tried again later
# the saves run in a thread (also from the async lookups): waiting for another write to fm.db mustn't block the bot

MUSICBRAINZ_URL = "https://musicbrainz.org/ws/2"
MB_ATTEMPTS     = 5  # tries of a request with retry=True (MusicBrainz answers 503 when busy, at times to half of all requests)
MB_WAIT_MAX     = 10 # longest wait in seconds before a retry

# band pages and release lists saved for the member timeline (table info_bands): the artist page is fetched with the relations anyway (one request for tags, area and members),
# the release list by the automatic music info fetch, both only the parts the timeline needs
MB_PAGE_INC      = "aliases+genres+tags+artist-rels+url-rels"
MB_GROUP_TYPES   = ["Group", "Orchestra", "Choir"]
MB_MEMBER_TYPES  = {"member of band": False, "vocal supporting musician": True, "instrumental supporting musician": True} # relation type -> live
MB_RELEASE_LIMIT = 100 # release groups per request
MB_RELEASE_PAGES = 3

# service -> update times each lookup saves (a service counts as tried when all of them are recent)
ARTIST_TIMES = {"lastfm": ["lfm_tags_updated"], "musicbrainz": ["mb_tags_updated", "mb_area_updated"], "spotify": ["spotify_tags_updated", "spotify_image_updated"]}
ALBUM_TIMES  = {"lastfm": ["lfm_cover_updated", "lfm_tags_updated"], "musicbrainz": ["mb_tags_updated", "mb_date_updated", "mb_release_type_updated"], "spotify": ["spotify_cover_updated"]}

# track lengths in info_tracks, saved with the track lists of the album lookups (column, factor from seconds)
TRACK_LENGTH_COLUMNS = {"lastfm": ("lfm_duration_sec", 1), "musicbrainz": ("mb_duration_sec", 1), "spotify": ("spotify_duration_ms", 1000), "rym": ("rym_duration_sec", 1)}
TRACK_LENGTH_MAX     = 3 * 60 * 60 # longer 'tracks' (whole concerts, mixes, errors) aren't saved

# listening time (`minutes` of the genre wheel and the listening clock, the overview's listening time)
UNKNOWN_LENGTH = 180 # seconds a scrobble counts with `minutes` if its track length isn't known (3 minutes)
MINUTE_WORDS   = ["minutes", "minute", "mins", "min", "duration", "length", "listeningtime"]



class MusicBrainzBusy(ValueError):
    """MusicBrainz answered 503 (busy, or requests came too fast), also after the retries"""



class MusicInfoUtils():

    def save_lookup(artist_full: str, found: dict, times: list[str], artist_key: str = None) -> None:
        """saves the found values of an artist (empty ones are left out) and the update times of the lookup"""
        now    = utl_s.utcnow()
        values = {column: value for column, value in found.items() if value}
        values.update({column: now for column in times})
        utl_m.save_artist_info(artist_full, values, artist_key)



    def save_album_lookup(artist_full: str, album_full: str, found: dict, times: list[str], artist_key: str = None, album_key: str = None) -> None:
        """the same for an album (all its editions)"""
        now    = utl_s.utcnow()
        values = {column: value for column, value in found.items() if value}
        values.update({column: now for column in times})
        utl_m.save_release_info(artist_full, album_full, values, artist_key, album_key)



    def same_name(a: str, b: str) -> bool:
        return utl_s.alphanum(a) == utl_s.alphanum(b)



    def add_track_row(curFm, keys: tuple, names: tuple) -> None:
        """creates the info_tracks row of (artist key, album key, track key) with the names (artist, album, track) if there is none
        (one statement: two saves at the same time can't both create the row)"""
        curFm.execute("""INSERT INTO info_tracks (artist_key, album_key, track_key, ambiguity_id, album_extra, track_extra, artist_full, album_full, track_full)
                         SELECT ?, ?, ?, 0, '', '', ?, ?, ? WHERE NOT EXISTS (SELECT 1 FROM info_tracks WHERE artist_key = ? AND album_key = ? AND track_key = ?)""", keys + names + keys)



    def write_track_lengths(curFm, keys: tuple, names: tuple, tracks: list[tuple], service: str) -> None:
        """writes the lengths of an album's tracks [(track name, seconds)] without committing, see save_track_lengths; keys: (artist key, album key), names: (artist, album)"""
        column, factor = TRACK_LENGTH_COLUMNS[service]
        for track_full, seconds in [("", 0)] + list(tracks):
            track_key = utl_m.track_key(track_full) if track_full else ""
            if track_full and (not track_key or not 0 < seconds <= TRACK_LENGTH_MAX):
                continue
            MusicInfoUtils.add_track_row(curFm, (*keys, track_key), (*names, track_full))
            if track_key:
                curFm.execute(f"UPDATE info_tracks SET {column} = ? WHERE artist_key = ? AND album_key = ? AND track_key = ?", (round(seconds * factor), *keys, track_key))



    def save_track_lengths(artist_full: str, album_full: str, tracks: list[tuple], service: str, artist_key: str = None, album_key: str = None) -> None:
        """saves the lengths of an album's tracks [(track name, seconds)] found by a service in info_tracks (one row per album and track),
        and the album's marker row (track_key ''), which shows that its track list was looked up (also if nothing was found)"""
        artist_key = artist_key or utl_m.artist_key(artist_full)
        album_key  = album_key or utl_m.album_key(album_full, artist_key)
        if not artist_key or not album_key:
            return
        try:
            conFm = utl_m.fm_connection()
            MusicInfoUtils.write_track_lengths(conFm.cursor(), (artist_key, album_key), (artist_full, album_full), tracks, service)
            conFm.commit()
        except Exception as e:
            utl_s.debug(f"Error while saving track lengths of {artist_full} - {album_full}: {e}")



    def save_track_length(artist_full: str, album_full: str, track_full: str, seconds, service: str) -> bool:
        """saves the length of a single track found by a service (e.g. by now playing), without the album's marker row: the track list of the album
        stays due for the automatic music info fetch; album_full may be empty (the listening time then uses it for the track on any album)
        True if a length was saved (lengths of 0 or above TRACK_LENGTH_MAX and unknown names are left out, an unchanged length isn't written again)"""
        artist_key = utl_m.artist_key(utl_m.first_artist(artist_full or ""))
        album_key  = utl_m.album_key(album_full, artist_key) if album_full else ""
        track_key  = utl_m.track_key(track_full or "")
        try:
            seconds = float(seconds or 0)
        except (TypeError, ValueError):
            seconds = 0
        if not artist_key or not track_key or service not in TRACK_LENGTH_COLUMNS or not 0 < seconds <= TRACK_LENGTH_MAX:
            return False
        column, factor = TRACK_LENGTH_COLUMNS[service]
        value = round(seconds * factor)
        try:
            conFm = utl_m.fm_connection()
            curFm = conFm.cursor()
            row   = curFm.execute(f"SELECT {column} FROM info_tracks WHERE artist_key = ? AND album_key = ? AND track_key = ?", (artist_key, album_key, track_key)).fetchone()
            if row is not None and row[0] == value:
                return False
            if row is None:
                MusicInfoUtils.add_track_row(curFm, (artist_key, album_key, track_key), (utl_m.first_artist(artist_full), album_full or "", track_full))
            curFm.execute(f"UPDATE info_tracks SET {column} = ? WHERE artist_key = ? AND album_key = ? AND track_key = ?", (value, artist_key, album_key, track_key))
            conFm.commit()
            return True
        except Exception as e:
            utl_s.debug(f"Error while saving the track length of {artist_full} - {track_full}: {e}")
            return False



    def save_lastfm_track_length(artist_full: str, track_full: str, track_info: dict) -> bool:
        """saves the length of a last.fm track.getInfo answer ('track' part: duration in ms, album if last.fm knows it), see save_track_length"""
        if not isinstance(track_info, dict):
            return False
        album = track_info.get("album") if isinstance(track_info.get("album"), dict) else {}
        return MusicInfoUtils.save_track_length(artist_full, str(album.get("title") or ""), track_full, utl_s.force_integer(track_info.get("duration")) / 1000, "lastfm")



    def tracklist_albums() -> set:
        """(artist_key, album_key) of the albums whose track list was looked up (marker rows of save_track_lengths)"""
        conFm = utl_m.fm_connection()
        return {(str(a), str(b)) for a, b in conFm.execute("SELECT DISTINCT artist_key, album_key FROM info_tracks WHERE track_key = ''").fetchall()}



    #########################################################################################################
    ##                                             last.fm                                                 ##
    #########################################################################################################


    def clean_lastfm_tags(artist: str, tags: list[str]) -> list[str]:
        """lower case, without the artist's own name (a common last.fm tag; compared as genre keys: 'solstafir' is 'Sólstafir',
        'simon and garfunkel' is 'Simon & Garfunkel'), at most 10"""
        own = utl_ge.normalise_tag(artist, False)
        return [str(tag).lower() for tag in tags if utl_ge.normalise_tag(tag, False) != own][:10]



    def save_lastfm_tags(artist_full: str, tags: list[str], artist_key: str = None) -> list[str]:
        tags = MusicInfoUtils.clean_lastfm_tags(artist_full, tags)
        MusicInfoUtils.save_lookup(artist_full, {"lfm_tags": ';'.join(tags)}, ARTIST_TIMES["lastfm"], artist_key)
        return tags



    async def lastfm_get(ctx, payload: dict, cooldown: bool) -> dict:
        """last.fm API answer, {} if not found (counts as tried), raises on other errors (ctx: command context, or just something with .bot without cooldown)"""
        rjson = await utl_m.lfm_get(ctx, payload, cooldown, notify=False)
        if "error" in rjson:
            if rjson["error"] != 6: # (6: not found)
                raise ValueError(f"last.fm error {rjson['error']}: {rjson.get('message', '')}")
            return {}
        return rjson



    def lastfm_tag_names(data: dict, key: str = "tags") -> list[str]:
        """tag names of a last.fm artist, album ('tags') or track ('toptags')"""
        tags = data.get(key)
        return [str(tag["name"]) for tag in utl_m.as_list(tags.get("tag"))] if isinstance(tags, dict) else [] # (last.fm sends an empty string instead of no tags)



    async def lastfm_artist(ctx, artist_full: str, artist_key: str = None, cooldown: bool = False) -> list[str]:
        """tags via the last.fm API"""
        rjson = await MusicInfoUtils.lastfm_get(ctx, {"method": "artist.getInfo", "artist": artist_full}, cooldown)
        return await asyncio.to_thread(MusicInfoUtils.save_lastfm_tags, artist_full, MusicInfoUtils.lastfm_tag_names(rjson.get("artist") or {}), artist_key)



    async def lastfm_album(ctx, artist_full: str, album_full: str, artist_key: str = None, album_key: str = None, cooldown: bool = False) -> tuple[str, list[str]]:
        """(cover, tags) via the last.fm API"""
        rjson = await MusicInfoUtils.lastfm_get(ctx, {"method": "album.getInfo", "artist": artist_full, "album": album_full}, cooldown)
        data  = rjson.get("album") or {}
        cover = MusicInfoUtils.lastfm_cover(data)
        tags  = MusicInfoUtils.clean_lastfm_tags(artist_full, MusicInfoUtils.lastfm_tag_names(data))
        await asyncio.to_thread(MusicInfoUtils.save_album_lookup, artist_full, album_full, {"lfm_cover": cover, "lfm_tags": ';'.join(tags)}, ALBUM_TIMES["lastfm"], artist_key, album_key)
        tracks = [(str(t.get("name") or ""), utl_s.force_integer(t.get("duration"))) for t in utl_m.as_list((data.get("tracks") or {}).get("track")) if isinstance(t, dict)] # (seconds)
        await asyncio.to_thread(MusicInfoUtils.save_track_lengths, artist_full, album_full, tracks, "lastfm", artist_key, album_key)
        return cover, tags



    def lastfm_cover(data: dict) -> str:
        """largest cover of a last.fm album, empty for none or the placeholder"""
        try:
            cover = str(data['image'][-1]['#text'])
        except (KeyError, IndexError, TypeError):
            return ""
        return "" if utl_m.is_placeholder_image(cover) else cover



    #########################################################################################################
    ##                                           MusicBrainz                                               ##
    #########################################################################################################


    def musicbrainz_headers(bot) -> dict:
        contact = os.getenv("contact_email") or ""
        return {'user-agent': f"MDM_Bot/{utl_g.version_tag(bot)}" + (f" ( {contact} )" if contact else "")}



    def musicbrainz_query_text(text: str) -> str:
        """letters and digits only, for search queries"""
        return ' '.join(''.join(c if c.isalnum() else " " for c in utl_m.addendum_filter(text)).split()).lower()



    async def musicbrainz_get(bot, path: str, params: dict, retry: bool = False) -> dict:
        """MusicBrainz answer as JSON
        retry: up to MB_ATTEMPTS tries if MusicBrainz answers 503 (it does when busy or when requests come too fast),
        waiting its Retry-After but at least 2, 3, 4, ... s (MB_WAIT_MAX at most)"""
        attempts = MB_ATTEMPTS if retry else 1
        for attempt in range(attempts):
            response = await utl_m.web_get(f"{MUSICBRAINZ_URL}/{path}", MusicInfoUtils.musicbrainz_headers(bot), dict(params, fmt="json"))
            if response.status_code != 503 or attempt == attempts - 1:
                break
            wait = max(utl_s.force_integer(response.headers.get("retry-after")), 2 + attempt)
            utl_s.debug(f"MusicBrainz busy (503) for {path}, retry {attempt + 1} in {min(wait, MB_WAIT_MAX)} s")
            await asyncio.sleep(min(wait, MB_WAIT_MAX))
        if response.status_code == 503:
            raise MusicBrainzBusy("MusicBrainz error 503")
        if response.status_code != 200:
            raise ValueError(f"MusicBrainz error {response.status_code}")
        return response.json()



    def musicbrainz_tags(rjson: dict) -> list[str]:
        """the most voted genres (or tags without genres): at least half the votes of the top one, at most 10"""
        voted = [(g['name'], utl_s.force_integer(g.get('count'))) for g in rjson.get('genres', [])] or [(t['name'], utl_s.force_integer(t.get('count'))) for t in rjson.get('tags', [])]
        voted.sort(key=lambda x: -x[1])
        maximum = voted[0][1] if voted else 0
        return [name for name, count in voted if count > 0 and count >= maximum / 2][:10]



    async def musicbrainz_artist_page(bot, artist_full: str, mbid: str, artist_key: str = None, retry: bool = False) -> tuple[list[str], str]:
        """(genre tags, area) of the artist page, saved with the MusicBrainz ID; a band's page is also saved for the member timeline (same request)
        retry: on 503 (see musicbrainz_get), for the background lookups"""
        rjson = await MusicInfoUtils.musicbrainz_get(bot, f"artist/{mbid}", {"inc": MB_PAGE_INC}, retry=retry)
        tags  = MusicInfoUtils.musicbrainz_tags(rjson)
        area  = (rjson.get('area') or {}).get('name', "")
        await asyncio.to_thread(MusicInfoUtils.save_lookup, artist_full, {"mb_tags": ';'.join(t.lower() for t in tags), "mb_area": area, "mbid": mbid}, ARTIST_TIMES["musicbrainz"], artist_key)
        band = MusicInfoUtils.band_page(rjson)
        if band is not None:
            await asyncio.to_thread(MusicInfoUtils.save_band, mbid, page=band)
        # the Metal Archives link of the page (also of one-person projects, which aren't saved as bands): the artist's MA band, its tags follow with the next matching
        await asyncio.to_thread(utl_ma.save_musicbrainz_link, artist_key or utl_m.artist_key(artist_full), rjson.get("relations"))
        return tags, area



    async def musicbrainz_artist(bot, artist_full: str, artist_key: str = None, retry: bool = False) -> tuple[list[str], str]:
        """(genre tags, area) via artist search and artist page: only an artist with exactly this name counts (the top result might be another one)
        retry: on 503 (see musicbrainz_get), for the background lookups"""
        rjson   = await MusicInfoUtils.musicbrainz_get(bot, "artist", {"query": f'artist:"{MusicInfoUtils.musicbrainz_query_text(artist_full)}"', "limit": 5}, retry=retry)
        matches = [a for a in rjson.get("artists", []) if MusicInfoUtils.same_name(a.get("name", ""), artist_full)]
        if not matches:
            await asyncio.to_thread(MusicInfoUtils.save_lookup, artist_full, {}, ARTIST_TIMES["musicbrainz"], artist_key)
            return [], ""
        await asyncio.sleep(1.1) # (MusicBrainz allows about one request per second)
        found = await MusicInfoUtils.musicbrainz_artist_page(bot, artist_full, matches[0]["id"], artist_key, retry=retry)

        # a band's release list for the member timeline, if not saved within the info max age (an error doesn't undo the saved tags)
        saved = await asyncio.to_thread(MusicInfoUtils.saved_band, matches[0]["id"])
        if saved is not None and saved["page"] is not None and saved["releases_updated"] < utl_s.utcnow() - utl_m.info_max_age():
            try:
                await asyncio.sleep(1.1)
                await MusicInfoUtils.musicbrainz_release_groups(bot, matches[0]["id"], retry=retry)
            except Exception as e:
                utl_s.debug(f"Error while looking up the MusicBrainz releases of {artist_full}: {e}")
        return found



    #########################################################################################################
    ##                                    MusicBrainz bands (saved)                                        ##
    #########################################################################################################


    def band_page(rjson: dict):
        """the parts of an artist page the member timeline needs, None if the artist is no band (no group type, no members)"""
        members   = [r for r in rjson.get("relations") or [] if r.get("target-type") == "artist" and r.get("direction") == "backward" and r.get("type") in MB_MEMBER_TYPES]
        if rjson.get("type") not in MB_GROUP_TYPES and not members:
            return None
        relations = [dict({key: r.get(key) for key in ["target-type", "direction", "type", "begin", "end", "ended", "attributes", "target-credit"]},
                          artist={"id": (r.get("artist") or {}).get("id"), "name": (r.get("artist") or {}).get("name")}) for r in members]
        relations += [{"target-type": "url", "url": {"resource": (r.get("url") or {}).get("resource", "")}} for r in rjson.get("relations") or [] if r.get("target-type") == "url"]
        page = {key: rjson.get(key) for key in ["id", "name", "type", "country", "disambiguation", "life-span"]}
        page.update({"area": {"name": (rjson.get("area") or {}).get("name", "")}, "aliases": [{"name": a.get("name", "")} for a in rjson.get("aliases") or []], "relations": relations})
        return page



    def band_releases(groups: list[dict]) -> list[dict]:
        """the parts of release groups the member timeline needs"""
        return [{"title": g.get("title", ""), "primary-type": g.get("primary-type"), "secondary-types": g.get("secondary-types") or [], "first-release-date": g.get("first-release-date", ""),
                 "artist-credit": [{"artist": {"id": (c.get("artist") or {}).get("id")}} for c in g.get("artist-credit") or [] if isinstance(c, dict)]} for g in groups]



    def save_band(mbid: str, page: dict = None, releases: list[dict] = None, wikipedia: dict = None) -> None:
        """saves a band's page, release list and/or Wikipedia timelines (info_bands, one row per MusicBrainz ID)
        wikipedia: {'title' (None: no article), 'timelines': [[markup, image url or None], ...]}, see fnc_membertimeline.wp_fetch"""
        if not mbid or (page is None and releases is None and wikipedia is None):
            return
        try:
            conFm = utl_m.fm_connection()
            # (one statement: two saves at the same time can't both create the row)
            conFm.execute("INSERT INTO info_bands (mbid, page_updated, releases_updated, wikipedia_updated) SELECT ?, 0, 0, 0 WHERE NOT EXISTS (SELECT 1 FROM info_bands WHERE mbid = ?)", (mbid, mbid))
            now = utl_s.utcnow()
            if page is not None:
                conFm.execute("UPDATE info_bands SET artist_full = ?, page = ?, page_updated = ? WHERE mbid = ?", (str(page.get("name") or ""), json.dumps(page, ensure_ascii=False), now, mbid))
            if releases is not None:
                conFm.execute("UPDATE info_bands SET releases = ?, releases_updated = ? WHERE mbid = ?", (json.dumps(MusicInfoUtils.band_releases(releases), ensure_ascii=False), now, mbid))
            if wikipedia is not None:
                conFm.execute("UPDATE info_bands SET wikipedia = ?, wikipedia_updated = ? WHERE mbid = ?", (json.dumps(wikipedia, ensure_ascii=False), now, mbid))
            conFm.commit()
            conFm.close()
        except Exception as e:
            utl_s.debug(f"Error while saving the MusicBrainz band {mbid}: {e}")



    def saved_band(mbid: str):
        """{'page', 'releases', 'wikipedia' (None if not saved), 'page_updated', 'releases_updated', 'wikipedia_updated' (0 if not saved)} of a saved band, None if there is none"""
        try:
            conFm = utl_m.fm_connection()
            row   = conFm.execute("SELECT page, releases, wikipedia, page_updated, releases_updated, wikipedia_updated FROM info_bands WHERE mbid = ?", (mbid,)).fetchone()
            conFm.close()
        except Exception as e:
            utl_s.debug(f"Error while reading the MusicBrainz band {mbid}: {e}")
            return None
        if row is None:
            return None
        page, releases, wikipedia = [json.loads(text) if text else None for text in row[:3]]
        return {"page": page, "releases": releases, "wikipedia": wikipedia, "page_updated": utl_s.force_integer(row[3]) if page is not None else 0,
                "releases_updated": utl_s.force_integer(row[4]) if releases is not None else 0, "wikipedia_updated": utl_s.force_integer(row[5]) if wikipedia is not None else 0}



    def saved_bands_named(name: str) -> list[dict]:
        """pages of the saved bands named (or also known as) this, as search results: when the MusicBrainz search doesn't answer"""
        try:
            conFm = utl_m.fm_connection()
            rows  = conFm.execute("SELECT page FROM info_bands WHERE page IS NOT NULL").fetchall()
            conFm.close()
        except Exception as e:
            utl_s.debug(f"Error while reading the saved MusicBrainz bands: {e}")
            return []
        pages = [json.loads(row[0]) for row in rows]
        return [p for p in pages if any(MusicInfoUtils.same_name(n, name) for n in [p.get("name", "")] + [a.get("name", "") for a in p.get("aliases") or []])]



    async def musicbrainz_release_groups(bot, mbid: str, retry: bool = False) -> list[dict]:
        """the artist's official albums and EPs without secondary type (live, compilation, demo, ...), saved for the member timeline
        a search instead of browsing: big bands have hundreds of live bootlegs (Metallica: over 1000 album/EP release groups, 20 left with this query)"""
        query  = f"arid:{mbid} AND primarytype:(album OR ep) AND NOT secondarytype:* AND status:official"
        groups = []
        for page in range(MB_RELEASE_PAGES):
            if page:
                await asyncio.sleep(1.1)
            rjson   = await MusicInfoUtils.musicbrainz_get(bot, "release-group", {"query": query, "limit": MB_RELEASE_LIMIT, "offset": page * MB_RELEASE_LIMIT}, retry=retry)
            groups += rjson.get("release-groups", [])
            if len(groups) >= utl_s.force_integer(rjson.get("count")) or not rjson.get("release-groups"):
                break
        await asyncio.to_thread(MusicInfoUtils.save_band, mbid, releases=groups)
        return MusicInfoUtils.band_releases(groups)



    def musicbrainz_release_type(group: dict) -> str:
        """release type of a release group: primary type, then the secondary ones, lower case and ';'-separated, e.g. 'album', 'ep', 'album;live', 'album;compilation;demo'
        '' if MusicBrainz has none"""
        types = [group.get("primary-type")] + list(group.get("secondary-types") or [])
        return ';'.join(str(t).lower() for t in types if t)



    async def musicbrainz_album(bot, artist_full: str, album_full: str, artist_key: str = None, album_key: str = None, retry: bool = False) -> tuple[list[str], str]:
        """(genre tags, first release date) via release group search and page: only a release group with this name by this artist counts
        saves the year and (if complete) the date as YYYYMMDD"""
        query   = f'releasegroup:"{MusicInfoUtils.musicbrainz_query_text(album_full)}" AND artist:"{MusicInfoUtils.musicbrainz_query_text(artist_full)}"'
        rjson   = await MusicInfoUtils.musicbrainz_get(bot, "release-group", {"query": query, "limit": 5}, retry=retry)
        matches = [group for group in rjson.get("release-groups", []) if utl_m.album_key(group.get("title", "")) == utl_m.album_key(album_full)
                   and any(MusicInfoUtils.same_name(credit.get("name") or (credit.get("artist") or {}).get("name", ""), artist_full) for credit in group.get("artist-credit", []))]
        if not matches:
            await asyncio.to_thread(MusicInfoUtils.save_album_lookup, artist_full, album_full, {}, ALBUM_TIMES["musicbrainz"], artist_key, album_key)
            await asyncio.to_thread(MusicInfoUtils.save_track_lengths, artist_full, album_full, [], "musicbrainz", artist_key, album_key) # (track list tried)
            return [], ""
        await asyncio.sleep(1.1) # (MusicBrainz allows about one request per second)
        page = await MusicInfoUtils.musicbrainz_get(bot, f"release-group/{matches[0]['id']}", {"inc": "genres+tags"}, retry=retry)
        tags = MusicInfoUtils.musicbrainz_tags(page)
        date = str(page.get("first-release-date") or "")
        year = utl_s.force_integer(date[:4]) or None
        full = utl_s.force_integer(date.replace("-", "")) if len(date) == 10 else None
        kind = MusicInfoUtils.musicbrainz_release_type(page)
        await asyncio.to_thread(MusicInfoUtils.save_album_lookup, artist_full, album_full, {"mb_tags": ';'.join(t.lower() for t in tags), "mb_year": year, "mb_date": full, "mbid": matches[0]["id"], "mb_release_type": kind},
                                ALBUM_TIMES["musicbrainz"], artist_key, album_key)
        try:
            await asyncio.sleep(1.1)
            await MusicInfoUtils.musicbrainz_tracklist(bot, artist_full, album_full, matches[0]["id"], artist_key, album_key, retry=retry)
        except Exception as e:
            utl_s.debug(f"Error while looking up the MusicBrainz track list of {artist_full} - {album_full}: {e}")
        return tags, date



    async def musicbrainz_tracklist(bot, artist_full: str, album_full: str, group_id: str, artist_key: str = None, album_key: str = None, retry: bool = False) -> None:
        """track lengths of an official release of the release group (MusicBrainz lists them per release), saved in info_tracks"""
        rjson    = await MusicInfoUtils.musicbrainz_get(bot, "release", {"release-group": group_id, "status": "official", "inc": "recordings", "limit": 1}, retry=retry)
        releases = rjson.get("releases") or []
        tracks   = []
        for medium in (releases[0].get("media") or []) if releases else []:
            for track in medium.get("tracks") or []:
                length = utl_s.force_integer(track.get("length") or (track.get("recording") or {}).get("length")) # (milliseconds)
                tracks.append((str(track.get("title") or (track.get("recording") or {}).get("title") or ""), length / 1000))
        await asyncio.to_thread(MusicInfoUtils.save_track_lengths, artist_full, album_full, tracks, "musicbrainz", artist_key, album_key)



    #########################################################################################################
    ##                                             Spotify                                                 ##
    #########################################################################################################


    def save_spotify_artist(artist_full: str, artist, artist_key: str = None) -> None:
        """genres, image and ID of a spotify artist (None: not found)"""
        artist = artist or {}
        images = artist.get("images") or []
        found  = {"spotify_tags": ';'.join(g.lower() for g in artist.get("genres", [])), "spotify_image": images[0]["url"] if images else "", "spotify_id": artist.get("id", "")}
        MusicInfoUtils.save_lookup(artist_full, found, ARTIST_TIMES["spotify"], artist_key)



    def spotify_artist(artist_full: str, artist_key: str = None):
        """the spotify artist with exactly this name (saved), None if not found or spotify isn't set up"""
        sp = utl_m.spotify_client()
        if sp is None:
            return None
        items = sp.search(q=f'artist:"{artist_full}"', type="artist", limit=5)['artists']['items']
        match = next((item for item in items if MusicInfoUtils.same_name(item['name'], artist_full)), None)
        MusicInfoUtils.save_spotify_artist(artist_full, match, artist_key)
        return match



    def spotify_album(artist_full: str, album_full: str, artist_key: str = None, album_key: str = None):
        """the spotify album with this name by this artist (cover, release type and ID saved), None if not found or spotify isn't set up"""
        sp = utl_m.spotify_client()
        if sp is None:
            return None
        items = sp.search(q=f'album:"{album_full}" artist:"{artist_full}"', type="album", limit=5)['albums']['items']
        match = next((item for item in items if utl_m.album_key(item['name']) == utl_m.album_key(album_full)
                      and any(MusicInfoUtils.same_name(artist['name'], artist_full) for artist in item.get('artists', []))), None) or {}
        images = match.get("images") or []
        MusicInfoUtils.save_album_lookup(artist_full, album_full, {"spotify_cover": images[0]["url"] if images else "", "spotify_release_type": match.get("album_type", ""), "spotify_id": match.get("id", "")},
                                         ALBUM_TIMES["spotify"], artist_key, album_key)
        tracks = []
        if match.get("id"):
            try:
                items  = sp.album_tracks(match["id"], limit=50).get("items") or []
                tracks = [(str(t.get("name") or ""), utl_s.force_integer(t.get("duration_ms")) / 1000) for t in items if isinstance(t, dict)]
            except Exception as e:
                utl_s.debug(f"Error while looking up the Spotify track list of {artist_full} - {album_full}: {e}")
                return match # (no marker: tried again later)
        MusicInfoUtils.save_track_lengths(artist_full, album_full, tracks, "spotify", artist_key, album_key)
        return match or None



    #########################################################################################################
    ##                                    track lengths, listening time                                    ##
    #########################################################################################################


    def track_lengths(curFm, artist_keys: list[str]) -> tuple[dict, dict]:
        """track lengths in seconds from info_tracks: ({(artist_key, album_key, track_key): seconds}, {(artist_key, track_key): seconds} of any album)
        of each row the first length found of spotify, MusicBrainz, last.fm, rym"""
        exact, loose = {}, {}
        for placeholders, chunk in utl_m.name_chunks(artist_keys):
            rows  = curFm.execute(f"""SELECT artist_key, album_key, track_key, spotify_duration_ms, mb_duration_sec, lfm_duration_sec, rym_duration_sec FROM info_tracks
                                      WHERE track_key != '' AND artist_key IN ({placeholders})""", chunk).fetchall()
            for artist_key, album_key, track_key, spotify_ms, mb, lfm, rym in rows:
                seconds = next((s for s in [utl_s.force_integer(spotify_ms) / 1000, utl_s.force_integer(mb), utl_s.force_integer(lfm), utl_s.force_integer(rym)] if s > 0), 0)
                if seconds:
                    exact.setdefault((artist_key, album_key, track_key), seconds)
                    loose.setdefault((artist_key, track_key), seconds)
        return exact, loose



    def length_of(lengths: tuple[dict, dict], artist_key, album_key, track_key):
        """seconds of a track from track_lengths' (exact, loose): of its album, else of any album, 0 if not known"""
        exact, loose = lengths
        return exact.get((artist_key, album_key, track_key)) or loose.get((artist_key, track_key), 0)



    def listening_text(minutes: float) -> str:
        """listening time in minutes as '45 min', '6.5 h', '1,234 h'"""
        if minutes < 60:
            return f"{round(minutes)} min"
        hours = minutes / 60
        return f"{hours:.1f} h" if hours < 10 else f"{round(hours):,} h"

import asyncio

from cogs.music.core.utl_current_track import CurrentTrackUtils   as utl_ct
from cogs.music.core.utl_music         import MusicUtils          as utl_m
from cogs.music.core.utl_music_info    import MusicInfoUtils      as utl_mi
from cogs.music.external.utl_metallum  import MetallumUtils       as utl_ma
from cogs.utils.utl_discord            import DiscordUtils        as utl_d
from cogs.utils.utl_simple             import SimpleUtils         as utl_s
from cogs.utils.utl_trans              import TransformationUtils as utl_t

# TARGETS: the artist, album or track a command is about (from its argument or what is playing), its names, cover and similar spellings of the artist



class TargetUtils():

    #########################################################################################################
    ##                                           names and cover                                           ##
    #########################################################################################################


    def display_names(artist_key: str, album_key: str = None, track_key: str = None):
        """most scrobbled spelling (artist, album, track) of the keys, None entries if not scrobbled"""
        conFm = utl_m.fm_connection()
        curFm = conFm.cursor()
        result = []
        for column, condition, params in [("artist_full", "artist_key = ?", [artist_key]),
                                          ("album_full",  "artist_key = ? AND album_key = ?", [artist_key, album_key]),
                                          ("track_full",  "artist_key = ? AND track_key = ?", [artist_key, track_key])]:
            if None in params:
                result.append(None)
                continue
            found = curFm.execute(f"SELECT {column}, COUNT(*) FROM scrobbles WHERE {condition} GROUP BY {column} ORDER BY COUNT(*) DESC LIMIT 1", params).fetchone()
            result.append(str(found[0]) if found and found[0] else None)
        return tuple(result)



    async def lfm_info(ctx, method: str, payload: dict, cooldown: bool = True) -> dict:
        """last.fm API info without cooldown message, empty dict on failure"""
        try:
            rjson = await utl_m.lfm_get(ctx, dict(payload, method=method), cooldown, notify=False)
            return rjson if isinstance(rjson, dict) else {}
        except Exception as e:
            utl_s.debug(f"last.fm {method} failed: {e}")
            return {}



    async def album_cover(ctx, artist: str, album: str, track: str = "", cooldown: bool = True, database_checked: bool = False):
        """(cover url, last.fm tags, album the cover belongs to) from the database or last.fm (album.getInfo, or track.getInfo without album), what last.fm sends is saved
        cooldown False for bulk requests (e.g. charts): one cooldown per lookup would make them take minutes
        database_checked: the caller already found no recent saved cover (no second query)"""
        if album:
            cover = "" if database_checked else await asyncio.to_thread(utl_m.database_cover, artist, album)
            if cover:
                return cover, [], album
            try:
                cover, tags = await utl_mi.lastfm_album(ctx, artist, album, cooldown=cooldown)
                return cover or await asyncio.to_thread(utl_m.database_cover, artist, album, True), tags, album
            except Exception as e:
                utl_s.debug(f"last.fm album.getInfo of {artist} - {album} failed, saved cover instead: {e}")
                return await asyncio.to_thread(utl_m.database_cover, artist, album, True), [], album
        if not track:
            return "", [], ""
        info  = await TargetUtils.lfm_info(ctx, "track.getInfo", {"artist": artist, "track": track}, cooldown)
        await asyncio.to_thread(utl_mi.save_lastfm_track_length, artist, track, info.get("track"))
        if not isinstance(info.get("track"), dict): # (last.fm failed or doesn't know it: the saved cover of its album)
            cover, album = await asyncio.to_thread(utl_m.track_cover, artist, track)
            return cover, [], album
        data  = info["track"].get("album") or {}
        cover = utl_mi.lastfm_cover(data)
        album_name  = str(data.get('title') or data.get('name') or "")
        artist_name = str(data.get('artist') or artist) if isinstance(data.get('artist'), str) else artist
        if album_name: # (only the cover counts as tried: the album's tags aren't in the track info)
            await asyncio.to_thread(utl_mi.save_album_lookup, artist_name, album_name, {"lfm_cover": cover}, ["lfm_cover_updated"])
        return cover, [], album_name or await asyncio.to_thread(utl_m.track_album, artist, track)



    async def drop_broken_image(bot, target: dict) -> None:
        """removes the custom image (-setimage) of the artist or album if its link is broken, with a message in the bot channel"""
        try:
            keys = (target["artist_key"], target["name_key"])
            url  = await asyncio.to_thread(utl_m.custom_image, *keys)
            if not url or not await utl_m.is_broken_image(url) or not await asyncio.to_thread(utl_m.remove_broken_image, *keys, url):
                return
            name = utl_t.clean_text(f"{target['artist']} - {target['name']}" if target["name"] else target["artist"])
            utl_s.log(f"removed the custom image of {name}, its link is broken: {url}") # (also if the message can't be sent)
            await utl_d.notification_send(bot, None, "Custom Image", f"Removed the image of `{name}`, its link is broken: {url}\nA new one can be set with `setimage`.")
        except Exception as e:
            utl_s.debug(f"Error while checking the custom image of {target['artist']} - {target['name']}: {e}")



    async def saved_or_new_cover(ctx, target: dict, check_image: bool) -> tuple[str, list[str]]:
        """(cover, last.fm tags) of an album: saved, else from last.fm (with check_image not if its link is broken: last.fm may still have the one that was removed)"""
        artist, album = target["artist"], target["name"]
        cover = await asyncio.to_thread(utl_m.database_cover, artist, album)
        if cover:
            return cover, []
        cover, tags, _ = await TargetUtils.album_cover(ctx, artist, album, database_checked=True)
        if check_image and cover and await utl_m.is_broken_image(cover):
            await asyncio.to_thread(utl_m.remove_broken_image, target["artist_key"], target["name_key"], cover)
            cover = ""
        return cover, tags



    #########################################################################################################
    ##                                                lookup                                               ##
    #########################################################################################################


    async def find_target(ctx, argument: str, wk_type: str, artist_from: list[list[str]] = None, fetch_tags: bool = True, check_image: bool = True):
        """lookup with the error sent to the user (nothing for rate limits, they are reported by the cooldown), None if not found"""
        try:
            return await TargetUtils.lookup(ctx, argument, wk_type, artist_from, fetch_tags, check_image)
        except Exception as e:
            if str(e) != "rate limit":
                await ctx.send(f"Error: {e}")
            return None



    async def lookup(ctx, argument: str, wk_type: str, artist_from: list[list[str]] = None, fetch_tags: bool = True, check_image: bool = True) -> dict:
        """what to rank: {type, artist, artist_key, name, name_key, header, image, tags, artist_matches, server}
        type is 'artist', 'album', 'track', 'album without artist' or 'track without artist'
        artist_from: groups of lfm names, an album/track given without artist is assigned to the artist these users scrobbled it most of
        (the next group is only used if the previous one has no matches), without it (or without matches) the type stays '... without artist'
        check_image: removes a custom image with a broken link (False: the caller doesn't show the image)"""
        argument = argument.strip()
        target   = {"type": wk_type, "artist": "", "artist_key": "", "name": "", "name_key": "", "image": "", "tags": [], "artist_matches": 0, "server": ctx.guild}
        resolved = None
        playing_album = "" # (album of the current track: its custom cover counts for a track too)

        if argument == "":
            data = await utl_ct.current_track(ctx)
            playing_album = data["album"]
            artist, name = data["artist"], (data["album"] if wk_type == "album" else data["song"])
            if wk_type != "artist" and not name:
                raise ValueError(f"Could not find the {wk_type} you are listening to.")
            if wk_type != "artist" and not utl_m.is_placeholder_image(data["cover"]):
                target["image"] = data["cover"]
        elif wk_type == "artist":
            artist, name = argument, ""
        else:
            pair = utl_m.split_pair(argument)
            if pair is None:
                key = utl_m.album_key_without_artist(argument) if wk_type == "album" else utl_m.track_key(argument)
                target.update({"type": f"{wk_type} without artist", "name": argument, "name_key": key,
                               "header": f"{wk_type.capitalize()}: {utl_m.addendum_filter(argument, wk_type).strip()}"})
                resolved = await asyncio.to_thread(TargetUtils.top_matched_artist, target, artist_from) if artist_from else None
                if resolved is None:
                    return target
                artist_key, matches = resolved
                db_artist = (await asyncio.to_thread(TargetUtils.display_names, artist_key))[0]
                pair = (db_artist or artist_key, argument)
                target.update({"type": wk_type, "name": "", "name_key": "", "header": "", "artist_matches": matches})
            artist, name = pair

        artist_key = resolved[0] if resolved else utl_m.artist_key(artist)
        if artist_key == "":
            raise ValueError("Could not make sense of this artist name.")
        name_key = (utl_m.album_key(name, artist_key) if wk_type == "album" else utl_m.track_key(name)) if wk_type != "artist" else ""
        db_artist, db_album, db_track = await asyncio.to_thread(TargetUtils.display_names, artist_key,
                                                                name_key if wk_type == "album" else None, name_key if wk_type == "track" else None)
        artist = db_artist or artist
        name   = (db_album if wk_type == "album" else db_track) or name
        target.update({"artist": artist, "artist_key": artist_key, "name": name, "name_key": name_key})
        if check_image and wk_type != "track":
            await TargetUtils.drop_broken_image(ctx.bot, target)

        if wk_type == "artist":
            image, tags, updated = await asyncio.to_thread(utl_m.stored_artist_info, artist_key)
            if fetch_tags and updated < utl_s.utcnow() - utl_m.info_max_age(): # (not tried for a while: the update time is also saved if there were no tags; fetch_tags False: the caller asks last.fm itself)
                try:
                    tags = await utl_mi.lastfm_artist(ctx, artist, artist_key, cooldown=True) or tags
                except Exception as e:
                    utl_s.debug(f"last.fm artist.getInfo of {artist} failed: {e}")
            image = image or await asyncio.to_thread(utl_ma.band_photo, artist_key)
            target.update({"image": image, "tags": tags, "header": utl_m.addendum_filter(artist, "artist").strip()})

        elif wk_type == "album":
            # a cover set by mods comes first (some bands' covers are never uploaded to last.fm), then the player's, then saved/last.fm
            custom = await asyncio.to_thread(utl_m.custom_cover, artist, name)
            cover, tags = (custom or target["image"], []) if custom or target["image"] else await TargetUtils.saved_or_new_cover(ctx, target, check_image)
            target.update({"image": cover, "tags": tags, "header": f"{utl_m.addendum_filter(artist, 'artist').strip()} - {utl_m.addendum_filter(name, 'album').strip()}"})

        else:
            info = await TargetUtils.lfm_info(ctx, "track.getInfo", {"artist": artist, "track": name})
            await asyncio.to_thread(utl_mi.save_lastfm_track_length, artist, name, info.get("track"))
            album_data  = info['track'].get('album') if isinstance(info.get("track"), dict) else None
            lfm_album   = str(album_data.get('title') or "") if isinstance(album_data, dict) else ""
            image_album = playing_album # (album the image belongs to, for the NSFW check in thumbnail)
            if not target["image"]:
                image_album = lfm_album
                try:
                    target["image"] = str(info['track']['album']['image'][-1]['#text'])
                except (KeyError, IndexError, TypeError):
                    pass
            album_name = playing_album or lfm_album
            if utl_m.is_placeholder_image(target["image"]): # (none from last.fm: the saved cover of this album, else of the one it was scrobbled with most often)
                target["image"] = await asyncio.to_thread(utl_m.database_cover, artist, album_name, True) if album_name else ""
                image_album     = album_name
                if not target["image"]:
                    cover, album = await asyncio.to_thread(utl_m.track_cover, artist, name)
                    if cover:
                        target["image"], image_album = cover, album
            custom     = await asyncio.to_thread(utl_m.custom_cover, artist, album_name) if album_name else ""
            if custom:
                target["image"], image_album = custom, album_name
            if not image_album:
                image_album = album_name or await asyncio.to_thread(utl_m.track_album, artist, name)
            target.update({"image_album": image_album,
                           "tags": [tag.lower() for tag in utl_mi.lastfm_tag_names(info.get("track") or {}, "toptags")],
                           "header": f"{utl_m.addendum_filter(artist, 'artist').strip()} - {utl_m.addendum_filter(name, 'track').strip()}"})

        if utl_m.is_placeholder_image(target["image"]):
            target["image"] = ""
        return target



    #########################################################################################################
    ##                                           matched artists                                           ##
    #########################################################################################################


    def matched_artists(target: dict, lfm_names: list[str]) -> list[str]:
        """artists of an album/track given without artist (most scrobbled spelling)"""
        cond, params = utl_m.condition(target)
        conFm = utl_m.fm_connection()
        curFm = conFm.cursor()
        counts = {}
        for placeholders, chunk in utl_m.name_chunks(lfm_names):
            for key, full, count in curFm.execute(f"SELECT artist_key, artist_full, COUNT(*) FROM scrobbles WHERE {cond} AND lfm_name IN ({placeholders}) GROUP BY artist_key, artist_full", params + chunk).fetchall():
                counts[(key, str(full))] = counts.get((key, str(full)), 0) + utl_s.force_integer(count)
        best = {}
        for (key, full), count in counts.items():
            if key not in best or count > best[key][1]:
                best[key] = (full, count)
        return sorted(full.lower() for full, _ in best.values())



    def matches_footer(kind: str, artists: list[str], stats: str = "", limit: int = 2048) -> str:
        """footer of an album/track without artist, the same in every command: 'artist matches: a, b' (shortened to the limit)
        and a line '<kind> - N potential artists - <stats>' (one artist: just 'album'/'track'), '' without artists"""
        if not artists:
            return ""
        info = f"\n{kind} - {len(artists)} potential artists" if len(artists) > 1 else f"\n{kind.split()[0]}"
        info += f" - {stats}" if stats else ""
        return utl_s.shorten("artist matches: " + ", ".join(artists), limit - len(info)) + info



    def top_matched_artist(target: dict, name_groups: list[list[str]]):
        """(artist_key, number of matched artists) of the artist with the most plays of an album/track given without artist, None without matches
        name_groups: lfm names whose plays count, the next group is only used if the previous one has no matches"""
        cond, params = utl_m.condition(target)
        conFm = utl_m.fm_connection()
        curFm = conFm.cursor()
        for lfm_names in name_groups:
            plays = {}
            for placeholders, chunk in utl_m.name_chunks(lfm_names):
                rows = curFm.execute(f"SELECT artist_key, COUNT(*) FROM scrobbles WHERE {cond} AND artist_key != '' AND lfm_name IN ({placeholders}) GROUP BY artist_key", params + chunk).fetchall()
                for key, count in rows:
                    plays[str(key)] = plays.get(str(key), 0) + utl_s.force_integer(count)
            if plays:
                return min(plays, key=lambda k: (-plays[k], k)), len(plays)
        return None



    def thumbnail(target: dict) -> str:
        """image of the target for an embed thumbnail, the NSFW picture for album covers (also those of tracks) marked as NSFW (depends on the server)"""
        album = target["name"] if target["type"] == "album" else target.get("image_album", "")
        return utl_m.thumbnail_cover(target.get("server"), target["artist"], album, target["image"])



    def match_note(target: dict) -> str:
        """footer note if an album/track without artist was assigned to the most played of several matching artists"""
        matches = target.get("artist_matches", 0)
        if matches <= 1:
            return ""
        return f"most played of {matches} matching artists (use --all to combine them)"

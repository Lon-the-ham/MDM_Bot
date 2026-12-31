import os
import sqlite3

from cogs.music.core.utl_music     import MusicUtils    as utl_m
from cogs.music.core.utl_scrobbles import ScrobbleUtils as utl_sc
from cogs.utils.utl_simple         import SimpleUtils   as utl_s

# CROWNS in the databases (per server, databases/<server id>/community.db)

CROWN_MIN_PLAYS = 30



class CrownUtils():

    #########################################################################################################
    ##                                                crowns                                               ##
    #########################################################################################################


    def server_ids_with_crowns() -> list[int]:
        """IDs of all server folders with a community database"""
        result = []
        for name in os.listdir("databases"):
            if name.isdigit() and os.path.isfile(f"databases/{name}/community.db"):
                result.append(int(name))
        return result



    def server_crowns(server_id: int) -> list[tuple]:
        """(artist_full, artist_key, holder, discord name, playcount) of all crowns of a server"""
        conC = sqlite3.connect(f'databases/{server_id}/community.db')
        curC = conC.cursor()
        return [(str(a or ""), str(k or ""), str(h or ""), str(d or ""), utl_s.force_integer(p)) for a, k, h, d, p in curC.execute("SELECT artist_full, artist_key, crown_holder, discord_name, playcount FROM scrobble_crowns").fetchall()]



    def remove_crowns_of(lfm_name: str) -> int:
        """removes the crowns of a last.fm user on all servers, returns number of removed crowns"""
        removed = 0
        for server_id in CrownUtils.server_ids_with_crowns():
            try:
                conC = sqlite3.connect(f'databases/{server_id}/community.db')
                curC = conC.cursor()
                curC.execute("DELETE FROM scrobble_crowns WHERE UPPER(crown_holder) = ?", (lfm_name.upper(),))
                conC.commit()
                if curC.rowcount > 0:
                    removed += curC.rowcount
            except Exception as e:
                utl_s.debug(f"Error while removing crowns of {lfm_name} on server {server_id}: {e}")
        return removed



    def move_crowns(old_name: str, new_name: str) -> int:
        """gives the crowns of a last.fm user on all servers to another last.fm name (e.g. a renamed account), returns number of moved crowns"""
        moved = 0
        for server_id in CrownUtils.server_ids_with_crowns():
            try:
                conC = sqlite3.connect(f'databases/{server_id}/community.db')
                curC = conC.cursor()
                curC.execute("UPDATE scrobble_crowns SET crown_holder = ? WHERE UPPER(crown_holder) = ?", (new_name, old_name.upper()))
                conC.commit()
                moved += max(curC.rowcount, 0)
            except Exception as e:
                utl_s.debug(f"Error while moving crowns of {old_name} to {new_name} on server {server_id}: {e}")
        return moved



    def clean_up_crowns(artist_keys: list[str] = ()) -> int:
        """recalculates the artist keys of all crowns (e.g. after alias changes) and keeps only the highest crown per artist, returns number of changed rows
        artist_keys: artists whose plays changed, their crowns get the current plays of the holder (with too few it's free until the next -wk)"""
        aliases = utl_sc.artist_alias_dict()
        names   = {name.lower(): name for name in utl_sc.all_lfm_names()} if artist_keys else {} # (crowns can have other capitals)
        changed = 0
        for server_id in CrownUtils.server_ids_with_crowns():
            try:
                crowns  = CrownUtils.server_crowns(server_id)
                best    = {}
                rekeyed = 0
                for artist_full, artist_key, holder, discord_name, playcount in crowns:
                    key = utl_m.compact_name(artist_full, "artist") if artist_full else artist_key
                    key = aliases.get(key, key)
                    plays = playcount
                    if artist_key in artist_keys or key in artist_keys:
                        plays = utl_m.plays(names.get(holder.lower(), holder), key)
                        if plays < CROWN_MIN_PLAYS:
                            continue
                    rekeyed += (key, plays) != (artist_key, playcount)
                    if key not in best or plays > best[key][4]:
                        best[key] = (artist_full, key, holder, discord_name, plays)
                if rekeyed == 0 and len(best) == len(crowns):
                    continue
                conC = sqlite3.connect(f'databases/{server_id}/community.db')
                curC = conC.cursor()
                curC.execute("DELETE FROM scrobble_crowns")
                curC.executemany("INSERT INTO scrobble_crowns VALUES (?,?,?,?,?,'')", list(best.values()))
                conC.commit()
                changed += rekeyed + len(crowns) - len(best)
            except Exception as e:
                utl_s.debug(f"Error while cleaning up crowns of server {server_id}: {e}")
        return changed

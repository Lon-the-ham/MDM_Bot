import asyncio

from cogs.music.core.utl_current_track import CurrentTrackUtils as utl_ct
from cogs.utils.utl_defaults           import BROWSER_HEADERS   as WEB_HEADERS
from cogs.utils.utl_simple             import SimpleUtils       as utl_s

# SHARED BY THE COMMANDS THAT READ WEB PAGES (Metal Archives, Rate Your Music, member timelines)

PAGE_TEXT_LIMIT = 2000 # characters per page of search results / discographies
BROWSER_HEADERS = dict(WEB_HEADERS, **{"Upgrade-Insecure-Requests": "1"})



class WebpageUtils():

    async def get(session, url: str, headers: dict, params: dict = None):
        return await asyncio.to_thread(session.get, url, headers=headers, params=params, timeout=20)



    def is_blocked(response) -> bool:
        """whether the response is a Cloudflare challenge/block page instead of actual content"""
        return response.status_code in [403, 503] and (response.headers.get("cf-mitigated") is not None or "cloudflare" in response.headers.get("server", "").lower())



    async def now_playing_search(ctx, with_album: bool) -> str:
        """'artist' or 'artist - album' of what the user is currently/last listening to, empty string if nothing found"""
        try:
            data = await utl_ct.current_track(ctx)
        except Exception as e:
            utl_s.debug(f"Error while trying to fetch current track for info search: {e}")
            return ""
        artist = data["artist"]
        album  = data["album"]
        if with_album and album:
            if album.endswith(")") and "(" in album and album.split("(")[0].strip():
                album = album.split("(")[0].strip() # remove e.g. (Remastered)
            return f"{artist} - {album}"
        return artist

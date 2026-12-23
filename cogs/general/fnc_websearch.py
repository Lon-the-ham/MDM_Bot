import asyncio
import discord
import os
import requests

from cogs.utils.utl_discord import DiscordUtils        as utl_d
from cogs.utils.utl_general import GeneralUtils        as utl_g
from cogs.utils.utl_simple  import SimpleUtils         as utl_s
from cogs.utils.utl_trans   import TransformationUtils as utl_t

try:
    from langdetect import detect
    langdetect_enabled = True
except ImportError:
    langdetect_enabled = False



IMAGE_BAD_URLS = [
    "https://cdn.",           # does not embed somehow
    "https://lookaside.",     # facebook and instagram pictures
    "https://www.tiktok.com", # tiktok
    "https://pbs.",
]
IMAGE_BAD_FORMATS = [".svg"]  # does not embed



class WebSearchFunctions():

    #########################################################################################################
    ##                                            helper                                                   ##
    #########################################################################################################


    async def get(ctx, url: str, params: dict, as_json: bool = True, token: str = None):
        headers = utl_g.bot_headers(ctx.bot)
        if token:
            headers["Authorization"] = f"Bearer {token}"
        response = await asyncio.to_thread(requests.get, url, headers=headers, params=params, timeout=15)
        if token and response.status_code in [401, 403]:
            # invalid or expired token: the request also works without
            utl_s.debug(f"Request with token refused ({response.status_code}), retrying without token")
            headers.pop("Authorization")
            response = await asyncio.to_thread(requests.get, url, headers=headers, params=params, timeout=15)
        if as_json:
            return response.json()
        return response




    #########################################################################################################
    ##                                         image search                                                ##
    #########################################################################################################


    def google_keys() -> tuple[str, str]:
        """(API key, search engine ID) of the google image search, empty strings if not set"""
        return (os.getenv("google_search_key") or "").strip(), (os.getenv("google_search_engine_id") or "").strip()



    async def google_request(ctx, query: str) -> dict:
        api_key, engine_id = WebSearchFunctions.google_keys()
        payload = {'key': api_key, 'cx': engine_id, 'hl': 'lang_en', 'q': query.strip(), 'safe': 'active', 'searchType': 'image'}
        return await WebSearchFunctions.get(ctx, 'https://customsearch.googleapis.com/customsearch/v1', payload)



    async def image_search(ctx, args: str) -> None:
        if args.strip() == "":
            await ctx.send("This command needs an argument.")
            return

        api_key, engine_id = WebSearchFunctions.google_keys()
        hint = "||(Ask mods to get an API key + Search Engine ID from developers.google.com)||"
        if not api_key:
            await ctx.send(f"Error: No API key provided. {utl_g.emoji('disappointed')}\n{hint}")
            return
        if not engine_id:
            await ctx.send(f"Error: No Search Engine ID provided. {utl_g.emoji('disappointed')}\n{hint}")
            return

        if not await utl_d.cooldown_check(ctx, "googlesearch"):
            return

        rjson = await WebSearchFunctions.google_request(ctx, args)
        if 'items' not in rjson:
            try:
                error_code   = rjson['error']['code']
                error_reason = (rjson['error'].get('details') or [{}])[0].get('reason', '?')
                if error_reason == 'RATE_LIMIT_EXCEEDED':
                    await ctx.send(f"Error ({error_code}): Reached API limit.\n(Only 100 queries per day.)")
                else:
                    await ctx.send(f"Error ({error_code}): Could not find image.\n(reason: {error_reason.lower().replace('_', ' ')})")
            except Exception as e:
                utl_s.debug("Error while compiling image search error message:", e)
                await ctx.send("Error: Could not find image.")
            return

        url = WebSearchFunctions.usable_image(rjson['items'])
        await ctx.send(url if url is not None else "Error: Found only bad URLs.")



    def usable_image(items: list[dict]) -> str:
        """some links/file formats don't work well with discord: first jpg/png, otherwise first usable link, None if there is none"""
        fallback = None
        for item in items:
            url = str(item.get('link') or "")
            if not url or url.startswith(tuple(IMAGE_BAD_URLS)) or url.endswith(tuple(IMAGE_BAD_FORMATS)):
                continue
            if ".jpg" in url or ".png" in url:
                return url
            if fallback is None:
                fallback = url
        return fallback



    async def google_image(ctx, query: str) -> str:
        """first usable image of a google image search without any message (no key, cooldown, error or nothing found: empty string)"""
        api_key, engine_id = WebSearchFunctions.google_keys()
        if not api_key or not engine_id or not query.strip() or not await utl_d.cooldown_check(ctx, "googlesearch", notify=False):
            return ""
        try:
            rjson = await WebSearchFunctions.google_request(ctx, query)
            return WebSearchFunctions.usable_image(rjson.get('items') or []) or ""
        except Exception as e:
            utl_s.debug(f"Error while searching a google image: {e}")
            return ""



    #########################################################################################################
    ##                                         wolfram alpha                                               ##
    #########################################################################################################


    async def calculate(ctx, args: str) -> None:
        if args.strip() == "":
            await ctx.send("Command needs arguments.")
            return

        api_key = (os.getenv("wolframalpha_id") or "").strip()
        if not api_key:
            await ctx.send(f"Error: No API key provided. {utl_g.emoji('disappointed')}\n||(Ask mods to get an API key from https://developer.wolframalpha.com/access)||")
            return

        if not await utl_d.cooldown_check(ctx, "wolframalpha"):
            return

        async with ctx.typing():
            try:
                response = await WebSearchFunctions.get(ctx, 'https://api.wolframalpha.com/v1/result', {'appid': api_key, 'i': args.strip()}, as_json=False)
                label    = "Result:" if response.status_code == 200 else "WolframAlpha Error:" # e.g. 501 for questions it can't answer, 403 for an invalid appid
                await ctx.send(f"`{label}` {utl_t.clean_text_escape_markdown(response.text)[:1900]}")
            except Exception as e:
                utl_s.debug(e)
                await ctx.send(f"`WolframAlpha Error:` {e}")



    #########################################################################################################
    ##                                           wikipedia                                                 ##
    #########################################################################################################


    def wikipedia_url(title: str) -> str:
        if langdetect_enabled:
            try:
                if detect(str(title)) == 'ja':
                    return 'https://ja.wikipedia.org/w/api.php'
            except Exception as e:
                utl_s.debug(f'Error detecting language: {e}')
        return 'https://en.wikipedia.org/w/api.php'



    async def wikipedia(ctx, args: str) -> None:
        # the token is optional (the API also works without, the token gives higher rate limits)
        token = (os.getenv("wikipedia_token") or "").strip() or None

        query = args.strip()
        if query == "":
            await ctx.send("Command needs arguments.")
            return

        if not await utl_d.cooldown_check(ctx, "wikipedia"):
            return

        async with ctx.typing():
            url = WebSearchFunctions.wikipedia_url(query)
            try:
                # summary and the page's own thumbnail (pageimages)
                data = await WebSearchFunctions.get(ctx, url, {"action": "query", "format": "json", "titles": query, "redirects": 1, "prop": "extracts|pageimages", "exintro": True, "explaintext": True, "exsentences": 5, "piprop": "thumbnail", "pithumbsize": 400}, token=token)
                page = next(iter(data['query']['pages'].values()))
                if "missing" in page:
                    await ctx.send("Wikipedia Error: Page not found")
                    return
                embed = discord.Embed(title=page.get('title', 'No title found')[:256], description=page.get('extract', 'No summary found')[:4096], color=discord.Color.blue())
                thumbnail = (page.get("thumbnail") or {}).get("source")
                if thumbnail:
                    embed.set_thumbnail(url=thumbnail)

                await ctx.send(embed=embed)

            except Exception as e:
                utl_s.debug(e)
                await ctx.send(f"Wikipedia Error: {e}")

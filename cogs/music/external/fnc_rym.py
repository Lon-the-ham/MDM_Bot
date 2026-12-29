import discord
import requests
import urllib.parse

from cogs.music.core.utl_music        import MusicUtils          as utl_m
from cogs.music.external.utl_rym      import RymUtils            as utl_rym, RYM_URL
from cogs.music.external.utl_webpages import WebpageUtils        as utl_web
from cogs.music.external.utl_webpages import PAGE_TEXT_LIMIT, BROWSER_HEADERS
from cogs.utils.utl_discord           import DiscordUtils        as utl_d
from cogs.utils.utl_general           import GeneralUtils        as utl_g
from cogs.utils.utl_geo               import ISO3166
from cogs.utils.utl_pages             import PageUtils           as utl_p
from cogs.utils.utl_simple            import SimpleUtils         as utl_s
from cogs.utils.utl_trans             import TransformationUtils as utl_t
try:
    from bs4 import BeautifulSoup
    bs4_enabled = True
except ImportError:
    bs4_enabled = False

# RATE YOUR MUSIC COMMAND: info about an artist, album or genre from the website

RYM_COLOUR = 0x1C6FB6



class RymFunctions():

    async def page(session, url: str, params: dict = None):
        """a parsed page, PermissionError if RYM blocked the request"""
        response = await utl_web.get(session, url, BROWSER_HEADERS, params)
        if utl_web.is_blocked(response):
            raise PermissionError("blocked by RateYourMusic")
        return BeautifulSoup(response.text, "html.parser")



    async def rate_your_music(ctx, args: str) -> None:
        """decides whether to fetch artist, album or genre"""
        if not bs4_enabled:
            await ctx.send("Error: Module bs4 (BeautifulSoup) is not installed.")
            return

        arguments = args.strip()
        if arguments == "":
            async with ctx.typing():
                arguments = await utl_web.now_playing_search(ctx, True)
            if " - " not in arguments or not all(x.strip() for x in arguments.split(" - ", 1)):
                await ctx.send("You need to provide an artist or a hyphen-separated `artist - album` pair.\nOr start with argument `genre:` to search for a genre." + (f"\n(Could not find an album for: {utl_t.clean_text(arguments)})" if arguments else ""))
                return

        if not await utl_d.cooldown_check(ctx, "rym"):
            return

        session = requests.session()
        async with ctx.typing():
            try:
                if arguments.lower().startswith("genre:"):
                    genre = '-'.join(arguments.split(":", 1)[1].lower().split())
                    await RymFunctions.rym_genre(ctx, session, genre)
                elif " - " in arguments:
                    await RymFunctions.rym_album(ctx, session, arguments)
                else:
                    artist, extra = [x.strip() for x in arguments.split(";", 1)] if ";" in arguments else (arguments, "")
                    await RymFunctions.rym_artist(ctx, session, artist, extra)
            except PermissionError:
                await ctx.send(f"RateYourMusic blocked the bot's request, please try again later. {utl_g.emoji('disappointed')}")
            except Exception as e:
                utl_s.debug(f"Error with RYM request: {e}")
                await ctx.send(f"Error while trying to fetch information from RateYourMusic. {utl_g.emoji('disappointed')}")



    async def rym_artist(ctx, session, artist: str, extra: str) -> None:
        """searches the artist (filtered by country/genre if given after a semicolon) and shows their discography"""
        soup = await RymFunctions.page(session, f"{RYM_URL}/search", {"searchterm": artist, "searchtype": "a"})

        if len(extra) == 2 and extra.upper() in ISO3166: # country code -> name as on RYM (e.g. 'Korea, Republic of' -> 'Korea')
            extra = ISO3166[extra.upper()].split(",")[0].split(" of ")[0]
        extra_key = utl_s.alphanum(extra)

        artist_url = ""
        for tr in soup.find_all("tr", class_="infobox"):
            a = tr.find("a", href=lambda h: h and h.startswith("/artist/"))
            if a is None:
                continue
            if extra_key and extra_key not in utl_s.alphanum(tr.get_text(" ")):
                continue
            artist_url = RYM_URL + a["href"]
            break

        if not artist_url:
            await ctx.send(f"Could not find artist. {utl_g.emoji('disappointed')}")
            return

        soup     = await RymFunctions.page(session, artist_url)
        h1       = soup.find("h1", class_="artist_name_hdr")
        name     = h1.get_text(" ", strip=True) if h1 else ""
        location = [a.get_text(strip=True) for a in soup.select("div.info_content a.location")]
        genres   = [a.get_text(strip=True) for a in soup.select("div.info_content a.genre")]

        albums = []
        live   = False
        for div in soup.find_all("div", class_=True):
            div_class = div["class"][0]
            if div_class == "disco_header_top":
                header = div.get_text(" ", strip=True)
                if header == "Appears On":
                    break
                live = "Live Album" in header
            elif div_class.startswith("disco_release"):
                albums.append({"rating": "", "ratings": "", "title": "", "url": "", "type": "", "year": ""})
            elif not albums:
                continue
            elif div_class.startswith("disco_avg_rating"):
                albums[-1]["rating"] = div.get_text(strip=True)
            elif div_class == "disco_ratings":
                albums[-1]["ratings"] = div.get_text(strip=True)
            elif div_class == "disco_mainline":
                a = div.find("a", href=True)
                if a is not None:
                    albums[-1]["title"] = a.get_text(strip=True)
                    albums[-1]["url"]   = a["href"]
                    kind = a["href"].split("/release/")[1].split("/")[0] if "/release/" in a["href"] else ""
                    albums[-1]["type"]  = "live album" if live and kind == "album" else kind
            elif div_class == "disco_subline":
                span = div.find("span")
                albums[-1]["year"] = span.get_text(strip=True) if span else ""

        escape = utl_t.clean_text_escape_markdown
        if not name and not albums:
            await ctx.send(f"Error while trying to fetch artist information. {utl_g.emoji('disappointed')}")
            return

        header = f"**{escape(name)}**" if name else f"`{artist.lower()}`"
        if location:
            header += "\nLocation: " + escape(', '.join(location))
        if genres:
            header += "\nGenres: " + escape(', '.join(genres))
        lines = [header, ""]

        release_count = {}
        previous_type = ""
        shown = 0
        for album in albums:
            kind = album["type"]
            release_count[kind] = release_count.get(kind, 0) + 1
            if kind.lower() in ["single", "musicvideo", "live album", "comp", "unauth"]:
                continue
            if kind != previous_type:
                lines.append(f"**{kind.upper() if kind == 'ep' else kind.capitalize()}(s):**")
            # (a link text is parsed on its own: its underscores only escaped if they can format, elsewhere all)
            title = utl_t.escape_link_text(album["title"]) if album["url"] else utl_t.clean_text_escape_markdown(album["title"])
            title = f"**{title}**" if kind.lower() == "album" else title
            if album["url"]:
                title = f"[{title}]({RYM_URL}{album['url']})"
            lines.append(f"{title} {album['year']} : `{album['rating'] or '?'}` ({album['ratings']})")
            previous_type = kind
            shown += 1
        if albums and shown == 0:
            lines.append("*no Albums or EPs found*")

        # the discography is split into pages (stored in the database, so the buttons keep working)
        footer = ', '.join(f"{n} {k or 'other'}(s)" for k, n in release_count.items())[:1900]
        pages  = []
        for text in utl_d.chunk_text(lines, PAGE_TEXT_LIMIT):
            page = discord.Embed(title="RateYourMusic Artist Info", description=text, url=artist_url, color=RYM_COLOUR)
            if footer:
                page.set_footer(text=footer)
            pages.append(page)
        await utl_p.send(ctx, "rym artist", pages, numbered=True)



    async def rym_album(ctx, session, arguments: str) -> None:
        """searches the release, then fetches the release page"""
        soup = await RymFunctions.page(session, f"{RYM_URL}/search", {"searchterm": arguments, "searchtype": "l"})
        link = soup.find("a", class_="searchpage", href=True)
        if link is None:
            await ctx.send("Could not find release on RateYourMusic.")
            return

        album_url = RYM_URL + link["href"]
        soup      = await RymFunctions.page(session, album_url)

        artist, album = "???", "???"
        container = soup.find("div", id=lambda i: i and i.startswith("media_link_button_container"))
        if container is not None:
            artist = str(container.get("data-artists") or "???").strip()
            album  = str(container.get("data-albums") or "???").strip()

        def meta(prop: str) -> str:
            tag = soup.find("meta", itemprop=prop)
            return str(tag.get("content")).strip() if tag is not None and tag.get("content") else ""

        if album == "???":
            album = meta("name") or album
        rating = meta("ratingValue") or "?"
        count  = meta("ratingCount") or "?"

        cover = ""
        for img in soup.find_all("img"):
            for link in str(img.get("src") or img.get("srcset") or "").split(","):
                link = link.strip().split(" ")[0]
                if link.endswith((".jpg", ".png", ".webp")):
                    cover = link
                    break
            if cover:
                break

        date_span   = soup.find("span", class_=lambda c: c and c.startswith("issue_year"))
        date        = str(date_span.get("title") or "").strip() if date_span else ""
        primary     = [a.get_text(strip=True) for a in soup.select("span.release_pri_genres a")]
        secondary   = [a.get_text(strip=True) for a in soup.select("span.release_sec_genres a")]
        descriptors = [d.strip() for span in soup.select("span.release_pri_descriptors") for d in span.get_text().split(",") if d.strip()]

        escape       = utl_t.clean_text_escape_markdown
        description  = f"**{escape(album)}**\nby {escape(artist)}\n{escape(date)}\n\n"
        description += f"**Primary genres:**\n{escape(', '.join(primary))}\n" if primary else "(no primary genre given)\n"
        description += f"**Secondary genres:**\n{escape(', '.join(secondary))}\n" if secondary else "(no secondary genre given)\n"
        if descriptors:
            description += "\n**Descriptors:** " + escape(', '.join(descriptors)) + "\n"
        description += f"\n**Rating Avg.:** `{rating}` (rated by {count})"

        embed = discord.Embed(title="RateYourMusic Album Info", description=description[:4096], url=album_url, color=RYM_COLOUR)
        cover = utl_m.thumbnail_cover(ctx.guild, artist, album, cover) # (the NSFW picture for covers marked as NSFW)
        if cover:
            embed.set_thumbnail(url=utl_rym.full_url(cover))
        await ctx.send(embed=embed)



    async def rym_genre(ctx, session, genre: str) -> None:
        genre_url = f"{RYM_URL}/genre/{urllib.parse.quote(genre)}/"
        soup      = await RymFunctions.page(session, genre_url)

        detail_text = ""
        span = soup.find("span", class_="rendered_text")
        if span is not None:
            detail_text = BeautifulSoup(str(span).split("<br", 1)[0], "html.parser").get_text().strip()

        top_releases = []
        for div in soup.find_all("div", class_="page_section_charts_carousel_title"):
            release = div.find("a", class_="release", href=True)
            artist  = div.find("a", class_="artist")
            if release is not None and artist is not None and release.get_text(strip=True) and artist.get_text(strip=True):
                top_releases.append(f"`{len(top_releases)+1}.` {utl_t.clean_text_escape_markdown(artist.get_text(strip=True))} - [{utl_t.escape_link_text(release.get_text(strip=True))}]({RYM_URL}{release['href']})")

        if not top_releases and not detail_text:
            await ctx.send(f"Error: could not find genre. {utl_g.emoji('disappointed')}")
            return

        top_text = ("**Top Releases:**\n" + '\n'.join(top_releases)) if top_releases else ""
        detail_text = utl_s.shorten(utl_t.clean_text_escape_markdown(detail_text), 4090 - len(top_text))
        description = '\n\n'.join(x for x in [detail_text, top_text] if x)

        embed = discord.Embed(title="RateYourMusic Genre Info", description=description[:4096], url=genre_url, color=RYM_COLOUR)
        await ctx.send(embed=embed)

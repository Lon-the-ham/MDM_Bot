import asyncio
import discord
import io

from cogs.music.charts.utl_charts              import ChartUtils        as utl_ch
from cogs.music.charts.utl_charts              import LOOKUP_PARALLEL
from cogs.music.core.utl_music                 import MusicUtils        as utl_m
from cogs.music.core.utl_targets               import TargetUtils       as utl_tg
from cogs.music.maintenance.utl_image_requests import ImageRequestUtils as utl_ir
from cogs.utils.utl_discord                    import DiscordUtils      as utl_d
from cogs.utils.utl_fonts                      import FontStack
from cogs.utils.utl_general                    import GeneralUtils      as utl_g
from cogs.utils.utl_simple                     import SimpleUtils       as utl_s

try:
    from PIL import Image, ImageDraw
except ImportError:
    pass # the commands are turned off via ChartUtils.check_image_charts_enabled

# ARTIST ALBUM CHART: artist image with the top 9 albums of that artist on a server (or of certain users) on a template background

SERVER_TEMPLATE = "other/resources/artistalbumchart_template.jpg"
USER_TEMPLATE   = "other/resources/artistalbumchart_template2.jpg"
ALBUM_SLOTS     = 9
USER_LINES      = 5
ARTIST_SIZE     = 384
ALBUM_SIZE      = 207
BUFFER          = 5
CAPTION_WIDTH   = 288
ARTIST_POSITION = (96, 43)
ALBUM_POSITIONS = [(602, 43), (930, 43), (1255, 43), (602, 318), (930, 318), (1255, 318), (602, 593), (930, 593), (1255, 593)]
USERS_TITLE     = (96, 581)
USER_POSITIONS  = [(96, 627), (96, 673), (96, 719), (96, 765), (96, 811)]



class ArtistChartFunctions():

    #########################################################################################################
    ##                                              data                                                   ##
    #########################################################################################################


    def album_plays(lfm_names: list[str], artist_key: str):
        """(albums: [(album name, plays)] sorted, users: [(lfm_name, plays)] sorted, total plays)"""
        conFm = utl_m.fm_connection()
        curFm = conFm.cursor()
        placeholders = ','.join('?' for _ in lfm_names)
        rows  = curFm.execute(f"SELECT lfm_name, album_key, album_full, COUNT(*) FROM scrobbles WHERE artist_key = ? AND lfm_name IN ({placeholders}) GROUP BY lfm_name, album_key, album_full",
                              [artist_key] + list(lfm_names)).fetchall()
        album_plays, user_plays, spellings = {}, {}, {}
        for lfm_name, album_key, album_full, count in rows:
            count = utl_s.force_integer(count)
            user_plays[lfm_name] = user_plays.get(lfm_name, 0) + count
            if not album_key:
                continue
            album_plays[album_key] = album_plays.get(album_key, 0) + count
            spellings.setdefault(album_key, {})
            spellings[album_key][album_full] = spellings[album_key].get(album_full, 0) + count
        albums = sorted(((str(max(spellings[k].items(), key=lambda x: x[1])[0] or k), n) for k, n in album_plays.items()), key=lambda x: x[1], reverse=True)
        users  = sorted(user_plays.items(), key=lambda x: x[1], reverse=True)
        return albums, users, sum(user_plays.values())



    #########################################################################################################
    ##                                            rendering                                                ##
    #########################################################################################################


    def fonts() -> dict:
        """fonts with fallback fonts for other scripts (CJK, arabic, ...), see utl_fonts"""
        return {"normal": FontStack(24), "small": FontStack(20), "large": FontStack(30), "user": FontStack(22)}



    def render(scope: str, artist_image, header_lines: list[str], albums: list[tuple], users_title: str, users: list[tuple]) -> bytes:
        """artist_image: its content or None, albums: (caption lines, image content), users: (name, plays)"""
        collage = Image.open(SERVER_TEMPLATE if scope == "server" else USER_TEMPLATE).convert("RGB")
        font    = ArtistChartFunctions.fonts()
        draw    = ImageDraw.Draw(collage)
        _, _, _, line_height = font["normal"].bbox("Ff Gg Jj Pp Qq Yy Zz")

        # artist image and title
        x, y = ARTIST_POSITION
        collage.paste(utl_ch.cell_image(artist_image, ARTIST_SIZE), (x, y))
        for k, line in enumerate(header_lines):
            line_font = font["large"] if k == 0 else font["normal"]
            line, w   = line_font.fit(line, ARTIST_SIZE)
            line_font.draw(draw, (x + (ARTIST_SIZE - w) // 2, y + ARTIST_SIZE + 2 * (1 + k) * BUFFER + line_height * k), line, (255, 255, 255))

        # albums with name and plays
        for (lines, content), (x, y) in zip(albums, ALBUM_POSITIONS):
            collage.paste(utl_ch.cell_image(content, ALBUM_SIZE), (x, y))
            for k, line in enumerate(lines):
                line_font = font["normal"] if k == 0 else font["small"]
                line, w   = line_font.fit(line, CAPTION_WIDTH)
                line_font.draw(draw, (x - (CAPTION_WIDTH - ALBUM_SIZE) // 2 + (CAPTION_WIDTH - w) // 2, y + ALBUM_SIZE + BUFFER + line_height * k), line, (255, 255, 255))

        # top listeners
        if users_title:
            x, y = USERS_TITLE
            _, w = font["user"].fit(users_title, ARTIST_SIZE)
            font["user"].draw(draw, (x + (ARTIST_SIZE - w) // 2, y), users_title, (255, 255, 255))
        for (name, plays), (x, y) in zip(users, USER_POSITIONS):
            _, _, w2, _ = font["user"].bbox(str(plays))
            name, _     = font["user"].fit(name, ARTIST_SIZE - w2 - 3 * BUFFER)
            font["user"].draw(draw, (x + BUFFER, y + BUFFER), name, (255, 255, 255))
            font["user"].draw(draw, (x + ARTIST_SIZE - BUFFER - w2, y + BUFFER), str(plays), (255, 255, 255))

        output = io.BytesIO()
        collage.save(output, "JPEG")
        return output.getvalue()



    #########################################################################################################
    ##                                             command                                                 ##
    #########################################################################################################


    def display_name(ctx, lfm_name: str) -> str:
        if ctx.guild is None:
            return lfm_name
        name = utl_m.lfm_to_member_name(ctx.guild, lfm_name)
        return lfm_name if name.startswith("lfm:") else name



    async def artist_chart(ctx, text: str, scope: str) -> None:
        """scope 'server' (all server members) or 'user' (the author or mentioned users)"""
        user_ids, rest = [], []
        for arg in text.replace(">", "> ").replace("<@", " <@").split():
            user_id = utl_s.user_id(arg, plain=len(arg) > 16)
            if scope == "user" and user_id is not None:
                user_ids.append(user_id)
            else:
                rest.append(arg)

        if scope == "server":
            members   = utl_m.server_lfm_members(ctx.guild, ["wk_banned"])
            lfm_names = list(members)
        else:
            accounts  = utl_m.lfm_accounts()
            lfm_names = []
            for user_id in user_ids or [ctx.author.id]:
                account = accounts.get(user_id)
                if account is not None and not account[1].startswith("scrobble_banned") and account[0] not in lfm_names:
                    lfm_names.append(account[0])
        if not lfm_names:
            if scope == "server":
                await ctx.send("No one on this server has a last.fm account set.")
            elif not user_ids:
                await ctx.send(utl_m.no_account_text(ctx.bot.prfx))
            else:
                await ctx.send("None of these users has a (usable) last.fm account.")
            return

        async with ctx.typing():
            target = await utl_tg.find_target(ctx, ' '.join(rest), "artist", fetch_tags=False, check_image=False) # (the chart shows no tags or artist image: no requests for them)
            if target is None:
                return

            albums, users, total = await asyncio.to_thread(ArtistChartFunctions.album_plays, lfm_names, target["artist_key"])
            if total == 0:
                await utl_d.safe_reply(ctx, f"No one has listened to this artist. {utl_g.emoji('disappointed')}" if scope == "server" or len(lfm_names) > 1 else f"No scrobbles of this artist found. {utl_g.emoji('disappointed')}")
                return

            artist = target["artist"]
            limit  = asyncio.Semaphore(LOOKUP_PARALLEL)
            own    = await asyncio.to_thread(utl_ir.own_images, ctx.author.id) if scope == "user" and set(user_ids) <= {ctx.author.id} else {} # (images the user requested, only in their own chart)

            async def artist_lookup():
                async with limit:
                    image = utl_ir.own_image(own, artist) or await utl_ch.artist_image(artist)
                    return (await asyncio.to_thread(utl_ch.image_links, ctx.guild, artist, "", image))[0]

            async def album_lookup(album: str):
                async with limit:
                    image = utl_ir.own_image(own, artist, album) or await utl_ch.album_image(ctx, artist, album)
                    return await asyncio.to_thread(utl_ch.image_links, ctx.guild, artist, album, image)

            # the artist image and the covers are looked up in parallel
            # (the image via artist_image, not the one of find_target: the same saved image, but with spotify searched again when outdated)
            top_albums = albums[:ALBUM_SLOTS]
            links, *covers = await asyncio.gather(artist_lookup(), *(album_lookup(album) for album, _ in top_albums))
            items      = [([utl_m.addendum_filter(album, "album").strip() or album, f"{plays} plays"], cover) for (album, plays), (cover, _) in zip(top_albums, covers)]
            spoiler    = any(album_spoiler for _, album_spoiler in covers)
            if items:
                links = links + items[0][1] # cover of the top album if there is no artist image or it can't be loaded

            artist_shown = utl_m.addendum_filter(artist, "artist").strip()
            listeners    = sum(1 for _, n in users if n > 0)
            if scope == "server":
                header      = [artist_shown, f"Top albums on {ctx.guild.name}", f"({total} plays total from {listeners} listeners)"]
                users_title = ""
                user_lines  = [(ArtistChartFunctions.display_name(ctx, name), n) for name, n in users[:USER_LINES] if n > 0]
            elif len(lfm_names) == 1:
                header      = [artist_shown, f"{ArtistChartFunctions.display_name(ctx, lfm_names[0])}'s fav albums", f"({total} plays total)"]
                users_title, user_lines = "", []
            else:
                header      = [artist_shown, f"{len(lfm_names)} users' fav albums", f"({total} plays total)"]
                played      = dict(users)
                ranking     = sorted(lfm_names, key=lambda name: played.get(name, 0), reverse=True)
                users_title = f"{min(len(lfm_names), USER_LINES)} top users:"
                user_lines  = [(ArtistChartFunctions.display_name(ctx, name), played.get(name, 0)) for name in ranking[:USER_LINES]]

            try:
                ((_, artist_image), *items), failed = await asyncio.to_thread(utl_ch.load_images, [("", links), *items])
                picture = await asyncio.to_thread(ArtistChartFunctions.render, scope, artist_image, header, items, users_title, user_lines)
            except Exception as e:
                utl_s.debug(f"Error while rendering artist album chart: {e}")
                await utl_d.safe_reply(ctx, f"Error while creating the chart image: {e}")
                return

        filename = ("SPOILER_" if spoiler else "") + f"{scope}_artist_album_chart.jpg"
        await utl_d.safe_reply(ctx, f"`[{failed}]`" if failed else None, file=discord.File(io.BytesIO(picture), filename=filename))

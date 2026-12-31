import asyncio
import csv
import html
import io
import sqlite3

from cogs.music.core.utl_music   import TITLE_SIMILARITY
from cogs.music.core.utl_music   import MusicUtils   as utl_m
from cogs.music.external.utl_rym import RymUtils     as utl_rym
from cogs.utils.utl_discord      import DiscordUtils as utl_d
from cogs.utils.utl_general      import GeneralUtils as utl_g

# RATEYOURMUSIC RATINGS: users import the CSV export of their own ratings, the now playing commands with customisable tags (-npx etc.) show them as stars
# table rym_ratings in userdata.db: one row per user and (artist key without alias, album key), ratings from 1 (half a star) to 10 (5 stars)

EXPORT_COLUMNS   = ["first name", "last name", "first name localized", "last name localized", "title", "rating"] # (of the RYM export, its header has some extra spaces)
EXPORT_MAX_BYTES = 10_000_000



class RatingFunctions():

    #########################################################################################################
    ##                                             import                                                  ##
    #########################################################################################################


    def parse_export(content: bytes) -> tuple[dict, int]:
        """({(artist key, album key): rating}, number of rated albums) of a RYM export, ValueError if it's another file
        albums that can't be told apart by name are left out if their ratings differ"""
        try:
            rows = list(csv.reader(io.StringIO(content.decode("utf-8-sig", errors="replace"), newline="")))
        except csv.Error:
            rows = []
        header = [name.strip().lower() for name in rows[0]] if rows else []
        if not set(EXPORT_COLUMNS) <= set(header):
            raise ValueError("this is no export of RateYourMusic ratings")
        columns = [header.index(name) for name in EXPORT_COLUMNS]

        found, rated = {}, 0
        for row in rows[1:]:
            if len(row) < len(header):
                continue
            first, last, first_local, last_local, title, rating = [html.unescape(row[i]).strip() for i in columns] # (the export has '&amp;' for '&')
            rating = utl_rym.number(rating, 1, 10)
            if not rating: # (0: only in the collection, not rated)
                continue
            rated  += 1
            names   = [f"{first} {last}", f"{first_local} {last_local}"]
            names  += [part for name in names if " / " in name for part in name.split(" / ")] # (split releases)
            for artist_key in set().union(*(utl_rym.name_keys(name.strip(), "artist") for name in names)):
                for album_key in utl_rym.name_keys(title, "album"):
                    found.setdefault((artist_key, album_key), set()).add(rating)
        return {pair: ratings.pop() for pair, ratings in found.items() if len(ratings) == 1}, rated



    def save(user_id: int, ratings: dict) -> bool:
        """replaces the user's ratings, returns whether there were any before"""
        conU     = sqlite3.connect('databases/userdata.db')
        curU     = conU.cursor()
        replaced = curU.execute("DELETE FROM rym_ratings WHERE user_id = ?", (user_id,)).rowcount > 0
        curU.executemany("INSERT INTO rym_ratings VALUES (?, ?, ?, ?)", [(user_id, *pair, rating) for pair, rating in ratings.items()])
        conU.commit()
        return replaced



    async def import_ratings(ctx, args: str) -> None:
        if args.strip().lower() in ["remove", "delete", "clear"]:
            removed = await asyncio.to_thread(RatingFunctions.save, ctx.author.id, {})
            await utl_d.safe_reply(ctx, "Removed your RateYourMusic ratings." if removed else "You have no imported RateYourMusic ratings.")
            return
        attachment = ctx.message.attachments[0] if ctx.message.attachments else None
        if attachment is None or not attachment.filename.lower().endswith((".csv", ".txt")): # (some get the export as .csv.txt)
            await utl_d.safe_reply(ctx, f"Please attach the `.csv` or `.txt` file of your RateYourMusic export to the command. `{ctx.bot.prfx}rymimport remove` removes your imported ratings.")
            return
        if attachment.size > EXPORT_MAX_BYTES:
            await utl_d.safe_reply(ctx, f"Error: The file is too large (at most {EXPORT_MAX_BYTES // 1_000_000} MB).")
            return
        async with ctx.typing():
            try:
                ratings, rated = await asyncio.to_thread(RatingFunctions.parse_export, await attachment.read())
            except ValueError as e:
                await utl_d.safe_reply(ctx, f"Error: Could not import the file, {e}.")
                return
            if not ratings: # (keeps the old ones)
                await utl_d.safe_reply(ctx, "Error: There are no ratings in this file.")
                return
            replaced = await asyncio.to_thread(RatingFunctions.save, ctx.author.id, ratings)
        await utl_d.safe_reply(ctx, f"Imported your ratings of {rated:,} album{'' if rated == 1 else 's'}{' (replacing the old ones)' if replaced else ''}. `{ctx.bot.prfx}npx` now shows them as stars.")



    #########################################################################################################
    ##                                              stars                                                  ##
    #########################################################################################################


    def rating(user_id: int, artist: str, album: str) -> int:
        """the user's rating of an album (1 to 10), 0 if there is none; with the current artist and album aliases"""
        artist_key, album_key = utl_m.release_keys(artist, album)
        if not artist_key or not album_key:
            return 0
        conU  = sqlite3.connect('databases/userdata.db')
        keys  = [album_key] + [alias for (alias,) in utl_m.fm_connection().execute("SELECT album_alias FROM namealias_releases WHERE artist_key = ? AND album_key = ?", (artist_key, album_key))]
        found = [row for key in keys for row in conU.execute("SELECT artist_key, rating FROM rym_ratings WHERE user_id = ? AND album_key = ?", (user_id, key))]
        rating = next((rating for key, rating in found if key == artist_key or utl_m.artist_alias(key) == artist_key), 0)
        if rating or not album_key.isascii():
            return rating

        # Cyrillic and Greek titles, if the player sends them in Latin letters: the most similar one of the artist
        others  = conU.execute("SELECT artist_key, album_key, rating FROM rym_ratings WHERE user_id = ? AND album_key GLOB '*[^ -~]*'", (user_id,)).fetchall()
        similar = [(utl_m.title_similarity(album, title), rating) for key, title, rating in others if key == artist_key or utl_m.artist_alias(key) == artist_key]
        best    = max((value for value, _ in similar), default=0)
        ratings = {rating for value, rating in similar if value == best}
        return ratings.pop() if best >= TITLE_SIMILARITY and len(ratings) == 1 else 0



    def stars(rating: int) -> str:
        """10 -> 5 full stars, 7 -> 3 full ones, a half one and an empty one, '' without rating"""
        if not rating:
            return ""
        full, half = divmod(rating, 2)
        return utl_g.emoji("star_full") * full + utl_g.emoji("star_half") * half + utl_g.emoji("star_empty") * (5 - full - half)

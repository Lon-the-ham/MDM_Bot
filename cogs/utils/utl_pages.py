import discord
import json
import sqlite3

from cogs.utils.utl_simple  import SimpleUtils  as utl_s

# MULTI PAGE EMBEDS STORED IN THE DATABASE (tracking.db: reaction_embeds_multipage, reaction_embeds_multipage_current)
# unlike DiscordUtils.embed_pages they don't time out: every reaction (also after a reboot) loads the respective page from the database
# old entries are removed by the daily clean up of the time loops (after a year)

# embed type -> buttons: "chapters" are emojis that jump to the first page of chapter 1, 2, ..., "navigation" adds back/forward buttons
PAGE_TYPES = {
    "metal archives band":   {"chapters": ["ℹ️", "💽", "👥", "♻️"], "navigation": False},
    "metal archives search": {"chapters": [],                     "navigation": True},
    "rym artist":            {"chapters": [],                     "navigation": True},
    "taste comparison":      {"chapters": ["🎸", "🎼"],           "navigation": False}, # artists, genres
}
DEFAULT_PAGE_TYPE = {"chapters": [], "navigation": True}
FIRST, BACK, FORWARD, LAST = "⏮️", "◀️", "▶️", "⏭️" # (also the buttons of DiscordUtils.embed_pages)



class PageUtils():

    #########################################################################################################
    ##                                    multi page reaction embeds                                       ##
    #########################################################################################################


    def buttons(embed_type: str, page_count: int) -> list[str]:
        settings   = PAGE_TYPES.get(embed_type, DEFAULT_PAGE_TYPE)
        navigation = []
        if settings["navigation"] and page_count > 1:
            navigation = [FIRST, BACK, FORWARD, LAST] if page_count > 2 else [BACK, FORWARD]
        return navigation + settings["chapters"]



    def to_row(embed: discord.Embed) -> dict:
        return {
            "title":           embed.title or "",
            "url":             embed.url or "",
            "thumbnail":       (embed.thumbnail.url or "") if embed.thumbnail else "",
            "color":           embed.colour.value if embed.colour else 0,
            "content":         embed.description or "",
            "fields_titles":   json.dumps([field.name for field in embed.fields]),
            "fields_contents": json.dumps([[field.value, field.inline] for field in embed.fields]),
            "footer":          (embed.footer.text or "") if embed.footer else "",
            "author_name":     (embed.author.name or "") if embed.author else "",
            "author_url":      (embed.author.url or "") if embed.author else "",
            "author_icon":     (embed.author.icon_url or "") if embed.author else "",
        }



    def from_row(title, url, thumbnail, color, content, fields_titles, fields_contents, footer, author_name, author_url, author_icon) -> discord.Embed:
        embed = discord.Embed(title=title or None, url=url or None, description=content or None, color=utl_s.force_integer(color))
        if thumbnail:
            embed.set_thumbnail(url=thumbnail)
        try:
            for name, (value, inline) in zip(json.loads(fields_titles or "[]"), json.loads(fields_contents or "[]")):
                embed.add_field(name=name, value=value, inline=inline)
        except Exception as e:
            utl_s.debug(f"Error while loading embed fields from database: {e}")
        if footer:
            embed.set_footer(text=footer)
        if author_name:
            embed.set_author(name=author_name, url=author_url or None, icon_url=author_icon or None)
        return embed



    async def send(ctx, embed_type: str, pages: list[discord.Embed], chapters: list[int] = None, numbered: bool = False, message=None):
        """sends (or edits message into) the first page, saves all pages and adds the buttons, returns the message
        chapters: chapter number of each page (for chapter buttons), numbered: adds 'page x/n' to the footers"""
        if numbered and len(pages) > 1:
            for i, page in enumerate(pages, start=1):
                text = f"page {i}/{len(pages)}" + (f" - {page.footer.text}" if page.footer and page.footer.text else "")
                page.set_footer(text=text[:2048])

        if message is None:
            # (like utl_d.safe_reply, which can't be imported here: utl_discord imports this module)
            message = await ctx.send(embed=pages[0], reference=ctx.message.to_reference(fail_if_not_exists=False), mention_author=False)
        else:
            await message.edit(embed=pages[0])
        if len(pages) == 1:
            return message

        PageUtils.save(ctx, message, embed_type, pages, chapters or [1] * len(pages))
        for button in PageUtils.buttons(embed_type, len(pages)):
            try:
                await message.add_reaction(button)
            except Exception as e:
                utl_s.debug(f"Error while adding page button: {e}")
        return message



    def save(ctx, message, embed_type: str, pages: list[discord.Embed], chapters: list[int]) -> None:
        now      = utl_s.utcnow()
        guild_id = ctx.guild.id if ctx.guild else 0
        conT = sqlite3.connect('databases/tracking.db')
        curT = conT.cursor()
        curT.execute("DELETE FROM reaction_embeds_multipage WHERE channel_id = ? AND message_id = ?", (message.channel.id, message.id))
        curT.execute("DELETE FROM reaction_embeds_multipage_current WHERE channel_id = ? AND message_id = ?", (message.channel.id, message.id))
        for page, (embed, chapter) in enumerate(zip(pages, chapters), start=1):
            row = PageUtils.to_row(embed)
            curT.execute("INSERT INTO reaction_embeds_multipage VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                         (embed_type, guild_id, message.channel.id, message.id, ctx.bot.user.id, ctx.author.id, page, chapter,
                          row["title"], row["url"], row["thumbnail"], row["color"], row["content"], row["fields_titles"], row["fields_contents"], row["footer"],
                          row["author_name"], row["author_url"], row["author_icon"], str(ctx.author.name), str(ctx.guild.name) if ctx.guild else "", str(getattr(ctx.channel, "name", "DM")), now))
        curT.execute("INSERT INTO reaction_embeds_multipage_current VALUES (?, ?, ?, ?, ?, ?)", (embed_type, guild_id, message.channel.id, message.id, 1, now))
        conT.commit()



    def next_page(react: str, embed_type: str, current: int, chapters: list[int]):
        """page (1-based) to show after the reaction, None if the reaction isn't a button of this embed"""
        count    = len(chapters)
        settings = PAGE_TYPES.get(embed_type, DEFAULT_PAGE_TYPE)
        if settings["navigation"]:
            if react == FIRST:
                return 1
            if react == LAST:
                return count
            if react == BACK:
                return max(current - 1, 1)
            if react == FORWARD:
                return min(current + 1, count)
        chapter_buttons = settings["chapters"]
        if react in chapter_buttons:
            chapter = chapter_buttons.index(react) + 1
            return next((i for i, c in enumerate(chapters, start=1) if c == chapter), current)
        return None



    async def handle_reaction(bot, payload) -> bool:
        """turns the page of a stored multi page embed, returns True if the message is one"""
        conT  = sqlite3.connect('databases/tracking.db')
        curT  = conT.cursor()
        found = curT.execute("SELECT embed_type, current_page FROM reaction_embeds_multipage_current WHERE channel_id = ? AND message_id = ?", (payload.channel_id, payload.message_id)).fetchone()
        if found is None:
            return False
        embed_type, current = str(found[0]), utl_s.force_integer(found[1])
        rows = curT.execute("""SELECT page, chapter, title, url, thumbnail, color, content, fields_titles, fields_contents, footer, author_name, author_url, author_icon
                               FROM reaction_embeds_multipage WHERE channel_id = ? AND message_id = ? ORDER BY page ASC""", (payload.channel_id, payload.message_id)).fetchall()
        if not rows:
            return True

        react = str(payload.emoji)
        page  = PageUtils.next_page(react, embed_type, current, [utl_s.force_integer(r[1]) for r in rows])
        if page is None:
            return True # other reactions stay

        channel = bot.get_channel(payload.channel_id) or await bot.fetch_channel(payload.channel_id)
        message = await channel.fetch_message(payload.message_id)
        if page != current:
            await message.edit(embed=PageUtils.from_row(*rows[page - 1][2:]))
            curT.execute("UPDATE reaction_embeds_multipage_current SET current_page = ? WHERE channel_id = ? AND message_id = ?", (page, payload.channel_id, payload.message_id))
            conT.commit()
        try:
            user = payload.member or await bot.fetch_user(payload.user_id)
            await message.remove_reaction(payload.emoji, user)
        except Exception:
            pass # no permission or in DMs
        return True



    #########################################################################################################
    ##                                   single page reaction embeds                                       ##
    #########################################################################################################
    # bot embeds that respond to reactions (tracking.db: reaction_embeds_singlepage), handled in prc_eventresponse:
    # recommendations (add to memo), pingterests (join/leave), tag reminders (dismiss)


    def save_single(bot, embed_type: str, message, invoker) -> None:
        guild = message.guild
        conT  = sqlite3.connect('databases/tracking.db')
        conT.cursor().execute("INSERT INTO reaction_embeds_singlepage VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                              (embed_type, guild.id if guild else 0, message.channel.id, message.id, bot.user.id, invoker.id, str(invoker.name),
                               str(guild.name) if guild else "", str(getattr(message.channel, "name", "DM")), utl_s.utcnow()))
        conT.commit()



    def find_single(channel_id: int, message_id: int):
        """(embed type, invoker id) of a saved single page reaction embed, None if the message isn't one"""
        conT  = sqlite3.connect('databases/tracking.db')
        found = conT.cursor().execute("SELECT embed_type, invoker_id FROM reaction_embeds_singlepage WHERE channel_id = ? AND message_id = ?", (channel_id, message_id)).fetchone()
        return (str(found[0]), utl_s.force_integer(found[1])) if found else None



    def delete_single(channel_id: int, message_id: int) -> None:
        conT = sqlite3.connect('databases/tracking.db')
        conT.cursor().execute("DELETE FROM reaction_embeds_singlepage WHERE channel_id = ? AND message_id = ?", (channel_id, message_id))
        conT.commit()

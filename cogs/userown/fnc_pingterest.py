import discord
import sqlite3

from cogs.utils.utl_discord  import DiscordUtils        as utl_d
from cogs.utils.utl_general  import GeneralUtils        as utl_g
from cogs.utils.utl_pages    import PageUtils           as utl_p
from cogs.utils.utl_simple   import SimpleUtils         as utl_s
from cogs.utils.utl_trans    import TransformationUtils as utl_t



PINGTEREST_COLOUR = 0xFBCEB1
FORBIDDEN_CHARS   = [",", ":", "`", "´", "'", '"', "‘", "’", "“", "”", ";", "@", "#"]
COMPACT_ARGS      = ["c", "cmpct", "compact"]



class PingterestFunctions():

    #########################################################################################################
    ##                                            helper                                                   ##
    #########################################################################################################


    def connect(server_id: int):
        utl_g.create_serverspecific_qol_databases(server_id)
        conC = sqlite3.connect(f'databases/{server_id}/community.db')
        return conC, conC.cursor()



    def normalise(name: str) -> str:
        return name.lower().replace(" ", "")



    def find(server_id: int, name: str):
        """stored name of the pingterest (spaces and case insensitive), None if it doesn't exist
        compared in python: sqlite's UPPER/LOWER only change ASCII letters (e.g. not ü)"""
        conC, curC = PingterestFunctions.connect(server_id)
        names = [str(item[0]) for item in curC.execute("SELECT name FROM pingterests WHERE details = ?", ("template",)).fetchall()]
        return next((stored for stored in names if PingterestFunctions.normalise(stored) == PingterestFunctions.normalise(name)), None)



    def subscriber_ids(server_id: int, name: str) -> list[int]:
        conC, curC = PingterestFunctions.connect(server_id)
        return [utl_s.force_integer(item[0]) for item in curC.execute("SELECT user_id FROM pingterests WHERE name = ? AND details != ?", (name, "template")).fetchall()]



    def add_subscriber(server_id: int, name: str, user) -> None:
        conC, curC = PingterestFunctions.connect(server_id)
        curC.execute("INSERT INTO pingterests VALUES (?, ?, ?, ?)", (name, user.id, str(user.name), ""))
        conC.commit()



    def remove_subscriber(server_id: int, name: str, user_id: int) -> None:
        conC, curC = PingterestFunctions.connect(server_id)
        curC.execute("DELETE FROM pingterests WHERE name = ? AND user_id = ? AND details != ?", (name, user_id, "template"))
        conC.commit()



    def parse_name(text: str) -> str:
        return ' '.join(text.lower().split())[:60].strip()



    async def send_list(ctx, title: str, items: list[str], compact: bool, empty: str) -> None:
        """one item per line (or comma separated), in pages if they don't fit into one embed"""
        pages = utl_d.chunk_text(items, 4000, ", " if compact else "\n") or [empty]
        await utl_d.embed_pages(ctx, title, pages, PINGTEREST_COLOUR, "")



    #########################################################################################################
    ##                                           commands                                                  ##
    #########################################################################################################


    async def create(ctx, text: str) -> None:
        name = PingterestFunctions.parse_name(text)
        if name == "":
            await ctx.send("No name for pingterest given!")
            return
        if any(char in name for char in FORBIDDEN_CHARS):
            await ctx.send("Pingterest name cannot have quotes, commas, colons, @ or #!")
            return

        existing = PingterestFunctions.find(ctx.guild.id, name)
        if existing is None:
            conC, curC = PingterestFunctions.connect(ctx.guild.id)
            curC.execute("INSERT INTO pingterests VALUES (?, ?, ?, ?)", (name, 0, "", "template"))
            conC.commit()
        else:
            name = existing

        prefix = ctx.bot.prfx
        description  = f"Interested in `{name}` and getting pinged? \nReact with ✅ to join this pingable interest. React with 🚫 to leave it."
        description += f"\n\nYou can always use `{prefix}joinpi {name}` or `{prefix}leavepi {name}` to join or leave later. Check with `{prefix}listmypi` to get a list of all the pingterests you joined."
        message = await ctx.send(embed=discord.Embed(title=f"Pingterest: {name}", description=description, color=0x000080))

        utl_p.save_single(ctx.bot, "pingterest", message, ctx.author)

        await message.add_reaction('✅')
        await message.add_reaction('🚫')



    async def existing_name(ctx, text: str) -> str:
        """stored name of the given pingterest, None (with a message) if no name is given or it doesn't exist"""
        if text.strip() == "":
            await ctx.send("No name for pingterest given!")
            return None
        name = PingterestFunctions.find(ctx.guild.id, PingterestFunctions.parse_name(text))
        if name is None:
            await ctx.send(f"This pingterest does not exist! {utl_g.emoji('attention')}")
        return name



    async def join(ctx, text: str) -> None:
        name = await PingterestFunctions.existing_name(ctx, text)
        if name is None:
            return
        if ctx.author.id in PingterestFunctions.subscriber_ids(ctx.guild.id, name):
            await ctx.send(f"You already joined this pingterest! {utl_g.emoji('ohh')}")
            return

        PingterestFunctions.add_subscriber(ctx.guild.id, name, ctx.author)
        await ctx.send(f"You successfully joined this pingterest! {utl_g.emoji('excited')}")



    async def leave(ctx, text: str) -> None:
        name = await PingterestFunctions.existing_name(ctx, text)
        if name is None:
            return
        if ctx.author.id not in PingterestFunctions.subscriber_ids(ctx.guild.id, name):
            await ctx.send(f"You haven't even joined this pingterest! {utl_g.emoji('ohh')}")
            return

        PingterestFunctions.remove_subscriber(ctx.guild.id, name, ctx.author.id)
        await ctx.send(f"You successfully left this pingterest! {utl_g.emoji('grin')}")



    async def list_mine(ctx, args: list[str]) -> None:
        conC, curC = PingterestFunctions.connect(ctx.guild.id)
        names   = [str(item[0]) for item in curC.execute("SELECT name FROM pingterests WHERE user_id = ? AND details != ? ORDER BY name", (ctx.author.id, "template")).fetchall()]
        compact = any(arg.lower() in COMPACT_ARGS for arg in args)
        await PingterestFunctions.send_list(ctx, f"Pingterests of {utl_t.clean_text(ctx.author.display_name)}:"[:256], names, compact, "*none*")



    async def list_all(ctx, args: list[str]) -> None:
        conC, curC = PingterestFunctions.connect(ctx.guild.id)
        names   = [str(item[0]) for item in curC.execute("SELECT name FROM pingterests WHERE details = ? ORDER BY name", ("template",)).fetchall()]
        compact = any(arg.lower() in COMPACT_ARGS for arg in args)
        await PingterestFunctions.send_list(ctx, f"All pingterests ({len(names)}):", names, compact, "*none*")



    async def subscribers(ctx, args: list[str]) -> None:
        compact = len(args) > 0 and args[-1].lower() in COMPACT_ARGS # only as last argument: it could be part of the name
        name    = await PingterestFunctions.existing_name(ctx, ' '.join(args[:-1] if compact else args))
        if name is None:
            return

        members = [f"<@{user_id}>" for user_id in PingterestFunctions.subscriber_ids(ctx.guild.id, name) if ctx.guild.get_member(user_id) is not None]
        await PingterestFunctions.send_list(ctx, f"Subscribers of {name} ({len(members)})", members, compact, "*no subscribers*")



    async def ping(ctx, text: str) -> None:
        name_text, _, message = text.partition(",")
        name = await PingterestFunctions.existing_name(ctx, name_text)
        if name is None:
            return

        mentions = [f"<@{user_id}>" for user_id in PingterestFunctions.subscriber_ids(ctx.guild.id, name) if ctx.guild.get_member(user_id) is not None and user_id != ctx.author.id]
        if len(mentions) == 0:
            await ctx.send(f"No one (else) has joined this pingterest {utl_g.emoji('cry')}")
            return

        prefix  = ctx.bot.prfx
        parts   = [f"**New {name} ping!**" + (f"\n{message.strip()}" if message.strip() else "") + "\n"] + mentions
        parts.append(f"\n\n-# (If you also wish to be pinged in the future use `{prefix}joinpi {name}`, if you no longer want to be pinged for these use `{prefix}leavepi {name}`)")

        # split into messages of max. 2000 characters, only user mentions are allowed to ping
        allowed = discord.AllowedMentions(everyone=False, roles=False, users=True)
        for content in utl_d.chunk_text(parts, 2000, " "):
            await ctx.send(content.strip(), allowed_mentions=allowed)



    async def clear(ctx, text: str) -> None:
        name = await PingterestFunctions.existing_name(ctx, text)
        if name is None:
            return
        conC, curC = PingterestFunctions.connect(ctx.guild.id)
        curC.execute("DELETE FROM pingterests WHERE name = ?", (name,))
        conC.commit()
        await ctx.send(f"Successfully deleted the pingterest `{name}`! {utl_g.emoji('smug')}")



    async def clear_all(ctx) -> None:
        if not await utl_d.confirmation_check(ctx, "Are you sure you want to delete ALL pingterests of this server? Respond with `yes` or click ✅ to confirm."):
            return
        conC, curC = PingterestFunctions.connect(ctx.guild.id)
        curC.execute("DELETE FROM pingterests")
        conC.commit()
        await ctx.send(f"Successfully cleared all pingterests of this server! {utl_g.emoji('unleashed')}")

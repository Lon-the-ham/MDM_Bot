import discord
import re

from cogs.utils.utl_discord import DiscordUtils as utl_d
from cogs.utils.utl_general import GeneralUtils as utl_g
from cogs.utils.utl_simple  import SimpleUtils  as utl_s



class MessagingFunctions():

    async def send_error_embed(ctx, message: str) -> None:
        embed = discord.Embed(title="error", description=message, color=0x990000)
        await ctx.send(embed=embed)



    async def say(ctx, args: str) -> None:
        if len(args.split()) <= 1:
            await MessagingFunctions.send_error_embed(ctx, "Not enough arguments :(")
            return

        channel_arg = args.split()[0]
        channel     = utl_d.find_text_channel(ctx.guild, channel_arg)

        if channel is None:
            await MessagingFunctions.send_error_embed(ctx, "Text channel seems not to exist :(")
            return

        message_string = args.strip().removeprefix(channel_arg).strip().replace('\\n', '\n')

        if message_string.startswith('[') and ']' in message_string:
            message_header, message_body = message_string[1:].split(']', 1)
        else:
            message_header = ""
            message_body   = message_string

        if message_header.strip() == "" and message_body.strip() == "":
            await MessagingFunctions.send_error_embed(ctx, "Message is empty :(") # e.g. only `[]`, discord refuses empty embeds
            return

        embed = discord.Embed(title=message_header.strip()[:256], description=message_body.strip()[:4096], color=0x990000)
        await channel.send(embed=embed)



    async def react(ctx, args: list[str]) -> None:
        if len(args) <= 2:
            await MessagingFunctions.send_error_embed(ctx, "Not enough arguments :(")
            return

        channel = utl_d.find_text_channel(ctx.guild, args[0])

        if channel is None:
            await MessagingFunctions.send_error_embed(ctx, "Channel not found :(")
            return

        try:
            msg = await channel.fetch_message(int(args[1]))
        except Exception:
            await MessagingFunctions.send_error_embed(ctx, "Message seems to not exist :(")
            return

        for reaction in args[2:]:
            try:
                await msg.add_reaction(reaction)
                continue
            except Exception:
                pass

            # custom emoji written as :name:
            for emoji in ctx.bot.emojis:
                if f":{emoji.name}:" == reaction:
                    try:
                        await msg.add_reaction(emoji)
                    except Exception:
                        utl_s.debug(f"Could not send reaction: {reaction}")
                    break



    async def quickpoll(ctx, args: list[str]) -> None:
        if len(args) < 1:
            await ctx.send("What do you want to poll?")
            return

        # users with manage server permission can send the poll to another channel of the same server
        channel      = ctx.channel
        otherchannel = False

        if ctx.guild is not None and ctx.author.guild_permissions.manage_guild and args[0].startswith("<#") and args[0].endswith(">"):
            target = utl_d.find_text_channel(ctx.guild, args[0])
            if target is not None:
                channel      = target
                otherchannel = True
                args         = args[1:]

        wholetext = re.sub(r"options:", "options:", " ".join(args), flags=re.IGNORECASE) # any casing, e.g. Options: or OPTIONS:

        if "options:" not in wholetext:
            if otherchannel:
                message = await channel.send(f"Quick poll: {wholetext}"[:2000])
            else:
                message = ctx.message
            await message.add_reaction('✅')
            await message.add_reaction('🚫')
            return

        msgtext, listingstext = wholetext.split("options:", 1)
        listings  = [listing.strip() for listing in listingstext.split(",") if listing.strip()] # e.g. trailing comma
        if len(listings) == 0:
            await ctx.send("Error: No options given after `options:`.")
            return
        emojilist = ["🍎", "🍊", "🍋", "🍉", "🍇", "🫐", "🍑", "🍍", "🥥", "🥝", "🌽", "🥐", "🥨", "🥞", "🍕", "🍜", "🌮", "🍙", "🍮", "🥜"]

        if len(listings) > 20:
            emoji = utl_g.emoji("sob")
            await ctx.send(f'Error: Too many options. I can only do 20... {emoji}')
            return

        optionstext = ''.join(f"{emojilist[i]} {listing}\n" for i, listing in enumerate(listings))

        embed = discord.Embed(title="Quick poll:", description=(msgtext + "\n" + optionstext)[:4096], color=0xFFBF00)
        embed.set_thumbnail(url="https://i.imgur.com/wFnxsyI.png")
        message = await channel.send(embed=embed)

        for i in range(len(listings)):
            await message.add_reaction(emojilist[i])

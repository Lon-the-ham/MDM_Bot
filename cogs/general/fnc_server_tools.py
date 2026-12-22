import discord

from cogs.admin.utl_moderation import ModerationUtils   as utl_mod
from cogs.utils.utl_discord    import DiscordUtils         as utl_d
from cogs.utils.utl_general    import GeneralUtils         as utl_g
from cogs.utils.utl_simple     import SimpleUtils          as utl_s
from cogs.utils.utl_trans      import TransformationUtils  as utl_t



class ServerToolFunctions():

    #########################################################################################################
    ##                                           selfmute                                                  ##
    #########################################################################################################


    async def selfmute(ctx, args: str) -> None:
        prefix = ctx.bot.prfx
        server = ctx.guild
        member = ctx.author

        if not utl_g.functionality_enabled(server.id, "timeout system"):
            await ctx.send(f"Timeout system is not enabled.\nAsk mods to enable it. `{prefix}help set timeout` for more info.")
            return

        if args.strip() == "":
            await ctx.send("Error: Missing time argument.")
            return

        if member.guild_permissions.manage_guild:
            await ctx.send(f"I- I don't want to mute you. {utl_g.emoji('shy')}")
            return

        # time and timeout role
        details = await utl_mod.timeout_details(ctx, member, args, indefinite=False)
        if details is None:
            return
        until, timetext, _, timeout_role = details

        # timeout member (roles are saved for the unmute)
        error = await utl_mod.apply_timeout(member, timeout_role, until)
        if error:
            await ctx.send(f"Error while trying to change roles: {error}"[:2000])
            return

        embed = discord.Embed(title="Selfmute", description=f"Muted <@{member.id}> for {timetext}. {utl_g.emoji('mute')}", color=0x4863A0)
        await ctx.send(embed=embed)



    #########################################################################################################
    ##                                            threads                                                  ##
    #########################################################################################################


    def open_threads(channel) -> list:
        return [thread for thread in channel.threads if not (thread.archived or thread.locked)]



    def channel_threads_text(channel, lock: str = "") -> str:
        threads = ServerToolFunctions.open_threads(channel)
        text    = f"**Channel:** <#{channel.id}>{lock}\n"
        if len(threads) == 0:
            return text + "\n*no open threads*"
        return text + "\nOpen thread(s):" + ''.join([f"\n<#{thread.id}>" for thread in threads])



    async def threads(ctx, args: list[str]) -> None:
        if len(args) == 0:
            await ServerToolFunctions.public_threads(ctx)
            return

        arg = utl_s.alphanum(args[0])

        if arg in ["mod", "moderator", "staff", "admin", "administrator", "restricted", "hidden"]:
            if not ctx.author.guild_permissions.manage_guild:
                await ctx.send("Error: Permission denied.\n-# Showing threads of non-public channels needs manage server permission.")
                return
            await ServerToolFunctions.hidden_threads(ctx)
            return

        if arg in ["a", "sorted", "alpha", "alfa", "alphabetical", "list", "listed", "sort"]:
            await ServerToolFunctions.alphabetical_threads(ctx)
            return

        channel = utl_d.find_text_channel(ctx.guild, args[0])
        if channel is None:
            channel = next((c for c in ctx.guild.text_channels if arg == utl_s.alphanum(c.name)), None)
        if channel is not None and not channel.permissions_for(ctx.author).read_messages:
            channel = None # channels the user can't see are treated as unknown (their names and threads stay hidden, as with `mod`)

        if channel is not None:
            await ServerToolFunctions.threads_of_channel(ctx, channel)
        else:
            await ServerToolFunctions.public_threads(ctx)



    async def public_threads(ctx) -> None:
        reference_role = utl_d.get_reference_role(ctx.bot, ctx.guild)
        public_pages     = []
        restricted_pages = []

        for channel in ctx.guild.text_channels:
            perms = channel.permissions_for(reference_role)
            if perms.send_messages:
                public_pages.append(ServerToolFunctions.channel_threads_text(channel))
            elif perms.read_messages:
                restricted_pages.append(ServerToolFunctions.channel_threads_text(channel, " 🔒"))

        await utl_d.embed_pages(ctx, f"Public channels/threads of {ctx.guild.name}", public_pages + restricted_pages, 0x000000, "threads per channel", True)



    async def hidden_threads(ctx) -> None:
        reference_role = utl_d.get_reference_role(ctx.bot, ctx.guild)
        pages = []

        for channel in ctx.guild.text_channels:
            perms = channel.permissions_for(reference_role)
            if not (perms.send_messages or perms.read_messages):
                pages.append(ServerToolFunctions.channel_threads_text(channel))

        await utl_d.embed_pages(ctx, f"🔒 Non-public channels/threads of {ctx.guild.name}", pages, 0x000000, "threads per channel", True)



    async def alphabetical_threads(ctx) -> None:
        reference_role = utl_d.get_reference_role(ctx.bot, ctx.guild)
        thread_list = []

        for channel in ctx.guild.text_channels:
            perms = channel.permissions_for(reference_role)
            if perms.send_messages or perms.read_messages:
                extra = "" if perms.send_messages else " `🔒`"
                for thread in ServerToolFunctions.open_threads(channel):
                    thread_list.append([thread.id, str(thread.name).lower(), f"({utl_t.clean_text(channel.name)}{extra})"])

        thread_list.sort(key=lambda x: x[1])
        pages = utl_d.chunk_text([f"<#{thread_id}> {channel_text}" for thread_id, _, channel_text in thread_list], 2000) or ["*no open threads*"]

        await utl_d.embed_pages(ctx, f"Alphabetic list of threads in {ctx.guild.name}", pages, 0x000000, "", True)



    async def threads_of_channel(ctx, channel) -> None:
        open_threads   = ServerToolFunctions.open_threads(channel)
        closed_threads = [thread for thread in channel.threads if thread not in open_threads]
        lines = [f"<#{thread.id}>" for thread in open_threads] + [f"<#{thread.id}> 🔒" for thread in closed_threads]
        pages = utl_d.chunk_text(lines, 2000) or ["*no threads*"]

        await utl_d.embed_pages(ctx, f"Threads of #{channel.name}", pages, 0x000000, channel.name, True)

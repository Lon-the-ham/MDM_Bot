import discord
import sqlite3
import traceback

from discord.ext          import commands
from discord.ext.commands import Context

from cogs.utils.utl_defaults import DEFAULT_PERMISSIONS
from cogs.utils.utl_discord  import DiscordUtils as utl_d
from cogs.utils.utl_general  import GeneralUtils as utl_g
from cogs.utils.utl_simple   import SimpleUtils  as utl_s

NOT_MODERATED = "Error: This is a moderation command, but moderation is not enabled on this server."



class ComCheckUtils():

    #########################################################################################################
    ##                                         boolean output                                              ##
    #########################################################################################################


    def is_bot_master(ctx: Context) -> bool:
        return ctx.author.id in ctx.bot.bot_master_ids



    def is_dm(ctx: Context) -> bool:
        return ctx.guild is None



    def is_host(ctx: Context) -> bool:
        return ctx.author.id == ctx.bot.host_id



    def is_main_server(ctx: Context) -> bool:
        return ctx.guild is not None and ctx.guild.id == ctx.bot.main_guild_id



    def is_moderated_server(ctx: Context) -> bool:
        return ctx.guild is not None and ctx.bot.is_moderated_server(ctx.guild.id)



    def has_shared_server(ctx: Context) -> bool:
        """True on servers, in DMs only if the user is a member of a server the bot is on"""
        return not ComCheckUtils.is_dm(ctx) or any(guild.get_member(ctx.author.id) is not None for guild in ctx.bot.guilds)



    #########################################################################################################
    ##                             check with customised error message                                     ##
    #########################################################################################################


    def ensure_inactivity_filter(ctx: Context) -> None:
        """raises ValueError with reason if the inactivity filter of this server is not usable"""
        if not ComCheckUtils.is_moderated_server(ctx) or not utl_g.functionality_enabled(ctx.guild.id, "inactivity filter"):
            raise ValueError("inactivity filter not enabled")

        inactivity_role_id = utl_g.get_db_role_id(ctx.guild.id, "inactivity role")
        if inactivity_role_id is None:
            raise ValueError("inactivity role not set")

        if ctx.guild.get_role(inactivity_role_id) is None:
            raise ValueError("provided inactivity role ID is faulty")



    def check_is_active(ctx: Context) -> bool:
        if not ctx.bot.is_active():
            raise commands.CheckFailure("inactive")
        return True



    def check_is_bot_master(ctx: Context) -> bool:
        if not ComCheckUtils.is_bot_master(ctx):
            raise commands.CheckFailure("Error: Permission denied.\n-# You'd need to have bot master permissions.")
        return True



    def check_is_import_rym_enabled(ctx: Context) -> bool:
        if not ctx.bot.webinfo_import["rym"]:
            raise commands.CheckFailure("Error: RYM scraper disabled")
        return True



    def check_is_import_metallum_enabled(ctx: Context) -> bool:
        if not ctx.bot.webinfo_import["ma"]:
            raise commands.CheckFailure("Error: MA scraper disabled")
        return True



    def check_is_import_scrobbles_enabled(ctx: Context) -> bool:
        if not ctx.bot.webinfo_import["lfm"]:
            raise commands.CheckFailure("Error: Scrobbling disabled")
        return True



    def check_is_main_server(ctx: Context) -> bool:
        if not ComCheckUtils.is_main_server(ctx):
            main_server = ctx.bot.get_guild(ctx.bot.main_guild_id)
            name = f"**{main_server.name}**" if main_server is not None else "*bot's main server*"
            raise commands.CheckFailure(f"Error: This is a {name} specific command.")
        return True



    def check_is_moderated_server(ctx: Context) -> bool:
        if not ComCheckUtils.is_moderated_server(ctx):
            raise commands.CheckFailure(NOT_MODERATED)
        return True



    def check_mod_permission(perm: str):
        """command check: moderated server and member's moderator tier has given permission"""
        def predicate(ctx: Context) -> bool:
            if ctx.guild is None:
                raise commands.CheckFailure("Error: This command only works on servers.")
            if not ComCheckUtils.is_moderated_server(ctx):
                raise commands.CheckFailure(NOT_MODERATED)
            if not ComCheckUtils.has_permission(ctx.bot, ctx.author, perm):
                raise commands.CheckFailure(f"Error: Permission denied.\n-# You'd need a moderator role with `{perm}` permission.")
            return True
        return predicate



    #########################################################################################################
    ##                                moderator tiers and permissions                                      ##
    #########################################################################################################


    def get_mod_tier(bot, member) -> int:
        """moderator tier of a member: 1 (highest) to 4, 0 for regular users (and users outside of servers)
        members with manage server or administrator permission always count as tier 1"""
        if not isinstance(member, discord.Member):
            return 0
        if member.guild_permissions.manage_guild or member.guild_permissions.administrator:
            return 1
        tier_roles = bot.modtier_settings.get(member.guild.id, {})
        role_ids   = [role.id for role in member.roles]
        for tier in range(1, 5):
            if tier_roles.get(tier, -1) in role_ids:
                return tier
        return 0



    def has_permission(bot, member, perm: str) -> bool:
        """whether member's moderator tier has given permission (permissions table in botsettings.db)
        permissions without entry use DEFAULT_PERMISSIONS, unknown permissions are only granted to tier 1"""
        tier   = ComCheckUtils.get_mod_tier(bot, member)
        column = "user" if tier == 0 else f"mod_t{tier}"
        try:
            conB = sqlite3.connect('databases/botsettings.db')
            curB = conB.cursor()
            row  = curB.execute(f"SELECT {column} FROM permissions WHERE perm = ?", (perm,)).fetchone()
        except Exception as e:
            utl_s.debug(f"Error while checking permission {perm}: {e}")
            row = None
        if row is None:
            if perm in DEFAULT_PERMISSIONS:
                user, mod_t4, mod_t3, mod_t2, mod_t1 = DEFAULT_PERMISSIONS[perm]
                return [user, mod_t1, mod_t2, mod_t3, mod_t4][tier]
            return tier == 1
        return bool(row[0])



    #########################################################################################################
    ##                                         error handler                                               ##
    #########################################################################################################


    async def error_handling(ctx, error):
        if isinstance(error, commands.MissingPermissions): # (discord permission checks, e.g. manage server)
            await ctx.send("Error: Permission denied.")

        elif isinstance(error, commands.CheckFailure):
            if str(error) == "inactive":
                if ComCheckUtils.is_dm(ctx): # (on servers the active instance answers)
                    await ctx.send("This bot instance is inactive. Check which application is actually the currently active one.")
            elif str(error) != "ignore":
                await ctx.channel.send(error)

        elif isinstance(error, (commands.InvalidEndOfQuotedStringError, commands.UnexpectedQuoteError)):
            await ctx.channel.send(f'Bad Argument Error:```{str(error)}```Better try to avoid quotation marks within commands.')

        elif isinstance(error, commands.MissingRequiredArgument):
            await ctx.channel.send('Error: Command needs arguments. Use help command for more info.')

        elif "sslv3 alert bad record mac" in str(error).lower():
            await ctx.channel.send("Whoopsie, seems like there was some client hiccup on discord's side (SSLv3 error). You can try it again now.")

        elif utl_d.is_mfa_error(error): # (before the general Forbidden case: the bot has the permissions, its owner lacks 2FA)
            utl_s.debug(f"2FA required: {error}")
            try:
                await ctx.channel.send(f"Error: {utl_d.error_text(error)}")
            except Exception:
                pass

        elif isinstance(getattr(error, "original", None), discord.Forbidden): # (CommandInvokeError wraps the actual exception)
            utl_s.debug(f"Missing permissions: {error}")
            try:
                await ctx.channel.send("Error: I'm missing the Discord permissions for that.")
            except Exception:
                pass # not even allowed to send in this channel

        else:
            # the error is passed to the handler (not raised in it), so its traceback is formatted from the error itself
            original = getattr(error, "original", error) # CommandInvokeError wraps the actual exception
            details  = ''.join(traceback.format_exception(type(original), original, original.__traceback__))
            utl_s.error(f"ERROR HANDLER: {str(error)}")
            utl_s.error("-------------------------------------")
            utl_s.error(details)
            utl_s.error("-------------------------------------")
            try:
                await ctx.channel.send('An error occurred.')
            except Exception as e:
                utl_s.debug(f"Could not send error message: {e}") # the error is still reported below
            try:
                topic     = "detailed error reporting"
                server_id = ctx.guild.id if ctx.guild is not None else ctx.bot.main_guild_id
                if not ctx.bot.is_moderated_server(server_id):
                    server_id = ctx.bot.main_guild_id

                if utl_g.notification_enabled(server_id, topic):
                    detailtext   = details.strip()[-2000:] # the end of the traceback shows where it failed
                    msg_title    = f"Error in {ctx.channel.mention}" if ctx.guild is not None else f"Error in DMs with {ctx.author.name}" # DM channels have no mention
                    errormessage = f"Error message: {str(error)}```{detailtext}```"
                    await utl_d.notification_send(ctx.bot, server_id, msg_title, errormessage) # to botspam channel
            except Exception as e:
                utl_s.debug("Error:", e)


from   discord.ext              import commands
from   cogs.utils.utl_checks    import ComCheckUtils as utl_c
from   cogs.utils.utl_general   import GeneralUtils  as utl_g
from   cogs.roles.fnc_roles     import RoleFunctions as fnc_r

# COG FOR ROLE RELATED COMMANDS
# only on moderated servers, except the role information commands userroles, whohasrole and whohasnorole (all servers)



def check_inactivity_role(ctx) -> bool:
    """getting out of inactivity also works when the inactivity filter or the moderation of the server was switched off in the meantime
    (only putting members in needs them): the inactivity role saved in the server settings is enough"""
    if ctx.guild is None:
        raise commands.CheckFailure("Error: This command only works on servers.")
    role_id = utl_g.get_db_role_id(ctx.guild.id, "inactivity role")
    if role_id is None or ctx.guild.get_role(role_id) is None:
        raise commands.CheckFailure("Error: Inactivity role not set. Please contact the mods.")
    return True



class Roles(commands.Cog):
    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot



    def cog_check(self, ctx) -> bool:
        # every command of this cog only runs on the active instance
        return utl_c.check_is_active(ctx)



    #########################################################################################################
    ##                                       assigning roles                                               ##
    #########################################################################################################



    @commands.command(name="role", aliases = ["rank"])
    @commands.guild_only()
    @commands.check(utl_c.check_is_moderated_server)
    async def _role(self, ctx, *, args: str = ""):
        """Assign/unassign role

        `<prefix>role <role>` toggles a role from `<prefix>roles`, several are separated by semicolons.
        Mods can also give roles to others: `<prefix>role @user <role>`.
        """
        await fnc_r.role_assigning(ctx, args, "toggle")



    @commands.command(name="assign", aliases = ["assignrole"])
    @commands.guild_only()
    @commands.check(utl_c.check_is_moderated_server)
    async def _assign(self, ctx, *, args: str = ""):
        """㊙️ Assign role

        Same as `<prefix>role`, but only assigns.
        """
        await fnc_r.role_assigning(ctx, args, "assign")



    @commands.command(name="unassign", aliases = ["unassignrole"])
    @commands.guild_only()
    @commands.check(utl_c.check_is_moderated_server)
    async def _unassign(self, ctx, *, args: str = ""):
        """㊙️ Unassign role

        Same as `<prefix>role`, but only unassigns.
        """
        await fnc_r.role_assigning(ctx, args, "unassign")



    @commands.command(name="designate", aliases=['undesignate'])
    @commands.check(utl_c.check_mod_permission("manage_roles"))
    async def _designate(self, ctx, *, args: str = ""):
        """🔒 Assign/unassign role with perms

        `<prefix>designate @user <role>`, only for roles below your own highest role.
        """
        await fnc_r.designate(ctx, args)



    @commands.command(name='assignall', aliases = ['massassign'])
    @commands.check(utl_c.check_mod_permission("manage_roles"))
    async def _assignall(self, ctx, *, args: str = ""):
        """🔒 Assign role to all members of the server

        `<prefix>assignall <role>`, only for roles below your own highest role.
        """
        await fnc_r.mass_assign(ctx, args, True)



    @commands.command(name='unassignall', aliases = ['massunassign'])
    @commands.check(utl_c.check_mod_permission("manage_roles"))
    async def _unassignall(self, ctx, *, args: str = ""):
        """🔒 Unassign role from all members of the server

        `<prefix>unassignall <role>`. Only works for roles below your own highest role.
        """
        await fnc_r.mass_assign(ctx, args, False)



    #########################################################################################################
    ##                                       role information                                              ##
    #########################################################################################################



    @commands.command(name='roles', aliases=['ranks'])
    @commands.guild_only()
    @commands.check(utl_c.check_is_moderated_server)
    async def _roles(self, ctx):
        """Shows assignable roles

        These roles can be assigned/unassigned via `<prefix>role <role name>`.
        """
        await fnc_r.show_roles(ctx, False)



    @commands.command(name='serverroles', aliases=['serverranks'])
    @commands.check(utl_c.check_mod_permission("manage_roles"))
    async def _serverroles(self, ctx):
        """🔒 Shows all roles by category"""
        await fnc_r.show_roles(ctx, True)



    @commands.command(name='userroles', aliases=['memberroles'])
    @commands.guild_only()
    async def _userroles(self, ctx, *, args: str = ""):
        """Roles of user

        Use command with user @mention, ID or name. Without argument shows your own roles.
        """
        await fnc_r.user_roles(ctx, args.split())



    @commands.command(name='whohasrole', aliases=['whohasrank'])
    @commands.guild_only()
    async def _whohasrole(self, ctx, *, args: str = ""):
        """Members with given role

        Use command with role @mention, name or ID.
        """
        await fnc_r.who_has_role(ctx, args)



    @commands.command(name='whohasnorole', aliases=['whohasnorank'])
    @commands.guild_only()
    async def _whohasnorole(self, ctx):
        """Members without any role"""
        await fnc_r.who_has_no_role(ctx)



    @commands.command(name='userperms', aliases=['memberperms', 'userpermissions', 'memberpermissions'])
    @commands.check(utl_c.check_mod_permission("manage_roles"))
    async def _userperms(self, ctx, *, args: str = ""):
        """🔒 Permissions of a user

        Use command with user @mention, ID or name.
        """
        await fnc_r.show_permissions(ctx, args, "user")



    @commands.command(name='roleperms', aliases=['rankperms', 'rolepermissions', 'rankpermissions'])
    @commands.check(utl_c.check_mod_permission("manage_roles"))
    async def _roleperms(self, ctx, *, args: str = ""):
        """🔒 Permissions of a role

        Use command with role @mention, ID or name.
        """
        await fnc_r.show_permissions(ctx, args, "role")



    @commands.command(name='perms', aliases=['permissions'])
    @commands.check(utl_c.check_mod_permission("manage_roles"))
    async def _perms(self, ctx, *, args: str = ""):
        """🔒 Permissions of a user/role

        Combined command of `<prefix>userperms` and `<prefix>roleperms`, only works with @mention.
        """
        await fnc_r.show_permissions(ctx, args, "any")



    #########################################################################################################
    ##                                       role management                                               ##
    #########################################################################################################



    @commands.command(name='roleupdate', aliases=['rankupdate'])
    @commands.check(utl_c.check_mod_permission("manage_roles"))
    async def _roleupdate(self, ctx):
        """🔒 Update role database

        Adds missing roles, removes deleted roles and updates names, permissions and colours.
        (Usually happens automatically.)
        """
        await fnc_r.role_update(ctx)



    @commands.command(name='rolecolour', aliases=['rolecolor', 'rolecol', 'rankcol', 'rankcolor', 'rankcolour'])
    @commands.check(utl_c.check_mod_permission("manage_roles"))
    async def _rolecolour(self, ctx, *, args: str = ""):
        """🔒 Change role colour

        `<prefix>rolecolour <role> #<HEX code>` (just `#` for no colour)
        """
        await fnc_r.role_colour(ctx, args.split())



    @commands.command(name='newrole', aliases=['newrank', 'createrole', 'createrank'])
    @commands.check(utl_c.check_mod_permission("manage_roles"))
    async def _newrole(self, ctx, *, args: str = ""):
        """🔒 Creates permissionless role

        `<prefix>newrole <name> #<HEX colour> <category>` (colour and category optional)
        """
        await fnc_r.new_role(ctx, args.split())



    @commands.command(name='removerole', aliases=['removerank', 'deleterole', 'deleterank'])
    @commands.check(utl_c.check_mod_permission("manage_roles"))
    async def _removerole(self, ctx, *, args: str = ""):
        """🔒 Deletes role

        `<prefix>removerole <role>`. Only works for roles below your own highest role.
        """
        await fnc_r.remove_role(ctx, args)



    #########################################################################################################
    ##                                        reaction roles                                               ##
    #########################################################################################################



    @commands.command(name='checkrolemoji', aliases = ['rolemojicheck', 'checkroleemoji', 'roleemojicheck'])
    @commands.check(utl_c.check_mod_permission("server_settings"))
    async def _checkrolemoji(self, ctx):
        """🔒 Check reaction role emoji

        Checks that all reaction roles have a usable emoji and that there are no duplicates.
        """
        await fnc_r.check_role_emoji(ctx)



    @commands.command(name='rcupdate', aliases = ['rolechannelupdate', 'roleschannelupdate', 'rolechannelup', 'roleschannelup'])
    @commands.check(utl_c.check_mod_permission("server_settings"))
    async def _rcupdate(self, ctx, *, args: str = ""):
        """🔒 Update roles channel

        Brings the reaction role embeds up to date, `<prefix>rcupdate <category>` only those of given categories.
        """
        await fnc_r.rc_update(ctx, args.split())



    #########################################################################################################
    ##                                          inactivity                                                 ##
    #########################################################################################################



    @commands.command(name='letmeout', aliases = ['imactive', 'illbeactiveipromise', 'letmein'])
    @commands.check(check_inactivity_role)
    async def _letmeout(self, ctx):
        """Break out from inactivity channel
        """
        await fnc_r.let_me_out(ctx)



async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(Roles(bot))

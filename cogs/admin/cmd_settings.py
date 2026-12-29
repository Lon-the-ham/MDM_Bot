from   discord.ext                     import commands
from   cogs.utils.utl_checks            import ComCheckUtils         as utl_c
from   cogs.admin.fnc_settings          import SettingsFunctions     as fnc_set
from   cogs.admin.fnc_settings_roles    import SettingsRoleFunctions as fnc_setr
from   cogs.admin.fnc_setup             import SetupFunctions        as fnc_setup
from   cogs.admin.fnc_inactivity        import InactivityFunctions   as fnc_inact

# COG for server settings (server_settings permission) and bot-wide settings (bot masters)
# every setting needs an entry in utl_defaults.py (default value, display name)
# set subcommands need extras={"category": ...} to be listed by the set command

SERVER  = utl_c.check_mod_permission("server_settings")
CHANNEL = {"category": "channels"}
ROLE    = {"category": "special roles"}
FEATURE = {"category": "feature on/off switches"}
NOTIF   = {"category": "notification on/off switches"}
TEXT    = {"category": "text customisation"}
BOT     = {"category": "bot-wide settings (bot masters)"}
ROLES   = {"category": "roles and reaction roles"}
PROTECT = {"category": "moderation"}



def SERVER_OR_BOT_MASTER(ctx) -> bool:
    # group checks also run before every subcommand, so the set group itself needs to let bot masters through
    if utl_c.is_bot_master(ctx):
        return True
    return SERVER(ctx)



class Administration_of_Settings(commands.Cog):
    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot



    def cog_check(self, ctx) -> bool:
        # every command of this cog only runs on the active instance
        return utl_c.check_is_active(ctx)



    @commands.command(name='showsettings', aliases = ['settings'])
    @commands.guild_only()
    @commands.check(SERVER_OR_BOT_MASTER) # bot masters change bot-wide settings (permissions, emoji), so they can look them up too
    async def _showsettings(self, ctx: commands.Context, *, args: str = ""):
        """🔒 Shows bot settings

        `<prefix>settings <part>`: `channels`, `emoji`, `features`, `keys`, `mods`, `notifications`, `permissions` or `roles`
        """
        await fnc_set.show_settings(ctx, args.split())



    @commands.group(name="set", invoke_without_command=True, case_insensitive=True)
    @commands.check(SERVER_OR_BOT_MASTER)
    async def _set(self, ctx):
        """🔒 tweak settings

        ℹ️ Use `<prefix>set` without subcommand to get a sorted list of subcommands!
        """
        categories = {}
        for command in self._set.commands:
            categories.setdefault(command.extras.get("category", "other stuff"), []).append(command.name)

        text = "Needs one of the following subcommands:\n\n"
        for category in sorted(categories):
            text += f"**{category}**```{', '.join(sorted(categories[category]))}```"
        await ctx.send(text[:2000])



    #########################################################################################################
    ##                                           channels                                                  ##
    #########################################################################################################



    @_set.command(name="botspamchannel", aliases = ["notification", "notifications", "notificationchannel", "botspam"], extras=CHANNEL)
    @commands.check(SERVER)
    async def _set_botspam(self, ctx, *, args: str = ""):
        """🔒 Set the botspam/notifications channel

        Use `<prefix>set botspam <#channel>`.
        This channel will be used for all kinds of notifications from this bot.
        """
        await fnc_set.set_channel(ctx, args.split(), "botspam channel")



    @_set.command(name="generalchannel", aliases = ["general"], extras=CHANNEL)
    @commands.check(SERVER)
    async def _set_general(self, ctx, *, args: str = ""):
        """🔒 Set the general channel

        Use `<prefix>set general <#channel>`.
        This channel is where welcome messages will appear.
        """
        await fnc_set.set_channel(ctx, args.split(), "general channel")



    @_set.command(name="rolechannel", aliases = ["roleschannel"], extras=CHANNEL)
    @commands.check(SERVER)
    async def _set_rolechannel(self, ctx, *, args: str = ""):
        """🔒 Set the roles channel

        Use `<prefix>set rolechannel <#channel>`.
        This channel is where users can assign/unassign roles to themselves by placing reacts.
        """
        await fnc_set.set_channel(ctx, args.split(), "role channel")



    @_set.command(name="accesswallchannel", aliases = ["wintersgatechannel"], extras=CHANNEL)
    @commands.check(SERVER)
    async def _set_accesswallchannel(self, ctx, *, args: str = ""):
        """🔒 Set the access wall channel

        `<prefix>set accesswallchannel <#channel>`: where new users introduce themselves before verification.
        """
        await fnc_set.set_channel(ctx, args.split(), "access wall channel")



    @_set.command(name="accesswallrolechannel", aliases = ["accesswallroleschannel", "wallrolechannel"], extras=CHANNEL)
    @commands.check(SERVER)
    async def _set_accesswallrolechannel(self, ctx, *, args: str = ""):
        """🔒 Set the access wall roles channel

        `<prefix>set accesswallrolechannel <#channel>`: role channel for members behind the access wall.
        """
        await fnc_set.set_channel(ctx, args.split(), "access wall role channel")



    @_set.command(name="turingchannel", aliases = ["turingtestchannel"], extras=CHANNEL)
    @commands.check(SERVER)
    async def _set_turingchannel(self, ctx, *, args: str = ""):
        """🔒 Set the turing test channel

        `<prefix>set turingchannel <#channel>`, see `<prefix>help set turingtest`.
        """
        await fnc_set.set_channel(ctx, args.split(), "turing channel")



    @_set.command(name="inactivitychannel", aliases = ["slumberchannel", "prunechannel"], extras=CHANNEL)
    @commands.check(SERVER)
    async def _set_inactivitychannel(self, ctx, *, args: str = ""):
        """🔒 Set the inactivity channel

        `<prefix>set inactivitychannel <#channel>`: where the inactivity filter puts inactive members.
        """
        await fnc_set.set_channel(ctx, args.split(), "inactivity channel")



    @_set.command(name="genretagchannel", aliases = ["genretagchannels"], extras=CHANNEL)
    @commands.check(SERVER)
    async def _set_genretagchannel(self, ctx, *, args: str = ""):
        """🔒 Set the channels where the genre tag reminder is active

        1st argument needs to be `add` or `remove` followed by channels to change channels,
        or `show` to just show channels.
        """
        await fnc_set.set_genretag_channels(ctx, args.split())



    #########################################################################################################
    ##                                         special roles                                               ##
    #########################################################################################################



    @_set.command(name="accesswallrole", aliases = ["accesswall_role"], extras=ROLE)
    @commands.check(SERVER)
    async def _set_accesswallrole(self, ctx, *, args: str = ""):
        """🔒 Set the access wall role.

        `<role>`, or `none` to remove
        """
        await fnc_set.set_special_role(ctx, args.split(), "access wall role")



    @_set.command(name="botdisplayrole", aliases = ["botdisplay_role"], extras=ROLE)
    @commands.check(SERVER)
    async def _set_botdisplayrole(self, ctx, *, args: str = ""):
        """🔒 Set the bot display role.

        `<role>`, or `none` to remove
        """
        await fnc_set.set_special_role(ctx, args.split(), "bot display role")



    @_set.command(name="communityrole", aliases = ["community_role"], extras=ROLE)
    @commands.check(SERVER)
    async def _set_communityrole(self, ctx, *, args: str = ""):
        """🔒 Set the community role.

        `<role>`, or `none` to remove
        """
        await fnc_set.set_special_role(ctx, args.split(), "community role")



    @_set.command(name="inactivityrole", aliases = ["inactivity_role"], extras=ROLE)
    @commands.check(SERVER)
    async def _set_inactivityrole(self, ctx, *, args: str = ""):
        """🔒 Set the inactivity role.

        `<role>`, or `none` to remove
        """
        await fnc_set.set_special_role(ctx, args.split(), "inactivity role")



    @_set.command(name="timeoutrole", aliases = ["timeout_role"], extras=ROLE)
    @commands.check(SERVER)
    async def _set_timeoutrole(self, ctx, *, args: str = ""):
        """🔒 Set the timeout role.

        `<role>`, or `none` to remove
        """
        await fnc_set.set_special_role(ctx, args.split(), "timeout role")



    @_set.command(name="verifiedrole", aliases = ["verified_role"], extras=ROLE)
    @commands.check(SERVER)
    async def _set_verifiedrole(self, ctx, *, args: str = ""):
        """🔒 Set the verified role.

        `<role>`, or `none` to remove
        """
        await fnc_set.set_special_role(ctx, args.split(), "verified role")



    @_set.command(name="modrole", aliases = ["moderatorrole", "tierrole", "modtier"], extras=ROLE)
    @commands.check(SERVER)
    async def _set_modrole(self, ctx, *, args: str = ""):
        """🔒 Set the role of a moderator tier.

        `<prefix>set modrole <tier 1-4> <role>` (1 is the highest), see `<prefix>settings permissions`.
        """
        await fnc_set.set_mod_role(ctx, args.split())



    #########################################################################################################
    ##                                     feature on/off switches                                         ##
    #########################################################################################################



    @_set.command(name="accesswall", aliases = ["wintersgate"], extras=FEATURE)
    @commands.check(SERVER)
    async def _set_accesswall(self, ctx, *, args: str = ""):
        """🔒 Enable/disable access wall

        `<prefix>set accesswall on/off`: new members need to be verified before they see the server.
        Needs `accesswallchannel`, `accesswallrole` and `verifiedrole` (or use `<prefix>setup`).
        """
        await fnc_set.switch_functionality(ctx, args.split(), "access wall")



    @_set.command(name="accesswallroles", aliases = ["accesswallreactionroles", "wallroles"], extras=FEATURE)
    @commands.check(SERVER)
    async def _set_accesswallroles(self, ctx, *, args: str = ""):
        """🔒 Enable/disable reaction roles behind the access wall

        `<prefix>set accesswallroles on/off`: members behind the access wall can react for roles of `accesswallcat` categories.
        """
        await fnc_set.switch_functionality(ctx, args.split(), "access wall reaction roles")



    @_set.command(name="autorole", aliases = ["automaticrole", "communityrolefeature"], extras=FEATURE)
    @commands.check(SERVER)
    async def _set_autorole(self, ctx, *, args: str = ""):
        """🔒 Enable/disable auto role assignment on join

        `<prefix>set autorole on/off`: new members get the `<prefix>set communityrole` role.
        """
        await fnc_set.switch_functionality(ctx, args.split(), "automatic role")



    @_set.command(name="botroleswitch", aliases = ["displayroleswitch"], extras=FEATURE)
    @commands.check(SERVER)
    async def _set_botrole(self, ctx, *, args: str = ""):
        """🔒 Enable/disable switching display role

        `<prefix>set botroleswitch on/off`: with several instances only the active one gets the `botdisplayrole`.
        """
        await fnc_set.switch_functionality(ctx, args.split(), "bot display")



    @_set.command(name="customresponse", aliases = ["customresponses", "customcommand", "customcommands"], extras=FEATURE)
    @commands.check(SERVER)
    async def _set_customresponse(self, ctx, *, args: str = ""):
        """🔒 Enable/disable custom responses

        `<prefix>set customresponse on/off`: responses to the triggers set via `<prefix>shenaniganadd`.
        """
        await fnc_set.switch_functionality(ctx, args.split(), "custom responses")



    @_set.command(name="genretagreminder", aliases = ["genrereminder", "tagreminder"], extras=FEATURE)
    @commands.check(SERVER)
    async def _set_genretagreminder(self, ctx, *, args: str = ""):
        """🔒 Enable/disable genre tag reminder

        `on` or `off`
        Set the channels where it's active with `<prefix>set genretagchannel`.
        """
        await fnc_set.switch_functionality(ctx, args.split(), "genre tag reminder")



    @_set.command(name="memo", aliases = ["backlog", "memos", "backlogs"], extras=FEATURE)
    @commands.check(SERVER)
    async def _set_memo(self, ctx, *, args: str = ""):
        """🔒 Enable/disable memo/backlog commands

        `on` or `off`
        """
        await fnc_set.switch_functionality(ctx, args.split(), "backlog functionality")



    @_set.command(name="imagereport", aliases = ["imagerequestreport"], extras=FEATURE)
    @commands.check(utl_c.check_is_main_server)
    @commands.check(SERVER)
    async def _set_imagereport(self, ctx, *, args: str = ""):
        """🔒 Set the time of the daily report of open image requests

        `<hour>:<minute>` (24h), optionally followed by a time zone (default: UTC), e.g. `18:00 Europe/Berlin`
        `on` or `off`
        """
        await fnc_set.set_image_report(ctx, args.split())



    @_set.command(name="nsfw", aliases = ["nsfwpictures", "nsfwimages", "nsfwcovers"], extras=FEATURE)
    @commands.check(SERVER)
    async def _set_nsfw(self, ctx, *, args: str = ""):
        """🔒 Set how album covers marked as NSFW are shown

        `enable`: shown normally
        `blur` (default): image charts and `<prefix>cover` behind a spoiler, a placeholder picture as thumbnail
        `disable`: always the placeholder picture
        """
        await fnc_set.set_nsfw_mode(ctx, args.split())



    @_set.command(name="pingterest", aliases = ["pingterests", "pingableinterests"], extras=FEATURE)
    @commands.check(SERVER)
    async def _set_pingterest(self, ctx, *, args: str = ""):
        """🔒 Enable/disable pingable interests

        `on` or `off`
        """
        await fnc_set.switch_functionality(ctx, args.split(), "pingable interests functionality")



    @_set.command(name="reactionroles", aliases = ["reactionrole"], extras=FEATURE)
    @commands.check(SERVER)
    async def _set_reactionroles(self, ctx, *, args: str = ""):
        """🔒 Enable/disable reaction roles

        `on` or `off`
        """
        await fnc_set.switch_functionality(ctx, args.split(), "reaction roles")



    @_set.command(name="reminders", aliases = ["reminder", "reminderfunctionality"], extras=FEATURE)
    @commands.check(SERVER)
    async def _set_reminders(self, ctx, *, args: str = ""):
        """🔒 Enable/disable reminders for non-mods

        `on` or `off`
        If turned off, only users with manage server permission can create new reminders.
        """
        await fnc_set.switch_functionality(ctx, args.split(), "reminder functionality")



    @_set.command(name="suppressbotspam", aliases = ["botspamsuppress"], extras=FEATURE)
    @commands.check(SERVER)
    async def _set_suppressbotspam(self, ctx, *, args: str = ""):
        """🔒 Enable/disable suppression of edit/delete notifications in the botspam channel

        `on` or `off`
        """
        await fnc_set.switch_functionality(ctx, args.split(), "suppress botspam edit/delete")



    @_set.command(name="timeout", aliases = ["muting"], extras=FEATURE)
    @commands.check(SERVER)
    async def _set_timeout(self, ctx, *, args: str = ""):
        """🔒 Enable/disable timeout system

        `on` or `off`
        Muted members get the `<prefix>set timeoutrole` role instead of their other roles.
        """
        await fnc_set.switch_functionality(ctx, args.split(), "timeout system")



    @_set.command(name="turingtest", aliases = ["turing"], extras=FEATURE)
    @commands.check(SERVER)
    async def _set_turingtest(self, ctx, *, args: str = ""):
        """🔒 Enable/disable turing test
        (only available if access wall is enabled)

        `<prefix>set turingtest on/off`: kicks unverified members who react to the `<prefix>set turingmsg` message.
        Bot accounts tend to react there, so tell your members in #rules not to.
        """
        await fnc_set.switch_functionality(ctx, args.split(), "turing test")



    @_set.command(name="turingaction", aliases = ["turingban", "turingkick", "turingpenalty"], extras=FEATURE)
    @commands.check(SERVER)
    async def _set_turingaction(self, ctx, *, args: str = ""):
        """🔒 Set whether the turing test kicks or bans

        `kick` (default) or `ban`
        Kicked users can rejoin and try again, banned users can't.
        """
        await fnc_set.set_turing_action(ctx, args.split())



    @_set.command(name="turingbanmsg", aliases = ["turingbanmessage"], extras=FEATURE)
    @commands.check(SERVER)
    async def _set_turingbanmsg(self, ctx, *, args: str = ""):
        """🔒 Enable/disable the DM to users kicked/banned by the turing test

        `on` or `off`
        Set the text via `<prefix>set turingbantext <text>`.
        """
        await fnc_set.switch_functionality(ctx, args.split(), "turing ban message")



    @_set.command(name="turingmsg", aliases = ["turingcalibration", "turingmessage"], extras=FEATURE)
    @commands.check(SERVER)
    async def _set_turingcalibration(self, ctx, *, args: str = ""):
        """🔒 Recalibrate turing test

        Uses the last message of the turing channel, or give a message ID/link.
        """
        await fnc_set.calibrate_turing_test(ctx, args.split())



    @_set.command(name="welcome", aliases = ["welcoming"], extras=FEATURE)
    @commands.check(SERVER)
    async def _set_welcome(self, ctx, *, args: str = ""):
        """🔒 Enable/disable welcome messages

        `on` or `off`
        Sent to the general channel on join (with access wall: on verification).
        """
        await fnc_set.switch_functionality(ctx, args.split(), "welcome message")



    @_set.group(name="inactivityfilter", aliases = ["userfilter", "userinactivityfilter"], invoke_without_command=True, case_insensitive=True, extras=FEATURE)
    @commands.check(SERVER)
    async def _set_inactivityfilter(self, ctx, *, args: str = ""):
        """🔒 Enable/disable inactivity filter

        `<prefix>set inactivityfilter on/off`, `<prefix>set inactivityfilter days 90` sets after how many days.
        """
        await fnc_set.set_inactivity_filter(ctx, args.split())



    @_set_inactivityfilter.command(name="days", aliases = ["day", "time", "triggertime"])
    @commands.check(SERVER)
    async def _set_inactivityfilter_days(self, ctx, *, args: str = ""):
        """🔒 Set after how many days members count as inactive

        `<prefix>set inactivityfilter days <number>` (at least 7)
        """
        await fnc_set.set_inactivity_days(ctx, args.split())



    #########################################################################################################
    ##                                    notification on/off switches                                     ##
    #########################################################################################################



    @_set.command(name="penaltynotifier", aliases = ["penaltynotification", "usermutebankicknotification"], extras=NOTIF)
    @commands.check(SERVER)
    async def _set_penaltynotifier(self, ctx, *, args: str = ""):
        """🔒 Enable/disable DM notifications to users who get banned/kicked/muted

        `on` or `off`
        """
        await fnc_set.switch_notification(ctx, args.split(), "user mute/ban/kick")



    @_set.command(name="detailederrorreporting", aliases = ["detailederrornotification"], extras=NOTIF)
    @commands.check(SERVER)
    async def _set_detailederrornotification(self, ctx, *, args: str = ""):
        """🔒 Enable/disable detailed error reports in the botspam channel

        `on` or `off`
        """
        await fnc_set.switch_notification(ctx, args.split(), "detailed error reporting")



    @_set.command(name="channelnotification", aliases = ["channelsnotification"], extras=NOTIF)
    @commands.check(SERVER)
    async def _set_channelnotification(self, ctx, *, args: str = ""):
        """🔒 Enable/disable notifications for created/deleted channels

        `on` or `off`
        """
        await fnc_set.switch_notification(ctx, args.split(), "create/delete channel")



    @_set.command(name="threadnotification", aliases = ["threadsnotification"], extras=NOTIF)
    @commands.check(SERVER)
    async def _set_threadnotification(self, ctx, *, args: str = ""):
        """🔒 Enable/disable notifications for created/deleted threads

        `on` or `off`
        """
        await fnc_set.switch_notification(ctx, args.split(), "create/delete thread")



    @_set.command(name="rolenotification", aliases = ["rolesnotification"], extras=NOTIF)
    @commands.check(SERVER)
    async def _set_rolenotification(self, ctx, *, args: str = ""):
        """🔒 Enable/disable notifications for created/deleted roles

        `on` or `off`
        """
        await fnc_set.switch_notification(ctx, args.split(), "create/delete role")



    @_set.command(name="assignnotification", aliases = ["assignotification"], extras=NOTIF)
    @commands.check(SERVER)
    async def _set_assignnotification(self, ctx, *, args: str = ""):
        """🔒 Enable/disable notifications for assigned/unassigned roles

        `on` or `off`
        """
        await fnc_set.switch_notification(ctx, args.split(), "assign role")



    @_set.command(name="vcnotification", aliases = ["voicechatnotification"], extras=NOTIF)
    @commands.check(SERVER)
    async def _set_vcnotification(self, ctx, *, args: str = ""):
        """🔒 Enable/disable notifications for users joining/leaving voice chats

        `on` or `off`
        """
        await fnc_set.switch_notification(ctx, args.split(), "join/leave voicechat")



    @_set.command(name="joinleavenotification", aliases = ["serverjoinleavenotification"], extras=NOTIF)
    @commands.check(SERVER)
    async def _set_joinleavenotification(self, ctx, *, args: str = ""):
        """🔒 Enable/disable notifications for users joining/leaving the server

        `on` or `off`
        """
        await fnc_set.switch_notification(ctx, args.split(), "join/leave server")



    @_set.command(name="editnotification", aliases = ["msgeditnotification", "messageeditnotification"], extras=NOTIF)
    @commands.check(SERVER)
    async def _set_editnotification(self, ctx, *, args: str = ""):
        """🔒 Enable/disable notifications for edited and deleted messages

        `on` or `off`
        """
        await fnc_set.switch_notification(ctx, args.split(), "edit message")



    @_set.command(name="usernamenotification", aliases = ["namechangenotification"], extras=NOTIF)
    @commands.check(SERVER)
    async def _set_usernamenotification(self, ctx, *, args: str = ""):
        """🔒 Enable/disable notifications for users changing their server name

        `on` or `off`
        """
        await fnc_set.switch_notification(ctx, args.split(), "user name change")



    @_set.command(name="eventnotification", aliases = ["scheduledeventnotification", "eventsnotification"], extras=NOTIF)
    @commands.check(SERVER)
    async def _set_eventnotification(self, ctx, *, args: str = ""):
        """🔒 Enable/disable notifications for scheduled events

        `on` or `off`
        """
        await fnc_set.switch_notification(ctx, args.split(), "scheduled event")



    @_set.command(name="invitenotification", aliases = ["invitationnotification", "invitecreatenotification"], extras=NOTIF)
    @commands.check(SERVER)
    async def _set_invitenotification(self, ctx, *, args: str = ""):
        """🔒 Enable/disable notifications for created invites

        `on` or `off`
        """
        await fnc_set.switch_notification(ctx, args.split(), "invite")



    @_set.command(name="modsmodsmodsnotification", aliases = ["modsmodsmods"], extras=NOTIF)
    @commands.check(SERVER)
    async def _set_modsmodsmodsnotification(self, ctx, *, args: str = ""):
        """🔒 Enable/disable notifications for when users write 'mods mods mods'

        `on` or `off`
        """
        await fnc_set.switch_notification(ctx, args.split(), "mods mods mods")



    #########################################################################################################
    ##                                       text customisation                                            ##
    #########################################################################################################



    @_set.command(name="welcometext", aliases = ["welcomemsgtext", "welcomemessagetext"], extras=TEXT)
    @commands.check(SERVER)
    async def _set_welcometext(self, ctx, *, args: str = ""):
        """🔒 Set the welcome message text

        Depending on whether the access wall is set `on` or `off` a different text will be saved.
        Without argument the text is set back to default. Write `@user` to mention the new member and `emoji:<name>` for bot emoji.
        """
        await fnc_set.set_welcome_text(ctx, args.strip())



    @_set.command(name="accesswalltext", aliases = ["accesswallmsg"], extras=TEXT)
    @commands.check(SERVER)
    async def _set_accesswalltext(self, ctx, *, args: str = ""):
        """🔒 Set the initial message text in the access wall when new users join

        Without argument the text is set back to default. Write `@user` to mention the new member and `emoji:<name>` for bot emoji.
        """
        await fnc_set.set_accesswall_text(ctx, args.strip())



    @_set.command(name="turingbantext", aliases = ["turingbanmsgtext", "turingbanmessagetext"], extras=TEXT)
    @commands.check(SERVER)
    async def _set_turingbantext(self, ctx, *, args: str = ""):
        """🔒 Set the DM text for those failing the turing test (kicked or banned).

        Use command without argument to disable message.
        """
        await fnc_set.set_turingban_text(ctx, args.strip())



    #########################################################################################################
    ##                                    roles and reaction roles                                         ##
    #########################################################################################################



    @_set.group(name="rolecat", aliases = ["rolecategory"], invoke_without_command=True, case_insensitive=True, extras=ROLES)
    @commands.check(SERVER)
    async def _set_rolecat(self, ctx, *, args: str = ""):
        """🔒 Set category for roles

        `<prefix>set rolecat <role> <category>` (several roles as @mentions), see also `<prefix>set rolecat between`.
        """
        await fnc_setr.set_role_category(ctx, args.split())



    @_set_rolecat.command(name="between", aliases = ["amidst"])
    @commands.check(SERVER)
    async def _set_rolecat_between(self, ctx, *, args: str = ""):
        """🔒 Set category for roles between 2 roles

        `<prefix>set rolecat between <@role1> <@role2> <category>` (incl. the two roles)
        """
        await fnc_setr.set_role_category_between(ctx, args.split())



    @_set.command(name="rolemoji", aliases = ["roleemoji"], extras=ROLES)
    @commands.check(SERVER)
    async def _set_rolemoji(self, ctx, *, args: str = ""):
        """🔒 Set emoji of roles (for reacts)

        `<prefix>set rolemoji <role> <emoji>` (several pairs separated by semicolons), then `<prefix>rcupdate`.
        """
        await fnc_setr.set_role_emoji(ctx, args)



    @_set.group(name="assignability", aliases = ["roleassignability"], invoke_without_command=True, case_insensitive=True, extras=ROLES)
    @commands.check(SERVER)
    async def _set_assignability(self, ctx, *, args: str = ""):
        """🔒 Set assignability of roles

        `<prefix>set assignability <role or category> true/false`: whether members can give it to themselves.
        """
        await fnc_setr.set_assignability(ctx, args.split())



    @_set_assignability.command(name="allon", aliases = ["alltrue", "all"])
    @commands.check(SERVER)
    async def _set_assignability_allon(self, ctx, *, args: str = ""):
        """🔒 Sets all roles (with no extra perms) to assignable

        Special roles (timeout role, verified role, ...) stay unassignable.
        """
        await fnc_setr.set_assignability_all(ctx, True)



    @_set_assignability.command(name="alloff", aliases = ["allfalse"])
    @commands.check(SERVER)
    async def _set_assignability_alloff(self, ctx, *, args: str = ""):
        """🔒 Sets all roles to NOT assignable"""
        await fnc_setr.set_assignability_all(ctx, False)



    @_set_assignability.command(name="allbelow", aliases = ["under", "below"])
    @commands.check(SERVER)
    async def _set_assignability_allbelow(self, ctx, *, args: str = ""):
        """🔒 Set role assignability below certain role

        `<prefix>set assignability allbelow <role> true/false` (incl. that role)
        """
        await fnc_setr.set_assignability_below(ctx, args.split())



    @_set.command(name="reactrolecat", aliases = ["reactionrolecategories", "reactrolecategory"], extras=ROLES)
    @commands.check(SERVER)
    async def _set_reactrolecategories(self, ctx, *, args: str = ""):
        """🔒 Include/exclude role categories for reaction role feature

        `<prefix>set reactrolecat <category> on/off`, also `rename <new name>` or `remove`.
        """
        await fnc_setr.set_reactrole_category(ctx, args.split())



    @_set.command(name="reactroleorder", aliases = ["reactionroleorder", "reactionrolerank", "reactrolerank", "reactcatorder", "reactcatrank"], extras=ROLES)
    @commands.check(SERVER)
    async def _set_reactroleorder(self, ctx, *, args: str = ""):
        """🔒 Set the order of reaction role categories

        `<prefix>set reactroleorder <category> <position>` (1 is the first)
        """
        await fnc_setr.set_reactrole_order(ctx, args.split())



    @_set.command(name="reactrolesorting", aliases = ["reactionrolesorting", "reactrolesort", "reactionrolesort", "reactcatsort", "reactcatsorting"], extras=ROLES)
    @commands.check(SERVER)
    async def _set_reactrolesorting(self, ctx, *, args: str = ""):
        """🔒 Set sorting of roles within reaction role categories

        `<prefix>set reactrolesorting rank` (role hierarchy) or `alphabetical`
        """
        await fnc_setr.set_reactrole_sorting(ctx, args.split())



    @_set.command(name="reactroletype", aliases = ["reactionroletype", "reactrolebutton", "reactbuttontype"], extras=ROLES)
    @commands.check(SERVER)
    async def _set_reactroletype(self, ctx, *, args: str = ""):
        """🔒 Set button type of roles within category

        `<prefix>set reactroletype <category> f` (free) or `r` (radiobutton: only one role, e.g. for colours)
        """
        await fnc_setr.set_reactrole_type(ctx, args.split())



    @_set.command(name="accesswallcat", aliases = ["accesswallcategory", "wallcat", "wallcategory"], extras=ROLES)
    @commands.check(SERVER)
    async def _set_accesswallcat(self, ctx, *, args: str = ""):
        """🔒 Mark reaction role category for the access wall

        `<prefix>set accesswallcat <category> on/off`, see `<prefix>set accesswallroles`.
        """
        await fnc_setr.set_reactrole_accesswall(ctx, args.split())



    @_set.command(name="reactroleembed", aliases = ["reactionroleembed"], extras=ROLES)
    @commands.check(SERVER)
    async def _set_reactroleembed(self, ctx, *, args: str = ""):
        """🔒 Set customised embed for reaction role category

        `<prefix>set reactroleembed <category> ;; <title> ;; <text> ;; <footer> ;; <HEX colour>` (`remove` for default)
        """
        await fnc_setr.set_reactrole_embed(ctx, args)



    @_set.command(name="protection", aliases = ["protecc", "protect"], extras=PROTECT)
    @commands.check(SERVER)
    async def _set_protection(self, ctx, *, args: str = ""):
        """🔒 Protect a role or user from ban/kick/mute

        `<prefix>set protection <@role/user> <soft/hard/none> <ban/kick/mute>`, e.g. `<prefix>set protection @Staff soft ban`
        `soft` asks for confirmation, `hard` blocks the command.
        """
        await fnc_setr.set_protection(ctx, args.split())



    #########################################################################################################
    ##                                       bot-wide settings                                             ##
    #########################################################################################################



    @_set.command(name="activity", aliases = ["status"], extras=BOT)
    @commands.check(utl_c.check_is_bot_master)
    async def _set_status(self, ctx, *, args: str = ""):
        """🔒 Set the bot status displayed in the sidebar

        `<prefix>set activity <c/l/p/s/w/n> <text>` (competing, listening, playing, streaming, watching, none)
        """
        await fnc_set.set_activity(ctx, args.split())



    @_set.command(name="emoji", aliases = ["emojis"], extras=BOT)
    @commands.check(utl_c.check_is_bot_master)
    async def _set_emojis(self, ctx, *, args: str = ""):
        """🔒 Set emojis the bot uses in its messages

        `<prefix>set emoji <name> <emoji>`, names in `<prefix>settings emoji`
        """
        await fnc_set.set_emoji(ctx, args.split())



    @_set.command(name="permission", aliases = ["permissions", "perm", "perms"], extras=BOT)
    @commands.check(utl_c.check_is_bot_master)
    async def _set_permission(self, ctx, *, args: str = ""):
        """🔒 Set what moderator tiers are allowed to do

        `<prefix>set permission <permission> <user/t1-t4/mods> on/off`, e.g. `<prefix>set permission ban t3 on`
        """
        await fnc_set.set_permission(ctx, args.split())



    @commands.command(name="botmaster", aliases = ["botmasters"])
    @commands.check(utl_c.check_is_bot_master)
    async def _botmaster(self, ctx, *, args: str = ""):
        """🔒 Show, add or remove bot masters

        `<prefix>botmaster` lists them, the host can `<prefix>botmaster add @user` or `remove @user`.
        """
        await fnc_set.bot_master(ctx, args.split())



    @commands.command(name="setup", aliases = ["botsetup"])
    @commands.check(SERVER)
    async def _setup(self, ctx, *, args: str = ""):
        """🔒 Set up moderation features of this server

        Step by step through the most important settings, answer `skip` or `cancel` any time.
        """
        await fnc_setup.setup(ctx)



    @commands.command(name='inactivitycheck', aliases = ['checkinactive', 'checkinactives'])
    @commands.check(SERVER)
    async def _inactivitycheck(self, ctx, *, args: str = ""):
        """🔒 Check for members who haven't been active in x days

        Puts members without messages in the past days into the inactivity channel, e.g. `<prefix>inactivitycheck 30`
        """
        await fnc_inact.inactivity_check(ctx, args.split())



    @commands.command(name='moderation', aliases = ["moderate"])
    @commands.guild_only()
    @commands.check(utl_c.check_is_bot_master)
    async def _moderation(self, ctx, *, args: str = ""):
        """🔒 Enables/disables moderation on this server

        `<prefix>moderation on/off`, without argument shows the current state.
        """
        await fnc_set.set_moderation(ctx, args.split())



async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(Administration_of_Settings(bot))

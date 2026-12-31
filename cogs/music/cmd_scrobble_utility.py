from   discord.ext                                import commands
from   cogs.admin.fnc_settings                    import SettingsFunctions       as fnc_set
from   cogs.utils.utl_checks                      import ComCheckUtils           as utl_c
from   cogs.utils.utl_general                     import GeneralUtils            as utl_g
from   cogs.music.maintenance.fnc_scrobble_update import ScrobbleUpdateFunctions as fnc_su
from   cogs.music.stats.fnc_whoknows              import WhoKnowsFunctions       as fnc_wk
from   cogs.music.stats.fnc_crowns                import CrownFunctions          as fnc_cr
from   cogs.music.stats.fnc_scrobble_stats        import StatsFunctions          as fnc_st
from   cogs.music.stats.fnc_scrobble_user         import UserStatsFunctions      as fnc_us
from   cogs.music.stats.fnc_year_review           import YearReviewFunctions     as fnc_yr
from   cogs.music.stats.fnc_scrobble_info         import ScrobbleInfoFunctions   as fnc_si
from   cogs.music.external.fnc_recommend          import RecommendFunctions      as fnc_rec
from   cogs.music.maintenance.fnc_scrobble_admin  import ScrobbleAdminFunctions  as fnc_sa

# COG FOR THE SCROBBLE DATABASE (UPDATES, STATISTICS, WHO KNOWS, CROWNS, ALIASES)
# (the plays commands with graphs, ap/abp/atp/gp and their server versions, are in cmd_scrobble_visualization)
# scrobbles are stored bot-wide, so commands changing other people's data are managed on the main server

MUSIC_SETTINGS = utl_c.check_mod_permission("music_settings")



def main_server_mods_or(allowed_anywhere):
    """command check for bot-wide music data: music_settings permission on the main server, or anywhere if allowed_anywhere(ctx)"""
    def predicate(ctx) -> bool:
        return allowed_anywhere(ctx) or (utl_c.check_is_main_server(ctx) and MUSIC_SETTINGS(ctx))
    return predicate



class Music_Scrobbling(commands.Cog):
    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot



    def cog_check(self, ctx) -> bool:
        # every command of this cog only runs on the active instance
        return utl_c.check_is_active(ctx)



    #########################################################################################################
    ##                                            updates                                                  ##
    #########################################################################################################



    @commands.command(name='u', aliases = ['update', 'fmu', 'fmupdate', "scrobbleupdate"])
    @commands.check(utl_c.check_is_import_scrobbles_enabled)
    async def _scrobble_update(self, ctx, *, args: str = ""):
        """Manually update your scrobbles

        Fetches your new scrobbles, `<prefix>u --force 2 weeks` reloads the past 2 weeks.
        """
        await fnc_su.scrobble_update(ctx, args.split())



    @commands.command(name='fmdebug', aliases = ["scrobbledebug"])
    @commands.check(utl_c.check_is_import_scrobbles_enabled)
    async def _scrobble_debug(self, ctx):
        """㊙️ Resync your scrobble data

        Rematches your scrobbled names (e.g. after new artist aliases) and removes duplicates.
        """
        await fnc_su.scrobble_debug(ctx)



    @commands.command(name='reloaddbs', aliases = ["reloadscrobbles", "reloadrwdb"])
    @commands.check(utl_c.check_is_import_scrobbles_enabled)
    @commands.check(utl_c.check_is_main_server)
    @commands.check(MUSIC_SETTINGS)
    async def _reload_scrobble_databases(self, ctx, *, args: str = ""):
        """🔒 Resync the scrobble data of everyone

        Rematches all scrobbled names, `<prefix>reloaddbs full` also removes duplicates (takes a while).
        """
        await fnc_su.reload_scrobble_databases(ctx, args.split())



    #########################################################################################################
    ##                                           who knows                                                 ##
    #########################################################################################################



    @commands.command(name='wk', aliases = ["w", "whoknows", "whoknowsartist"])
    @commands.guild_only()
    @commands.check(utl_c.check_is_import_scrobbles_enabled)
    async def _whoknowsartist(self, ctx, *, args: str = ""):
        """List of users with most scrobbles of an artist

        `<prefix>wk <artist>` (without: your current artist), add e.g. `year` or `2023` for only those plays.
        The top listener with 30+ plays gets the crown, `<prefix>gwk` shows all users of the bot.
        """
        await fnc_wk.whoknows(ctx, args, "artist")



    @commands.command(name='wka', aliases = ["whoknowsalbum", "wa"])
    @commands.guild_only()
    @commands.check(utl_c.check_is_import_scrobbles_enabled)
    async def _whoknowsalbum(self, ctx, *, args: str = ""):
        """List of users with most scrobbles of an album

        `<prefix>wka <artist> - <album>` or just `<album>` (without: your current album), add e.g. `year` or `2023`.
        `<prefix>gwka` shows all users of the bot.
        """
        await fnc_wk.whoknows(ctx, args, "album")



    @commands.command(name='wkt', aliases = ["whoknowstrack", "wt"])
    @commands.guild_only()
    @commands.check(utl_c.check_is_import_scrobbles_enabled)
    async def _whoknowstrack(self, ctx, *, args: str = ""):
        """List of users with most scrobbles of a track

        `<prefix>wkt <artist> - <track>` or just `<track>` (without: your current track), add e.g. `year` or `2023`.
        `<prefix>gwkt` shows all users of the bot.
        """
        await fnc_wk.whoknows(ctx, args, "track")



    @commands.command(name='gwk', aliases = ["gw", "globalwhoknows", "globalwhoknowsartist"])
    @commands.guild_only()
    @commands.check(utl_c.check_is_import_scrobbles_enabled)
    async def _whoknowsartistglobal(self, ctx, *, args: str = ""):
        """㊙️ Who knows an artist among all users of this bot

        Users outside of this server are shown as 'private user'. A timeframe or year like `2023` counts only those plays.
        """
        await fnc_wk.whoknows(ctx, args, "artist", "global")



    @commands.command(name='gwka', aliases = ["globalwhoknowsalbum", "gwa"])
    @commands.guild_only()
    @commands.check(utl_c.check_is_import_scrobbles_enabled)
    async def _whoknowsalbumglobal(self, ctx, *, args: str = ""):
        """㊙️ Who knows an album among all users of this bot

        A timeframe or year like `2023` counts only those plays.
        """
        await fnc_wk.whoknows(ctx, args, "album", "global")



    @commands.command(name='gwkt', aliases = ["globalwhoknowstrack", "gwt"])
    @commands.guild_only()
    @commands.check(utl_c.check_is_import_scrobbles_enabled)
    async def _whoknowstrackglobal(self, ctx, *, args: str = ""):
        """㊙️ Who knows a track among all users of this bot

        A timeframe or year like `2023` counts only those plays.
        """
        await fnc_wk.whoknows(ctx, args, "track", "global")



    @commands.command(name='fwk', aliases = ["firstartist", "first", 'fw'])
    @commands.guild_only()
    @commands.check(utl_c.check_is_import_scrobbles_enabled)
    async def _firstartist(self, ctx, *, args: str = ""):
        """List of users who scrobbled this artist the earliest

        `<prefix>fwk <artist>` (without: your current artist)
        """
        await fnc_wk.first_scrobblers(ctx, args, "artist")



    @commands.command(name='fwka', aliases = ['firstalbum', 'fwa'])
    @commands.guild_only()
    @commands.check(utl_c.check_is_import_scrobbles_enabled)
    async def _firstalbum(self, ctx, *, args: str = ""):
        """List of users who scrobbled this album the earliest

        `<prefix>fwka <artist> - <album>` or just `<album>` (without: your current album)
        """
        await fnc_wk.first_scrobblers(ctx, args, "album")



    @commands.command(name='fwkt', aliases = ["firsttrack", 'fwt'])
    @commands.guild_only()
    @commands.check(utl_c.check_is_import_scrobbles_enabled)
    async def _firsttrack(self, ctx, *, args: str = ""):
        """List of users who scrobbled this track the earliest

        `<prefix>fwkt <artist> - <track>` or just `<track>` (without: your current track)
        """
        await fnc_wk.first_scrobblers(ctx, args, "track")



    #########################################################################################################
    ##                                             crowns                                                  ##
    #########################################################################################################



    @commands.command(name='crowns', aliases = ["crown"])
    @commands.guild_only()
    @commands.check(utl_c.check_is_import_scrobbles_enabled)
    async def _crowns(self, ctx, *, args: str = ""):
        """Shows crowns of a user on this server

        `<prefix>crowns @user` for someone else's crowns.
        """
        await fnc_cr.crowns(ctx, args.split())



    @commands.command(name='servercrowns', aliases = ["servercrown", "crownleaderboard", "clb", "crownsleaderboard"])
    @commands.guild_only()
    @commands.check(utl_c.check_is_import_scrobbles_enabled)
    async def _servercrowns(self, ctx):
        """Shows leaderboard of crowns per user on this server"""
        await fnc_cr.server_crowns_leaderboard(ctx)



    @commands.command(name='serverartistcrowns', aliases = ["serverartistcrownholders", "sach", "servercrownholders", "sch", "artistcrowns"])
    @commands.guild_only()
    @commands.check(utl_c.check_is_import_scrobbles_enabled)
    async def _servercrownholders(self, ctx, *, args: str = ""):
        """Shows top 100 artists of this server + crown holders

        `<prefix>sach 50` for the top 50, `<prefix>sach all` for all artists.
        """
        await fnc_cr.server_artist_crowns(ctx, args.split())



    @commands.group(name='peek', aliases = ["crownpeek"], invoke_without_command=True, case_insensitive=True)
    @commands.guild_only()
    @commands.check(utl_c.check_is_import_scrobbles_enabled)
    async def _crownpeek(self, ctx, *, args: str = ""):
        """Show which crowns you *could* get

        Artists you are the top listener of (30+ plays) without having their crown, `<prefix>peek @user` for others.
        Mods turn it on with `<prefix>peek on`.
        """
        # checked here instead of as command check, as group checks also apply to the on/off subcommands
        if not utl_g.functionality_enabled(ctx.guild.id, "crown peek"):
            if ctx.bot.is_moderated_server(ctx.guild.id):
                await ctx.send(f"Crown peek is turned off on this server. Users with `music_settings` permission can turn it on via `{ctx.bot.prfx}peek on`.")
            else:
                await ctx.send("Crown peek is turned off on this server (it can only be turned on on servers with moderation enabled).")
            return
        await fnc_cr.crown_peek(ctx, args.split())



    @_crownpeek.command(name='on', aliases = ["enable"])
    @commands.check(MUSIC_SETTINGS)
    async def _crownpeek_on(self, ctx):
        """🔒 Turn the crown peek command on for this server"""
        await fnc_set.switch_functionality(ctx, ["on"], "crown peek")



    @_crownpeek.command(name='off', aliases = ["disable"])
    @commands.check(MUSIC_SETTINGS)
    async def _crownpeek_off(self, ctx):
        """🔒 Turn the crown peek command off for this server"""
        await fnc_set.switch_functionality(ctx, ["off"], "crown peek")



    @commands.command(name='crownseed', aliases = ["seedcrowns"])
    @commands.guild_only()
    @commands.check(utl_c.check_is_import_scrobbles_enabled)
    @commands.check(MUSIC_SETTINGS)
    async def _crownseed(self, ctx, *, args: str = ""):
        """🔒 Hands out crowns to the top listeners of this server

        Hands out free crowns, `<prefix>crownseed reset` recalculates all crowns of this server.
        """
        await fnc_cr.crown_seed(ctx, args.split())



    #########################################################################################################
    ##                                            top lists                                                ##
    #########################################################################################################



    @commands.command(name='ta', aliases = ["topartist", "topartists"])
    @commands.check(utl_c.check_is_import_scrobbles_enabled)
    async def _topartists(self, ctx, *, args: str = ""):
        """Your top artists

        `<prefix>ta year` (default `month`, also e.g. `week`, `alltime` or `2023`), mention a user for theirs.
        """
        await fnc_st.user_top(ctx, args.split(), "artist")



    @commands.command(name='tab', aliases = ["topalbum", "topalbums"])
    @commands.check(utl_c.check_is_import_scrobbles_enabled)
    async def _topalbums(self, ctx, *, args: str = ""):
        """Your top albums

        `<prefix>tab year` (default `month`, also e.g. `week`, `alltime` or `2023`), mention a user for theirs.
        """
        await fnc_st.user_top(ctx, args.split(), "album")



    @commands.command(name='tt', aliases = ["toptrack", "toptracks"])
    @commands.check(utl_c.check_is_import_scrobbles_enabled)
    async def _toptracks(self, ctx, *, args: str = ""):
        """Your top tracks

        `<prefix>tt year` (default `month`, also e.g. `week`, `alltime` or `2023`), mention a user for theirs.
        """
        await fnc_st.user_top(ctx, args.split(), "track")



    @commands.command(name='sa', aliases = ["serverartist", "serverartists"])
    @commands.guild_only()
    @commands.check(utl_c.check_is_import_scrobbles_enabled)
    async def _serverartists(self, ctx, *, args: str = ""):
        """Serverwide top artists

        `<prefix>sa month` (default `week`), sorted by `score` (default), `plays` or `listeners`.
        """
        await fnc_st.server_top(ctx, args.split(), "artist")



    @commands.command(name='sab', aliases = ["serveralbum", "serveralbums"])
    @commands.guild_only()
    @commands.check(utl_c.check_is_import_scrobbles_enabled)
    async def _serveralbums(self, ctx, *, args: str = ""):
        """Serverwide top albums

        `<prefix>sab month` (default `week`), sorted by `score` (default), `plays` or `listeners`.
        """
        await fnc_st.server_top(ctx, args.split(), "album")



    @commands.command(name='st', aliases = ["servertrack", "servertracks"])
    @commands.guild_only()
    @commands.check(utl_c.check_is_import_scrobbles_enabled)
    async def _servertracks(self, ctx, *, args: str = ""):
        """Serverwide top tracks

        `<prefix>st month` (default `week`), sorted by `score` (default), `plays` or `listeners`.
        """
        await fnc_st.server_top(ctx, args.split(), "track")



    @commands.command(name='saa', aliases = ["serverartistalbum", "serverartistalbums"])
    @commands.guild_only()
    @commands.check(utl_c.check_is_import_scrobbles_enabled)
    async def _serverartistalbums(self, ctx, *, args: str = ""):
        """Serverwide top albums of an artist

        `<prefix>saa <artist>` (without: your current artist), add e.g. `year` or `plays`/`listeners` sorting.
        """
        await fnc_st.server_artist_top(ctx, args.split(), "album")



    @commands.command(name='sat', aliases = ["serverartisttrack", "serverartisttracks"])
    @commands.guild_only()
    @commands.check(utl_c.check_is_import_scrobbles_enabled)
    async def _serverartisttracks(self, ctx, *, args: str = ""):
        """Serverwide top tracks of an artist

        `<prefix>sat <artist>` (without: your current artist), add e.g. `year` or `plays`/`listeners` sorting.
        """
        await fnc_st.server_artist_top(ctx, args.split(), "track")



    #########################################################################################################
    ##                                             plays                                                   ##
    #########################################################################################################



    @commands.command(name='aa', aliases = ["artistalbums"])
    @commands.check(utl_c.check_is_import_scrobbles_enabled)
    async def _artistalbums(self, ctx, *, args: str = ""):
        """Your top albums of an artist

        `<prefix>aa <artist>` (without: your current artist), add e.g. `year` or `2023` for only that time.
        """
        await fnc_st.artist_items(ctx, args.split(), "album")



    @commands.command(name='at', aliases = ["artisttracks", "favs", "fav"])
    @commands.check(utl_c.check_is_import_scrobbles_enabled)
    async def _artisttracks(self, ctx, *, args: str = ""):
        """Your top tracks of an artist

        `<prefix>at <artist>` (without: your current artist), add e.g. `year` or `2023` for only that time.
        """
        await fnc_st.artist_items(ctx, args.split(), "track")



    @commands.command(name='abt', aliases = ["albumtracks", 'albumtrack'])
    @commands.check(utl_c.check_is_import_scrobbles_enabled)
    async def _albumtracks(self, ctx, *, args: str = ""):
        """Your track plays of each song on an album

        `<prefix>abt <artist> - <album>` or just `<album>`, add e.g. `year` or `2023` for only that time.
        """
        await fnc_st.album_tracks(ctx, args.split())



    #########################################################################################################
    ##                                         personal stats                                              ##
    #########################################################################################################



    @commands.command(name='stats', aliases = ["stat", "scrobbles"])
    @commands.check(utl_c.check_is_import_scrobbles_enabled)
    async def _stats(self, ctx, *, args: str = ""):
        """Shows your scrobble stats

        Mention a user for theirs, add e.g. `month` or `2023` for the stats of that time.
        """
        await fnc_us.stats(ctx, args.split())



    @commands.command(name='year', aliases = ["yearreview", "review", "yir", "yearinreview", "recap", "wrapped"])
    @commands.check(utl_c.check_is_import_scrobbles_enabled)
    async def _year_review(self, ctx, *, args: str = ""):
        """Shows your year in review

        `<prefix>year 2023`: your top genres, artists, albums and tracks, compared to the year before.
        """
        await fnc_yr.year_review(ctx, args.split())



    @commands.command(name='o', aliases = ["overview"])
    @commands.check(utl_c.check_is_import_scrobbles_enabled)
    async def _scrobble_overview(self, ctx, *, args: str = ""):
        """Shows a daily overview of your scrobbles

        Listening time, plays and top genres/artist/album/track of the past 28 days (`<prefix>o 60` for more).
        """
        await fnc_us.overview(ctx, args.split())



    @commands.command(name='ms', aliases = ["milestone", "scrobble"])
    @commands.check(utl_c.check_is_import_scrobbles_enabled)
    async def _milestone(self, ctx, *, args: str = ""):
        """Shows scrobble/milestone

        `<prefix>ms` your last milestone, `<prefix>ms 1000` your 1000th scrobble, also `last` or `rand`.
        """
        await fnc_us.milestone(ctx, args.split())



    @commands.command(name='pace', aliases = ["pc"])
    @commands.check(utl_c.check_is_import_scrobbles_enabled)
    async def _pace(self, ctx, *, args: str = ""):
        """Shows your scrobble pace

        Based on the past 4 weeks (`<prefix>pace y` on the past year), `<prefix>pace 100000` for when you reach 100k.
        """
        await fnc_us.pace(ctx, args.split())



    @commands.group(name='streak', aliases = ["str"], invoke_without_command=True, case_insensitive=True)
    @commands.check(utl_c.check_is_import_scrobbles_enabled)
    async def _streak(self, ctx, *, args: str = ""):
        """Shows your current streak

        Mention a user for theirs, `<prefix>streaks` shows your streak history.
        """
        await fnc_us.streak(ctx, args.split())



    @_streak.command(name="history", aliases = ["all"])
    @commands.check(utl_c.check_is_import_scrobbles_enabled)
    async def _streak_history(self, ctx, *, args: str = ""):
        """Shows your streak history (see `<prefix>streaks`)"""
        await fnc_us.streak_history(ctx, args.split())



    @commands.command(name='streaks', aliases = ["streakhistory"])
    @commands.check(utl_c.check_is_import_scrobbles_enabled)
    async def _streaks(self, ctx, *, args: str = ""):
        """Shows your streak history

        Streaks of 25+ plays of an artist in a row, `<prefix>streaks album` or `<prefix>streaks track` for other streaks.
        """
        await fnc_us.streak_history(ctx, args.split())



    @commands.command(name='tastecomparison', aliases = ["compare", "comparison", "taste", "tastes", "t", "tastecompare", "tc"])
    @commands.check(utl_c.check_is_import_scrobbles_enabled)
    async def _taste_comparison(self, ctx, *, args: str = ""):
        """Compares most listened artists of 2 users

        `<prefix>t @user` compares your top artists and genres with theirs, `<prefix>t @user1 @user2` two others.
        Add e.g. `--year` or `--2021` to compare only that time.
        """
        await fnc_us.taste(ctx, args.split())



    @commands.command(name='rec', aliases = ["recommend"])
    @commands.check(utl_c.check_is_import_scrobbles_enabled)
    async def _recommend(self, ctx, *, args: str = ""):
        """Recommends albums you haven't scrobbled yet

        Well rated RateYourMusic albums of your genres, e.g. `<prefix>rec g:black metal 90s new`, mention a user for theirs.
        `<prefix>rec niche` for lesser known albums, `<prefix>rec curveball` for unusual genre combinations.
        """
        await fnc_rec.recommend(ctx, args.split())



    #########################################################################################################
    ##                                      database info and genres                                       ##
    #########################################################################################################



    @commands.command(name='as', aliases = ["da", "dba", "databaseartist", "artistspelling", "spelling"])
    @commands.check(utl_c.check_is_import_scrobbles_enabled)
    async def _databaseartist(self, ctx, *, args: str = ""):
        """All ways an artist is spelled in your scrobbles

        `<prefix>as <artist>` (without: your current artist)
        """
        await fnc_si.spellings(ctx, args.split(), "artist")



    @commands.command(name='abs', aliases = ["dab", "dbab", "databasealbum", "albumspelling"])
    @commands.check(utl_c.check_is_import_scrobbles_enabled)
    async def _databasealbum(self, ctx, *, args: str = ""):
        """All ways an album is spelled in your scrobbles

        `<prefix>abs <artist> - <album>` or just `<album>` (without: your current album)
        """
        await fnc_si.spellings(ctx, args.split(), "album")



    @commands.command(name='ts', aliases = ["dt", "dbt", "dat", "databasetrack", "trackspelling"])
    @commands.check(utl_c.check_is_import_scrobbles_enabled)
    async def _databasetrack(self, ctx, *, args: str = ""):
        """All ways a track is spelled in your scrobbles

        `<prefix>ts <artist> - <track>` or just `<track>` (without: your current track)
        """
        await fnc_si.spellings(ctx, args.split(), "track")



    @commands.command(name='g', aliases = ["genres", "genre", "ga", "genreartist", "genreartists"])
    @commands.check(utl_c.check_is_import_scrobbles_enabled)
    async def _usergenres(self, ctx, *, args: str = ""):
        """Your most listened genres, or your top artists of a genre

        `<prefix>g` your top genres (add e.g. `year` or `2021`), `<prefix>g metal` your top artists of a genre.
        """
        await fnc_si.genres(ctx, args.split())



    @commands.command(name='from', aliases = ["fromcountry"])
    @commands.check(utl_c.check_is_import_scrobbles_enabled)
    async def _fromcountry(self, ctx, *, args: str = ""):
        """Your artists from a given place

        `<prefix>from <country or region>`
        """
        await fnc_si.artists_from(ctx, args.split())



    #########################################################################################################
    ##                                       user bans (bot-wide)                                          ##
    #########################################################################################################



    @commands.command(name='crownban', aliases = ["cwban"])
    @commands.check(utl_c.check_is_import_scrobbles_enabled)
    @commands.check(utl_c.check_is_main_server)
    @commands.check(MUSIC_SETTINGS)
    async def _crownban(self, ctx, *, args: str = ""):
        """🔒 Ban users from gaining crowns

        `<prefix>crownban <user>` (on all servers), `<prefix>crownremove` removes their existing crowns.
        """
        await fnc_cr.set_ban(ctx, args.split(), "crown_banned", True)



    @commands.command(name='crownunban', aliases = ["cwunban"])
    @commands.check(utl_c.check_is_import_scrobbles_enabled)
    @commands.check(utl_c.check_is_main_server)
    @commands.check(MUSIC_SETTINGS)
    async def _crownunban(self, ctx, *, args: str = ""):
        """🔒 Unban users from gaining crowns

        `<prefix>crownunban <users>` (mentions, IDs or last.fm names)
        """
        await fnc_cr.set_ban(ctx, args.split(), "crown_banned", False)



    @commands.command(name='crownremove', aliases = ["cwremove"])
    @commands.check(utl_c.check_is_import_scrobbles_enabled)
    @commands.check(utl_c.check_is_main_server)
    @commands.check(MUSIC_SETTINGS)
    async def _crownremove(self, ctx, *, args: str = ""):
        """🔒 Remove crowns of users

        `<prefix>crownremove <user>` (on all servers), `<prefix>crownremove all` removes all crowns.
        """
        await fnc_cr.crown_remove(ctx, args.split())



    @commands.command(name='wkban', aliases = ["whoknowsban"])
    @commands.check(utl_c.check_is_import_scrobbles_enabled)
    @commands.check(utl_c.check_is_main_server)
    @commands.check(MUSIC_SETTINGS)
    async def _whoknowsban(self, ctx, *, args: str = ""):
        """🔒 Ban users from being displayed on who knows lists

        `<prefix>wkban <users>` (mentions, IDs or last.fm names)
        Also removes their crowns, and they can't gain new ones.
        """
        await fnc_cr.set_ban(ctx, args.split(), "wk_banned", True)



    @commands.command(name='wkunban', aliases = ["whoknowsunban"])
    @commands.check(utl_c.check_is_import_scrobbles_enabled)
    @commands.check(utl_c.check_is_main_server)
    @commands.check(MUSIC_SETTINGS)
    async def _whoknowsunban(self, ctx, *, args: str = ""):
        """🔒 Unban users from being displayed on who knows lists

        `<prefix>wkunban <users>` (mentions, IDs or last.fm names)
        """
        await fnc_cr.set_ban(ctx, args.split(), "wk_banned", False)



    @commands.command(name='scban', aliases = ["scrobbleban"])
    @commands.check(utl_c.check_is_import_scrobbles_enabled)
    @commands.check(utl_c.check_is_main_server)
    @commands.check(MUSIC_SETTINGS)
    async def _scrobbleban(self, ctx, *, args: str = ""):
        """🔒 Ban users from having their scrobbles saved in this bot's database

        `<prefix>scban <users>` (mentions, IDs or last.fm names)
        Deletes their scrobbles and crowns (after confirmation).
        """
        await fnc_cr.set_ban(ctx, args.split(), "scrobble_banned", True)



    @commands.command(name='scunban', aliases = ["scrobbleunban"])
    @commands.check(utl_c.check_is_import_scrobbles_enabled)
    @commands.check(utl_c.check_is_main_server)
    @commands.check(MUSIC_SETTINGS)
    async def _scrobbleunban(self, ctx, *, args: str = ""):
        """🔒 Unban users from having their scrobbles saved in this bot's database

        `<prefix>scunban <users>` (mentions, IDs or last.fm names)
        """
        await fnc_cr.set_ban(ctx, args.split(), "scrobble_banned", False)



    #########################################################################################################
    ##                                   NSFW, aliases, images (bot-wide)                                  ##
    #########################################################################################################



    @commands.command(name='tagstats', aliases = ["musicinfostats"])
    @commands.check(main_server_mods_or(utl_c.is_bot_master))
    async def _tagstats(self, ctx):
        """🔒 Shows how much music info the bot has saved

        How many artists, albums and tracks have tags, images, covers and lengths (can take a while).
        """
        await fnc_sa.show_info_stats(ctx)



    @commands.command(name='setnsfw', aliases = ["marknsfw"])
    @commands.check(utl_c.check_is_main_server)
    @commands.check(MUSIC_SETTINGS)
    async def _setnsfw(self, ctx, *, args: str = ""):
        """🔒 Mark album covers as NSFW

        `<prefix>setnsfw <artist> - <album>` (several separated by semicolons), `<prefix>set nsfw` changes how they are shown.
        """
        await fnc_sa.set_nsfw(ctx, args, True)



    @commands.command(name='setsfw', aliases = ["marksfw", "unmarknsfw"])
    @commands.check(utl_c.check_is_main_server)
    @commands.check(MUSIC_SETTINGS)
    async def _setsfw(self, ctx, *, args: str = ""):
        """🔒 Remove the NSFW marking from album covers

        `<prefix>setsfw <artist> - <album>` (several separated by semicolons)
        """
        await fnc_sa.set_nsfw(ctx, args, False)



    @commands.command(name='nsfwcheck', aliases = ["possiblensfw"])
    @commands.check(main_server_mods_or(utl_c.is_host))
    async def _nsfwcheck(self, ctx, *, args: str = ""):
        """🔒 List of album covers that might be NSFW

        Albums whose cover is blocked on RateYourMusic, most played first (the first time, collecting them can take a few minutes).
        `<prefix>nsfwcheck mark <numbers>` marks them as NSFW, `<prefix>nsfwcheck dismiss <numbers>` removes them from the list.
        """
        await fnc_sa.nsfw_check(ctx, args.replace(",", " ").split())



    @commands.command(name='addalias', aliases = ["newalias"])
    @commands.check(utl_c.check_is_import_scrobbles_enabled)
    @commands.check(utl_c.check_is_main_server)
    @commands.check(MUSIC_SETTINGS)
    async def _add_alias(self, ctx, *, args: str = ""):
        """🔒 Add artist name alias/redirect

        `<prefix>addalias <alias>, <official name>` (several pairs separated by semicolons)
        """
        await fnc_sa.add_alias(ctx, args)



    @commands.command(name='removealias', aliases = ["delalias"])
    @commands.check(utl_c.check_is_import_scrobbles_enabled)
    @commands.check(utl_c.check_is_main_server)
    @commands.check(MUSIC_SETTINGS)
    async def _remove_alias(self, ctx, *, args: str = ""):
        """🔒 Remove artist name alias/redirect

        `<prefix>removealias <name>` removes all redirects from and to it.
        """
        await fnc_sa.remove_alias(ctx, args)



    @commands.command(name='addalbumalias', aliases = ["newalbumalias"])
    @commands.check(utl_c.check_is_import_scrobbles_enabled)
    @commands.check(utl_c.check_is_main_server)
    @commands.check(MUSIC_SETTINGS)
    async def _add_album_alias(self, ctx, *, args: str = ""):
        """🔒 Add album name alias/redirect

        `<prefix>addalbumalias <artist>; <alias album>; <official album>`: scrobbles of both names then count as the same album.
        """
        await fnc_sa.add_album_alias(ctx, args)



    @commands.command(name='removealbumalias', aliases = ["delalbumalias"])
    @commands.check(utl_c.check_is_import_scrobbles_enabled)
    @commands.check(utl_c.check_is_main_server)
    @commands.check(MUSIC_SETTINGS)
    async def _remove_album_alias(self, ctx, *, args: str = ""):
        """🔒 Remove album name alias/redirect

        `<prefix>removealbumalias <artist>; <album>` removes all redirects from and to it.
        """
        await fnc_sa.remove_album_alias(ctx, args)



    @commands.command(name='showalias', aliases = ["alias"])
    @commands.check(utl_c.check_is_import_scrobbles_enabled)
    async def _show_alias(self, ctx, *, args: str = ""):
        """Show artist and album name aliases/redirects of an artist

        `<prefix>showalias <artist>`
        """
        await fnc_sa.show_alias(ctx, args)



    @commands.command(name='aliasexport', aliases = ["exportalias"])
    @commands.check(utl_c.check_is_import_scrobbles_enabled)
    @commands.check(MUSIC_SETTINGS)
    async def _export_alias(self, ctx, *, args: str = ""):
        """🔒 Export artist name alias/redirect list

        TAB-delimited .txt file, `<prefix>aliasexport csv` for a .csv file.
        """
        await fnc_sa.export_alias(ctx, args.split())



    @commands.command(name='aliasimport', aliases = ["importalias"])
    @commands.check(utl_c.check_is_import_scrobbles_enabled)
    @commands.check(utl_c.check_is_main_server)
    @commands.check(MUSIC_SETTINGS)
    async def _import_alias(self, ctx):
        """🔒 Import artist name alias/redirect list

        Attach a .txt (TAB) or .csv (semicolon) file: alias left, artist name right.
        """
        await fnc_sa.import_alias(ctx)



    @commands.command(name='aliasqueue', aliases = ["aq"])
    @commands.check(utl_c.check_is_import_scrobbles_enabled)
    @commands.check(utl_c.check_is_main_server)
    @commands.check(MUSIC_SETTINGS)
    async def _alias_queue(self, ctx, *, args: str = ""):
        """🔒 List of artists or albums in other scripts without alias

        Scrobbled artists with names in e.g. Cyrillic or Japanese, most listeners first.
        `<prefix>aliasqueue albums` lists albums that are likely also scrobbled under a name in Latin letters.
        `<prefix>aliasqueue <number> <official name>` adds the alias (without name: the suggested one).
        `<prefix>aliasqueue dismiss <numbers>` removes them from the list.
        """
        await fnc_sa.alias_queue(ctx, args)



    @commands.command(name='setimage', aliases = ["addimage"])
    @commands.check(utl_c.check_is_main_server)
    @commands.check(MUSIC_SETTINGS)
    async def _setimage(self, ctx, *, args: str = ""):
        """🔒 Set artist or album image

        `<prefix>setimage <artist>; <url>` or `<prefix>setimage <artist>; <album>; <url>`
        Warns if the image can't be drawn into charts.
        """
        await fnc_sa.set_image(ctx, args)



    @commands.command(name='removeimage', aliases = ["delimage"])
    @commands.check(utl_c.check_is_main_server)
    @commands.check(MUSIC_SETTINGS)
    async def _removeimage(self, ctx, *, args: str = ""):
        """🔒 Remove custom artist or album image

        `<prefix>removeimage <artist>` or `<prefix>removeimage <artist>; <album>`
        """
        await fnc_sa.remove_image(ctx, args)



    @commands.command(name='imageimport', aliases = ["importimages"])
    @commands.check(utl_c.check_is_main_server)
    @commands.check(MUSIC_SETTINGS)
    async def _imageimport(self, ctx):
        """🔒 Import custom images from TXT or CSV

        Attach a .txt (TAB) or .csv (semicolon) file with columns artist, album (empty for artist images), URL.
        """
        await fnc_sa.import_images(ctx)



    @commands.command(name='imageexport', aliases = ["exportimages"])
    @commands.check(MUSIC_SETTINGS)
    async def _imageexport(self, ctx, *, args: str = ""):
        """🔒 Export custom images as TXT or CSV

        TAB-delimited .txt file, `<prefix>imageexport csv` for a .csv file.
        """
        await fnc_sa.export_images(ctx, args.split())



    @commands.command(name='requestimage', aliases = ["suggestimage"])
    @commands.guild_only()
    async def _requestimage(self, ctx, *, args: str = ""):
        """Request an artist or album image

        `<prefix>requestimage <artist>; <url>` or `<prefix>requestimage <artist>; <album>; <url>`
        Mods decide whether everyone sees it, until then you see it in your own charts. Only links to known image hosts.
        """
        await fnc_sa.request_image(ctx, args)



    @commands.command(name='imagequeue', aliases = ["iq"])
    @commands.check(utl_c.check_is_main_server)
    @commands.check(MUSIC_SETTINGS)
    async def _imagequeue(self, ctx, *, args: str = ""):
        """🔒 Decide about requested images

        `<prefix>imagequeue artists` or `albums`: the queue, oldest first (with `az` sorted by artist)
        `<prefix>imagequeue <number>`: one request with its image
        `<prefix>imagequeue approve/deny/postpone <numbers>`
        `<prefix>imagequeue deny user <@user>`: remove all open requests of a user
        `<prefix>imagequeue block/unblock <@user>`: whether a user can request images
        """
        await fnc_sa.image_queue(ctx, args.split())



async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(Music_Scrobbling(bot))

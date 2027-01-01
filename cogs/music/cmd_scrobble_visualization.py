from   discord.ext                          import commands
from   cogs.music.charts.fnc_artistchart    import ArtistChartFunctions    as fnc_ac
from   cogs.music.charts.fnc_chart          import ChartFunctions          as fnc_ch
from   cogs.music.charts.fnc_genrewheel     import GenreWheelFunctions     as fnc_gw
from   cogs.music.charts.fnc_listeningclock import ListeningClockFunctions as fnc_lc
from   cogs.music.charts.fnc_noodles        import NoodleFunctions         as fnc_nd
from   cogs.music.charts.fnc_racechart      import RaceChartFunctions      as fnc_rc
from   cogs.music.charts.utl_charts         import ChartUtils              as utl_ch
from   cogs.music.stats.fnc_scrobble_stats  import StatsFunctions          as fnc_st
from   cogs.utils.utl_checks                import ComCheckUtils           as utl_c

# COG FOR SCROBBLE VISUALISATIONS (RACE CHARTS, IMAGE CHARTS, LISTENING CLOCK, GENRE NOODLES, GENRE WHEEL, PLAYS GRAPHS)
# the needed modules (pandas, bar_chart_race, Pillow) are optional, the commands are turned off without them
# (except the plays commands: without Pillow they send their numbers without graph)



class Music_Scrobbling_Visuals(commands.Cog):
    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot



    def cog_check(self, ctx) -> bool:
        # every command of this cog only runs on the active instance
        return utl_c.check_is_active(ctx)



    #########################################################################################################
    ##                                           race charts                                               ##
    #########################################################################################################



    @commands.command(name='racechart', aliases = ["rc", "barchartrace", "bcr"])
    @commands.check(utl_c.check_is_import_scrobbles_enabled)
    @commands.check(fnc_rc.check_racechart_enabled)
    async def _scrobble_racechart_video(self, ctx, *, args: str = ""):
        """Create a race chart of your scrobbles

        e.g. `<prefix>bcr time: year, bars: 10, steps: 60` or `<prefix>bcr quarter, scope: server`
        """
        await fnc_rc.race_chart(ctx, args)



    @commands.command(name='racechartexport', aliases = ["rce", "rcexport", "bcre"])
    @commands.check(utl_c.check_is_import_scrobbles_enabled)
    @commands.check(fnc_rc.check_pandas_enabled)
    async def _scrobble_racechart_export(self, ctx, *, args: str = ""):
        """Export the race chart data of your scrobbles as .csv

        Same arguments as `<prefix>racechart`, e.g. `<prefix>rce time: year, scope: server`
        """
        await fnc_rc.race_chart_export(ctx, args)



    #########################################################################################################
    ##                                          image charts                                               ##
    #########################################################################################################



    @commands.command(name='chart', aliases = ["c", "albumchart"])
    @commands.check(utl_ch.check_image_charts_enabled)
    async def _topalbumchart(self, ctx, *, args: str = ""):
        """Album cover chart of your recent music

        `<prefix>chart month 5x5` (default `week` and `3x3`), mention a user or add `server` for other charts.
        `<prefix>chart 2025` for albums played in 2025, `<prefix>chart r2025` for albums released in 2025 (or `r2015-2017`, `r90s`).
        Add `new` to highlight the albums you first played in that time, `newonly` to leave out all others.
        Layouts: `captions` (default), `sidebar`, `pyramid`, `list`, e.g. `<prefix>chart month pyramid`. `export` gives a .csv file with the names instead.
        """
        await fnc_ch.chart(ctx, args, "albums")



    @commands.command(name='top', aliases = ["topartistchart", "topchart", "artistchart"])
    @commands.check(utl_ch.check_image_charts_enabled)
    async def _topartistchart(self, ctx, *, args: str = ""):
        """Artist image chart of your recent music

        Same arguments as `<prefix>chart` (except the release year), e.g. `<prefix>top month 4x4`
        """
        await fnc_ch.chart(ctx, args, "artists")



    #########################################################################################################
    ##                                       artist album charts                                           ##
    #########################################################################################################



    @commands.command(name='serverartistchart', aliases = ["sac"])
    @commands.guild_only()
    @commands.check(utl_c.check_is_import_scrobbles_enabled)
    @commands.check(utl_ch.check_image_charts_enabled)
    async def _serverartistchart(self, ctx, *, args: str = ""):
        """Chart of an artist's top albums on this server

        `<prefix>sac <artist>` (without: your current artist), with the artist's top 5 listeners.
        """
        await fnc_ac.artist_chart(ctx, args, "server")



    @commands.command(name='userartistchart', aliases = ["uac", "myac", "myartistchart", "mac", "artistalbumchart", "aac"])
    @commands.check(utl_c.check_is_import_scrobbles_enabled)
    @commands.check(utl_ch.check_image_charts_enabled)
    async def _userartistchart(self, ctx, *, args: str = ""):
        """Chart of an artist's top albums of you (or other users)

        `<prefix>uac <artist>` (without: your current artist), mention users for their combined chart.
        """
        await fnc_ac.artist_chart(ctx, args, "user")



    #########################################################################################################
    ##                                         listening clock                                             ##
    #########################################################################################################



    @commands.command(name='listeningclock', aliases = ["lc", "clock", "scrobbleclock"])
    @commands.check(utl_c.check_is_import_scrobbles_enabled)
    @commands.check(utl_ch.check_image_charts_enabled)
    async def _listeningclock(self, ctx, *, args: str = ""):
        """Scrobbles per hour of the day as a clock

        `<prefix>lc month` (default: past 4 weeks), `split` for weekdays/weekend, `minutes` for listening time.
        Hours in the time zone of your `<prefix>weather set` location, or e.g. `--tz CET`.
        """
        await fnc_lc.listening_clock(ctx, args)



    #########################################################################################################
    ##                                          genre noodles                                              ##
    #########################################################################################################



    @commands.command(name='noodles', aliases = ["noodle", "genrenoodles", "noods"])
    @commands.check(utl_c.check_is_import_scrobbles_enabled)
    @commands.check(utl_ch.check_image_charts_enabled)
    async def _noodles(self, ctx, *, args: str = ""):
        """Your top genres per week as lines

        Top genres of the past 8 weeks, e.g. `<prefix>noodles weeks: 12, top: 10`, mention a user for theirs.
        """
        await fnc_nd.noodles(ctx, args)



    @commands.command(name='servernoodles', aliases = ["snoodles", "servernoodle", "servergenrenoodles", "snoodle", "servernoods"])
    @commands.guild_only()
    @commands.check(utl_c.check_is_import_scrobbles_enabled)
    @commands.check(utl_ch.check_image_charts_enabled)
    async def _servernoodles(self, ctx, *, args: str = ""):
        """The server's top genres per week as lines

        Like `<prefix>noodles` for all active members, e.g. `<prefix>servernoodles weeks: 12`
        """
        await fnc_nd.server_noodles(ctx, args)



    #########################################################################################################
    ##                                           genre wheel                                               ##
    #########################################################################################################



    @commands.command(name='genrewheel', aliases = ["wheel", "genrepie", "genrespie", "gwheel"])
    @commands.check(utl_c.check_is_import_scrobbles_enabled)
    @commands.check(utl_ch.check_image_charts_enabled)
    async def _genrewheel(self, ctx, *, args: str = ""):
        """Your genres of a timeframe as a wheel

        `<prefix>wheel month` (default `week`), `parents` groups into parent genres, mention a user for theirs.
        """
        await fnc_gw.genre_wheel(ctx, args)



    @commands.command(name='servergenrewheel', aliases = ["swheel", "sgenrewheel", "servergenrepie", "sgwheel"])
    @commands.guild_only()
    @commands.check(utl_c.check_is_import_scrobbles_enabled)
    @commands.check(utl_ch.check_image_charts_enabled)
    async def _servergenrewheel(self, ctx, *, args: str = ""):
        """The server's genres of a timeframe as a wheel

        Like `<prefix>genrewheel` for all active members, e.g. `<prefix>swheel year`
        """
        await fnc_gw.server_genre_wheel(ctx, args)



    #########################################################################################################
    ##                           plays with graphs (artist, album, track, genre)                           ##
    #########################################################################################################



    @commands.command(name='ap', aliases = ["artistplays"])
    @commands.check(utl_c.check_is_import_scrobbles_enabled)
    async def _artistplays(self, ctx, *, args: str = ""):
        """Your plays of an artist

        `<prefix>ap <artist>` with a graph over time, add e.g. `year` or `2023` for only that time.
        """
        await fnc_st.user_plays(ctx, args.split(), "artist")



    @commands.command(name='abp', aliases = ["albumplays", 'alp', 'aap'])
    @commands.check(utl_c.check_is_import_scrobbles_enabled)
    async def _albumplays(self, ctx, *, args: str = ""):
        """Your plays of an album

        `<prefix>abp <artist> - <album>` or just `<album>` with a graph over time, add e.g. `year` or `2023`.
        """
        await fnc_st.user_plays(ctx, args.split(), "album")



    @commands.command(name='atp', aliases = ["trackplays", "tp"])
    @commands.check(utl_c.check_is_import_scrobbles_enabled)
    async def _trackplays(self, ctx, *, args: str = ""):
        """Your plays of a track

        `<prefix>atp <artist> - <track>` or just `<track>` with a graph over time, add e.g. `year` or `2023`.
        """
        await fnc_st.user_plays(ctx, args.split(), "track")



    @commands.command(name='sap', aliases = ["serverartistplays"])
    @commands.guild_only()
    @commands.check(utl_c.check_is_import_scrobbles_enabled)
    async def _serverartistplays(self, ctx, *, args: str = ""):
        """Plays of an artist on this server

        `<prefix>sap <artist>` with top listeners and a graph over time, add e.g. `year` or `2023`.
        `<prefix>sapa` splits the graph by album.
        """
        await fnc_st.server_plays(ctx, args.split(), "artist")



    @commands.command(name='sapa', aliases = ["sapr", "serverartistplaysbyalbums", "serverartistplaysalbums", "serverartistplaysreleases", "serverartistplaysbyalbum"])
    @commands.guild_only()
    @commands.check(utl_c.check_is_import_scrobbles_enabled)
    async def _serverartistplaysalbums(self, ctx, *, args: str = ""):
        """Plays of an artist on this server by album

        `<prefix>sapa <artist>`: like `<prefix>sap`, but the graph is split by album instead of by listener.
        """
        await fnc_st.server_plays(ctx, args.split(), "artist", True)



    @commands.command(name='sabp', aliases = ["serveralbumplays"])
    @commands.guild_only()
    @commands.check(utl_c.check_is_import_scrobbles_enabled)
    async def _serveralbumplays(self, ctx, *, args: str = ""):
        """Plays of an album on this server

        `<prefix>sabp <artist> - <album>` or just `<album>` with top listeners and a graph, add e.g. `year`.
        """
        await fnc_st.server_plays(ctx, args.split(), "album")



    @commands.command(name='satp', aliases = ["servertrackplays"])
    @commands.guild_only()
    @commands.check(utl_c.check_is_import_scrobbles_enabled)
    async def _servertrackplays(self, ctx, *, args: str = ""):
        """Plays of a track on this server

        `<prefix>satp <artist> - <track>` or just `<track>` with top listeners and a graph, add e.g. `year`.
        """
        await fnc_st.server_plays(ctx, args.split(), "track")



    @commands.command(name='gp', aliases = ["genreplays"])
    @commands.check(utl_c.check_is_import_scrobbles_enabled)
    async def _genreplays(self, ctx, *, args: str = ""):
        """Your plays of a genre

        `<prefix>gp metal` (also counts e.g. death metal artists) with a graph over time, add e.g. `year`.
        """
        await fnc_st.user_plays(ctx, args.split(), "genre")



    @commands.command(name='sgp', aliases = ["servergenreplays"])
    @commands.guild_only()
    @commands.check(utl_c.check_is_import_scrobbles_enabled)
    async def _servergenreplays(self, ctx, *, args: str = ""):
        """Plays of a genre on this server

        `<prefix>sgp metal` with top listeners and a graph over time, add e.g. `year`.
        """
        await fnc_st.server_plays(ctx, args.split(), "genre")



async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(Music_Scrobbling_Visuals(bot))

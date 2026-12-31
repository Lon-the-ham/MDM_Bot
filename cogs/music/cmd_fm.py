from   discord.ext                          import commands
from   cogs.music.nowplaying.fnc_fake_np    import FakeNpFunctions     as fnc_fnp
from   cogs.music.nowplaying.fnc_fm         import FmFunctions         as fnc_fm
from   cogs.music.nowplaying.fnc_nowplaying import NowPlayingFunctions as fnc_np
from   cogs.music.nowplaying.fnc_ratings    import RatingFunctions     as fnc_ra
from   cogs.music.nowplaying.fnc_tags       import TagFunctions        as fnc_tag
from   cogs.utils.utl_checks                import ComCheckUtils       as utl_c

# COG FOR NOW PLAYING AND LAST.FM ACCOUNT SETTINGS
# commands without x use the standard tags, commands with x the user's custom tag settings (see <prefix>tagsettings)
# tag bans apply to the whole bot, so they're managed on the main server

MUSIC_SETTINGS = utl_c.check_mod_permission("music_settings")



class Music_NowPlaying(commands.Cog):
    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot



    def cog_check(self, ctx) -> bool:
        # every command of this cog only runs on the active instance
        return utl_c.check_is_active(ctx)



    #########################################################################################################
    ##                                          now playing                                                ##
    #########################################################################################################



    @commands.command(name='nowplaying', aliases = ['np'])
    async def _nowplaying(self, ctx, *, args: str = ""):
        """NowPlaying

        Shows your current track from Spotify, MusicBee, Apple Music or last.fm (mention a user for theirs).
        `<prefix>npx` uses your own tags (see `<prefix>tagsettings`), `<prefix>n` shows no tags.
        """
        await fnc_np.now_playing(ctx, args.split(), "any", True, False)



    @commands.command(name='npx', aliases = ['nowplayingx'])
    async def _nowplaying_extra(self, ctx, *, args: str = ""):
        """㊙️ NowPlaying with customisable tags

        Like `<prefix>np`, but with the tags of your `<prefix>tagsettings`.
        `<prefix>npx get: spotify mb` also requests tags that are set to *callable*.
        """
        await fnc_np.now_playing(ctx, args.split(), "any", True, True)



    @commands.command(name='n', aliases = ['np0', 'nowplaying0'])
    async def _nowplaying_zero(self, ctx, *, args: str = ""):
        """㊙️ NowPlaying without any tags

        Use `<prefix>npx` to also display customisable tags, or use `<prefix>np` to only display standard tags.
        """
        await fnc_np.now_playing(ctx, args.split(), "any", False, False)



    @commands.command(name='spotify', aliases = ['spoofy', 'sp'])
    async def _spotify(self, ctx, *, args: str = ""):
        """NowPlaying for Spotify

        Use `<prefix>spx` to get your customisable tags and info to the track you're playing.
        """
        await fnc_np.now_playing(ctx, args.split(), "spotify", True, False)



    @commands.command(name='spx', aliases = ['spoofyx', 'spotifyx'])
    async def _spotify_extra(self, ctx, *, args: str = ""):
        """㊙️ NowPlaying for Spotify with customisable tags"""
        await fnc_np.now_playing(ctx, args.split(), "spotify", True, True)



    @commands.command(name='musicbee', aliases = ['bee', 'mb'])
    async def _musicbee(self, ctx, *, args: str = ""):
        """NowPlaying for MusicBee

        Use `<prefix>mbx` to get your customisable tags and info to the track you're playing.
        """
        await fnc_np.now_playing(ctx, args.split(), "musicbee", True, False)



    @commands.command(name='mx', aliases = ['musicbeex', 'beex', 'mbx', 'bx'])
    async def _musicbee_extra(self, ctx, *, args: str = ""):
        """㊙️ NowPlaying for MusicBee with customisable tags"""
        await fnc_np.now_playing(ctx, args.split(), "musicbee", True, True)



    @commands.command(name='applemusic', aliases = ['apple', 'am', 'itunes'])
    async def _applemusic(self, ctx, *, args: str = ""):
        """NowPlaying for Apple Music

        Cover and song link come from the iTunes search, if it finds the song.
        Use `<prefix>apx` to get your customisable tags and info to the track you're playing.
        """
        await fnc_np.now_playing(ctx, args.split(), "applemusic", True, False)



    @commands.command(name='apx', aliases = ['applemusicx', 'applex', 'amx', 'itunesx'])
    async def _applemusic_extra(self, ctx, *, args: str = ""):
        """㊙️ NowPlaying for Apple Music with customisable tags"""
        await fnc_np.now_playing(ctx, args.split(), "applemusic", True, True)



    @commands.command(name='fm', aliases = ['lastfm', 'lfm'])
    async def _lastfm(self, ctx, *, args: str = ""):
        """NowPlaying for last.fm

        Use `<prefix>fmx` to get your customisable tags and info to the track you're playing.
        """
        await fnc_np.now_playing(ctx, args.split(), "lastfm", True, False)



    @commands.command(name='fmx', aliases = ['lfmx', 'lastfmx'])
    async def _lastfm_extra(self, ctx, *, args: str = ""):
        """㊙️ NowPlaying for last.fm with customisable tags"""
        await fnc_np.now_playing(ctx, args.split(), "lastfm", True, True)



    @commands.command(name='fakenowplaying', aliases = ['fnp', 'fakenp', 'fakeplaying', 'fake', 'fp'])
    async def _fakenowplaying(self, ctx, *, args: str = ""):
        """Now playing of any track

        `<prefix>fnp <artist> - <track>` (`<prefix>fnpx` with your own tags, `<prefix>fnp0` without tags)
        """
        await fnc_fnp.fake_now_playing(ctx, args, True, False)



    @commands.command(name='fnpx', aliases = ['fakenowplayingx', 'fakenpx', 'fakeplayingx', 'fakex', 'fpx'])
    async def _fakenowplaying_extra(self, ctx, *, args: str = ""):
        """㊙️ Now playing of any track with customisable tags"""
        await fnc_fnp.fake_now_playing(ctx, args, True, True)



    @commands.command(name='fnp0', aliases = ['fakenowplaying0', 'fakenp0', 'fakeplaying0', 'fake0', 'fp0'])
    async def _fakenowplaying_zero(self, ctx, *, args: str = ""):
        """㊙️ Now playing of any track without tags"""
        await fnc_fnp.fake_now_playing(ctx, args, False, False)



    @commands.command(name='serverplaying', aliases = ['playing'])
    @commands.guild_only()
    async def _serverplaying(self, ctx, *, args: str = ""):
        """Show what people on this server are listening to

        From the Spotify, MusicBee and Apple Music statuses.
        `<prefix>playing +fm` also shows last.fm listeners without a music status.
        """
        await fnc_fm.server_playing(ctx, args.split())



    @commands.command(name='activities', aliases = ['activity'])
    @commands.guild_only()
    async def _activities(self, ctx, *, args: str = ""):
        """㊙️ Show activities

        Shows the raw activity data discord sends of you (or a mentioned member). Helpful when a music player isn't recognised.
        """
        await fnc_fm.activities(ctx, args.split())



    #########################################################################################################
    ##                                       account and settings                                          ##
    #########################################################################################################



    @commands.command(name='setfm', aliases = ['fmset', 'setlfm', "setlastfm", "lfmset", "lastfmset", "fmname", "lfmname", "lastfmname", "fmacc", "lfmacc"])
    async def _setfm(self, ctx, *, args: str = ""):
        """Set your last.fm account name

        `<prefix>setfm <last.fm name>`
        """
        await fnc_fm.set_fm(ctx, args.split())



    @commands.command(name='setreacts', aliases = ['setreact', 'reacts', 'npreact', 'npreacts', 'fmreact', 'fmreacts', 'npemoji', 'npemojis', 'fmemoji', 'fmemojis'])
    async def _setreacts(self, ctx, *, args: str = ""):
        """Set np reacts

        `<prefix>setreacts <emoji> <emoji>` (up to 5), `<prefix>reacts clear` removes them.
        """
        await fnc_fm.set_reacts(ctx, args)



    @commands.command(name='tagsettings', aliases = ['settags', 'tags', "tagset", "tag"])
    async def _tagsettings(self, ctx, *, args: str = ""):
        """Configure your np tags

        Without arguments shows your settings, `<prefix>tags <setting> <value>` changes one, `<prefix>tags reset` resets all.
        Used by the now playing commands with x (`<prefix>npx`, `<prefix>fmx`, ...).
        """
        await fnc_tag.tag_settings(ctx, args.split())



    @commands.command(name='rymimport', aliases = ['importrym', 'rymratings', 'rymupload'])
    async def _rymimport(self, ctx, *, args: str = ""):
        """Import your RateYourMusic ratings

        Attach the `.csv` or `.txt` file of your RateYourMusic export: `<prefix>np`/`<prefix>npx` then shows your rating of the album as stars.
        A new import replaces the old one, `<prefix>rymimport remove` removes your ratings.
        """
        await fnc_ra.import_ratings(ctx, args)



    @commands.command(name='removefm', aliases = ["delfm"])
    @commands.check(utl_c.check_is_main_server)
    @commands.check(MUSIC_SETTINGS)
    async def _removefm(self, ctx, *, args: str = ""):
        """🔒 Removes someone's last.fm account and scrobbles

        `<prefix>removefm <@mention, user ID or last.fm name>`
        """
        await fnc_fm.remove_fm(ctx, args)



    @commands.command(name='orphanedscrobbles', aliases = ["orphanedfm", "orphans"])
    @commands.check(utl_c.check_is_main_server)
    @commands.check(MUSIC_SETTINGS)
    async def _orphanedscrobbles(self, ctx):
        """🔒 Lists scrobbles that belong to no account

        E.g. of a previous account after `<prefix>setfm`, remove them with `<prefix>removefm <last.fm name>`.
        """
        await fnc_fm.list_orphaned_scrobbles(ctx)



    #########################################################################################################
    ##                                            tag bans                                                 ##
    #########################################################################################################



    @commands.command(name='tagban', aliases = ['bantag', 'bantags', 'blocktag', 'blocktags'])
    @commands.check(utl_c.check_is_main_server)
    @commands.check(MUSIC_SETTINGS)
    async def _tagban(self, ctx, *, args: str = ""):
        """🔒 Blocks tags from now playing and the genre stats

        `<prefix>tagban <tag>; <tag>`, `<prefix>tagban p <phrase>` blocks every tag containing the phrase.
        """
        await fnc_tag.tag_ban(ctx, args.split())



    @commands.command(name='tagunban', aliases = ['unbantag', 'unbantags', 'unblocktag', 'unblocktags'])
    @commands.check(utl_c.check_is_main_server)
    @commands.check(MUSIC_SETTINGS)
    async def _tagunban(self, ctx, *, args: str = ""):
        """🔒 Unblocks tags (and phrases)

        `<prefix>tagunban <tag>; <tag>`
        """
        await fnc_tag.tag_unban(ctx, args)



    @commands.command(name='tagbanregex', aliases = ['bantagregex', 'bantagsregex', 'blocktagregex', 'blocktagsregex', 'banregex', 'blockregex'])
    @commands.check(utl_c.check_is_main_server)
    @commands.check(MUSIC_SETTINGS)
    async def _tagbanregex(self, ctx, *, args: str = ""):
        """🔒 Blocks tags via regular expression

        `<prefix>tagbanregex <regular expression>`
        """
        await fnc_tag.tag_ban_regex(ctx, args, True)



    @commands.command(name='tagunbanregex', aliases = ['unbantagregex', 'unbantagsregex', 'unblocktagregex', 'unblocktagsregex', 'unbanregex', 'unblockregex'])
    @commands.check(utl_c.check_is_main_server)
    @commands.check(MUSIC_SETTINGS)
    async def _tagunbanregex(self, ctx, *, args: str = ""):
        """🔒 Removes a regular expression tag block"""
        await fnc_tag.tag_ban_regex(ctx, args, False)



    @commands.command(name='testtag', aliases = ['tagtest', 'testtags'])
    @commands.check(MUSIC_SETTINGS)
    async def _testtag(self, ctx, *, args: str = ""):
        """🔒 Test whether tags would be blocked

        `<prefix>testtag <tag>; <tag>`
        """
        await fnc_tag.test_tags(ctx, args)



    @commands.group(name='tagbanimport', invoke_without_command=True, case_insensitive=True)
    @commands.check(utl_c.check_is_main_server)
    @commands.check(MUSIC_SETTINGS)
    async def _tagbanimport(self, ctx):
        """🔒 Import .txt file with tags to ban

        Attach a file with one tag per line.
        """
        await fnc_tag.tag_ban_import(ctx, "exact")



    @_tagbanimport.command(name="p", aliases = ["phrase", "phrases"])
    @commands.check(utl_c.check_is_main_server)
    @commands.check(MUSIC_SETTINGS)
    async def _tagbanimport_phrase(self, ctx):
        """🔒 Import .txt file with phrases to ban"""
        await fnc_tag.tag_ban_import(ctx, "included")



    @_tagbanimport.command(name="regex")
    @commands.check(utl_c.check_is_main_server)
    @commands.check(MUSIC_SETTINGS)
    async def _tagbanimport_regex(self, ctx):
        """🔒 Import .txt file with regular expressions to ban"""
        await fnc_tag.tag_ban_import(ctx, "regex")



    @commands.command(name='tagbanexport', aliases = ["exporttagbans"])
    @commands.check(MUSIC_SETTINGS)
    async def _tagbanexport(self, ctx):
        """🔒 Export .txt files with banned tags, phrases and regular expressions"""
        await fnc_tag.tag_ban_export(ctx)



    @commands.command(name='genrealias', aliases = ['genrealiases', 'aliasgenre'])
    @commands.check(utl_c.check_is_main_server)
    @commands.check(MUSIC_SETTINGS)
    async def _genrealias(self, ctx, *, args: str = ""):
        """🔒 Merge genre spellings for genre stats

        `<prefix>genrealias add trve kvlt > black metal`, `<prefix>genrealias remove <spelling>`, `<prefix>genrealias list`
        """
        await fnc_tag.genre_alias(ctx, args)



async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(Music_NowPlaying(bot))

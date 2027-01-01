from   discord.ext                  import commands
from   cogs.music.charts.utl_charts import ChartUtils         as utl_ch
from   cogs.utils.utl_checks        import ComCheckUtils      as utl_c
from   cogs.utils.utl_general       import GeneralUtils       as utl_g
from   cogs.userown.fnc_memo        import MemoFunctions      as fnc_m
from   cogs.userown.fnc_memochart   import MemoChartFunctions as fnc_mc

# COG FOR THE MEMO/BACKLOG
# memos are saved per user (not per server), so they work on all servers and in DMs
# every command exists as standalone command and as subcommand of bl, e.g. -add and -bl add



def check_memo_enabled(ctx) -> bool:
    if ctx.guild is None:
        if not utl_c.has_shared_server(ctx):
            raise commands.CheckFailure("ignore")
        return True
    if not utl_g.functionality_enabled(ctx.guild.id, "backlog functionality"):
        raise commands.CheckFailure("The memo/backlog functionality is turned off on this server.")
    return True



class Memo(commands.Cog):
    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot



    def cog_check(self, ctx) -> bool:
        # every command of this cog only runs on the active instance and where the memo functionality is enabled
        return utl_c.check_is_active(ctx) and check_memo_enabled(ctx)



    #########################################################################################################
    ##                                            showing                                                  ##
    #########################################################################################################



    @commands.group(name="bl", aliases = ["backlog", "memo"], invoke_without_command=True, case_insensitive=True)
    async def _backlog(self, ctx, *, args: str = ""):
        """Show backlog

        `<prefix>bl @user` shows another user's backlog, `<prefix>bl --date` shows it by date added.
        `<prefix>add <item>` adds an item, `<prefix>del <index>` removes one, `<prefix>blc <category>` shows a category.
        """
        await fnc_m.show(ctx, args.split())



    @commands.group(name='blc', aliases = ["backlogcat", "backlogcats", "backlogcategory", "blcat", "blcats"], invoke_without_command=True, case_insensitive=True)
    async def _blc(self, ctx, *, args: str = ""):
        """Backlog, but only for given categories

        `<prefix>blc <category>` (several separated by spaces or commas), `<prefix>blc @user <category>` for another user.
        """
        await fnc_m.show(ctx, args.split(), include=True)



    @_backlog.group(name='c', aliases = ["category", "cat", "cats"], invoke_without_command=True, case_insensitive=True)
    async def _bl_c(self, ctx, *, args: str = ""):
        """Backlog, but only for given categories"""
        await fnc_m.show(ctx, args.split(), include=True)



    @commands.group(name='blx', aliases = ["backlogwithout"], invoke_without_command=True, case_insensitive=True)
    async def _blx(self, ctx, *, args: str = ""):
        """Backlog without given categories

        `<prefix>blx <category>`: all items except those of the given categories.
        """
        await fnc_m.show(ctx, args.split(), include=False)



    @_backlog.group(name='x', aliases = ["without"], invoke_without_command=True, case_insensitive=True)
    async def _bl_x(self, ctx, *, args: str = ""):
        """Backlog without given categories"""
        await fnc_m.show(ctx, args.split(), include=False)



    @commands.command(name='blf', aliases = ["backlogfull", "memofull", "blfull"])
    async def _blf(self, ctx, *, args: str = ""):
        """㊙️ Shows entire backlog without pages"""
        await fnc_m.show_full(ctx, args.split())



    @_backlog.command(name='f', aliases = ["full"])
    async def _bl_f(self, ctx, *, args: str = ""):
        """㊙️ Shows entire backlog without pages"""
        await fnc_m.show_full(ctx, args.split())



    @commands.command(name='index', aliases = ["i", "bli", "blindex", "indices", "indexes", "blindices", "blindexes"])
    async def _index(self, ctx, *, args: str = ""):
        """Show item of index i

        `<prefix>index 5` (or `5 to 9`, `last 3`) shows the full item with its category and date added.
        """
        await fnc_m.show_index(ctx, args.split())



    @_backlog.command(name='index', aliases = ["i", "indices", "indexes"])
    async def _bl_index(self, ctx, *, args: str = ""):
        """Show item of index i"""
        await fnc_m.show_index(ctx, args.split())



    @commands.command(name='showcats', aliases = ["sc", "showc", "showcat", "catlist", "catslist", 'blshowcats', 'blsc'])
    async def _showcats(self, ctx, *, args: str = ""):
        """Show categories

        `<prefix>showcats @user` shows another user's categories.
        """
        await fnc_m.show_category_list(ctx, args.split())



    @_backlog.command(name='showcats', aliases = ["sc", "showc", "showcat", "catlist", "catslist"])
    async def _bl_showcats(self, ctx, *, args: str = ""):
        """Show categories"""
        await fnc_m.show_category_list(ctx, args.split())



    @commands.command(name='search', aliases = ["blsearch", "match", "blmatch"])
    async def _search(self, ctx, *, args: str = ""):
        """Search backlog

        Use `<prefix>search <search terms>` to find all backlog entries matching all of these terms.
        """
        await fnc_m.search(ctx, args.split())



    @_backlog.command(name='search', aliases = ["match"])
    async def _bl_search(self, ctx, *, args: str = ""):
        """Search backlog"""
        await fnc_m.search(ctx, args.split())



    @commands.command(name='blchart', aliases = ["backlogchart"])
    @commands.check(utl_ch.check_image_charts_enabled)
    async def _blchart(self, ctx, *, args: str = ""):
        """Album cover chart of a backlog category

        `<prefix>blchart <category>` for items like `artist - album (optional info)`, `<prefix>blchart @user <category> 4x5` for another user and size.
        Layouts: `captions` (default), `sidebar`, `pyramid`, `list`, e.g. `<prefix>blchart <category> pyramid`. `export` gives a .csv file with the names instead.
        """
        await fnc_mc.chart(ctx, args.split())



    @_backlog.command(name='chart')
    @commands.check(utl_ch.check_image_charts_enabled)
    async def _bl_chart(self, ctx, *, args: str = ""):
        """Album cover chart of a backlog category"""
        await fnc_mc.chart(ctx, args.split())



    #########################################################################################################
    ##                                            rolling                                                  ##
    #########################################################################################################



    @commands.command(name='blr', aliases = ["blroll", "blrandom", "blrand"])
    async def _blr(self, ctx, *, args: str = ""):
        """Gives random entry from backlog

        `<prefix>blr <category>` rolls from given categories, `<prefix>blr except <category>` from all others.
        """
        await fnc_m.roll(ctx, args.split())



    @_backlog.command(name='roll', aliases = ["r", "random", "rand"])
    async def _bl_roll(self, ctx, *, args: str = ""):
        """Gives random entry from backlog"""
        await fnc_m.roll(ctx, args.split())



    @_blc.command(name='roll', aliases = ["r", "random", "rand"])
    async def _blc_roll(self, ctx, *, args: str = ""):
        """Gives random entry from backlog of given categories"""
        await fnc_m.roll(ctx, args.split(), "blc")



    @_blx.command(name='roll', aliases = ["r", "random", "rand"])
    async def _blx_roll(self, ctx, *, args: str = ""):
        """Gives random entry from backlog except given categories"""
        await fnc_m.roll(ctx, args.split(), "blx")



    @_bl_c.command(name='roll', aliases = ["r", "random", "rand"])
    async def _bl_c_roll(self, ctx, *, args: str = ""):
        """Gives random entry from backlog of given categories"""
        await fnc_m.roll(ctx, args.split(), "blc")



    @_bl_x.command(name='roll', aliases = ["r", "random", "rand"])
    async def _bl_x_roll(self, ctx, *, args: str = ""):
        """Gives random entry from backlog except given categories"""
        await fnc_m.roll(ctx, args.split(), "blx")



    #########################################################################################################
    ##                                            editing                                                  ##
    #########################################################################################################



    @commands.command(name='add', aliases = ["bladd"])
    async def _add(self, ctx, *, args: str = ""):
        """Add item to backlog

        `<prefix>add <item>; <item>` adds items, `<prefix>add [<category>] <item>` with a category.
        """
        await fnc_m.add(ctx, args)



    @_backlog.command(name="add")
    async def _bl_add(self, ctx, *, args: str = ""):
        """Add item to backlog"""
        await fnc_m.add(ctx, args)



    @commands.command(name='del', aliases = ['delete', 'bldel', 'bldelete', 'remove', 'rem', 'blrem', 'blremove'])
    async def _del(self, ctx, *, args: str = ""):
        """Delete from backlog

        `<prefix>del 5`, `<prefix>del 1 4 17`, `<prefix>del 5 to 9` or `<prefix>del last 3`
        """
        await fnc_m.delete(ctx, args.split())



    @_backlog.command(name='del', aliases = ['delete', 'rem', 'remove'])
    async def _bl_del(self, ctx, *, args: str = ""):
        """Delete from backlog"""
        await fnc_m.delete(ctx, args.split())



    @commands.command(name='edit', aliases = ['ed', 'bled', 'bledit'])
    async def _edit(self, ctx, *, args: str = ""):
        """Edit item in backlog

        `<prefix>edit <index> <new text>` (the category stays, see `<prefix>catedit`)
        """
        await fnc_m.edit(ctx, args.split())



    @_backlog.command(name='edit', aliases = ['ed'])
    async def _bl_edit(self, ctx, *, args: str = ""):
        """Edit item in backlog"""
        await fnc_m.edit(ctx, args.split())



    @commands.command(name='clearall', aliases = ['deleteall'])
    async def _clearall(self, ctx):
        """Clear entire backlog"""
        await fnc_m.clear_all(ctx)



    @_backlog.command(name='clearall', aliases = ['deleteall'])
    async def _bl_clearall(self, ctx):
        """Clear entire backlog"""
        await fnc_m.clear_all(ctx)



    @commands.command(name='suggest', aliases = ['sug', 'blrec', 'blsug', 'blsuggest']) # (not 'rec'/'recommend': those are kept for the RYM album recommendations, other/plans/rym_plan.md)
    async def _suggest(self, ctx, *, args: str = ""):
        """Recommend a backlog item

        `<prefix>suggest <item> | <extra info>`: reacting with 📝 adds the item (without extra info) to your backlog.
        """
        await fnc_m.suggest(ctx, args)



    @_backlog.command(name='suggest', aliases = ['sug', 'rec', 'recommend'])
    async def _bl_suggest(self, ctx, *, args: str = ""):
        """Recommend a backlog item"""
        await fnc_m.suggest(ctx, args)



    #########################################################################################################
    ##                                          reordering                                                 ##
    #########################################################################################################



    @commands.command(name='swap', aliases = ['sw', 'blsw', 'blswap', 'rotate', 'blrotate'])
    async def _swap(self, ctx, *, args: str = ""):
        """Swap backlog entries

        `<prefix>swap 3 7` swaps 2 entries, with more indices they rotate in the given order.
        """
        await fnc_m.swap(ctx, args.split())



    @_backlog.command(name='swap', aliases = ['sw', 'rotate'])
    async def _bl_swap(self, ctx, *, args: str = ""):
        """Swap backlog entries"""
        await fnc_m.swap(ctx, args.split())



    @commands.command(name='shift', aliases = ['sh', 'blshift', 'blsh'])
    async def _shift(self, ctx, *, args: str = ""):
        """Shift backlog entries

        `<prefix>shift 8 to 2` moves entry 8 in front of entry 2, also `to top`/`to bottom`.
        Several at once: `<prefix>shift 4 6 9 to 2` or `<prefix>shift last 3 to top`
        """
        await fnc_m.shift(ctx, args.split())



    @_backlog.command(name='shift', aliases = ['sh'])
    async def _bl_shift(self, ctx, *, args: str = ""):
        """Shift backlog entries"""
        await fnc_m.shift(ctx, args.split())



    @commands.command(name='blsort', aliases = ['backlogsort', 'memosort', 'sortbl', 'sortbacklog'])
    async def _blsort(self, ctx):
        """Sort backlog by date

        Oldest first, replaces your own order (`<prefix>bl --date` only shows it by date).
        """
        await fnc_m.sort_by_date(ctx)



    @_backlog.command(name='sort', aliases = ['sortbydate'])
    async def _bl_sort(self, ctx):
        """Sort backlog by date"""
        await fnc_m.sort_by_date(ctx)



    @commands.command(name='insert', aliases = ['ins', 'in', 'blin', 'blins', 'blinsert'])
    async def _insert(self, ctx, *, args: str = ""):
        """Insert at index

        `<prefix>ins 2 <item>; <item>` (also `top` or `bottom` instead of the index)
        """
        await fnc_m.insert(ctx, args.split())



    @_backlog.command(name='ins', aliases = ['insert', 'in'])
    async def _bl_insert(self, ctx, *, args: str = ""):
        """Insert at index"""
        await fnc_m.insert(ctx, args.split())



    #########################################################################################################
    ##                                          categories                                                 ##
    #########################################################################################################



    @commands.command(name='catedit', aliases = ["categoryedit", "editcat", "editcategory", 'blcatedit', 'bleditcat'])
    async def _catedit(self, ctx, *, args: str = ""):
        """Edit categories of items

        `<prefix>catedit 3 7 <category>`, `<prefix>catedit 5 to 9 <category>` or `<prefix>catedit last 2 <category>`
        Without category the items go back to the default category.
        """
        await fnc_m.category_edit(ctx, args.split())



    @_backlog.command(name='catedit', aliases = ["categoryedit", "editcat", "editcategory"])
    async def _bl_catedit(self, ctx, *, args: str = ""):
        """Edit categories of items"""
        await fnc_m.category_edit(ctx, args.split())



    @commands.command(name='catrename', aliases = ["categoryrename", "catre", "renamecat", "renamecategory", 'blcatrename', 'blrenamecat'])
    async def _catrename(self, ctx, *, args: str = ""):
        """Rename category

        `<prefix>catrename <old name> <new name>`
        """
        await fnc_m.category_rename(ctx, args.split())



    @_backlog.command(name='catrename', aliases = ["categoryrename", "catre", "renamecat", "renamecategory"])
    async def _bl_catrename(self, ctx, *, args: str = ""):
        """Rename category"""
        await fnc_m.category_rename(ctx, args.split())



    @commands.command(name='clearcat', aliases = ["deletecat", "removecat", "clearcategory", "deletecategory", "removecategory", "delcat", "bldelcat", "blclearcat", "bldeletecat", "blremovecat"])
    async def _clearcat(self, ctx, *, args: str = ""):
        """Clear your backlog of all entries of given categories

        `<prefix>clearcat <category>`
        """
        await fnc_m.clear_categories(ctx, args.split())



    @_backlog.command(name='clearcat', aliases = ["deletecat", "removecat", "clearcategory", "deletecategory", "removecategory", "delcat", "clear"])
    async def _bl_clearcat(self, ctx, *, args: str = ""):
        """Clear your backlog of all entries of given categories"""
        await fnc_m.clear_categories(ctx, args.split())



    #########################################################################################################
    ##                                        import/export                                                ##
    #########################################################################################################



    @commands.command(name='blim', aliases = ["blimport", "memoimport", "blfileimport", "memofileimport"])
    async def _blim(self, ctx, *, args: str = ""):
        """Imports backlog from .txt or .csv file

        Attach a TAB-delimited .txt or semicolon-delimited .csv file: column 1 category, column 2 item. A file with only items goes into the category `import`.
        `<prefix>blim overwrite` replaces your backlog instead of adding to it.
        """
        await fnc_m.import_file(ctx, args.split())



    @_backlog.command(name='import', aliases = ["fileimport"])
    async def _bl_import(self, ctx, *, args: str = ""):
        """Imports backlog from .txt or .csv file"""
        await fnc_m.import_file(ctx, args.split())



    @commands.command(name='blex', aliases = ["blexport", "memoexport", "blfileexport", "memofileexport"])
    async def _blex(self, ctx, *, args: str = ""):
        """Exports backlog as .txt or .csv file

        `<prefix>blex` gives a TAB-delimited .txt file, `<prefix>blex csv` a semicolon-delimited .csv file.
        """
        await fnc_m.export_file(ctx, args.split())



    @_backlog.command(name='export', aliases = ["fileexport"])
    async def _bl_export(self, ctx, *, args: str = ""):
        """Exports backlog as .txt or .csv file"""
        await fnc_m.export_file(ctx, args.split())



async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(Memo(bot))

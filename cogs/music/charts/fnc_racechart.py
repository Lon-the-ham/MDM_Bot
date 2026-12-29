import asyncio
import datetime
import discord
import io
import os
import tempfile

from discord.ext                   import commands
from cogs.music.charts.utl_charts  import ChartUtils          as utl_ch
from cogs.music.charts.utl_visuals import VisualsUtils        as utl_v
from cogs.music.core.utl_music     import MusicUtils          as utl_m
from cogs.music.core.utl_scrobbles import MIN_VALID_TIME
from cogs.utils.utl_discord        import DiscordUtils        as utl_d
from cogs.utils.utl_general        import GeneralUtils        as utl_g
from cogs.utils.utl_simple         import SimpleUtils         as utl_s
from cogs.utils.utl_time           import DAY
from cogs.utils.utl_trans          import TransformationUtils as utl_t

try:
    import pandas as pd
    pandas_enabled = True
except ImportError:
    pandas_enabled = False

try:
    import bar_chart_race as bcr
    racechart_enabled = pandas_enabled
except ImportError:
    utl_s.debug("Not importing bar chart race library")
    racechart_enabled = False

# BAR CHART RACE OF SCROBBLED ARTISTS (video) AND ITS DATA (csv)

GFX_SERVICE    = "bar_chart_race"
MIN_BARS, MAX_BARS, DEFAULT_BARS    = 1, 50, 10
MIN_STEPS, MAX_STEPS, DEFAULT_STEPS = 7, 200, 60
LABEL_LENGTH   = 30



class RaceChartFunctions():

    def check_racechart_enabled(ctx) -> bool:
        if not racechart_enabled:
            raise commands.CheckFailure("This functionality is turned off (bar_chart_race or pandas module not installed).")
        return True



    def check_pandas_enabled(ctx) -> bool:
        if not pandas_enabled:
            raise commands.CheckFailure("This functionality is turned off (pandas module not installed).")
        return True



    #########################################################################################################
    ##                                            arguments                                                ##
    #########################################################################################################



    def parse_args(text: str) -> dict:
        """comma/semicolon separated arguments like `time: year, bars: 10, steps: 60, scope: server` (names can be left out for timeframes and mentions)"""
        now  = utl_s.utcnow()
        args = {}
        for raw in text.replace(";", ",").split(","):
            raw = raw.strip()
            user_id = utl_s.user_id(raw, plain=False)
            if user_id is not None and "scope" not in args:
                args["scope"] = user_id
                continue
            arg = utl_s.alphanum(raw)

            for prefix, key, minimum, maximum in [("bars", "top", MIN_BARS, MAX_BARS), ("top", "top", MIN_BARS, MAX_BARS), ("bar", "top", MIN_BARS, MAX_BARS),
                                                  ("points", "steps", MIN_STEPS, MAX_STEPS), ("steps", "steps", MIN_STEPS, MAX_STEPS), ("point", "steps", MIN_STEPS, MAX_STEPS), ("step", "steps", MIN_STEPS, MAX_STEPS)]:
                if arg.startswith(prefix) and len(arg) > len(prefix):
                    if key not in args:
                        value = utl_s.bounded_integer(arg[len(prefix):], minimum, maximum)
                        if value is not None:
                            args[key] = value
                    break
            else:
                if arg.startswith(("scope", "user")) and "scope" not in args:
                    utl_ch.parse_scope(arg, args)
                elif arg.startswith(("time", "from")) and len(arg) > 4 and "timecut" not in args:
                    utl_ch.parse_time(raw, arg[4:], now, args, timestamps=True)
                elif "timecut" not in args and utl_ch.timeframe_start(now, arg) is not None:
                    args["timecut"] = utl_ch.timeframe_start(now, arg)
                elif "timecut" not in args and len(arg) == 4 and arg.isdecimal():
                    utl_ch.parse_time(raw, arg, now, args) # a year without argument name

        args.setdefault("scope", "user")
        args.setdefault("top", DEFAULT_BARS)
        args.setdefault("timecut", 0)
        args.setdefault("timeend", now + 1)
        args.setdefault("timedisplay", "")
        if "steps" not in args:
            if args["timecut"] >= MIN_VALID_TIME:
                months = round((min(args["timeend"], now) - args["timecut"]) / (28*DAY))
                args["steps"] = min(max(months, MIN_STEPS), MAX_STEPS)
            else:
                args["steps"] = DEFAULT_STEPS
        return args



    #########################################################################################################
    ##                                             data                                                    ##
    #########################################################################################################


    def resolve_scope(ctx, args: dict):
        """(lfm_names, output name), raises ValueError with a message for the user"""
        lfm_names, name = utl_ch.resolve_scope(ctx, args)
        if args["scope"] == "server":
            # only scrobbles since the server exists
            args["timecut"] = max(args["timecut"], int(ctx.guild.created_at.timestamp()))
        return lfm_names, name



    def label(name: str) -> str:
        """artist name for the chart (diacritics replaced, as the chart font may lack them)"""
        translated = ''.join(utl_t.diacritic_uppercase_translation(c) if c.isupper() else utl_t.diacritic_uppercase_translation(c.upper()).lower() for c in name)
        return utl_s.shorten(translated, LABEL_LENGTH)



    def dataframe(lfm_names: list[str], args: dict, efficiency_filter: bool):
        """pandas dataframe: one column per artist with cumulative scrobbles at each time point, None if no scrobbles"""
        now     = utl_s.utcnow()
        timecut = args["timecut"]
        end     = min(args["timeend"], now)
        conFm = utl_m.fm_connection()
        curFm = conFm.cursor()
        placeholders = ','.join('?' for _ in lfm_names)
        # scrobbles without proper date are left out, otherwise the race would start in 1970
        condition = f"lfm_name IN ({placeholders}) AND utc_time >= ? AND utc_time >= {MIN_VALID_TIME} AND utc_time < ? AND artist_key != ''"
        params    = list(lfm_names) + [timecut, args["timeend"]]
        first = curFm.execute(f"SELECT MIN(utc_time) FROM scrobbles WHERE {condition}", params).fetchone()
        if not first or first[0] is None:
            return None

        start  = utl_s.force_integer(first[0])
        span   = (end - start) / args["steps"]
        points = [start + round(i * span) for i in range(args["steps"])] + [end]
        label  = "%Y-%m-%d" if span >= DAY else "%Y-%m-%d %H:%M" # e.g. a 'day' race: points within one day need distinct labels
        index  = [datetime.datetime.fromtimestamp(t, datetime.timezone.utc).strftime(label) for t in points]

        # scrobbles per artist between consecutive points, counted by sqlite (a server's scrobbles would not fit in memory one by one),
        # then summed up: the value at a point is the number of scrobbles up to and including it
        data, names = {}, {}
        for k, point in enumerate(points):
            interval = "utc_time <= ?" if k == 0 else "utc_time > ? AND utc_time <= ?"
            bounds   = [point] if k == 0 else [points[k-1], point]
            for key, full, count in curFm.execute(f"SELECT artist_key, artist_full, COUNT(*) FROM scrobbles WHERE {condition} AND {interval} GROUP BY artist_key, artist_full", params + bounds):
                data.setdefault(key, [0] * len(points))[k] += count
                names.setdefault(key, {})
                names[key][full] = names[key].get(full, 0) + count
        for values in data.values():
            for k in range(1, len(values)):
                values[k] += values[k-1]

        if efficiency_filter:
            # only artists that are in the top at some point
            relevant = set()
            for k in range(len(points)):
                ranking = sorted(data, key=lambda a: data[a][k], reverse=True)
                relevant.update(a for a in ranking[:args["top"]] if data[a][k] > 0)
            data = {a: v for a, v in data.items() if a in relevant}

        columns = {}
        for key, values in data.items():
            spelling = max(names[key].items(), key=lambda x: x[1])[0]
            name     = RaceChartFunctions.label(spelling) if efficiency_filter else spelling
            while name in columns:
                name += " "
            columns[name] = values
        return pd.DataFrame(columns, index=index)



    def render_video(df, title: str, args: dict) -> bytes:
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "racechart.mp4")
            bcr.bar_chart_race(df=df, filename=path, n_bars=args["top"], steps_per_period=10, filter_column_colors=True,
                               period_length=500, figsize=(6, 3.5), dpi=100, title=title, title_size='smaller')
            with open(path, "rb") as f:
                return f.read()



    #########################################################################################################
    ##                                            commands                                                 ##
    #########################################################################################################


    async def start(ctx) -> bool:
        """blocks the race chart generation for this command, False (after a message) if not possible"""
        if not utl_v.block_gfx(GFX_SERVICE, ctx.author.name):
            await utl_d.safe_reply(ctx, f"Error: The bar chart race functionality is currently in use ({utl_v.gfx_holder(GFX_SERVICE)}). Please wait a moment!")
            return False
        if not await utl_d.cooldown_check(ctx, GFX_SERVICE, notify=False):
            utl_v.unblock_gfx(GFX_SERVICE)
            await utl_d.safe_reply(ctx, "Bar chart race cooldown. Please wait a few seconds.")
            return False
        return True



    async def race_chart(ctx, text: str) -> None:
        if not await RaceChartFunctions.start(ctx):
            return
        try:
            args = RaceChartFunctions.parse_args(text)
            if "error" in args:
                await ctx.send(args["error"])
                return
            if args["timedisplay"]:
                timestring = f"`{args['timedisplay']}`"
            else:
                timestring = "`all time`" if args["timecut"] < MIN_VALID_TIME else f"<t:{args['timecut']}:R>"
            settings = f"Settings:\nbars = `{args['top']}`, steps = `{args['steps']}`, from = {timestring}"
            if args["scope"] != "user":
                settings += "\nscope: `server`" if args["scope"] == "server" else f"\nscope: <@{args['scope']}>"
            loading = utl_g.emoji("load")
            title   = "bar chart race"
            message = await utl_d.safe_reply(ctx, embed=discord.Embed(title=title, description=f"{settings}\nCreating dataframe... {loading}", color=0x000000))

            async with ctx.typing():
                try:
                    lfm_names, output_name = RaceChartFunctions.resolve_scope(ctx, args)
                    df = await asyncio.to_thread(RaceChartFunctions.dataframe, lfm_names, args, True)
                except ValueError as e:
                    await message.edit(embed=discord.Embed(title=title, description=f"{settings}\nError: {e}", color=0x000000))
                    return
                if df is None:
                    await message.edit(embed=discord.Embed(title=title, description=f"{settings}\nNo scrobbles found in this timeframe. {utl_g.emoji('disappointed')}", color=0x000000))
                    return

                await message.edit(embed=discord.Embed(title=title, description=f"{settings}\nCreated dataframe. ✅\nCreating video... {loading}", color=0x000000))
                try:
                    video = await asyncio.to_thread(RaceChartFunctions.render_video, df, f"Scrobbles of {output_name}", args)
                except Exception as e:
                    utl_s.debug(f"Error while creating bar chart race: {e}")
                    await message.edit(embed=discord.Embed(title=title, description=f"{settings}\nCreated dataframe. ✅\nCreating video failed. ❌", color=0x000000))
                    await utl_d.safe_reply(ctx, "Converting the dataframe to a bar chart race video failed... :(")
                    return

            await message.edit(embed=discord.Embed(title=title, description=f"{settings}\nCreated dataframe. ✅\nCreated video. ✅", color=0x000000))
            if len(video) > utl_d.file_limit(ctx):
                await utl_d.safe_reply(ctx, "The race chart video is too large to send.. :(\nTry fewer bars or steps.")
                return
            await utl_d.safe_reply(ctx, "Here's your scrobble bar chart race!", file=discord.File(io.BytesIO(video), filename="racechart.mp4"))
        finally:
            utl_v.unblock_gfx(GFX_SERVICE)



    async def race_chart_export(ctx, text: str) -> None:
        if not await RaceChartFunctions.start(ctx):
            return
        try:
            args = RaceChartFunctions.parse_args(text)
            if "error" in args:
                await ctx.send(args["error"])
                return
            async with ctx.typing():
                try:
                    lfm_names, _ = RaceChartFunctions.resolve_scope(ctx, args)
                    df = await asyncio.to_thread(RaceChartFunctions.dataframe, lfm_names, args, False)
                except ValueError as e:
                    await utl_d.safe_reply(ctx, f"Error: {e}")
                    return
                if df is None:
                    await utl_d.safe_reply(ctx, f"No scrobbles found in this timeframe. {utl_g.emoji('disappointed')}")
                    return
                content = df.to_csv(sep=',').encode("utf-8")
            if len(content) > utl_d.file_limit(ctx):
                await ctx.send("The file is too large to send.. :(\nTry a shorter timeframe or fewer steps.")
                return
            await ctx.send("Here's your comma-separated `.csv` file with the scrobble data!", file=discord.File(io.BytesIO(content), filename="racechart_data.csv"))
        finally:
            utl_v.unblock_gfx(GFX_SERVICE)

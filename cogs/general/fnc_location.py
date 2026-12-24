import asyncio
import datetime
import discord
import os
import re
import sqlite3

from cogs.utils.utl_discord import DiscordUtils as utl_d
from cogs.utils.utl_general import GeneralUtils as utl_g
from cogs.utils.utl_geo     import GeoUtils     as utl_geo
from cogs.utils.utl_simple  import SimpleUtils  as utl_s



WIND_DIRECTIONS = ["N", "NNE", "NE", "ENE", "E", "ESE", "SE", "SSE", "S", "SSW", "SW", "WSW", "W", "WNW", "NW", "NNW"]

WEATHER_EMOJI = {
    # CLEAR
    "clear sky": "☀️",
    # CLOUDS
    "few clouds": "🌤️", "scattered clouds": "⛅", "broken clouds": "🌥️", "overcast clouds": "☁️",
    # DRIZZLE
    "light intensity drizzle": "🌦️", "drizzle": "🌦️", "heavy intensity drizzle": "🌦️", "light intensity drizzle rain": "🌦️",
    "drizzle rain": "🌦️", "heavy intensity drizzle rain": "🌦️", "shower rain and drizzle": "🌦️", "heavy shower rain and drizzle": "🌦️", "shower drizzle": "🌦️",
    # RAIN
    "rain": "🌧️", "light rain": "🌧️", "moderate rain": "🌧️", "heavy intensity rain": "🌧️", "very heavy rain": "🌧️", "extreme rain": "🌧️",
    "freezing rain": "🌧️", "light intensity shower rain": "🌧️", "shower rain": "🌧️", "heavy intensity shower rain": "🌧️", "ragged shower rain": "🌧️",
    # THUNDER
    "thunderstorm": "🌩️", "light thunderstorm": "🌩️", "heavy thunderstorm": "🌩️", "ragged thunderstorm": "🌩️",
    "thunderstorm with light rain": "⛈️", "thunderstorm with rain": "⛈️", "thunderstorm with heavy rain": "⛈️",
    "thunderstorm with light drizzle": "⛈️", "thunderstorm with drizzle": "⛈️", "thunderstorm with heavy drizzle": "⛈️",
    # SNOW
    "snow": "❄️", "light snow": "❄️", "heavy snow": "❄️",
    "sleet": "🌨️", "light shower sleet": "🌨️", "shower sleet": "🌨️", "light rain and snow": "🌨️", "rain and snow": "🌨️",
    "light shower snow": "🌨️", "shower snow": "🌨️", "heavy shower snow": "🌨️",
    # ATMOSPHERE
    "mist": "🌫️", "smoke": "🌫️", "haze": "🌫️", "sand/dust whirls": "🌫️", "fog": "🌫️", "sand": "🌫️", "dust": "🌫️",
    "volcanic ash": "🌋", "squalls": "💨", "tornado": "🌪️",
}



class LocationFunctions():

    #########################################################################################################
    ##                                            helper                                                   ##
    #########################################################################################################


    def temperature_string(kelvin1: float, kelvin2: float = None) -> str:
        def c(k): return round(k - 273.15, 1)
        def f(k): return round((k - 273.15) * 9/5 + 32, 1)
        if kelvin2 is None:
            return f"{c(kelvin1)}°C ({f(kelvin1)}°F)"
        return f"{c(kelvin1)}°C - {c(kelvin2)}°C ({f(kelvin1)}°F - {f(kelvin2)}°F)"



    def wind_direction(deg: float) -> str:
        return WIND_DIRECTIONS[int(((float(deg) % 360) + 11.25) // 22.5) % 16]



    def speed_string(x: float) -> str:
        """convert x from m/s"""
        return f"{int(round(3.6 * x, 0))}km/h ({int(round(2.236936 * x, 0))}mph)"



    def weather_emoji(description: str) -> str:
        """emoji with leading gap or empty string"""
        emoji = WEATHER_EMOJI.get(description.lower().strip(), "")
        return f" {emoji}" if emoji else ""



    def same_place(name1: str, name2: str) -> bool:
        return utl_s.alphanum(name1) == utl_s.alphanum(name2)



    def place_name(searched: str, found: str) -> str:
        """name as searched with the name the weather API found in brackets, if they differ (e.g. 'Manhattan (New York)')"""
        if searched == "" or LocationFunctions.same_place(searched, found):
            return found
        if f"({found})" in searched: # e.g. saved location that already has this form
            return searched
        return f"{searched} ({found})"



    def api_key() -> str:
        return (os.getenv("openweathermap_key") or "").strip()



    async def api_get(ctx, url: str, payload: dict):
        """json of the OpenWeatherMap response, raises ValueError if the API key is refused or the connection fails"""
        response = await utl_g.api_get(url, utl_g.bot_headers(ctx.bot), payload, 10)
        if response.status_code == 401:
            raise ValueError(f"OpenWeatherMap refused the API key. {utl_g.emoji('disappointed')}\n||(Ask mods to check it, new keys can take a few hours to work.)||")
        return response.json()



    #########################################################################################################
    ##                                        geo data                                                     ##
    #########################################################################################################


    async def get_geodata(ctx, args: str) -> tuple:
        """returns weather json, city name, latitude, longitude
        raises ValueError with user facing message"""
        prefix  = ctx.bot.prfx
        api_key = LocationFunctions.api_key()
        if not api_key:
            raise ValueError(f"No API key provided. {utl_g.emoji('disappointed')}\n||(Ask mods to create a free OpenWeatherMap account and get an API key.)||")

        if not await utl_d.cooldown_check(ctx, "openweathermap"): # to not trigger actual rate limits or IP blocks
            raise ValueError("cooldown")

        weather_url = 'https://api.openweathermap.org/data/2.5/weather'
        city_string = "" # sometimes the returned city name is very specific and lacks the city name, for this case we save the city name here
        rjson       = None
        first_word  = re.split(r",| |;", args.strip())[0]

        if args.strip() == "":
            # SAVED LOCATION
            conU = sqlite3.connect('databases/userdata.db')
            curU = conU.cursor()
            loc_list = curU.execute("SELECT longitude, latitude, city FROM location WHERE user_id = ?", (ctx.author.id,)).fetchall()
            if len(loc_list) == 0:
                raise ValueError(f"No location was set.\nUse `{prefix}we set <city>, <country>` to set location.")
            longitude, latitude, city_string = loc_list[0]

        elif utl_s.represents_integer(first_word):
            # ZIP CODE
            arguments = re.split(r",|;", args)
            zip_code  = first_word.lstrip("+") # as written: leading zeros are part of e.g. German and US zip codes
            country   = utl_geo.isocode(arguments[1]) if len(arguments) > 1 and arguments[1].strip() else "US"
            if country == "ERROR":
                raise ValueError(f"Unknown country `{arguments[1].strip()[:50]}`. Use `<zip code>, <country>`.")
            rjson     = await LocationFunctions.api_get(ctx, weather_url, {'zip': f"{zip_code},{country.lower()}", 'appid': api_key, 'format': 'json'})
            coord     = rjson.get('coord', {})
            latitude, longitude = coord.get('lat', ""), coord.get('lon', "")

        else:
            # CITY/STATE/COUNTRY NAME -> COORDINATES
            latitude, longitude, city_string = await LocationFunctions.geocode(ctx, api_key, args)

        if rjson is None:
            rjson = await LocationFunctions.api_get(ctx, weather_url, {'lat': latitude, 'lon': longitude, 'appid': api_key, 'format': 'json'})
        if str(rjson.get('cod', '')) == '404' or rjson.get('message', '') == 'city not found':
            raise ValueError("Place not found.")

        return rjson, city_string, latitude, longitude



    async def geocode(ctx, api_key: str, args: str) -> tuple:
        """returns latitude, longitude, city name of the most plausible match"""
        arguments = [arg.strip() for arg in re.split(r",|;", args)]

        async def search(location: str):
            return await LocationFunctions.api_get(ctx, 'https://api.openweathermap.org/geo/1.0/direct', {'q': location, 'limit': '10', 'appid': api_key, 'format': 'json'})

        city    = arguments[0]
        state   = ""
        country = ""

        if len(arguments) >= 3:
            country  = utl_geo.isocode(arguments[2])
            if country == "ERROR":
                raise ValueError(f"Unknown country `{arguments[2][:50]}`. Use `<city>, <state>, <country>`.")
            state    = utl_geo.us_state_code(arguments[1]) if country == "US" else arguments[1]
            location = f"{city},{state},{country}"
        elif len(arguments) == 2:
            country  = utl_geo.isocode(arguments[1])
            location = f"{city},{country}"
            if country == "ERROR":
                state = utl_geo.us_state_code(arguments[1]) # '' if it isn't a US state either
                if state:
                    country  = "US"
                    location = f"{city},{state},{country}"
                else:
                    location = f"{city},{arguments[1].lower()}"
        else:
            location = city

        rjson = await search(location)

        # SECOND TRY: maybe the last word is a US state or a country
        if len(rjson) == 0 and state == "":
            first_try = location
            if country != "":
                # e.g. 'Atlanta, Georgia': the country Georgia (GE) was tried first, now the US state (GA)
                state_code = utl_geo.us_state_code(arguments[1])
                if state_code:
                    state, country = state_code, "US"
                    location = f"{city},{state},{country}"
            else:
                # e.g. 'Springfield IL' or 'SpringfieldIL'
                city_list = city.split()
                if len(city_list) == 1:
                    if len(city) <= 2:
                        raise ValueError(f"No such location found. {utl_g.emoji('disappointed')}")
                    city_list = [city[:-2].strip(), city[-2:]]
                city  = ' '.join(city_list[:-1])
                state = utl_geo.us_state_code(city_list[-1])
                if state:
                    location = f"{city},{state},US"
                else:
                    country  = utl_geo.isocode(city_list[-1])
                    location = f"{city},{country}" if country != "ERROR" else f"{city},{city_list[-1]}"
            if location != first_try:
                await asyncio.sleep(1)
                rjson = await search(location)

        if not isinstance(rjson, list) or len(rjson) == 0:
            raise ValueError(f"No such location found. {utl_g.emoji('disappointed')}")

        # PLAUSIBILITY OF RESULTS

        def squash(s): return str(s).lower().replace(" ","").replace("-","")
        def plausibility(r) -> int:
            """points of a search result: the city name counts most (exact, translated, partly), then the country, then the state"""
            score       = 0
            local_names = [squash(name) for name in (r.get('local_names') or {}).values()]
            if squash(city) == squash(r.get('name', '')):
                score += 24
            elif squash(city) in local_names:
                score += 20
            elif utl_s.alphanum(city) in utl_s.alphanum(r.get('name', '')):
                score += 16
            elif any(utl_s.alphanum(city) in utl_s.alphanum(name) for name in local_names):
                score += 8
            if country:
                if squash(country) == squash(r.get('country', '')):
                    score += 10
                elif utl_s.alphanum(country) in utl_s.alphanum(r.get('country', '')):
                    score += 6
            if state:
                if squash(state) == squash(r.get('state', '')):
                    score += 5
                elif utl_s.alphanum(state) in utl_s.alphanum(r.get('state', '')):
                    score += 3
            return score

        best = max(rjson, key=plausibility)
        return best['lat'], best['lon'], best.get('name', city.title())



    async def geodata_or_error(ctx, args: str):
        """get_geodata, None after sending the error (nothing for the cooldown, the cooldown check already told the user)"""
        try:
            return await LocationFunctions.get_geodata(ctx, args)
        except ValueError as e:
            if str(e) != "cooldown":
                await ctx.send(f"Error: {e}")
            return None



    async def get_forecast(ctx, latitude, longitude) -> str:
        rjson = await LocationFunctions.api_get(ctx, 'https://api.openweathermap.org/data/2.5/forecast', {'lat': latitude, 'lon': longitude, 'appid': LocationFunctions.api_key(), 'format': 'json'})

        string_list = []
        for item in rjson.get('list', [])[:8]:
            try:
                weather_string = ', '.join([x['description'] + LocationFunctions.weather_emoji(x['description']) for x in item['weather']])
                string_list.append(f"<t:{item['dt']}:t> {weather_string} `{LocationFunctions.temperature_string(item['main']['temp'])}` 💧{round(item['pop']*100)}%\n")
            except Exception as e:
                utl_s.debug("Error while parsing forecast data:", e)

        if len(string_list) == 0:
            return ""
        return "\n**Forecast:** \n" + ''.join(string_list)



    #########################################################################################################
    ##                                          commands                                                   ##
    #########################################################################################################


    async def timezone(ctx, args: str) -> None:
        geodata = await LocationFunctions.geodata_or_error(ctx, args)
        if geodata is None:
            return
        rjson, city_name, _, _ = geodata

        try:
            country = rjson['sys']['country']
            name    = rjson['name']
        except Exception:
            conU = sqlite3.connect('databases/userdata.db')
            curU = conU.cursor()
            loc_list = curU.execute("SELECT city, country FROM location WHERE user_id = ?", (ctx.author.id,)).fetchall()
            if args.strip() != "" or len(loc_list) == 0:
                await ctx.send("Error: Place not found.")
                return
            name, country = loc_list[0]

        if 'timezone' not in rjson:
            await ctx.send("Error: No timezone data for this place.")
            return

        offset_sec    = int(rjson['timezone'])
        offset_hrs    = abs(offset_sec) // 3600
        offset_min    = (abs(offset_sec) % 3600) // 60
        pm            = "+" if offset_sec >= 0 else "-"
        datetime_text = datetime.datetime.fromtimestamp(utl_s.utcnow() + offset_sec, datetime.timezone.utc).strftime('%Y-%m-%d %H:%M:%S')

        name = LocationFunctions.place_name(city_name, name)
        await ctx.send(f"{name}, {country} is in timezone UTC{pm}{offset_hrs}:{str(offset_min).zfill(2)}.\nCurrently: `{datetime_text}`")



    async def weather(ctx, args: str, forecast: bool) -> None:
        geodata = await LocationFunctions.geodata_or_error(ctx, args)
        if geodata is None:
            return
        rjson, city_name, latitude, longitude = geodata

        forecast_data = ""
        if forecast:
            try:
                forecast_data = await LocationFunctions.get_forecast(ctx, latitude, longitude)
            except Exception as e:
                utl_s.debug("Error while trying to fetch forecast:", e)

        try:
            country = rjson['sys']['country']
            name    = rjson['name']
        except Exception:
            try:
                country = f"lon: {rjson['coord']['lon']}, lat: {rjson['coord']['lat']}"
                name    = "unnamed place"
            except Exception:
                await ctx.send(f"Error: Place not found.\n(If you meant to use the *whoknows* command that'd be `{ctx.bot.prfx}wk`)")
                return

        main = rjson.get('main', {})
        wind = rjson.get('wind', {})
        weather_list = rjson.get('weather', [])

        if len(weather_list) == 0:
            header   = "no weather data"
            icon_url = None
        else:
            header   = ', '.join([f"{w['description']}{LocationFunctions.weather_emoji(w['description'])}" for w in weather_list])
            icon_url = f"https://openweathermap.org/img/wn/{weather_list[0]['icon']}@2x.png"

        text = ""
        if 'temp' in main:
            text = f"**{LocationFunctions.temperature_string(main['temp'])}**"
            if 'feels_like' in main:
                text += f" feels like {LocationFunctions.temperature_string(main['feels_like'])}"
            text += "\n"
        if 'temp_min' in main and 'temp_max' in main:
            text += f"[span: {LocationFunctions.temperature_string(main['temp_min'], main['temp_max'])}]\n"
        if 'humidity' in main:
            text += f"Humidity: {main['humidity']}%\n"
        if 'speed' in wind and 'deg' in wind:
            text += f"Wind: {LocationFunctions.wind_direction(wind['deg'])} @ {LocationFunctions.speed_string(wind['speed'])}\n"
        text += forecast_data

        name = LocationFunctions.place_name(city_name, name)

        embed = discord.Embed(title=header, description=text.strip(), color=0xEA6D4A)
        if not forecast and icon_url is not None:
            embed.set_thumbnail(url=icon_url)
        embed.set_footer(text=f"{name}, {country}")
        await ctx.send(embed=embed)



    async def set_location(ctx, args: str) -> None:
        if args.strip() == "":
            await ctx.send("Error: Command needs location argument.")
            return

        geodata = await LocationFunctions.geodata_or_error(ctx, args)
        if geodata is None:
            return
        rjson, city_name, latitude, longitude = geodata
        try:
            country = rjson['sys']['country'] # KeyError if the place wasn't found
            city    = rjson['name']
        except Exception as e:
            utl_s.debug("Error while trying to fetch city name and country:", e)
            await ctx.send("Error: Place not found.")
            return

        city = LocationFunctions.place_name(city_name, city)

        conU = sqlite3.connect('databases/userdata.db')
        curU = conU.cursor()
        curU.execute("DELETE FROM location WHERE user_id = ?", (ctx.author.id,))
        curU.execute("INSERT INTO location VALUES (?, ?, ?, ?, ?, ?, ?, ?)", (ctx.author.id, str(ctx.author.name), city, "", country, "", str(longitude), str(latitude)))
        conU.commit()

        await ctx.send(f"Set your location to {city}, {country}!\n`lon: {longitude}, lat: {latitude}`")



    async def remove_location(ctx) -> None:
        conU = sqlite3.connect('databases/userdata.db')
        curU = conU.cursor()
        curU.execute("DELETE FROM location WHERE user_id = ?", (ctx.author.id,))
        conU.commit()

        if curU.rowcount == 0:
            await ctx.send(f"No location of yours in database. {utl_g.emoji('think')}")
            return

        await ctx.send("Deleted your location from database!")

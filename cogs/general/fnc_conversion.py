import discord
import math
import re
import sqlite3
import unicodedata

from decimal   import Context, Decimal, ROUND_HALF_UP
from functools import lru_cache
from typing    import NamedTuple

from cogs.utils.utl_discord import DiscordUtils as utl_d
from cogs.utils.utl_general import GeneralUtils as utl_g
from cogs.utils.utl_time    import DAY, MONTH_UNITS, UNIT_SECONDS, YEAR_UNITS
from cogs.utils.utl_simple  import SimpleUtils  as utl_s
from cogs.utils.utl_trans   import TransformationUtils as utl_t



#########################################################################################################
##                                           constants                                                 ##
#########################################################################################################

# values above this or (except 0) below MIN_VALUE are refused (the results could get too long for a message or overflow)
MAX_VALUE = 10**15
MIN_VALUE = 10**-15

# ----- currencies -----

class Currency(NamedTuple):
    """a row of the exchange rate table"""
    code:    str
    rate:    float # units per US dollar
    name:    str
    country: str
    updated: str

# symbols and common names of currencies -> code
CURRENCY_ALIASES = {
    **{alias: "EUR" for alias in ["€", "EURO", "EUROS", "EUROPE"]},
    **{alias: "JPY" for alias in ["円", "¥", "￥", "YEN", "YENS", "EN", "えん", "エン"]},
    **{alias: "USD" for alias in ["$", "USA", "DOLLAR", "DOLLARS", "USDOLLAR", "USDOLLARS", "AMERICANDOLLAR", "AMERICANDOLLARS"]},
    **{alias: "GBP" for alias in ["£", "UK", "POUND", "POUNDS", "QUID", "QUIDS", "BRITISHPOUND", "BRITISHPOUNDS"]},
    **{alias: "CNY" for alias in ["YUAN", "YUANS", "RMB"]},
    **{alias: "RUB" for alias in ["ROUBLE", "ROUBLES"]},
    "REAIS": "BRL", "LIRE": "TRY", "KRONOR": "SEK", "UAE": "AED", "HONGKONG": "HKD", "HONGKONGDOLLARS": "HKD",
    # countries without their own currency, whose names would otherwise match a neighbour's ('Dominican Peso', 'Nigerian Naira')
    "DOMINICA": "XCD", "NIGER": "XOF",
}

CRYPTO_CURRENCIES = ["BTC", "BITCOIN", "ETH", "ETHER", "ETHEREUM", "USDT", "TETHER", "BNB", "USDC", "USDCOIN", "XRP", "BUSD", "BINANCEUSD", "BINANCE", "ADA", "CARDANO"]

# currencies with at least this many units per US dollar (e.g. JPY, KRW, IDR) are shown as whole numbers, all others with 2 decimals
WHOLE_NUMBER_RATE = 100

# currency name words shorter than 4 characters that are matched on their own (as whole words), e.g. '100 won'
SHORT_CURRENCY_WORDS = ["cfa", "cfp", "kip", "lek", "leu", "lev", "sol", "som", "won"]

# characters around target words that are left out, e.g. '100 USD to EUR.' or '(EUR)'
TARGET_PUNCTUATION = ".:!?()[]{}\"'"

# longest part of a target written as several words that is looked up as one currency, e.g. 'sao tome principe dobra'
MAX_NAME_WORDS = 5

# most words after 'to'/'in' (each word can mean several currency lookups, so long lists would block the bot)
MAX_TARGET_WORDS = 30

# ----- units -----

INCH_UNITS = ["in", "inch", "zoll", "inches", "inchs", '"', "''"]

# (aliases, title, from unit, to unit, conversion function, decimals, note after result)
# (units written as word are given as (singular, plural), e.g. '1 acre', '2 acres')
SIMPLE_UNITS = [
    (["f","fahrenheit", "°f"],                                       "Fahrenheit to Celsius",                 "F",          "C",          lambda x: (x-32) * 5/9,       1, ""),
    (["c","celsius", "°c"],                                          "Celsius to Fahrenheit",                 "C",          "F",          lambda x: x * 9/5 + 32,       1, ""),
    (["mi","miles", "mile"],                                         "Miles to Kilometers",                   "mi",         "km",         lambda x: x * 1.609344,       1, ""),
    (["km","kilometer", "kilometers", "kilometre", "kilometres"],    "Kilometers to Miles",                   "km",         "mi",         lambda x: x / 1.609344,       1, ""),
    (["yd","yard","yards"],                                          "Yards to Meter",                        "yd",         "m",          lambda x: x * 0.9144,         1, ""),
    (INCH_UNITS,                                                     "Inch to Centimeters",                   "in",         "cm",         lambda x: x * 2.54,           1, ""),
    (["mph","milesperhour","miph","mileperhour"],                    "Miles per hour to Kilometers per hour", "mph",        "km/h",       lambda x: x * 1.609344,       1, ""),
    (["kmh","km/h","kmph","kilometersperhour","kilometerperhour"],   "Kilometers per hour to Miles per hour", "km/h",       "mph",        lambda x: x / 1.609344,       1, ""),
    (["lbs", "pound", "pounds", "lb", "pds", "pd", "libra", "libras"], "Pounds to Kilograms",                 "lbs",        "kg",         lambda x: x * 0.45359237,     2, ""),
    (["kg", "kilogram", "kgs", "kilograms", "kilogramms", "kilogramm", "kilo", "kilos"],
                                                                     "Kilograms to Pounds",                   "kg",         "lbs",        lambda x: x * 2.20462262185,  1, ""),
    (["oz", "ounce", "ounces"],                                      "Ounces to Grams",                       "oz",         "g",          lambda x: x * 28.34952,       1, '\n(for volume/fluid ounces use "foz")'),
    (["g", "gram", "grams", "gramm", "gramms"],                      "Grams to Ounces",                       "g",          "oz",         lambda x: x * 0.03527396195,  2, ""),
    (["foz", "ozf", "floz", "ozfl", "fluidounce", "fluidounces", "loz", "voz", "liquidounce", "liquidounces", "volumeounce", "volumeounces"],
                                                                     "Fluid ounces to Milliliters",           "oz (fluid)", "ml",         lambda x: x * 29.5735296875,  1, ""),
    (["ml", "milliliter", "milliliters", "millilitre", "millilitres", "mililiter", "mililiters", "mililitre", "mililitres"],
                                                                     "Milliliters to Fluid ounces",           "ml",         "oz (fluid)", lambda x: x * 0.03381402,     2, ""),
    (["cl", "centiliter", "centiliters", "centilitre", "centilitres"], "Centiliters to Fluid ounces",         "cl",         "oz (fluid)", lambda x: x * 0.3381402,      2, ""),
    (["acre", "a", "acres", "acer", "acers"],                        "Acres to square meters",                ("acre", "acres"), "m²",      lambda x: x * 4046.8564224,   1, ""),
]

# units with their own conversion function, see SPECIAL_UNITS at the end of the file
FEET_UNITS   = ["ft","feet", "foot", "'"]
METER_UNITS  = ["m","meter", "meters", "metre", "metres"]
CM_UNITS     = ["cm", "centimeters", "centimetres", "centimeter", "centimetre"]
LITER_UNITS  = ["l", "liter", "liters", "litre", "litres"]
USGAL_UNITS  = ["gal", "gallon", "gallons", "galon", "galons", "galus", "usgal", "usgallon", "usgallons", "gallonus", "gallonsus"]
UKGAL_UNITS  = ["ukgal", "ukgallon", "ukgallons", "ukgalon", "ukgalons", "galuk", "gallonuk", "gallonsuk"]
CUP_UNITS    = ["cup", "cups", "uscup", "uscups", "cupus", "cupsus"]
SQM_UNITS    = ["sqm", "m²", "sqrm", "squaremeter", "squaremeters", "squaremetre", "squaremetres"]

# time units in seconds (the 'naive' ones are internal units of the reminder time parser, not for users)
TIME_SECONDS           = {unit: seconds for unit, seconds in UNIT_SECONDS.items() if not unit.startswith("naive")}
CONVERTIBLE_TIME_UNITS = list(TIME_SECONDS) + MONTH_UNITS + YEAR_UNITS

# ----- parsing the input -----

# numbers with thousands separators, tried in this order (a separator group always has exactly 3 digits):
#   1'000'000.50 (also as output format)  |  1.000.000,50 and 1.000,50  |  1,000,000.50 and 1,500 (first group not 0, so 0,375 stays a decimal)
#   | plain 2.5 or 2,5 (a single dot is always a decimal point, so 1.000 is 1) | without leading zero .5 or ,5 (not after a letter: '1h,30min')
# the apostrophe only counts as separator before 3 digits, so feet/inches like 5'11 still work
NUMBER = re.compile(r"[+-]?(?:\d{1,3}(?:'\d{3})+(?:[.,]\d+)?"
                    r"|\d{1,3}(?:\.\d{3}){2,}(?:,\d+)?"
                    r"|\d{1,3}(?:\.\d{3})+,\d+"
                    r"|[1-9]\d{0,2}(?:,\d{3})+(?:\.\d+)?"
                    r"|\d+(?:[.,]\d+)?"
                    r"|(?<![A-Za-z])[.,]\d+)(?!\d)")

# square meters written with 2 (50 m2): the 2 is part of the unit, not a second number (but not in times like 2m2s)
# (km2 and cm2 too, so they are 'Unsupported unit' like km², instead of 5 km and a second number 2)
SQUARE_METRIC = re.compile(r"(?<![A-Za-z])([kcm]?m)2(?![\dA-Za-z])", re.IGNORECASE)

# magnitude suffixes like 2.5k, 2.13m, 33b: 'm' is also meters (and minutes), so a suffix only counts as magnitude if
# a unit follows it ('2.13m USD', '5 million km'), it is attached to a currency ('2.5k€') or the input starts with a currency ('$2.5k')
MAGNITUDES = {"k": 10**3, "thousand": 10**3, "thousands": 10**3, "m": 10**6, "mio": 10**6, "mil": 10**6, "million": 10**6, "millions": 10**6,
              "b": 10**9, "bn": 10**9, "bil": 10**9, "billion": 10**9, "billions": 10**9}

# words between value/unit pairs (and between targets) that are left out, e.g. '1 hour and 30 minutes', 'to EUR and JPY'
UNIT_FILLERS = ["and", "&"]



#########################################################################################################
##                                        text helpers                                                 ##
#########################################################################################################


def num(x) -> str:
    """number with ' as thousands separator, whole numbers without .0, small numbers without exponent (0.000064, not 6.4e-05)
    at most 15 significant digits, as floats have no more (no noise like 103'767'349'636'483'792)"""
    if isinstance(x, float):
        x = float(f"{x:.15g}")
        if x.is_integer():
            x = int(Decimal(repr(x))) # the digits as written: 1.8e18 -> 1800000000000000000
    if isinstance(x, float) and "e" in repr(x):
        decimals = max(0, 2 - math.floor(math.log10(abs(x)))) # enough for the significant digits rounded() keeps
        return f"{x:,.{decimals}f}".rstrip("0").rstrip(".").replace(",", "'")
    return f"{x:,}".replace(",", "'")



def half_up(x: float, decimals: int = 0) -> Decimal:
    """x rounded with halves up (2.675 -> 2.68 and 60.5 -> 61, while round() gives 2.67 and 60), on its 15 significant digits (see num)"""
    # with enough precision for every digit (the default of 28 digits could raise InvalidOperation for large values)
    return Decimal(f"{x:.15g}").quantize(Decimal(1).scaleb(-decimals), rounding=ROUND_HALF_UP, context=Context(prec=100))



def rounded(x: float, decimals: int) -> float:
    """x rounded to the given decimals, but small numbers keep 2 significant digits (0.0062 instead of 0.0)"""
    if x == 0 or abs(x) >= 10 ** -decimals:
        return float(half_up(x, decimals))
    return float(half_up(x, -int(math.floor(math.log10(abs(x)))) + 1))



def approx(x: float, decimals: int) -> str:
    """rounded number as text, e.g. approx(1.2345, 1) -> '1.2'"""
    return num(rounded(x, decimals))



def counted(x: float, singular: str, plural: str) -> str:
    """number with a unit written as word, e.g. '1 acre', '-1 acre', '2.5 acres'"""
    return f"{num(x)} {singular if num(abs(x)) == '1' else plural}" # by the number as shown: 1.000000000000001 is '1 cup'



def with_unit(x: float, unit) -> str:
    """number with unit: abbreviations directly after the number ('5km'), words as (singular, plural) with plural form ('1 acre')"""
    if isinstance(unit, tuple):
        return counted(x, *unit)
    return f"{num(x)}{unit}"



def shown(parsed: list) -> str:
    """parsed values and units as text, e.g. '5 h 30 min'"""
    return ' '.join(num(x) if isinstance(x, float) else x for x in parsed)



def compact(unit: str) -> str:
    """unit in lower case without spaces, as in the unit tables ('fl oz' -> 'floz')"""
    return ''.join(unit.split()).lower()



def is_crypto(text: str) -> bool:
    """whether the text is one of CRYPTO_CURRENCIES, also written in several words ('usd coin', 'binance usd')"""
    return compact(text).upper() in CRYPTO_CURRENCIES



def alphanum_only(s: str) -> str:
    """letters and digits only, accents left out ('Złoty' -> 'Zloty')"""
    return "".join(e for e in unicodedata.normalize("NFKD", utl_t.diacritic_uppercase_translation(s)) if e.isalnum())



@lru_cache(maxsize=4096) # the currency names and countries are looked up again for every word of the input
def name_words(text: str) -> tuple[str, ...]:
    """the words of a name in lower case, letters and digits only ("Tongan Pa'anga" -> ('tongan', 'paanga'))"""
    return tuple(w for w in (alphanum_only(w).lower() for w in text.split()) if w)



class ConversionFunctions():

    #########################################################################################################
    ##                                       parsing the input                                             ##
    #########################################################################################################


    def number_value(text: str) -> float:
        """value of a number matched by NUMBER"""
        if "'" in text:
            return float(text.replace("'", "").replace(",", "."))
        dots, commas = text.count("."), text.count(",")
        if dots >= 2 or (dots and commas and text.index(".") < text.index(",")):
            return float(text.replace(".", "").replace(",", ".")) # 1.000.000,50
        if commas and (commas >= 2 or dots or re.fullmatch(r"[+-]?[1-9]\d{0,2},\d{3}", text)):
            return float(text.replace(",", "")) # 1,000,000.50 or 1,500
        return float(text.replace(",", ".")) # 2,5 or 2.5



    def split_magnitude(unit: str, currency_first: bool, is_currency) -> tuple[int, str]:
        """(magnitude factor, rest of the unit) of the text after a number, see MAGNITUDES
        currency_first: the input starts with a currency ('$2.5k')"""
        words = unit.split()
        low   = unit.lower()
        if len(words) >= 2 and words[0].lower() in MAGNITUDES:
            return MAGNITUDES[words[0].lower()], ' '.join(words[1:]) # '2.13m USD', '5 million km'
        if low in MAGNITUDES and currency_first:
            return MAGNITUDES[low], "" # '$2.5k'
        # whole word first: 'birr' is a currency, not b + irr, and 'BUSD' is a crypto currency, not b + USD
        if len(words) == 1 and not is_currency(unit) and not is_crypto(unit):
            for key in sorted(MAGNITUDES, key=len, reverse=True):
                rest = unit[len(key):]
                # only symbols and codes in capitals, so words like 'bars' don't become b + ARS
                attached = rest.isupper() or not (rest.isascii() and rest.isalpha())
                if low.startswith(key) and rest and attached and is_currency(rest):
                    return MAGNITUDES[key], rest # '2.5k€', '3mUSD'
        return 1, unit



    def values_and_units(text: str, is_currency) -> list:
        """numbers (floats, separators and magnitudes applied) and units (strings) in the order of the text,
        e.g. '2.13m USD' -> [2130000.0, 'USD'], "5'11" -> [5.0, "'", 11.0], '5h30min' -> [5.0, 'h', 30.0, 'min']
        units of several words keep single spaces ('taiwan dollar'), the unit tables compare them without ('fl oz' -> 'floz')
        punctuation around unit words is left out ('5 lbs.', '1h, 30min'), as well as 'and' between value/unit pairs"""
        text  = SQUARE_METRIC.sub(r"\1²", text)
        parts = [] # numbers and the texts between them
        pos   = 0
        for match in NUMBER.finditer(text):
            if text[pos:match.start()].strip():
                parts.append(text[pos:match.start()])
            parts.append(ConversionFunctions.number_value(match.group()))
            pos = match.end()
        if text[pos:].strip():
            parts.append(text[pos:])

        result = []
        for i, part in enumerate(parts):
            if isinstance(part, float):
                result.append(part)
                continue
            words = [word.strip(".,;:") for word in part.split()]
            words = [word for word in words if word]
            if i < len(parts) - 1 and words and words[-1].lower() in UNIT_FILLERS:
                words = words[:-1] # '1 hour and 30 minutes'
            unit = ' '.join(words)
            if i > 0 and isinstance(parts[i-1], float):
                currency_first = i == 2 and isinstance(parts[0], str) and is_currency(parts[0])
                factor, unit   = ConversionFunctions.split_magnitude(unit, currency_first, is_currency)
                if factor != 1:
                    result[-1] = float(Decimal(repr(result[-1])) * factor) # exact, without float noise like 2009.9999999999998
            if unit:
                result.append(unit)
        return result



    def separator_index(args: list[str], is_currency):
        """index of the 'to' or 'in' between what to convert and the targets, None if there is none
        'in' only counts if the part before already has a unit ('100 USD in EUR', also at the end: '5 ft 11 in'),
        otherwise it means inches ('5 in')"""
        for i, arg in enumerate(args):
            if arg.lower() == "to":
                return i
            if arg.lower() == "in" and len(ConversionFunctions.values_and_units(' '.join(args[:i]), is_currency)) >= 2:
                return i
        return None



    def target_parts(args: list[str]) -> list[list[str]]:
        """the words after 'to'/'in', in parts separated by commas/semicolons ('TRY, CAD JPY' -> [['TRY'], ['CAD', 'JPY']]),
        punctuation around words and further 'to'/'in' left out ('100 USD to EUR to JPY.')"""
        parts = []
        for part in re.split(r"[,;]", ' '.join(args)):
            words = [word.strip(TARGET_PUNCTUATION) for word in part.split()]
            words = [word for word in words if word and word.lower() not in ["to", "in"]]
            if words:
                parts.append(words)
        return parts



    #########################################################################################################
    ##                                           convert                                                   ##
    #########################################################################################################


    async def convert(ctx, args: list[str]) -> None:
        args = [arg.replace("`", "") for arg in args] # parts of the input are repeated in the answer, where backticks would break the formatting
        args = [arg for arg in args if arg]
        if len(args) == 0:
            await ctx.send("Missing argument for conversion.")
            return

        # currencies (also needed to tell magnitudes from units, e.g. 2.5k€)
        data        = ConversionFunctions.load_exchangerates()
        is_currency = lambda unit: ConversionFunctions.currency_code(unit, data)[0] is not None

        # what to convert and the targets, divided by 'to' or 'in'
        separator      = ConversionFunctions.separator_index(args, is_currency)
        from_arguments = args if separator is None else args[:separator]
        to_parts       = [] if separator is None else ConversionFunctions.target_parts(args[separator+1:])

        # value and unit
        parsed = ConversionFunctions.values_and_units(' '.join(from_arguments), is_currency)
        if len(parsed) >= 2 and isinstance(parsed[0], str) and isinstance(parsed[1], float):
            parsed = [parsed[1], parsed[0]] + parsed[2:] # unit before the number, e.g. '$5'
        error = ConversionFunctions.input_error(ctx, parsed)
        if error:
            await ctx.send(error)
            return
        unit_text = parsed[1]
        unit      = compact(unit_text)

        # each target word can mean several currency lookups, so long lists would block the bot (targets only matter for currencies)
        if len(ConversionFunctions.target_words(to_parts)) > MAX_TARGET_WORDS:
            code, candidates = ConversionFunctions.currency_code(unit_text, data)
            if code is not None or candidates:
                await ctx.send(f"Error: That's too many targets, please use at most {MAX_TARGET_WORDS} words after `to`/`in`. {utl_g.emoji('derpy')}")
                return
            to_parts = []

        # with currency targets the currency comes first: 'CUP to USD' (Cuban peso, not cups), 'pound to euro' (sterling, not weight)
        targets        = ConversionFunctions.target_currencies(to_parts, data) if to_parts else None
        currency_meant = ConversionFunctions.is_currency_meant(targets, to_parts)
        if currency_meant and await ConversionFunctions.try_currency(ctx, parsed, targets, data):
            return

        # several times, also if the first unit is another one too: '2m2s' (minutes, not meters)
        units = [compact(x) for x in parsed if isinstance(x, str)]
        if len(units) > 1 and all(u in CONVERTIBLE_TIME_UNITS for u in units):
            await ConversionFunctions.convert_time(ctx, parsed)
            return

        if await ConversionFunctions.try_unit(ctx, parsed, unit):
            return

        if is_crypto(unit):
            await ctx.send(f"Ugh crypto... {utl_g.emoji('pain')}\nNot supported, sorry.")
            return

        # time before the currencies, so time words are never read as part of a currency name (unless currency targets are given, see above)
        if unit in CONVERTIBLE_TIME_UNITS:
            await ConversionFunctions.convert_time(ctx, parsed) # value/unit pairs, also for input like '5h30min'
            return

        if not currency_meant and await ConversionFunctions.try_currency(ctx, parsed, targets, data): # with currency_meant it was tried above
            return

        # nothing matches: with currencies after 'to'/'in' a currency was meant
        if currency_meant:
            await ctx.send(f"Error: I don't know the currency `{unit_text[:50]}`. {utl_g.emoji('think')}\n-# Use `{ctx.bot.prfx}currencies` to see the supported ones.")
            return
        note = "\n-# (Currencies can't be converted at the moment: the exchange rates are updated daily, please try again later.)" if len(data) == 0 else ""
        await ctx.send(f"Error: Unsupported unit. {utl_g.emoji('think')}{note}")



    def input_error(ctx, parsed: list) -> str:
        """error message if the parsed input (see values_and_units) has no value and unit or a value out of range, otherwise empty"""
        if len(parsed) < 2 or not isinstance(parsed[0], float) or not isinstance(parsed[1], str):
            return f"Error: Needs a value and a unit, e.g. `{ctx.bot.prfx}con 5 km` or `{ctx.bot.prfx}con 100 USD to EUR`."
        values = [abs(x) for x in parsed if isinstance(x, float)]
        if any(x > MAX_VALUE for x in values):
            return f"Error: That number is too large for me. {utl_g.emoji('derpy')}"
        if any(0 < x < MIN_VALUE for x in values):
            return f"Error: That number is too small for me. {utl_g.emoji('derpy')}"
        return ""



    def target_words(to_parts: list[list[str]]) -> list[str]:
        """all words after 'to'/'in' in lower case, without 'and'/'&'"""
        return [word.lower() for part in to_parts for word in part if word.lower() not in UNIT_FILLERS]



    def is_currency_meant(targets, to_parts: list[list[str]]) -> bool:
        """whether the targets (see target_currencies, None without 'to'/'in') contain currencies,
        but not if all target words are units too: '5 kgs to pounds' is weight, not Kyrgyzstani som to sterling"""
        if targets is None:
            return False
        codes, _, ambiguous = targets
        if len(codes) == 0 and len(ambiguous) == 0:
            return False
        return not all(ConversionFunctions.is_unit(word) for word in ConversionFunctions.target_words(to_parts))



    async def try_unit(ctx, parsed: list, unit: str) -> bool:
        """converts SIMPLE_UNITS and SPECIAL_UNITS, False if the unit is none of them"""
        for aliases, title, from_unit, to_unit, function, decimals, note in SIMPLE_UNITS:
            if unit in aliases:
                if len(parsed) > 2:
                    await ctx.send(ConversionFunctions.one_at_a_time(ctx, parsed))
                    return True
                value = parsed[0]
                await ctx.send(f'{title}\n```{with_unit(value, from_unit)} is about {with_unit(rounded(function(value), decimals), to_unit)}.```{note}')
                return True
        for aliases, function, more_values in SPECIAL_UNITS:
            if unit in aliases:
                if len(parsed) > 2 and not more_values:
                    await ctx.send(ConversionFunctions.one_at_a_time(ctx, parsed))
                    return True
                await ctx.send(function(parsed[0], parsed))
                return True
        return False



    async def try_currency(ctx, parsed: list, targets, data: list[Currency]) -> bool:
        """converts the currency, or lists the possible currencies if it is ambiguous, False if parsed[1] is no currency
        (True also if an error was sent instead, e.g. for more than one value: the input was handled)
        targets: see target_currencies, None without 'to'/'in'"""
        code, candidates = ConversionFunctions.currency_code(parsed[1], data)
        if code is not None and len(parsed) > 2:
            await ctx.send(ConversionFunctions.one_at_a_time(ctx, parsed))
        elif code is not None:
            await ConversionFunctions.convert_currency(ctx, parsed[0], code, targets, data)
        elif candidates:
            await ctx.send(ConversionFunctions.candidates_text(parsed[1], candidates, data))
        return code is not None or len(candidates) > 0



    def one_at_a_time(ctx, parsed: list) -> str:
        """error for input with more than one value and unit (except feet/inches and time), e.g. '5 km 300 m'"""
        return f"Error: I can only convert one value with one unit at a time, e.g. `{ctx.bot.prfx}con 5 km`.\nI don't know what to do with `{shown(parsed[2:])[:100]}`."



    #########################################################################################################
    ##                                            units                                                    ##
    #########################################################################################################


    def is_unit(word: str) -> bool:
        """whether the word is one of the units of SIMPLE_UNITS or SPECIAL_UNITS"""
        return any(word in aliases for aliases, *_ in SIMPLE_UNITS + SPECIAL_UNITS)



    def convert_feet(value: float, parsed: list) -> str:
        """feet, optionally followed by inches (5'11, 5ft 11in, 5 feet 11 inches)"""
        if len(parsed) == 2:
            return f'Feet to Meters\n```{num(value)}ft is about {approx(value * 0.3048, 2)}m.```'
        inches, rest = parsed[2], parsed[3:]
        inch_unit    = not rest or (isinstance(rest[0], str) and compact(rest[0]) in INCH_UNITS)
        if not isinstance(inches, float) or len(rest) > 1 or not inch_unit:
            return f"Error: After feet only inches can follow, e.g. `5ft 11in` or `5'11`. {utl_g.emoji('think')}"
        if inches < 0 and value >= 0:
            return f"Error: The minus goes before the feet only, e.g. `-5ft 11in`. {utl_g.emoji('think')}"
        if value < 0:
            inches = -abs(inches) # the minus is for both: -5ft 11in (also -5ft -11in)
        return f'Feet to Meters\n```{num(value)}ft {num(abs(inches))}in is about {approx(value * 0.3048 + inches * 0.0254, 2)}m.```' # rounded only at the end



    def metric_length(value: float, unit: str, title: str, inches: float) -> str:
        """meters/centimeters in imperial units: from 3 yards on in yards, from 1 foot on in feet and inches, otherwise in inches
        (by the inches as shown, so 2.742m with 108in is in yards and 0.3047m with 12in in feet)"""
        shown_inches = rounded(abs(inches), 1)
        if shown_inches >= 12 * 9:
            return f'{title} to Yards\n```{num(value)}{unit} is about {approx(inches / 36, 1)}yd.```'
        if shown_inches >= 12:
            sign       = "-" if inches < 0 else ""
            feet, rest = divmod(shown_inches, 12) # rounded first, so the inches can't become 12
            return f'{title} to Feet/Inch\n```{num(value)}{unit} is about {sign}{num(feet)}ft {approx(rest, 1)}in. \n({approx(inches, 1)} in)```'
        return f'{title} to Inch\n```{num(value)}{unit} is about {approx(inches, 1)}in.```'



    def convert_meter(value: float, parsed: list) -> str:
        return ConversionFunctions.metric_length(value, "m", "Meters", value * 100 / 2.54)



    def convert_cm(value: float, parsed: list) -> str:
        return ConversionFunctions.metric_length(value, "cm", "Centimeters", value / 2.54)



    def convert_liter(value: float, parsed: list) -> str:
        return f'Liters to Gallons\n```{num(value)}l is about {approx(value * 0.2641720524, 1)}gal (US).\n(...or {approx(value * 0.21996923465436, 1)}gal (UK))```'



    def convert_usgal(value: float, parsed: list) -> str:
        return f'US Gallons to Liters\n```{num(value)}gal (US) is about {approx(value * 3.785411784, 1)}l.\n(...or {approx(value * 0.8326741881485, 1)}gal (UK))```\n(for UK Gallons use "ukgal")'



    def convert_ukgal(value: float, parsed: list) -> str:
        return f'UK Gallons to Liters\n```{num(value)}gal (UK) is about {approx(value * 4.5460902819948, 1)}l.\n(...or {approx(value * 1.2009499204287, 1)}gal (US))```'



    def convert_cup(value: float, parsed: list) -> str:
        ml     = value * 236.5882365
        result = f"{approx(ml / 1000, 3)}l" if abs(rounded(ml, 0)) >= 1000 else f"{approx(ml, 0)}ml" # by the ml as shown: 999.8 is 1l
        return f'Cups (US) to Liters\n```{counted(value, "cup", "cups")} is about {result}.```'



    def convert_sqm(value: float, parsed: list) -> str:
        if abs(value) > 4046:
            decimals = 1
        elif abs(value) < 10:
            decimals = 4
        elif abs(value) < 81:
            decimals = 3
        else:
            decimals = 2
        return f'Square meters to Acres\n```{num(value)}m² is about {counted(rounded(value / 4046.8564224, decimals), "acre", "acres")}.```'



    #########################################################################################################
    ##                                          currencies                                                 ##
    #########################################################################################################


    def valid_rate(s) -> bool:
        """whether an exchange rate is a number between 10^-9 and 10^9 units per US dollar (not 0, nan or inf)
        (real rates are about 0.3 to 30'000, absurd ones would make results overflow or too long for a message)"""
        try:
            return 1e-9 <= float(s) <= 1e9
        except (TypeError, ValueError):
            return False



    def load_exchangerates() -> list[Currency]:
        """all currencies with a valid exchange rate"""
        try:
            conI = sqlite3.connect('databases/info.db')
            try:
                rows = conI.execute("SELECT code, value, currency, country, last_updated FROM exchangerates_USD").fetchall()
            finally:
                conI.close()
        except Exception as e:
            utl_s.debug(f"Error: fetching data from currency DB failed: {e}")
            return []
        # (empty fields are NULL in the database, '' here, not 'None', and a currency without name is called by its code)
        currencies = []
        for code, rate, name, country, updated in rows:
            code = str(code or "").strip()
            if code and ConversionFunctions.valid_rate(rate):
                currencies.append(Currency(code, float(rate), str(name or code), str(country or ""), str(updated or "")))
        return currencies



    def words_match(text: str, field: str) -> bool:
        """whether every word of text is the beginning of a word of field ('taiw' -> 'Taiwan') or its plural ('dollars', 'pesos', 'kroner')
        words shorter than 4 characters only as whole words ('new zealand'), otherwise e.g. 'ton' would match 'Tonga'
        and at least one word needs 4 or more characters or is one of SHORT_CURRENCY_WORDS ('won')"""
        words  = name_words(text)
        fields = name_words(str(field))
        if not any(len(w) >= 4 or w in SHORT_CURRENCY_WORDS for w in words):
            return False
        return all(any((f.startswith(w) and len(w) >= 4) or w in [f, f + "s", f + "es", f + "r"] for f in fields) for w in words)



    def currency_code(text: str, data: list[Currency], fuzzy: bool = True) -> tuple[str | None, list[str]]:
        """(code, candidates) of a currency given as code, symbol, full name (spaces don't matter, e.g. 'swiss franc'),
        and with fuzzy also as words of the same currency ('uk pounds'), part of the name ('taiwan dollar' -> 'New Taiwan Dollar'),
        country ('japan') or both ('canada dollar')
        code None if unknown or ambiguous, candidates: the possible codes if it is ambiguous (e.g. 'rupee')
        used for the currency to convert from as well as for the targets"""
        compact_text = ''.join(text.split()).upper()
        code         = CURRENCY_ALIASES.get(compact_text, compact_text)
        if any(currency.code == code for currency in data):
            return code, []
        name  = alphanum_only(compact_text).lower()
        exact = [currency.code for currency in data if name != "" and ''.join(name_words(currency.name)) == name]
        if exact or not fuzzy:
            return (exact[0] if exact else None), []

        # several words that each are a code, symbol or full name of the same currency: 'uk pounds', 'usa dollars'
        if len(text.split()) > 1:
            word_codes = {ConversionFunctions.currency_code(word, data, fuzzy=False)[0] for word in text.split()}
            if len(word_codes) == 1 and None not in word_codes:
                return word_codes.pop(), []

        # parts of names, then countries, then both ('mexico peso'): only a unique match counts, as a wrong conversion would be worse than an error
        for field in [lambda currency: currency.name, lambda currency: currency.country, lambda currency: f"{currency.name} {currency.country}"]:
            found = list(dict.fromkeys(currency.code for currency in data if ConversionFunctions.words_match(text, field(currency))))
            if len(found) == 1:
                return found[0], []
            if found:
                return None, found
        return None, []



    def target_currencies(to_parts: list[list[str]], data: list[Currency]) -> tuple[list[str], list[str], dict]:
        """(codes, unknown arguments, ambiguous arguments -> possible codes) of the currencies after 'to'/'in' (see target_parts), each part:
        1. as a whole exactly ('japanese yen'), 2. word by word exactly ('TRY CAD JPY', 'dollar yen'),
        3. as a whole with parts of names/countries ('taiwan dollar', 'rupee'),
        4. if some words or pieces of words are exact ('USD canada', 'swiss franc indian rupee'): in pieces, see target_pieces,
           otherwise the part is unknown as a whole (not word by word: e.g. 'north korea' would become KRW via 'korea')
        unknown arguments are cut to 50 characters"""
        codes, unknown, ambiguous = [], [], {}
        for words in to_parts:
            whole, _ = ConversionFunctions.currency_code(' '.join(words), data, fuzzy=False)
            if whole is not None:
                codes.append(whole) # also names with 'and', e.g. 'trinidad and tobago dollar'
                continue
            words = [word for word in words if word.lower() not in UNIT_FILLERS] # 'EUR and JPY'
            if not words:
                continue
            part  = ' '.join(words)
            if is_crypto(part):
                unknown.append(part[:50]) # 'usd coin' as a whole, not USD plus 'coin' (shown as not supported)
                continue
            exact = [ConversionFunctions.currency_code(word, data, fuzzy=False)[0] for word in words]
            if None not in exact:
                codes += exact
                continue
            code, candidates = ConversionFunctions.currency_code(part, data)
            if code is not None:
                codes.append(code)
            elif candidates:
                ambiguous[part[:50]] = candidates
            elif not any(exact) and not ConversionFunctions.has_exact_name(words, data):
                unknown.append(part[:50])
            else:
                piece_codes, piece_unknown, piece_ambiguous = ConversionFunctions.target_pieces(words, exact, data)
                codes   += piece_codes
                unknown += piece_unknown
                ambiguous.update(piece_ambiguous)
        return list(dict.fromkeys(codes)), list(dict.fromkeys(unknown)), ambiguous



    def target_pieces(words: list[str], exact: list, data: list[Currency]) -> tuple[list[str], list[str], dict]:
        """(codes, unknown, ambiguous) of words in pieces: at each word the longest piece (up to MAX_NAME_WORDS words) that gives a currency
        or an ambiguous name, so 'swiss franc japanese yen' is CHF and JPY, and 'sudan pound' is SDG or SSP (not 'sudan' plus GBP)
        a word without a currency of its own (see exact: the code of each word, None if it has none) stays together with its neighbours
        without one ('EUR north korea': 'north korea' is unknown, not MKD via 'north' plus KRW via 'korea'),
        only a single such word between currencies is looked up on its own ('USD canada')"""
        codes, unknown, ambiguous = [], [], {}
        rest = [] # words in a row without a currency so far

        def add_rest():
            if len(rest) == 1:
                code, candidates = ConversionFunctions.currency_code(rest[0], data)
                if code is not None:
                    codes.append(code)
                elif candidates:
                    ambiguous[rest[0][:50]] = candidates
                else:
                    unknown.append(rest[0][:50])
            elif rest:
                unknown.append(' '.join(rest)[:50])
            rest.clear()

        i = 0
        while i < len(words):
            code, candidates, end = exact[i], [], i + 1 # the word on its own, unless a longer piece gives a currency
            for piece_end in range(min(len(words), i + MAX_NAME_WORDS), i + 1, -1):
                piece_code, piece_candidates = ConversionFunctions.currency_code(' '.join(words[i:piece_end]), data)
                if piece_code is None and not piece_candidates:
                    continue
                # an exact word keeps its own currency if the piece would cut into the next one ('pound south africa')
                if not (exact[i] and ConversionFunctions.cuts_next_piece(words, i, piece_end, piece_code, data)):
                    code, candidates, end = piece_code, piece_candidates, piece_end
                break
            if code is None and not candidates:
                rest.append(words[i])
            else:
                add_rest()
                if code is not None:
                    codes.append(code)
                else:
                    ambiguous[' '.join(words[i:end])[:50]] = candidates
            i = end
        add_rest()
        return codes, unknown, ambiguous



    def has_exact_name(words: list[str], data: list[Currency]) -> bool:
        """whether some words in a row are exactly the name of a currency, e.g. 'swiss franc' in 'swiss franc indian rupee'"""
        return any(ConversionFunctions.currency_code(' '.join(words[i:end]), data, fuzzy=False)[0] is not None
                   for i in range(len(words)) for end in range(i + 2, min(len(words), i + MAX_NAME_WORDS) + 1))



    def cuts_next_piece(words: list[str], i: int, piece_end: int, piece_code, data: list[Currency]) -> bool:
        """whether the piece words[i:piece_end] cuts into a currency of its own that starts after words[i],
        e.g. 'pound south africa': 'pound south' (South Sudanese Pound) would cut 'south africa' (ZAR), so 'pound' stays GBP,
        but in 'dollar canada' the piece and 'canada' are both CAD"""
        for end in range(min(len(words), i + 1 + MAX_NAME_WORDS), piece_end - 1, -1):
            code, _ = ConversionFunctions.currency_code(' '.join(words[i+1:end]), data)
            if code is not None:
                return code != piece_code
        return False



    def candidates_text(text: str, candidates: list[str], data: list[Currency]) -> str:
        """'Did you mean ...?' for an ambiguous currency"""
        names = {currency.code: currency.name for currency in data}
        listed = ', '.join(f"{code} ({names.get(code, '?')})" for code in candidates[:10]) + (", ..." if len(candidates) > 10 else "")
        return f"`{text.strip()[:50]}` could be several currencies. Did you mean {listed}? Use the code to choose one."



    async def convert_currency(ctx, value: float, currency_from: str, targets, data: list[Currency]) -> None:
        """targets: see target_currencies, None without 'to'/'in' (then USD, EUR, GBP and JPY)"""
        value  = value + 0.0 # -0 as 0, otherwise shown as -0.00
        rates  = {currency.code: currency.rate for currency in data}
        source = next(currency for currency in data if currency.code == currency_from)

        def amount(amount_value: float, code: str, given: bool = False) -> Decimal:
            """the amount as shown: whole numbers for currencies with small units (see WHOLE_NUMBER_RATE), otherwise 2 decimals
            the given amount is never rounded to a whole number (1.5 JPY), and amounts below 0.01 keep 2 significant digits (0.000064 USD)"""
            whole        = rates[code] >= WHOLE_NUMBER_RATE
            two_decimals = abs(half_up(amount_value, 2)) # decides by the 2 decimals, so 0.9986 JPY is 1 like 1.0014 JPY
            if whole and (amount_value == 0 or two_decimals >= 1) and (not given or float(f"{amount_value:.15g}").is_integer()):
                return half_up(amount_value)
            if amount_value == 0 or abs(amount_value) >= 0.01:
                return half_up(amount_value, 2)
            significant = -math.floor(math.log10(abs(amount_value))) + 1 # decimals for 2 significant digits
            return half_up(amount_value, significant).normalize() # without trailing zeros: 0.005, not 0.0050

        def text(shown_amount: Decimal) -> str:
            return f"{shown_amount:,f}".replace(",", "'")

        def conversion(code: str) -> str:
            return text(amount(value * rates[code] / source.rate, code))

        header = f"{source.name} currency conversion\n"
        if targets is None:
            codes, unknown, ambiguous = [code for code in ["USD", "EUR", "GBP", "JPY"] if code != currency_from and code in rates], [], {}
        else:
            codes, unknown, ambiguous = targets
            codes = [code for code in codes if code != currency_from] or codes # '100 EUR to €, $' without EUR, but '100 EUR to EUR' still works

        errors = [] # in backticks like the input in other messages, so markdown in it doesn't take effect
        for arg in unknown:
            if is_crypto(arg):
                errors.append(f" ...`{arg}` is not supported {utl_g.emoji('welp')}\n")
            else:
                errors.append(f" ...`{arg}` I do not know {utl_g.emoji('cover_eyes')}\n")
        for arg, candidates in ambiguous.items():
            errors.append(f" ...{ConversionFunctions.candidates_text(arg, candidates, data)}\n")

        async def send(message: str) -> None:
            """the message with as many whole error lines as fit into the 2000 character limit (a cut line could leave a backtick open),
            and without pings, in case a mention in the input still takes effect"""
            for line in errors:
                if len(message) + len(line) > 2000:
                    break
                message += line
            await ctx.send(message[:2000], allowed_mentions=discord.AllowedMentions.none())

        if len(codes) == 0:
            await send(header + "none of the given exchange currencies were recognised... :(\n")
            return

        # (with at most MAX_TARGET_WORDS targets the code block always fits, error lines beyond the 2000 character limit are left out)
        given   = amount(value, currency_from, given=True)
        verb    = "is" if abs(given) == 1 else "are" # by the amount as shown: 0.999 is 1.00, also -1.00
        lines   = [f"{text(given)} {currency_from} {verb} about..."] + [f"    {conversion(convert_to)} {convert_to}" for convert_to in codes]
        message = header + "```\n" + "\n".join(lines) + "\n```" + (f"as per {source.updated}" if source.updated else "")
        await send(message + "\n\n" if errors else message)



    async def supported_currencies(ctx) -> None:
        prefix = ctx.bot.prfx
        known_currencies = sorted(ConversionFunctions.load_exchangerates(), key=lambda currency: currency.code)

        if len(known_currencies) == 0:
            await ctx.send("Currency database is empty atm. Exchange rates are updated daily, please try again later.")
            return

        currency_text_list = [f"[**{currency.code}**](https://www.google.com/search?q=USD+to+{currency.code}) {currency.name}" for currency in known_currencies]

        content_list = utl_d.chunk_text(currency_text_list, 4096, ", ") # embed description limit
        for i, description in enumerate(content_list):
            embed = discord.Embed(title="Supported currencies" if i == 0 else "", description=description, color=0x000000)
            if i == len(content_list) - 1:
                embed.set_footer(text=f"Use e.g. '{prefix}con 100 USD to JPY' to convert currencies.")
            await ctx.send(embed=embed)



    #########################################################################################################
    ##                                             time                                                    ##
    #########################################################################################################


    async def convert_time(ctx, parsed: list) -> None:
        """value/unit pairs, e.g. [5.0, 'h', 30.0, 'min']"""
        total_seconds = 0
        total_months  = 0 # years and months, for the leap days (in months, as month values like 35 add up exactly, fractions of years don't)
        errors        = []
        for i in range(0, len(parsed), 2):
            pair = parsed[i:i+2]
            if len(pair) < 2 or not isinstance(pair[0], float) or not isinstance(pair[1], str):
                errors.append(shown(pair))
                continue
            value, unit = pair[0], compact(pair[1])
            if i > 0 and parsed[0] < 0:
                value = -abs(value) # the minus is for all values: -1h 30min
            if unit in YEAR_UNITS:
                total_months += value * 12
            elif unit in MONTH_UNITS:
                total_months += value
            elif unit in TIME_SECONDS:
                total_seconds += value * TIME_SECONDS[unit]
            else:
                errors.append(shown(pair))

        if len(errors) > 0: # the input cut, not the message, so the closing backtick stays (and no pings, e.g. @everyone in the input)
            await ctx.send(f"Error: Could not parse `{', '.join(errors)[:1800]}` value/unit tuple(s)...", allowed_mentions=discord.AllowedMentions.none())
            return

        # 365 days a year, plus a leap day per full 4 years of the total (so 12 months are 1 year, and 7 years 12 months are 8 years)
        # (the months rounded for the full 4 years, as e.g. 2.8 years 14.4 months add up to 47.99999999999999 months)
        total_seconds += total_months / 12 * 365 * DAY + int(half_up(total_months, 9) / 48) * DAY
        if abs(total_seconds) > MAX_VALUE: # (about 31 million years) above it the 15 significant digits don't keep the exact seconds for the lines below
            await ctx.send(f"Error: That number is too large for me. {utl_g.emoji('derpy')}")
            return

        # the lines below with the absolute value and the minus in front, as divmod doesn't work for negative values
        # each line by the value it shows, so 3599.6 sec (60min 0sec) also shows 1h 0min 0sec
        sign    = "-" if total_seconds < 0 else ""
        total   = abs(total_seconds)
        seconds = int(half_up(total))      # for the min and h lines
        minutes = int(half_up(total / 60)) # for the d line, rounded to whole minutes first, so it can't show 60min
        results = [f"{approx(total_seconds, 2)} sec"]
        if seconds >= 60:
            m, s = divmod(seconds, 60)
            results.append(f"{sign}{num(m)}min {s}sec")
        if seconds >= 3600:
            h, rest = divmod(seconds, 3600)
            m, s    = divmod(rest, 60)
            results.append(f"{sign}{num(h)}h {m}min {s}sec")
        if minutes >= 24 * 60:
            d, rest = divmod(minutes, 24 * 60)
            h, m    = divmod(rest, 60)
            results.append(f"{sign}{num(d)}d {h}h {m}min")
        if minutes >= 365 * 24 * 60:
            quad_year = (4 * 365 + 1) * DAY
            # as above: leap days only count from 4 years on
            years = 4 * total / quad_year if total >= quad_year else total / (365 * DAY)
            results.append(sign + counted(rounded(years, 1), "year", "years"))

        converted_time = "\n\n  or ".join(results)
        await ctx.send(f'Time conversion:\n```{shown(parsed).lower()[:1000]} is about {converted_time}```')



# units with their own conversion function (several result formats): (aliases, function(value, parsed values and units) -> message, more values allowed)
# (after the class, as the functions are defined in it; only feet can be followed by another value, the inches,
#  so only convert_feet uses the parsed values, the others have the parameter for the same call)
SPECIAL_UNITS = [
    (FEET_UNITS,  ConversionFunctions.convert_feet,  True),
    (METER_UNITS, ConversionFunctions.convert_meter, False),
    (CM_UNITS,    ConversionFunctions.convert_cm,    False),
    (LITER_UNITS, ConversionFunctions.convert_liter, False),
    (USGAL_UNITS, ConversionFunctions.convert_usgal, False),
    (UKGAL_UNITS, ConversionFunctions.convert_ukgal, False),
    (CUP_UNITS,   ConversionFunctions.convert_cup,   False),
    (SQM_UNITS,   ConversionFunctions.convert_sqm,   False),
]

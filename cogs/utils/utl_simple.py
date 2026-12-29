import os
import time

from datetime import datetime, timezone

# unicode emoji check (optional emoji package, without it no text counts as unicode emoji)
try:
    from emoji import is_emoji
except ImportError:
    try:
        from emoji import UNICODE_EMOJI # emoji package < 2.0
        def is_emoji(s: str) -> bool:
            return s in UNICODE_EMOJI['en']
    except ImportError:
        def is_emoji(s: str) -> bool:
            return False



ON_ARGS  = ["on", "true", "t", "yes", "y", "enable", "enabled"]
OFF_ARGS = ["off", "false", "f", "no", "n", "disable", "disabled"]



class SimpleUtils():

    # CONSOLE OUTPUT: log for what always shows (commands, events, scrobble updates), error for errors worth checking later (always shown), debug for everything else (only with 'debug = on' in .env)
    # with 'log_period' in .env, start_discordbot.sh writes the console output into log files in logs/

    def log(*args) -> None:
        print(datetime.now().strftime('%Y-%m-%d %H:%M:%S'), *args)



    def error(*args) -> None:
        """errors worth checking later (e.g. tracebacks of command errors): always shown, also without debug on, so they end up in the log files"""
        SimpleUtils.log(*args)



    def debug_enabled() -> bool:
        """read on every call: the .env file is only loaded after the modules are imported"""
        return (os.getenv("debug") or "").strip().lower() in ["on", "true", "yes", "1"]



    def debug(*args) -> None:
        if SimpleUtils.debug_enabled():
            SimpleUtils.log(*args)



    def force_integer(s) -> int:
        """integer value (int() also accepts surrounding spaces), 0 if there is none"""
        try:
            return int(s)
        except (TypeError, ValueError, OverflowError):
            return 0



    def bounded_integer(value: str, minimum: int, maximum: int):
        """positive number argument within bounds ('min' and 'max' allowed), None if invalid"""
        if value == "max":
            return maximum
        if value == "min":
            return minimum
        number = SimpleUtils.force_integer(value)
        if number <= 0:
            return None
        return min(max(number, minimum), maximum)



    def alphanum(s) -> str:
        """lower case letters and digits only (for comparing names regardless of spaces, punctuation and case)"""
        return ''.join(c for c in str(s).lower() if c.isalnum())



    def shorten(text, max_length: int) -> str:
        """text cut to max_length characters (ending with '...' if it was cut)"""
        text = str(text)
        if len(text) <= max_length:
            return text
        return text[:max_length-3] + "..." if max_length > 3 else text[:max_length]



    def fit_lines(lines: list[str], room: int) -> tuple[str, int]:
        """(the first lines that fit into room characters, each with a line break, their number): whole lines only, e.g. for an embed field"""
        body, count = "", 0
        for line in lines:
            if len(body) + len(line) >= room:
                break
            body  += line + "\n"
            count += 1
        return body, count



    def shortnum(value) -> str:
        """1234567 -> 1.2M"""
        try:
            num = int(str(value).replace(",", "").strip())
        except ValueError:
            return str(value)
        if num < 1000:
            return str(num)
        for limit, suffix in [(1000, "K"), (1000**2, "M"), (1000**3, "B"), (1000**4, "T")]:
            value = round(num / limit, 1)
            if value < 1000 or suffix == "T": # (rounded: 999950 is 1M, not 1000K)
                return f"{value:.1f}".removesuffix(".0") + suffix



    def ordinal(n: int) -> str:
        """1 -> 1st, 12 -> 12th, 22 -> 22nd"""
        if 10 <= n % 100 <= 20:
            return f"{n}th"
        suffix = {1: 'st', 2: 'nd', 3: 'rd'}.get(n % 10, 'th')
        return f"{n}{suffix}"



    def on_off_from_bool(b: bool) -> str:
        return "on" if b else "off"



    def on_off_arg(text: str):
        """True/False for an on/off argument of a command, None for anything else"""
        text = text.lower().replace("`", "").replace("'", "").strip()
        return True if text in ON_ARGS else False if text in OFF_ARGS else None



    def on_off_to_bool(s: str) -> bool:
        """False for off/no/false/0/disable(d), True for anything else"""
        return s.lower().strip() not in ["off", "no", "false", "0", "disable", "disabled"]



    def represents_integer(s) -> bool:
        """whether the string is an integer: digits only, optionally with sign (stricter than int(), which also accepts spaces and '1_000')"""
        s = str(s)
        s = s[1:] if s[:1] in ["-", "+"] else s
        return s != "" and all(c in "0123456789" for c in s)



    def user_id(arg: str, plain: bool = True):
        """user ID from a mention (<@123> or <@!123>) or, if plain, from a bare ID, None otherwise"""
        arg = str(arg).strip()
        if arg.startswith("<@") and not arg.startswith("<@&") and arg.endswith(">"):
            arg = arg[2:-1].removeprefix("!")
        elif not plain:
            return None
        if arg.isdecimal() and 4194303 < int(arg) < 2**63: # smallest possible snowflake, largest number the databases can save
            return int(arg)
        return None



    def jaro_winkler(a: str, b: str) -> float:
        """Jaro-Winkler similarity of two strings: 1 for equal strings, 0 for nothing in common (common prefix of up to 4 characters weighted with 0.1)"""
        if a == b:
            return 1.0
        la, lb = len(a), len(b)
        if la == 0 or lb == 0:
            return 0.0
        window = max(max(la, lb) // 2 - 1, 0)
        b_used = [False] * lb
        a_matches = []
        for i, char in enumerate(a):
            end = min(lb, i + window + 1)
            j = b.find(char, max(0, i - window), end)
            while j != -1 and b_used[j]:
                j = b.find(char, j + 1, end)
            if j != -1:
                b_used[j] = True
                a_matches.append(char)
        m = len(a_matches)
        if m == 0:
            return 0.0
        b_matches = [char for char, used in zip(b, b_used) if used]
        transpositions = sum(x != y for x, y in zip(a_matches, b_matches)) / 2
        jaro = (m / la + m / lb + (m - transpositions) / m) / 3
        prefix = 0
        for x, y in zip(a[:4], b[:4]):
            if x != y:
                break
            prefix += 1
        return jaro + prefix * 0.1 * (1 - jaro)



    def jaro_winkler_bound(la: int, lb: int) -> float:
        """highest possible Jaro-Winkler similarity of strings with these lengths (to skip candidates quickly)"""
        if la == 0 or lb == 0:
            return 0.0
        short = min(la, lb)
        jaro  = (short / la + short / lb + 1) / 3
        return jaro + min(4, short) * 0.1 * (1 - jaro)



    def utcnow() -> int:
        return int(time.time())



    def utcnow_deciseconds() -> int:
        return int(time.time() * 10)



    def utcnow_string() -> str:
        return datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M:%S')

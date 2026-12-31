import functools
import re
import unicodedata

from cogs.utils.utl_simple import SimpleUtils as utl_s

# Latin letters -> plain ASCII letters, by rule instead of a hand-made list (the name keys of fm.db are made with it: a rule that changed would
# change stored keys, so it covers all Latin letters at once and stays as it is; tests in test_utils.py pin it):
# 1. the fixed table below (letters without a decomposition that are their own letter, ligatures)
# 2. letters with diacritics: the Unicode decomposition without its marks (Ă, Ż, Ő, Ș, Vietnamese, ...), also fullwidth and mathematical
#    letters and digits (Ｅ, 𝐀 -> E, A); what the decomposition gives goes through these rules again (Ǿ -> Ø -> O, Ǽ -> Æ -> AE)
# 3. letters with a stroke, hook or bar and small capitals: the letter of their Unicode name ('LATIN CAPITAL LETTER D WITH HOOK' -> D);
#    turned, reversed and phonetic letters (ɐ, ʌ, ʃ) are letters of their own and stay
# other scripts (Cyrillic, Greek, Japanese, Korean, ...) stay as they are: their decompositions would merge different letters (が -> か)
LETTER_TABLE = {
    "Æ": "AE", "Œ": "OE", "ẞ": "SS", "Ø": "O", "Ł": "L", "Ð": "D", "Đ": "D", "Þ": "TH", "Ħ": "H", "Ŧ": "T", "Ŋ": "N", "Ŀ": "L",
    "Ə": "E", "Ǝ": "E", "Ɛ": "E", "Ɔ": "O", "Ʒ": "Z", "Ɣ": "G", "Ɩ": "I", "Ʊ": "U", "Ʋ": "V", "Ƿ": "W", "Ȝ": "Y", "Ȣ": "OU",
    "ı": "I", "ĸ": "K", "ß": "SS",
    "Ʀ": "R", # (Yr: the upper case of the small capital ʀ, so 'ᴅᴀʀᴋ' -> DARK)
}
NAMED_LETTER = re.compile(r"LATIN (?:CAPITAL |SMALL |SMALL CAPITAL )?LETTER (?:SMALL CAPITAL |AFRICAN )?([A-Z]{1,2})(?: WITH .*)?") # (also small capitals: ᴅ -> D)
OTHER_LETTER_SCRIPTS = ("FULLWIDTH LATIN ", "FULLWIDTH DIGIT ", "MATHEMATICAL ")



@functools.lru_cache(maxsize=None)
def plain_letter(c: str) -> str:
    """plain form of one character by the rules above (unchanged if they don't apply)"""
    if c.isascii():
        return c
    # lower case letters that have an upper case form stay lower case (é -> e, þ -> th), all others give upper case like the keys (ẖ, which has none, -> H)
    cased = str.lower if c.upper() != c else str.upper
    found = LETTER_TABLE.get(c) or LETTER_TABLE.get(c.upper())
    if found:
        return cased(found)
    name = unicodedata.name(c, "")
    if "LATIN" not in name and not name.startswith(OTHER_LETTER_SCRIPTS):
        return c
    if not c.isalnum():
        return c
    parts = [x for x in unicodedata.normalize("NFKD", c) if not unicodedata.combining(x) and x.isalnum()]
    if parts and parts != [c]:
        result = "".join(plain_letter(x) for x in parts)
    else:
        found  = NAMED_LETTER.fullmatch(name)
        result = found.group(1) if found else c
    if not result.isascii():
        return c
    return cased(result)

# backticks and all kinds of quotation marks -> simple apostrophe
QUOTES = str.maketrans(dict.fromkeys('`"´‘’“”', "'"))

# text Discord would format: __underline__, _italic_ (the closing _ not before a letter, digit or _), *italic* and **bold**, ~~strikethrough~~, ||spoiler||
LINK_FORMATTING = re.compile(r"__.+__|_(?:__|[^_])+_(?![A-Za-z0-9_])|\*.+\*|~~.+~~|\|\|.+\|\|")



class TransformationUtils():

    def diacritic_uppercase_translation(old_string: str) -> str:
        """Latin letters with diacritics (and the other rules of plain_letter) as plain letters: 'ÐÖĐ ŻÜŁ Ｅ' -> 'DOD ZUL E'"""
        if old_string.isascii():
            return old_string
        return "".join(map(plain_letter, old_string))



    def has_other_script(text: str) -> bool:
        """whether there are letters that aren't Latin ones (Cyrillic, Japanese, ...); º, ª and modifier letters (ʻ) don't count"""
        if text.isascii():
            return False
        return any(c.isalpha() and c not in "ºª" and not unicodedata.name(c, "").startswith(("LATIN", "MODIFIER LETTER")) for c in text)



    def remove_role_mentions(text: str, guild=None) -> str:
        """swaps role pings for plain text (role names if the server is given)"""
        def replace(match):
            if guild is None:
                return "@disabled_rolemention"
            role = guild.get_role(int(match.group(1)))
            if role is None:
                return "@invalid_role"
            return "@" + utl_s.shorten(str(role.name), 50)

        return re.sub(r'<@&(\d+)>', replace, text)



    def clean_text(s) -> str:
        """replaces backticks and all kinds of quotation marks with simple apostrophes"""
        return str(s).translate(QUOTES)



    def clean_text_escape_markdown(s) -> str:
        """clean_text + escapes markdown: bold/italic, underline, headings/subtext, strikethrough, spoilers, link brackets and quotes at line starts
        (backslashes stay as they are, e.g. for a later \\n -> line break)"""
        text = TransformationUtils.clean_text(s)
        for char in ["*", "_", "#", "~", "|", "[", "]"]:
            text = text.replace(char, "\\" + char)
        return re.sub(r"(^|\n)>", r"\1\\>", text)



    def escape_link_text(s) -> str:
        """clean_text_escape_markdown for the text of a masked link [text](url), where Discord shows the backslashes: only what would break is escaped,
        markdown signs if there is a complete pair (LINK_FORMATTING), brackets if they aren't balanced ('Song [Live]' stays as it is).
        Only for link texts: Discord parses them on their own, elsewhere a sign left as it is could pair with one in the text around it
        (e.g. a URL or an emoji name after it)"""
        text = TransformationUtils.clean_text(s)
        if LINK_FORMATTING.search(text):
            text = re.sub(r"([*_~|])", r"\\\1", text)
        if re.search(r"[\[\]]", re.sub(r"\[[^\[\]]*\]", "", text)):
            text = re.sub(r"([\[\]])", r"\\\1", text)
        return text

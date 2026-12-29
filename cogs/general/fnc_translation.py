import asyncio
import discord
import inspect
import re
import requests
import sqlite3

from discord.ext import commands

from cogs.utils.utl_discord import DiscordUtils as utl_d
from cogs.utils.utl_general import GeneralUtils as utl_g
from cogs.utils.utl_simple  import SimpleUtils  as utl_s

try:
    from googletrans import Translator
    googletrans_enabled = True
except Exception:
    utl_s.debug("Not importing Google Translator library")
    googletrans_enabled = False



LANGUAGES_NAME_DICT = {
    "afrikaans": 'af', "albanian": 'sq', "amharic": 'am', 'arabic': 'ar', 'armenian': 'hy', 'azerbaijani': 'az', 'basque': 'eu',
    'belarusian': 'be', 'bengali': 'bn', 'bosnian': 'bs', 'bulgarian': 'bg', 'catalan': 'ca', 'cebuano': 'ceb', 'chichewa': 'ny',
    'chinese': 'zh-cn', 'simpchinese': 'zh-cn', 'tradchinese': 'zh-tw', 'taiwanese': 'zh-tw', 'corsican': 'co', 'croatian': 'hr',
    'czech': 'cs', 'danish': 'da', 'dutch': 'nl', 'english': 'en', 'esperanto': 'eo', 'estonian': 'et', 'filipino': 'tl',
    'finnish': 'fi', 'french': 'fr', 'frisian': 'fy', 'galician': 'gl', 'georgian': 'ka', 'german': 'de', 'greek': 'el',
    'gujarati': 'gu', 'haitian': 'ht', 'hausa': 'ha', 'hawaiian': 'haw', 'hebrew': 'he', 'hindi': 'hi',
    'hmong': 'hmn', 'hungarian': 'hu', 'icelandic': 'is', 'igbo': 'ig', 'indonesian': 'id', 'irish': 'ga', 'italian': 'it',
    'japanese': 'ja', 'javanese': 'jw', 'kannada': 'kn', 'kazakh': 'kk', 'khmer': 'km', 'korean': 'ko', 'kurdish': 'ku',
    'kurmanji': 'ku', 'kyrgyz': 'ky', 'lao': 'lo', 'latin': 'la', 'latvian': 'lv', 'lithuanian': 'lt', 'luxembourgish': 'lb',
    'macedonian': 'mk', 'malagasy': 'mg', 'malay': 'ms', 'malayalam': 'ml', 'maltese': 'mt', 'maori': 'mi', 'marathi': 'mr',
    'mongolian': 'mn', 'myanmar': 'my', 'burmese': 'my', 'nepali': 'ne', 'norwegian': 'no', 'odia': 'or', 'pashto': 'ps',
    'persian': 'fa', 'polish': 'pl', 'portuguese': 'pt', 'punjabi': 'pa', 'romanian': 'ro', 'russian': 'ru', 'samoan': 'sm',
    'scottish': 'gd', 'serbian': 'sr', 'sesotho': 'st', 'shona': 'sn', 'sindhi': 'sd', 'sinhala': 'si', 'slovak': 'sk',
    'slovenian': 'sl', 'somali': 'so', 'spanish': 'es', 'sundanese': 'su', 'swahili': 'sw', 'swedish': 'sv', 'tajik': 'tg',
    'tamil': 'ta', 'telugu': 'te', 'thai': 'th', 'turkish': 'tr', 'ukrainian': 'uk', 'urdu': 'ur', 'uyghur': 'ug', 'uzbek': 'uz',
    'vietnamese': 'vi', 'welsh': 'cy', 'xhosa': 'xh', 'yiddish': 'yi', 'yoruba': 'yo', 'zulu': 'zu',
}

LANGUAGES_FLAG_DICT = {
    "🇮🇳": 'hi', "🇦🇷": 'es', "🇦🇺": 'en', "🇧🇩": 'bn', "🇧🇷": 'pt', "🇨🇦": 'en', "🇨🇳": 'zh-cn', "🇨🇿": 'cs', "🇭🇷": 'hr',
    "🇵🇱": 'pl', "🇷🇴": 'ro', "🇷🇺": 'ru', "🇸🇰": 'sk', "🇹🇷": 'tr', "🇬🇧": 'en', "🇺🇸": 'en', "🇫🇷": 'fr', "🇩🇪": 'de',
    "🇪🇸": 'es', "🇳🇱": 'nl', "🇮🇹": 'it', "🇮🇪": 'ga', "🇵🇹": 'pt', "🇳🇵": 'ne', "🇷🇸": 'sr', "🇺🇦": 'uk', "🇻🇳": 'vi',
    "🇮🇩": 'id', "🇵🇭": 'tl', "🇯🇵": 'ja', "🇭🇺": 'hu', "🇮🇸": 'is', "🇫🇮": 'fi', "🇪🇪": 'et', "🇧🇬": 'bg', "🇮🇱": 'he',
    "🇰🇷": 'ko', "🇱🇻": 'lv', "🇱🇺": 'lb', "🇺🇿": 'uz', "🇸🇦": 'ar', "🇿🇦": 'af',
}

LANGUAGES_EXTRA_DICT = {"ch": 'zh-cn', "zh": 'zh-cn', "jp": 'ja', "gr": 'el'}

LANGUAGES_ALL_DICT = {**LANGUAGES_NAME_DICT, **LANGUAGES_FLAG_DICT, **LANGUAGES_EXTRA_DICT}

LIBRE_CODES = {"zh-cn": "zh", "zh-tw": "zt", "iw": "he", "jw": "jv", "no": "nb"} # LibreTranslate uses partly other codes than GoogleTranslate

WRONG_PACKAGE_MSG = '`An error occurred:` Probably wrong googletranslate package.\nHost should try```pip uninstall googletrans```and then```pip install "googletrans>=4.0.2"```in console.'



class TranslationFunctions():

    #########################################################################################################
    ##                                            helper                                                   ##
    #########################################################################################################


    def check_googletrans_enabled(ctx) -> bool:
        if not googletrans_enabled:
            raise commands.CheckFailure("This functionality is turned off.")
        return True



    def split_words(text: str, n: int) -> tuple[list[str], str]:
        """splits off the first n words, the rest keeps its line breaks"""
        words = []
        rest  = text.strip()
        for _ in range(n):
            if rest == "":
                break
            match = re.match(r'(\S+)\s*(.*)', rest, re.S)
            words.append(match.group(1))
            rest  = match.group(2)
        return words, rest



    def language_code(language: str) -> str:
        """language code for given code/name/flag or None"""
        language = language.lower()
        if language in LANGUAGES_ALL_DICT.values():
            return language
        return LANGUAGES_ALL_DICT.get(language, None)



    def from_to_languages(text: str):
        """(source code, target code, text) for 'from <language> to <language> <text>', None otherwise"""
        words, rest = TranslationFunctions.split_words(text, 4)
        if len(words) < 4 or rest == "" or words[0].lower() != "from" or words[2].lower() != "to":
            return None
        source = TranslationFunctions.language_code(words[1])
        target = TranslationFunctions.language_code(words[3])
        if source is None or target is None:
            return None
        return source, target, rest



    async def google_call(function, *args, **kwargs):
        """googletrans 3.x is synchronous, 4.x asynchronous"""
        result = function(*args, **kwargs)
        if inspect.isawaitable(result):
            result = await result
        return result



    async def google_translate_text(translator, text: str, dest: str, src: str = None) -> str:
        if "\n" not in text:
            return (await TranslationFunctions.google_call(translator.translate, text, src=src or "auto", dest=dest)).text

        # translate paragraphs separately
        paragraphs = [p for p in text.split("\n") if p.strip() != ""]
        translated = [(await TranslationFunctions.google_call(translator.translate, p, src=src or "auto", dest=dest)).text for p in paragraphs]
        return "\n\n".join(translated).strip() or "<empty message>"



    #########################################################################################################
    ##                                           translate                                                 ##
    #########################################################################################################


    async def translate(ctx, text: str, extra_info: bool) -> None:
        """GoogleTranslate, LibreTranslate if it fails (or the googletrans package isn't installed)"""
        if text.strip() == "":
            await ctx.send('Needs arguments. First argument needs to be language code, everything after will be translated.')
            return

        if googletrans_enabled:
            try:
                await TranslationFunctions.google_translate(ctx, text, extra_info)
                return
            except Exception as e:
                utl_s.debug(f"GoogleTranslate failed, using LibreTranslate instead: {e}")
                if str(e).strip() == "'NoneType' object has no attribute 'group'":
                    utl_s.debug(WRONG_PACKAGE_MSG)

        await TranslationFunctions.libre_translate(ctx, text, extra_info)



    async def google_translate(ctx, text: str, extra_info: bool) -> None:
        """raises if the translation fails"""
        async with ctx.typing():
            translator = Translator(raise_exception=True) # (otherwise a refused request returns the untranslated text as "en" with confidence 1)
            from_to    = TranslationFunctions.from_to_languages(text)

            if from_to is not None:
                # A FROM LANGUAGE SELECTED
                from_language, to_language, rest = from_to
                msg_translated = await TranslationFunctions.google_translate_text(translator, rest, to_language, from_language)

                responsetext  = f"`[From: {from_language}, To: {to_language}]`\n"
                responsetext += f'`Translation result:` {msg_translated}'
                await utl_d.safe_reply(ctx, responsetext[:2000])
                return

            # NO FROM LANGUAGE SELECTED
            words, msg_to_translate = TranslationFunctions.split_words(text, 1)
            given_language          = words[0].lower()

            if msg_to_translate == "" and given_language in ["languages", "language"]:
                await TranslationFunctions.show_language_list(ctx)
                return

            target_language = TranslationFunctions.language_code(given_language)
            if target_language is None:
                # default language: English
                target_language  = "en"
                msg_to_translate = text.strip()

            if msg_to_translate.strip() == "":
                await ctx.send(utl_g.emoji("think") or "?")
                return

            # language detection is an extra API call: only for the info, or to translate all paragraphs from the same language
            detection = None
            if extra_info or "\n" in msg_to_translate:
                detection = await TranslationFunctions.google_call(translator.detect, msg_to_translate)
            # (several or unknown detected languages: googletrans only accepts one it knows, so each paragraph is detected on its own)
            source_language = TranslationFunctions.language_code(detection.lang) if detection and isinstance(detection.lang, str) else None
            msg_translated  = await TranslationFunctions.google_translate_text(translator, msg_to_translate, target_language, source_language)

            if extra_info:
                responsetext  = f"`[Lang.: {detection.lang}, Conf.={detection.confidence}]`\n"
                responsetext += f'`Google Translation result:` {msg_translated}'
            else:
                responsetext  = f'`Translation result:` {msg_translated}'

            await utl_d.safe_reply(ctx, responsetext[:2000])



    def libre_get(mirror: str, language: str, query: str, source: str = "auto") -> dict:
        """raises if the mirror doesn't return a translation"""
        target   = TranslationFunctions.language_code(language)
        payload  = {'q': query, 'source': LIBRE_CODES.get(source, source), 'target': LIBRE_CODES.get(target, target), 'format': 'text'}
        response = requests.post(f"https://{mirror}/translate", data=payload, timeout=4)
        rjson    = response.json()
        if "translatedText" not in rjson:
            raise ValueError(rjson.get("error", "no translation in the response"))
        return rjson



    async def libre_translate(ctx, text: str, extra_info: bool) -> None:
        """https://github.com/LibreTranslate/LibreTranslate?tab=readme-ov-file#mirrors"""
        if text.strip() == "":
            await ctx.send("Command needs target language and words to translate as arguments.")
            return

        async with ctx.typing():
            source  = "auto"
            from_to = TranslationFunctions.from_to_languages(text)
            if from_to is not None:
                # a from language selected (as with google translate)
                source, language, query = from_to
            else:
                words, query = TranslationFunctions.split_words(text, 1)
                language     = words[0]
                if TranslationFunctions.language_code(language) is None:
                    # default language: English
                    language = "en"
                    query    = text.strip()

            if query == "":
                await ctx.send(utl_g.emoji("think") or "?")
                return

            conB = sqlite3.connect('databases/botsettings.db')
            curB = conB.cursor()
            mirror_list = [item[0] for item in curB.execute("SELECT url FROM mirrors WHERE service = ? ORDER BY priority", ("libre translate",)).fetchall()]

            # fetch from mirrors
            working = None
            failed  = []
            rjson   = None
            for mirror in mirror_list:
                try:
                    rjson           = await asyncio.to_thread(TranslationFunctions.libre_get, mirror, language, query, source)
                    translated_text = rjson['translatedText']
                    working         = mirror
                    break
                except Exception as e:
                    utl_s.debug(f"Error with libre translate mirror {mirror}: {e}")
                    failed.append(mirror)

            if working is None:
                emoji = utl_g.emoji("disappointed")
                await ctx.send(f"None of the LibreTranslate mirrors could translate this {emoji}\n(Either they don't support this language or they are down at the moment, then try again later.)")
                return

            # reorder: working mirror first, untried ones next, failed ones last
            try:
                untried = [mirror for mirror in mirror_list if mirror != working and mirror not in failed]
                for priority, mirror in enumerate([working] + untried + failed, start=1):
                    curB.execute("UPDATE mirrors SET priority = ? WHERE service = ? AND url = ?", (priority, "libre translate", mirror))
                conB.commit()
            except Exception as e:
                utl_s.debug("Warning:", e)

            # send
            if from_to is not None:
                responsetext      = f"`[From: {source}, To: {TranslationFunctions.language_code(language)}]`\n"
                responsetext     += f'`Translation result:` {translated_text}'
            elif extra_info:
                detected          = rjson.get('detectedLanguage', {}) or {}
                original_language = detected.get('language', "?")
                confidence        = detected.get('confidence', None)
                confidence_text   = round(confidence / 100, 2) if isinstance(confidence, (int, float)) else "?"
                responsetext      = f"`[Lang.: {original_language}, Conf.={confidence_text}]`\n"
                responsetext     += f'`Libre Translation result:` {translated_text}'
            else:
                responsetext      = f'`Translation result:` {translated_text}'

            await utl_d.safe_reply(ctx, responsetext[:2000])



    async def show_language_list(ctx) -> None:
        reverse_names = {}
        for name, code in LANGUAGES_NAME_DICT.items():
            reverse_names.setdefault(code, name) # the first name, e.g. 'chinese' rather than the alias 'simpchinese'
        response_text = ', '.join(f"`{lang}`: {reverse_names.get(lang, '?')}" for lang in sorted(set(LANGUAGES_ALL_DICT.values())))

        embed = discord.Embed(title="**Supported translation languages**", description=response_text[:4000], color=0x000000)
        embed.set_footer(text=f"use with command {ctx.bot.prfx}tr or {ctx.bot.prfx}trx")
        await ctx.send(embed=embed)

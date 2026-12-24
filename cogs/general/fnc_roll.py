import math
import random
import re
import traceback
from fractions import Fraction

from cogs.userown.fnc_memo  import MemoFunctions        as fnc_m
from cogs.utils.utl_general import GeneralUtils         as utl_g
from cogs.utils.utl_simple  import SimpleUtils          as utl_s



BACKLOG_ALL     = ['bl','backlog','memo']
BACKLOG_INCLUDE = ['blc','backlogcat','backlogcats','backlogcategory','blcat','blcats'] # as the blc command aliases
BACKLOG_EXCLUDE = ['blx','backlogwithout']

FUNCTIONS       = {"floor": math.floor, "ceil": math.ceil, "round": lambda x: x if isinstance(x, int) else math.floor(x + 0.5), "abs": abs} # (round: .5 always up)
DICE_START      = rf"(?:[\s0-9+\-*/%.(){{}},−–—×]|\[[^\]]*\]|{'|'.join(FUNCTIONS)})*d(?:[0-9(-]|f(?:[cdfkrsu!<>=]|[^a-z]|$))" # a formula has a dice term before any other letters, e.g. 'd20', '(1d8+3)*2', '{5, 1d6}k1', '4dF'
PHONE_SYMBOLS   = str.maketrans({"−": "-", "–": "-", "—": "-", "×": "*"}) # (from phone keyboards and autocorrect)
COMPARE_OP      = r"(?:[<>]=?|=)"
COMPARISON      = rf"{COMPARE_OP}?-?[0-9]+"
MODIFIER_LABEL  = rf"(?:(?:!!|!p|!)(?:{COMPARISON})?|(?:kh|kl|dh|dl|k|d)[0-9]+|(?:ro|r|cs|cf|f){COMPARISON}|{COMPARE_OP}-?[0-9]+)+" # labels like 'k3' or '> 10' are probably modifiers typed with a space
DICE_LABEL      = r"[0-9]*d(?:[0-9]+|f)\S*" # labels like '1d6' or 'dF' are probably dice typed without '+'
INTEGER         = re.compile(r"[0-9]+")
SIGNED_INTEGER  = re.compile(r"[+-]?[0-9]+")
NUMBER          = re.compile(r"[0-9]+(?:\.[0-9]+)?")
MODIFIERS       = {"dh": (False, False, "drop {} highest"), "kl": (False, True, "keep {} lowest"), "dl": (True, False, "drop {} lowest"),
                   "kh": (True, True, "keep {} highest"), "d": (True, False, "drop {} lowest"), "k": (True, True, "keep {} highest")} # -> (keeps the highest, names the kept ones, description)
EXPLODE_TEXT    = {"!": "exploding", "!!": "compounding", "!p": "penetrating"}
COMPARE_TEXT    = {"=": "", ">": "≥", "<": "≤"}
MAX_DICE        = 10000   # dice rolled in one formula (explosions included)
MAX_ROLLS       = 30000   # dice rolled in one formula with explosions and rerolls
MAX_REPEATS     = 100     # explosions or rerolls of a single die
MAX_CLAUSES     = 10      # reroll and crit/fumble modifiers of a dice roll (each is checked for every die)
MAX_NUMBER      = 10**300
RESPONSE_LIMIT  = 1950    # roll message length the lines are cut to
MESSAGE_LIMIT   = 2000    # (Discord's)

USAGE_TEXT      = ('Error: Argument can be one of the following things:\nan integer > 1\na list of options separated by semicolons (or commas)\n'
                   '`bl` or `blc <category>` or `blx <category>` (with category names separated by spaces or commas)\n'
                   'a dice formula like `2d20k1+5`, `4d6!`, `8d6r<2`, `10d10>7f1`, `4dF`, `(1d8+3)*2` or `{1d6!, 1d6!}k1`, optionally followed by a label, e.g. `1d20+5 Initiative`.')



class FormulaHint(ValueError):
    """mistake in a formula that is clearly meant as one (rolled as an error, not chosen from as an option, e.g. '4d6 k3, Strength')"""



class DiceParser():
    """reads a dice formula, e.g. '(1d8+3)*2 + {4d6+2d8}k3[fire] Initiative', into a tree of nodes and a trailing label
    nodes: num, paren, neg, func, op (+ - * / % **), dice (NdX with modifiers) and group ({...} with modifiers)"""

    def __init__(self, text: str):
        self.text        = text
        self.low         = ''.join(char.lower() if len(char.lower()) == 1 else char for char in text).translate(PHONE_SYMBOLS) # (same positions as text)
        self.pos         = 0
        self.last_roll   = None # dice or group node, gets the next [label]
        self.has_dice    = False
        self.number_text = None # (of the latest number, as written)



    def error(self, message: str = "syntax error", at: int = None):
        """at: position to point at (default: the current one)"""
        if at is not None:
            self.pos = at
        rest = self.text[self.pos:self.pos+15].replace("`", "'")
        raise ValueError(f"{message} at `{rest}`" if rest.strip() else f"{message} at the end")



    def peek(self, *options: str):
        """first option the text continues with (longer options need to come first), None if none fits"""
        for option in options:
            if self.low.startswith(option, self.pos):
                return option
        return None



    def eat(self, *options: str):
        option = self.peek(*options)
        if option is not None:
            self.pos += len(option)
        return option



    def expect(self, token: str) -> None:
        self.skip_spaces()
        if not self.eat(token):
            self.error(f"missing `{token}`")



    def skip_spaces(self) -> None:
        while self.pos < len(self.low) and self.low[self.pos].isspace():
            self.pos += 1



    def integer(self, signed: bool = False):
        match = (SIGNED_INTEGER if signed else INTEGER).match(self.low, self.pos)
        if match is None:
            return None
        self.pos = match.end()
        return int(match.group())



    def number(self):
        match = NUMBER.match(self.low, self.pos)
        if match is None:
            return None
        self.pos, self.number_text = match.end(), match.group()
        return float(match.group()) if "." in match.group() else int(match.group())



    def compare_point(self, negative: bool = False):
        """(op, value) for e.g. '>3' (at least 3), '<2' (at most 2), '=4' or just '4', None if there is none
        negative: '-1' without op is allowed (Fate dice), otherwise a sign without op belongs to the formula, e.g. bonus in '1d6!+2'"""
        op = self.eat(">=", "<=", ">", "<", "=")
        if op is None and negative and re.match(r"-[0-9]", self.low[self.pos:self.pos+2]):
            value = self.integer(signed=True)
        else:
            value = self.integer(signed=(op is not None))
        if value is None:
            if op is not None:
                self.error("comparison needs a number")
            return None
        return (op[0] if op else "=", value)



    def label(self) -> str:
        """text in square brackets"""
        self.eat("[")
        end = self.text.find("]", self.pos)
        if end < 0:
            self.error("label is missing its `]`")
        text, self.pos = self.text[self.pos:end].strip(), end + 1
        return text



    def parse(self) -> tuple[dict, str, str]:
        """-> (tree, formula text, trailing label)"""
        tree = self.expression()
        end  = self.pos

        # anything after the formula is a label: separated by a space or by a backslash
        self.skip_spaces()
        more     = self.pos < len(self.text)
        explicit = more and self.eat("\\") is not None
        if more and not explicit and self.pos == end:
            self.error()
        formula  = self.text[:end].strip()
        trailing = self.text[self.pos:].strip()
        if not self.has_dice:
            if re.fullmatch(r"[0-9]+", formula) and re.match(r"d(?:[0-9]|f)", trailing.lower()):
                raise FormulaHint(f"write the number of dice without a space, e.g. `{RollFunctions.code_text(formula + trailing.split()[0], 100)}`") # e.g. '2 d6'
            raise ValueError("no valid roll found")

        if not explicit and self.low[self.pos:self.pos+1] in ("-", "+"):
            trailing = self.text[self.pos + 1:].strip() # e.g. '1d20 - Stealth'
        if not explicit:
            self.check_label(tree, formula, trailing)
        return tree, formula, trailing



    def check_label(self, tree: dict, formula: str, label: str) -> None:
        """errors for labels that probably start with a part of the formula typed with a space, with a suggestion that works"""
        match = re.match(rf"({COMPARE_OP}\s*-?[0-9]+|\S+)\s*(.*)", label, re.DOTALL) # (first word, '> 10' counts as one)
        if match is None or match.group(1) == "<3":
            return # (no label, or a heart: '1d20 <3 friends')
        word = match.group(1).rstrip(",;") # (without a separator after it, e.g. '4d6 k3, Strength')
        if word == "":
            return
        token    = word.lower().replace(" ", "")
        roll_end = DiceParser.ends_with_roll(tree) # (modifiers only work right after a dice roll or group)

        # suggestions (cut, so error messages stay short)
        quoted       = RollFunctions.code_text(word, 30)
        formula_text = RollFunctions.code_text(formula, 200)
        token_text   = RollFunctions.code_text(word.replace(" ", ""), 50) # (as written)
        rest_text    = RollFunctions.code_text(f" {match.group(2)}", 60) if match.group(2) else ""
        added        = f"`{formula_text}+{token_text}{rest_text}`" # e.g. '1d20+5 Attack'
        joined       = f"`{formula_text}{token_text}{rest_text}`" # e.g. '4d6k3 Strength'
        hint         = "(or start a label with `\\`)"

        if word[0] in ")]}":
            raise FormulaHint(f"`{word[0]}` has no opening bracket {hint}")
        if re.fullmatch(r"[0-9]+(?:\.[0-9]+)?", token):
            raise FormulaHint(f"`{quoted}` looks like a bonus, add it with `+`: {added} {hint}")
        if re.fullmatch(r"d[0-9]+", token):
            if roll_end and DiceParser.valid(formula + token):
                raise FormulaHint(f"`{quoted}` is unclear: {added} adds a die, {joined} drops dice {hint}")
            raise FormulaHint(f"`{quoted}` looks like another die, add it with `+`: {added} {hint}")
        if re.fullmatch(DICE_LABEL, token):
            if DiceParser.valid(f"{formula}+{token}"):
                raise FormulaHint(f"`{quoted}` looks like another dice roll, add it with `+`: {added} {hint}")
            raise FormulaHint(f"`{quoted}` looks like a dice roll, but isn't a valid one {hint}") # e.g. '1d20 d6k'
        if re.fullmatch(MODIFIER_LABEL, token):
            if not roll_end:
                raise FormulaHint(f"`{quoted}` looks like a modifier, but those go right after a dice roll, e.g. `4d6k3` {hint}") # e.g. '1d20+5 k1'
            if DiceParser.valid(formula + token):
                raise FormulaHint(f"`{quoted}` looks like a modifier, write it without spaces: {joined} {hint}")
            raise FormulaHint(f"`{quoted}` looks like a modifier, but `{formula_text}{token_text}` isn't a valid formula {hint}") # e.g. '1d20 !!!'



    def ends_with_roll(node: dict) -> bool:
        """whether the formula ends with a dice roll or group (where modifiers could go)"""
        while node["type"] in ("op", "neg"):
            node = node["right"] if node["type"] == "op" else node["node"]
        return node["type"] in ("dice", "group")



    def valid(formula: str) -> bool:
        """whether the text is a dice formula without label"""
        try:
            return DiceParser(formula).parse()[2] == ""
        except (ValueError, RecursionError):
            return False



    def binary(self, operand, operators: tuple) -> dict:
        """left-associative chain, e.g. 'a + b - c'
        (' - text' after a space is the start of a label, e.g. '1d20 - Stealth' or '1d20 - [x]')"""
        node = operand()
        while True:
            save = self.pos
            self.skip_spaces()
            spaced = self.pos > save
            op = self.eat(*operators)
            if op is None:
                self.pos = save
                return node
            self.skip_spaces()
            word_start, last_roll = self.pos, self.last_roll
            labelled = spaced and op in ("+", "-") and word_start < len(self.text) # (text after ' - ')
            try:
                right = operand()
            except ValueError:
                # only text that doesn't start a formula at all, typos inside a roll stay errors (e.g. '1d20 + d6k')
                if not (labelled and self.pos == word_start):
                    raise
                self.pos, self.last_roll = save, last_roll
                return node
            if labelled and right["type"] == "num" and re.match(r"[^\W\d_]", self.text[self.pos:self.pos+1]):
                self.pos, self.last_roll = save, last_roll # a word starting with a number, e.g. '1d20 - 3rd attack'
                return node
            node = {"type": "op", "op": op, "left": node, "right": right}



    def expression(self) -> dict:
        return self.binary(self.product, ("+", "-"))



    def product(self) -> dict:
        return self.binary(self.unary, ("*", "/", "%"))



    def unary(self) -> dict:
        self.skip_spaces()
        op = self.eat("+", "-")
        if op is None:
            return self.power()
        node = self.unary()
        return {"type": "neg", "node": node} if op == "-" else node



    def power(self) -> dict:
        node = self.atom()
        save = self.pos
        self.skip_spaces()
        if self.eat("**"):
            return {"type": "op", "op": "**", "left": node, "right": self.unary()} # right-associative
        self.pos = save
        return node



    def atom(self) -> dict:
        self.skip_spaces()
        if self.eat("("):
            node = {"type": "paren", "node": self.expression()}
            self.expect(")")
            if self.peek("d"):
                node = self.dice(node) # computed number of dice, e.g. '(1+2)d6'
        elif name := self.eat(*FUNCTIONS):
            start = self.pos - len(name)
            if re.match(r"[a-z]", self.low[self.pos:self.pos+1]):
                self.error(at=start) # a word, e.g. '1d20+absorb'
            self.skip_spaces()
            if not self.eat("("):
                self.error("missing `(`", at=start) # (pointing at the word: '1d20 - Round 2' is a label)
            node = {"type": "func", "name": name, "node": self.expression()}
            self.expect(")")
            if self.peek("d"):
                node = self.dice(node) # e.g. 'floor(1.5)d6'
        elif self.peek("{"):
            node = self.group()
        elif (value := self.number()) is not None:
            node = {"type": "num", "value": value, "text": self.number_text} # (shown as written in the calculation)
            if self.peek("d"):
                if isinstance(value, float):
                    raise ValueError("numbers of dice need to be whole numbers, e.g. `2d6` (computed ones like `(5/2)d6` are rounded)")
                node = self.dice(node)
        elif self.peek("d"):
            node = self.dice({"type": "num", "value": 1})
        else:
            self.error()

        # label for the latest dice roll, e.g. '2d6[fire]' or '1d4+2[poison]'
        while True:
            save = self.pos
            self.skip_spaces()
            if not self.peek("["):
                self.pos = save
                return node
            text = self.label()
            if text == "":
                continue
            if self.last_roll is None:
                raise ValueError("a [label] goes after a dice roll, e.g. `2d6[fire]`") # e.g. '5[bonus]+1d6'
            if self.last_roll["label"] is not None:
                raise ValueError(f"a dice roll can only have one [label], `{RollFunctions.code_text(self.last_roll['label'], 50)}` already is one")
            self.last_roll["label"] = text



    def dice(self, count_node: dict) -> dict:
        start = self.pos
        self.eat("d")
        if self.eat("f"):
            sides_node = "F"
        elif self.eat("("):
            sides_node = {"type": "paren", "node": self.expression()} # computed die size, e.g. '1d(2*3)'
            self.expect(")")
        else:
            if self.peek("-"):
                raise ValueError("dice need at least one side")
            sides = self.integer()
            if sides is None:
                self.error(at=start) # e.g. '1d20+dex'
            if re.match(r"\.[0-9]", self.low[self.pos:self.pos+2]):
                raise ValueError("dice sides need to be whole numbers, e.g. `1d6` (computed ones like `1d(13/2)` are rounded)")
            sides_node = {"type": "num", "value": sides}

        node = {"type": "dice", "count_node": count_node, "sides_node": sides_node, "explode_mode": None, "explode_point": None,
                "rerolls": [], "keep": None, "success": None, "failure": None, "crits": [], "fumbles": [], "sort": None, "label": None}
        fate = sides_node == "F" # (Fate dice have negative faces: 'r-1' rerolls -1s)
        while True:
            if self.eat("!"):
                if node["explode_mode"] is not None:
                    raise ValueError("only one explode modifier per dice roll")
                node["explode_mode"]  = "!" + (self.eat("!", "p") or "") # '!!' compounding, '!p' penetrating
                node["explode_point"] = self.compare_point(fate)

            elif mod := self.eat("ro", "r"):
                point   = self.compare_point(fate) or ("=", -1 if fate else 1) # (default: the lowest face)
                once    = mod == "ro"
                rerolls = node["rerolls"]
                if (point, False) not in rerolls and (point, once) not in rerolls: # (the same one twice changes nothing)
                    if (point, True) in rerolls:
                        rerolls.remove((point, True)) # (rerolling always includes once)
                    rerolls.append((point, once))
                if len(rerolls) > MAX_CLAUSES:
                    raise ValueError(f"too many reroll modifiers (limit: {MAX_CLAUSES})")

            elif mod := self.eat("cs", "cf"):
                point = self.compare_point(fate)
                if point is None:
                    self.error(at=self.pos - len(mod))
                points = node["crits" if mod == "cs" else "fumbles"]
                if point not in points:
                    points.append(point)
                if len(node["crits"]) + len(node["fumbles"]) > MAX_CLAUSES:
                    raise ValueError(f"too many crit/fumble modifiers (limit: {MAX_CLAUSES})")

            elif mod := self.eat("sa", "sd", "s", "u"):
                if node["sort"] is not None:
                    raise ValueError("only one sort modifier per dice roll")
                node["sort"] = {"sd": "d", "u": "u"}.get(mod, "a") # ('u': unsorted, in the order rolled)
                if re.match(r"[0-9]", self.low[self.pos:self.pos+1]):
                    raise ValueError(f"`{mod}` takes no number: to sort kept dice, put it last, e.g. `4d6d1s`") # e.g. '4d6sd1'

            elif not (self.keep_drop(node) or self.success_failure(node)):
                break

        self.check_failure(node)
        if node["sort"] == "u" and node["keep"] is not None:
            raise ValueError("`u` (unsorted) doesn't work together with keep/drop, which sorts the dice")
        self.last_roll, self.has_dice = node, True
        return node



    def group(self) -> dict:
        """e.g. '{4d6+3d8}k4' (keeps 4 of the 7 dice) or '{1d20+5, 2d10}k1' (keeps the higher total)"""
        self.eat("{")
        items = [self.expression()]
        while True:
            self.skip_spaces()
            if not self.eat(","):
                break
            items.append(self.expression())
        self.expect("}")

        node = {"type": "group", "items": items, "keep": None, "success": None, "failure": None, "label": None}
        while self.keep_drop(node) or self.success_failure(node):
            pass
        self.check_failure(node)
        self.last_roll = node
        return node



    def keep_drop(self, node: dict) -> bool:
        mod = self.eat("kh", "kl", "dh", "dl", "k", "d")
        if mod is None:
            return False
        if node["keep"] is not None:
            raise ValueError("only one drop/keep modifier per dice roll") # e.g. '8d20d3d2'
        num = self.integer()
        if num is None:
            self.error(at=self.pos - len(mod)) # e.g. '1d20dodge'
        node["keep"] = (mod, num)
        return True



    def success_failure(self, node: dict) -> bool:
        if self.eat("f"):
            if node["failure"] is not None:
                raise ValueError("only one failure check per dice roll")
            node["failure"] = self.compare_point(node["type"] == "group" or node["sides_node"] == "F") # (values that can be negative)
            if node["failure"] is None:
                self.error(at=self.pos - 1)
            return True
        if self.peek(">", "<", "="):
            if node["success"] is not None:
                raise ValueError("only one success check per dice roll")
            node["success"] = self.compare_point()
            return True
        return False



    def check_failure(self, node: dict) -> None:
        if node["failure"] is not None and node["success"] is None:
            raise ValueError("failures need a success check too, e.g. `10d10>7f1`")



class RollFunctions():

    async def roll(ctx, args: list[str]) -> None:
        """routes to: backlog, one integer (as a die), options to choose from, dice formula, or the usage text"""
        if len(args) == 0:
            args = ["1d6"]
        ctext = ' '.join(args)

        # BACKLOG (before the options, as categories are separated by commas, also right after the keyword: 'blc, rock')
        commandarg, _, attached = args[0].lower().partition(",")
        if commandarg in BACKLOG_ALL + BACKLOG_INCLUDE + BACKLOG_EXCLUDE:
            # same rule as the memo commands themselves
            if ctx.guild is not None and not utl_g.functionality_enabled(ctx.guild.id, "backlog functionality"):
                await ctx.send("The memo/backlog functionality is turned off on this server.")
                return
            mode = None if commandarg in BACKLOG_ALL else ("blx" if commandarg in BACKLOG_EXCLUDE else "blc")
            await fnc_m.roll(ctx, ([attached] if attached else []) + args[1:], mode)
            return

        # ONE INTEGER (rolled as one die, e.g. '20' as '1d20', also with a label: '20 Initiative', but '2 d6' is a typo of '2d6' and '2 pizzas, 3 sushi' are options)
        sides = int(args[0]) if re.fullmatch(r"-?[0-9]+", args[0]) else None
        rest  = ' '.join(args[1:])
        if sides is not None and not re.match(r"d(?:[0-9]|f)", rest.lower()) and RollFunctions.split_options(ctext, True) is None:
            if sides >= 2:
                ctext = f"1d{sides} {rest}".strip()
            elif rest == "":
                await ctx.send('Error: Argument should be an integer > 1.')
                return

        # dice formulas are parsed once: for the options check and for rolling
        formula, parsed = RollFunctions.parse_if_formula(ctext)

        # CHOOSE FROM OPTIONS
        options = RollFunctions.option_list(ctext, formula, parsed)
        if options is not None:
            options = [option for option in options if option != ""]
            if len(options) > 1:
                await ctx.send(f'🎲 D{len(options)} roll: {RollFunctions.escape(RollFunctions.short(random.choice(options), 1900))}')
                return
            if len(options) == 1 and (re.fullmatch(r"[0-9]+", options[0]) or RollFunctions.parse_if_formula(options[0])[0]):
                await RollFunctions.roll(ctx, options[0].split()) # a die without other options, e.g. '1d6;' or '20;'
                return
            emoji = utl_g.emoji("disappointed")
            await ctx.send(f'Error: There are not enough options to choose from {emoji}')
            return

        # DICE (with a dice term before any words: other words with a 'd' get the usage text)
        if formula:
            if isinstance(parsed, ValueError):
                message = f"Error: {parsed}"
            else:
                try:
                    message = RollFunctions.dice_roll(ctext, parsed)
                except ValueError as e: # invalid formula (the user's mistake, explained in the message)
                    message = f"Error: {e}"
                except Exception as e:
                    message = f"Error: {e}"
                    utl_s.error(f"Error in roll: {e}\n{traceback.format_exc()}")
            await ctx.send(RollFunctions.short(message, MESSAGE_LIMIT))
            return

        await ctx.send(USAGE_TEXT)



    def option_list(text: str, formula: bool, parsed):
        """options to choose from, None if there are none or the separators belong to a dice formula:
        in its label (e.g. '1d20+5 Attack, sword') or in one with a clear mistake (e.g. '4d6 k3, Strength')"""
        if isinstance(parsed, FormulaHint) or (isinstance(parsed, tuple) and parsed[2] != "" and parsed[2][0] not in ",;"):
            return None
        return RollFunctions.split_options(text, formula)



    def split_options(text: str, formula: bool = False):
        """options separated by semicolons (or else commas), None if there are no separators
        (separators in {groups} or [labels] don't count, in dice formulas also after a backslash,
        in other text brackets that aren't closed don't count, e.g. 'pizza :{, sushi')"""
        cuts     = {",": [], ";": []} # positions of the separators
        depth    = 0
        in_label = False
        for i, char in enumerate(text):
            if in_label:
                in_label = char != "]"
            elif char == "[":
                in_label = True
            elif char == "{":
                depth += 1
            elif char == "}":
                depth = max(0, depth - 1)
            elif char == "\\" and formula:
                break
            elif char in cuts and depth == 0:
                cuts[char].append(i)
        if not formula and (depth > 0 or in_label): # (a bracket isn't closed: brackets don't count)
            cuts = {separator: [i for i, char in enumerate(text) if char == separator] for separator in cuts}
        positions = cuts[";"] or cuts[","]
        if len(positions) == 0:
            return None
        bounds = [-1] + positions + [len(text)]
        return [text[start + 1:end].strip() for start, end in zip(bounds, bounds[1:])]



    def parse(text: str) -> tuple[dict, str, str]:
        """(tree, formula text, trailing label) of a dice formula, ValueError if it isn't one"""
        try:
            return DiceParser(text).parse()
        except RecursionError:
            raise ValueError("formula is nested too deeply")



    def parse_if_formula(text: str) -> tuple:
        """(whether the text is meant as a dice formula, its parse result or the ValueError of its mistake)"""
        if re.match(DICE_START, text, re.IGNORECASE) is None:
            return False, None
        try:
            return True, RollFunctions.parse(text)
        except ValueError as e:
            return True, e



    def short(text: str, max_length: int) -> str:
        """text cut to max_length characters (ending with '…' if it was cut)"""
        return text if len(text) <= max_length else text[:max_length - 1] + "…"



    def code_text(text: str, max_length: int) -> str:
        """user text for a `code span` in a message: cut, with backticks replaced (they would end the span)"""
        return RollFunctions.short(text, max_length).replace("`", "'")



    #########################################################################################################
    ##                                          evaluation                                                 ##
    #########################################################################################################



    def matches(point: tuple, value) -> bool:
        op, target = point
        return value == target if op == "=" else (value >= target if op == ">" else value <= target)



    def matches_any(points: list[tuple], value) -> bool:
        return any(RollFunctions.matches(point, value) for point in points)



    def matches_all(points: list[tuple], low: int, high: int) -> bool:
        """whether every face from low to high matches one of the points
        (uncovered faces form intervals that start or end at low, high or next to a target, so these faces suffice)"""
        if len(points) == 0:
            return False
        candidates = {low, high} | {target + step for _, target in points for step in (-1, 0, 1)}
        return all(RollFunctions.matches_any(points, face) for face in candidates if low <= face <= high)



    def successes(node: dict, values: list) -> int:
        """successes minus failures of the values (of a dice or group node with a success check)"""
        count = sum(RollFunctions.matches(node["success"], value) for value in values)
        if node["failure"] is not None:
            count -= sum(RollFunctions.matches(node["failure"], value) for value in values)
        return count



    def noun_text(count: int, noun: str) -> str:
        """'dice'/'rolls', singular for 1"""
        return noun if count != 1 else {"dice": "die", "rolls": "roll"}[noun]



    def keeps(mod: str) -> bool:
        """whether the drop/keep modifier names the kept items (k, kh, kl), not the dropped ones"""
        return MODIFIERS[mod][1]



    def check_keep(keep, num_of_items: int, noun: str, rolled: int = None) -> None:
        """keeping more than there are keeps all (like Roll20), dropping all or keeping/dropping 0 is an error
        rolled: number of dice before explosions, if they can add dice (then dropping as many as rolled is allowed, leaving nothing if none exploded)"""
        if keep is None:
            return
        mod, num = keep
        if num < 1:
            raise ValueError("drop/keep modifiers need a number of at least 1")
        if RollFunctions.keeps(mod):
            return
        if rolled is not None and num > rolled:
            raise ValueError(f"you can drop at most the {rolled} {RollFunctions.noun_text(rolled, noun)} rolled, not {num}")
        if rolled is None and num >= num_of_items:
            raise ValueError(f"dropping {num} of {num_of_items} {RollFunctions.noun_text(num_of_items, noun)} would leave nothing")



    def split_kept(items: list, keep, key = lambda item: item, descending: bool = True) -> tuple[list, list]:
        """(kept items, dropped items) by a keep/drop modifier, both sorted by key"""
        kept_ix = set(range(len(items)))
        if keep is not None:
            mod, num = keep
            highest, keeps, _ = MODIFIERS[mod]
            ranked  = sorted(range(len(items)), key=lambda i: key(items[i]), reverse=highest) # (the ones to keep first)
            kept_ix = set(ranked[:num] if keeps else ranked[:-num])
        kept    = sorted([items[i] for i in kept_ix], key=key, reverse=descending)
        dropped = sorted([items[i] for i in range(len(items)) if i not in kept_ix], key=key, reverse=descending)
        return kept, dropped



    def left_spine(node: dict) -> list[dict]:
        """the op node and its op nodes on the left, e.g. '1+2+3' -> [(1+2)+3, 1+2]
        (handled in loops: long sums like '1+1+…+1' would go too deep for recursion)"""
        spine = [node]
        while spine[-1]["left"]["type"] == "op":
            spine.append(spine[-1]["left"])
        return spine



    def flatten_sum(node: dict) -> list[tuple[int, dict]]:
        """the summands of a +/- chain as (sign, node), e.g. '2d6-1d4+3' -> (1, 2d6), (-1, 1d4), (1, 3)"""
        parts = []
        stack = [(1, node)]
        while stack:
            sign, node = stack.pop()
            if node["type"] == "op" and node["op"] in ("+", "-"):
                stack.append((-sign if node["op"] == "-" else sign, node["right"]))
                stack.append((sign, node["left"]))
            elif node["type"] == "neg":
                stack.append((-sign, node["node"]))
            else:
                parts.append((sign, node))
        return parts



    def evaluate(node: dict, state: dict):
        """value of the node (rolling its dice: state has the dice counts so far and the rolled dice/group nodes)"""
        kind = node["type"]
        if kind == "num":
            value = node["value"]
        elif kind == "paren":
            value = RollFunctions.evaluate(node["node"], state)
        elif kind == "neg":
            value = -RollFunctions.evaluate(node["node"], state)
        elif kind == "func":
            value = FUNCTIONS[node["name"]](RollFunctions.evaluate(node["node"], state))
        elif kind == "op":
            spine = RollFunctions.left_spine(node)
            value = RollFunctions.evaluate(spine[-1]["left"], state)
            for op_node in reversed(spine):
                value = RollFunctions.operate(op_node["op"], value, RollFunctions.evaluate(op_node["right"], state))
                RollFunctions.check_number(value) # (every step)
            return value
        elif kind == "dice":
            value = RollFunctions.roll_dice(node, state)
        else:
            value = RollFunctions.roll_group(node, state)

        RollFunctions.check_number(value)
        node["value"] = value # (shown in the calculation)
        return value



    def check_number(value) -> None:
        if abs(value) > MAX_NUMBER:
            raise ValueError("number too large")



    def operate(op: str, left, right):
        if op == "+":
            return left + right
        if op == "-":
            return left - right
        if op == "*":
            return left * right
        if op == "/":
            return left / right
        if op == "%":
            rest = abs(left) % abs(right) # (sign of the left side, like Roll20)
            return rest if left >= 0 else -rest
        if abs(left) > 1 and right * math.log10(abs(left)) > 300:
            raise ValueError("number too large")
        if left < 0 and right != int(right):
            # powers p/q with an odd q are real for negative numbers too, e.g. (-8)**(1/3) = -2 and (-8)**(2/3) = 4
            fraction = Fraction(right).limit_denominator(1000)
            if abs(fraction - right) > 1e-9 or fraction.denominator % 2 == 0:
                raise ValueError("negative numbers only have real powers for whole numbers and fractions with an odd denominator, e.g. `(0-8)**(1/3)`")
            return abs(left) ** right * (-1 if fraction.numerator % 2 else 1)
        return left ** right



    def roll_dice(node: dict, state: dict) -> int:
        """resolves number of dice, die size and default compare points, then rolls"""
        count = FUNCTIONS["round"](RollFunctions.evaluate(node["count_node"], state))
        if count > MAX_DICE:
            raise ValueError(f"number of dice too large (limit: {MAX_DICE})")
        if count < 0:
            raise ValueError("number of dice can't be negative")
        if node["sides_node"] == "F":
            sides, faces = "F", (-1, 1)
        else:
            sides = FUNCTIONS["round"](RollFunctions.evaluate(node["sides_node"], state))
            if sides < 1:
                raise ValueError("dice need at least one side")
            faces = (1, sides)

        rerolls = node["rerolls"]
        node.update({"count": count, "sides": sides, "faces": faces,
                     "explode": None if node["explode_mode"] is None else (node["explode_point"] or ("=", faces[1])),
                     "rerolls_always": [point for point, once in rerolls if not once], "rerolls_once": [point for point, once in rerolls if once]})
        RollFunctions.check_dice(node)
        node["result"] = RollFunctions.roll_pool(node, state)
        state["rolls"].append(node)
        return node["result"]["total"]



    def check_dice(dice: dict) -> None:
        """errors for modifiers that can't work, and the marked crits/fumbles
        (D20s: natural 20 and 1 unless given, but not in success checks, where only given ones count)"""
        low, high = dice["faces"]
        if RollFunctions.matches_all(dice["rerolls_always"], low, high):
            raise ValueError("rerolling every result would never stop")
        if dice["explode"] is not None and RollFunctions.matches_all([dice["explode"]] + dice["rerolls_always"], low, high):
            raise ValueError("dice exploding on every result would never stop") # (also on every result that isn't rerolled, e.g. '1d6r<5!')
        if dice["explode_mode"] == "!p" and dice["sides"] == "F":
            raise ValueError("penetrating Fate dice could only go down, use `!` or `!!` instead")
        RollFunctions.check_keep(dice["keep"], dice["count"], "dice", dice["count"] if RollFunctions.can_grow(dice) else None)
        natural = dice["sides"] == 20 and dice["success"] is None
        dice["crit_marks"]   = dice["crits"] or ([("=", 20)] if natural else [])
        dice["fumble_marks"] = dice["fumbles"] or ([("=", 1)] if natural else [])



    def can_grow(dice: dict) -> bool:
        """whether explosions add dice to the pool (compounding adds to the same die)"""
        return dice["explode_mode"] in ("!", "!p")



    def base_items(dice: dict) -> int:
        """dice a dice node adds to a group without explosions (after its own keep/drop)"""
        if dice["keep"] is None:
            return dice["count"]
        mod, num = dice["keep"]
        return min(num, dice["count"]) if RollFunctions.keeps(mod) else max(dice["count"] - num, 0)



    def roll_die(dice: dict, state: dict) -> tuple[int, bool]:
        """one die with its rerolls -> (value, rerolled)"""
        low, high = dice["faces"]
        once_used = False
        for repeat in range(MAX_REPEATS + 1):
            state["roll_count"] += 1
            if state["roll_count"] > MAX_ROLLS:
                raise ValueError(f"too many dice and rerolls to roll (limit: {MAX_ROLLS})")
            value = random.randint(low, high) # (Fate dice: -1, 0 and 1 equally likely)
            if RollFunctions.matches_any(dice["rerolls_always"], value):
                pass
            elif not once_used and RollFunctions.matches_any(dice["rerolls_once"], value):
                once_used = True
            else:
                return value, repeat > 0
        raise ValueError(f"a die still needed a reroll after {MAX_REPEATS} rerolls, reroll fewer results")



    def roll_pool(dice: dict, state: dict) -> dict:
        """rolls the dice of a dice node (state: counts of dice and of all rolls incl. rerolls in the whole formula so far) -> result"""
        mode = dice["explode_mode"]
        pool = [] # dice as {value, exploded, rerolled, crit, fumble} (crits and fumbles by the faces rolled, not by penetrated or compounded values)
        for _ in range(dice["count"]):
            compound = {"value": 0, "exploded": False, "rerolled": False, "crit": False, "fumble": False}
            for chain in range(MAX_REPEATS + 1):
                state["dice_count"] += 1
                if state["dice_count"] > MAX_DICE:
                    raise ValueError(f"too many dice to roll (limit: {MAX_DICE})")
                value, rerolled = RollFunctions.roll_die(dice, state)
                explodes = mode is not None and RollFunctions.matches(dice["explode"], value)
                if explodes and chain == MAX_REPEATS:
                    raise ValueError(f"a die still exploded after {MAX_REPEATS} explosions, explode on fewer results")
                crit   = RollFunctions.matches_any(dice["crit_marks"], value)
                fumble = RollFunctions.matches_any(dice["fumble_marks"], value)
                if mode == "!!":
                    # compounding: one die adding up all its explosions (a fumble only as its first roll)
                    compound["value"]    += value
                    compound["exploded"] |= chain > 0
                    compound["rerolled"] |= rerolled
                    compound["crit"]     |= crit
                    compound["fumble"]   |= fumble and chain == 0
                    if not explodes:
                        pool.append(compound)
                else:
                    # penetrating: -1 for every die from an explosion
                    value = value - 1 if (mode == "!p" and chain > 0) else value
                    pool.append({"value": value, "exploded": explodes, "rerolled": rerolled, "crit": crit, "fumble": fumble})
                if not explodes:
                    break

        if dice["sort"] == "u":
            kept, dropped = pool, [] # in the order rolled (explosions right after the die they came from), no keep/drop
        else:
            kept, dropped = RollFunctions.split_kept(pool, dice["keep"], key=lambda die: die["value"], descending=dice["sort"] != "a")

        values = [die["value"] for die in kept]
        total  = sum(values) if dice["success"] is None else RollFunctions.successes(dice, values)
        return {"total": total, "kept": kept, "dropped": dropped, "crits": sum(die["crit"] for die in kept), "fumbles": sum(die["fumble"] for die in kept)}



    def roll_group(node: dict, state: dict):
        """one roll in the group: its single dice (numbers are added to the total, or to each die for success checks)
        several rolls: their totals"""
        items = node["items"]
        index = len(state["rolls"]) # (group line before the lines of its rolls, so it isn't the one cut off)
        if len(items) == 1:
            parts = RollFunctions.flatten_sum(items[0])
            if any(part["type"] not in ("dice", "num") for _, part in parts):
                raise ValueError("a group with a single roll can only add up dice and numbers, e.g. `{4d6+3d8}k4`")
            if any(part["type"] == "dice" and part["success"] is not None for _, part in parts):
                raise ValueError("a group with a single roll uses the dice, not their successes: put the check on the group, e.g. `{3d6}>4`")
            RollFunctions.evaluate(items[0], state)
            dice     = [(sign, part) for sign, part in parts if part["type"] == "dice"]
            values   = [sign * die["value"] for sign, part in dice for die in part["result"]["kept"]]
            constant = sum(sign * part["value"] for sign, part in parts if part["type"] == "num")
            noun     = "dice"
            grows    = any(RollFunctions.can_grow(part) and not (part["keep"] and RollFunctions.keeps(part["keep"][0])) for _, part in dice) # (a keep caps the dice: '{4d6!k3}')
            rolled   = sum(RollFunctions.base_items(part) for _, part in dice) if grows else None # (as for dice: '{2d6!}d2')
        else:
            values   = [RollFunctions.evaluate(item, state) for item in items]
            constant = 0
            noun     = "rolls"
            rolled   = None
        if len(values) == 0:
            raise ValueError("a group needs dice to roll")

        RollFunctions.check_keep(node["keep"], len(values), noun, rolled)
        kept, dropped = RollFunctions.split_kept(values, node["keep"])
        if node["success"] is None:
            total = sum(kept) + constant
        else:
            total = RollFunctions.successes(node, [value + constant for value in kept])

        node["result"] = {"total": total, "kept": kept, "dropped": dropped, "constant": constant, "noun": noun}
        state["rolls"].insert(index, node)
        return total



    #########################################################################################################
    ##                                            output                                                   ##
    #########################################################################################################



    def num_text(value) -> str:
        """up to 3 decimals (3 significant digits for tiny values, so they don't show as 0, scientific notation only below 10^-15)"""
        if isinstance(value, float):
            if value.is_integer():
                return str(int(value))
            if abs(value) < 1e-15:
                return f"{value:.3g}"
            decimals = max(3, 2 - math.floor(math.log10(abs(value))))
            return f"{value:.{decimals}f}".rstrip("0").rstrip(".")
        return str(value)



    def signed_text(value) -> str:
        return ("+" if value >= 0 else "") + RollFunctions.num_text(value)



    def point_text(point: tuple) -> str:
        return f"{COMPARE_TEXT[point[0]]}{point[1]}"



    def describe(node: dict, sign: int = 1) -> str:
        """what was parsed, e.g. '10x D20 - keep 3 highest' or 'best 1 of 2 rolls'"""
        checks = [] # (success/failure)
        if node["success"] is not None:
            checks.append(f"success on {RollFunctions.point_text(node['success'])}")
        if node["failure"] is not None:
            checks.append(f"failure on {RollFunctions.point_text(node['failure'])}")
        if node["type"] == "group":
            return RollFunctions.describe_group(node, checks)

        parts = [f"{'-' if sign < 0 else ''}{node['count']}x D{node['sides']}"]
        if node["explode"] is not None:
            parts.append(f"{EXPLODE_TEXT[node['explode_mode']]} on {RollFunctions.point_text(node['explode'])}")
        for point, once in node["rerolls"]:
            parts.append(f"reroll{' once' if once else ''} {RollFunctions.point_text(point)}")
        if node["keep"] is not None:
            mod, num = node["keep"]
            pool     = len(node["result"]["kept"]) + len(node["result"]["dropped"])
            parts.append("keep all" if RollFunctions.keeps(mod) and num >= pool else MODIFIERS[mod][2].format(num))
        parts += checks
        parts += [f"crit on {RollFunctions.point_text(point)}" for point in node["crits"]]
        parts += [f"fumble on {RollFunctions.point_text(point)}" for point in node["fumbles"]]
        if node["sort"] in ("a", "u"):
            parts.append("sorted ascending" if node["sort"] == "a" else "unsorted") # (descending is the default)
        return " - ".join(parts)



    def describe_group(node: dict, checks: list[str]) -> str:
        """e.g. 'best 4 of 7 dice +2', 'worst 1 of 2 rolls' or '3 dice, each die +5, success on ≥21'"""
        result   = node["result"]
        constant = result["constant"]
        count    = len(result["kept"]) + len(result["dropped"])
        noun     = RollFunctions.noun_text(count, result["noun"])
        kept     = count if node["keep"] is None else len(result["kept"])
        if node["keep"] is None:
            text = f"{count} {noun}"
        elif kept >= count:
            text = f"all {count} {noun}"
        elif kept == 0:
            text = f"none of {count} {noun}"
        else:
            best = MODIFIERS[node["keep"][0]][0] # (kh/k and dl/d keep the highest)
            text = f"{'best' if best else 'worst'} {kept} of {count} {noun}"

        if constant == 0:
            return ", ".join([text] + checks)
        if node["success"] is None:
            return ", ".join([f"{text} {RollFunctions.signed_text(constant)}"] + checks)
        return ", ".join([text, f"each die {RollFunctions.signed_text(constant)}"] + checks)



    def item_text(node: dict, item, highlight: bool) -> str:
        """die of a dice node, e.g. '6!' (exploded), '14!!' (compounded), '4↻' (rerolled), '**20**' (crit/success), '__1__' (fumble/failure)
        or value of a group"""
        good = bad = False
        if node["type"] == "dice":
            value = item["value"]
            if node["sides"] != "F":
                text = str(value)
            elif abs(value) <= 1:
                text = {1: "+", 0: "0", -1: "-"}[value]
            else:
                text = f"{value:+d}" # (compounded Fate dice, e.g. '+2')
            suffix = (("!!" if node["explode_mode"] == "!!" else "!") if item["exploded"] else "") + ("↻" if item["rerolled"] else "")
            if node["success"] is None:
                good, bad = item["crit"], item["fumble"]
        else:
            # (with success checks: the values compared, e.g. each die +5)
            value  = item + node["result"]["constant"]
            text   = RollFunctions.num_text(value if node["success"] is not None else item)
            suffix = ""
        if node["success"] is not None:
            good = RollFunctions.matches(node["success"], value)
            bad  = node["failure"] is not None and RollFunctions.matches(node["failure"], value)
        if highlight:
            text = f"__{text}__" if bad else text
            text = f"**{text}**" if good else text # (both for a value that is both)
        return text + suffix



    def escape(text: str) -> str:
        """user text without markdown effects (incl. masked links) or mentions"""
        return re.sub(r"([\\*_~|`\[\]])", r"\\\1", text).replace("@", "@​") # (zero-width space)



    def roll_line(node: dict, sign: int = 1, bonus = 0) -> tuple[tuple[str, str, str], list[str], list[str], str]:
        """((label, description, result), kept items, dropped items, tail) of a result line,
        e.g. (('**fire:** ', '2x D6 - keep 1 highest +2', ' → 5+2'), ['5'], ['3'], '')"""
        result     = node["result"]
        label_text = "" if node["label"] is None else f"**{RollFunctions.escape(RollFunctions.short(node['label'], 100))}:** "
        kept       = [RollFunctions.item_text(node, item, True) for item in result["kept"]]
        dropped    = [RollFunctions.item_text(node, item, False) for item in result["dropped"]]
        bonus_text = "" if bonus == 0 else RollFunctions.signed_text(bonus)
        bonus_desc = "" if bonus == 0 else f" {bonus_text}"
        unit_text  = "" if node["success"] is None else (" success" if abs(sign * result["total"] + bonus) == 1 else " successes")

        crit_text = ""
        if node["type"] == "dice":
            for n, word, emoji in [(result["crits"], "crit", "✨"), (result["fumbles"], "fumble", "💀")]:
                if n > 0:
                    crit_text += f"  {emoji} {f'{n} {word}s' if n > 1 else word}"

        head = (label_text, f"{RollFunctions.describe(node, sign)}{bonus_desc}", f" → {RollFunctions.num_text(sign * result['total'])}{bonus_text}{unit_text}")
        return head, kept, dropped, crit_text



    def line_text(head: tuple[str, str, str], kept: list[str], dropped: list[str], tail: str, max_length: int = None):
        """'label description → result  (kept, ~~dropped~~)tail' with as many items as fit into max_length (cut items end with '…'),
        without items and a cut description if needed (e.g. a huge success target), None if not even that fits"""
        label, description, result = head
        total = len(kept) + len(dropped)

        def compose(n: int, description: str = description) -> str:
            items = ', '.join(kept[:n])
            if n > len(kept):
                items += (", " if items else "") + "~~" + ', '.join(dropped[:n - len(kept)]) + "~~"
            if n < total:
                items += (", " if items else "") + "…"
            return f"{label}{description}{result}  ({items}){tail}" if items else f"{label}{description}{result}{tail}"

        if max_length is None or len(compose(total)) <= max_length:
            return compose(total)
        if len(compose(0)) > max_length:
            room = max_length - len(compose(0)) + len(description)
            return compose(0, RollFunctions.short(description, room)) if room >= 20 else None
        low, high = 0, total - 1 # (most items that fit)
        while low < high:
            middle = (low + high + 1) // 2
            if len(compose(middle)) <= max_length:
                low = middle
            else:
                high = middle - 1
        return compose(low)



    def render(node: dict) -> str:
        """the formula with rolled values, e.g. '(5+3)*2'"""
        kind = node["type"]
        if kind in ("num", "dice", "group"):
            text = node.get("text") or RollFunctions.num_text(node["value"]) # (numbers as written, e.g. 'round(2.4999)')
            return f"({text})" if kind != "num" and node["value"] < 0 else text
        if kind == "paren":
            return f"({RollFunctions.render(node['node'])})"
        if kind == "neg":
            return f"-{RollFunctions.render(node['node'])}"
        if kind == "func":
            return f"{node['name']}({RollFunctions.render(node['node'])})"
        spine = RollFunctions.left_spine(node)
        text  = RollFunctions.render(spine[-1]["left"])
        for op_node in reversed(spine):
            text += op_node["op"] + RollFunctions.render(op_node["right"])
        return text



    def dice_roll(text: str, parsed: tuple = None) -> str:
        """rolls e.g. 8d20k3+2-1d4 (see DiceParser, parsed: its result if already there) and returns the message"""
        try:
            tree, formula, trailing = parsed or RollFunctions.parse(text)
            return RollFunctions.response(tree, formula, trailing)
        except ZeroDivisionError:
            raise ValueError("division by zero")
        except OverflowError:
            raise ValueError("number too large")
        except RecursionError:
            raise ValueError("formula is nested too deeply")



    def response(tree: dict, formula: str, trailing: str) -> str:
        """rolls the parsed formula: a line per roll (cut to fit into a message) and the total"""
        state = {"dice_count": 0, "roll_count": 0, "rolls": []} # (dice and all rolls incl. rerolls so far, rolled dice/group nodes in order)
        total = RollFunctions.evaluate(tree, state)

        # plain sums like '2d6+3-1d4' show each bonus with its dice, anything else a line per roll and the calculation
        parts = RollFunctions.flatten_sum(tree)
        plain = (parts[0][1]["type"] == "dice" and all(part["type"] in ("dice", "num") for _, part in parts)
                 and len(state["rolls"]) == sum(part["type"] == "dice" for _, part in parts))
        if plain:
            entries = [] # [sign, dice node, bonus]
            for sign, part in parts:
                if part["type"] == "dice":
                    entries.append([sign, part, 0])
                else:
                    entries[-1][2] += sign * part["value"]
            lines       = [RollFunctions.roll_line(part, sign, bonus) for sign, part, bonus in entries]
            calculation = None
            show_total  = len(entries) > 1 or entries[-1][2] != 0
        else:
            lines       = [RollFunctions.roll_line(node) for node in state["rolls"]]
            calculation = None if tree["type"] in ("dice", "group") else RollFunctions.short(RollFunctions.render(tree), 300)
            show_total  = len(lines) > 1 or calculation is not None
        total_text = f"**Total:** `{calculation}` = **{RollFunctions.num_text(total)}**" if calculation else f"**Total: {RollFunctions.num_text(total)}**"

        title   = f"**{RollFunctions.escape(RollFunctions.short(trailing, 200))}** — " if trailing else ""
        newline = "\n" if show_total else " " # (lines below the formula, a single line right after it)
        message = f"🎲 {title}`{RollFunctions.code_text(formula, 200)} roll`:{newline}"
        for i, line_parts in enumerate(lines):
            # cut only between whole items, so markdown stays closed and the result stays readable
            room = RESPONSE_LIMIT - len(message) - (len(total_text) if show_total else 0) - 3 # (newlines and a '…' line)
            line = RollFunctions.line_text(*line_parts)
            if len(line) <= room:
                message += line + "\n"
                continue
            line = RollFunctions.line_text(*line_parts, room)
            message += ("…" if line is None else line) + "\n"
            if line is not None and i < len(lines) - 1:
                message += "…\n"
            break
        if show_total:
            message += total_text

        return message.strip()

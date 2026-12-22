import asyncio
import random

from cogs.utils.utl_discord  import DiscordUtils        as utl_d
from cogs.utils.utl_general  import GeneralUtils        as utl_g
from cogs.utils.utl_simple   import SimpleUtils         as utl_s
from cogs.utils.utl_trans    import TransformationUtils as utl_t



MAX_ITEMS = 500



class ExchangeFunctions():

    #########################################################################################################
    ##                                         permutations                                                ##
    #########################################################################################################


    def permutation(items: list) -> list:
        """uniformly random permutation"""
        result = list(items)
        random.shuffle(result)
        return result



    def derangement(items: list) -> list:
        """uniformly random permutation without fixpoints (rejection sampling, about e tries on average)"""
        indices = list(range(len(items)))
        while True:
            shuffled = ExchangeFunctions.permutation(indices)
            if all(i != j for i, j in zip(indices, shuffled)):
                return [items[j] for j in shuffled]



    def pairing(items: list) -> list[list]:
        """random pairs, with an odd number of items the first item gets paired twice"""
        rest  = list(items)
        pairs = []
        if len(rest) % 2 == 1:
            partner = random.choice(rest[1:])
            pairs.append([rest[0], partner])
            rest.remove(partner)
        while len(rest) > 1:
            first   = rest.pop(0)
            partner = rest.pop(random.randrange(len(rest)))
            pairs.append([first, partner])
        return pairs



    #########################################################################################################
    ##                                            parsing                                                  ##
    #########################################################################################################


    async def parse_items(ctx, text: str, unique: bool):
        """list from an integer n ([1..n]) or semicolon separated items, None on error (error message already sent)"""
        text = text.strip()
        if text == "":
            await ctx.send(f"Error, this command needs arguments. {utl_g.emoji('pensive')}")
            return None

        if ";" not in text:
            if not utl_s.represents_integer(text):
                await ctx.send(f"Error, in case you only give 1 argument it must be an integer.\nOtherwise arguments need to be delimited by semicolons. {utl_g.emoji('think_smug')}")
                return None
            n = int(text)
            if n <= 1 or n > MAX_ITEMS:
                await ctx.send(f"Preferably an integer greater than 1 (and at most {MAX_ITEMS}) please.. {utl_g.emoji('think_smug')}")
                return None
            return list(range(1, n + 1))

        items = [utl_t.clean_text(item).strip() for item in text.split(";") if item.strip() != ""]
        if len(items) <= 1 or len(items) > MAX_ITEMS:
            await ctx.send(f"I need at least 2 (and at most {MAX_ITEMS}) items. {utl_g.emoji('think_smug')}\nTo separate items use a semicolon ; ")
            return None
        if len(set(item.lower() for item in items)) != len(items):
            if unique:
                await ctx.send(f"Error: There are duplicates in your list! {utl_g.emoji('hmm')}\nIn case you have an uneven number of members, put the one you want to pair twice at the beginning!")
                return None
            await ctx.send(f"Warning: There are duplicates in your list! {utl_g.emoji('hmm')}")
        return items



    async def send_lines(ctx, header: str, lines: list[str]) -> None:
        for message in utl_d.chunk_text([header] + lines, 2000):
            await ctx.send(message)



    #########################################################################################################
    ##                                           commands                                                  ##
    #########################################################################################################


    async def cycle(ctx, text: str) -> None:
        items = await ExchangeFunctions.parse_items(ctx, text, False)
        if items is None:
            return
        cycle = ExchangeFunctions.permutation(items)
        lines = [f" {cycle[i]} → {cycle[(i + 1) % len(cycle)]}" for i in range(len(cycle))]
        await ExchangeFunctions.send_lines(ctx, "The cycle I came up with is:", lines)



    async def derange(ctx, text: str) -> None:
        items = await ExchangeFunctions.parse_items(ctx, text, False)
        if items is None:
            return
        deranged = ExchangeFunctions.derangement(items)
        lines = [f" {a} → {b}" for a, b in zip(items, deranged)]
        await ExchangeFunctions.send_lines(ctx, "The derangement I came up with is:", lines)



    async def pairs(ctx, text: str) -> None:
        items = await ExchangeFunctions.parse_items(ctx, text, True)
        if items is None:
            return
        lines = [f" {a} ↔ {b}" for a, b in ExchangeFunctions.pairing(items)]
        await ExchangeFunctions.send_lines(ctx, "The pairing I came up with is:", lines)



    async def countdown(ctx, args: list[str]) -> None:
        if len(args) == 0:
            seconds = 5
        elif utl_s.represents_integer(args[0]) and 1 <= int(args[0]) <= 10:
            seconds = int(args[0])
        else:
            await ctx.send("Argument needs to be a number between 1 and 10.")
            return

        await ctx.send('Starting countdown:')
        await asyncio.sleep(1)
        for i in range(seconds, -1, -1):
            await asyncio.sleep(1.2)
            await ctx.send(f'`{i}`' if i > 0 else '`0` :tada:')

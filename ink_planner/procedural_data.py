"""Bounded exact immutable-word proposals; samples may reject, never admit.

Generator implementations live in knowledge/libraries/procedural_words.ink.
These recipes carry no rewrite/ABI authority. Integration must replay the Ink
decoder on all input words and price the complete deployed decoder/artifact.
"""
MASK = (1 << 32) - 1
MAX_WORDS = 1_048_576


def xor_step(value, shifts):
    left, right, last = shifts
    value ^= (value << left) & MASK
    value ^= value >> right
    return (value ^ ((value << last) & MASK)) & MASK


def regenerate(recipe, maximum=MAX_WORDS):
    if not isinstance(recipe, list) or not 2 <= len(recipe) <= MAX_WORDS + 2 or any(type(x) is not int or not 0 <= x <= MASK for x in recipe):
        raise ValueError('procedural word recipe')
    tag, count = recipe[:2]
    if type(maximum) is not int or not 0 <= maximum <= MASK or count > min(maximum, MAX_WORDS):
        raise ValueError('procedural word output budget')
    if tag == 0 and len(recipe) == count + 2:
        return recipe[2:]
    if tag in (1, 2, 3) and len(recipe) == {1: 4, 2: 5, 3: 6}[tag]:
        if tag == 3 and any(not 1 <= n <= 31 for n in recipe[3:]):
            raise ValueError('procedural shift range')
        value = recipe[2]; output = []
        for _ in range(count):
            output.append(value)
            if tag == 1:
                value = (value + recipe[3]) & MASK
            elif tag == 2:
                value = (value * recipe[3] + recipe[4]) & MASK
            else:
                value = xor_step(value, recipe[3:])
        return output
    if tag == 4 and len(recipe) >= 4 and recipe[2] == len(recipe) - 3:
        return [recipe[3 + i % recipe[2]] for i in range(count)]
    raise ValueError('invalid procedural recipe')


def propose(words, *, budget=256, maximum_period=64, word_budget=8_388_608):
    if not isinstance(words, list) or len(words) > MAX_WORDS or any(type(x) is not int or not 0 <= x <= MASK for x in words):
        raise ValueError('bounded u32 data required')
    if type(budget) is not int or not 1 <= budget <= 4096 or type(maximum_period) is not int or not 1 <= maximum_period <= 256:
        raise ValueError('procedural proposal budget')
    if type(word_budget) is not int or not 0 <= word_budget <= 67_108_864:
        raise ValueError('procedural equality work budget')
    count = len(words); recipes = [[0, count, *words]]; attempts = 0; checked_words = 0
    # Proposals are rejected cheaply against a prefix. Every returned recipe is
    # then checked against the complete data, not a fingerprint or sample.
    def candidate(recipe):
        nonlocal attempts, checked_words
        if attempts >= budget:
            return False
        attempts += 1
        prefix = list(recipe); prefix[1] = min(count, 32)
        if regenerate(prefix) != words[:32]:
            return False
        if count > word_budget - checked_words:
            return False
        checked_words += count
        if regenerate(recipe) == words and recipe not in recipes:
            recipes.append(recipe)
        return True
    if count:
        difference = (words[1] - words[0]) & MASK if count > 1 else 0
        candidate([1, count, words[0], difference])
        if count >= 3:
            delta = (words[1] - words[0]) & MASK
            if delta & 1:
                scale = (((words[2] - words[1]) & MASK) * pow(delta, -1, 1 << 32)) & MASK
                offset = (words[1] - words[0] * scale) & MASK
                candidate([2, count, words[0], scale, offset])
        for period in range(1, min(count, maximum_period) + 1):
            if attempts >= budget:
                break
            candidate([4, count, period, *words[:period]])
        # Breadth-first small shift triples with a common triple considered
        # early. Budgets limit discovery, never the full equality check.
        from itertools import chain
        shifts = chain(((13, 17, 5),), ((a, b, c) for total in range(3, 94)
                   for a in range(1, min(31, total - 2) + 1)
                   for b in range(1, min(31, total - a - 1) + 1)
                   for c in [total - a - b] if 1 <= c <= 31))
        for triple in shifts:
            if attempts >= budget:
                break
            candidate([3, count, words[0], *triple])
    recipes.sort(key=lambda r: (len(r), r))
    return recipes, dict(attempts=attempts, checked_words=checked_words, count=count,
                         scope='Exact finite-data proposals; full Ink replay and complete-artifact profitability remain required')

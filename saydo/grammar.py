"""A tiny typo-tolerant pattern matcher.

Pattern items:  word|@class   literal (one of)
                ?word|@class  optional literal
                {name}        slot: one or more words, captured exactly as typed
Only literals are ever typo-corrected, so file names are never silently rewritten.
"""
from .lexicon import CLASSES, DETERMINERS, FILE_TYPES, WORD_TYPOS
from .text import closest

START_WORDS = set()

VOCAB = set().union(*CLASSES.values(), *(set(group.split()) for group in FILE_TYPES.values()))


def _words(item):
    out = set()
    for alt in item.split("|"):
        out |= CLASSES[alt[1:]] if alt.startswith("@") else {alt}
    return out


def compile_pattern(pattern):
    items = []
    for raw in pattern.split():
        if raw.startswith("{"):
            items.append(("slot", raw[1:-1], False))
        else:
            opt = raw.startswith("?")
            words = _words(raw.lstrip("?"))
            VOCAB.update(words)
            items.append(("lit", words, opt))
    for kind, words, optional in items:
        if kind != "lit":
            break
        START_WORDS.update(words)
        if not optional:
            break
    return items


def _literal(tok, words):
    """Cost of reading tok as one of words, or None."""
    if tok.quoted:
        return None
    w = tok.lower()
    w = WORD_TYPOS.get(w, w)
    if w in words:
        return 0.0, w
    if w in VOCAB:          # a real word is never "a typo" of another one
        return None
    hit = closest(w, words, strict=True)
    return (hit[1], hit[0]) if hit else None


def match(items, toks):
    """Yield (score, slots, corrections) for every way the pattern fits."""
    def walk(i, j, slots, score, fixes):
        if i == len(items):
            if j == len(toks):
                yield score, slots, fixes
            return
        kind, val, opt = items[i]
        if kind == "slot":
            for end in range(j + 1, len(toks) + 1):
                yield from walk(i + 1, end, {**slots, val: toks[j:end]}, score, fixes)
            return
        if j < len(toks):
            reading = _literal(toks[j], val)
            if reading is not None:
                cost, actual = reading
                fix = [(str(toks[j]), actual)] if actual != toks[j].lower() else []
                yield from walk(i + 1, j + 1, slots, score + 3 - 2 * cost, fixes + fix)
            if toks[j].lower() in DETERMINERS and not toks[j].quoted:
                yield from walk(i, j + 1, slots, score, fixes)   # skip "the", "my"
        if opt:
            yield from walk(i + 1, j, slots, score, fixes)
    yield from walk(0, 0, {}, 0.0, [])

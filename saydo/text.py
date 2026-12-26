"""Tokenising and typo distance. No project dependencies."""
import re

# A quote only opens at a word boundary, so apostrophes (what's) stay inside words.
_TOKEN = re.compile(r'''(?<!\S)"([^"]*)"(?=[\s,]|$)|(?<!\S)'([^']*)'(?=[\s,]|$)|([^\s,]+)|(,)''')


class Tok(str):
    """A word that remembers whether the user quoted it (quoted = never reinterpret)."""
    quoted = False


def tokenize(line):
    out = []
    for m in _TOKEN.finditer(line):
        dq, sq, bare, comma = m.groups()
        if dq is not None or sq is not None:
            t = Tok(dq if dq is not None else sq)
            t.quoted = True
        else:
            t = Tok(bare or comma)
        out.append(t)
    return out


_ROWS = ("1234567890", "qwertyuiop", "asdfghjkl", "zxcvbnm")
_POS = {c: (r, i + r * 0.5) for r, row in enumerate(_ROWS) for i, c in enumerate(row)}


def _near(a, b):
    if a not in _POS or b not in _POS:
        return False
    (r1, x1), (r2, x2) = _POS[a], _POS[b]
    return abs(r1 - r2) <= 1 and abs(x1 - x2) <= 1.0


def distance(a, b):
    """Damerau-Levenshtein, cheaper for slips a keyboard user actually makes."""
    prev2, prev = None, [float(j) for j in range(len(b) + 1)]
    for i, ca in enumerate(a, 1):
        cur = [float(i)]
        for j, cb in enumerate(b, 1):
            sub = 0 if ca == cb else (0.8 if _near(ca, cb) else 1)
            dele = 0.7 if i > 1 and a[i - 2] == ca else 1      # doubled letter typed
            ins = 0.7 if j > 1 and b[j - 2] == cb else 1       # doubled letter missed
            v = min(prev[j] + dele, cur[j - 1] + ins, prev[j - 1] + sub)
            if i > 1 and j > 1 and ca == b[j - 2] and a[i - 2] == cb and ca != cb:
                v = min(v, prev2[j - 2] + 0.7)                 # swapped letters
            cur.append(v)
        prev2, prev = prev, cur
    return prev[-1]


def closest(word, candidates, strict=False):
    """Best (candidate, cost) within a length-scaled budget, or None.
    Ties return None unless one candidate shares the first letter: don't guess."""
    n = len(word)
    if n < 3:
        return None
    budget = 0.8 if n <= 4 else (1.0 if strict or n <= 6 else 1.8)
    scored = []
    for c in candidates:
        if abs(len(c) - n) <= 2 and c != word:
            d = distance(word, c)
            if d <= budget:
                scored.append((d, c[:1] != word[:1], sorted(c) != sorted(word), c))
    scored.sort()
    if not scored or (len(scored) > 1 and scored[0][:3] == scored[1][:3]):
        return None
    return scored[0][3], scored[0][0]


def nearest_word(word, choices, *, report_ties=False):
    """Unique nearby spelling, with a wider allowance for longer commands."""
    n = len(word)
    if n < 3 or n > 40 or word in choices:
        return None
    limit = 1.0 if n <= 5 else 1.6 if n <= 7 else 2.0
    ranked = sorted((round(distance(word, c), 3), word[0] != c[0], c) for c in choices
                    if abs(n - len(c)) <= 2 and len(c) >= 3)
    if not ranked or ranked[0][0] > limit:
        return None
    if len(ranked) > 1 and ranked[0][:2] == ranked[1][:2]:
        if report_ties:
            options = ", ".join(c for d, initial, c in ranked if (d, initial) == ranked[0][:2])
            raise ValueError(f"'{word}' could mean {options}. Please specify the command.")
        return None
    return ranked[0][2]

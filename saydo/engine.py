"""Decide whether input is a real command, a typo, or English; produce commands."""
import os
import re
import shlex
import shutil

from . import daily, intents, lexicon, media  # noqa: F401 (they register intents)
from .grammar import VOCAB, START_WORDS
from .intents import CHANGE, DANGER, SAFE, Cmd
from .paths import Fail, _on_disk
from .text import Tok, closest, tokenize, nearest_word

SHELL_CHARS = ("|", ">", "<", "&&", ";", "$(", "`")
READ_ONLY = {"ls", "pwd", "whoami", "cat", "head", "tail", "wc", "grep", "df", "du"}
BUILTINS = {"cd", "exit", "history", "alias", "export", "source", "type", "echo"}
# real executables (or verbs) whose name is also everyday English
ENGLISH_VERBS = set("read write append add create new edit overwrite replace empty lock sleep suspend logout google volume wifi trim cut clip convert merge join combine mute rotate resize compress shrink info keep reduce install remove update upgrade search open show find kill make move copy delete "
                    "play listen split divide create list rename extract run execute compress download count go start stop restart "
                    "shutdown reboot clear ping touch enter history where what who force check back".split())
ENGLISH_HINTS = set("the my to into folder directory file files all please".split())
# commands where a bare typed form should be run as typed
LITERAL = {"clear", "history", "pwd", "reboot", "touch", "ping", "mkdir", "cd", "ls", "cat"}
SHELL_VERBS = {"rm", "ls", "mv", "cp"}
NATURAL_MARKERS = {"to", "into", "in", "from", "of", "below", "under", "smaller",
                   "bigger", "larger", "greater", "more", "less", "over", "above", "than", "older", "newer"}
EXAMPLES = {"rm": "rm file.txt; rm files below 1MB",
            "ls": "ls -la; list .mp4 files",
            "mv": "mv source.txt destination.txt; move source.txt to downloads",
            "cp": "cp source.txt destination.txt; copy source.txt to downloads",
            "cut": "cut -b 1-3 file.txt; cut video.mp4 to 3 parts"}


def example_for(command):
    return EXAMPLES.get(command, f"{command} --help")


def is_command(word):
    return word in BUILTINS or shutil.which(word) is not None


def _raw(line, words):
    """Run what the user typed (through bash only when it needs a shell)."""
    risky = {"rm", "dd", "mkfs", "shutdown", "reboot", "kill", "pkill", "shred", "truncate"}
    plain = {os.path.basename(w) for w in words}
    risk = CHANGE
    if plain & risky or {"-delete", "-exec"} & set(words) or any(w.startswith("mkfs.") for w in plain):
        risk = DANGER
    elif words and words[0] in READ_ONLY and not any(c in line for c in SHELL_CHARS):
        risk = SAFE
    if any(c in line for c in SHELL_CHARS) or "$" in line or "*" in line or "~" in line:
        return Cmd(["bash", "-c", line], risk)
    return Cmd(shlex.split(line), risk)


TAKES_FILES = {"cat", "less", "more", "head", "tail", "wc", "stat", "file", "rm", "mv", "cp",
               "ls", "du", "xdg-open"}


def _complete_args(line, ctx):
    if any(c in line for c in SHELL_CHARS + ("$", "*", "~")):
        return line
    words = shlex.split(line)
    at = 1 if words[0] == "sudo" else 0
    if len(words) <= at or words[at] not in TAKES_FILES:
        return line
    end = len(words) - 1 if words[at] in ("mv", "cp") else len(words)
    changed = False
    for i in range(at + 1, end):
        w = words[i]
        if not w.startswith("-") and not w.isdigit() and not os.path.lexists(w):
            got = _on_disk(w, ctx, False, "any")
            if got:
                words[i], changed = got, True
    return shlex.join(words) if changed else line


def _run_as_typed(line, words, ctx):
    return _raw(_complete_args(line, ctx), words)


def _path_commands():
    names = set()
    for d in os.environ.get("PATH", "").split(os.pathsep):
        try:
            names.update(os.listdir(d))
        except OSError:
            pass
    return names


def fix_command(line, ctx):
    """'sl' -> ls, 'gti stauts' -> git status. None if nothing sensible."""
    head, _, rest = line.strip().partition(" ")
    new = head
    if not is_command(head):
        if head in lexicon.COMMON:
            return None             # spelled right, just not installed
        if head in lexicon.COMMAND_TYPOS:
            new = lexicon.COMMAND_TYPOS[head]
        else:
            hit = closest(head, lexicon.COMMON) or closest(head, _path_commands(), strict=True)
            if not hit:
                return None
            new = hit[0]
    parts = rest.split(" ")
    tool = parts[0] if new == "sudo" else new
    at = 1 if new == "sudo" else 0
    if new == "sudo" and parts[0] and not is_command(parts[0]):
        hit = closest(parts[0], lexicon.COMMON)
        if hit:
            parts[0] = tool = hit[0]
    subs = lexicon.SUBCOMMANDS.get(tool, "").split()
    if subs and len(parts) > at and parts[at] not in subs and not parts[at].startswith("-"):
        hit = closest(parts[at], subs)
        if hit:
            parts[at] = hit[0]
    out = " ".join([new, *parts]).strip()
    if out == line.strip():
        return None
    ctx.notes.append(f"typo: '{line.strip()}' -> '{out}'")
    return out


def clean(toks):
    """Drop politeness and rewrite set phrases, leaving quoted words alone."""
    def phrase_at(i, phrase):
        words = phrase.split()
        part = toks[i:i + len(words)]
        return len(part) == len(words) and all(not t.quoted and t.lower() == w for t, w in zip(part, words)) and len(words)

    changed = True
    while changed:
        changed = False
        for f in lexicon.FILLERS:
            n = phrase_at(0, f)
            if n and len(toks) > n:
                toks, changed = toks[n:], True
        for f in lexicon.TRAILERS:
            n = len(f.split())
            if len(toks) > n and phrase_at(len(toks) - n, f):
                toks, changed = toks[:-n], True
    if toks and not toks[-1].quoted and toks[-1].endswith("?"):
        toks = toks[:-1] + [Tok(toks[-1].rstrip("?"))]
    for old, new in [*lexicon.PHRASES, ("how many", "howmany"), ("how long", "howlong")]:
        i = 0
        while i < len(toks):
            n = phrase_at(i, old)
            if n:
                toks = toks[:i] + [Tok(w) for w in new.split()] + toks[i + n:]
            i += 1
    return [t for t in toks if t or t.quoted]


def natural_locations(tokens):
    """Normalize location wording only for the verbs that accept it."""
    if len(tokens) < 3 or tokens[0].quoted:
        return tokens
    verb = tokens[0].lower()
    classes = lexicon.CLASSES
    if verb in classes["find"]:
        for i in range(2, len(tokens) - 1):
            if not tokens[i].quoted and tokens[i].lower() == "for":
                return tokens[:1] + tokens[i + 1:] + [Tok("in")] + tokens[1:i]
    if (verb in classes["list"] | classes["find"] | classes["make"]
            and not tokens[-1].quoted and tokens[-1].lower() == "here"
            and tokens[-2].lower() not in ("in", "on", "inside", "from", "called", "named", "under")):
        if verb in classes["make"]:
            if len(tokens) < 4 or not any(lexicon.WORD_TYPOS.get(t.lower(), t.lower()) in classes["folder"] | classes["file"]
                                           for t in tokens[1:-2] if not t.quoted):
                return tokens
            return tokens[:-1]
        return tokens[:-1] + [Tok("in"), tokens[-1]]
    return tokens


def split_steps(line):
    """'make folder x then move a into it' -> two steps. Quotes are respected."""
    if any(c in line for c in SHELL_CHARS):
        return [line]
    steps, start, quote = [], 0, None
    verbs = "|".join(sorted(map(re.escape, ENGLISH_VERBS | set().union(*lexicon.CLASSES.values())), key=len, reverse=True))
    separators = rf'''"|'(?!\w)|(?<!\w)'|,?\s+(?:and\s+then|then|and\s+after\s+that)\s+|,?\s+and\s+(?=(?:please\s+)?(?:{verbs})\b)'''
    for m in re.finditer(separators, line, re.I):
        s = m.group()
        if s in "\"'":
            quote = None if quote == s else (quote or s)
        elif not quote:
            steps.append(line[start:m.start()])
            start = m.end()
    steps.append(line[start:])
    return [s for s in steps if s.strip()]


def _offer_install(name, ctx):
    try:
        pm = intents.manager()
    except Fail:
        return None
    if pm == "apt" and name in (intents.available_packages(pm) or ()):
        ctx.notes.append(f"'{name}' is not installed; install it?")
        return Cmd(intents.sudo(["apt", "install", name]))
    return None


def translate(line, ctx):
    """One step of input -> list of Cmd. Raises Fail."""
    line = line.strip()
    # sudo / git / docker ...: repair the second word of an otherwise real command
    head = line.split(" ")[0]
    if (head == "sudo" or head in lexicon.SUBCOMMANDS) and is_command(head):
        line = fix_command(line, ctx) or line
    toks = tokenize(line)
    if ctx.last:                    # "... then move a.txt into it"
        for i, t in enumerate(toks):
            if i and t == "it" and not t.quoted:
                toks[i] = Tok(ctx.last)
                toks[i].quoted = True
    if not toks:
        raise Fail("nothing to do")
    first = str(toks[0])
    words = [str(t) for t in toks]
    custom = ctx.user.get("aliases", {}).get(line)
    if custom:
        return [_raw(custom, custom.split())]
    plain = {lexicon.WORD_TYPOS.get(t.lower(), t.lower()) for t in toks[1:] if not t.quoted}
    empty_request = "empty" in plain and bool(plain & (lexicon.CLASSES["folder"] | lexicon.CLASSES["files"] | lexicon.CLASSES["file"]))
    if is_command(first) and first in SHELL_VERBS and not (plain & NATURAL_MARKERS or empty_request):
        return [_raw(line, words)]
    # 1. Unmistakably shell syntax: leave it alone.
    flags = any(w.startswith("-") and len(w) > 1 for w in words)
    outside = re.sub(r'''(?<!\w)(["'])(?:(?!\1).)*\1''', "", line)
    if is_command(first) and first != "cd" and (flags or any(c in outside for c in SHELL_CHARS)):
        return [_run_as_typed(line, words, ctx)]
    hints = {w.lower() for w in words[1:]} & ENGLISH_HINTS
    literal = is_command(first) and first not in ENGLISH_VERBS and not hints
    if literal and first not in VOCAB or first in LITERAL and not hints and (len(words) == 1 or os.path.exists(words[-1])):
        if first != "cd":
            return [_run_as_typed(line, words, ctx)]
    # 2. English.
    if len(toks) > 1 and not toks[0].quoted and toks[0].lower() in {"plese", "pleas", "pleae", "pleaes", "plesae"}:
        ctx.notes.append(f"read '{toks[0]}' as 'please'")
        toks = toks[1:]
    english = clean(toks)
    guessed_verb = None
    if english and not english[0].quoted and not flags and not any(c in outside for c in SHELL_CHARS):
        verb = english[0].lower()
        if (verb.isalpha() and verb not in VOCAB and verb not in lexicon.COMMAND_TYPOS
                and verb not in lexicon.COMMON and not is_command(verb)
                and not ctx.exists(english[0])):
            if any(intents._key(a) == intents._key(" ".join(words)) for a in intents.menu_apps()):
                return [intents._launch(ctx, " ".join(words))]
            try:
                guess = nearest_word(verb, START_WORDS, report_ties=True)
            except ValueError as exc:
                raise Fail(str(exc)) from exc
            if guess:
                guessed_verb = f"read '{english[0]}' as '{guess}'"
                english[0] = Tok(guess)
    english = natural_locations(english)
    ctx.last_words = {t.lower() for t in english if not t.quoted}
    error = None
    for fn, slots, fixes in intents.candidates(english):
        mark = len(ctx.notes)
        completed_mark = len(ctx.completed)
        chosen = ctx.chosen.copy()
        try:
            cmd = fn(ctx, slots)
            if guessed_verb:
                ctx.notes.insert(mark, guessed_verb)
            ctx.notes += [f"read '{a}' as '{b}'" for a, b in fixes]
            return cmd if isinstance(cmd, list) else [cmd]
        except Fail as e:
            error = error or e
            del ctx.notes[mark:]
            del ctx.completed[completed_mark:]
            ctx.chosen = chosen
    # 3. A real command we have no English reading for.
    if is_command(first):
        if (first in ENGLISH_VERBS or first in SHELL_VERBS) and len(words) > 1:
            raise error or Fail(f"I don't understand '{line}'. Try: {example_for(first)}")
        return [_run_as_typed(line, words, ctx)]
    if error:
        raise error
    # 4. The name of an app, a mistyped command, or something not installed yet.
    name = " ".join(words)
    apps = intents.menu_apps()
    if any(intents._key(a) == intents._key(name) for a in apps):
        return [intents._launch(ctx, name)]
    fixed = fix_command(line, ctx)
    if fixed:
        return translate(fixed, ctx)
    if len(words) <= 2:
        cmd = intents._launch(ctx, name)
        if cmd:
            return [cmd]
        offer = _offer_install(first, ctx) if len(words) == 1 else None
        if offer:
            return [offer]
    if first in lexicon.COMMON:
        raise Fail(f"{first} is not installed")
    raise Fail(f"I don't understand '{line}'")

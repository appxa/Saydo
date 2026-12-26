"""Turn phrases like 'the download folder' or 'all pdf files' into real paths."""
import glob
import json
import os
import pwd
import re
import subprocess

from .lexicon import CLASSES, DETERMINERS, FILE_TYPES, FOLDERS, PLACES
from .text import Tok, closest, nearest_word


class Fail(Exception):
    """Understood the intent, but cannot safely carry it out. Shown to the user."""


class Stop(Exception):
    """Ambiguous or cancelled: stop here, don't try another reading."""


class Ctx:
    def __init__(self, user=None):
        self.user = user or {}
        self.notes = []          # guesses the user should see
        self.completed = []      # partial names that were filled in
        self.chooser = None      # function(typed, matches) -> match or None
        self.menu = None         # function(title, rows) -> index or None
        self.chosen = {}         # so one name is only asked about once
        self.planned = set()     # paths earlier steps would create (dry run)
        self.last = None         # last thing created, for "it"
        self.found = []           # music paths from the most recent search
        self.preview_matches = False

    def exists(self, p):
        return os.path.lexists(p) or os.path.abspath(p) in self.planned

    def isdir(self, p):
        return os.path.isdir(p) or os.path.abspath(p) in self.planned


def folder_path(name, ctx):
    custom = ctx.user.get("folders", {}).get(name)
    if custom:
        return os.path.expanduser(custom)
    if name not in FOLDERS:
        return None
    key, fallback = FOLDERS[name]
    home = os.path.expanduser("~")
    if key:
        try:
            with open(os.path.join(home, ".config/user-dirs.dirs")) as f:
                m = re.search(rf'^XDG_{key}_DIR="(.*)"', f.read(), re.M)
            if m:
                return m.group(1).replace("$HOME", home)
        except OSError:
            pass
    return os.path.join(home, fallback) if fallback else home


def _strip(toks):
    toks = list(toks)
    while len(toks) > 1 and not toks[0].quoted and toks[0].lower() in DETERMINERS:
        toks = toks[1:]
    return toks


def _join(toks):
    return " ".join(toks)


def complete(path, ctx, dirs_only=False):
    """'file1' -> file1.txt or file1_abc.txt. Asks when more than one fits."""
    if (path, dirs_only) in ctx.chosen:
        return ctx.chosen[path, dirs_only]
    head, tail = os.path.split(path)
    low = tail.lower()
    if not low or any(c in tail for c in "*?["):
        return None
    try:
        names = os.listdir(head or ".")
    except OSError:
        return None
    hits = [n for n in names if n.lower().startswith(low)
            and (tail.startswith(".") or not n.startswith("."))
            and (not dirs_only or os.path.isdir(os.path.join(head, n)))]
    # file1 means file1.txt / file1_x.txt before it means file10.txt
    whole = [n for n in hits if not (low[-1].isalnum() and n[len(low):len(low) + 1].isalnum())]
    hits = sorted(whole or hits)
    if not hits:
        return None
    found = [os.path.join(head, n) for n in hits]
    if len(found) == 1:
        pick = found[0]
    elif ctx.chooser:
        pick = ctx.chooser(path, found)
        if not pick:
            raise Stop("cancelled")
    else:
        more = ", ..." if len(found) > 8 else ""
        raise Stop(f"'{path}' matches several: {', '.join(found[:8])}{more} (type more of the name)")
    ctx.chosen[path, dirs_only] = pick
    ctx.completed.append(f"'{path}' -> '{pick}'")
    return pick


def _key(name):
    """Case, spaces, - and _ don't matter when matching: 'Shot Cut' == 'shotcut'."""
    return re.sub(r"[ _-]", "", name.lower()) or name


def _note(log, message):
    if message not in log:
        log.append(message)


def _on_disk(path, ctx, fuzzy, partial=None):
    """Best real match for a path, fixing every folder in it, not just the last name."""
    path = os.path.expanduser(path)
    if ctx.exists(path):
        return path
    parts = [p for p in path.split("/") if p]
    cur = "/" if path.startswith("/") else ""
    guessed = len(ctx.notes)
    for i, part in enumerate(parts):
        last = i == len(parts) - 1
        here = os.path.join(cur, part)
        if ctx.exists(here):
            cur = here
            continue
        dirs_only = not last or partial == "dir"
        try:
            names = [n for n in os.listdir(cur or ".")
                     if not dirs_only or os.path.isdir(os.path.join(cur, n))]
        except OSError:
            return None
        same = sorted(n for n in names if _key(n) == _key(part))
        if not same:
            # "Downloads/x" typed while already inside Downloads
            std = not cur and not last and folder_path(part.lower(), ctx)
            if std and os.path.isdir(std):
                cur = std
                continue
            if partial:
                got = complete(here, ctx, dirs_only)
                if got:
                    cur = got
                    continue
            if fuzzy:
                keys = {_key(n): n for n in names}
                hit = closest(_key(part), keys, strict=True)
                if hit and re.findall(r"\d+", hit[0]) == re.findall(r"\d+", _key(part)):
                    _note(ctx.notes, f"'{part}' not found, using '{keys[hit[0]]}'")
                    cur = os.path.join(cur, keys[hit[0]])
                    continue
            # a misspelled standard folder at the start: "downlods/x"
            alias = fuzzy and not cur and not last and closest(part.lower(), FOLDERS, strict=True)
            if alias and os.path.isdir(folder_path(alias[0], ctx)):
                _note(ctx.notes, f"read '{part}' as the {alias[0]} folder")
                cur = folder_path(alias[0], ctx)
                continue
            return None
        if len(same) > 1:
            found = [os.path.join(cur, n) for n in same]
            pick = ctx.chooser and ctx.chooser(part, found)
            if not pick:
                raise Stop(f"'{part}' matches several: {', '.join(found)}")
            cur = pick
        else:
            cur = os.path.join(cur, same[0])
    if not cur:
        return None
    if len(ctx.notes) == guessed and os.path.normpath(cur) != os.path.normpath(path):
        _note(ctx.completed, f"'{path}' -> '{cur}'")
    return cur


def _typed_files(words, ctx):
    """'all pdf files [in X]', 'everything in X', 'images in X' -> glob list, else None."""
    low = [w.lower() for w in words]
    base = "."
    for i, w in enumerate(low):
        if w in ("in", "from", "inside") and i:
            base = directory(words[i + 1:], ctx)
            low = low[:i]
            break
    had_all = bool(low) and low[0] in ("all", "every", "everything")
    if had_all:
        low = low[1:]
    low = [w for w in low if w not in DETERMINERS and w != "of"]
    generic = CLASSES["files"] | CLASSES["file"]
    plural = bool(low) and (low[-1] in ("files", "documents") or
                            (low[-1].endswith("s") and low[-1][:-1] in FILE_TYPES))
    if had_all and (not low or (len(low) == 1 and low[0] in ("files", "stuff", "contents", "items"))):
        exts = None
    elif (had_all or plural) and low:
        kind = low[0].lstrip("*.").rstrip("s") if low[0] not in FILE_TYPES else low[0]
        if len(low) > 2 or (len(low) == 2 and low[1] not in generic) or kind not in FILE_TYPES:
            return None
        exts = FILE_TYPES[kind].split()
    else:
        return None
    hits = sorted(glob.glob(os.path.join(glob.escape(base), "*")))
    if exts:
        hits = [h for h in hits if os.path.isfile(h) and h.rsplit(".", 1)[-1].lower() in exts]
    if not hits:
        raise Fail(f"no matching files in {base}")
    return hits


USB_NAMES = {
    "usb", "usb drive", "flash drive", "flash dive", "sdb1", "drive sdb1",
    "usb stick", "thumb drive", "pen drive", "pendrive", "flashdrive",
    "thumbdrive", "usb flash drive", "usb disk", "memory stick", "usb key",
    "usb device", "usb dive", "usb drvie", "flash drvie", "flash disk",
}


def _near_location(toks, ctx):
    """Only guess locations in folder slots. Keep literal names and paths intact."""
    if not toks or any(getattr(t, "quoted", False) for t in toks):
        return toks
    phrase = _join(_strip(toks)).lower()
    if phrase in USB_NAMES or ctx.exists(_join(toks)) or ctx.exists(_join(_strip(toks))):
        return toks
    guess = None
    if phrase in {"ubs", "usbb", "us b"}:
        guess = "usb"
    elif phrase in {"hre", "heer", "herre", "heere", "ehre"}:
        guess = "here"
    elif " " in phrase and phrase.replace(" ", "").isalpha():
        guess = nearest_word(phrase, {name for name in USB_NAMES if " " in name})
    if guess:
        _note(ctx.notes, f"read '{phrase}' as '{guess}'")
        return [Tok(w) for w in guess.split()]
    return toks


def _place_alias(toks, ctx):
    if any(getattr(t, "quoted", False) for t in toks):
        return None
    if _join(toks).lower() in ("this folder", "this directory"):
        return "."
    phrase = _join(_strip(toks)).lower()
    if phrase in ("here", "right here", "current folder", "current directory", "working directory"):
        return "."
    if phrase in USB_NAMES:
        custom = ctx.user.get("folders", {}).get("drive sdb1")
        mount = os.path.expanduser(custom) if custom else _mounted_device("sdb1")
        if not mount or not os.path.isdir(mount):
            raise Stop("USB drive unavailable. Mount /dev/sdb1 or check the drive sdb1 mapping.")
        return mount
    return None


def locate(toks, ctx, fuzzy=True, partial="any"):
    """Resolve a phrase naming one existing thing. Returns a path or None."""
    if len(toks) == 1 and toks[0].quoted:
        return _on_disk(toks[0], ctx, False)
    alias = _place_alias(toks, ctx)
    if alias:
        return alias
    exact = os.path.expanduser(_join(toks))
    if ctx.exists(exact):
        return exact
    toks = _strip(toks)
    low = [t.lower() for t in toks]
    # "notes.txt in downloads" / "x from the desktop"
    for i in range(len(toks) - 2, 0, -1):
        if low[i] in ("in", "from", "inside", "on"):
            base = directory(toks[i + 1:], ctx, must=False)
            if base:
                inner = _strip(toks[:i])
                got = locate([Tok(os.path.join(base, _join(inner)))], ctx, fuzzy, partial)
                if got:
                    return got
    kind = None
    noun = CLASSES["folder"] | CLASSES["file"]
    if len(low) > 1 and low[-1] in noun:
        kind, toks, low = low[-1], toks[:-1], low[:-1]
    if len(low) > 1 and low[0] in noun:
        kind, toks, low = low[0], toks[1:], low[1:]
    if len(low) > 1 and low[0] in ("called", "named"):
        toks, low = toks[1:], low[1:]
    name = _join(toks)
    if ctx.exists(os.path.expanduser(name)):
        return os.path.expanduser(name)
    if len(low) == 1:
        if low[0] in PLACES:
            return PLACES[low[0]]
        std = folder_path(low[0], ctx)
        if std:
            return std
    found = _on_disk(name, ctx, fuzzy, partial)
    if found:
        return found
    if fuzzy and len(low) == 1 and kind not in CLASSES["file"]:
        hit = closest(low[0], FOLDERS, strict=False)
        if hit:
            ctx.notes.append(f"read '{name}' as the {hit[0]} folder")
            return folder_path(hit[0], ctx)
    return None


def _mounted_device(name):
    try:
        result = subprocess.run(
            ["lsblk", "--json", "--output", "NAME,MOUNTPOINTS", f"/dev/{name}"],
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True,
        )
        if result.returncode:
            return None
        devices = json.loads(result.stdout).get("blockdevices", [])
        mounts = [path for device in devices for path in (device.get("mountpoints") or []) if path]
        if len(mounts) > 1:
            raise Fail(f"drive {name} has several mount points; specify its folder path")
        return mounts[0] if mounts and os.path.isdir(mounts[0]) else None
    except (OSError, ValueError):
        return None


def directory(toks, ctx, must=True):
    toks = _near_location(toks, ctx)
    alias = _place_alias(toks, ctx)
    if alias:
        return alias
    words = [str(t) for t in _strip(toks)]
    if len(words) == 2 and words[0].lower() == "drive":
        name = words[1]
        if name.startswith(("/", "~", "./")) and not name.startswith("/dev/"):
            path = os.path.expanduser(name)
            if os.path.isdir(path):
                return path
            raise Fail(f"no folder called '{path}'; mount the drive or specify its folder")
        name = name[5:] if name.startswith("/dev/") else name
        if re.fullmatch(r"[a-z]:?|[a-z][a-z0-9_-]*\d+", name, re.I):
            label = f"drive {name.lower().rstrip(':')}"
            custom = ctx.user.get("folders", {}).get(label)
            if custom:
                path = os.path.expanduser(custom)
                if os.path.isdir(path):
                    return path
                raise Fail(f"{label} is not available at '{path}'")
            letter = name[0].upper() if re.fullmatch(r"[C-Z]:?", name, re.I) else None
            device = f"sda{ord(letter) - ord('C') + 1}" if letter else name
            if len(name) > 2 or letter:
                mounted = _mounted_device(device)
                if mounted:
                    return mounted
            username = pwd.getpwuid(os.getuid()).pw_name
            roots = (f"/media/{username}", f"/run/media/{username}", "/media", "/mnt")
            matches = []
            for root in roots:
                try:
                    matches += [os.path.join(root, entry.name) for entry in os.scandir(root)
                                if entry.name.lower().rstrip(":") == name.lower().rstrip(":") and entry.is_dir()]
                except OSError:
                    pass
            if len(matches) == 1:
                return matches[0]
            if matches:
                raise Fail(f"{label} matches multiple folders; use the full mount path")
            if letter:
                raise Fail(f"{label} maps to {device}, but it has no mounted folder; mount it or specify its path")
            if len(name) == 1 or name.endswith(":"):
                raise Fail(f"can't identify {label} on Linux; give its mount path or map it in user.json")
            raise Fail(f"no mounted folder for {label}; mount the partition or specify its folder path")
    if len(words) == 1 and re.fullmatch(
        r"[C-Z]:?|(?:sd|hd|vd)[a-z]+\d+|nvme\d+n\d+p\d+|mmcblk\d+p\d+", words[0], re.I
    ):
        if os.path.isdir(words[0]):
            return words[0]
        return directory([Tok("drive"), Tok(words[0])], ctx)
    got = locate(toks, ctx, partial="dir")
    if got and (got == "-" or ctx.isdir(got)):
        return got
    if must:
        raise Fail(f"no folder called '{_join(_strip(toks))}'")
    return None


def sources(toks, ctx):
    """One or more existing things: 'a.txt, b.txt and c.txt', 'all images'."""
    alias = _place_alias(toks, ctx)
    if alias:
        return [alias]
    whole = os.path.expanduser(_join(toks))
    if ctx.exists(whole):
        return [whole]
    groups, cur = [], []
    for t in toks:
        if not t.quoted and t.lower() in (",", "and", "&"):
            groups.append(cur)
            cur = []
        else:
            cur.append(t)
    groups.append(cur)
    out = []
    for g in filter(None, groups):
        if len(g) == 1 and not g[0].quoted and any(c in g[0] for c in "*?["):
            hits = sorted(glob.glob(os.path.expanduser(g[0])))
            if not hits:
                raise Fail(f"nothing matches {g[0]}")
            out += hits
            continue
        typed = None if (len(g) == 1 and g[0].quoted) else _typed_files(_strip(g), ctx)
        if typed:
            out += typed
            continue
        got = locate(g, ctx)
        if not got:
            # "a.txt b.txt": several plain names with no separator
            each = [locate([t], ctx, fuzzy=False) for t in g]
            if len(g) > 1 and all(each):
                out += each
                continue
            raise Fail(f"can't find '{_join(_strip(g))}'")
        out.append(got)
    return out


def _fix_parent(path, ctx, fuzzy=False):
    head, tail = os.path.split(path.rstrip("/"))
    if head and not ctx.exists(head):
        got = _on_disk(head, ctx, fuzzy, "dir" if fuzzy else None)
        if got:
            return os.path.join(got, tail)
    return path


def new_path(toks, ctx):
    """A name that may not exist yet: 'notes in documents', 'a folder called x'."""
    toks = _strip(toks)
    if len(toks) > 1 and toks[0].lower() in ("called", "named"):
        toks = toks[1:]
    for i in range(len(toks) - 2, 0, -1):
        if toks[i].lower() in ("in", "inside", "on", "under") and not toks[i].quoted:
            base = directory(toks[i + 1:], ctx)
            return _fix_parent(os.path.normpath(os.path.join(base, _join(_strip(toks[:i])))), ctx)
    return _fix_parent(os.path.expanduser(_join(toks)), ctx)


def destination(toks, ctx):
    """(path, is_existing_dir). Never turns 'X folder' into a rename."""
    toks = _near_location(toks, ctx)
    got = locate(toks, ctx, fuzzy=False, partial=None)
    if got:
        return got, ctx.isdir(got)
    words = [t.lower() for t in _strip(toks)]
    wants_dir = bool(set(words) & CLASSES["folder"]) and not any(t.quoted for t in toks)
    marks = len(ctx.notes), len(ctx.completed)
    got = locate(toks, ctx, fuzzy=True, partial="dir")
    if got and ctx.isdir(got):
        return got, True
    del ctx.notes[marks[0]:], ctx.completed[marks[1]:]
    text = _join(_strip(toks))
    path = _fix_parent(new_path(toks, ctx), ctx, fuzzy=True)
    parent = os.path.dirname(path.rstrip("/"))
    if wants_dir or text.endswith("/") or (parent and not ctx.isdir(parent)):
        want = path.rstrip("/") if text.endswith("/") or wants_dir else parent
        want = f'"{want}"' if " " in want else want
        raise Fail(f"no folder like '{text}'. To create it: saydo make folder {want}")
    return path, False

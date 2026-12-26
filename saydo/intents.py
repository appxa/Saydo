"""Each intent: patterns + a builder returning an argv list.
To teach saydo something new, add one @intent function."""
import glob
import os
import re
import shlex
import shutil
import subprocess
import sys

from .grammar import compile_pattern, match
from .lexicon import CATEGORIES, CATEGORY_ALIASES, CLASSES, FILE_TYPES, FOLDERS, PACKAGES, PM_OVERRIDES, WORD_TYPOS
from .text import Tok
from .paths import _key, Ctx, Fail, Stop, destination, directory, folder_path, locate, new_path, sources
from .text import closest

SAFE, CHANGE, DANGER = 0, 1, 2
INTENTS = []


class Cmd:
    def __init__(self, argv, risk=CHANGE, creates=(), display=None, search=False, by_size=False, quiet=False, collect=False):
        self.by_size = by_size     # sort "size<tab>name" output, biggest first
        self.quiet = quiet
        self.collect = collect
        self.argv, self.risk, self.creates = argv, risk, creates
        self.display, self.search = display, search     # search: exit 1 means "no matches"


def intent(*patterns):
    def deco(fn):
        for p in patterns:
            INTENTS.append((compile_pattern(p), fn))
        return fn
    return deco


def fixed(argv, *patterns, risk=SAFE, root=False):
    intent(*patterns)(lambda ctx, s: Cmd(sudo(argv.split()) if root else argv.split(), risk))


def sudo(argv):
    return argv if os.geteuid() == 0 else ["sudo"] + argv


def arg(p):
    """Stop a file called '-rf' being read as an option."""
    return "./" + p if p.startswith("-") and p != "-" else p


# ---------- files ----------
def _transfer(tool, ctx, s):
    srcs = sources(s["src"], ctx)
    dst, isdir = destination(s["dst"], ctx)
    if len(srcs) > 1 and not isdir:
        raise Fail("several sources need an existing destination folder")
    flags = ["-i"]
    if tool == "cp" and any(os.path.isdir(p) for p in srcs):
        flags.append("-r")
    made = [os.path.abspath(os.path.join(dst, os.path.basename(p)) if isdir else dst) for p in srcs]
    return Cmd([tool, *flags, *map(arg, srcs), arg(dst)], creates=made)


intent("@move {src} ?over to|into|in|onto {dst}")(lambda c, s: _transfer("mv", c, s))
intent("@copy {src} ?over to|into|in|onto {dst}", "@copy {src} as {dst}",
       "make ?a copy of {src} in|to|as|at {dst}")(lambda c, s: _transfer("cp", c, s))
# "copy X here" / "move X here" need no "to"
intent("@copy {src} here", "bring|fetch {src} ?to here")(
    lambda c, s: _transfer("cp", c, {**s, "dst": [Tok("here")]}))
intent("@move {src} here")(lambda c, s: _transfer("mv", c, {**s, "dst": [Tok("here")]}))
intent("back|backup ?up {src}")(lambda c, s: _backup(c, s))


def _backup(ctx, s):
    src = sources(s["src"], ctx)
    if len(src) != 1:
        raise Fail("back up one thing at a time")
    p = src[0].rstrip("/")
    return Cmd(["cp", "-i", *(["-r"] if os.path.isdir(p) else []), arg(p), arg(p + ".bak")])


@intent("rename {src} to|as|into {dst}", "change ?name of {src} to {dst}")
def _rename(ctx, s):
    src = locate(s["src"], ctx)
    if not src:
        raise Fail("can't find what you want to rename")
    dst = new_path(s["dst"], ctx)
    if os.path.dirname(dst) == "":
        dst = os.path.join(os.path.dirname(src), dst)
    if ctx.isdir(dst):
        raise Fail(f"'{dst}' is an existing folder; say 'move' if you meant that")
    return Cmd(["mv", "-i", arg(src), arg(dst)], creates=[os.path.abspath(dst)])


@intent("@delete ?all empty @folder|@files", "@delete ?all @folder|@files empty",
        "@delete ?all empty @folder|@files in|inside {dir}",
        "@delete ?all @folder|@files empty in|inside {dir}")
def _delete_empty(ctx, s):
    folders = bool(ctx.last_words & CLASSES["folder"])
    base = directory(s["dir"], ctx) if "dir" in s else "."
    paths = []
    with os.scandir(base) as entries:
        for entry in entries:
            if entry.name.startswith(".") or entry.is_symlink():
                continue
            if folders and entry.is_dir(follow_symlinks=False):
                with os.scandir(entry.path) as contents:
                    if not any(contents):
                        paths.append(os.path.join(base, entry.name) if base != "." else "./" + entry.name)
            elif not folders and entry.is_file(follow_symlinks=False) and entry.stat(follow_symlinks=False).st_size == 0:
                paths.append(os.path.join(base, entry.name) if base != "." else "./" + entry.name)
    if not paths:
        raise Fail("no empty folders" if folders else "no empty files")
    return Cmd(["rmdir" if folders else "rm", "--", *sorted(paths)], DANGER)


@intent("@delete ?all @files below|under|smaller|less|bigger|larger|greater|more|over|above ?than {size}")
def _delete_sized_files(ctx, s):
    match = re.fullmatch(r"(\d+(?:\.\d+)?)\s*([kmg])i?b?", " ".join(s["size"]).lower())
    if not match:
        raise Fail("give a size, for example: rm files below 1MB")
    limit = int(float(match[1]) * 1024 ** " kmg".index(match[2]))
    if limit <= 0:
        raise Fail("the size must be greater than zero")
    bigger = bool(ctx.last_words & {"bigger", "larger", "greater", "more", "over", "above"})
    paths = sorted("./" + e.name for e in os.scandir(".")
                   if not e.name.startswith(".") and e.is_file(follow_symlinks=False)
                   and (e.stat(follow_symlinks=False).st_size > limit if bigger
                        else e.stat(follow_symlinks=False).st_size < limit))
    if not paths:
        raise Fail("no matching files in the current folder")
    return Cmd(["rm", "--", *paths], DANGER)


@intent("@delete {src}")
def _delete(ctx, s):
    if any(not t.quoted and WORD_TYPOS.get(t.lower(), t.lower()) == "empty" for t in s["src"]) and any(
            not t.quoted and t.lower() in (CLASSES["folder"] | CLASSES["files"] | CLASSES["file"])
            for t in s["src"]):
        raise Fail("try: rm empty folders (in the current folder)")
    if any(not t.quoted and t.lower() in ("below", "under", "smaller", "less", "bigger", "larger", "greater", "more", "over", "above")
           for t in s["src"]):
        raise Fail("give a size filter, for example: rm files below 1MB")
    srcs = sources(s["src"], ctx)
    home, cwd = os.path.realpath(os.path.expanduser("~")), os.path.realpath(".")
    for p in srcs:
        r = os.path.realpath(p)
        if r in ("/", home) or (cwd + "/").startswith(r + "/") or os.path.dirname(r) == "/":
            raise Fail(f"refusing to delete '{p}'")
    rec = ["-r"] if any(os.path.isdir(p) and not os.path.islink(p) for p in srcs) else []
    return Cmd(["rm", *rec, "--", *srcs], DANGER)


@intent("@make ?new @folder ?called|named {name}", "mkdir {name}")
def _mkdir(ctx, s):
    p = new_path(s["name"], ctx)
    return Cmd(["mkdir", "-p", arg(p)], creates=[os.path.abspath(p)])


@intent("@make ?new ?empty @file ?called|named {name}", "touch {name}")
def _touch(ctx, s):
    p = new_path(s["name"], ctx)
    return Cmd(["touch", arg(p)], creates=[os.path.abspath(p)])


fixed("cd ..", "go up one folder|directory|level", "go ?to ?the parent folder|directory", risk=SAFE)
fixed("cd -", "take me back", "go back", "go ?to ?the previous folder|directory", risk=SAFE)


@intent("go ?to|into {dir}", "cd {dir}", "go {dir}", "enter {dir}")
def _cd(ctx, s):
    return Cmd(["cd", arg(directory(s["dir"], ctx))], SAFE)


# Size and name only: no permissions, owners or dates.
LISTING = """
import os, sys
folder, exts, unit, hidden = sys.argv[1:5]
exts = tuple(exts.split())
def human(n):
    if unit:
        return "%.1f %sB" % (n / 1024 ** " KMG".index(unit), unit)
    for u in "BKMG":
        if n < 1024 or u == "G":
            return ("%d%s" if u == "B" else "%.1f%s") % (n, u)
        n /= 1024
rows = []
for e in os.scandir(folder):
    if (e.name.startswith(".") and not hidden) or (exts and not (e.is_file() and e.name.lower().endswith(exts))):
        continue
    size = -1 if e.is_dir() else e.stat(follow_symlinks=False).st_size
    rows.append((size, e.name + ("/" if size < 0 else "")))
for size, name in sorted(rows, key=lambda r: (-r[0], r[1].lower())):
    print("%11s  %s" % ("folder" if size < 0 else human(size), name))
"""


def listing(folder=".", exts=(), unit="", hidden=False):
    what = " ".join(exts) if exts else "files"
    return Cmd([sys.executable, "-c", LISTING, folder, " ".join(exts), unit, "1" if hidden else ""],
               SAFE, display=f"list {what} in {folder}" + (f" (sizes in {unit}B)" if unit else ""), quiet=True)


def parse_listing(ctx, toks):
    """'.mp4 files in downloads with size in MB' -> (folder, extensions, unit)."""
    words = [str(t) for t in toks]
    low = [w.lower() for w in words]
    if low[:1] == ["of"]:
        words, low = words[1:], low[1:]
    unit = ""
    for i, w in enumerate(low):
        if w in ("kb", "mb", "gb") and i and low[i - 1] == "in":
            unit = w[0].upper()
            del words[i - 1:i + 1], low[i - 1:i + 1]
            break
    keep = [i for i, w in enumerate(low) if w not in ("with", "size", "sizes", "their", "and", "only")]
    words, low = [words[i] for i in keep], [low[i] for i in keep]
    folder = "."
    for i, w in enumerate(low):
        if w in ("in", "inside", "from", "of", "on"):
            folder = directory([Tok(x) for x in words[i + 1:]], ctx)
            low = low[:i]
            break
    exts = []
    file_request = any(w in ("file", "files") for w in low)
    known_extensions = set(" ".join(FILE_TYPES.values()).split())
    types = [w for w in low if w not in ("all", "the", "my", "file", "files", ",")]
    for w in low:
        if w in ("all", "the", "my", "file", "files", ","):
            continue
        kind = w if w in FILE_TYPES else w.rstrip("s")
        if w.startswith((".", "*.")):
            exts.append("." + w.lstrip("*."))
        elif kind in FILE_TYPES:
            exts += ["." + e for e in FILE_TYPES[kind].split()]
        elif w.isalnum() and (w in known_extensions or file_request and len(types) == 1 and len(w) <= 8):
            exts.append("." + w)
        else:
            raise Fail(f"I don't know the file type '{w}' (try: list .{w} files)")
    return folder, exts, unit


@intent("@list", "@list ?all @files", "what's here")
def _ls(ctx, s):
    return listing()


@intent("@list ?all {what}", "what's in|inside|on {what}", "show what's in|inside|on {what}")
def _ls_some(ctx, s):
    toks = s["what"]
    got = locate(toks, ctx, fuzzy=False, partial=None)
    if got and os.path.isdir(got):
        return listing(got)
    try:
        return listing(*parse_listing(ctx, toks))
    except Fail:
        d = locate(toks, ctx, partial="dir")
        if d and os.path.isdir(d):
            return listing(d)
        raise


intent("@list ?all hidden @files", "@list ?all @files including hidden")(lambda c, s: listing(hidden=True))


# ---------- what is installed ----------
@intent("?@list ?of ?all ?my installed apps|applications|programs|software", "@list ?of ?all ?my apps|applications|programs",
        "what apps|applications|programs|software ?are installed")
def _apps_installed(ctx, s):
    names = sorted(menu_apps(), key=str.lower)
    if not names:
        raise Stop("no applications menu found; try: list installed packages")
    return Cmd(["printf", "%s\\n", *names], SAFE, display=f"list {len(names)} installed apps", quiet=True)


@intent("?@list ?of ?all ?my installed packages", "@list ?of ?all ?my packages",
        "what packages ?are installed")
def _packages_installed(ctx, s):
    pm = manager()
    query = {"apt": ["dpkg-query", "-W", "-f=${binary:Package}\\t${Version}\\n"], "pacman": ["pacman", "-Q"],
             "apk": ["apk", "info", "-v"]}.get(pm, ["rpm", "-qa"])
    return Cmd(query, SAFE, quiet=True)


@intent("is {name} installed")
def _is_installed(ctx, s):
    pm, name = manager(), "-".join(t.lower() for t in s["name"])
    found = find_installed(pm, name, installed_packages(pm) or set())
    lines = [f"yes: {p}" for p in found] or [f"no: {name} is not installed"]
    return Cmd(["printf", "%s\\n", *lines], SAFE, display=f"check whether {name} is installed")


intent("add ?new package|app|application {pkg}")(lambda c, s: _install(c, s))


@intent("@show ?contents ?of {file}")
def _cat(ctx, s):
    p = locate(s["file"], ctx)
    if not p:
        raise Fail("can't find that file")
    return Cmd(["ls", "-l", arg(p)] if os.path.isdir(p) else ["cat", arg(p)], SAFE)


@intent("@list ?all {what}")
def _ls_type(ctx, s):
    return Cmd(["ls", "-ld", "--", *sources(s["what"], ctx)], SAFE)


@intent("@show ?the first|top {n} lines of|from|in {file}", "@show ?the last|bottom {n} lines of|from|in {file}")
def _head(ctx, s):
    n = _int(s["n"])
    p = locate(s["file"], ctx)
    if not p:
        raise Fail("can't find that file")
    tool = "tail" if ctx.last_words & {"last", "bottom"} else "head"
    return Cmd([tool, "-n", str(n), arg(p)], SAFE)


def _int(toks):
    if len(toks) == 1 and toks[0].isdigit():
        return int(toks[0])
    raise Fail("expected a number")


@intent("@find ?all @file|@files|@folder called|named {name}", "@find ?all @file|@files|@folder called|named {name} in {dir}",
        "@find {name}", "@find {name} in|on {dir}", "where is {name}")
def _find(ctx, s):
    size_words = {*BIGGER, *SMALLER, "big", "large", "huge", "older", "newer"}
    if any(not t.quoted and t.lower() in size_words for t in s["name"]):
        tail = [Tok("in"), *s["dir"]] if "dir" in s else []
        return _find_filtered(ctx, {"query": s["name"] + tail})
    where = directory(s["dir"], ctx) if "dir" in s else "."
    if "dir" in s and s["name"][0].quoted:
        raise Fail("searching inside files")
    if "/" in s["name"][0]:
        raise Fail("that looks like a path, not a name")
    words = [t for t in s["name"] if t.lower() not in ("all", "the", "my", "files", "file")]
    if not words and "dir" in s and any(t.lower() == "files" for t in s["name"]):
        return Cmd(["find", where, "-type", "f"], SAFE)
    if words and not any(t.quoted for t in s["name"]):
        names = [t.lower() for t in words]
        type_name = names[0].lstrip(".")
        kinds = {e for group in FILE_TYPES.values() for e in group.split()}
        requested_type = type_name if type_name in FILE_TYPES or type_name in kinds else type_name.rstrip("s")
        type_query = len(names) == 1 and (names[0] != requested_type or
                     len(s["name"]) > 1 or names[0].startswith("."))
        type_query |= len(names) == 2 and names[1] in ("videos", "video", "images", "image", "songs", "song", "documents", "document")
        if type_query and requested_type in (FILE_TYPES.keys() | kinds):
            extensions = FILE_TYPES[requested_type].split() if requested_type in FILE_TYPES else [requested_type]
            patterns = [item for ext in extensions for item in ("-o", "-iname", f"*.{ext}")][1:]
            tests = ["(", *patterns, ")"] if len(extensions) > 1 else patterns
            return Cmd(["find", where, "-type", "f", *tests, "-print0"], SAFE,
                       quiet=True, search=True, collect=True)
    if len(words) != 1:
        raise Fail("give one name or pattern to find (quote it if it has spaces)")
    w = str(words[0])
    pat = w if any(c in w for c in "*?") else f"*{w}" if w.startswith(".") else (f"*.{w}" if w in ("pdf", "txt", "py", "md", "log") else f"*{w}*")
    return Cmd(["find", where, "-iname", pat], SAFE)


@intent("@find ?for ?text {text} in {where}", "grep for {text} in {where}")
def _grep(ctx, s):
    where = locate(s["where"], ctx)
    if not where or not (os.path.isfile(where) or s["text"][0].quoted or ctx.last_words & {"text", "word", "string", "grep"}):
        raise Fail("to search inside files, quote the text: find \"hello\" in notes.txt")
    words = [t for t in s["text"] if t.quoted or t.lower() not in ("text", "word", "string", "the")]
    return _search_text(" ".join(words), where)


# Word/OpenDocument files are zipped XML: pull out the paragraphs with the standard library.
OFFICE_TEXT = ("import re,sys,zipfile,html;z=zipfile.ZipFile(sys.argv[1]);"
               "n='word/document.xml' if 'word/document.xml' in z.namelist() else 'content.xml';"
               "x=re.sub(r'</(w:p|text:p|text:h)>',chr(10),z.read(n).decode());"
               "print(html.unescape(re.sub(r'<[^>]+>','',x)))")


def _search_text(text, where):
    """grep, converting documents to plain text first. Ignores capitals."""
    low = where.lower()
    if os.path.isfile(where) and low.endswith((".pdf", ".docx", ".odt")):
        if low.endswith(".pdf"):
            if not shutil.which("pdftotext"):
                raise Stop("reading PDFs needs pdftotext: saydo install poppler-utils")
            extract, shown = 'pdftotext -layout "$1" -', f"pdftotext -layout {shlex.quote(where)} -"
        else:
            extract = f'python3 -c {shlex.quote(OFFICE_TEXT)} "$1"'
            shown = f"(text of {shlex.quote(where)})"
        # the file and words are passed as arguments, never pasted into the script
        return Cmd(["bash", "-c", f'set -o pipefail; {extract} | grep -n -i -e "$2"', "saydo", where, text],
                   SAFE, display=f"{shown} | grep -n -i -e {shlex.quote(text)}", search=True)
    return Cmd(["grep", "-rni" if os.path.isdir(where) else "-ni", "--", text, where], SAFE, search=True)


@intent("count lines in|of {file}", "howmany lines ?are in {file}")
def _wc(ctx, s):
    p = locate(s["file"], ctx)
    if not p:
        raise Fail("can't find that file")
    return Cmd(["wc", "-l", arg(p)], SAFE)


@intent("@compress {src}", "@compress {src} into|to|as {out}")
def _zip(ctx, s):
    srcs = sources(s["src"], ctx)
    out = new_path(s["out"], ctx) if "out" in s else os.path.basename(os.path.abspath(srcs[0])) + ".tar.gz"
    if os.path.exists(out):
        raise Fail(f"{out} already exists")
    if out.endswith(".zip"):
        return Cmd(["zip", "-r", arg(out), *map(arg, srcs)])
    if not out.endswith((".tar.gz", ".tgz")):
        out += ".tar.gz"
    return Cmd(["tar", "-czf", out, "--", *srcs])


@intent("@extract {src}", "@extract {src} ?over to|into|in|onto {dst}")
def _unzip(ctx, s):
    p = locate(s["src"], ctx)
    if not p:
        raise Fail("can't find that archive")
    d = directory(s["dst"], ctx) if "dst" in s else None
    if p.lower().endswith(".zip"):
        return Cmd(["unzip", arg(p), *(["-d", d] if d else [])])
    if ".tar" in p or p.endswith(".tgz"):
        return Cmd(["tar", "--keep-old-files", "-xf", p, *(["-C", d] if d else [])])
    raise Fail("I only know .zip and .tar.* archives")


@intent("make {src} executable", "make {src} runnable")
def _chmod(ctx, s):
    return Cmd(["chmod", "+x", "--", *sources(s["src"], ctx)])


# ---------- files that are run or installed according to their extension ----------
INTERPRETERS = {".py": ["python3"], ".sh": ["bash"], ".js": ["node"], ".rb": ["ruby"],
                ".pl": ["perl"], ".php": ["php"], ".lua": ["lua"], ".jar": ["java", "-jar"]}
INSTALLERS = (".deb", ".rpm", ".flatpakref", ".whl")


def _install_file(ctx, path):
    low = path.lower()
    local = path if os.path.isabs(path) else "./" + path     # apt needs ./ to mean a file
    if low.endswith(".whl"):
        return Cmd(["python3", "-m", "pip", "install", local])
    if low.endswith(".flatpakref"):
        return Cmd(["flatpak", "install", local])
    pm = manager()
    if low.endswith(".deb") and pm == "apt":
        return Cmd(sudo(["apt", "install", local]))
    if low.endswith(".rpm") and pm in ("dnf", "zypper"):
        return Cmd(sudo([pm, "install", local]))
    raise Fail(f"{os.path.basename(path)} can't be installed with {pm}")


def _run_file(ctx, path, args):
    """The command that runs this file, or None if it isn't something runnable."""
    ext = os.path.splitext(path)[1].lower()
    local = path if os.path.isabs(path) else "./" + path
    if ext in INSTALLERS:
        return _install_file(ctx, path)
    if ext == ".py":    # prefer the project's own virtual environment
        for env in (".venv", "venv"):
            python = os.path.join(os.path.dirname(local), env, "bin", "python")
            if os.path.exists(python):
                return Cmd([python, local, *args])
    if ext in INTERPRETERS:
        return Cmd([*INTERPRETERS[ext], local, *args])
    if ext == ".appimage" and not os.access(path, os.X_OK):
        return [Cmd(["chmod", "+x", local]), Cmd([local, *args])]
    if os.path.isfile(path) and os.access(path, os.X_OK):
        return Cmd([local, *args])
    return None


def _installer_named(ctx, toks):
    """'x.deb', or 'x' when only a downloaded installer goes by that name."""
    name = " ".join(toks)
    if name.lower().endswith(INSTALLERS):
        path = locate(toks, ctx)
        if not path:
            raise Fail(f"can't find the file '{name}' here")
        return path
    if len(toks) != 1 or name.lower() in PACKAGES:
        return None
    found = sorted(n for n in os.listdir(".") if n.lower().startswith(name.lower())
                   and n.lower().endswith(INSTALLERS))
    if not found:
        return None
    if len(found) > 1:
        pick = ctx.chooser and ctx.chooser(name, found)
        if not pick:
            raise Stop(f"'{name}' matches several: {', '.join(found)}")
        found = [pick]
    ctx.completed.append(f"'{name}' -> '{found[0]}'")
    return found[0]


RUN_WORDS = {"run", "launch", "start", "execute"}


@intent("@open {target}")
def _open(ctx, s):
    words = " ".join(s["target"])
    if words.startswith(("http://", "https://", "www.")):
        return Cmd(["xdg-open", words])
    running = bool(ctx.last_words & RUN_WORDS)
    target, args = s["target"], []
    exact = os.path.expanduser(words)
    role = app_role(ctx, words) if not os.path.lexists(exact) and not any(t.quoted for t in target) else None
    if role:
        category, candidates = role
        launcher = _category_launcher(candidates)
        if launcher:
            return launcher
        raise Fail(f"no installed {category} found; install one or open an app by name")
    p = locate(target, ctx)
    if not p and running and len(target) > 1:        # run bot.py --port 80
        p = locate(target[:1], ctx)
        args = [str(t) for t in target[1:]] if p else []
    if p:
        if running and not os.path.isdir(p):
            cmd = _run_file(ctx, p, args)
            if cmd:
                return cmd
        if args:
            raise Fail(f"I don't know how to run '{p}' with arguments")
        return Cmd(["xdg-open", arg(p)])
    app = s["target"][-1].lower()
    if len(s["target"]) <= 2 and shutil.which(app):
        return Cmd([app])
    cmd = _launch(ctx, " ".join(target))
    if cmd:
        return cmd
    raise Fail(f"nothing called '{words}' to open")


@intent("@find ?all music|musics|songs|mp3|mp3s ?files in|from|on {dir}",
        "@find ?all music|musics|songs|mp3|mp3s ?files")
def _find_music(ctx, s):
    folder = directory(s["dir"], ctx) if "dir" in s else "."
    return Cmd(["find", arg(folder), "-type", "f", "-iname", "*.mp3", "-print0"],
               SAFE, display=f"find MP3 files in {folder}", quiet=True, search=True, collect=True)


# ---------- play media ----------
MEDIA = tuple("." + e for e in (FILE_TYPES["music"] + " " + FILE_TYPES["video"] + " m4v wmv flv opus aac").split())
PLAYERS = (["mpv"], ["vlc", "--play-and-exit"], ["ffplay", "-autoexit"], ["mplayer"])


def _media_named(ctx, name):
    """Partial or misspelled title -> media file, looking here, then Music, Videos, Downloads."""
    for folder in (".", *(folder_path(f, ctx) for f in ("music", "videos", "downloads"))):
        try:
            files = [n for n in os.listdir(folder) if n.lower().endswith(MEDIA)]
        except OSError:
            continue
        stems = {os.path.splitext(n)[0]: n for n in files}
        found = [n for n in files if _key(name) in _key(n)] or [stems[s] for s in _near_names(name, stems)]
        if found:
            paths = [n if folder == "." else os.path.join(folder, n) for n in sorted(found)]
            pick = _choose(ctx, name, paths, "files")
            ctx.completed.append(f"'{name}' -> '{pick}'")
            return pick
    return None


def _mp3_files(folder):
    try:
        with os.scandir(folder) as entries:
            return sorted(
                (entry.path if folder != "." else "./" + entry.name)
                for entry in entries
                if not entry.name.startswith(".")
                and entry.name.lower().endswith(".mp3")
                and entry.is_file(follow_symlinks=False)
            )
    except OSError:
        return []


def _playlist(files):
    for player in (("audacious", "-E"), ("vlc", "--play-and-exit"),
                   ("mpv",), ("mplayer",)):
        if shutil.which(player[0]):
            return Cmd([*player, *map(arg, files)], SAFE)
    raise Fail("install a playlist player such as Audacious, VLC, or mpv")


@intent("play them", "play these|those ?files|songs|tracks", "play ?the found songs|files|tracks")
def _play_found(ctx, s):
    if ctx.found:
        return _playlist(ctx.found)
    if ctx.preview_matches:
        return Cmd(["true"], SAFE, display="play MP3 files found by the previous step")
    raise Fail("no music tracks found to play; first say: find music in a folder")


@intent("play ?all mp3|.mp3 files", "play ?all songs|music",
        "play ?all mp3|.mp3 files in|from {dir}",
        "play ?all songs|music in|from {dir}")
def _play_mp3_playlist(ctx, s):
    folder = directory(s["dir"], ctx) if "dir" in s else "."
    files = _mp3_files(folder)
    if not files and folder == "." and "dir" not in s:
        folder = folder_path("music", ctx)
        files = _mp3_files(folder)
    if not files:
        raise Fail(f"no MP3 files in '{folder}'")
    return _playlist(files)


@intent("play ?the ?song|video|movie {target}")
def _play(ctx, s):
    toks = s["target"]
    name = " ".join(toks)
    if name.lower() in {"music", "songs", "mp3 files", ".mp3 files",
                        "all music", "all songs", "all mp3 files", "all .mp3 files"}:
        raise Fail("no MP3 files in the current or Music folder")
    exact = os.path.expanduser(name)
    if os.path.exists(exact):
        files = [exact]
    else:
        found = _media_named(ctx, name)
        files = [found] if found else sources(toks, ctx)
    wrong = [f for f in files if os.path.isfile(f) and not f.lower().endswith(MEDIA)]
    if wrong:
        raise Fail(f"'{wrong[0]}' isn't an audio or video file")
    for player in PLAYERS:
        if shutil.which(player[0]):
            if player[0] == "ffplay" and (len(files) > 1 or os.path.isdir(files[0])):
                continue
            return Cmd([*player, *map(arg, files)], SAFE)
    if len(files) > 1:
        raise Fail("install mpv or vlc to play several files")
    return Cmd(["xdg-open", arg(files[0])], SAFE)


# ---------- packages ----------
def manager():
    for pm in ("apt", "dnf", "pacman", "zypper", "apk"):
        if shutil.which(pm):
            return pm
    raise Fail("no supported package manager found (apt, dnf, pacman, zypper, apk)")


# ---------- what is actually installed ----------
APP_DIRS = ["/usr/share/applications", "~/.local/share/applications"]
QUERIES = {"apt": ["dpkg-query", "-W", "-f=${db:Status-Status} ${Package}\\n"],
           "dnf": ["rpm", "-qa", "--qf", "installed %{NAME}\\n"],
           "zypper": ["rpm", "-qa", "--qf", "installed %{NAME}\\n"],
           "pacman": ["pacman", "-Qq"], "apk": ["apk", "info"]}


def _output(argv):
    try:
        return subprocess.run(argv, capture_output=True, text=True, timeout=30).stdout.splitlines()
    except (OSError, subprocess.SubprocessError):
        return []


def installed_packages(pm):
    """Set of installed package names, or None if we can't ask."""
    names = set()
    for line in _output(QUERIES[pm]):
        parts = line.split()
        if len(parts) == 1 or (len(parts) == 2 and parts[0] == "installed"):
            names.add(parts[-1])
    return names or None


def _menu_owners(pm, key):
    """Packages owning a menu entry whose title matches: app name != package name."""
    query = {"apt": ["dpkg", "-S"], "dnf": ["rpm", "-qf", "--qf", "%{NAME}\\n"],
             "zypper": ["rpm", "-qf", "--qf", "%{NAME}\\n"], "pacman": ["pacman", "-Qoq"]}.get(pm)
    owners = set()
    for folder in APP_DIRS:
        for path in glob.glob(os.path.join(os.path.expanduser(folder), "*.desktop")):
            try:
                with open(path, errors="ignore") as f:
                    title = next((l[5:].strip() for l in f if l.startswith("Name=")), "")
            except OSError:
                continue
            stem = os.path.basename(path)[:-8]
            if query and key in (_key(title), _key(stem)):
                out = _output([*query, path])
                if out:     # dpkg prints "package: /path"
                    owners.add(out[0].split(":")[0] if pm == "apt" else out[0])
    return owners


def find_installed(pm, name, have):
    """Installed packages that could be 'name', best kind of match only."""
    if name in have:
        return [name]
    key = _key(name)
    found = sorted(p for p in have if _key(p) == key) or sorted(_menu_owners(pm, key) & have)
    if not found and len(key) >= 4:
        found = sorted(p for p in have if key in _key(p))
    if not found:
        hit = closest(key, {_key(p): p for p in have}, strict=True)
        found = [p for p in have if hit and _key(p) == hit[0]]
    return found


def _installed_name(ctx, pm, name, have):
    found = find_installed(pm, name, have)
    if not found:
        raise Fail(f"no installed package looks like '{name}'. "
                   "If you have the .deb: dpkg-deb -f file.deb Package")
    pick = found[0]
    if len(found) > 1:
        pick = ctx.chooser and ctx.chooser(name, found)
        if not pick:
            raise Stop(f"'{name}' matches several packages: {', '.join(found[:8])}")
    if pick != name:
        ctx.completed.append(f"'{name}' is installed as '{pick}'")
    return pick


# ---------- what can be installed ----------
AVAILABLE = {"apt": ["apt-cache", "pkgnames"], "pacman": ["pacman", "-Slq"],
             "dnf": ["dnf", "-q", "-C", "repoquery", "--qf", "%{name}\\n"],
             "apk": ["apk", "search", "-q"]}


def available_packages(pm):
    """Names in the configured repositories (from the local cache), or None if unknown."""
    if pm not in AVAILABLE:
        return None
    return {l.strip() for l in _output(AVAILABLE[pm]) if l.strip() and " " not in l.strip()} or None


def describe_package(pm, name):
    if pm != "apt":
        return ""
    info = {}
    for line in _output(["apt-cache", "show", "--no-all-versions", name]):
        key, sep, value = line.partition(": ")
        if sep and key in ("Version", "Description", "Description-en"):
            info.setdefault(key.split("-")[0], value)
    return " - ".join(info[k] for k in ("Version", "Description") if k in info)


def _local_installer(name):
    """A downloaded installer in this folder or Downloads."""
    key = _key(name)
    for folder in (".", folder_path("downloads", Ctx())):
        try:
            found = [os.path.join(folder, n) for n in sorted(os.listdir(folder))
                     if _key(n).startswith(key) and n.lower().endswith(INSTALLERS)]
        except OSError:
            continue
        if found:
            return found
    return []


def _choose(ctx, name, found, what):
    if len(found) == 1:
        return found[0]
    pick = ctx.chooser and ctx.chooser(name, found)
    if not pick:
        raise Stop(f"'{name}' matches several {what}: {', '.join(found[:8])}")
    return pick


def _find_package(ctx, pm, name, have):
    """Look the name up before installing. Returns a repo package or a local file path."""
    if name in have:
        return name
    key = _key(name)
    found = sorted(p for p in have if _key(p) == key)
    if not found:
        local = _local_installer(name)
        if local:
            pick = _choose(ctx, name, local, "files")
            ctx.completed.append(f"'{name}' is not in the repositories, using the file '{pick}'")
            return pick
        hit = closest(name, PACKAGES, strict=True)
        if hit and PACKAGES[hit[0]] in have:
            ctx.notes.append(f"read package '{name}' as '{hit[0]}'")
            return PACKAGES[hit[0]]
        if len(key) >= 3:       # names that contain it, the closest first; skip developer extras
            found = sorted((p for p in have if key in _key(p) and not p.startswith("lib")
                            and not p.endswith(("-dev", "-doc", "-dbg", "-dbgsym"))),
                           key=lambda p: (not _key(p).startswith(key), len(p), p))[:15]
        if not found:
            hit = closest(name, [p for p in have if p[:1] in name[:2]], strict=True)
            found = [hit[0]] if hit else []
        if not found:
            raise Fail(f"'{name}' is not in your repositories. Try updating the package list, "
                       "or download its installer file")
        pick = _choose(ctx, name, found, "packages")
        ctx.notes.append(f"no package called '{name}', closest is '{pick}'")
        return pick
    return _choose(ctx, name, found, "packages")


# ---------- apps by purpose ----------
def _purpose(text):
    words = [w for w in text.lower().split() if w not in ("app", "apps", "software", "program",
                                                         "programs", "application", "applications", "a", "an", "the")]
    return " ".join(words)


def category_of(ctx, text):
    """'screenrecorder', 'Screen Recorders', 'screen recordr' -> 'screen recorder'."""
    table = {**CATEGORIES, **ctx.user.get("categories", {})}
    names = {_key(n): n for n in table}
    names.update({_key(a): n for a, n in CATEGORY_ALIASES.items()})
    key = _key(_purpose(text))
    for k in (key, key.rstrip("s")):
        if k in names:
            return names[k], table[names[k]]
    hit = closest(key, names, strict=True)
    return (names[hit[0]], table[names[hit[0]]]) if hit else (None, [])


def app_role(ctx, text):
    table = {**CATEGORIES, **ctx.user.get("categories", {})}
    names = {_key(n): n for n in table}
    names.update({_key(a): n for a, n in CATEGORY_ALIASES.items()})
    key = _key(_purpose(text))
    name = names.get(key) or names.get(key.rstrip("s"))
    return (name, table[name]) if name else None


def _category_launcher(candidates):
    apps = menu_apps()
    for candidate in candidates:
        for title, (ident, command) in apps.items():
            executable = shlex.split(command)
            executable = os.path.basename(executable[0]) if executable else ""
            if _key(candidate) not in (_key(title), _key(ident), _key(executable)):
                continue
            if shutil.which("gtk-launch"):
                return Cmd(["gtk-launch", ident])
            return Cmd([w for w in shlex.split(command) if not w.startswith("%")])
        if shutil.which(candidate):
            return Cmd([candidate])
    if "firefox" in candidates and shutil.which("xdg-open"):
        return Cmd(["xdg-open", "about:blank"])
    if "nautilus" in candidates and shutil.which("xdg-open"):
        return Cmd(["xdg-open", "."])
    return None


def search_packages(pm, words):
    """Repository search over names and descriptions."""
    if pm != "apt" or not words:
        return []
    phrase = _key(" ".join(words))      # the words must appear together, not scattered
    found = [name for name, _, about in
             (l.partition(" - ") for l in _output(["apt-cache", "search", "--", *map(re.escape, words)]))
             if phrase in _key(name) or phrase in _key(about)]
    skip = ("lib", "python3-", "golang-", "node-", "ruby-", "fonts-", "gir1.")
    end = ("-dev", "-doc", "-dbg", "-data", "-common", "-plugin", "-plugins")
    return sorted((p for p in found if not p.startswith(skip) and not p.endswith(end)), key=len)


def apps_for(ctx, text):
    """Show apps for a purpose and install the one picked."""
    pm = manager()
    name, known = category_of(ctx, text)
    have = available_packages(pm)
    listed = [p for p in known if not have or p in have]
    words = (name or _purpose(text)).split()
    listed += [p for p in search_packages(pm, words) if p not in listed][:6 if listed else 12]
    if not listed:
        hint = f" (I know {', '.join(known)}, but your package lists don't have them; try sudo apt update)" if known else ""
        raise Fail(f"I found no apps for '{_purpose(text)}'{hint}")
    installed = installed_packages(pm) or set()
    rows = [f"{p}{'  [installed]' if p in installed else ''}  {describe_package(pm, p)}".rstrip() for p in listed]
    pick = ctx.menu(f"Apps for {name or _purpose(text)}:", rows) if ctx.menu else None
    if pick is None:
        return []
    verb = {"apt": "install", "dnf": "install", "zypper": "install", "apk": "add", "pacman": "-S"}[pm]
    return Cmd(sudo([pm, verb, listed[pick]]))


@intent("?@list|@find ?best apps|applications|software|programs for {what}", "@app for {what}",
        "?@list|@find|suggest|recommend ?best {what} apps|applications|software|programs",
        "suggest|recommend ?a {what}")
def _apps(ctx, s):
    return apps_for(ctx, " ".join(s["what"]))


# ---------- approximate names of menu apps and running programs ----------
def menu_apps():
    """title -> (desktop id, command) for everything in the applications menu."""
    apps = {}
    for folder in APP_DIRS:
        for path in glob.glob(os.path.join(os.path.expanduser(folder), "*.desktop")):
            try:
                with open(path, errors="ignore") as f:
                    entry = f.read().split("[Desktop Entry]", 1)[-1].split("\n[", 1)[0]
            except OSError:
                continue
            fields = dict(l.split("=", 1) for l in entry.splitlines() if "=" in l)
            if fields.get("Name") and fields.get("Exec") and fields.get("NoDisplay") != "true":
                apps[fields["Name"]] = (os.path.basename(path)[:-8], fields["Exec"])
    return apps


def running_processes():
    return {l.strip() for l in _output(["ps", "-eo", "comm="]) if l.strip()}


def _near_names(name, names):
    key = _key(name)
    found = sorted(n for n in names if _key(n) == key)
    if not found and len(key) >= 3:
        found = sorted(n for n in names if key in _key(n))
    if not found:
        hit = closest(key, {_key(n): n for n in names}, strict=True)
        found = [n for n in names if hit and _key(n) == hit[0]]
    return found


def _launch(ctx, name):
    apps = menu_apps()
    found = _near_names(name, apps)
    if not found:
        return None
    title = _choose(ctx, name, found, "apps")
    ident, command = apps[title]
    if _key(title) != _key(name):
        ctx.notes.append(f"read '{name}' as the app '{title}'")
    if shutil.which("gtk-launch"):
        return Cmd(["gtk-launch", ident])
    return Cmd([w for w in shlex.split(command) if not w.startswith("%")])


def _packages(ctx, toks, guess=True):
    words = [t.lower() for t in toks if t.lower() not in ("and", ",", "the", "a", "an") and t.lower() not in CLASSES["app"]]
    pm, out, i = manager(), [], 0
    table = {**PACKAGES, **PM_OVERRIDES.get(pm, {})}
    while i < len(words):
        two = " ".join(words[i:i + 2])
        if two in table:
            out.append(table[two])
            i += 2
            continue
        w = words[i]
        if w not in table and guess:    # never rewrite a name we are about to remove
            hit = closest(w, table, strict=True)
            if hit:
                ctx.notes.append(f"read package '{w}' as '{hit[0]}'")
                w = hit[0]
        name = table.get(w, w)
        if not all(c.isalnum() or c in "+-._" for c in name) or name.startswith("-"):
            raise Fail(f"'{name}' is not a valid package name")
        out.append(name)
        i += 1
    if not out or len(out) > 8 or set(out) & {"to", "in", "from", "of", "my", "on", "folder", "file"}:
        raise Fail("that doesn't look like a list of packages")
    return pm, out


def _pkg(action):
    def build(ctx, s):
        pm, names = _packages(ctx, s["pkg"], guess=action != "remove")
        have = installed_packages(pm) if action == "remove" else None
        if have:
            names = [_installed_name(ctx, pm, n, have) for n in names]
        verb = {"apt": {"install": "install", "remove": "remove", "search": "search"},
                "dnf": {"install": "install", "remove": "remove", "search": "search"},
                "zypper": {"install": "install", "remove": "remove", "search": "search"},
                "apk": {"install": "add", "remove": "del", "search": "search"},
                "pacman": {"install": "-S", "remove": "-R", "search": "-Ss"}}[pm][action]
        argv = [pm, verb, *names]
        if action == "search":
            return Cmd(argv, SAFE)
        return Cmd(sudo(argv), DANGER if action == "remove" else CHANGE)
    return build


@intent("@install ?the {pkg}")
def _install(ctx, s):
    path = _installer_named(ctx, s["pkg"])
    if path:
        return _install_file(ctx, path)
    pm = manager()
    have = available_packages(pm)
    phrase = " ".join(s["pkg"])
    if category_of(ctx, phrase)[0] and phrase.lower() not in (have or ()) and phrase.lower() not in PACKAGES:
        return apps_for(ctx, phrase)
    if not have:                # no index to check against: pass the names on
        return _pkg("install")(ctx, s)
    _, names = _packages(ctx, s["pkg"], guess=False)
    names = [_find_package(ctx, pm, n, have) for n in names]
    files = [n for n in names if n.lower().endswith(INSTALLERS)]
    if files:
        if len(names) > 1:
            raise Fail("install downloaded files one at a time")
        return _install_file(ctx, files[0])
    installed = installed_packages(pm) or set()
    for n in names:
        state = "already installed" if n in installed else "found"
        ctx.completed.append(f"{state}: {n} {describe_package(pm, n)}".rstrip())
    verb = {"apt": "install", "dnf": "install", "apk": "add", "pacman": "-S"}[pm]
    return Cmd(sudo([pm, verb, *names]))
intent("uninstall|purge {pkg}", "@uninstall @app {pkg}", "@uninstall {pkg} @app")(_pkg("remove"))
intent("@find @app|packages {pkg}", "@find {pkg} @app", "apt|package search {pkg}")(_pkg("search"))


@intent("@delete {pkg}")
def _remove_app(ctx, s):
    """'remove firefox': only a package if there is no such file."""
    name = s["pkg"][0].lower()
    known = name in PACKAGES
    if not known and len(s["pkg"]) == 1 and ctx.last_words & {"remove", "uninstall"}:
        pm = manager()
        have = installed_packages(pm) or set()
        known = any(_key(p) == _key(name) for p in have) or bool(_menu_owners(pm, _key(name)) & have)
    if len(s["pkg"]) != 1 or not known or os.path.exists(s["pkg"][0]):
        raise Fail(f"can't find '{' '.join(s['pkg'])}'")
    return _pkg("remove")(ctx, s)


@intent("update|upgrade ?all ?system|packages|everything", "update|upgrade ?my computer|system|packages")
def _update(ctx, s):
    pm = manager()
    if pm == "apt":
        return [Cmd(sudo(["apt", "update"])), Cmd(sudo(["apt", "upgrade"]))]
    return Cmd(sudo({"dnf": ["dnf", "upgrade"], "pacman": ["pacman", "-Syu"],
                     "zypper": ["zypper", "update"], "apk": ["apk", "upgrade", "-U"]}[pm]))


# ---------- system ----------
fixed("pwd", "pwd", "?show current @folder", "what's ?current @folder", "which @folder am i in")
@intent("howmuch ?free ?disk space ?is ?left|available|free on|in {dir}",
        "?show|check ?free space on|in {dir}", "howmuch space do i have ?left on {dir}")
def _free_space(ctx, s):
    return Cmd(["df", "-h", "--", directory(s["dir"], ctx)], SAFE)


fixed("df -h", "?show|check disk space|usage", "howmuch ?free disk|storage space ?is ?left|free", "howmuch space ?is left|free")
fixed("free -h", "?show|check memory|ram ?usage", "howmuch ?free memory|ram ?is ?free|left|used")
fixed("ps aux", "@list ?all ?running processes", "what's running")
fixed("ip addr", "?show|what's ?my ip ?address")
fixed("date", "?show|what's ?current date|time", "what time|date is it")
fixed("whoami", "who am i")
fixed("uptime", "?show uptime", "howlong has ?computer been on|running")
fixed("uname -a", "?show system|kernel info|version")
fixed("clear", "clear ?the screen|terminal")
fixed("history", "?show ?command history")
fixed("shutdown now", "shutdown ?the ?computer|system|pc", risk=DANGER, root=True)
fixed("reboot", "reboot|restart ?the computer|system|pc", "reboot", risk=DANGER, root=True)


@intent("?show ?folder size of {dir}", "howmuch space does {dir} use|take")
def _du(ctx, s):
    p = locate(s["dir"], ctx)
    if not p:
        raise Fail("can't find that")
    return Cmd(["du", "-sh", arg(p)], SAFE)


@intent("@kill ?process {name}", "force @kill ?process {name}")
def _kill(ctx, s):
    if len(s["name"]) != 1:
        raise Fail("name one process or PID")
    n = str(s["name"][0])
    force = ["-9"] if "force" in ctx.last_words else []
    if n.isdigit():
        if int(n) <= 1:
            raise Fail("refusing to kill that PID")
        return Cmd(["kill", *force, n], DANGER)
    running = running_processes()
    if running and n not in running:
        found = _near_names(n, running)
        if not found:
            raise Fail(f"nothing called '{n}' is running")
        pick = _choose(ctx, n, found, "processes")
        ctx.notes.append(f"'{n}' is running as '{pick}'")
        n = pick
    return Cmd(["pkill", *force, "-x", "--", n], DANGER)


intent("ping {host}")(lambda c, s: Cmd(["ping", "-c", "4", "--", *s["host"]], SAFE))


@intent("download {url}", "download {url} to|into {dir}")
def _download(ctx, s):
    url = " ".join(s["url"])
    if "://" not in url and not url.startswith("www."):
        raise Fail("download needs a URL")
    d = directory(s["dir"], ctx) if "dir" in s else None
    return Cmd(["wget", *(["-P", d] if d else []), "--", url])


@intent("?check status of {name} ?service", "start|stop|restart|enable|disable {name} service",
        "start|stop|restart|enable|disable service {name}")
def _service(ctx, s):
    verb = next((v for v in ("restart", "start", "stop", "enable", "disable") if v in ctx.last_words), "status")
    argv = ["systemctl", verb, *s["name"]]
    return Cmd(argv, SAFE) if verb == "status" else Cmd(sudo(argv))


def candidates(toks):
    """All intent matches, best first."""
    found = []
    for order, (items, fn) in enumerate(INTENTS):
        best = max(match(items, toks), key=lambda m: m[0], default=None)
        if best:
            found.append((-best[0], order, fn, best[1], best[2]))
    found.sort(key=lambda c: c[:2])
    return [(fn, slots, fixes) for _, _, fn, slots, fixes in found]


# ---------- find by size / age ----------
BIGGER = ("bigger", "larger", "over", "above", "more", "greater", ">")
SMALLER = ("smaller", "under", "below", "less", "<")
DAYS = {"day": 1, "week": 7, "month": 30, "year": 365}


@intent("@find|@list {query}")
def _find_filtered(ctx, s):
    """Word order doesn't matter: 'find 100MB files bigger' works too."""
    toks = list(s["query"])
    where = "."
    for i, t in enumerate(toks):
        if not t.quoted and t.lower() in ("in", "inside", "under", "from", "on") and i + 1 < len(toks):
            got = directory(toks[i + 1:], ctx, must=False)
            if got:
                where, toks = got, toks[:i]
                break
            if t.lower() != "under":
                raise Fail(f"no folder called '{' '.join(toks[i + 1:])}'")
    text = " ".join(t.lower() for t in toks)
    tests, early = [], []

    def take(pattern):
        nonlocal text
        m = re.search(pattern, text)
        if m:
            text = text[:m.start()] + " " + text[m.end():]
        return m

    unit = r"(day|week|month|year)s?\b"
    if m := take(rf"\b(older|newer|more|less) (?:than )?(\d+|a|an) {unit}(?: old| ago)?"):
        n = (int(m[2]) if m[2].isdigit() else 1) * DAYS[m[3]]
        tests += ["-mtime", ("+" if m[1] in ("older", "more") else "-") + str(n)]
    elif m := take(rf"\b(?:modified |changed )?(?:in |from )?(?:the )?(?:last|past) (\d+)? ?{unit}"):
        tests += ["-mtime", f"-{int(m[1] or 1) * DAYS[m[2]]}"]
    elif take(r"\b(?:(?:modified|changed|from) )?today\b"):
        early, tests = ["-daystart"], ["-mtime", "0"]

    size = take(r"(?<![\w.])(\d+(?:\.\d+)?) ?([kmg])i?b?\b")
    words = [w for w in text.split() if w not in ("than", "size", "of", "that", "are", "which", "is", "and")]
    words = [(w,) if w in ("big", "large", "huge") else closest(w, BIGGER[:3] + SMALLER[:1], strict=True) or (w,) for w in words]
    words = [w[0] for w in words]
    bigger = [w for w in words if w in BIGGER]
    smaller = [w for w in words if w in SMALLER]
    vague = [w for w in words if w in ("big", "large", "huge")]
    words = [w for w in words if w not in (*BIGGER, *SMALLER, "big", "large", "huge")]
    if size:
        number, u = float(size[1]), size[2]
        if smaller:     # find rounds sizes up, so "smaller than" must count bytes
            tests += ["-size", f"-{int(number * 1024 ** (' kmg'.index(u)))}c"]
        else:
            if number != int(number):
                number, u = number * 1024, {"g": "m", "m": "k", "k": "k"}[u]
            tests += ["-size", f"+{int(number)}{'k' if u == 'k' else u.upper()}"]
    elif vague:
        tests += ["-size", "+100M"]
        ctx.notes.append("read 'big' as over 100MB")
    elif bigger or smaller:
        raise Fail("how big? for example: find files bigger than 100MB")
    if not tests:
        raise Fail("no size or age to search by")

    exts, rest = [], []
    for w in words:
        kind = w if w in FILE_TYPES else w.rstrip("s")
        if kind in FILE_TYPES:
            exts += FILE_TYPES[kind].split()
        elif w not in ("all", "the", "my", "any", "files", "file"):
            rest.append(w)
    if rest:            # never silently drop part of a request
        raise Fail(f"I didn't understand '{' '.join(rest)}' in that search")
    if exts:
        names = [x for e in exts for x in ("-o", "-iname", f"*.{e}")][1:]
        tests += ["(", *names, ")"]
    return Cmd(["find", arg(where), *early, "-type", "f", *tests,
                "-exec", "du", "-h", "--apparent-size", "{}", "+"], SAFE, by_size=True, quiet=True)

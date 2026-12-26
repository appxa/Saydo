"""Everyday jobs: read, create, write, edit, and common desktop controls."""
import glob
import os
import shlex
import shutil

from .intents import DANGER, SAFE, Cmd, _search_text, fixed, intent, sudo
from .paths import Fail, Stop, locate, new_path
from .text import Tok

PLAIN_NAMES = {"makefile", "dockerfile", "readme", "license", "procfile", "vagrantfile", "gemfile"}


def _need(tool, package):
    if not shutil.which(tool):
        raise Stop(f"this needs {tool}: saydo install {package}")


def _existing(ctx, toks):
    p = locate(toks, ctx)
    if not p or not os.path.isfile(p):
        raise Fail(f"can't find a file called '{' '.join(toks)}'")
    return p


def _safe(p):
    return "./" + p if p.startswith("-") else p


@intent("read ?the ?file {file}")
def _read(ctx, s):
    p = _existing(ctx, s["file"])
    if p.lower().endswith((".pdf", ".docx", ".odt")):
        cmd = _search_text("", p)           # an empty search prints every line
        cmd.search = False
        cmd.display = cmd.display.replace("grep -n -i -e ''", "grep -n ''")
        return cmd
    with open(p, "rb") as f:
        start = f.read(200_000)
    if b"\0" in start[:4096]:
        raise Fail(f"'{p}' is not a text file (try: open, or play)")
    long = start.count(b"\n") > 100 or len(start) >= 200_000
    return Cmd(["less" if long and shutil.which("less") else "cat", _safe(p)], SAFE)


@intent("create|new|touch ?a ?an ?new ?empty {name}")
def _create(ctx, s):
    """notes.py -> empty file; photos -> empty folder."""
    name = " ".join(s["name"])
    path = new_path(s["name"], ctx)
    base = os.path.basename(path.rstrip("/"))
    if os.path.exists(path):
        raise Stop(f"'{path}' already exists")
    is_file = not name.endswith("/") and ("." in base or base.lower() in PLAIN_NAMES)
    if len(s["name"]) > 1 and "." not in base and not s["name"][0].quoted:
        raise Fail("for a name with spaces, put it in quotes")
    ctx.completed.append(f"creating an empty {'file' if is_file else 'folder'}")
    made = [os.path.abspath(path)]
    return Cmd(["touch" if is_file else "mkdir", *([] if is_file else ["-p"]), _safe(path)], creates=made)


def _target(ctx, toks):
    """An existing file (partial names allowed), else a new one with an extension."""
    p = locate(toks, ctx)
    if p:
        if os.path.isdir(p):
            raise Fail(f"'{p}' is a folder")
        return p
    p = new_path(toks, ctx)
    if len(toks) != 1 and not toks[-1].lower().count("."):
        raise Fail(f"can't find '{' '.join(toks)}'")
    ctx.completed.append(f"new file: {p}")
    return p


def _put(path, text, replace):
    if replace:
        script, shown, risk = 'printf "%s\\n" "$1" > "$2"', ">", DANGER
    else:       # start on a new line if the file doesn't end with one
        script = '[ -s "$2" ] && [ -n "$(tail -c1 "$2")" ] && echo >> "$2"; printf "%s\\n" "$1" >> "$2"'
        shown, risk = ">>", 1
    return Cmd(["bash", "-c", script, "saydo", text, path], risk, creates=[os.path.abspath(path)],
               display=f"echo {shlex.quote(text)} {shown} {shlex.quote(path)}")


@intent("write|append|add ?the ?text|line {text} to|in|into ?the ?file {file}")
def _write(ctx, s):
    return _put(_target(ctx, s["file"]), " ".join(s["text"]), False)


@intent("overwrite|replace ?the ?file {file} with {text}")
def _overwrite(ctx, s):
    return _put(_target(ctx, s["file"]), " ".join(s["text"]), True)


@intent("edit ?the ?file {file}", "write ?in ?file {file}")
def _edit(ctx, s):
    p = _target(ctx, s["file"])
    editor = os.environ.get("EDITOR") or next((e for e in ("nano", "vim", "vi") if shutil.which(e)), "nano")
    return Cmd([*shlex.split(editor), _safe(p)], SAFE)


# ---------- desktop controls ----------
def _volume(change, spoken):
    def build(ctx, s):
        _need("pactl", "pulseaudio-utils")
        if change is None:
            value = s["level"][0].rstrip("%")
            if not value.isdigit() or int(value) > 150:
                raise Fail("volume is a number from 0 to 150")
            return Cmd(["pactl", "set-sink-volume", "@DEFAULT_SINK@", value + "%"], SAFE)
        kind = "set-sink-mute" if change in ("0", "1") else "set-sink-volume"
        return Cmd(["pactl", kind, "@DEFAULT_SINK@", change], SAFE)
    intent(*spoken)(build)


_volume("+10%", ["volume up", "increase|raise ?the volume", "louder"])
_volume("-10%", ["volume down", "decrease|lower|reduce ?the volume", "quieter"])
_volume("1", ["mute ?the ?volume|sound", "volume mute|off"])
_volume("0", ["unmute ?the ?volume|sound"])
_volume(None, ["?set volume ?to {level}"])

fixed("systemctl suspend", "suspend|sleep ?the ?computer|system|pc|laptop")
fixed("loginctl lock-session", "lock ?the ?screen|computer|pc|laptop")
fixed("loginctl terminate-user " + os.environ.get("USER", ""), "logout|signout", "log|sign out", risk=DANGER)
fixed("gio trash --empty", "empty ?the trash|bin", risk=DANGER)
fixed("nmcli device wifi list", "?show|list wifi ?networks", risk=SAFE)
fixed("nmcli radio wifi on", "wifi on", "turn on wifi", risk=1)
fixed("nmcli radio wifi off", "wifi off", "shutdown wifi", risk=1)
fixed("ss -tulpn", "?show|list ?open|listening ports")
fixed("lsblk", "?show|list ?my disks|drives")
fixed("sensors", "?show|check ?cpu temperature|temp")


@intent("?show|check battery ?level|status|percentage")
def _battery(ctx, s):
    files = sorted(glob.glob("/sys/class/power_supply/BAT*/capacity"))
    if not files:
        raise Stop("no battery found")
    return Cmd(["cat", *files], SAFE)


@intent("?search google|web ?for {words}", "google {words}")
def _web(ctx, s):
    from urllib.parse import quote_plus
    return Cmd(["xdg-open", "https://duckduckgo.com/?q=" + quote_plus(" ".join(s["words"]))], SAFE)

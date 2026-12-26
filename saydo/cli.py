import argparse
import os
import shlex
import subprocess
import sys

from .examples import show_examples
from .engine import split_steps, translate
from .intents import DANGER, SAFE
from .lexicon import load_user
from .paths import Ctx, Fail, Stop

SHELL_INIT = '''# lets "do go to downloads" change your shell's directory
do_() {
  local f rc; f=$(mktemp) || return
  SAYDO_CD_FILE="$f" command saydo "$@"; rc=$?
  [ -s "$f" ] && cd -- "$(cat "$f")"
  rm -f "$f"; return $rc
}
alias d=do_'''


HELP_EXAMPLES = """Examples:
  saydo ls                             # show short examples for ls
  saydo grep                           # see how to search a file
  saydo unzip                          # see how to extract an archive
  saydo list of .mp4 files with size in MB
  saydo find files bigger than 100MB
  saydo find pdf in sda5               # mounted partition, or use G
  saydo find musics in drive E and play them
  saydo play music
  saydo open browser
  saydo rm empty folder                # asks before deleting

Use 'saydo --examples' for more commands and drive mapping details.
"""

EXAMPLES = """File lists and searches:
  saydo list of mp4 files
  saydo list .mp4 files with size in MB
  saydo find files bigger than 100MB
  saydo find pdf in sda5
  saydo find pdfs on G
  saydo find mp4 videos
  saydo find music in drive E and play them
  saydo -n find music in drive sda3 and play them

Drives (mounted Linux partitions):
  C -> sda1, D -> sda2, E -> sda3, F -> sda4, G -> sda5, ... Z -> sda24
  saydo find pdf in G
  saydo find pdf in drive /mnt/sda5
  If a letter differs on your PC, map it in ~/.config/saydo/user.json:
  {"folders": {"drive e": "/media/pc/MyDisk"}}
  Saydo does not mount partitions; these commands need an existing mount.

Music and videos:
  saydo play mp3 files
  saydo play music
  saydo listen to music
  saydo split dune.mp4 into 3 pieces
  saydo cut dune.mp4 to 3 parts

Apps and packages:
  saydo list installed apps
  saydo what apps are installed
  saydo list installed packages
  saydo add package vlc
  saydo open browser
  saydo open file explorer
  saydo open music player
  saydo open vpn

Files and shell commands:
  saydo rm empty folder
  saydo rm folders empty
  saydo -n rm files below 1MB
  saydo -n rm files less than 1MB
  saydo rm file.txt
  saydo ls -la
  saydo mv source.txt destination.txt
  saydo cp source.txt destination.txt
  saydo make folder archive and move file.txt to archive

-n previews without running; destructive requests always require typing 'yes'.
"""


def show(argv):
    return shlex.join(argv)


def confirm(cmd, guessed, opts):
    if cmd.risk == DANGER:
        question, need = "Destructive. Type 'yes' to run: ", ("yes",)
    elif opts.yes and not guessed:
        return True
    elif cmd.risk == SAFE and not guessed:
        return True
    else:
        # a guess defaults to No, a confident reading to Yes
        question = "Run? [y/N] " if guessed else "Run? [Y/n] "
        need = ("y", "yes") if guessed else ("", "y", "yes")
    if not sys.stdin.isatty():
        print("saydo: needs confirmation, but there is no terminal", file=sys.stderr)
        return False
    try:
        return input(question).strip().lower() in need
    except (EOFError, KeyboardInterrupt):
        print()
        return False


def choose(typed, matches):
    print(f"'{typed}' matches several:", file=sys.stderr)
    shown = matches[:20]
    for i, m in enumerate(shown, 1):
        print(f"  {i}) {m}{'/' if os.path.isdir(m) else ''}", file=sys.stderr)
    if len(matches) > len(shown):
        print(f"  ...and {len(matches) - len(shown)} more; type more of the name", file=sys.stderr)
    try:
        n = input("Which one? (number, Enter to cancel) ").strip()
    except (EOFError, KeyboardInterrupt):
        print()
        return None
    return shown[int(n) - 1] if n.isdigit() and 1 <= int(n) <= len(shown) else None


def menu(title, rows):
    print(title, file=sys.stderr)
    for i, row in enumerate(rows, 1):
        print(f"  {i}) {row[:100]}", file=sys.stderr)
    if not sys.stdin.isatty():
        return None
    try:
        n = input("Install which? (number, Enter to cancel) ").strip()
    except (EOFError, KeyboardInterrupt):
        print()
        return None
    return int(n) - 1 if n.isdigit() and 1 <= int(n) <= len(rows) else None


def human_size(size):
    for unit in "BKMG":
        if size < 1024 or unit == "G":
            return ("%d%s" if unit == "B" else "%.1f%s") % (size, unit)
        size /= 1024


def execute(cmd, ctx=None):
    if cmd.argv[0] == "cd":
        target = cmd.argv[1]
        if target == "-":
            target = os.environ.get("OLDPWD", ".")
        os.chdir(target)
        out = os.environ.get("SAYDO_CD_FILE")
        if out:
            with open(out, "w") as f:
                f.write(os.getcwd())
        else:
            print("(to make cd stick, see: saydo --shell-init)", file=sys.stderr)
        return 0
    if cmd.argv == ["history"]:
        cmd.argv = ["bash", "-c", "cat ~/.bash_history"]
    try:
        if cmd.collect:
            found = subprocess.run(cmd.argv, stdout=subprocess.PIPE)
            if found.returncode:
                return found.returncode
            paths = sorted((os.fsdecode(path) for path in found.stdout.split(b"\0") if path),
                           key=str.casefold)
            rows = []
            for path in paths:
                try:
                    rows.append((os.stat(path).st_size, path))
                except OSError:
                    continue
            if ctx is not None:
                ctx.found = [path for _, path in rows]
            for size, path in sorted(rows, key=lambda row: (-row[0], row[1].casefold())):
                print(f"{human_size(size):>11}  {path}")
            return 0 if rows else 1
        if cmd.by_size:
            found = subprocess.run(cmd.argv, stdout=subprocess.PIPE)
            subprocess.run(["sort", "-hr"], input=found.stdout)
            return found.returncode
        return subprocess.call(cmd.argv)
    except FileNotFoundError:
        print(f"saydo: {cmd.argv[0]} is not installed", file=sys.stderr)
        return 127
    except PermissionError:
        print(f"saydo: permission denied: {cmd.argv[0]}", file=sys.stderr)
        return 126
    except KeyboardInterrupt:
        return 130


def run(line, ctx, opts):
    if show_examples(line, ctx):
        return 0
    ctx.last = None
    ctx.found = []
    ctx.preview_matches = False
    for step in split_steps(line):
        ctx.notes, ctx.completed, ctx.chosen = [], [], {}
        ctx.chooser = choose if sys.stdin.isatty() else None
        ctx.menu = menu
        try:
            cmds = translate(step, ctx)
        except (Fail, Stop, ValueError) as e:
            print(f"saydo: {e}", file=sys.stderr)
            return 2
        for note in ctx.completed + ctx.notes:
            print(f"  note: {note}", file=sys.stderr)
        for cmd in cmds:
            if opts.dry_run or not cmd.quiet or ctx.notes:
                print(f"-> {cmd.display or show(cmd.argv)}", file=sys.stderr, flush=True)
            if opts.dry_run:
                if cmd.collect:
                    ctx.preview_matches = True
                ctx.planned.update(cmd.creates)
                ctx.last = cmd.creates[-1] if cmd.creates else ctx.last
                continue
            if not confirm(cmd, bool(ctx.notes), opts):
                print("cancelled", file=sys.stderr)
                return 1
            rc = execute(cmd, ctx) if cmd.collect else execute(cmd)
            if rc == 1 and cmd.search:
                print("saydo: no matches", file=sys.stderr)
            if rc:
                return rc
            ctx.last = cmd.creates[-1] if cmd.creates else ctx.last
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(
        prog="saydo", description="Plain English and typos -> shell commands. Offline, rule-based.",
        epilog=HELP_EXAMPLES, formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    ap.add_argument("-n", "--dry-run", action="store_true", help="show the command, don't run it")
    ap.add_argument("-y", "--yes", action="store_true", help="skip confirmation (not for guesses or destructive commands)")
    ap.add_argument("--shell-init", action="store_true", help="print bash/zsh integration")
    ap.add_argument("--examples", action="store_true", help="show command examples and drive mapping")
    ap.add_argument("words", nargs=argparse.REMAINDER, help="what you want; omit for interactive mode")
    opts = ap.parse_args(argv)
    if opts.examples:
        print(EXAMPLES)
        return 0
    if opts.shell_init:
        print(SHELL_INIT)
        return 0
    ctx = Ctx(load_user())
    words = opts.words[1:] if opts.words[:1] == ["--"] else opts.words
    if words:
        # Re-quote arguments the shell had quoted, so "my file.txt" stays one name.
        line = words[0] if len(words) == 1 else " ".join(
            f'"{w}"' if " " in w and '"' not in w else w for w in words)
        return run(line, ctx, opts)
    try:
        import readline  # noqa: F401
    except ImportError:
        pass
    while True:
        try:
            line = input("saydo> ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            return 0
        if line in ("exit", "quit"):
            return 0
        if line:
            ctx.planned.clear()
            try:
                run(line, ctx, opts)
            except OSError as e:
                print(f"saydo: {e}", file=sys.stderr)

"""Short, display-only examples for standalone command names."""
import os
import re
import shutil
import subprocess

# Each example contains arguments and a short explanation. Never run these.
EXAMPLES = {
    "cut": [("-d, -f1 data.csv", "Print the first comma-separated field")],
    "tr": [("'a-z' 'A-Z' < notes.txt", "Convert lowercase letters to uppercase")],
    "uniq": [("-c sorted.txt", "Count adjacent duplicate lines")],
    "stat": [("notes.txt", "Show file details")],
    "file": [("photo.jpg", "Identify the file type")],
    "realpath": [("notes.txt", "Show the absolute path")],
    "readlink": [("shortcut", "Show a symbolic link's target")],
    "ln": [("-s notes.txt shortcut", "Create a symbolic link")],
    "basename": [("/home/user/notes.txt", "Print the filename")],
    "dirname": [("/home/user/notes.txt", "Print the containing folder")],
    "tree": [("-L 2 .", "Show two levels of folders and files")],
    "rg": [("-n TODO .", "Search this folder for TODO")],
    "fd": [("-e pdf", "Find PDF files")],
    "gzip": [("-k notes.txt", "Compress a file and keep the original")],
    "gunzip": [("-k notes.txt.gz", "Extract a file and keep the archive")],
    "bzip2": [("-k notes.txt", "Compress a file and keep the original")],
    "xz": [("-k notes.txt", "Compress a file and keep the original")],
    "sha256sum": [("archive.zip", "Print a file checksum")],
    "md5sum": [("archive.zip", "Print the MD5 checksum")],
    "tee": [("-a log.txt < notes.txt", "Append text to a log and display it")],
    "paste": [("names.txt scores.txt", "Join corresponding lines")],
    "split": [("-l 100 notes.txt part-", "Split into 100-line files")],

    "ls": [("-la", "List all entries, including hidden files"), ("-lh .", "Show readable file sizes")],
    "grep": [("-i 'error' app.log", "Find error regardless of case"), ("-n 'TODO' notes.txt", "Show matching line numbers")],
    "unzip": [("-l archive.zip", "List files without extracting"), ("archive.zip -d output", "Extract into the output folder")],
    "zip": [("-r archive.zip photos/", "Compress a folder")],
    "tar": [("-tf archive.tar", "List archive contents"), ("-czf backup.tar.gz photos/", "Compress a folder")],
    "find": [(". -name '*.txt'", "Find text files under this folder")],
    "cp": [("-i notes.txt backup.txt", "Copy a file and ask before overwriting")],
    "mv": [("-i old.txt new.txt", "Rename a file and ask before overwriting")],
    "rm": [("-i old.txt", "Ask before removing a file")],
    "cd": [("..", "Go up one folder")],
    "mkdir": [("-p work/notes", "Create a folder and its parents")],
    "rmdir": [("empty-folder", "Remove an empty folder")],
    "touch": [("notes.txt", "Create a file or update its timestamp")],
    "cat": [("notes.txt", "Print a file")],
    "head": [("-n 5 notes.txt", "Print the first five lines")],
    "tail": [("-n 5 app.log", "Print the last five lines")],
    "wc": [("-l notes.txt", "Count lines")],
    "sort": [("-n numbers.txt", "Sort numbers")],
    "diff": [("-u old.txt new.txt", "Compare two files")],
    "sed": [("-n '1,5p' notes.txt", "Print the first five lines")],
    "awk": [("'{print $1}' notes.txt", "Print the first column")],
    "chmod": [("u+x script.sh", "Allow the owner to run a script")],
    "du": [("-sh .", "Show the size of this folder")],
    "df": [("-h .", "Check available disk space")],
    "lsblk": [("-f", "Show filesystems and mount points")],
    "free": [("-h", "Show memory usage")],
    "ps": [("aux", "List running processes")],
    "git": [("status", "Show changes in a repository"), ("log -5 --oneline", "Show five recent commits")],
    "curl": [("-I https://example.com", "Show response headers")],
    "wget": [("--spider https://example.com", "Check whether a page exists")],
    "ping": [("-c 4 example.com", "Send four test packets")],
    "ssh": [("user@host", "Connect to a remote computer")],
    "scp": [("notes.txt user@host:/tmp/", "Copy a file to another computer")],
    "python3": [("--version", "Show the Python version")],
    "pip": [("list", "List installed Python packages")],
    "docker": [("ps", "List running containers")],
    "apt": [("search unzip", "Search available packages")],
    "systemctl": [("list-units --failed", "List failed units")],
    "journalctl": [("-n 20", "Show the latest 20 log entries")],
    "man": [("ls", "Read the manual for ls")],
    "less": [("notes.txt", "Read a file one screen at a time")],
    "nano": [("notes.txt", "Edit a file")],
    "vim": [("notes.txt", "Edit a file")],
    "which": [("python3", "Find a program on your PATH")],
    "echo": [("'hello world'", "Print a message")],
    "date": [("+%F", "Print today's date")],
    "uname": [("-a", "Show system information")],
    "pwd": [("-P", "Show the physical working directory")],
    "whoami": [("", "Print the current username")],
}

# Only probe known tools with a non-mutating --help mode. Some executables
# treat --help as an ordinary filename or perform their default action.
HELP_TOOLS = set("""
ls grep unzip zip tar find cp mv rm mkdir rmdir touch cat head tail wc sort
diff sed chmod du df lsblk free git curl wget python3 apt systemctl journalctl
echo date uname pwd whoami basename dirname cut tr uniq stat realpath readlink
gzip gunzip bzip2 xz sha256sum md5sum tee paste split ln file tree rg fd
""".split())


def help_usage(name):
    if name not in HELP_TOOLS:
        return None
    path = shutil.which(name)
    if not path or os.path.realpath(path) not in ("/bin/" + name, "/usr/bin/" + name):
        return None
    try:
        result = subprocess.run([path, "--help"], stdin=subprocess.DEVNULL,
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                timeout=2, text=True, errors="replace",
                                env={**os.environ, "LC_ALL": "C"})
    except (OSError, subprocess.TimeoutExpired):
        return None
    for line in result.stdout.splitlines():
        if re.match(r"^usage:\s+", line, re.I) and line.isprintable():
            return line.replace(path, name, 1)[:160]
    return None


def show_examples(line, ctx):
    name = line.strip()
    if name in ctx.user.get("aliases", {}) or name not in EXAMPLES:
        return False
    usage = help_usage(name)
    if usage:
        print(usage)
    print("Examples:")
    for args, description in EXAMPLES[name]:
        command = f"{name} {args}".rstrip()
        print(f"  {command:<34} # {description}")
    if name in HELP_TOOLS:
        print(f"More help: {name} --help")
    return True

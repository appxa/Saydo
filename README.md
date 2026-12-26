# saydo

![Saydo](assets/saydo-banner.jpg)

Turn human chat into Linux commands. You type in a normal terminal, and saydo
converts it into a command. It's just a simple Python script that runs common
commands.

Talk to it — wherever it doesn't understand you, leave a comment and it'll be
added. Don't write long sentences; use the fewest, simplest words. It doesn't
care about upper/lower case or spelling — whatever you write, it figures it
out. Even with a typo or an imprecise filename, it still recognizes what you
mean and enters the correct command.

Plain English and typos in, real commands out. Offline, deterministic,
Python 3.8+ standard library only.

## Install

    install -Dm755 saydo.pyz ~/.local/bin/saydo
    saydo --shell-init >> ~/.bashrc      # optional: adds `d`, so "go to downloads" really changes directory

## Use

    saydo move file.txt to download folder
    saydo install firefox
    saydo find files bigger than 100MB
    saydo -n copy report.pdf to usb      # -n previews, -y skips the prompt

## What it can do

- Plain English and typos → commands (offline, no model, stdlib only).
- Auto-detects your package manager (apt / dnf / pacman / zypper / apk) and XDG folders.
- Completes partial names (`file1` → `file1.txt`); picks from a list when several match.
- Finds files by size, age and type; searches inside PDF/docx; splits/trims video and audio; plays music.
- Installs and opens apps by name or purpose.

## Safety

Read-only commands run immediately. Changes ask `[Y/n]`; guesses ask `[y/N]`;
deletes, kills and power commands need a typed `yes`. Deleting `/`, home, or
the current folder is refused.

## Extend

`~/.config/saydo/user.json` for aliases, folders, packages and typos. A new
ability is one function in `saydo/intents.py`. Tests:
`python3 -m unittest discover -s tests -t .`

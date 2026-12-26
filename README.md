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
    saydo 'find "todo" in work'          # quote the whole request if it contains quotes or ; | > $
    saydo -n make a folder called stuff then move notes.txt into it
    saydo                                # interactive mode
    saydo --help                         # quick usage
    saydo --examples                     # commands and drive mapping

`-n` previews. `-y` skips the ordinary Run? prompt.

## Partial names
`file1` completes to `file1.txt` or `file1_hkkufj.txt`. If several files fit, you pick from a numbered list.
`file10.txt` is only considered when nothing closer matches. New names (rename or create targets) are kept as typed,
and quoted names are never completed.

## Shell commands and plain-English removal
`saydo rm file.txt`, `saydo mv source target`, `saydo cp source target`, and `saydo ls -la` keep their Unix meaning.
`saydo rm files below 1MB` selects matching files in the current folder (not subfolders or hidden files), shows their names, and requires typing `yes` before deleting.
Use `saydo -n rm files below 1MB` to preview without deleting.
`saydo rm empty folder`, `saydo rm folders empty`, and `saydo clean up empty folders` remove only empty folders directly inside the current folder; `in downloads` selects another folder. `saydo remove empty files` works the same way for zero-byte files. Destructive requests show their exact targets and require `yes`.

## Search by size and age
    saydo find files bigger than 100MB
    saydo find videos over 1GB in downloads
    saydo find files older than 2 weeks
    saydo find pdf files modified today

## Find music and chain commands
    saydo find musics in drive E
    saydo find music in drive E and play them
    saydo find musics in drive sda3 and play them
    saydo find pdf in sda5            # or: find pdf in G
    saydo find pdfs on G              # also accepts “on drive G”
    saydo find mp4 videos             # filenames and sizes
    saydo find musics in drive /mnt/sda3 and play them
    saydo -n find music in drive E and play them

Music searches find MP3 files recursively and list only size and path. `play them` queues the results in an installed playlist player. `and` starts a second command when followed by a recognized action; use quotes when `and` is part of a filename.

On Linux, `sda5`, `drive sda5`, or `drive /dev/sda5` resolves to the partition's mounted folder. `drive /mnt/sda5` uses that exact folder if it exists; you can also say `in /mnt/sda5`. Drive letters follow the requested Saydo mapping C→sda1, D→sda2, E→sda3, F→sda4, G→sda5, continuing through Z. This is not a universal Windows/Linux mapping: override a letter for your PC in `~/.config/saydo/user.json`, for example `{"folders": {"drive e": "/media/pc/MyDisk"}}`. Saydo never mounts a partition automatically and reports when it cannot find a mounted folder.

## Split video or audio
    saydo cut dune.mp4 to 3 parts
    saydo split dune.mp4 into 3 parts
    saydo split dune.mp4 into 3 pieces

Creates separate numbered files without overwriting the original. Parts use stream copy, so cuts may snap to nearby keyframes.
Unix commands with options, such as `saydo cut -b 1-3 file.txt`, still run as typed.

## Run and install by file type
    saydo install audiorelay-0.27.5.deb    # sudo apt install ./audiorelay-0.27.5.deb
    saydo run bot.py                       # python3 ./bot.py (uses .venv or venv beside it)
    saydo run setup.sh                     # bash ./setup.sh

Also `.js .rb .pl .php .lua .jar .AppImage .rpm .whl .flatpakref`. `open` shows a file; `run` executes it.

## Name fixing
Every folder in a path is matched, ignoring capitals, spaces, `-` and `_`:
`DownloADS/SHOTCUT/` finds `Downloads/shotcut`. Small spelling mistakes are fixed too, and ask `[y/N]` first.
A folder that doesn't exist is never guessed; you are told how to create it.

## Uninstalling
`saydo uninstall stellarvisor` searches your installed packages and app menu entries for the real package name,
lists the choices if several match, and stops if none does.

## Installing
`saydo install kazam` first checks your package lists and shows the version and description it found.
If there is no package with that name, it looks for an installer file here or in Downloads, then offers the closest
package names. Nothing is installed until you confirm.

## Apps by purpose
    saydo apps for screenrecorder      # numbered list; pick one to install
    saydo video editor apps
    saydo install browser

Common purposes are built in, and `apt-cache search` adds others. `saydo what apps are installed` lists installed desktop apps. Add your own in `user.json`:
`{"categories": {"note app": ["joplin", "zim"]}}`. `open` and `kill` also accept approximate app names.

## Open an app by what it does
    saydo open browser          # or: open internet
    saydo open file explorer
    saydo open music player
    saydo open media player
    saydo open vpn

Saydo chooses an installed desktop app or executable for the requested purpose. If none is installed, it explains what is missing instead of opening a similarly named file. Exact filenames and named apps still open as before. VPN opens an installed VPN client or network connections editor; it does not connect automatically.

## Play
    saydo play music             # all MP3s here, or in ~/Music if none here
    saydo listen to music        # same playlist
    saydo play mp3 files         # same playlist
    saydo play mp3 files in downloads
    saydo play file.mp3
    saydo play holiday          # finds a matching song or video here, or in Music, Videos, Downloads

Playlist requests use Audacious, VLC, mpv, or mplayer. Only visible MP3 files directly in the selected folder are included; playback requires one of these players. Individual files also support ffplay or your default app.
`saydo find echo in myscript` searches inside the file.

## Search inside files
`saydo find nice in notes.pdf` ignores capitals and reads text, PDF, `.docx` and `.odt` files.
PDFs need `pdftotext` (package `poppler-utils`). Scanned PDFs are pictures and contain no text to find.
Searching a whole folder reads plain text files only.

## Video, audio and images (needs ffmpeg)
| You type | Re-encodes? |
|---|---|
| `trim clip.mp4 from 1:00 to 2:30` | no |
| `keep first 30s of clip.mp4`, `remove last 10 seconds from clip.mp4` | no |
| `merge a.mp4 and b.mp4` | no (same format and size needed) |
| `mute clip.mp4`, `extract audio from clip.mp4` | no |
| `convert clip.mp4 to mkv` | no |
| `add subtitles clip.srt to clip.mp4`, `remove subtitles from clip.mkv` | no |
| `rotate clip.mp4 right`, `info clip.mp4` | no |
| `compress clip.mp4`, `resize clip.mp4 to 720p` | yes (video only) |
| `convert song.wav to mp3`, `screenshot of clip.mp4 at 0:10` | yes |

Without re-encoding, cuts start on a keyframe, so they can be a few seconds off. The original file is never changed.
To archive files, use `zip`; `compress` is for media only.

## Everyday commands
| You type | What happens |
|---|---|
| `read notes.txt` (also PDF, docx) | shows it in the terminal |
| `create app.py`, `create run.sh` | empty file |
| `create photos` | empty folder (no extension means folder) |
| `write "buy milk" to todo.txt` | adds a line; nothing is erased |
| `overwrite todo.txt with "new list"` | replaces the contents (asks for `yes`) |
| `edit todo.txt` | opens your editor |
| `kazam` | starts the app, or offers to install it |
| `volume up`, `set volume 40`, `mute` | sound |
| `lock screen`, `suspend`, `logout`, `empty trash` | session |
| `battery`, `wifi list`, `open ports`, `show disks`, `cpu temp` | status |
| `google how to mount usb` | opens a web search (needs internet) |

## Lists
    saydo list of mp4 files                # size and name only, biggest first
    saydo list of .mp4 files with size in MB
    saydo list videos in downloads with size in MB
    saydo list installed apps              # or: list installed packages
    saydo is vlc installed
    saydo add package vlc                  # same as install

`list` shows one folder. `find files bigger than 100MB` also searches subfolders.

## Safety
- Commands that change anything and dry runs show the command first. File and app lists show only results.
- Read-only commands with no guessing run immediately.
- Changes ask `[Y/n]`; anything involving a guess (typo, near-miss name) asks `[y/N]`.
- Deleting, killing, removing packages and power commands need a typed `yes`, even with `-y`.
- Deleting `/`, top-level folders, your home or the current folder is refused (for English requests).
- Commands generated from English run without a shell, so file names cannot inject code.
  Real shell syntax that you type yourself is passed to bash as written.

## How it works
1. `engine.py`: is this real shell syntax, English, or a mistyped command?
2. `grammar.py`: matches patterns; only keywords are typo-corrected, never file names.
3. `paths.py`: resolves "download folder", "all pdf files", "x in documents" against the disk.
4. `intents.py`: builds the command. `lexicon.py`: the dictionary.

## Extend
`~/.config/saydo/user.json`:

    {"aliases": {"deploy": "make deploy"},
     "folders": {"projects": "~/code"},
     "packages": {"code editor": "neovim"},
     "typos": {"pign": "ping"}}

A new ability is one function in `intents.py`:

    fixed("lsblk", "?show disks|drives")

## Limits
It only understands the patterns it has. It does not do general reasoning, so "delete files older than a week"
is not supported: find them first, then delete the ones you mean. Package names are Debian-style, with a few overrides for
dnf, pacman, zypper and apk. Tests: `python3 -m unittest discover -s tests -t .`

## USB and current folder
In English requests, usb, USB drive, flash drive, flash dive and sdb1 refer to mounted /dev/sdb1.
A configured "drive sdb1" folder overrides this mapping. Saydo stops if the location is unavailable.
Use here for the current folder, even if a subfolder is named here. Use ./here for that subfolder.
Raw shell commands still use normal shell paths.

    saydo -n copy report.pdf to usb
    saydo -n copy report.pdf from flash drive here
    saydo -n find pdf here

## Everyday wording
USB stick, thumb drive, pen drive, memory stick, USB key and USB flash drive
all use the same sdb1 mapping. Check the destination with -n before moving files.
Quote a literal name such as "notes here" inside the request to keep the last word.

    saydo -n "show me what's on my USB stick"
    saydo -n how much space is left on my thumb drive
    saydo -n can u copy report.pdf over to my pen drive
    saydo -n make a new folder called notes here
    saydo -n search here for pdf files
    saydo -n go up one folder
    saydo -n take me back

## Closest commands
Saydo ranks nearby command spellings using keyboard distance, swapped letters,
extra or missing letters and initial-letter agreement. It shows the correction
before execution. Guesses require confirmation even with -y. If the closest
English verbs tie, type the intended command explicitly. Use -n to preview.

    saydo -n copi file.txt to work
    saydo -n fnd pdf here
    saydo -n creat a fodler called notes here
    saydo -n plese coppy file.txt to ubs

In folder destinations, ubs can be read as usb and heer as here. Existing paths
and quoted names take priority over these spelling guesses.

## Quick command examples
Type a supported command name alone to see examples instead of running it.
This works at the interactive prompt too. Personal aliases take priority.

    saydo ls
    saydo grep
    saydo unzip

Examples are built in for 71 commands. For recognized system tools with a
known help option, Saydo also reads the usage line from local --help output.
Examples remain available if the tool is missing or help times out.
Arguments keep the usual behavior. Use saydo ls . to list the current folder,
saydo ls -la for details, or saydo grep --help for full help.

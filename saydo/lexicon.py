"""The dictionary. Extend here, or in ~/.config/saydo/user.json."""
import json
import os

# @class -> words. Patterns refer to these; typos in them are tolerated.
CLASSES = {
    "move": "move mv transfer relocate send put shift drag",
    "copy": "copy cp duplicate clone",
    "delete": "delete remove rm erase trash destroy",
    "make": "make create new add mkdir",
    "show": "show display view print read cat",
    "list": "list ls show display see",
    "find": "find locate search",
    "install": "install get",
    "uninstall": "uninstall remove delete purge",
    "folder": "folder directory dir folders directories",
    "file": "file document",
    "files": "files stuff contents items",
    "open": "open launch start run execute",
    "compress": "zip archive pack",
    "extract": "extract unzip decompress untar unpack",
    "app": "app application program package software",
    "kill": "kill terminate stop end close quit",
}
CLASSES = {k: set(v.split()) for k, v in CLASSES.items()}

# Applied to the lowercased request before matching.
PHRASES = [
    ("clean up empty folders", "delete empty folders"),
    ("clean up empty files", "delete empty files"),
    ("get rid of", "delete"), ("look for", "find"), ("search for", "find"),
    ("listen to", "play"),
    ("set up", "install"), ("switch to", "go to"), ("change directory to", "go to"),
    ("change to", "go to"), ("navigate to", "go to"), ("take me to", "go to"),
    ("what is", "what's"), ("where am i", "pwd"), ("shut down", "shutdown"),
    ("power off", "shutdown"), ("turn off", "shutdown"), ("how much", "howmuch"), ("show me", "show"), ("give me", "show"), ("how big is", "size of"),
]
FILLERS = [
    "please", "pls", "plz", "hey", "can you", "could you", "would you", "will you",
    "i want to", "i would like to", "i'd like to", "i need to", "i wanna", "help me",
    "let me", "just", "kindly", "can u", "could u", "would u", "i want you to",
    "i need you to", "would you mind", "can you help me", "is it possible to",
]
TRAILERS = ["please", "pls", "for me", "now", "plz", "thanks", "thank you"]
WORD_TYPOS = {"teh": "the", "adn": "and", "ot": "to", "fo": "of", "form": "from",
              "fodler": "folder", "foler": "folder", "flie": "file", "fiel": "file",
              "epty": "empty", "emty": "empty"}
DETERMINERS = {"the", "my", "a", "an", "this", "that"}

# folder alias -> (XDG key or None, fallback relative to home)
FOLDERS = {
    "home": (None, ""), "download": ("DOWNLOAD", "Downloads"), "downloads": ("DOWNLOAD", "Downloads"),
    "document": ("DOCUMENTS", "Documents"), "documents": ("DOCUMENTS", "Documents"),
    "docs": ("DOCUMENTS", "Documents"), "desktop": ("DESKTOP", "Desktop"),
    "picture": ("PICTURES", "Pictures"), "pictures": ("PICTURES", "Pictures"),
    "photos": ("PICTURES", "Pictures"), "music": ("MUSIC", "Music"),
    "video": ("VIDEOS", "Videos"), "videos": ("VIDEOS", "Videos"), "movies": ("VIDEOS", "Videos"),
}
PLACES = {"here": ".", "current": ".", "this": ".", "parent": "..", "up": "..",
          "back": "-", "previous": "-", "root": "/", "temp": "/tmp", "tmp": "/tmp"}

FILE_TYPES = {
    "image": "jpg jpeg png gif webp bmp svg", "picture": "jpg jpeg png gif webp bmp",
    "photo": "jpg jpeg png heic webp", "video": "mp4 mkv avi mov webm",
    "music": "mp3 flac wav ogg m4a", "audio": "mp3 flac wav ogg m4a",
    "document": "pdf doc docx odt txt md", "text": "txt", "python": "py",
    "pdf": "pdf", "zip": "zip", "log": "log", "markdown": "md", "shell": "sh",
    "javascript": "js", "json": "json", "csv": "csv",
}

# spoken name -> package name (apt by default, per-manager overrides below)
PACKAGES = {
    "firefox": "firefox", "chromium": "chromium", "vlc": "vlc", "git": "git", "vim": "vim",
    "neovim": "neovim", "emacs": "emacs", "nano": "nano", "curl": "curl", "wget": "wget",
    "htop": "htop", "tmux": "tmux", "gimp": "gimp", "inkscape": "inkscape", "ffmpeg": "ffmpeg",
    "python": "python3", "pip": "python3-pip", "node": "nodejs", "nodejs": "nodejs",
    "npm": "npm", "docker": "docker.io", "java": "default-jdk", "gcc": "gcc",
    "libreoffice": "libreoffice", "thunderbird": "thunderbird", "tree": "tree",
    "zip": "zip", "unzip": "unzip", "ssh server": "openssh-server", "nginx": "nginx",
    "rust": "rustc", "go": "golang", "obs": "obs-studio", "vscode": "code", "vs code": "code",
    "audacity": "audacity",
}
PM_OVERRIDES = {
    "dnf": {"docker": "moby-engine", "java": "java-latest-openjdk-devel", "pip": "python3-pip"},
    "pacman": {"python": "python", "pip": "python-pip", "docker": "docker", "java": "jdk-openjdk",
               "rust": "rust", "go": "go", "ssh server": "openssh"},
    "zypper": {"docker": "docker", "go": "go"},
    "apk": {"docker": "docker", "pip": "py3-pip", "go": "go"},
}

# Command typos too short or too odd for distance matching.
COMMAND_TYPOS = {
    "sl": "ls", "l": "ls", "lls": "ls", "gti": "git", "got": "git", "gi": "git",
    "cd..": "cd ..", "grpe": "grep", "gerp": "grep", "sudp": "sudo", "suod": "sudo",
    "pyhton": "python3", "pytohn": "python3", "claer": "clear", "clera": "clear",
    "mkdri": "mkdir", "cta": "cat", "vmi": "vim", "ks": "ls", "dc": "cd",
}
COMMON = ("ls cd cp mv rm cat grep find git sudo apt mkdir rmdir touch echo pwd clear man "
          "chmod chown ps top htop kill df du free tar zip unzip ssh scp curl wget ping "
          "python3 pip docker systemctl journalctl vim nano less head tail history exit "
          "make which uname whoami date sort wc diff sed awk").split()
SUBCOMMANDS = {
    "git": "add commit push pull status log diff branch checkout clone merge rebase stash "
           "fetch reset init remote show tag switch restore blame bisect revert mv rm",
    "apt": "install remove update upgrade search show list purge autoremove",
    "docker": "run ps images build pull push stop start rm rmi exec logs compose tag cp info",
    "systemctl": "status start stop restart enable disable reload daemon-reload",
    "pip": "install uninstall list show freeze download",
}


def load_user():
    path = os.path.expanduser("~/.config/saydo/user.json")
    try:
        with open(path) as f:
            data = json.load(f)
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as e:
        print(f"saydo: ignoring {path}: {e}")
        return {}
    PACKAGES.update(data.get("packages", {}))
    COMMAND_TYPOS.update(data.get("typos", {}))
    return data


# purpose -> well-known packages. Only those your repositories offer are shown.
CATEGORIES = {k: v.split() for k, v in {
    "screen recorder": "obs-studio simplescreenrecorder kazam vokoscreen-ng peek",
    "screenshot tool": "flameshot ksnip shutter",
    "video player": "vlc mpv celluloid totem smplayer parole",
    "video editor": "shotcut kdenlive openshot-qt pitivi",
    "music player": "rhythmbox audacious strawberry clementine elisa amarok vlc mpv",
    "audio editor": "audacity ardour",
    "image editor": "gimp krita pinta darktable",
    "drawing app": "krita mypaint inkscape",
    "web browser": "firefox google-chrome chromium chromium-browser brave-browser epiphany-browser falkon vivaldi opera",
    "text editor": "gedit kate mousepad neovim vim nano",
    "pdf reader": "evince okular zathura xournalpp",
    "office suite": "libreoffice abiword gnumeric",
    "torrent client": "qbittorrent transmission-gtk deluge",
    "email client": "thunderbird geary evolution",
    "file manager": "nautilus thunar nemo dolphin pcmanfm caja",
    "terminal": "gnome-terminal konsole kitty alacritty terminator",
    "vpn client": "nm-connection-editor mullvad-vpn protonvpn-app windscribe",
    "system monitor": "htop btop gnome-system-monitor",
    "remote desktop": "remmina tigervnc-viewer",
    "backup tool": "deja-dup timeshift",
    "partition tool": "gparted gnome-disk-utility",
    "chat app": "telegram-desktop pidgin hexchat",
    "game": "supertuxkart supertux 0ad",
}.items()}
CATEGORY_ALIASES = {
    "screen recording": "screen recorder", "screen capture": "screen recorder",
    "screenshot": "screenshot tool",
    "video editing": "video editor", "photo editor": "image editor", "photo editing": "image editor",
    "browser": "web browser", "web": "web browser", "internet": "web browser",
    "files explorer": "file manager", "file explorer": "file manager",
    "files": "file manager",
    "files app": "file manager", "files manager": "file manager",
    "music app": "music player", "audio player": "music player",
    "media player": "video player", "movie player": "video player",
    "vpn": "vpn client", "vpn app": "vpn client",
    "drawing": "drawing app", "paint": "drawing app",
    "pdf viewer": "pdf reader", "pdf": "pdf reader", "office": "office suite",
    "torrent": "torrent client", "email": "email client", "mail client": "email client",
    "backup": "backup tool", "chat": "chat app", "games": "game",
}

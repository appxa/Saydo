import contextlib, io, os, shutil, subprocess, sys, tempfile, unittest
from unittest import mock
from saydo import intents
from saydo.cli import run
from saydo.engine import translate, split_steps
from saydo.paths import Ctx, Fail, Stop

SYSTEM = {"sudo", "apt", "git", "ls", "cat", "kill", "install", "make"}

ENTRY = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "__main__.py"))
ROOT = os.path.dirname(ENTRY)

class T(unittest.TestCase):
    def setUp(self):
        self.old, self.home = os.getcwd(), tempfile.mkdtemp()
        os.chdir(self.home)
        for d in ("Downloads", "Documents", "work"):
            os.mkdir(d)
        for f in ("file.txt", "report.pdf", "a.jpg", "b.png", "my notes.txt", "work/x.py"):
            open(f, "w").close()
        for p in (mock.patch.dict(os.environ, HOME=self.home),
                  mock.patch.object(intents, "manager", lambda: "apt"),
                  mock.patch.object(intents, "installed_packages", lambda pm: None),
                  mock.patch.object(intents, "available_packages", lambda pm: None),
                  mock.patch.object(intents, "describe_package", lambda pm, n: ""),
                  mock.patch.object(intents, "search_packages", lambda pm, w: []),
                  mock.patch.object(intents, "running_processes", lambda: set()),
                  mock.patch.object(intents, "menu_apps", lambda: {}),
                  mock.patch("os.geteuid", lambda: 1000),
                  mock.patch("shutil.which", lambda w: "/usr/bin/" + w if w in SYSTEM else None)):
            p.start(); self.addCleanup(p.stop)

    def tearDown(self):
        os.chdir(self.old); shutil.rmtree(self.home)

    def cmd(self, line):
        return " ".join(c for x in translate(line, Ctx()) for c in x.argv).replace(self.home, "~")

    def test_translations(self):
        cases = {
            "move file.txt to download folder": "mv -i file.txt ~/Downloads",
            "please mvoe the file.txt into my downlods": "mv -i file.txt Downloads",
            "show me all pdf files": None,
            "show file.txt": "cat file.txt",
            "sudo atp update": "sudo apt update",
            "install firefox": "sudo apt install firefox",
            "can you instal firefx for me": "sudo apt install firefox",
            "sl": "ls",
            "gti stauts": "git status",
            "copy reprot.pdf to documents": "cp -i report.pdf ~/Documents",
            "move all images to documents": "mv -i ./a.jpg ./b.png ~/Documents",
            "delete my notes.txt": "rm -- my notes.txt",
            "rename file.txt to old.txt": "mv -i file.txt old.txt",
            "make a new folder called stuff in documents": "mkdir -p ~/Documents/stuff",
            "show me hidden files": None,
            "how much disk space is left?": "df -h",
            "what's in the work folder": None,
            "find \"todo\" in work": "grep -rni -- todo work",
            "go to downloads": "cd ~/Downloads",
            "update my system": "sudo apt update sudo apt upgrade",
            "kill 4321": "kill 4321",
            "ls -la": "ls -la",
            "cat file.txt": "cat file.txt",
            "show the last 5 lines of file.txt": "tail -n 5 file.txt",
        }
        for line, want in cases.items():
            if want:
                with self.subTest(line):
                    self.assertEqual(self.cmd(line), want)

    def test_refuses(self):
        for line in ("delete everything in /", "remove the home folder", "move nothing.zzz to downloads",
                     "move file.txt to archive folder", "flibbertigibbet the wotsit"):
            with self.subTest(line), self.assertRaises(Fail):
                translate(line, Ctx())

    def test_substitution_is_a_literal_name(self):
        argv = translate("create file called $(reboot)x", Ctx())[0].argv
        self.assertEqual(argv, ["touch", "$(reboot)x"])

    def test_completion(self):
        for f in ("file1_hkkufj.txt", "file10.txt"):
            open(f, "w").close()
        self.assertEqual(self.cmd("move file1 to downloads"), "mv -i file1_hkkufj.txt ~/Downloads")
        self.assertEqual(self.cmd("cat file1"), "cat file1_hkkufj.txt")
        self.assertEqual(self.cmd("rename file1 to file2"), "mv -i file1_hkkufj.txt file2")
        open("file1.txt", "w").close()
        with self.assertRaises(Stop):           # two candidates, nobody to ask
            translate("delete file1", Ctx())
        ctx = Ctx()
        ctx.chooser = lambda typed, found: found[0]
        self.assertEqual(translate("delete file1", ctx)[0].argv, ["rm", "--", "file1.txt"])

    def test_size_and_age(self):
        want = "find . -type f -size +100M -exec du -h --apparent-size {} +"
        for line in ("find files bigger than 100MB", "find files bigger 100MB",
                     "find 100MB files bigger", "show files larger than 100 mb"):
            with self.subTest(line):
                self.assertEqual(self.cmd(line), want)
        self.assertIn("-size -1048576c", self.cmd("find files smaller than 1MB"))
        self.assertIn("-mtime +7", self.cmd("find files older than a week in downloads"))
        self.assertEqual(self.cmd("find large files"), want)
        with self.assertRaises(Fail):
            translate("find files bigger", Ctx())
        with self.assertRaises(Fail):
            translate("find files bigger than 100MB owned by bob", Ctx())

    def test_empty_folder_and_file_requests(self):
        SYSTEM.add("rm"); self.addCleanup(SYSTEM.discard, "rm")
        for folder in ("Downloads", "Documents"):
            with open(folder + "/keep.txt", "w") as f:
                f.write("keep")
        os.mkdir("blank")
        os.mkdir("busy")
        with open("busy/keep.txt", "w") as f:
            f.write("keep")
        with open("empty.txt", "w"):
            pass
        for line in ("rm empty folder", "rm epty folder", "rm folders empty",
                     "delete empty directories", "clean up empty folders"):
            with self.subTest(line):
                cmd = translate(line, Ctx())[0]
                self.assertEqual(cmd.argv, ["rmdir", "--", "./blank"])
                self.assertEqual(cmd.risk, intents.DANGER)
        self.assertIn("./empty.txt", translate("remove empty files", Ctx())[0].argv)
        os.mkdir("Downloads/blank")
        self.assertEqual(translate("rm folders empty in downloads", Ctx())[0].argv,
                         ["rmdir", "--", os.path.join(self.home, "Downloads", "blank")])
        preview = self.run_cli("-n", "rm", "epty", "folder")
        self.assertEqual(preview.returncode, 0, preview.stderr)
        self.assertIn("rmdir -- ./blank", preview.stderr)
        self.assertNotIn("rm epty folder", preview.stderr)
        self.assertTrue(os.path.isdir("blank"))
        os.rmdir("blank")
        with self.assertRaisesRegex(Fail, "no empty folders"):
            translate("rm epty folder", Ctx())

    def test_original_shell_commands_and_safe_size_delete(self):
        SYSTEM.update({"rm", "mv", "cp"})
        self.addCleanup(SYSTEM.difference_update, {"rm", "mv", "cp"})
        with open("files.zip", "wb") as f:
            f.write(b"x")
        with open("tiny.txt", "wb") as f:
            f.write(b"hello")
        with open("large.dat", "wb") as f:
            f.truncate(1024 * 1024 + 1)
        for line in ("rm files below 1MB", "delete files smaller than 1MB",
                     "rmm files below 1MB"):
            with self.subTest(line):
                ctx = Ctx()
                cmd = translate(line, ctx)[0]
                self.assertEqual(cmd.argv[:2], ["rm", "--"])
                self.assertIn("./files.zip", cmd.argv)
                self.assertIn("./tiny.txt", cmd.argv)
                self.assertNotIn("./large.dat", cmd.argv)
                self.assertEqual(cmd.risk, intents.DANGER)
                self.assertEqual(ctx.completed, [])
        self.assertEqual(translate("rm files bigger than 1MB", Ctx())[0].argv,
                         ["rm", "--", "./large.dat"])
        for line, argv in (("rm files.zip", ["rm", "files.zip"]),
                           ("rm files.zip tiny.txt", ["rm", "files.zip", "tiny.txt"]),
                           ("rm -- files.zip", ["rm", "--", "files.zip"]),
                           ("ls -la", ["ls", "-la"]),
                           ("mv source target", ["mv", "source", "target"]),
                           ("cp source target", ["cp", "source", "target"])):
            with self.subTest(line):
                self.assertEqual(translate(line, Ctx())[0].argv, argv)
        for line in ("rm files below oneMB", "rm files below", "rm files larger than 1MB tomorrow"):
            with self.subTest(line), self.assertRaises(Fail):
                translate(line, Ctx())
        preview = self.run_cli("-n", "rm", "files", "below", "1MB")
        self.assertEqual(preview.returncode, 0, preview.stderr)
        self.assertIn("./files.zip", preview.stderr)
        self.assertNotIn("note: 'files'", preview.stderr)
        self.assertTrue(os.path.isfile("tiny.txt"))
        self.assertTrue(os.path.isfile("files.zip"))

    def test_list_size_search_ignores_failed_listing_completion(self):
        open("files.zip", "w").close()
        ctx = Ctx()
        cmd = translate("list of files bigger than 100MB", ctx)[0]
        self.assertEqual(cmd.argv[:6], ["find", ".", "-type", "f", "-size", "+100M"])
        self.assertEqual(ctx.notes, [])
        self.assertEqual(ctx.completed, [])
        result = self.run_cli("list", "of", "files", "bigger", "than", "100MB")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stderr, "")

    def test_file_types(self):
        for f in ("audiorelay-0.27.5.deb", "tg_ai_bot.py", "go.sh"):
            open(f, "w").close()
        deb = "sudo apt install ./audiorelay-0.27.5.deb"
        self.assertEqual(self.cmd("install audiorelay-0.27.5.deb"), deb)
        self.assertEqual(self.cmd("install audiorelay"), deb)
        self.assertEqual(self.cmd("run tg_ai_bot.py"), "python3 ./tg_ai_bot.py")
        self.assertEqual(self.cmd("run tg_ai"), "python3 ./tg_ai_bot.py")
        self.assertEqual(self.cmd("run go.sh --fast"), "bash ./go.sh --fast")
        self.assertEqual(self.cmd("open tg_ai_bot.py"), "xdg-open tg_ai_bot.py")
        self.assertEqual(self.cmd("install firefox"), "sudo apt install firefox")

    def test_nearest_command(self):
        for line, expected, verb in [
            ("copi file.txt to work", "cp -i file.txt work", "copy"),
            ("mve file.txt to work", "mv -i file.txt work", "move"),
            ("fnd pdf here", "find . -iname *.pdf", "find"),
            ("creat a fodler called notes here", "mkdir -p notes", "create"),
            ("delet file.txt", "rm -- file.txt", "delete"),
        ]:
            with self.subTest(line=line):
                ctx = Ctx()
                cmd = translate(line, ctx)[0]
                self.assertEqual(" ".join(cmd.argv), expected)
                self.assertIn(f"read '{line.split()[0]}' as '{verb}'", ctx.notes)
        with self.assertRaisesRegex(Fail, "clone, close"):
            translate("cloe file.txt", Ctx())

    def test_near_locations(self):
        with mock.patch("saydo.paths._mounted_device", return_value="work"):
            self.assertEqual(self.cmd("plese coppy file.txt to ubs"), "cp -i file.txt work")
            self.assertEqual(self.cmd("copi file.txt to flahs drvie"), "cp -i file.txt work")
            self.assertEqual(self.cmd("copi file.txt to heer"), "cp -i file.txt .")
            self.assertEqual(self.cmd('copy file.txt to "ubs"'), "cp -i file.txt ubs")
            os.mkdir("ubs")
            self.assertEqual(self.cmd("copy file.txt to ubs"), "cp -i file.txt ubs")

    def test_guess_requires_confirmation(self):
        result = self.run_cli("-y", "mve", "file.txt", "to", "work")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("needs confirmation", result.stderr)
        self.assertTrue(os.path.isfile("file.txt"))

    def test_conversational_locations(self):
        for phrase, expected in {
            "go up one folder": "cd ..",
            "take me back": "cd -",
            "make a new folder called notes here": "mkdir -p notes",
            "create a file named notes.txt here": "touch notes.txt",
            'create a file named "notes here"': "touch notes here",
            "search here for pdf files": "find . -type f -iname *.pdf -print0",
            "move file.txt over to work": "mv -i file.txt work",
        }.items():
            with self.subTest(phrase=phrase):
                self.assertEqual(self.cmd(phrase), expected)

    def test_conversational_usb(self):
        from saydo.paths import USB_NAMES
        with mock.patch("saydo.paths._mounted_device", return_value="work") as mounted:
            for alias in USB_NAMES:
                with self.subTest(alias=alias):
                    self.assertEqual(self.cmd("can u copy file.txt over to my " + alias), "cp -i file.txt work")
            for phrase in ("show me what's on my usb", "what's on the flash drive?", "show me the files on usb"):
                self.assertEqual(translate(phrase, Ctx())[0].display, "list files in work")
            self.assertEqual(self.cmd("how much space is left on my usb stick?"), "df -h -- work")
            mounted.return_value = None
            with self.assertRaises((Stop, Fail)):
                translate("move file.txt onto my thumb drive", Ctx())

    def test_usb_and_here(self):
        os.mkdir("here")
        self.assertEqual(self.cmd("find files here"), "find . -type f")
        self.assertEqual(self.cmd("find pdf here"), "find . -iname *.pdf")
        os.mkdir("usb")
        with mock.patch("saydo.paths._mounted_device", return_value="work") as mounted:
            for alias in ("usb", "USB drive", "flash drive", "flash dive", "sdb1"):
                self.assertEqual(self.cmd("copy file.txt to " + alias), "cp -i file.txt work")
                mounted.assert_called_with("sdb1")
            self.assertEqual(self.cmd("copy x.py from usb here"), "cp -i work/x.py .")
            mounted.return_value = None
            with self.assertRaises((Stop, Fail)):
                translate("move file.txt to usb", Ctx())
        self.assertEqual(self.cmd("copy file.txt to here"), "cp -i file.txt .")

    def test_here(self):
        self.assertEqual(self.cmd("copy work/x.py here"), "cp -i work/x.py .")
        self.assertEqual(self.cmd("move work/x.py here"), "mv -i work/x.py .")
        with self.assertRaisesRegex(Fail, "can't find"):
            translate("copy /kindle/cardfix.py here", Ctx())

    def test_folder_prefix_from_inside_it(self):
        os.mkdir("Downloads/kindle")
        open("Downloads/kindle/cardfix.py", "w").close()
        os.chdir("Downloads")
        self.assertEqual(self.cmd("copy Downloads/kindle/cardfix.py here"),
                         "cp -i ~/Downloads/kindle/cardfix.py .")

    def test_fixes_every_folder(self):
        os.makedirs("Downloads/kindle")
        os.makedirs("Downloads/shotcut")
        open("Downloads/kindle/cardfix.py", "w").close()
        os.chdir("Downloads")
        want = "cp -i ~/Downloads/kindle/cardfix.py ~/Downloads/shotcut"
        for line in ("copy Downloads/kindle/cardfix.py to DownloADS/SHOTCUT/",
                     "copy Kindle/CardFix.py to shot-cut",
                     "copy kindel/cardfix to downlods/shotcat"):
            with self.subTest(line):
                got = self.cmd(line).replace(" kindle/", " ~/Downloads/kindle/")
                self.assertEqual(got.replace(" shotcut", " ~/Downloads/shotcut"), want)
        with self.assertRaisesRegex(Fail, "make folder"):
            translate("copy kindle/cardfix.py to Downloads/zzz/", Ctx())

    def test_uninstall_finds_real_name(self):
        have = {"stellar-visor", "git", "vlc"}
        with mock.patch.object(intents, "installed_packages", lambda pm: have):
            for line in ("uninstall stellarvisor", "uninstall StellarVisor", "remove stellarvisor"):
                with self.subTest(line):
                    self.assertEqual(self.cmd(line), "sudo apt remove stellar-visor")
            with self.assertRaisesRegex(Fail, "no installed package"):
                translate("uninstall nothinghere", Ctx())

    def test_install_looks_up_first(self):
        have = {"kazam", "firefox", "tig", "git", "obs-studio", "simplescreenrecorder"}
        open("Downloads/stellarVisor_1.0_amd64.deb", "w").close()
        with mock.patch.object(intents, "available_packages", lambda pm: have):
            self.assertEqual(self.cmd("install kazam"), "sudo apt install kazam")
            self.assertEqual(self.cmd("install tig"), "sudo apt install tig")
            self.assertEqual(self.cmd("install firefx"), "sudo apt install firefox")
            self.assertEqual(self.cmd("install screenrec"), "sudo apt install simplescreenrecorder")
            self.assertEqual(self.cmd("install stellarvisor"),
                             "sudo apt install ~/Downloads/stellarVisor_1.0_amd64.deb")
            with self.assertRaisesRegex(Fail, "not in your repositories"):
                translate("install qqqzzz", Ctx())

    def test_apps_by_purpose(self):
        have = {"obs-studio", "kazam", "vlc"}
        with mock.patch.object(intents, "available_packages", lambda pm: have):
            for line in ("apps for screenrecorder", "show apps for screen recording",
                         "screen recorder apps", "install screenrecorder", "apps for screen recordr"):
                with self.subTest(line):
                    ctx = Ctx()
                    ctx.menu = lambda title, rows: 1
                    self.assertEqual(translate(line, ctx)[0].argv, ["sudo", "apt", "install", "kazam"])

    def test_open_app_roles_before_filename_completion(self):
        open("browserytools", "w").close()
        open("music player notes.txt", "w").close()
        entries = {
            "Firefox Web Browser": ("firefox", "firefox %u"),
            "Audacious": ("audacious", "audacious %F"),
            "Files": ("org.gnome.Nautilus", "nautilus %U"),
            "VLC media player": ("vlc", "vlc %U"),
            "Network Connections": ("nm-connection-editor", "nm-connection-editor"),
        }
        with mock.patch.object(intents, "menu_apps", lambda: entries), \
             mock.patch("shutil.which", lambda w: "/usr/bin/" + w if w == "gtk-launch" else None):
            for request, launcher in (
                ("open browser", "gtk-launch firefox"),
                ("open music player", "gtk-launch audacious"),
                ("open files explorer", "gtk-launch org.gnome.Nautilus"),
                ("open media player", "gtk-launch vlc"),
                ("open vpn", "gtk-launch nm-connection-editor"),
            ):
                with self.subTest(request):
                    ctx = Ctx()
                    self.assertEqual(translate(request, ctx)[0].argv, launcher.split())
                    self.assertEqual(ctx.completed, [])
                    self.assertEqual(ctx.notes, [])
            self.assertEqual(self.cmd("open browserytools"), "xdg-open browserytools")
            open("browser", "w").close()
            self.assertEqual(self.cmd("open browser"), "xdg-open browser")

    def test_open_app_roles_fallback_and_missing(self):
        open("browserytools", "w").close()
        with mock.patch.object(intents, "menu_apps", lambda: {}), \
             mock.patch("shutil.which", lambda w: "/usr/bin/" + w if w in {"firefox", "audacious", "nautilus", "nm-connection-editor"} else None):
            self.assertEqual(self.cmd("open browser"), "firefox")
            self.assertEqual(self.cmd("open music player"), "audacious")
            self.assertEqual(self.cmd("open file explorer"), "nautilus")
            self.assertEqual(self.cmd("open vpn"), "nm-connection-editor")
        with mock.patch.object(intents, "menu_apps", lambda: {}), \
             mock.patch("shutil.which", lambda w: None):
            with self.assertRaisesRegex(Fail, "no installed web browser"):
                translate("open browser", Ctx())
            with self.assertRaisesRegex(Fail, "no installed music player"):
                translate("open music player", Ctx())
        with mock.patch.object(intents, "menu_apps", lambda: {}), \
             mock.patch("shutil.which", lambda w: "/usr/bin/xdg-open" if w == "xdg-open" else None):
            self.assertEqual(self.cmd("open browser"), "xdg-open about:blank")
            self.assertEqual(self.cmd("open file explorer"), "xdg-open .")

    def test_approximate_app_and_process(self):
        with mock.patch.object(intents, "menu_apps", lambda: {"Stellar Visor": ("stellar-visor", "sv %U")}), \
             mock.patch.object(intents, "running_processes", lambda: {"firefox-bin"}):
            self.assertIn("sv", self.cmd("open stellarvisor"))
            self.assertEqual(self.cmd("kill firefox"), "pkill -x -- firefox-bin")

    def test_find_inside_a_file_without_quotes(self):
        open("mon-brightness", "w").close()
        self.assertEqual(self.cmd("find echo in mon-brightness"), "grep -ni -- echo mon-brightness")
        with self.assertRaises(Fail):
            translate("find echo in nowhere-at-all", Ctx())

    def test_play(self):
        for f in ("file.mp3", "Videos_clip.mp4"):
            open(f, "w").close()
        SYSTEM.add("mpv"); self.addCleanup(SYSTEM.discard, "mpv")
        self.assertEqual(self.cmd("play file.mp3"), "mpv file.mp3")
        self.assertEqual(self.cmd("play file"), "mpv file.mp3")
        self.assertEqual(self.cmd("play videos clip"), "mpv Videos_clip.mp4")
        with self.assertRaises(Fail):
            translate("play file.txt", Ctx())

    def test_play_mp3_playlist(self):
        for name in ("song b.MP3", "song-a.mp3", "files2-updated.zip"):
            with open(name, "w"):
                pass
        os.mkdir("files2-updated")
        os.mkdir("Downloads/nested")
        for name in ("Downloads/track.mp3", "Downloads/nested/skip.mp3"):
            with open(name, "w"):
                pass
        with mock.patch("shutil.which", lambda name: "/usr/bin/mpv" if name == "mpv" else None):
            for line in ("play music", "play songs", "play all mp3 files",
                         "play mp3 files", "play .mp3 files"):
                with self.subTest(line):
                    cmd = translate(line, Ctx())[0]
                    self.assertEqual(cmd.argv, ["mpv", "./song b.MP3", "./song-a.mp3"])
                    self.assertEqual(cmd.risk, intents.SAFE)
            self.assertEqual(translate("play mp3 files in downloads", Ctx())[0].argv,
                             ["mpv", os.path.join(self.home, "Downloads", "track.mp3")])
            os.remove("song b.MP3")
            os.remove("song-a.mp3")
            os.mkdir("Music")
            with open("Music/home.mp3", "w"):
                pass
            self.assertEqual(translate("play music", Ctx())[0].argv,
                             ["mpv", os.path.join(self.home, "Music", "home.mp3")])
            os.remove("Music/home.mp3")
            with self.assertRaisesRegex(Fail, "no MP3 files"):
                translate("play music", Ctx())
        with open("song.mp3", "w"):
            pass
        with mock.patch("shutil.which", lambda name: "/usr/bin/ffplay" if name == "ffplay" else None):
            with self.assertRaisesRegex(Fail, "playlist player"):
                translate("play mp3 files", Ctx())

    def test_search_inside_pdf(self):
        open("Home _ Yupp.pdf", "w").close()
        SYSTEM.add("pdftotext"); self.addCleanup(SYSTEM.discard, "pdftotext")
        cmd = translate('find nice in home_yupp.pdf', Ctx())[0]
        self.assertEqual(cmd.argv[-2:], ["./Home _ Yupp.pdf" if cmd.argv[-2].startswith("./") else "Home _ Yupp.pdf", "nice"])
        self.assertIn("pdftotext", cmd.argv[2])

    def test_ffmpeg(self):
        for f in ("video_2026-05-31.mp4", "video_2026.srt", "song.mp3"):
            open(f, "w").close()
        SYSTEM.update({"ffmpeg", "ffprobe"}); self.addCleanup(SYSTEM.difference_update, {"ffmpeg", "ffprobe"})
        head = "ffmpeg -hide_banner -n "
        self.assertEqual(self.cmd("compress video_2026"),      # the .srt is not offered
                         head + "-i video_2026-05-31.mp4 -c:v libx264 -preset veryfast -crf 28 -c:a copy video_2026-05-31_compressed.mp4")
        self.assertEqual(self.cmd("trim video_2026 from 1:00 to 1:30"),
                         head + "-ss 60 -i video_2026-05-31.mp4 -t 30 -map 0 -c copy -avoid_negative_ts make_zero video_2026-05-31_trim.mp4")
        self.assertIn("-map -0:a -c copy", self.cmd("mute video_2026"))
        self.assertIn("-c copy", self.cmd("convert video_2026 to mkv"))
        self.assertTrue(self.cmd("zip video_2026.srt").startswith("tar -czf"))
        with self.assertRaises(Fail):
            translate("compress file.txt", Ctx())

    def test_split_media_into_parts_and_preserve_raw_cut_options(self):
        open("dune.mp4", "w").close()
        SYSTEM.update({"ffmpeg", "ffprobe", "cut"})
        self.addCleanup(SYSTEM.difference_update, {"ffmpeg", "ffprobe", "cut"})
        with mock.patch("saydo.media.probe", return_value="90"):
            cmds = translate("cut dune.mp4 to 3 parts", Ctx())
            self.assertEqual(len(cmds), 3)
            for i, cmd in enumerate(cmds):
                self.assertEqual(cmd.argv[0], "ffmpeg")
                self.assertEqual(cmd.argv[-1], f"dune_part{i + 1}.mp4")
                self.assertEqual(cmd.argv[cmd.argv.index("-ss") + 1], str(i * 30))
                self.assertEqual(cmd.argv[cmd.argv.index("-t") + 1], "30")
            self.assertEqual(len(translate("split dune.mp4 into 3 parts", Ctx())), 3)
            self.assertEqual(len(translate("divide dune.mp4 in three pieces", Ctx())), 3)
            for line in ("cut dune.mp4 to 0 parts", "cut dune.mp4 to 101 parts",
                         "cut dune.mp4 to a lot of parts", "cut dune.mp4 asdf"):
                with self.subTest(line), self.assertRaises(Fail):
                    translate(line, Ctx())
        self.assertEqual(translate("cut -b 1-3 dune.mp4", Ctx())[0].argv,
                         ["cut", "-b", "1-3", "dune.mp4"])

    def test_read_create_write(self):
        self.assertEqual(self.cmd("read file.txt"), "cat file.txt")
        self.assertEqual(self.cmd("create app.py"), "touch app.py")
        self.assertEqual(self.cmd("create empty run.sh"), "touch run.sh")
        self.assertEqual(self.cmd("create photos"), "mkdir -p photos")
        self.assertEqual(self.cmd("create a folder called x.y"), "mkdir -p x.y")
        self.assertEqual(translate('write "a; rm -rf ~" to file.txt', Ctx())[0].argv[-2:], ["a; rm -rf ~", "file.txt"])
        self.assertEqual(translate("add milk to file", Ctx())[0].argv[-2:], ["milk", "file.txt"])

    def test_bare_app_name(self):
        with mock.patch.object(intents, "menu_apps", lambda: {"Kazam": ("kazam", "kazam")}):
            self.assertIn("kazam", self.cmd("kazam"))

    def test_listing(self):
        open("clip.mp4", "w").close()
        for line, want in {"list .mp4 files": [".", ".mp4", ""],
                           "list .mp4 files with size in MB": [".", ".mp4", "M"],
                           "list of .mp4 files": [".", ".mp4", ""],
                           "list of mp4 files": [".", ".mp4", ""],
                           "list of mp4 files with size in MB": [".", ".mp4", "M"],
                           "list of .mp4 files with size in MB": [".", ".mp4", "M"],
                           "show me all pdf files": [".", ".pdf", ""],
                           "what's in the work folder": ["work", "", ""]}.items():
            with self.subTest(line):
                self.assertEqual(translate(line, Ctx())[0].argv[3:6], want)
        os.unlink("clip.mp4")
        self.assertIn(".mp4", self.cmd("list of mp4 files"))
        with mock.patch.object(intents, "menu_apps", lambda: {"Kazam": ("k", "k")}):
            self.assertIn("Kazam", self.cmd("list installed apps"))
            self.assertIn("Kazam", self.cmd("list of installed apps"))
        self.assertEqual(self.cmd("add package firefox"), "sudo apt install firefox")
        self.assertIn("dpkg-query -W", self.cmd("list of installed packages"))

    def run_cli(self, *words):
        env = {**os.environ, "PYTHONPATH": ROOT}
        return subprocess.run([sys.executable, ENTRY, *words], capture_output=True, text=True, env=env)

    def test_list_output_contains_only_sizes_and_names(self):
        with open("clip.mp4", "wb") as f:
            f.write(b"abc")
        with open("other.mp4", "wb") as f:
            f.write(b"a" * 2048)
        result = self.run_cli("list", "of", ".mp4", "files", "with", "size", "in", "MB")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stderr, "")
        self.assertEqual(result.stdout.splitlines(), ["     0.0 MB  other.mp4", "     0.0 MB  clip.mp4"])

    def test_find_size_output_omits_permissions_and_commands(self):
        with open("large.mp4", "wb") as f:
            f.truncate(101 * 1024 * 1024)
        result = self.run_cli("find", "files", "bigger", "than", "100mb")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stderr, "")
        self.assertEqual(result.stdout.strip(), "101M\t./large.mp4")

    def test_installed_apps_list_has_no_command_banner(self):
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(intents, "menu_apps", lambda: {"Kazam": ("k", "k")}), \
                mock.patch("saydo.cli.execute", return_value=0) as execute, \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = run("list installed apps", Ctx(), mock.Mock(dry_run=False, yes=False))
        self.assertEqual(rc, 0)
        self.assertEqual(execute.call_args.args[0].argv[-1], "Kazam")
        self.assertEqual(err.getvalue(), "")

    def test_find_music_on_named_drive_and_play_results(self):
        os.mkdir("drive")
        os.mkdir("drive/sub")
        tracks = ["drive/a song.mp3", "drive/sub/b.MP3"]
        for name in (*tracks, "drive/sub/not-music.txt"):
            with open(name, "w"):
                pass
        drive = os.path.join(self.home, "drive")
        ctx = Ctx({"folders": {"drive e": drive}})
        cmd = translate("find musics in drive E", ctx)[0]
        self.assertEqual(cmd.argv, ["find", drive, "-type", "f", "-iname", "*.mp3", "-print0"])
        self.assertTrue(cmd.collect)
        os.mkdir("bin")
        player = os.path.join(self.home, "bin/mpv")
        played = os.path.join(self.home, "played.txt")
        with open(player, "w") as f:
            f.write("#!/bin/sh\nprintf '%s\\n' \"$@\" > " + played + "\n")
        os.chmod(player, 0o755)
        from saydo import cli
        output, errors = io.StringIO(), io.StringIO()
        with mock.patch("shutil.which", lambda name: player if name == "mpv" else None), \
                mock.patch.dict(os.environ, PATH=os.path.join(self.home, "bin") + ":" + os.environ["PATH"]), \
                contextlib.redirect_stdout(output), contextlib.redirect_stderr(errors):
            rc = cli.run("find musics in drive E and play them", ctx,
                         mock.Mock(dry_run=False, yes=False))
        self.assertEqual(rc, 0, errors.getvalue())
        self.assertIn(os.path.join(drive, "a song.mp3"), output.getvalue())
        self.assertIn(os.path.join(drive, "sub/b.MP3"), output.getvalue())
        self.assertNotIn("not-music.txt", output.getvalue())
        self.assertRegex(output.getvalue(), r"0B\s+.*a song\.mp3")
        with open(played) as f:
            self.assertEqual(set(f.read().splitlines()), {os.path.join(self.home, name) for name in tracks})
        self.assertNotIn("matches several", errors.getvalue())
        self.assertIn("-> mpv", errors.getvalue())
        os.remove("drive/a song.mp3")
        os.remove("drive/sub/b.MP3")
        output, errors = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(output), contextlib.redirect_stderr(errors):
            rc = cli.run("find musics in drive E and play them", ctx,
                         mock.Mock(dry_run=False, yes=False))
        self.assertEqual(rc, 1)
        self.assertIn("no matches", errors.getvalue())
        self.assertNotIn("-> mpv", errors.getvalue())
        self.assertEqual(output.getvalue(), "")

    def test_drive_alias_errors_and_chain_preview(self):
        from saydo import cli
        from saydo.paths import directory
        from saydo.text import tokenize
        with self.assertRaisesRegex(Fail, "not available"):
            directory(tokenize("drive E"), Ctx({"folders": {"drive e": "/missing"}}))
        with mock.patch("saydo.paths.os.scandir", side_effect=OSError):
            with self.assertRaisesRegex(Fail, "drive e maps to sda3"):
                directory(tokenize("drive E"), Ctx())
        os.mkdir("mounts")
        os.mkdir("mounts/E")
        scandir = os.scandir
        def mounted(root):
            if root == "/media/pc":
                return scandir("mounts")
            raise OSError("unavailable")
        with mock.patch("saydo.paths.pwd.getpwuid", return_value=mock.Mock(pw_name="pc")), \
             mock.patch("saydo.paths.os.scandir", side_effect=mounted):
            self.assertEqual(directory(tokenize("drive e"), Ctx()), "/media/pc/E")
        ctx = Ctx({"folders": {"drive e": self.home}})
        errors = io.StringIO()
        with contextlib.redirect_stderr(errors):
            rc = cli.run("find musics in drive E and play them", ctx,
                         mock.Mock(dry_run=True, yes=False))
        self.assertEqual(rc, 0)
        self.assertIn("find MP3 files", errors.getvalue())
        self.assertIn("play MP3 files found", errors.getvalue())
        with self.assertRaisesRegex(Fail, "first say"):
            translate("play them", Ctx())
        self.assertEqual(split_steps("find music in drive E and play them"),
                         ["find music in drive E", "play them"])
        self.assertEqual(split_steps('find "rock and play" in work'),
                         ['find "rock and play" in work'])
        self.assertEqual(split_steps("find rock and roll"), ["find rock and roll"])
        self.assertEqual(split_steps("make folder z and copy file.txt to z"),
                         ["make folder z", "copy file.txt to z"])

    def test_find_music_using_linux_partition_or_mount_path(self):
        from saydo.paths import directory
        from saydo.text import tokenize
        import json
        os.mkdir("mounted")
        with open("mounted/track.mp3", "wb") as f:
            f.write(b"data")
        mount = os.path.join(self.home, "mounted")
        result = mock.Mock(returncode=0, stdout=json.dumps({
            "blockdevices": [{"name": "sda3", "mountpoints": [mount]}]
        }))
        with mock.patch("saydo.paths.subprocess.run", return_value=result) as lsblk:
            for phrase in ("drive sda3", "drive /dev/sda3"):
                self.assertEqual(directory(tokenize(phrase), Ctx()), mount)
                cmd = translate("find musics in " + phrase, Ctx())[0]
                self.assertEqual(cmd.argv[1], mount)
            lsblk.assert_called_with(
                ["lsblk", "--json", "--output", "NAME,MOUNTPOINTS", "/dev/sda3"],
                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
        self.assertEqual(directory(tokenize("drive " + mount), Ctx()), mount)
        self.assertEqual(translate("find musics in drive " + mount, Ctx())[0].argv[1], mount)
        self.assertEqual(translate("find musics in " + mount, Ctx())[0].argv[1], mount)
        with mock.patch("saydo.paths.subprocess.run", return_value=mock.Mock(returncode=0,
                            stdout='{"blockdevices": [{"mountpoints": [null]}]}')):
            with mock.patch("saydo.paths.os.scandir", side_effect=OSError):
                with self.assertRaisesRegex(Fail, "no mounted folder for drive sda3"):
                    directory(tokenize("drive sda3"), Ctx())
        with self.assertRaisesRegex(Fail, "no folder called"):
            directory(tokenize("drive /mnt/sda3"), Ctx())

    def test_pdf_search_in_bare_partition_and_drive_letters(self):
        from saydo.paths import directory
        from saydo.text import tokenize
        os.mkdir("mounted")
        mount = os.path.join(self.home, "mounted")
        with open("mounted/book.pdf", "w"):
            pass
        with mock.patch("saydo.paths._mounted_device", return_value=mount) as mounted:
            self.assertEqual(translate("find pdf in sda5", Ctx())[0].argv,
                             ["find", mount, "-iname", "*.pdf"])
            mounted.assert_called_with("sda5")
            for letter in "CDEFGHIJZ":
                device = f"sda{ord(letter) - ord('C') + 1}"
                for phrase in (letter, "drive " + letter, letter + ":"):
                    with self.subTest(phrase):
                        self.assertEqual(directory(tokenize(phrase), Ctx()), mount)
                        mounted.assert_called_with(device)
            self.assertEqual(translate("find pdf in E", Ctx())[0].argv[1], mount)
            mounted.assert_called_with("sda3")
            self.assertEqual(translate("find pdf in drive G", Ctx())[0].argv[1], mount)
            mounted.assert_called_with("sda5")
        with mock.patch("saydo.paths._mounted_device", return_value=None), \
             mock.patch("saydo.paths.os.scandir", side_effect=OSError):
            with self.assertRaisesRegex(Fail, "drive g maps to sda5"):
                translate("find pdf in G", Ctx())
            with self.assertRaisesRegex(Fail, "no mounted folder for drive sda5"):
                translate("find pdf in sda5", Ctx())
        os.mkdir("sda5")
        self.assertEqual(directory(tokenize("sda5"), Ctx()), "sda5")
        self.assertEqual(directory(tokenize("E"), Ctx({"folders": {"drive e": mount}})), mount)

    def test_bare_examples(self):
        for tool, sample in [("ls", "ls -la"), ("grep", "grep -i"), ("unzip", "unzip -l archive.zip"),
                             ("tar", "tar -tf"), ("rm", "rm -i"), ("git", "git status")]:
            with self.subTest(tool=tool):
                result = self.run_cli(tool)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn(sample, result.stdout)
                self.assertIn(tool + " --help", result.stdout)
                self.assertNotIn("file.txt", result.stdout)
        for line in ("ls -la", "grep -i hello file.txt", "unzip archive.zip -d output", "grep --help"):
            self.assertIn("-> " + line, self.run_cli("-n", *line.split()).stderr)

    def test_help_lookup_fallback(self):
        from saydo.examples import show_examples
        with mock.patch("saydo.examples.shutil.which", return_value="/usr/bin/ls"), \
             mock.patch("saydo.examples.subprocess.run", side_effect=subprocess.TimeoutExpired("ls", 2)) as probe, \
             contextlib.redirect_stdout(io.StringIO()) as output:
            self.assertTrue(show_examples("ls", Ctx()))
            self.assertIn("ls -la", output.getvalue())
            self.assertFalse(show_examples("ls -l", Ctx()))
            self.assertFalse(show_examples("unknown-tool", Ctx()))
            self.assertFalse(show_examples("ls", Ctx({"aliases": {"ls": "ls -a"}})))
            probe.assert_called_once()

    def test_help_and_examples_are_read_only(self):
        from saydo import cli
        for flag, snippets in (
            ("--help", ("--examples", "find pdf in sda5", "find musics in drive E and play them")),
            ("--examples", ("C -> sda1", "G -> sda5", "play mp3 files", "add package vlc", "rm empty folder")),
        ):
            with self.subTest(flag), mock.patch.object(cli, "run", side_effect=AssertionError("ran command")), \
                 mock.patch.object(cli, "load_user", side_effect=AssertionError("loaded settings")):
                result = self.run_cli(flag)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(result.stderr, "")
                for snippet in snippets:
                    self.assertIn(snippet, result.stdout)
        with mock.patch.object(cli, "run", side_effect=AssertionError("ran command")), \
             mock.patch.object(cli, "load_user", side_effect=AssertionError("loaded settings")), \
             contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(cli.main(["--examples"]), 0)
        self.assertIn("saydo find pdf in sda5", out.getvalue())

    def test_everyday_drive_and_file_type_searches(self):
        os.mkdir("mounted")
        with open("mounted/book.pdf", "w"):
            pass
        with open("mounted/film.mp4", "wb") as f:
            f.write(b"video")
        with open("mounted/song.mp3", "w"):
            pass
        ctx = Ctx({"folders": {"drive e": "mounted", "drive g": "mounted"}})
        for request, pattern in (
            ("find pdfs on G", "*.pdf"),
            ("find mp4 files on drive G", "*.mp4"),
            ("find .mp4 files", "*.mp4"),
            ("find mp4 videos", "*.mp4"),
        ):
            with self.subTest(request):
                cmd = translate(request, ctx)[0]
                self.assertEqual(cmd.argv[cmd.argv.index("-iname") + 1], pattern)
                self.assertTrue(cmd.collect)
                self.assertEqual(cmd.argv[-1], "-print0")
        self.assertIn("*.pdf", translate("find pdfs in drive G", ctx)[0].argv)
        self.assertIn("*.mp4", translate("find videos", ctx)[0].argv)
        self.assertIn("*.mp3", translate("find songs on drive E", ctx)[0].argv)
        self.assertIn("*.mp3", translate("find mp3s in drive E", ctx)[0].argv)
        self.assertEqual(split_steps("find songs on drive E and play them"),
                         ["find songs on drive E", "play them"])
        with mock.patch("shutil.which", lambda w: "/usr/bin/mpv" if w == "mpv" else None):
            self.assertEqual(translate("listen to music in mounted", ctx)[0].argv[0], "mpv")
        result = self.run_cli("find", "mp4", "files", "in", "mounted")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("5B  mounted/film.mp4", result.stdout)
        self.assertNotIn("song.mp3", result.stdout)

    def test_everyday_app_questions(self):
        with mock.patch.object(intents, "menu_apps", lambda: {"Firefox": ("firefox", "firefox %U")}):
            self.assertIn("Firefox", translate("what apps are installed", Ctx())[0].argv)
        self.assertEqual(translate("what packages are installed", Ctx())[0].argv[0], "dpkg-query")
        with mock.patch.object(intents, "menu_apps", lambda: {"Firefox": ("firefox", "firefox %U")}), \
             mock.patch("shutil.which", lambda w: "/usr/bin/gtk-launch" if w == "gtk-launch" else None):
            self.assertEqual(self.cmd("open internet"), "gtk-launch firefox")

    def test_less_than_delete_and_split_command(self):
        SYSTEM.update({"rm", "split", "ffprobe", "ffmpeg"})
        self.addCleanup(SYSTEM.difference_update, {"rm", "split", "ffprobe", "ffmpeg"})
        with open("tiny.txt", "w"):
            pass
        with open("large.dat", "wb") as f:
            f.truncate(1024 * 1024 + 1)
        with open("dune.mp4", "wb") as f:
            f.write(b"video")
        for request in ("rm files less than 1 MB", "delete files under 1MB"):
            with self.subTest(request):
                cmd = translate(request, Ctx())[0]
                self.assertEqual(cmd.risk, intents.DANGER)
                self.assertIn("./tiny.txt", cmd.argv)
                self.assertNotIn("./large.dat", cmd.argv)
        cmd = translate("rm files more than 1MB", Ctx())[0]
        self.assertEqual(cmd.argv, ["rm", "--", "./large.dat"])
        self.assertEqual(cmd.risk, intents.DANGER)
        with mock.patch("saydo.media.probe", return_value="90"):
            self.assertEqual(len(translate("split dune.mp4 into 3 pieces", Ctx())), 3)
        self.assertEqual(translate("split -b 100M dune.mp4", Ctx())[0].argv,
                         ["split", "-b", "100M", "dune.mp4"])
        with self.assertRaises(Fail):
            translate("rm files less than a lot", Ctx())

    def test_steps(self):
        self.assertEqual(len(split_steps("make folder z and then move file.txt to z")), 2)
        self.assertEqual(len(split_steps('find "now and then" in work')), 1)

if __name__ == "__main__":
    unittest.main()

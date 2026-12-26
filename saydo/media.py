"""ffmpeg jobs. Streams are copied (no re-encoding) wherever ffmpeg allows it.
Every job writes a new file and never overwrites one."""
import os
import re
import shlex
import shutil
import subprocess

from .intents import SAFE, Cmd, _choose, intent
from .paths import Fail, Stop, _key, folder_path, locate

VIDEO = "mp4 mkv mov avi webm m4v flv wmv ts mpg mpeg 3gp".split()
AUDIO = "mp3 m4a aac wav flac ogg opus wma mka".split()
IMAGE = "jpg jpeg png webp bmp".split()
SUBS = "srt ass vtt".split()
ANY = VIDEO + AUDIO + IMAGE
FAST = ["-preset", "veryfast"]


def _ext(path):
    return os.path.splitext(path)[1].lower().lstrip(".")


def media(ctx, toks, kinds=ANY):
    """One input file of the right kind, from an exact or partial name."""
    name = " ".join(toks)
    path = os.path.expanduser(name)
    if not os.path.isfile(path):
        head, tail = os.path.split(path)
        if head:
            base = locate([type(toks[0])(head)], ctx, partial="dir")
            folders = [base] if base else []
        else:
            folders = [".", *(folder_path(f, ctx) for f in ("videos", "music", "downloads"))]
        path = None
        for folder in folders:
            try:
                names = sorted(n for n in os.listdir(folder) if _ext(n) in kinds)
            except OSError:
                continue
            found = ([n for n in names if _key(n).startswith(_key(tail))]
                     or [n for n in names if _key(tail) in _key(n)])
            if found:
                found = [n if folder == "." else os.path.join(folder, n) for n in found]
                path = _choose(ctx, name, found, "files")
                ctx.completed.append(f"'{name}' -> '{path}'")
                break
        path = path or locate(toks, ctx)        # "x in documents"
    if not path or not os.path.isfile(path):
        raise Fail(f"can't find a matching file for '{name}'")
    if _ext(path) not in kinds:
        raise Fail(f"'{path}' is not a {'/'.join(kinds[:4])}... file (to archive it, say: zip)")
    return path


def _file(path):
    """A leading dash must not look like an option."""
    return "./" + path if path.startswith("-") else path


def _out(path, tag, ext=None):
    stem, old = os.path.splitext(path)
    ext = "." + ext if ext else old
    out, n = f"{stem}{tag}{ext}", 2
    while os.path.exists(out):
        out, n = f"{stem}{tag}{n}{ext}", n + 1
    return _file(out)


def _need(tool="ffmpeg"):
    if not shutil.which(tool):
        raise Stop(f"this needs {tool}: saydo install ffmpeg")


def ffmpeg(before, path, after, out):
    _need()
    return Cmd(["ffmpeg", "-hide_banner", "-n", *before, "-i", _file(path), *after, out])


def probe(path, entry, stream=None):
    _need("ffprobe")
    argv = ["ffprobe", "-v", "error", *(["-select_streams", stream] if stream else []),
            "-show_entries", entry, "-of", "csv=p=0", _file(path)]
    lines = subprocess.run(argv, capture_output=True, text=True).stdout.split()
    return lines[0].strip(",") if lines else ""


def seconds(toks):
    """'90', '90s', '1:30', '00:01:30', '1m30s', '2 minutes' -> seconds."""
    text = "".join(toks).lower()
    if re.fullmatch(r"(\d+:){1,2}\d+(\.\d+)?", text):
        total = 0.0
        for part in text.split(":"):
            total = total * 60 + float(part)
        return total
    units = {"h": 3600, "m": 60, "s": 1, "": 1}
    parts = re.findall(r"(\d+(?:\.\d+)?)(hours?|hrs?|h|minutes?|mins?|m|seconds?|secs?|s|)", text)
    if not parts or "".join(n + u for n, u in parts) != text:
        raise Fail(f"'{' '.join(toks)}' is not a time (try 90, 1:30 or 2m)")
    return sum(float(n) * units[u[:1]] for n, u in parts)


def _cut(path, start=0, length=None):
    before = ["-ss", f"{start:g}"] if start else []
    after = (["-t", f"{length:g}"] if length is not None else []) + ["-map", "0", "-c", "copy",
                                                                   "-avoid_negative_ts", "make_zero"]
    return ffmpeg(before, path, after, _out(path, "_trim"))


def _copy_note(ctx):
    ctx.completed.append("no re-encoding: fast and lossless; cuts snap to the nearest keyframe")


@intent("cut|split|divide {src} to|into|in {count} parts|pieces|segments")
def _split_parts(ctx, s):
    count_text = " ".join(s["count"]).lower()
    count = {"two": 2, "three": 3, "four": 4, "five": 5,
             "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10}.get(count_text)
    if count is None and count_text.isdigit():
        count = int(count_text)
    if count is None or not 2 <= count <= 100:
        raise Fail("choose between 2 and 100 parts")
    path = media(ctx, s["src"], VIDEO + AUDIO)
    _need("ffprobe")
    try:
        duration = float(probe(path, "format=duration") or 0)
    except ValueError:
        duration = 0
    if not 0 < duration < float("inf"):
        raise Fail("could not read the file duration")
    if duration < count:
        raise Fail("the file is too short for that many parts")
    stem, ext = os.path.splitext(path)
    outputs = []
    for i in range(count):
        out = _out(path, f"_part{i + 1}")
        outputs.append(ffmpeg(["-ss", f"{duration * i / count:g}"], path,
                              ["-t", f"{duration / count:g}", "-map", "0", "-c", "copy",
                               "-avoid_negative_ts", "make_zero"], out))
    return outputs


@intent("trim|cut|clip {src} from {start} to {end}", "trim|cut|clip {src} {start} to {end}",
        "trim|cut|clip {src} from {start}")
def _trim(ctx, s):
    path = media(ctx, s["src"], VIDEO + AUDIO)
    start = seconds(s["start"])
    length = None
    if "end" in s and [t.lower() for t in s["end"]] != ["end"]:
        length = seconds(s["end"]) - start
        if length <= 0:
            raise Fail("the end time must be after the start time")
    cmd = _cut(path, start, length)
    _copy_note(ctx)
    return cmd


@intent("keep ?the first|last {time} of|from {src}", "trim|cut|remove|delete ?the first|last {time} of|from {src}")
def _ends(ctx, s):
    path = media(ctx, s["src"], VIDEO + AUDIO)
    n = seconds(s["time"])
    keep, first = "keep" in ctx.last_words, "first" in ctx.last_words
    if keep and first:
        cmd = _cut(path, 0, n)
    elif keep:
        cmd = ffmpeg(["-sseof", f"-{n:g}"], path, ["-map", "0", "-c", "copy"], _out(path, "_trim"))
    elif first:
        cmd = _cut(path, n)
    else:
        total = float(probe(path, "format=duration") or 0)
        if total <= n:
            raise Fail("that is as long as the whole file, or its length can't be read")
        cmd = _cut(path, 0, total - n)
    _copy_note(ctx)
    return cmd


@intent("compress ?the ?video|audio|image|photo {src}", "reduce ?the size of {src}", "shrink {src}")
def _compress(ctx, s):
    path = media(ctx, s["src"])
    ext = _ext(path)
    if ext in IMAGE:
        return ffmpeg([], path, ["-q:v", "8"], _out(path, "_compressed", "jpg"))
    if ext in AUDIO:
        return ffmpeg([], path, ["-b:a", "96k"], _out(path, "_compressed", "mp3"))
    ctx.completed.append("shrinking a video has to re-encode the picture; the sound is copied")
    keep = "mp4" if ext not in ("mp4", "mkv", "mov") else None
    audio = ["-c:a", "aac"] if ext in ("webm", "wmv") else ["-c:a", "copy"]
    return ffmpeg([], path, ["-c:v", "libx264", *FAST, "-crf", "28", *audio], _out(path, "_compressed", keep))


@intent("extract ?the audio|sound|music from|of {src}", "extract ?the audio|sound|music from|of {src} as|to {fmt}")
def _audio(ctx, s):
    path = media(ctx, s["src"], VIDEO)
    codec = probe(path, "stream=codec_name", "a:0")
    if not codec:
        raise Fail("that video has no sound")
    native = {"aac": "m4a", "mp3": "mp3", "opus": "opus", "vorbis": "ogg", "flac": "flac"}.get(codec, "mka")
    want = s["fmt"][0].lower().lstrip(".") if "fmt" in s else native
    if want not in AUDIO:
        raise Fail(f"'{want}' is not an audio format")
    how = ["-c:a", "copy"] if want in (native, "mka") else []
    return ffmpeg([], path, ["-vn", *how], _out(path, "_audio", want))


@intent("mute {src}", "remove|delete ?the audio|sound from|of {src}")
def _mute(ctx, s):
    path = media(ctx, s["src"], VIDEO)
    return ffmpeg([], path, ["-map", "0", "-map", "-0:a", "-c", "copy"], _out(path, "_muted"))


@intent("remove|delete ?the subtitles|subs from|of {src}")
def _nosubs(ctx, s):
    path = media(ctx, s["src"], VIDEO)
    return ffmpeg([], path, ["-map", "0", "-map", "-0:s", "-c", "copy"], _out(path, "_nosubs"))


@intent("add ?subtitles|subtitle|subs {subs} to|into {src}")
def _addsubs(ctx, s):
    subs = media(ctx, s["subs"], SUBS)
    path = media(ctx, s["src"], ["mp4", "mkv", "mov", "m4v"])
    codec = "srt" if _ext(path) == "mkv" else "mov_text"
    return ffmpeg([], path, ["-i", _file(subs), "-map", "0:v", "-map", "0:a?", "-map", "1",
                             "-c", "copy", "-c:s", codec], _out(path, "_subbed"))


@intent("merge|join|combine ?the ?videos|audio|files {src}", "merge|join|combine {src} into|as {out}")
def _merge(ctx, s):
    groups, cur = [], []
    for t in s["src"]:
        if not t.quoted and t.lower() in (",", "and", "with", "&"):
            groups.append(cur)
            cur = []
        else:
            cur.append(t)
    groups = [g for g in (*groups, cur) if g]
    if len(groups) == 1:            # "merge a.mp4 b.mp4"
        groups = [[t] for t in groups[0]]
    if len(groups) < 2:
        raise Fail("name at least two files to merge")
    paths = [media(ctx, g, VIDEO + AUDIO) for g in groups]
    out = " ".join(s["out"]) if "out" in s else _out(paths[0], "_merged")
    if os.path.exists(out):
        raise Fail(f"{out} already exists")
    _need()
    listing = "".join("file 'file:%s'\n" % os.path.abspath(p).replace("'", "'\\''") for p in paths)
    script = 'printf %s "$1" | ffmpeg -hide_banner -n -protocol_whitelist file,pipe,fd -f concat -safe 0 -i - -c copy "$2"'
    ctx.completed.append("joining without re-encoding needs files with the same format and size")
    return Cmd(["bash", "-c", script, "saydo", listing, _file(out)],
               display=f"ffmpeg -f concat -i <{', '.join(map(shlex.quote, paths))}> -c copy {shlex.quote(out)}")


@intent("convert {src} to|into {fmt}", "convert {src} {fmt}")
def _convert(ctx, s):
    path = media(ctx, s["src"])
    want = s["fmt"][-1].lower().lstrip(".")
    old = _ext(path)
    if want == "gif" and old in VIDEO:
        return ffmpeg([], path, ["-vf", "fps=10,scale=480:-2"], _out(path, "", "gif"))
    if want not in ANY:
        raise Fail(f"I can't convert to '{want}'")
    how = []
    if old in VIDEO and want in ("mp4", "mkv", "mov", "m4v", "ts"):
        how = ["-c", "copy"]
        ctx.completed.append("changing the container only, no re-encoding")
    elif old in VIDEO and want in AUDIO:
        how = ["-vn"]
    return ffmpeg([], path, how, _out(path, "", want))


@intent("rotate {src} ?by {angle} ?degrees", "rotate {src}")
def _rotate(ctx, s):
    path = media(ctx, s["src"], VIDEO)
    words = [t.lower() for t in s.get("angle", [])] or ["90"]
    angle = {"right": 90, "left": 270, "90": 90, "180": 180, "270": 270}.get(words[0])
    if angle is None:
        raise Fail("rotate by 90, 180, 270, left or right")
    _need()
    version = subprocess.run(["ffmpeg", "-version"], capture_output=True, text=True).stdout
    major = re.search(r"version n?(\d+)", version)
    if major and int(major[1]) < 6:
        return ffmpeg([], path, ["-map", "0", "-c", "copy", "-metadata:s:v:0", f"rotate={angle}"],
                      _out(path, "_rotated"))
    return ffmpeg(["-display_rotation", str(-angle)], path, ["-map", "0", "-c", "copy"], _out(path, "_rotated"))


@intent("resize|scale {src} to {height}")
def _resize(ctx, s):
    path = media(ctx, s["src"], VIDEO)
    h = s["height"][0].lower().rstrip("p")
    if not h.isdigit() or not 100 <= int(h) <= 4320:
        raise Fail("give a height such as 720p")
    return ffmpeg([], path, ["-vf", f"scale=-2:{h}", "-c:v", "libx264", *FAST, "-crf", "23", "-c:a", "copy"],
                  _out(path, f"_{h}p"))


@intent("screenshot|snapshot|frame of|from {src} at {time}")
def _frame(ctx, s):
    path = media(ctx, s["src"], VIDEO)
    return ffmpeg(["-ss", f"{seconds(s['time']):g}"], path, ["-frames:v", "1"], _out(path, "_frame", "jpg"))


@intent("?show info|details|duration|length of|about|for {src}", "info {src}")
def _info(ctx, s):
    path = media(ctx, s["src"])
    _need("ffprobe")
    return Cmd(["ffprobe", "-hide_banner", _file(path)], SAFE)

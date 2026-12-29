import json
import os
import re
import subprocess
import tempfile
import urllib.request
from pathlib import Path

VIDEO_ID = re.compile(r"[A-Za-z0-9_-]{11}")
LINK = re.compile(
    r"(?:https?://)?(?:(?:www|m|music)\.)?"
    r"(?:youtu\.be/|youtube(?:-nocookie)?\.com/(?:watch\?(?:[^#\s]*&)?v=|shorts/|embed/|live/))"
    r"([A-Za-z0-9_-]{11})(?![A-Za-z0-9_-])"
)
HOST = re.compile(r"(?:https?://)?(?:[A-Za-z0-9-]+\.)*(?:youtu\.be|youtube(?:-nocookie)?\.com)(?:[/?#:]|$)", re.IGNORECASE)
NO_CONNECTION = re.compile(r"^ERROR: (?:.*caused by (?:(?:TransportError|ProxyError|SSLError|CertificateVerifyError)\(|<IncompleteRead)|\s*\[download\] Got error:)", re.MULTILINE)
FETCH_TIMEOUT_S = 120
AUDIO_TIMEOUT_S = 600
AUDIO_LIMIT = "300M"
ORIGINAL_VOICE = 10
LOW_PRIORITY = ["nice", "-n", "19"] if os.name == "posix" else []


class ImportRefused(Exception):
    def __init__(self, code, languages=()):
        super().__init__(code)
        self.code = code
        self.languages = list(languages)


def video_id_from(link):
    match = LINK.match(link.strip())
    if not match:
        if HOST.match(link.strip()):
            raise ImportRefused("bad_link")
        return None
    return match.group(1)


def watch_url(video_id):
    return f"https://www.youtube.com/watch?v={video_id}"


def run_yt_dlp(url, timeout, *options, launcher=()):
    command = [*launcher, "yt-dlp", "--ignore-config", "--no-playlist", *options, "--", url]
    try:
        done = subprocess.run(command, capture_output=True, text=True, timeout=timeout)
    except FileNotFoundError:
        raise ImportRefused("yt_dlp_missing")
    except subprocess.TimeoutExpired:
        raise ImportRefused("youtube_unreachable")
    if done.returncode != 0:
        print(done.stderr, flush=True)
        raise ImportRefused("youtube_unreachable" if NO_CONNECTION.search(done.stderr) else "video_unavailable")
    return done.stdout


def fetch_info(video_id):
    info = json.loads(run_yt_dlp(watch_url(video_id), FETCH_TIMEOUT_S, "--skip-download", "--ignore-no-formats-error", "-J"))
    if not info.get("duration") and not info.get("live_status"):
        raise ImportRefused("video_unavailable")
    if info.get("playable_in_embed") is False:
        raise ImportRefused("embed_blocked")
    if info.get("live_status") in ("is_live", "is_upcoming", "post_live"):
        raise ImportRefused("live_video")
    return info


def fetch_audio(video_id):
    with tempfile.TemporaryDirectory() as folder:
        file = Path(folder) / "audio.m4a"
        run_yt_dlp(
            watch_url(video_id), AUDIO_TIMEOUT_S, "--no-progress", "--fixup", "never", "--max-filesize", AUDIO_LIMIT,
            "-S", "lang,+size,+br", "-f", "ba[ext=m4a][acodec=mp4a.40.5][protocol=https][format_id!*=drc]", "-o", str(file),
            launcher=LOW_PRIORITY,
        )
        if not file.exists():
            raise ImportRefused("audio_unavailable")
        return file.read_bytes()


def base(language):
    return language.split("-")[0]


def original_language(info, spoken):
    voices = [f for f in info.get("formats") or [] if f.get("vcodec") == "none" and f.get("acodec") not in (None, "none")]
    marked = [f["language"] for f in voices if f.get("language") and (f.get("language_preference") or 0) >= ORIGINAL_VOICE]
    if marked:
        return marked[0]
    languages = {base(f["language"]) for f in voices if f.get("language")} | {base(k) for k in spoken}
    if not voices or len(languages) > 1:
        return None
    return info.get("language") or next(iter(spoken), None)


def pick_track(info, language):
    manual = {k: v for k, v in (info.get("subtitles") or {}).items() if k != "live_chat"}
    spoken = {k.removesuffix("-orig"): v for k, v in (info.get("automatic_captions") or {}).items() if k.endswith("-orig")}
    choices = {**spoken, **manual}
    if not choices:
        raise ImportRefused("no_captions")
    if language in choices:
        return choices[language]
    original = None if language else original_language(info, spoken)
    if original:
        for tracks in (manual, spoken):
            matches = [k for k in tracks if k == original] or [k for k in tracks if base(k) == base(original)]
            if matches:
                return tracks[matches[0]]
    raise ImportRefused("choose_language", sorted(choices))


def fetch_track(formats):
    url = next((f["url"] for f in formats if f.get("ext") == "json3"), None)
    if url is None:
        raise ImportRefused("no_captions")
    try:
        with urllib.request.urlopen(url, timeout=30) as response:
            return json.load(response)
    except (OSError, ValueError) as error:
        print(f"caption download failed: {error}", flush=True)
        raise ImportRefused("youtube_unreachable")

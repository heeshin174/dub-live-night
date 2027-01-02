import argparse
import base64
import hashlib
import json
import math
import os
import re
import shutil
import threading
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from links import download, fetch_link_info, link_id
from listener import Listener, installed
from scenes import build_lines, build_scenes, parse_words, spread
from store import WAVE_STEP_MS, CorruptScores, CorruptVideo, Store
from youtube import VIDEO_ID, ImportRefused, fetch_audio, fetch_info, fetch_track, pick_track, video_id_from

PROJECT = Path(__file__).resolve().parent.parent
STATIC = Path(__file__).resolve().parent / "static"
PAGES = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/style.css": ("style.css", "text/css; charset=utf-8"),
    "/app.js": ("app.js", "text/javascript; charset=utf-8"),
    "/player.js": ("player.js", "text/javascript; charset=utf-8"),
    "/voice.js": ("voice.js", "text/javascript; charset=utf-8"),
    "/capture.js": ("capture.js", "text/javascript; charset=utf-8"),
    "/ownplayer.js": ("ownplayer.js", "text/javascript; charset=utf-8"),
    "/wave.js": ("wave.js", "text/javascript; charset=utf-8"),
    "/score.js": ("score.js", "text/javascript; charset=utf-8"),
    "/effects.js": ("effects.js", "text/javascript; charset=utf-8"),
}
TAKE_PATH = re.compile(rf"/api/videos/({VIDEO_ID.pattern})/takes/(\d{{1,5}})")
AUDIO_PATH = re.compile(rf"/api/videos/({VIDEO_ID.pattern})/audio")
WAVE_PATH = re.compile(rf"/api/videos/({VIDEO_ID.pattern})/wave")
VIDEO_PATH = re.compile(rf"/api/videos/({VIDEO_ID.pattern})")
LINE_PATH = re.compile(rf"/api/videos/({VIDEO_ID.pattern})/lines/(\d{{1,5}})")
PLACE_PATH = re.compile(rf"/api/videos/({VIDEO_ID.pattern})/place/(\d{{1,5}})")
MEDIA_PATH = re.compile(rf"/media/({VIDEO_ID.pattern})")
JSON_KIND = "application/json; charset=utf-8"
RANGE = re.compile(r"bytes=(\d*)-(\d*)")
MEDIA_KINDS = {"mp4": "video/mp4", "m4v": "video/mp4", "mov": "video/mp4", "webm": "video/webm", "mkv": "video/webm"}
PORT_SUFFIX = re.compile(r":\d+$")
LINK_LIMIT = 4_000
TAKE_LIMIT = 5_000_000
WAVE_LIMIT = 5_000_000
IMPORT_LOCK = threading.Lock()
DOWNLOAD_LOCKS = {}
DOWNLOAD_LOCK = threading.Lock()
DOWNLOADING = {}
AUDIO_LOCKS = {}
EDIT_LOCK = threading.Lock()
FILE_LOCK = threading.Lock()
FILE_LIMIT = 20_000_000_000
SPARE_DISK = 1_000_000_000
PIECE = 1 << 20
TEXT_LIMIT = 500
SCORE_QUERY = re.compile(r"score=(\d{1,2}|100)&combo=([1-9]\d{0,4}|0)")


class Refused(Exception):
    def __init__(self, status, code, **details):
        super().__init__(code)
        self.status = status
        self.body = {"error": code, **details}


def import_video(store, listener, link, language):
    video_id = video_id_from(link)
    if video_id is None:
        info = fetch_link_info(link)
        if info["extractor_key"] != "Youtube":
            return import_link(store, listener, info)
        video_id = info["id"]
    with IMPORT_LOCK:
        if store.load_video(video_id) is None:
            info = fetch_info(video_id)
            lines = build_lines(parse_words(fetch_track(pick_track(info, language))))
            if not lines:
                raise ImportRefused("no_captions")
            store.save_video({
                "id": video_id,
                "title": info["title"],
                "duration": round(info["duration"] * 1000),
                "scenes": build_scenes(lines, info.get("chapters") or []),
            })
    return video_id


def import_link(store, listener, info):
    if not installed():
        raise ImportRefused("listen_missing")
    video_id = link_id(info)
    with DOWNLOAD_LOCKS.setdefault(video_id, threading.Lock()):
        if store.load_video(video_id) is None and video_id not in listener.progress:
            file, path = store.unfinished_file()
            file.close()
            try:
                with DOWNLOAD_LOCK:
                    room = min(FILE_LIMIT, shutil.disk_usage(store.root).free - SPARE_DISK - still_coming())
                    if room <= 0:
                        raise ImportRefused("disk_full")
                    DOWNLOADING[video_id] = (min(room, info.get("filesize") or info.get("filesize_approx") or 0), path)
                kind = download(info, path, room)
                with FILE_LOCK:
                    store.add_file(path, kind, {"id": video_id, "title": info["title"][:200], "link": info["webpage_url"]})
                    listener.add(video_id)
            finally:
                Path(path).unlink(missing_ok=True)
                with DOWNLOAD_LOCK:
                    DOWNLOADING.pop(video_id, None)
    return video_id


def still_coming():
    total = 0
    for size, path in DOWNLOADING.values():
        try:
            total += max(0, size - Path(path).stat().st_size)
        except FileNotFoundError:
            pass
    return total


def audio_lock(video_id):
    return AUDIO_LOCKS.setdefault(video_id, threading.Lock())


def original_audio(store, video_id):
    with audio_lock(video_id):
        if store.wave_path(video_id).exists():
            raise Refused(409, "wave_ready")
        path = store.audio_path(video_id)
        if not path.exists():
            store.save_audio(video_id, fetch_audio(video_id))
        return path.read_bytes()


def summary(store, video_id):
    try:
        outline = store.outline(video_id)
    except CorruptVideo:
        return {"id": video_id, "error": "data_corrupt", "takes": len(store.take_numbers(video_id))}
    return {"id": video_id, **outline, "takes": len(store.take_numbers(video_id))}


def readable_scores(store, video_id):
    try:
        return store.load_scores(video_id)
    except CorruptScores:
        traceback.print_exc()
        return None


def unfinished(store, listener):
    for video_id in store.pending_ids():
        heard = listener.progress.get(video_id)
        try:
            pending = store.load_pending(video_id)
        except FileNotFoundError:
            continue
        yield {
            "id": video_id,
            "title": pending["title"],
            "source": "file",
            "listening": heard or 0,
            "error": pending.get("error") or (None if video_id in listener.progress else "listen_failed"),
        }


class Handler(BaseHTTPRequestHandler):
    store = None
    listener = None
    hosts = {"localhost", "127.0.0.1", "[::1]"}

    def do_GET(self):
        self.answer(self.get)

    def do_POST(self):
        self.answer(self.post)

    def do_PUT(self):
        self.answer(self.put)

    def do_DELETE(self):
        self.answer(self.delete)

    def answer(self, action):
        try:
            if PORT_SUFFIX.sub("", self.headers.get("Host", "")).lower() not in self.hosts:
                self.close_connection = True
                raise Refused(403, "foreign_host")
            action()
        except Refused as refusal:
            self.send_json(refusal.status, refusal.body)
        except ImportRefused as refusal:
            self.send_json(422, {"error": refusal.code, "languages": refusal.languages})
        except CorruptVideo:
            traceback.print_exc()
            self.send_json(500, {"error": "data_corrupt"})
        except CorruptScores:
            traceback.print_exc()
            self.send_json(500, {"error": "scores_corrupt"})
        except ConnectionError:
            self.close_connection = True
        except Exception:
            traceback.print_exc()
            self.send_json(500, {"error": "server_error"})

    def get(self):
        if self.path in PAGES:
            name, kind = PAGES[self.path]
            return self.send_body(200, kind, (STATIC / name).read_bytes())
        if self.path == "/api/videos":
            with FILE_LOCK:
                videos = [*unfinished(self.store, self.listener), *(summary(self.store, i) for i in self.store.video_ids())]
            return self.send_json(200, videos)
        if self.path == "/api/game":
            return self.send_json(200, self.store.game())
        if self.path == "/api/listener":
            return self.send_json(200, {"installed": installed(), "room": shutil.disk_usage(self.store.root).free - SPARE_DISK})
        if match := MEDIA_PATH.fullmatch(self.path):
            path = self.store.media_path(match[1])
            if path:
                return self.send_media(path)
        if match := VIDEO_PATH.fullmatch(self.path):
            self.require_outline(match[1])
            now = json.dumps({
                "takes": self.store.take_numbers(match[1]),
                "wave": self.store.wave_path(match[1]).exists(),
                "place": self.store.load_place(match[1]),
                "scores": readable_scores(self.store, match[1]),
            }).encode()
            saved = self.require(self.store.video_json(match[1])).rstrip()
            return self.send_body(200, JSON_KIND, saved[:-1] + b", " + now[1:])
        if match := TAKE_PATH.fullmatch(self.path):
            path = self.store.take_path(match[1], int(match[2]))
            if path.exists():
                return self.send_body(200, "audio/wav", path.read_bytes())
        if match := WAVE_PATH.fullmatch(self.path):
            path = self.store.wave_path(match[1])
            if path.exists():
                return self.send_body(200, "application/octet-stream", path.read_bytes())
        raise Refused(404, "not_found")

    def post(self):
        if urlsplit(self.path).path == "/api/files":
            return self.add_file()
        match = AUDIO_PATH.fullmatch(self.path)
        if self.path != "/api/videos" and not match:
            raise Refused(404, "not_found")
        if self.headers.get_content_type() != "application/json":
            raise Refused(415, "json_required")
        body = self.read_body(LINK_LIMIT)
        if match:
            if self.require_outline(match[1])["source"] == "file":
                raise Refused(404, "not_found")
            return self.send_body(200, "audio/mp4", original_audio(self.store, match[1]))
        try:
            request = json.loads(body)
            link, language = request["link"], request.get("language")
        except (ValueError, KeyError, TypeError, AttributeError):
            raise Refused(400, "bad_request")
        if not isinstance(link, str) or not isinstance(language, (str, type(None))):
            raise Refused(400, "bad_request")
        video_id = import_video(self.store, self.listener, link, language)
        self.send_json(200, {"id": video_id, "ready": self.store.load_video(video_id) is not None})

    def put(self):
        if match := WAVE_PATH.fullmatch(self.path):
            wave = self.read_body(WAVE_LIMIT)
            with audio_lock(match[1]), EDIT_LOCK:
                if len(wave) != math.ceil(self.require_outline(match[1])["duration"] / WAVE_STEP_MS):
                    raise Refused(400, "bad_request")
                self.store.save_wave(match[1], wave)
            return self.send_json(200, {"wave": True})
        if match := LINE_PATH.fullmatch(self.path):
            return self.correct_line(match[1], int(match[2]))
        if match := PLACE_PATH.fullmatch(self.path):
            line = int(match[2])
            with EDIT_LOCK:
                if line >= self.require_outline(match[1])["lines"]:
                    raise Refused(404, "not_found")
                self.store.save_place(match[1], line)
            return self.send_json(200, {"place": line})
        path, _, query = self.path.partition("?")
        match = TAKE_PATH.fullmatch(path)
        if not match:
            raise Refused(404, "not_found")
        scored = SCORE_QUERY.fullmatch(query)
        if query and not scored:
            self.close_connection = True
            raise Refused(400, "bad_request")
        audio = self.read_body(TAKE_LIMIT)
        line = int(match[2])
        if audio[:4] != b"RIFF" or audio[8:12] != b"WAVE":
            raise Refused(400, "wav_required")
        with EDIT_LOCK:
            if line >= self.require_outline(match[1])["lines"]:
                raise Refused(404, "not_found")
            result = {}
            if scored:
                result = self.store.save_scored_take(match[1], line, audio, int(scored[1]), int(scored[2]))
            else:
                self.store.save_take(match[1], line, audio)
        self.send_json(200, {"line": line, **result})

    def add_file(self):
        if self.headers.get_content_type() != "application/octet-stream":
            self.close_connection = True
            raise Refused(415, "file_required")
        if not installed():
            self.close_connection = True
            raise Refused(422, "listen_missing")
        name = parse_qs(urlsplit(self.path).query).get("name", [""])[0]
        title, _, kind = name.rpartition(".")
        if not title or kind.lower() not in MEDIA_KINDS:
            self.close_connection = True
            raise Refused(415, "file_unplayable")
        video_id, path = self.receive_file()
        try:
            with FILE_LOCK:
                if self.store.load_video(video_id) is None and video_id not in self.listener.progress:
                    self.store.add_file(path, kind.lower(), {"id": video_id, "title": title[:200]})
                    self.listener.add(video_id)
        finally:
            Path(path).unlink(missing_ok=True)
        self.send_json(200, {"id": video_id})

    def receive_file(self):
        length = self.headers.get("Content-Length", "")
        if not length.isdecimal() or not 0 < int(length) <= FILE_LIMIT:
            self.close_connection = True
            raise Refused(413, "too_large")
        if shutil.disk_usage(self.store.root).free < int(length) + SPARE_DISK:
            self.close_connection = True
            raise Refused(507, "disk_full")
        left, digest = int(length), hashlib.sha256()
        file, path = self.store.unfinished_file()
        try:
            with file:
                while left:
                    piece = self.rfile.read(min(PIECE, left))
                    if not piece:
                        self.close_connection = True
                        raise Refused(400, "incomplete_upload")
                    digest.update(piece)
                    file.write(piece)
                    left -= len(piece)
        except BaseException:
            os.unlink(path)
            raise
        return base64.urlsafe_b64encode(digest.digest())[:11].decode(), path

    def correct_line(self, video_id, number):
        try:
            text = json.loads(self.read_body(LINK_LIMIT))["text"]
            text.encode()
        except (ValueError, KeyError, TypeError, AttributeError):
            raise Refused(400, "bad_request")
        if not text.strip() or len(text) > TEXT_LIMIT:
            raise Refused(400, "bad_request")
        with EDIT_LOCK:
            video = self.require_video(video_id)
            lines = [line for scene in video["scenes"] for line in scene["lines"]]
            if number >= len(lines):
                raise Refused(404, "not_found")
            line = lines[number]
            words = spread(" ".join(text.split()), line["start"], line["end"])
            line.update(text="".join(w["text"] for w in words).strip(), words=words)
            self.store.save_video(video)
        self.send_json(200, line)

    def send_media(self, path):
        size = path.stat().st_size
        asked = RANGE.fullmatch(self.headers.get("Range", ""))
        first, last = 0, size - 1
        if asked and asked[1]:
            first, last = int(asked[1]), min(last, int(asked[2] or last))
        elif asked and asked[2]:
            first = max(0, size - int(asked[2]))
        if first > last:
            raise Refused(416, "bad_range")
        self.send_response(206 if asked else 200)
        self.send_header("Content-Type", MEDIA_KINDS[path.suffix[1:]])
        self.send_header("Content-Length", str(last - first + 1))
        self.send_header("Accept-Ranges", "bytes")
        if asked:
            self.send_header("Content-Range", f"bytes {first}-{last}/{size}")
        self.end_headers()
        with path.open("rb") as file:
            file.seek(first)
            left = last - first + 1
            while left:
                piece = file.read(min(PIECE, left))
                if not piece:
                    break
                self.wfile.write(piece)
                left -= len(piece)

    def delete_video(self, video_id):
        with FILE_LOCK, EDIT_LOCK:
            if video_id in self.listener.progress:
                raise Refused(409, "still_listening")
            if not self.store.has(video_id):
                raise Refused(404, "not_found")
            self.store.drop_video(video_id)
        self.send_json(200, {"removed": video_id})

    def delete(self):
        if match := VIDEO_PATH.fullmatch(self.path):
            return self.delete_video(match[1])
        if match := TAKE_PATH.fullmatch(self.path):
            line = int(match[2])
            with EDIT_LOCK:
                if line >= self.require_outline(match[1])["lines"]:
                    raise Refused(404, "not_found")
                self.store.drop_take(match[1], line)
            return self.send_json(200, {"removed": line})
        match = AUDIO_PATH.fullmatch(self.path)
        if not match:
            raise Refused(404, "not_found")
        self.require_outline(match[1])
        with audio_lock(match[1]):
            self.store.drop_audio(match[1])
        self.send_json(200, {"audio": False})

    def require_video(self, video_id):
        return self.require(self.store.load_video(video_id))

    def require_outline(self, video_id):
        return self.require(self.store.outline(video_id))

    def require(self, found):
        if found is None:
            raise Refused(404, "not_found")
        return found

    def read_body(self, limit):
        length = self.headers.get("Content-Length", "")
        if not length.isdecimal() or int(length) > limit:
            self.close_connection = True
            raise Refused(413, "too_large")
        body = self.rfile.read(int(length))
        if len(body) != int(length):
            self.close_connection = True
            raise Refused(400, "incomplete_upload")
        return body

    def send_json(self, status, body):
        self.send_body(status, JSON_KIND, json.dumps(body, ensure_ascii=False).encode())

    def send_body(self, status, kind, body):
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Referrer-Policy", "strict-origin-when-cross-origin")
        self.end_headers()
        self.wfile.write(body)


def main():
    parser = argparse.ArgumentParser(description="Solo dubbing practice on videos from YouTube, X and other sites, or your own files.")
    parser.add_argument("--host", default="127.0.0.1", help="address to listen on (default: this computer only)")
    parser.add_argument("--port", type=int, default=8321)
    parser.add_argument("--data", type=Path, default=PROJECT / "data", help="folder for scenes and takes")
    parser.add_argument("--allow-host", action="append", default=[], metavar="NAME", help="extra host name or address to open the app under; repeatable")
    options = parser.parse_args()
    Handler.hosts = Handler.hosts | {PORT_SUFFIX.sub("", name).lower() for name in options.allow_host}
    Handler.store = Store(options.data)
    server = ThreadingHTTPServer((options.host, options.port), Handler)
    Handler.store.drop_unfinished()
    Handler.listener = Listener(Handler.store)
    print(f"http://localhost:{options.port}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        server.server_close()


if __name__ == "__main__":
    main()

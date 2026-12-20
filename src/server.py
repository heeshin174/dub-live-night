import argparse
import json
import math
import re
import threading
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from scenes import build_lines, build_scenes, parse_words
from store import CorruptVideo, Store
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
    "/wave.js": ("wave.js", "text/javascript; charset=utf-8"),
}
VIDEO_PATH = re.compile(rf"/api/videos/({VIDEO_ID.pattern})")
TAKE_PATH = re.compile(rf"/api/videos/({VIDEO_ID.pattern})/takes/(\d{{1,5}})")
AUDIO_PATH = re.compile(rf"/api/videos/({VIDEO_ID.pattern})/audio")
WAVE_PATH = re.compile(rf"/api/videos/({VIDEO_ID.pattern})/wave")
PORT_SUFFIX = re.compile(r":\d+$")
LINK_LIMIT = 4_000
TAKE_LIMIT = 5_000_000
WAVE_LIMIT = 5_000_000
WAVE_STEP_MS = 20
IMPORT_LOCK = threading.Lock()
AUDIO_LOCKS = {}


class Refused(Exception):
    def __init__(self, status, code, **details):
        super().__init__(code)
        self.status = status
        self.body = {"error": code, **details}


def import_video(store, link, language):
    video_id = video_id_from(link)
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
        video = store.load_video(video_id)
    except CorruptVideo:
        return {"id": video_id, "error": "data_corrupt"}
    return {
        "id": video_id,
        "title": video["title"],
        "duration": video["duration"],
        "scenes": len(video["scenes"]),
        "lines": count_lines(video),
        "takes": len(store.take_numbers(video_id)),
    }


def count_lines(video):
    return sum(len(scene["lines"]) for scene in video["scenes"])


class Handler(BaseHTTPRequestHandler):
    store = None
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
            return self.send_json(200, [summary(self.store, i) for i in self.store.video_ids()])
        if match := VIDEO_PATH.fullmatch(self.path):
            video = self.require_video(match[1])
            return self.send_json(200, {
                **video,
                "takes": self.store.take_numbers(match[1]),
                "wave": self.store.wave_path(match[1]).exists(),
            })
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
        match = AUDIO_PATH.fullmatch(self.path)
        if self.path != "/api/videos" and not match:
            raise Refused(404, "not_found")
        if self.headers.get_content_type() != "application/json":
            raise Refused(415, "json_required")
        body = self.read_body(LINK_LIMIT)
        if match:
            self.require_video(match[1])
            return self.send_body(200, "audio/mp4", original_audio(self.store, match[1]))
        try:
            request = json.loads(body)
            link, language = request["link"], request.get("language")
        except (ValueError, KeyError, TypeError, AttributeError):
            raise Refused(400, "bad_request")
        if not isinstance(link, str) or not isinstance(language, (str, type(None))):
            raise Refused(400, "bad_request")
        self.send_json(200, {"id": import_video(self.store, link, language)})

    def put(self):
        if match := WAVE_PATH.fullmatch(self.path):
            wave = self.read_body(WAVE_LIMIT)
            if len(wave) != math.ceil(self.require_video(match[1])["duration"] / WAVE_STEP_MS):
                raise Refused(400, "bad_request")
            with audio_lock(match[1]):
                self.store.save_wave(match[1], wave)
            return self.send_json(200, {"wave": True})
        match = TAKE_PATH.fullmatch(self.path)
        if not match:
            raise Refused(404, "not_found")
        audio = self.read_body(TAKE_LIMIT)
        line = int(match[2])
        if line >= count_lines(self.require_video(match[1])):
            raise Refused(404, "not_found")
        if audio[:4] != b"RIFF" or audio[8:12] != b"WAVE":
            raise Refused(400, "wav_required")
        self.store.save_take(match[1], line, audio)
        self.send_json(200, {"line": line})

    def delete(self):
        match = AUDIO_PATH.fullmatch(self.path)
        if not match:
            raise Refused(404, "not_found")
        self.require_video(match[1])
        with audio_lock(match[1]):
            self.store.drop_audio(match[1])
        self.send_json(200, {"audio": False})

    def require_video(self, video_id):
        video = self.store.load_video(video_id)
        if video is None:
            raise Refused(404, "not_found")
        return video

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
        self.send_body(status, "application/json; charset=utf-8", json.dumps(body, ensure_ascii=False).encode())

    def send_body(self, status, kind, body):
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Referrer-Policy", "strict-origin-when-cross-origin")
        self.end_headers()
        self.wfile.write(body)


def main():
    parser = argparse.ArgumentParser(description="Solo dubbing practice on YouTube videos.")
    parser.add_argument("--host", default="127.0.0.1", help="address to listen on (default: this computer only)")
    parser.add_argument("--port", type=int, default=8321)
    parser.add_argument("--data", type=Path, default=PROJECT / "data", help="folder for scenes and takes")
    parser.add_argument("--allow-host", action="append", default=[], metavar="NAME", help="extra host name or address to open the app under; repeatable")
    options = parser.parse_args()
    Handler.hosts = Handler.hosts | {PORT_SUFFIX.sub("", name).lower() for name in options.allow_host}
    Handler.store = Store(options.data)
    server = ThreadingHTTPServer((options.host, options.port), Handler)
    print(f"http://localhost:{options.port}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        server.server_close()


if __name__ == "__main__":
    main()

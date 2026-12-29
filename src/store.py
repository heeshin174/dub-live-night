import json
import os
import shutil
import tempfile

WAVE_STEP_MS = 20
UNFINISHED = ".upload"


class CorruptVideo(Exception):
    pass


class Store:
    def __init__(self, root):
        self.root = root
        self.outlines = {}
        root.mkdir(parents=True, exist_ok=True)

    def drop_unfinished(self):
        for file in self.root.glob(f"*{UNFINISHED}"):
            if file.is_dir():
                shutil.rmtree(file)
            else:
                file.unlink()

    def unfinished_file(self):
        handle, name = tempfile.mkstemp(dir=self.root, suffix=UNFINISHED)
        return os.fdopen(handle, "wb"), name

    def media_path(self, video_id):
        return next((self.root / video_id).glob("media.*"), None)

    def add_file(self, name, kind, pending):
        folder = self.root / pending["id"]
        folder.mkdir(exist_ok=True)
        self.save_pending(pending)
        for earlier in folder.glob("media.*"):
            earlier.unlink()
        os.replace(name, folder / f"media.{kind}")

    def pending_ids(self):
        return sorted(f.parent.name for f in self.root.glob("*/pending.json") if not (f.parent / "video.json").exists())

    def load_pending(self, video_id):
        try:
            return json.loads((self.root / video_id / "pending.json").read_text(encoding="utf-8"))
        except ValueError:
            return {"id": video_id, "title": video_id, "error": "data_corrupt"}

    def save_pending(self, pending):
        write_atomically(self.root / pending["id"] / "pending.json", json.dumps(pending, ensure_ascii=False).encode())

    def has(self, video_id):
        return (self.root / video_id).is_dir()

    def drop_video(self, video_id):
        leaving = tempfile.mkdtemp(dir=self.root, suffix=UNFINISHED)
        os.replace(self.root / video_id, os.path.join(leaving, video_id))
        shutil.rmtree(leaving)

    def drop_pending(self, video_id):
        (self.root / video_id / "pending.json").unlink(missing_ok=True)

    def video_ids(self):
        files = sorted(self.root.glob("*/video.json"), key=lambda f: f.stat().st_mtime, reverse=True)
        return [f.parent.name for f in files]

    def load_video(self, video_id):
        saved = self.video_json(video_id)
        try:
            return None if saved is None else json.loads(saved.decode())
        except ValueError as error:
            raise CorruptVideo(video_id) from error

    def video_json(self, video_id):
        try:
            return (self.root / video_id / "video.json").read_bytes()
        except FileNotFoundError:
            return None
        except OSError as error:
            raise CorruptVideo(video_id) from error

    def outline(self, video_id):
        try:
            stat = (self.root / video_id / "video.json").stat()
        except FileNotFoundError:
            return None
        except OSError as error:
            raise CorruptVideo(video_id) from error
        version = (stat.st_ino, stat.st_ctime_ns, stat.st_size)
        known = self.outlines.get(video_id)
        if known and known[0] == version:
            return known[1]
        video = self.load_video(video_id)
        if video is None:
            return None
        outline = {
            "title": video["title"],
            "source": video.get("source", "youtube"),
            "duration": video["duration"],
            "scenes": len(video["scenes"]),
            "lines": sum(len(scene["lines"]) for scene in video["scenes"]),
        }
        self.outlines[video_id] = (version, outline)
        return outline

    def save_video(self, video):
        folder = self.root / video["id"]
        (folder / "takes").mkdir(parents=True, exist_ok=True)
        write_atomically(folder / "video.json", json.dumps(video, ensure_ascii=False).encode())

    def wave_path(self, video_id):
        return self.root / video_id / "wave.bin"

    def save_wave(self, video_id, wave):
        write_atomically(self.wave_path(video_id), wave)
        self.drop_audio(video_id)

    def drop_audio(self, video_id):
        self.audio_path(video_id).unlink(missing_ok=True)

    def audio_path(self, video_id):
        return self.root / video_id / "audio.m4a"

    def save_audio(self, video_id, audio):
        write_atomically(self.audio_path(video_id), audio)

    def load_place(self, video_id):
        try:
            return int((self.root / video_id / "place.txt").read_text())
        except (OSError, ValueError):
            return None

    def save_place(self, video_id, line):
        write_atomically(self.root / video_id / "place.txt", str(line).encode())

    def take_numbers(self, video_id):
        return sorted(int(f.stem) for f in (self.root / video_id / "takes").glob("*.wav"))

    def take_path(self, video_id, line):
        return self.root / video_id / "takes" / f"{line}.wav"

    def save_take(self, video_id, line, audio):
        write_atomically(self.take_path(video_id, line), audio)

    def drop_take(self, video_id, line):
        self.take_path(video_id, line).unlink(missing_ok=True)


def write_atomically(path, content):
    handle, temporary = tempfile.mkstemp(dir=path.parent, suffix=".tmp")
    try:
        with os.fdopen(handle, "wb") as file:
            file.write(content)
        os.replace(temporary, path)
    except BaseException:
        os.unlink(temporary)
        raise

import json
import os
import shutil
import tempfile
from datetime import date, timedelta
from pathlib import Path

WAVE_STEP_MS = 20
UNFINISHED = ".upload"
COMBO_POINTS = 5
COMBO_LIMIT = 10


class CorruptVideo(Exception):
    pass


class CorruptScores(Exception):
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

    def scores_path(self, video_id):
        return self.root / video_id / "scores.json"

    def load_scores(self, video_id):
        return read_points(self.scores_path(video_id), lambda score: isinstance(score, int))

    def save_scored_take(self, video_id, line, audio, score, combo):
        scores = self.load_scores(video_id)
        earlier = scores.get(str(line), 0)
        first = score > 0 and not earlier
        gain = max(0, score - earlier)
        if first:
            gain += COMBO_POINTS * min(max(combo - 1, 0), COMBO_LIMIT)
        scores[str(line)] = max(score, earlier)
        days = self.load_days()
        today = days.setdefault(date.today().isoformat(), {"lines": 0, "points": 0})
        today["points"] += gain
        today["lines"] += first
        write_together({
            self.take_path(video_id, line): audio,
            self.scores_path(video_id): json.dumps(scores).encode(),
            self.days_path(): json.dumps(days).encode(),
        })
        return {"best": scores[str(line)], "gain": gain, "game": self.game()}

    def days_path(self):
        return self.root / "days.json"

    def load_days(self):
        return read_points(self.days_path(), lambda day: isinstance(day, dict) and all(isinstance(day.get(part), int) for part in ("lines", "points")))

    def game(self):
        days = self.load_days()
        today = date.today()
        last = today if today.isoformat() in days else today - timedelta(days=1)
        streak = 0
        while (last - timedelta(days=streak)).isoformat() in days:
            streak += 1
        return {
            "points": sum(day["points"] for day in days.values()),
            "today": days.get(today.isoformat(), {"lines": 0})["lines"],
            "streak": streak,
        }


def read_points(path, valid):
    try:
        content = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as error:
        raise CorruptScores(path) from error
    if not isinstance(content, dict) or not all(map(valid, content.values())):
        raise CorruptScores(path)
    return content


def write_atomically(path, content):
    write_together({path: content})


def write_together(contents):
    ready = {}
    try:
        for path, content in contents.items():
            handle, temporary = tempfile.mkstemp(dir=path.parent, suffix=".tmp")
            ready[temporary] = path
            with os.fdopen(handle, "wb") as file:
                file.write(content)
        for temporary, path in ready.items():
            os.replace(temporary, path)
    except BaseException:
        for temporary in ready:
            Path(temporary).unlink(missing_ok=True)
        raise

import json
import os
import tempfile


class CorruptVideo(Exception):
    pass


class Store:
    def __init__(self, root):
        self.root = root
        root.mkdir(parents=True, exist_ok=True)

    def video_ids(self):
        files = sorted(self.root.glob("*/video.json"), key=lambda f: f.stat().st_mtime, reverse=True)
        return [f.parent.name for f in files]

    def load_video(self, video_id):
        path = self.root / video_id / "video.json"
        if not path.exists():
            return None
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as error:
            raise CorruptVideo(video_id) from error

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

    def take_numbers(self, video_id):
        return sorted(int(f.stem) for f in (self.root / video_id / "takes").glob("*.wav"))

    def take_path(self, video_id, line):
        return self.root / video_id / "takes" / f"{line}.wav"

    def save_take(self, video_id, line, audio):
        write_atomically(self.take_path(video_id, line), audio)


def write_atomically(path, content):
    handle, temporary = tempfile.mkstemp(dir=path.parent, suffix=".tmp")
    try:
        with os.fdopen(handle, "wb") as file:
            file.write(content)
        os.replace(temporary, path)
    except BaseException:
        os.unlink(temporary)
        raise

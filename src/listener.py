import json
import os
import queue
import subprocess
import threading
import traceback
from pathlib import Path

from youtube import LOW_PRIORITY

PROJECT = Path(__file__).resolve().parent.parent
PYTHON = PROJECT / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")


class Listener:
    def __init__(self, store):
        self.store = store
        self.waiting = queue.Queue()
        self.progress = {}
        for video_id in store.pending_ids():
            if "error" not in store.load_pending(video_id):
                self.add(video_id)
        threading.Thread(target=self.work, daemon=True).start()

    def add(self, video_id):
        if video_id not in self.progress:
            self.progress[video_id] = None
            self.waiting.put(video_id)

    def work(self):
        while True:
            video_id = self.waiting.get()
            try:
                error = self.listen(video_id)
                if error:
                    self.store.save_pending({**self.store.load_pending(video_id), "error": error})
            except Exception:
                traceback.print_exc()
            finally:
                del self.progress[video_id]

    def listen(self, video_id):
        command = [*LOW_PRIORITY, str(PYTHON), str(PROJECT / "src" / "listen.py"), str(self.store.root.resolve()), video_id]
        error = None
        try:
            with subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, start_new_session=True) as process:
                for line in process.stdout:
                    message = json.loads(line)
                    self.progress[video_id] = message.get("progress")
                    error = message.get("error", error)
        except (OSError, ValueError) as problem:
            print(f"listening failed: {problem}", flush=True)
            return "listen_failed"
        return error or (None if process.returncode == 0 else "listen_failed")


def installed():
    return PYTHON.exists()

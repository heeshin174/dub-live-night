import json
import socket
import sys
import tempfile
import threading
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from server import Handler
from store import Store

VIDEO = "aaaaaaaaaaa"
OLD = b"RIFF\0\0\0\0WAVE" + b"a" * 100
NEW = b"RIFF\0\0\0\0WAVE" + b"b" * 100


class ScoresTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.store = Store(Path(folder.name))
        self.store.save_video({"id": VIDEO, "title": "t", "duration": 1000, "scenes": [{"title": "", "lines": [{"start": 0, "end": 1000}]}]})
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), type("Quiet", (Handler,), {"store": self.store, "log_message": lambda *_: None}))
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def ask(self, method, path, body=b""):
        with socket.create_connection(self.server.server_address, timeout=5) as client:
            client.sendall(f"{method} {path} HTTP/1.1\r\nHost: localhost\r\nContent-Length: {len(body)}\r\n\r\n".encode() + body)
            client.shutdown(socket.SHUT_WR)
            reply = b"".join(iter(lambda: client.recv(65536), b""))
        return json.loads(reply.split(b"\r\n\r\n", 1)[1])

    def record(self, audio, score):
        return self.ask("PUT", f"/api/videos/{VIDEO}/takes/0?score={score}&combo=1", audio)

    def test_damaged_scores_are_kept_and_so_is_the_old_take(self):
        self.record(OLD, 50)
        for path in (self.store.scores_path(VIDEO), self.store.days_path()):
            good = path.read_bytes()
            for damaged in (good[:-3], b"[]", b"\xff"):
                path.write_bytes(damaged)
                self.assertEqual(self.record(NEW, 80), {"error": "scores_corrupt"})
                self.assertEqual(path.read_bytes(), damaged)
                self.assertEqual(self.store.take_path(VIDEO, 0).read_bytes(), OLD)
            path.write_bytes(good)
        self.assertEqual(self.record(NEW, 80)["game"]["points"], 80)

    def test_a_line_recorded_again_after_deleting_it_is_not_paid_twice(self):
        self.record(OLD, 80)
        self.ask("DELETE", f"/api/videos/{VIDEO}/takes/0")
        again = self.record(NEW, 80)
        self.assertEqual((again["gain"], again["game"]["points"], again["game"]["today"]), (0, 80, 1))


if __name__ == "__main__":
    unittest.main()

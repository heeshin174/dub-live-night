import json
import os
import socket
import sys
import tempfile
import threading
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from server import Handler
from store import Store

VIDEO = "aaaaaaaaaaa"
TAKE = b"RIFF\0\0\0\0WAVE" + b"a" * 1000


class ServerTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.store = Store(Path(folder.name))
        self.store.save_video({"id": VIDEO, "title": "t", "duration": 1000, "scenes": [{"title": "", "lines": [{"start": 0, "end": 1000}]}]})
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), type("Quiet", (Handler,), {"store": self.store, "log_message": lambda *_: None}))
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def send(self, head, body=b""):
        with socket.create_connection(self.server.server_address, timeout=5) as client:
            client.sendall(head.encode() + b"\r\n\r\n" + body)
            client.shutdown(socket.SHUT_WR)
            return b"".join(iter(lambda: client.recv(65536), b""))

    def put(self, body, declared):
        return self.send(f"PUT /api/videos/{VIDEO}/takes/0 HTTP/1.1\r\nHost: localhost\r\nContent-Length: {declared}", body)

    def test_cut_off_upload_keeps_the_old_take(self):
        self.assertIn(b" 200 ", self.put(TAKE, len(TAKE)))
        self.assertNotIn(b" 200 ", self.put(TAKE[:500], len(TAKE)))
        self.assertEqual(self.store.take_path(VIDEO, 0).read_bytes(), TAKE)

    def test_delete_take_removes_only_that_take(self):
        self.store.save_video({"id": VIDEO, "title": "t", "duration": 2000, "scenes": [{"title": "", "lines": [{"start": 0, "end": 1000}, {"start": 1000, "end": 2000}]}]})
        for line in (0, 1):
            self.store.save_take(VIDEO, line, TAKE)
        for _ in range(2):
            self.assertIn(b" 200 ", self.send(f"DELETE /api/videos/{VIDEO}/takes/0 HTTP/1.1\r\nHost: localhost"))
            self.assertEqual(self.store.take_numbers(VIDEO), [1])
        for path in (f"{VIDEO}/takes/2", "bbbbbbbbbbb/takes/0", f"{VIDEO}/takes/-1", f"{VIDEO}/takes/..%2f1"):
            self.assertIn(b" 404 ", self.send(f"DELETE /api/videos/{path} HTTP/1.1\r\nHost: localhost"))
        self.assertIn(b" 403 ", self.send(f"DELETE /api/videos/{VIDEO}/takes/1 HTTP/1.1\r\nHost: evil.example"))
        self.assertEqual(self.store.take_numbers(VIDEO), [1])

    def test_delete_waits_for_a_take_being_saved(self):
        self.server.RequestHandlerClass.listener = SimpleNamespace(progress={})
        save = self.store.save_take
        replies = []
        delete = threading.Thread(target=lambda: replies.append(self.send(f"DELETE /api/videos/{VIDEO} HTTP/1.1\r\nHost: localhost")))

        def save_during_delete(*take):
            delete.start()
            delete.join(0.5)
            save(*take)

        with patch.object(self.store, "save_take", save_during_delete):
            self.assertIn(b" 200 ", self.put(TAKE, len(TAKE)))
        delete.join()
        self.assertIn(b" 200 ", replies[0])
        self.assertFalse(self.store.has(VIDEO))

    def test_asking_again_for_the_audio_does_not_download_it_again(self):
        tools = Path(self.enterContext(tempfile.TemporaryDirectory()))
        log = tools / "log"
        tool = tools / "yt-dlp"
        tool.write_text(f'#!/bin/sh\necho run >> "{log}"\nwhile [ "$1" != -o ]; do shift; done\nprintf sound > "$2"\n')
        tool.chmod(0o755)
        self.enterContext(patch.dict(os.environ, {"PATH": f"{tools}:{os.environ['PATH']}"}))
        ask = f"POST /api/videos/{VIDEO}/audio HTTP/1.1\r\nHost: localhost\r\nContent-Type: application/json\r\nContent-Length: 2"
        for _ in range(2):
            self.assertTrue(self.send(ask, b"{}").endswith(b"sound"))
        self.assertEqual(log.read_text(), "run\n")
        self.send(f"DELETE /api/videos/{VIDEO}/audio HTTP/1.1\r\nHost: localhost")
        self.send(ask, b"{}")
        self.assertEqual(log.read_text(), "run\nrun\n")

    def test_text_that_cannot_be_saved_is_refused(self):
        body = b'{"text": "a\\ud800"}'
        reply = self.send(f"PUT /api/videos/{VIDEO}/lines/0 HTTP/1.1\r\nHost: localhost\r\nContent-Length: {len(body)}", body)
        self.assertIn(b" 400 ", reply)

    def test_file_that_becomes_unreadable_is_reported_as_damaged(self):
        self.server.RequestHandlerClass.listener = SimpleNamespace(progress={})
        ask = lambda path: self.send(f"GET /api/videos{path} HTTP/1.1\r\nHost: localhost")
        self.assertNotIn(b"data_corrupt", ask(""))
        (self.store.root / VIDEO / "video.json").chmod(0)
        self.assertIn(b"data_corrupt", ask(""))
        self.assertIn(b"data_corrupt", ask(f"/{VIDEO}"))

    def test_foreign_host_is_refused(self):
        self.assertIn(b" 403 ", self.send("GET /api/videos HTTP/1.1\r\nHost: evil.example"))
        reply = self.send("GET /api/videos HTTP/1.1\r\nHost: localhost:8321")
        self.assertEqual(json.loads(reply.split(b"\r\n\r\n", 1)[1])[0]["id"], VIDEO)


if __name__ == "__main__":
    unittest.main()

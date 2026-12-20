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
TAKE = b"RIFF\0\0\0\0WAVE" + b"a" * 1000


class ServerTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.store = Store(Path(folder.name))
        self.store.save_video({"id": VIDEO, "title": "t", "duration": 1000, "scenes": [{"title": "", "lines": [{}]}]})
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

    def test_wave_must_match_the_video_length(self):
        def put_wave(size):
            return self.send(f"PUT /api/videos/{VIDEO}/wave HTTP/1.1\r\nHost: localhost\r\nContent-Length: {size}", b"w" * size)

        self.assertIn(b" 200 ", put_wave(50))
        self.assertIn(b" 400 ", put_wave(49))
        self.assertTrue(self.send(f"GET /api/videos/{VIDEO}/wave HTTP/1.1\r\nHost: localhost").endswith(b"\r\n\r\n" + b"w" * 50))

    def test_foreign_host_is_refused(self):
        self.assertIn(b" 403 ", self.send("GET /api/videos HTTP/1.1\r\nHost: evil.example"))
        reply = self.send("GET /api/videos HTTP/1.1\r\nHost: localhost:8321")
        self.assertEqual(json.loads(reply.split(b"\r\n\r\n", 1)[1])[0]["id"], VIDEO)


if __name__ == "__main__":
    unittest.main()

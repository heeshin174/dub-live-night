import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

import server
from links import address_of, download
from youtube import ImportRefused


def refusal(link):
    try:
        address_of(link)
    except ImportRefused as refused:
        return refused.code
    return None


class LinkTest(unittest.TestCase):
    def test_link_without_scheme_keeps_an_address_in_its_query(self):
        self.assertEqual(address_of("x.com/a/status/1?ref=https://t.co/x"), "https://x.com/a/status/1?ref=https://t.co/x")

    def test_local_names_get_the_local_message(self):
        for link in ("http://localhost.localdomain:8321/x.mp4", "localhost:8321", "https://[::1]/x"):
            self.assertEqual(refusal(link), "private_link", link)

    def test_direction_marks_around_a_link_are_dropped_but_not_inside_its_host(self):
        self.assertEqual(address_of("\u200e \u200fhttps://x.com/a/status/1\u200f"), "https://x.com/a/status/1")
        self.assertIsNotNone(refusal("https://ex\u202e.com/v"))

    def test_lone_surrogate_is_refused(self):
        self.assertEqual(refusal("https://a.com/\ud800"), "bad_link")

    def test_download_does_not_hand_yt_dlp_the_page_address(self):
        tools = Path(self.enterContext(tempfile.TemporaryDirectory()))
        seen = tools / "seen.json"
        tool = tools / "yt-dlp"
        tool.write_text(f'#!/bin/sh\nwhile [ "$1" != --load-info-json ]; do shift; done\ncp "$2" "{seen}"\nwhile [ "$1" != -o ]; do shift; done\nprintf video > "$2"\n')
        tool.chmod(0o755)
        self.enterContext(patch.dict(os.environ, {"PATH": f"{tools}:{os.environ['PATH']}"}))
        info = {"format_id": "1", "url": "https://video.example.com/v.mp4", "ext": "mp4", "webpage_url": "https://example.com/post"}
        download(info, str(tools / "out.mp4"), 1000)
        self.assertNotIn("webpage_url", json.loads(seen.read_text()))

    def test_failed_start_of_a_download_reserves_nothing(self):
        class Full:
            root = Path(tempfile.gettempdir())

            def load_video(self, video_id):
                return None

            def unfinished_file(self):
                raise OSError("no space")

        listener = type("Listener", (), {"progress": {}})()
        self.enterContext(patch.object(server, "installed", lambda: True))
        info = {"id": "v", "title": "t", "webpage_url": "https://example.com/post", "extractor_key": "Example", "filesize": 500}
        with self.assertRaises(OSError):
            server.import_link(Full(), listener, info)
        self.assertEqual(server.DOWNLOADING, {})

    def test_running_download_leaves_less_room_for_the_next(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        running = root / "running.upload"
        running.write_bytes(b"x" * 100)
        limits = []

        def record(info, path, limit):
            limits.append(limit)
            Path(path).write_bytes(b"x")
            return "mp4"

        class Store:
            def __init__(self):
                self.root = root

            def load_video(self, video_id):
                return None

            def unfinished_file(self):
                handle, name = tempfile.mkstemp(dir=root, suffix=".upload")
                return os.fdopen(handle, "wb"), name

            def add_file(self, path, *args):
                os.replace(path, root / "media.mp4")
                moved.append(server.still_coming())

        moved = []
        listener = type("Listener", (), {"progress": {}, "add": lambda self, video_id: None})()
        free = shutil.disk_usage(root)._replace(free=server.SPARE_DISK + 1000)
        self.enterContext(patch.dict(server.DOWNLOADING, {"other": (600, str(running))}))
        self.enterContext(patch.object(server, "download", record))
        self.enterContext(patch.object(server, "installed", lambda: True))
        self.enterContext(patch.object(server.shutil, "disk_usage", lambda path: free))
        info = {"id": "v", "title": "t", "webpage_url": "https://example.com/post", "extractor_key": "Example", "filesize": 300}
        server.import_link(Store(), listener, info)
        self.assertEqual(limits, [500])
        self.assertEqual(moved, [500])
        self.assertEqual(list(server.DOWNLOADING), ["other"])


if __name__ == "__main__":
    unittest.main()

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from scenes import build_lines, build_scenes, parse_words


def caption(start, duration, text):
    return {"tStartMs": start, "dDurationMs": duration, "segs": [{"utf8": text}]}


class ScenesTest(unittest.TestCase):
    def test_captions_starting_together_stay_playable(self):
        for second in (1000, 1200):
            track = {"events": [caption(1000, 3000, "- Are you coming?"), caption(second, 3000, "- Yes, right now.")]}
            lines = build_lines(parse_words(track))
            self.assertEqual(" ".join(line["text"] for line in lines), "- Are you coming? - Yes, right now.")
            self.assertTrue(all(line["end"] - line["start"] >= 500 for line in lines), lines)

    def test_line_after_the_last_chapter_is_kept(self):
        lines = build_lines(parse_words({"events": [caption(1000, 2000, "First."), caption(60200, 2000, "Last.")]}))
        scenes = build_scenes(lines, [{"title": "Only", "start_time": 0, "end_time": 60}])
        self.assertEqual([line["text"] for scene in scenes for line in scene["lines"]], ["First.", "Last."])


if __name__ == "__main__":
    unittest.main()

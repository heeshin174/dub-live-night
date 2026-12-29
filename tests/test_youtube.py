import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from youtube import ImportRefused, pick_track


def voice(language, preference):
    return {"language": language, "language_preference": preference, "vcodec": "none", "acodec": "mp4a.40.2"}


def asked(info):
    try:
        pick_track(info, None)
    except ImportRefused as refused:
        return refused.code, refused.languages
    return None


class CaptionLanguageTest(unittest.TestCase):
    dubbed = {
        "language": "en-US",
        "formats": [voice("ar", -1), voice("en-US", 10), voice("ko", -1)],
        "automatic_captions": {"ar-orig": ["ar"], "en-orig": ["en"], "ko-orig": ["ko"], "en": ["ar to en"]},
    }

    def test_dubbed_video_gets_the_captions_of_the_original_voice(self):
        self.assertEqual(pick_track(self.dubbed, None), ["en"])
        self.assertEqual(pick_track({**self.dubbed, "language": "ar"}, None), ["en"])

    def test_captions_in_another_language_are_never_taken_without_asking(self):
        unmarked = {**self.dubbed, "formats": [voice("ar", -1), voice("en-US", -1)]}
        self.assertEqual(asked(unmarked), ("choose_language", ["ar", "en", "ko"]))
        self.assertEqual(pick_track(unmarked, "en"), ["en"])
        self.assertEqual(asked({"language": "en", "subtitles": {"ar": ["ar"]}}), ("choose_language", ["ar"]))

    def test_language_guessed_from_captions_is_not_taken_for_the_voice(self):
        picture_and_sound = {**voice("ar", -1), "vcodec": "avc1.42001E"}
        for formats in ([], [picture_and_sound], [voice("ar", -1)]):
            self.assertEqual(asked({**self.dubbed, "language": "ar", "formats": formats}), ("choose_language", ["ar", "en", "ko"]))
        self.assertEqual(asked({"language": "en", "formats": [picture_and_sound], "automatic_captions": {"en-orig": ["en"]}}), ("choose_language", ["en"]))
        self.assertEqual(pick_track({"language": "en", "formats": [voice("en", -1)], "automatic_captions": {"en-orig": ["en"]}}, None), ["en"])


if __name__ == "__main__":
    unittest.main()

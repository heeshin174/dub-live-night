import json
import os
import sys
import threading
from pathlib import Path

import av
import numpy
from faster_whisper import WhisperModel, decode_audio

from scenes import SENTENCE_END, WORD_MAX_MS, build_lines, build_scenes
from store import WAVE_STEP_MS, Store

RATE = 16000
ACCURATE_UP_TO_MS = 10 * 60_000
STRETCHED_MS = 1500


def tell(**message):
    print(json.dumps(message), flush=True)


def measure(path):
    with av.open(str(path)) as container:
        if not container.streams.audio:
            return None, 0
        sound = container.streams.audio[0]
        begins = (container.start_time or 0) / av.time_base
        late = float((sound.start_time or 0) * sound.time_base) - begins
        return round(container.duration / av.time_base * 1000), max(0, late)


def wave_of(audio, duration):
    size = RATE * WAVE_STEP_MS // 1000
    slots = -(-duration // WAVE_STEP_MS)
    padded = numpy.zeros(slots * size, dtype=numpy.float32)
    padded[: len(audio)] = audio[: len(padded)]
    peaks = numpy.abs(padded.reshape(slots, size)).max(axis=1)
    return numpy.minimum(255, numpy.round(peaks * 255)).astype(numpy.uint8).tobytes()


def to_word(word):
    start, end = round(word.start * 1000), round(word.end * 1000)
    if end - start > STRETCHED_MS:
        if SENTENCE_END.search(word.word):
            end = start + WORD_MAX_MS
        else:
            start = end - WORD_MAX_MS
    return {"text": word.word, "start": start, "end": max(start, end)}


def leave_with_server():
    sys.stdin.read()
    os._exit(1)


def main():
    threading.Thread(target=leave_with_server, daemon=True).start()
    store, video_id = Store(Path(sys.argv[1])), sys.argv[2]
    path = store.media_path(video_id)
    duration, late = measure(path)
    if not duration:
        return tell(error="no_speech")
    sound = decode_audio(str(path), sampling_rate=RATE)
    audio = numpy.concatenate([numpy.zeros(round(late * RATE), dtype=numpy.float32), sound])
    model = WhisperModel("small" if duration <= ACCURATE_UP_TO_MS else "base", device="cpu", compute_type="int8")
    tell(progress=0)
    segments, _ = model.transcribe(audio, beam_size=1, word_timestamps=True, vad_filter=True)
    words = []
    for segment in segments:
        words += [to_word(word) for word in segment.words if word.word.strip()]
        tell(progress=min(1, segment.end * 1000 / duration))
    if not words:
        return tell(error="no_speech")
    store.save_wave(video_id, wave_of(audio, duration))
    title = store.load_pending(video_id)["title"]
    store.save_video({
        "id": video_id, "source": "file", "title": title, "duration": duration,
        "scenes": build_scenes(build_lines(words), []),
    })
    store.drop_pending(video_id)


if __name__ == "__main__":
    main()

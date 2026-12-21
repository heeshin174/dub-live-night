import json
import os
import sys
import threading
from pathlib import Path

import av
import numpy
from faster_whisper import WhisperModel

from scenes import SENTENCE_END, WORD_MAX_MS, build_lines, build_scenes
from store import WAVE_STEP_MS, Store

RATE = 16000
ACCURATE_UP_TO_MS = 10 * 60_000
STRETCHED_MS = 1500
DRIFT = RATE // 20
PIECE_S = 300
CUT_REACH_S = 60
PAUSE_SLOTS = 25
BROWSER_VIDEO = {"h264", "vp8", "vp9", "av1", "libdav1d", "libvpx", "libvpx-vp9"}
BROWSER_SOUND = {"aac", "mp3", "mp3float", "opus", "libopus", "vorbis", "libvorbis", "flac"}


class UnplayableSound(Exception):
    pass


class UnplayableVideo(Exception):
    pass


def tell(**message):
    print(json.dumps(message), flush=True)


def read_sound(path, check_video):
    with av.open(str(path)) as container:
        video = container.streams.video
        if check_video and video and video[0].codec_context.name not in BROWSER_VIDEO:
            raise UnplayableVideo(video[0].codec_context.name)
        if not container.streams.audio:
            return None, 0
        stream = container.streams.audio[0]
        codec = stream.codec_context.name
        if codec not in BROWSER_SOUND and not codec.startswith("pcm_"):
            raise UnplayableSound(codec)
        begins = min(0, container.start_time or 0) / av.time_base
        pieces, end = [], 0
        resampler, kind = None, None
        for packet in container.demux(stream):
            try:
                frames = packet.decode()
            except av.error.InvalidDataError:
                continue
            for frame in frames:
                if kind != (frame.format.name, frame.layout.name, frame.sample_rate):
                    kind = (frame.format.name, frame.layout.name, frame.sample_rate)
                    resampler = av.AudioResampler(format="s16", layout="mono", rate=RATE)
                at = end if frame.time is None else round((frame.time - begins) * RATE)
                if abs(at - end) < DRIFT:
                    at = end
                for part in resampler.resample(frame):
                    samples = part.to_ndarray()[0]
                    pieces.append((max(0, at), samples))
                    at += len(samples)
                end = at
        length = max(end, round((container.duration or 0) / av.time_base * RATE))
    sound = numpy.zeros(length, dtype=numpy.int16)
    for at, samples in pieces:
        room = sound[at : at + len(samples)]
        room[:] = samples[: len(room)]
    return sound, round(length / RATE * 1000)


def wave_of(sound):
    size = RATE * WAVE_STEP_MS // 1000
    padded = numpy.pad(sound, (0, -len(sound) % size)).reshape(-1, size)
    peaks = numpy.maximum(padded.max(axis=1).astype(int), -padded.min(axis=1).astype(int))
    return numpy.minimum(255, peaks * 255 // 32767).astype(numpy.uint8).tobytes()


def quiet_cuts(wave, length):
    size = RATE * WAVE_STEP_MS // 1000
    loudness = numpy.frombuffer(wave, dtype=numpy.uint8).astype(int)
    cuts = [0]
    while length - cuts[-1] > PIECE_S * RATE:
        last = (cuts[-1] + PIECE_S * RATE) // size
        first = last - CUT_REACH_S * RATE // size
        pause = numpy.convolve(loudness[first:last], numpy.ones(PAUSE_SLOTS), "valid")
        cuts.append((first + int(pause.argmin()) + PAUSE_SLOTS // 2) * size)
    return [*cuts, length]


def to_word(word, offset):
    start, end = round((offset + word.start) * 1000), round((offset + word.end) * 1000)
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
    pending = store.load_pending(video_id)
    try:
        sound, duration = read_sound(path, "link" in pending)
    except UnplayableSound:
        return tell(error="sound_unplayable")
    except UnplayableVideo:
        return tell(error="file_unplayable")
    if not duration:
        return tell(error="no_speech")
    wave = wave_of(sound)
    cuts = quiet_cuts(wave, len(sound))
    model = WhisperModel("small" if duration <= ACCURATE_UP_TO_MS else "base", device="cpu", compute_type="int8")
    tell(progress=0)
    words, language = [], None
    for first, last in zip(cuts, cuts[1:]):
        piece = sound[first:last].astype(numpy.float32) / 32768
        segments, info = model.transcribe(piece, language=language, beam_size=1, word_timestamps=True, vad_filter=True)
        for segment in segments:
            words += [to_word(word, first / RATE) for word in segment.words if word.word.strip()]
            tell(progress=min(1, (first / RATE + segment.end) * 1000 / duration))
        language = language or (info.language if words else None)
        tell(progress=last / len(sound))
    if not words:
        return tell(error="no_speech")
    store.save_wave(video_id, wave)
    store.save_video({
        "id": video_id, "source": "file", "title": pending["title"], "duration": duration,
        "scenes": build_scenes(build_lines(words), []),
    })
    store.drop_pending(video_id)


if __name__ == "__main__":
    main()

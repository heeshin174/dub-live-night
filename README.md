# dub-live-night

Self-hosted, single-player dubbing practice for language learning. Paste a YouTube link, dub it line by line in short scenes, then watch the whole video with your own voice. The look and the core loop follow the Steam game Dub Night Live.

## Run

Needs Python 3.10+ and [yt-dlp](https://github.com/yt-dlp/yt-dlp) on the `PATH`. There is nothing to build or install.

```sh
python3 src/server.py
```

Open http://localhost:8321. `--port`, `--host` and `--data` change the defaults; scenes, waves and takes are stored in `data/`.

## Flow

1. Paste a link. Captions become lines of at most 8 seconds and scenes of at most 2 minutes, cut at chapters and pauses.
2. For each line: hear the original, record while the muted picture plays, listen back, retake.
3. Watch the scene, go on to the next one, and finally replay the whole video. Lines without a take keep the original voice.

## Decisions

- **YouTube's player, only the sound is downloaded.** The picture and sound you hear come from YouTube's player. The app downloads the audio once per video, makes the wave of the original in the browser while nothing is playing or recording, 10 seconds of sound at a time to save memory, saves it (`wave.bin`, one loudness byte per 20 ms) and then deletes the audio. Until the wave is saved the audio stays in `data/`, so a reload does not download it again. No ffmpeg needed. The cost: the whole soundtrack, music included, is silent during your lines, and videos that block embedding cannot be used.
- **Captions are the script.** Human captions in the spoken language win over automatic ones. When YouTube does not say which language is spoken, the app asks. Videos without captions are refused.
- **A video is split once.** Takes belong to line numbers, so pasting the same link again opens the existing dub.
- **No login.** The server listens on this computer only. To use it from another device, put it behind HTTPS with access control and start it with `--allow-host <name>`: browsers allow the microphone only on localhost or HTTPS, and requests for unknown host names are refused.

## Pitfalls

- YouTube's small m4a audio (HE-AAC) decodes 97 ms late compared with its opus audio, and the file does not say so (2 videos, 2026-12-20). `wave.js` corrects it with `DECODER_DELAY_S`, so `youtube.py` accepts only that format.
- In fresh browser profiles, most embedded videos stopped after about 40 seconds and would not start later than that (4 of 5 videos, 2026-12-20). It went away in one browser after opening youtube.com there; the same step did not help an automated Chrome. Cause unknown.
- If captions stop loading, update yt-dlp first.

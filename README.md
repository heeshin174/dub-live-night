# dub-live-night

Self-hosted, single-player dubbing practice for language learning. Paste a link from YouTube, X or another video site, or add a video file, dub it line by line in short scenes, then watch the whole video with your own voice. The look and the core loop follow the Steam game Dub Night Live.

## Run

Needs Python 3.10+ and [yt-dlp](https://github.com/yt-dlp/yt-dlp) on the `PATH`. There is nothing to build or install.

```sh
python3 src/server.py
```

Open http://localhost:8321. `--port`, `--host` and `--data` change the defaults; scenes, waves, takes, the line you were last on and added video files are stored in `data/`.

### Your own video files and other sites

A file, or a video from a site other than YouTube, has no captions, so [Whisper](https://github.com/SYSTRAN/faster-whisper) writes the lines on this computer. Install it once, in the folder of the app (about 400 MB):

```sh
python3 -m venv .venv
.venv/bin/pip install -r requirements-listen.txt
```

The first video also downloads a speech model from Hugging Face (small 464 MB, base 142 MB). Nothing of the video leaves the computer. Without this step everything else works.

## Flow

1. Paste a link, or add a file and wait for Whisper (every link that is not YouTube is listened to like a file). The words become lines of at most 8 seconds and scenes of at most 2 minutes, cut at chapters and pauses.
2. For each line: hear the original, record while the muted picture plays, listen back, retake. While Original or My take plays, its button is Stop, which goes back to the start of the line. Keys: A previous line, S or Space original, D next line, F my take, R record, X delete my take. On the Watch tab S or Space plays and pauses, and W switches between the scene and the whole video. \` (left of 1) opens the home page, and 1, 2 and 3 open the Scenes, Record and Watch tabs. The home page and the Scenes tab show nine cards a page, ← and → turn the page, and 1 to 9 open the numbered card: a finished video, or the next line to dub of a scene. So on the Scenes tab 1, 2 and 3 open scenes, not tabs. A wrong text can be corrected; the timing of the line stays. The yellow over the words follows the wave of the original: a word starts where its sound starts (moved by at most 0.2 s from the caption or Whisper time) and ends where its sound fades (never later than the caption or Whisper end); words never overlap. Until the wave is there, and when it could not be made, the caption or Whisper times are used as they are.
3. Watch the scene, then the whole video. Lines without a take keep the original voice. The Watch tab opens the scene of the line you were on, with the slider at its start; it plays from there when you press Play. A button beside Play switches between that scene and the whole video, which is also on the scene list. Record goes back to the line you were on.
4. The ✕ on a card deletes the video with its takes, wave and added file from `data/`, after asking once. There is no undo. ✕ Delete take on the Record tab deletes the take of that line only, also after asking once and without undo. A video Whisper is still writing cannot be deleted.

## Game

- While you record, a word turns green when the microphone hears sound during it. After the take is saved you get a timing score from 0 to 100: Perfect from 90, Great from 75, Good from 50, else Miss.
- Points: a line gives its score once, and a better retake gives the difference. Lines scored for the first time build a combo while they are Good or better, and each step adds 5 points, 50 at most. A Miss on such a line ends the combo. Recording a line that already has points neither builds nor ends it, also after its take was deleted. Reloading the page ends it too.
- Dubbing the last missing line of a scene clears it. Once every line has a score, the scene gets 0 to 3 stars for the average.
- The top bar shows the level, the lines scored for the first time today (goal: 10) and the days in a row with a saved take.

## Decisions

- **The score is timing only.** It compares when you speak with when the words are spoken, and leaves out up to 0.2 s of delay. It does not hear pronunciation or wrong words, so humming in time also scores high. Silence and steady noise give 0. On 24 takes recorded before the score existed (2027-01-02), 6 were Perfect, 9 Great, 4 Good and 5 Miss, 4 of them recordings with no voice.
- **The best score of a line is kept** in `scores.json` beside its takes, even after a worse retake or when the take is deleted, so recording a deleted line again does not pay twice. When `scores.json` or `data/days.json` is damaged, no scored take is saved until the file is restored or deleted, so nothing is overwritten; the video still opens, without its scores. Points per day are in `data/days.json` and stay when a video is deleted.
- **Sound effects are made in the browser and are silent from 1 second before the line until the recording ends,** or from the press when less than that is left, so they stay out of the take.

- **YouTube's player, only the sound is downloaded.** The picture and sound you hear come from YouTube's player. The app downloads the audio once per video, makes the wave of the original in the browser while nothing is playing or recording, 10 seconds of sound at a time to save memory, saves it (`wave.bin`, one loudness byte per 20 ms) and then deletes the audio. Until the wave is saved the audio stays in `data/`, so a reload does not download it again. No ffmpeg needed. The cost: the whole soundtrack, music included, is silent during your lines, and videos that block embedding cannot be used.
- **YouTube's player starts loading on the Scenes tab.** It took about 1.5 seconds (3 fresh headless Chrome profiles, 2026-12-29), so it is usually ready by the time a line is opened. One video is handed to the player at a time and playing waits for its answer, not the screen: a play command sent before that was lost, and the player does not say which video an error belongs to. The cost: opening a YouTube video's scenes contacts YouTube even when nothing is played.
- **Captions are the script.** Only captions in the language of the original voice are taken, and human ones win over automatic ones. YouTube also adds dubbed voices and calls the automatic captions of every voice "Original" (21 of them on one English video, 2026-12-29), so the language comes from the voice that YouTube marks as the original. When that is not known (sometimes YouTube leaves out the list of voices), or there are no captions in that language, the app asks and never picks one itself. YouTube videos without captions are refused.
- **The white lines never move.** Every line starts at 20% of the waveform box and ends at 90%, whatever its length, and the 1.5 seconds before it always fill the same width. The red line therefore runs faster through short lines than through long ones.
- **Whisper: accurate up to 10 minutes, fast above.** Measured on an i3-5005U with 3 minutes of one clear speaker (2026-12-20): `small` took 1.5 times the length and got about 1 word in 100 wrong, `base` took 0.5 times and got about 3 in 100 wrong. Files are listened to one at a time, at low priority, in a process of their own that ends with the server; an interrupted file starts again with the next start. Whisper gets at most 5 minutes of sound at a time, cut at a pause, because its memory grows with the length of what it is given.
- **The browser plays the file as it is.** Nothing is converted, so the app refuses a file this browser cannot play before uploading it. The sound format (AC3 and DTS do not play in Chrome) is checked just after the upload. The same file added twice is kept once.
- **Other sites: the whole video is downloaded.** A link that is not YouTube goes to yt-dlp, which downloads one MP4 (H.264) or WebM file that is sent whole over HTTP(S), so nothing has to be joined and no ffmpeg is needed, into `data/` once. From there it is the same as an added file. A video is known by yt-dlp's site and video id, so the same post pasted again, with another address, opens the existing dub; on pages yt-dlp reads without a site extractor (a plain page or a video file), the address itself is the id. A post with several videos gives its first one; on X the `/video/<n>` or `/photo/<n>` at the end of an address is dropped, so `/video/2` also gives the first. A link that yt-dlp follows to a YouTube video takes the YouTube way. Links to posts that need a login fail, because the app has no account. Downloads of different videos run side by side and do not hold up YouTube links.
- **Limits of downloads.** A downloaded video in a format other than H.264, VP8, VP9 or AV1 (HEVC, for example) is refused before Whisper starts, because Chrome may not play it; the X post tried on 2026-12-20 came as H.264. The size limit (free disk space less 1 GB, less what other downloads still announce) only works when the site says how large the file is. Links to this computer or the local network are refused when their host is written as such an address or as a local name (`localhost`, `.localdomain`, `.local`, `.lan`); names are not looked up, so the check works behind a proxy or VPN, but a public name that points to a local address, or a redirect or embedded page on the way, is not caught. A download that fails is not read again from the page, because yt-dlp would skip the check there. The whole download happens while the link is read, so for a long video the button stays on "Reading the link…" until the file is here.
- **A video is split once.** Takes belong to line numbers, so pasting the same link again opens the existing dub.
- **No login.** The server listens on this computer only. To use it from another device, put it behind HTTPS with access control and start it with `--allow-host <name>`: browsers allow the microphone only on localhost or HTTPS, and requests for unknown host names are refused.

## Pitfalls

- YouTube's small m4a audio (HE-AAC) decodes 97 ms late compared with its opus audio, and the file does not say so (2 videos, 2026-12-20). `wave.js` corrects it with `DECODER_DELAY_S`, so `youtube.py` accepts only that format.
- In fresh browser profiles, most embedded videos stopped after about 40 seconds and would not start later than that (4 of 5 videos, 2026-12-20). It went away in one browser after opening youtube.com there; the same step did not help an automated Chrome. Cause unknown.
- `faster-whisper` 1.2.1 fails with `av` 19 (`metadata_errors`), so `requirements-listen.txt` pins 17.1.0.
- YouTube's `getCurrentTime()` guesses up to 1 second past the last report of the player. When the video stalled just after its start, that ran up to 0.9 seconds ahead and then snapped back (2026-12-20). `player.js` guesses for 350 ms at most and waits instead of stepping back, unless it is more than 400 ms off.
- If captions stop loading, update yt-dlp first.

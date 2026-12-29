import { ownPlayer } from "./ownplayer.js";

const PLAYER_ERRORS = { 2: "bad_link", 5: "player_failed", 100: "video_unavailable", 101: "embed_blocked", 150: "embed_blocked", 153: "embed_blocked" };

const SEEK_REACH_MS = 1500;
const GUESS_MS = 350;
const CORRECTION_MS = 400;
const LATE_REPORT_MS = 1000;
const STARTED_STATES = [1, 2, 3];
const CUED_STATE = 5;

let player = null;
let youtube = null;
let wanted = null;
let api = null;
let cued = null;
let lastCue = Promise.resolve();
let cueAnswered = () => {};
let attaching = null;
let waiting = false;
let anchor = { report: null, wall: 0 };
let shown = 0;
let seek = null;
let silent = null;
let listener = { error() {} };

export function listen(next) {
  listener = next;
}

function loadApi() {
  return new Promise((resolve, reject) => {
    window.onYouTubeIframeAPIReady = resolve;
    const script = document.createElement("script");
    script.src = "https://www.youtube.com/iframe_api";
    script.onerror = () => reject(new Error("youtube_unreachable"));
    document.head.append(script);
  });
}

function hideCaptions() {
  youtube.unloadModule("captions");
}

function createPlayer(videoId) {
  youtube = new YT.Player("player", {
    videoId,
    width: "100%",
    height: "100%",
    playerVars: { controls: 0, disablekb: 1, playsinline: 1, rel: 0, iv_load_policy: 3, fs: 0 },
    events: {
      onReady: ({ target }) => { if (target.getPlayerState() === CUED_STATE) cueAnswered(); },
      onApiChange: hideCaptions,
      onStateChange({ data }) {
        hideCaptions();
        if (data === CUED_STATE) cueAnswered();
      },
      onError({ data }) {
        cueAnswered();
        if (cued === wanted) listener.error(PLAYER_ERRORS[data] ?? "player_failed");
      },
    },
  });
}

export function show({ id, source }) {
  wanted = id;
  seek = null;
  waiting = false;
  document.getElementById("own").hidden = source !== "file";
  document.getElementById("youtube").hidden = source === "file";
  if (source === "file") showOwn(id);
  else showYouTube(id);
}

function showOwn(id) {
  const element = document.getElementById("own");
  const address = `/media/${id}`;
  if (element.getAttribute("src") !== address) {
    element.onerror = () => listener.error("file_failed");
    element.src = address;
  }
  youtube?.pauseVideo?.();
  player = ownPlayer(element, listener.error);
}

export function warmUp({ id, source }) {
  wanted = id;
  if (source !== "file") loadYouTube(id).catch(() => {});
}

function loadYouTube(videoId) {
  lastCue = cueAfter(lastCue, videoId);
  return lastCue;
}

async function cueAfter(earlier, videoId) {
  await earlier.catch(() => {});
  if (!api) {
    api = loadApi();
    api.catch(() => { api = null; });
  }
  await api;
  if (wanted === videoId && cued !== videoId) await cue(videoId);
}

function cue(videoId) {
  cued = videoId;
  return new Promise((resolve) => {
    cueAnswered = resolve;
    if (youtube) youtube.cueVideoById(videoId);
    else createPlayer(videoId);
  });
}

function showYouTube(videoId) {
  document.getElementById("own").pause();
  player = null;
  attach(videoId);
}

async function attach(videoId) {
  if (attaching === videoId) return;
  attaching = videoId;
  try {
    await loadYouTube(videoId);
    if (wanted !== videoId) return;
    player = youtube;
    if (waiting) begin(seek.target);
  } catch (error) {
    if (wanted === videoId) listener.error(error.message);
  } finally {
    if (attaching === videoId) attaching = null;
  }
}

function lastReport() {
  return (player.playerInfo?.currentTime ?? player.getCurrentTime()) * 1000;
}

export function playFrom(milliseconds, muted) {
  silent = muted;
  if (player) return begin(milliseconds);
  waiting = true;
  seek = { target: milliseconds };
  attach(wanted);
}

function begin(milliseconds) {
  waiting = false;
  applySilence();
  anchor.report = null;
  shown = milliseconds;
  seek = { target: milliseconds, before: lastReport(), since: performance.now(), left: !isPlaying() };
  if (STARTED_STATES.includes(player.getPlayerState())) {
    player.seekTo(milliseconds / 1000, true);
    player.playVideo();
  } else {
    player.loadVideoById({ videoId: cued, startSeconds: milliseconds / 1000 });
  }
}

export function pause() {
  waiting = false;
  player?.pauseVideo?.();
}

export function isPlaying() {
  return player?.getPlayerState?.() === 1;
}

export function silence(muted) {
  if (silent === muted) return;
  silent = muted;
  applySilence();
}

function applySilence() {
  if (!player) return;
  if (silent) player.mute();
  else player.unMute();
}

export function isPaused() {
  return !seek && player?.getPlayerState() === 2;
}

export function isSeeking() {
  return seek !== null;
}

export function hasEnded() {
  return !seek && player?.getPlayerState() === 0;
}

export function position() {
  if (!player) return seek.target;
  const report = lastReport();
  if (seek) {
    const ahead = report - seek.target;
    const passed = performance.now() - seek.since;
    if (!isPlaying()) seek.left = true;
    const near = ahead > -SEEK_REACH_MS && ahead < SEEK_REACH_MS + passed;
    const late = !seek.left && report > seek.before && passed < LATE_REPORT_MS;
    const arrived = isPlaying() && report !== seek.before && near && !late;
    if (!arrived) return seek.target;
    seek = null;
  }
  const now = performance.now();
  if (report !== anchor.report) anchor = { report, wall: now };
  if (!isPlaying()) anchor.wall = now;
  const guess = report + Math.min(now - anchor.wall, GUESS_MS);
  if (guess > shown || shown - guess > CORRECTION_MS) shown = guess;
  return shown;
}

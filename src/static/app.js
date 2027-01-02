import * as player from "./player.js";
import { checkPlayable } from "./ownplayer.js";
import * as voice from "./voice.js";
import { STEP_MS, fitWords, waveOf } from "./wave.js";
import { gradeOf, scoreTake } from "./score.js";
import * as effects from "./effects.js";

const PREROLL_MS = 1500;
const SETTLE_MS = 500;
const START_AT = 0.2;
const END_AT = 0.9;
const TAIL_MS = 600;
const DUCK_MS = 120;
const CUE_MS = 500;
const SLOW_START_MS = 12000;
const LEAD_MS = 800;
const TAKE_LEAD_MS = 600;
const TICK_MS = 15;
const PREFETCH_MS = 20000;
const STALL_MS = 250;
const QUIET_LEVEL = 25;
const LISTEN_CHECK_MS = 2000;
const ASK_MS = 5000;
const READ_MS = 600;
const TRACK_ID = /-[\w-]{11}$/;
const TAB_KEYS = ["`", "1", "2", "3"];
const PAGE_SIZE = 9;
const COUNT_MS = 500;
const MUTE_LEAD_MS = 1000;
const HEARD_PEAK = 0.04;
const HEARD_LATE_MS = 200;
const DAILY_GOAL = 10;
const LEVEL_POINTS = 150;
const RANKS = [[20, "Legend"], [14, "Headliner"], [10, "Star"], [7, "Lead"], [4, "Voice actor"], [2, "Understudy"], [1, "Extra"]];
const MESSAGES = {
  bad_link: "That is not a video link.",
  video_unavailable: "YouTube does not offer this video. It may be private, removed or age-restricted.",
  embed_blocked: "The owner does not allow this video to play outside YouTube. Try another one.",
  live_video: "Live videos have no finished captions. Try again after the stream is processed.",
  no_captions: "This video has no captions, so it cannot be split into lines.",
  choose_language: "Choose the language spoken in the video. If it is not in the list, this video has no captions in it.",
  youtube_unreachable: "Could not reach YouTube. Check the connection and try again.",
  yt_dlp_missing: "yt-dlp is not installed on the server.",
  link_unavailable: "No video could be read from this link. The post may have no video, be private or need a login, or the site may not be supported.",
  site_unreachable: "Could not reach the site of this link. Check the connection and try again.",
  private_link: "Links to this computer or the local network are not read, only sites on the internet.",
  player_failed: "YouTube stopped the player. Opening youtube.com once in this browser and reloading may help.",
  file_unplayable: "This browser cannot play that file. Use an MP4 (H.264) or WebM video.",
  file_failed: "The video file could not be played.",
  sound_unplayable: "Browsers cannot play the sound format of this file, such as AC3 or DTS. Convert its sound to AAC first.",
  too_large: "That file is too large.",
  disk_full: "There is not enough free disk space for that file.",
  listen_missing: "Whisper is not installed yet, so the app cannot write the lines of files and links outside YouTube. The README says how to add it.",
  listen_failed: "The lines could not be written. Add the file or link again to retry; the server log has the reason.",
  still_listening: "Whisper is still writing the lines of this video. Delete it when that is done.",
  not_found: "This video is no longer in the app. It may have been deleted.",
  no_speech: "No speech was found in this video.",
  scores_corrupt: "The saved points are damaged, so nothing was changed. The server log names the file: restore it, or delete it to start its points again.",
  data_corrupt: "The saved file of this video is damaged.",
  insecure_page: "The browser only allows the microphone on localhost or HTTPS.",
  server_unreachable: "Could not reach the app server. Check that it is still running.",
  wave_failed: "The wave of the original could not be made. Recording works without it. Reload the page to try again.",
  take_missing: "A saved take could not be loaded.",
  NotAllowedError: "Microphone access is blocked. Allow it in the browser and try again.",
  NotFoundError: "No microphone found.",
  stalled: "The video or the sound device paused while recording. Try the line again.",
  paused: "The video was paused, so the recording was cancelled. Try the line again.",
  left: "You left the line, so the recording was cancelled.",
  hidden: "The tab was hidden, so the recording was cancelled.",
  NotReadableError: "The microphone is in use by another app or not responding.",
  AbortError: "The microphone could not be started. Try again.",
  not_started: "The video has not started yet. An ad may be playing. If nothing happens, press Stop and reload the page.",
  too_early: "Stopped before your line began. Nothing was recorded.",
  silent_input: "Nothing arrived from the microphone. Try the line again.",
};

const $ = (id) => document.getElementById(id);
const screen = $("screen");
const controls = $("controls");

let video = null;
let lines = [];
let takes = new Set();
let buffers = new Map();
const dubs = new Map();
let activity = null;
let booth = null;
const waves = new Map();
const thumbs = new Map();
let waveJob = null;
let keys = {};
let noticeTimer = 0;
let placeSaved = Promise.resolve();
let takeSaved = Promise.resolve();
let visit = 0;
let tabbing = false;
let game = null;
let homePage = 0;
const combo = new Set();
const status = h("div", { class: "status", hidden: true });

function h(tag, props, ...children) {
  const el = document.createElement(tag);
  for (const [key, value] of Object.entries(props ?? {})) {
    if (key === "class") el.className = value;
    else if (key === "style") Object.entries(value).forEach(([name, v]) => el.style.setProperty(name, v));
    else if (key in el) el[key] = value;
    else el.setAttribute(key, value);
  }
  el.append(...children.filter((child) => child !== null));
  return el;
}

function keyed(label, ...names) {
  return [label, ...names.map((name) => h("kbd", { "aria-hidden": "true" }, name))];
}

function clock(milliseconds) {
  const seconds = Math.max(0, Math.floor(milliseconds / 1000));
  return `${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, "0")}`;
}

function notify(code) {
  $("notice").textContent = MESSAGES[code] ?? "Something went wrong. Check the server log.";
  $("notice").hidden = false;
  clearTimeout(noticeTimer);
  noticeTimer = setTimeout(() => { $("notice").hidden = true; }, 7000);
}

function report(error) {
  console.warn(error);
  notify(error.message in MESSAGES ? error.message : error.name);
}

async function reach(path, options) {
  try {
    return await fetch(path, options);
  } catch {
    throw new Error("server_unreachable");
  }
}

async function api(path, options) {
  const response = await reach(path, options);
  const body = await response.json();
  if (!response.ok) throw Object.assign(new Error(body.error), { body });
  return body;
}

function stop() {
  const ending = activity;
  activity = null;
  ending?.end();
}

function start(from, step, end, silent = false) {
  stop();
  player.playFrom(from, silent);
  const mine = { end: () => { clearInterval(timer); player.pause(); end(); } };
  activity = mine;
  let slowAt = performance.now() + SLOW_START_MS;
  const timer = setInterval(() => {
    if (player.isSeeking() && performance.now() > slowAt) {
      notify("not_started");
      slowAt = Infinity;
    }
    step(player.position());
  }, TICK_MS);
}

function dubbed(line) {
  return takes.has(line.number);
}

async function loadBuffer(line) {
  const store = buffers;
  if (!store.has(line.number)) {
    const pending = reach(`/api/videos/${video.id}/takes/${line.number}`).then((response) => {
      if (!response.ok) throw new Error("take_missing");
      return response.arrayBuffer();
    }).then((data) => voice.audio().decodeAudioData(data).catch(() => { throw new Error("take_missing"); }));
    store.set(line.number, pending);
    pending.then((buffer) => { if (store.get(line.number) === pending) store.set(line.number, buffer); }).catch((error) => {
      store.delete(line.number);
      report(error);
    });
  }
  return store.get(line.number);
}

function prefetch(position, cast) {
  for (const line of lines) {
    const near = line.end > position - PREFETCH_MS && line.start < position + PREFETCH_MS;
    if (near && cast.includes(line) && dubbed(line)) loadBuffer(line).catch(() => {});
    if (!near) buffers.delete(line.number);
  }
}

async function playDub({ from, to, cast, solo }, onFrame, onEnd) {
  stop();
  const opening = { end: onEnd };
  activity = opening;
  await voice.audio().resume();
  if (activity === opening) {
    prefetch(from, cast);
    await Promise.allSettled(cast.filter((l) => dubbed(l) && l.end > from && l.start < from + PREFETCH_MS).map(loadBuffer));
  }
  if (activity !== opening) return;
  activity = null;
  let sources = [];
  const cued = new Set();
  let prefetched = from;
  const hush = () => {
    sources.forEach((source) => source.stop());
    sources = [];
    cued.clear();
  };
  start(from, (position) => {
    if (position >= to || player.hasEnded()) return stop();
    if (Math.abs(position - prefetched) > PREFETCH_MS / 4) {
      prefetched = position;
      prefetch(position, cast);
    }
    const line = cast.findLast((l) => dubbed(l) && position >= l.start - DUCK_MS && position < l.end);
    const ready = (l) => buffers.get(l.number) instanceof AudioBuffer;
    player.silence(solo || Boolean(line && ready(line)));
    if (!player.isPlaying()) hush();
    else if (from === 0 || !player.isSeeking()) {
      const due = cast.filter((l) => dubbed(l) && !cued.has(l) && position >= l.start - CUE_MS && position < l.end && ready(l));
      for (const l of due) {
        cued.add(l);
        sources.push(voice.playTake(buffers.get(l.number), (position - l.start) / 1000));
      }
    }
    onFrame(position);
  }, () => {
    hush();
    onEnd();
  }, solo);
}

function levelAt(points) {
  return Math.floor((1 + Math.sqrt(1 + (4 * points) / LEVEL_POINTS)) / 2);
}

function levelStart(level) {
  return LEVEL_POINTS * level * (level - 1);
}

function rankOf(level) {
  return RANKS.find(([least]) => level >= least)[1];
}

const levelFill = h("i");
const levelName = h("b");
const todayCount = h("span");
const streakCount = h("span");
status.append(levelName, h("div", { class: "meter" }, levelFill), todayCount, streakCount);

function showGame(next) {
  const before = game;
  game = next;
  const level = levelAt(game.points);
  const from = levelStart(level);
  status.hidden = false;
  levelName.textContent = `Lv ${level} ${rankOf(level)}`;
  levelFill.style.width = `${(100 * (game.points - from)) / (levelStart(level + 1) - from)}%`;
  todayCount.textContent = `Today ${game.today}/${DAILY_GOAL}`;
  todayCount.className = game.today >= DAILY_GOAL ? "met" : "";
  streakCount.textContent = `🔥 ${game.streak} ${game.streak === 1 ? "day" : "days"}`;
  return {
    levelled: before !== null && level > levelAt(before.points),
    reached: before !== null && before.today < DAILY_GOAL && game.today >= DAILY_GOAL,
  };
}

async function loadGame() {
  await takeSaved;
  showGame(await api("/api/game"));
}

function starsOf(count) {
  return h("span", { class: "stars", role: "img", "aria-label": `${count} of 3 stars` }, "★".repeat(count), h("i", null, "★".repeat(3 - count)));
}

function sceneScore(scene) {
  const scores = scene.lines.filter(dubbed).map((line) => video.scores.get(line.number)).filter((score) => score !== undefined);
  if (scores.length < scene.lines.length) return null;
  return Math.round(scores.reduce((sum, score) => sum + score, 0) / scores.length);
}

function pager(count, page, turn) {
  const pages = Math.ceil(count / PAGE_SIZE);
  if (pages < 2) return { el: null, keys: {} };
  const step = (label, key, target) => h("button", { type: "button", disabled: target < 0 || target >= pages, onclick: () => turn(target) }, ...keyed(label, key));
  const previous = step("Prev", "←", page - 1);
  const next = step("Next", "→", page + 1);
  const numbers = Array.from({ length: pages }, (_, i) => h("button", {
    type: "button", class: i === page ? "pink" : "", "aria-label": `Page ${i + 1}`, "aria-current": i === page ? "page" : "false", onclick: () => turn(i),
  }, `${i + 1}`));
  return {
    el: h("nav", { class: "pager", "aria-label": "Pages" }, previous, ...numbers, next),
    keys: { ArrowLeft: () => previous.click(), ArrowRight: () => next.click() },
  };
}

function placePager(place, el) {
  const held = place.contains(document.activeElement) ? [...place.querySelectorAll("button")].indexOf(document.activeElement) : -1;
  const pageOf = () => place.querySelector("[aria-current='page']");
  const before = pageOf()?.textContent;
  place.replaceChildren(...(el ? [el] : []));
  if (held < 0 || !el) return;
  const same = pageOf().textContent === before ? place.querySelectorAll("button")[held] : null;
  (same ?? pageOf()).focus();
}

function header(step, scene) {
  $("top").replaceChildren(
    h("a", { class: "logo", href: "#/" }, "DUB NIGHT ", h("b", null, "SOLO")),
    status,
    ...(step ? tabs(step, scene ?? recordingLine().scene) : []));
}

function tabs(step, scene) {
  const tab = (name, label, key, href, onclick = null) => h("a", { class: name === step ? "step on" : "step", href, onclick }, ...keyed(label, ...(step === "scenes" && name !== "home" ? [] : [key])));
  const watch = `#/${video.id}/watch/${scene}`;
  return [
    h("span", { class: "title" }, video.title),
    h("nav", null,
      tab("home", "Home", TAB_KEYS[0], "#/"),
      tab("scenes", "Scenes", TAB_KEYS[1], `#/${video.id}`),
      tab("record", "Record", TAB_KEYS[2], `#/${video.id}/record/${recordingLine().number}`),
      tab("watch", "Watch", TAB_KEYS[3], watch, () => { if (location.hash === watch) route(); })),
  ];
}

function tabKeys() {
  return Object.fromEntries([...document.querySelectorAll(".step")].map((tab, i) => [TAB_KEYS[i], () => tab.click()]));
}

function nextLine() {
  return lines.find((line) => !dubbed(line)) ?? lines[0];
}

function recordingLine() {
  return lines[video.place] ?? nextLine();
}

function progress(done, total) {
  return h("div", { class: "meter" }, h("i", { class: done === total ? "full" : "", style: { width: `${(100 * done) / total}%` } }));
}

function fileButton(added) {
  const input = h("input", { type: "file", accept: "video/*,.mkv", "aria-label": "Video file", hidden: true });
  let free = 0;
  const button = h("button", { type: "button", class: "own" }, "Or add a video file");
  button.onclick = async () => {
    try {
      const { installed, room } = await api("/api/listener");
      free = room;
      if (!installed) throw new Error("listen_missing");
      input.click();
    } catch (error) {
      report(error);
    }
  };
  input.onchange = async () => {
    const [file] = input.files;
    input.value = "";
    if (!file) return;
    button.disabled = true;
    button.textContent = "Adding the file…";
    try {
      if (file.size > free) throw new Error("disk_full");
      await checkPlayable(file);
      await api(`/api/files?name=${encodeURIComponent(file.name)}`, { method: "POST", headers: { "Content-Type": "application/octet-stream" }, body: file });
      await added();
    } catch (error) {
      report(error);
    } finally {
      button.disabled = false;
      button.textContent = "Or add a video file";
    }
  };
  return h("div", null, button, input);
}

async function homeScreen(here) {
  const videos = await api("/api/videos").catch(report);
  if (here !== visit) return;
  header(null);
  const link = h("input", { type: "text", name: "link", placeholder: "Paste a YouTube or X link", "aria-label": "Video link", autocomplete: "off", required: true });
  const language = h("select", { name: "language", "aria-label": "Language spoken in the video", hidden: true });
  const submit = h("button", { class: "gold", type: "submit" }, "Make scenes");
  const form = h("form", { class: "import" }, link, language, submit);
  const askLanguage = (codes) => {
    language.replaceChildren(h("option", { value: "", disabled: true, selected: true }, "Choose the language"), ...codes.map((code) => h("option", { value: code }, languageName(code))));
    language.hidden = !codes.length;
    language.required = !language.hidden;
  };
  link.oninput = () => askLanguage([]);
  form.onsubmit = async (event) => {
    event.preventDefault();
    if (submit.disabled) return;
    submit.disabled = true;
    submit.textContent = "Reading the link…";
    const sent = link.value;
    try {
      const body = JSON.stringify({ link: sent, language: language.hidden ? null : language.value });
      const { id, ready } = await api("/api/videos", { method: "POST", headers: { "Content-Type": "application/json" }, body });
      if (here !== visit) return;
      if (ready) location.hash = `#/${id}`;
      else {
        link.value = "";
        await added();
      }
    } catch (error) {
      if (error.message === "choose_language") {
        if (link.value !== sent) return;
        askLanguage(error.body.languages);
      }
      report(error);
    } finally {
      submit.disabled = false;
      submit.textContent = "Make scenes";
    }
  };
  const heading = h("h2", null, "My dubs");
  const grid = h("div", { class: "grid" });
  const pages = h("div");
  let timer = null;
  let cards = new Map();
  const list = (items) => {
    clearTimeout(timer);
    heading.hidden = !items.length;
    homePage = Math.max(0, Math.min(homePage, Math.ceil(items.length / PAGE_SIZE) - 1));
    const shown = items.slice(homePage * PAGE_SIZE, (homePage + 1) * PAGE_SIZE);
    const next = new Map(shown.map((item) => {
      const key = JSON.stringify(item);
      return [key, cards.get(key) ?? videoCard(item, refresh)];
    }));
    for (const [key, card] of cards) if (!next.has(key)) card.remove();
    cards = next;
    [...cards.values()].forEach((card, i) => {
      if (grid.children[i] !== card) grid.insertBefore(card, grid.children[i] ?? null);
      delete card.dataset.key;
    });
    const turning = pager(items.length, homePage, (page) => {
      homePage = page;
      list(items);
      effects.rise([...grid.children]);
      if (heading.getBoundingClientRect().top < 0) heading.scrollIntoView();
    });
    placePager(pages, turning.el);
    keys = { ...turning.keys };
    shown.filter((item) => !item.error && !("listening" in item)).forEach((item, i) => {
      const card = cards.get(JSON.stringify(item));
      card.dataset.key = i + 1;
      keys[i + 1] = () => card.querySelector("a.card")?.click();
    });
    if (items.some((item) => "listening" in item && !item.error)) timer = setTimeout(refresh, LISTEN_CHECK_MS);
  };
  const refresh = async () => {
    if (here !== visit) return;
    const items = await api("/api/videos").catch(report);
    if (here !== visit) return;
    if (items) return list(items);
    clearTimeout(timer);
    timer = setTimeout(refresh, LISTEN_CHECK_MS);
  };
  const added = () => {
    homePage = 0;
    return refresh();
  };
  list(videos ?? []);
  if (!videos) refresh();
  screen.replaceChildren(
    h("div", { class: "hero" }, h("h1", null, "Take the ", h("b", null, "mic")), form, fileButton(added)),
    heading,
    grid,
    pages,
    h("p", { class: "storage" }, "Your takes and points are saved on the computer that runs this app."));
  effects.rise([...grid.children]);
}

function languageName(track) {
  const code = track.replace(TRACK_ID, "");
  try {
    return new Intl.DisplayNames(["en"], { type: "language" }).of(code);
  } catch {
    return code;
  }
}

function videoCard(item, refresh) {
  if ("listening" in item && !item.error) return cardFace(item);
  const title = item.title ?? item.id;
  const face = cardFace(item);
  const slot = h("div", { class: "slot" });
  const close = () => slot.replaceChildren(face, h("button", { type: "button", class: "delete", "aria-label": `Delete ${title}`, onclick: ask }, "✕"));
  const ask = async ({ currentTarget: cross }) => {
    cross.disabled = true;
    let current;
    try {
      await takeSaved;
      current = (await api("/api/videos")).find(({ id }) => id === item.id);
      if (!current) throw new Error("not_found");
    } catch (error) {
      cross.disabled = false;
      report(error);
      return refresh();
    }
    const keep = h("button", { type: "button", onclick: close }, "Keep");
    const confirm = h("button", { type: "button", class: "danger" }, "Delete");
    confirm.onclick = async () => {
      keep.disabled = true;
      confirm.disabled = true;
      confirm.textContent = "Deleting…";
      try {
        await api(`/api/videos/${item.id}`, { method: "DELETE" });
        forget(item.id);
      } catch (error) {
        report(error);
        close();
      }
      await refresh();
    };
    const lost = current.takes ? `the video and your ${current.takes} ${current.takes === 1 ? "take" : "takes"}` : "the video";
    slot.replaceChildren(h("div", { class: "card" }, h("h3", null, title), h("p", null, `This deletes ${lost} for good.`), h("div", { class: "row" }, confirm, keep)));
    keep.focus();
  };
  close();
  return slot;
}

function forget(id) {
  dubs.delete(id);
  if (waveJob?.id === id) dropWaveJob();
  waves.delete(id);
  thumbs.delete(id);
}

function dropWaveJob() {
  waveJob.control.abort();
  if (waves.get(waveJob.id) === null) waves.delete(waveJob.id);
  waveJob = null;
}

function fileThumb(id) {
  if (!thumbs.has(id) || thumbs.get(id).error) {
    thumbs.set(id, h("video", { src: `/media/${id}#t=1`, preload: "metadata", muted: true, "aria-hidden": "true" }));
  }
  return thumbs.get(id);
}

function cardFace(item) {
  if (item.error) return h("div", { class: "card" }, h("h3", null, item.title ?? item.id), h("p", null, MESSAGES[item.error]));
  if ("listening" in item) {
    const percent = Math.floor(item.listening * 100);
    return h("div", { class: "card" }, h("h3", null, item.title),
      h("p", null, percent ? `Writing the lines… ${percent}%` : "Getting ready to listen…"), progress(percent, 100));
  }
  return h("a", { class: "card", href: `#/${item.id}` },
    item.source === "file"
      ? fileThumb(item.id)
      : h("img", { src: `https://i.ytimg.com/vi/${item.id}/mqdefault.jpg`, alt: "", loading: "lazy" }),
    h("h3", null, item.title),
    h("p", null, `${clock(item.duration)} · ${item.scenes} scenes · ${item.takes}/${item.lines} lines`),
    progress(item.takes, item.lines));
}

function scenesScreen() {
  header("scenes");
  const done = lines.filter(dubbed).length;
  const grid = h("div", { class: "grid" });
  const pages = h("div");
  const turn = (page) => {
    const first = page * PAGE_SIZE;
    const cards = video.scenes.slice(first, first + PAGE_SIZE).map((scene, i) => sceneCard(scene, first + i, i + 1));
    const turning = pager(video.scenes.length, page, (target) => {
      turn(target);
      if (grid.getBoundingClientRect().top < 0) grid.scrollIntoView();
    });
    grid.replaceChildren(...cards);
    placePager(pages, turning.el);
    keys = { [TAB_KEYS[0]]: tabKeys()[TAB_KEYS[0]], ...turning.keys };
    cards.forEach((card, i) => { keys[i + 1] = () => card.querySelector(".pink").click(); });
    effects.rise(cards);
  };
  screen.replaceChildren(
    h("div", { class: "bar" },
      h("h1", null, "Pick a scene"),
      h("p", null, `${done} of ${lines.length} lines dubbed`),
      h("a", { class: "button", href: `#/${video.id}/watch` }, "▶ Watch whole video"),
      h("a", { class: "button gold", href: `#/${video.id}/record/${nextLine().number}` }, done ? "● Continue" : "● Start dubbing")),
    grid,
    pages);
  turn(Math.floor(recordingLine().scene / PAGE_SIZE));
}

function sceneCard(scene, index, key) {
  const done = scene.lines.filter(dubbed).length;
  const first = scene.lines.find((line) => !dubbed(line)) ?? scene.lines[0];
  const score = sceneScore(scene);
  return h("div", { class: "card scene", "data-key": key },
    h("p", null, `Scene ${index + 1} · ${clock(scene.lines[0].start)} · ${clock(scene.lines.at(-1).end - scene.lines[0].start)} long`),
    h("h3", null, scene.title || scene.lines[0].text),
    progress(done, scene.lines.length),
    h("p", { class: "result" }, `${done}/${scene.lines.length} lines`, score === null ? null : h("span", null, starsOf(gradeOf(score).stars), ` ${score}`)),
    h("div", { class: "row" },
      h("a", { class: "button pink", href: `#/${video.id}/record/${first.number}` }, done === scene.lines.length ? "Redo" : "Dub"),
      h("a", { class: "button", href: `#/${video.id}/watch/${index}` }, "Watch")));
}

function lyric(line) {
  const words = line.words.map((word) => h("span", { class: "word" }, word.text));
  const fill = h("i");
  const call = h("p", { class: "call", role: "status" });
  const hits = new Set();
  let timed = line.words;
  const fit = () => {
    const wave = waves.get(video.id);
    if (timed === line.words && wave) timed = fitWords(line.words, wave);
    return timed;
  };
  const clearHits = () => {
    hits.clear();
    words.forEach((word) => word.classList.remove("hit"));
  };
  const hear = (position) => {
    fit().forEach((word, i) => {
      if (hits.has(i) || position < word.start || position > word.end + HEARD_LATE_MS) return;
      hits.add(i);
      words[i].classList.add("hit");
    });
  };
  const draw = (position) => {
    fit();
    timed.forEach((word, i) => {
      const part = (position - word.start) / Math.max(1, word.end - word.start);
      words[i].style.setProperty("--fill", `${100 * Math.min(1, Math.max(0, part))}%`);
    });
    fill.style.width = `${100 * Math.min(1, Math.max(0, (position - line.start) / (line.end - line.start)))}%`;
  };
  return { draw, fit, hear, clearHits, hits, call, el: h("div", { class: "lyric" }, call, h("p", null, ...words), h("div", { class: "meter" }, fill)) };
}

function peaksOf(samples, count) {
  const size = Math.max(1, Math.floor(samples.length / count));
  return Array.from({ length: count }, (_, i) => {
    let peak = 0;
    for (let j = i * size; j < (i + 1) * size; j += 1) peak = Math.max(peak, Math.abs(samples[j] ?? 0));
    return { at: (i * size * 1000) / voice.audio().sampleRate, peak };
  });
}

function drawOriginal(pen, line, x, busy) {
  const { width, height } = pen.canvas;
  const wave = waves.get(video.id);
  if (!wave && !busy) {
    pen.fillStyle = "#a6abdc";
    pen.font = `${13 * devicePixelRatio}px sans-serif`;
    pen.textAlign = "center";
    pen.fillText(wave === null ? "Getting the wave of the original…" : "No wave of the original", (x(0) + width) / 2, height / 2 + 4 * devicePixelRatio);
  }
  if (!wave) return;
  const first = Math.max(0, Math.floor((line.start - PREROLL_MS) / STEP_MS));
  const shown = wave.subarray(first, Math.ceil((line.start + takeLength(line)) / STEP_MS));
  const loudest = Math.max(QUIET_LEVEL, ...shown);
  pen.fillStyle = "#ff4d9a";
  shown.forEach((level, i) => {
    const elapsed = (first + i) * STEP_MS - line.start;
    const size = (level / loudest) * height * 0.9;
    pen.globalAlpha = elapsed >= 0 && elapsed < line.end - line.start ? 0.75 : 0.35;
    pen.fillRect(x(elapsed), (height - size) / 2, Math.ceil(x(elapsed + STEP_MS) - x(elapsed)), size);
  });
  pen.globalAlpha = 1;
}

function drawWave(canvas, line, peaks, position) {
  const width = (canvas.width = canvas.clientWidth * devicePixelRatio);
  const height = (canvas.height = canvas.clientHeight * devicePixelRatio);
  const pen = canvas.getContext("2d");
  const spoken = line.end - line.start;
  const x = (elapsed) => {
    if (elapsed <= 0) return width * START_AT * (1 + elapsed / PREROLL_MS);
    if (elapsed < spoken) return width * (START_AT + ((END_AT - START_AT) * elapsed) / spoken);
    return width * (END_AT + ((1 - END_AT) * (elapsed - spoken)) / TAIL_MS);
  };
  drawOriginal(pen, line, x, peaks.length > 0 || position !== null);
  pen.fillStyle = "#35e0ff";
  pen.globalAlpha = 0.75;
  for (const { at, peak } of peaks) {
    const size = Math.max(2, Math.min(1, peak * 1.6) * height * 0.9);
    pen.fillRect(x(at), (height - size) / 2, 2 * devicePixelRatio, size);
  }
  pen.globalAlpha = 1;
  pen.fillStyle = "#ffffff";
  for (const mark of [START_AT, END_AT]) pen.fillRect(mark * width, 0, 2 * devicePixelRatio, height);
  if (position === null) return;
  pen.fillStyle = "#ff2e55";
  pen.fillRect(x(position - line.start), 0, 3 * devicePixelRatio, height);
}

function correctLine(line) {
  if (booth.phase !== "idle" || booth.correcting) return;
  stop();
  const usual = keys;
  const original = () => booth.original.click();
  keys = { s: original, " ": original, o: original };
  booth.correcting = true;
  setPhase("idle");
  const here = visit;
  const shown = booth.lyric.el;
  const text = h("input", { type: "text", value: line.text, maxLength: 500, required: true, "aria-label": "Text of the line", autocomplete: "off" });
  const save = h("button", { type: "submit", class: "gold" }, "Save");
  const close = () => {
    stop();
    form.replaceWith(shown);
    keys = usual;
    booth.correcting = false;
    setPhase("idle");
  };
  const form = h("form", { class: "lyric correction" }, text, save, h("button", { type: "button", onclick: close }, "Cancel"));
  text.onkeydown = (event) => { if (event.key === "Escape") close(); };
  form.onsubmit = async (event) => {
    event.preventDefault();
    if (save.disabled) return;
    save.disabled = true;
    try {
      const { text: corrected, words } = await api(`/api/videos/${video.id}/lines/${line.number}`, { method: "PUT", body: JSON.stringify({ text: text.value }) });
      Object.assign(line, { text: corrected, words });
      if (here === visit) route();
    } catch (error) {
      save.disabled = false;
      report(error);
    }
  };
  shown.replaceWith(form);
  text.focus();
}

async function recordScreen(line) {
  video.place = line.number;
  const place = `/api/videos/${video.id}/place/${line.number}`;
  placeSaved = placeSaved.then(() => api(place, { method: "PUT" })).catch(report);
  header("record");
  const scene = video.scenes[line.scene];
  booth = { line, scene, phase: "idle", peaks: [], hearing: null };
  booth.lyric = lyric(line);
  booth.wave = h("canvas", { class: "wave", "aria-hidden": "true" });
  booth.original = h("button", { type: "button", onclick: hearOriginal });
  booth.record = h("button", { type: "button", class: "record", onclick: toggleRecord });
  booth.mine = h("button", { type: "button", onclick: hearMine });
  booth.remove = h("button", { type: "button", onkeydown: (event) => { if (event.repeat) event.preventDefault(); }, onclick: removeTake });
  const number = scene.lines.indexOf(line);
  const busy = () => booth.phase === "saving" || booth.phase === "deleting";
  const move = (step) => {
    const target = lines[line.number + step];
    if (target && !busy()) location.hash = `#/${video.id}/record/${target.number}`;
  };
  const last = number === scene.lines.length - 1;
  booth.board = h("div", { class: "board" }, booth.lyric.el, booth.wave);
  const finish = () => { if (!busy()) location.hash = `#/${video.id}/watch/${line.scene}`; };
  const back = h("button", { type: "button", disabled: line.number === 0, onclick: () => move(-1) }, ...keyed("← Back", "A"));
  const next = last
    ? h("button", { type: "button", class: "gold", onclick: finish }, ...keyed("✓ Finish scene", "D"))
    : h("button", { type: "button", onclick: () => move(1) }, ...keyed("Next →", "D"));
  controls.replaceChildren(
    h("p", { class: "where" }, `Scene ${line.scene + 1} of ${video.scenes.length}`,
      h("button", { type: "button", class: "correct", onclick: () => correctLine(line) }, "Correct the text"),
      h("b", null, `Line ${number + 1} / ${scene.lines.length}`)),
    booth.board,
    h("div", { class: "row center" }, booth.original, booth.record, booth.mine),
    h("div", { class: "row between turn" },
      back,
      booth.remove,
      next),
    h("div", { class: "segments" }, ...scene.lines.map((l, i) => h("a", {
      class: l === line ? "now" : dubbed(l) ? "done" : "",
      href: `#/${video.id}/record/${l.number}`,
      "aria-label": `Line ${i + 1}`,
    }))));
  const pressing = (button) => () => button.click();
  const [original, backward, forward] = [booth.original, back, next].map(pressing);
  keys = {
    ...tabKeys(), a: backward, s: original, " ": original, o: original, d: forward, ArrowLeft: backward, ArrowRight: forward,
    f: pressing(booth.mine), r: pressing(booth.record), x: pressing(booth.remove),
  };
  effects.rise([booth.lyric.el]);
  setPhase("idle");
  if (dubbed(line)) {
    const here = visit;
    const buffer = await loadBuffer(line);
    if (here !== visit || booth.phase === "recording" || !dubbed(line)) return;
    booth.peaks = peaksOf(buffer.getChannelData(0), 120);
    drawWave(booth.wave, line, booth.peaks, null);
  }
}

function setPhase(phase) {
  booth.phase = phase;
  const recording = phase === "recording";
  const saving = phase === "saving";
  booth.record.replaceChildren(...keyed(recording ? "■ Stop" : saving ? "Saving…" : phase === "opening" ? "Allow the mic…" : dubbed(booth.line) ? "↺ Retake" : "● Record", "R"));
  booth.original.replaceChildren(...keyed(booth.hearing === "original" ? "■ Stop" : "▶ Original", "S", "Space"));
  booth.mine.replaceChildren(...keyed(booth.hearing === "mine" ? "■ Stop" : "▶ My take", "F"));
  const opening = phase === "opening";
  const deleting = phase === "deleting";
  askToRemove(false);
  booth.remove.hidden = !deleting && !dubbed(booth.line);
  booth.remove.disabled = phase !== "idle" || Boolean(booth.correcting);
  booth.record.disabled = saving || deleting || opening || Boolean(booth.correcting);
  booth.original.disabled = recording || saving || deleting || opening;
  booth.mine.disabled = recording || saving || opening || Boolean(booth.correcting) || !dubbed(booth.line);
  $("frame").className = recording ? "live" : "";
  if (phase !== "idle" || booth.hearing || booth.correcting) booth.cleared?.remove();
  if (phase === "idle") {
    booth.lyric.call.replaceChildren(...verdict());
    booth.lyric.draw(0);
    drawWave(booth.wave, booth.line, booth.peaks, null);
  }
}

function verdict() {
  const { line, result } = booth;
  const best = video.scores.get(line.number);
  if (result && dubbed(line)) {
    const { name } = gradeOf(result.score);
    return [
      h("b", { class: `grade ${name.toLowerCase()}` }, `${name} ${result.score}`),
      ...(result.score ? [] : ["No clear voice was heard"]),
      ...(result.gain ? [h("span", { class: "gain" }, `+${result.gain} points`)] : []),
      ...(result.combo > 1 ? [h("span", { class: "combo" }, `Combo ×${result.combo}`)] : []),
      ...(result.best > result.score ? [`Best ${result.best}`] : []),
    ];
  }
  if (!dubbed(line)) return ["Speak when the words light up"];
  return [best === undefined ? "No score yet. Retake to get one." : `Best timing ${best} · ${gradeOf(best).name}`];
}

function nextCombo(line, score, retake) {
  const key = `${video.id}/${line.number}`;
  if (retake || combo.has(key)) return { count: combo.size, commit() {} };
  if (!gradeOf(score).stars) return { count: 0, commit: () => combo.clear() };
  return { count: combo.size + 1, commit: () => combo.add(key) };
}

function celebrate({ score, combo: count, game: state }, cleared) {
  const { stars } = gradeOf(score);
  const { levelled, reached } = showGame(state);
  const { call } = booth.lyric;
  if (call.firstElementChild) effects.pop(call.firstElementChild);
  if (levelled) effects.cheer(`Level ${levelAt(state.points)} · ${rankOf(levelAt(state.points))}`);
  if (reached) effects.cheer(`Daily goal reached · ${DAILY_GOAL} lines`);
  if (cleared) showCleared();
  if (cleared || levelled || reached) effects.burst(booth.board, 120);
  else if (stars > 1) effects.burst(call, 12 * stars);
  if (cleared) effects.play("clear");
  else if (levelled || reached) effects.play("level");
  else if (stars) effects.play("hit", Math.max(1, count));
  else effects.play("miss");
}

function showCleared() {
  const { scene, line } = booth;
  const score = sceneScore(scene);
  const unscored = scene.lines.filter((l) => !video.scores.has(l.number)).length;
  const watch = h("a", { class: "button", href: `#/${video.id}/watch/${line.scene}` }, ...keyed("Watch scene", "W"));
  const following = video.scenes[line.scene + 1];
  const next = following ? h("a", { class: "button pink", href: `#/${video.id}/record/${following.lines[0].number}` }, ...keyed("Next scene", "N")) : null;
  booth.cleared = h("div", { class: "cleared", role: "status" },
    h("b", null, `Scene ${line.scene + 1} clear!`),
    score === null
      ? h("span", null, `${unscored} earlier ${unscored === 1 ? "take has" : "takes have"} no score yet`)
      : h("span", null, starsOf(gradeOf(score).stars), ` Average ${score}`),
    h("p", { class: "call" }, ...verdict()),
    h("div", { class: "row" }, watch, next));
  booth.board.append(booth.cleared);
  effects.pop(booth.cleared);
  keys.w = () => { if (watch.isConnected) watch.click(); };
  keys.n = () => { if (next?.isConnected) next.click(); };
}

function askToRemove(asking) {
  const mine = booth;
  clearTimeout(mine.asking);
  mine.asking = asking ? setTimeout(() => { if (booth === mine) askToRemove(false); }, ASK_MS) : null;
  booth.remove.className = asking ? "danger" : "";
  booth.remove.replaceChildren(...keyed(asking ? "Delete for good?" : booth.phase === "deleting" ? "Deleting…" : "✕ Delete take", "X"));
}

async function removeTake() {
  if (booth.remove.hidden || booth.remove.disabled) return;
  const now = performance.now();
  const unread = now - booth.pressed < READ_MS;
  booth.pressed = now;
  if (!booth.asking) {
    stop();
    $("notice").hidden = true;
    return askToRemove(true);
  }
  if (unread) return;
  const mine = booth;
  const { line, peaks } = mine;
  const kept = takes;
  kept.delete(line.number);
  mine.peaks = [];
  setPhase("deleting");
  try {
    await writeTake(line, { method: "DELETE" });
    kept.delete(line.number);
    mine.result = null;
  } catch (error) {
    kept.add(line.number);
    mine.peaks = peaks;
    if (booth.line === line && booth.phase === "idle") booth.peaks = peaks;
    report(error);
  }
  mine.phase = "idle";
  if (booth.phase === "idle") setPhase("idle");
}

function takeLength(line) {
  return line.end - line.start + TAIL_MS;
}

function setHearing(kind) {
  booth.hearing = kind;
  setPhase("idle");
}

function hearOriginal() {
  const { line, wave } = booth;
  if (booth.original.disabled) return;
  if (booth.hearing === "original") return stop();
  start(Math.max(0, line.start - 200), (position) => {
    if (position >= line.end + 200 || player.hasEnded()) return stop();
    booth.lyric.draw(position);
    drawWave(wave, line, booth.peaks, position);
  }, () => setHearing(null));
  setHearing("original");
}

function hearMine() {
  const { line, wave } = booth;
  if (booth.mine.disabled) return;
  if (booth.hearing === "mine") return stop();
  playDub({ from: Math.max(0, line.start - TAKE_LEAD_MS), to: line.end + TAIL_MS, cast: [line], solo: true }, (position) => {
    booth.lyric.draw(position);
    drawWave(wave, line, booth.peaks, position);
  }, () => setHearing(null));
  setHearing("mine");
}

async function toggleRecord() {
  if (booth.phase === "recording") return booth.finish();
  if (booth.record.disabled) return;
  const here = visit;
  stop();
  setPhase("opening");
  try {
    await voice.openMicrophone();
  } catch (error) {
    if (here !== visit || booth.phase !== "opening") return;
    setPhase("idle");
    return report(error);
  }
  if (here === visit && booth.phase === "opening") recordLine();
}

function recordLine() {
  const { line, wave } = booth;
  const total = takeLength(line);
  const previous = booth.peaks;
  let started = null;
  let reached = 0;
  booth.peaks = [];
  booth.result = null;
  booth.lyric.clearHits();
  effects.stopConfetti();
  const from = Math.max(0, line.start - PREROLL_MS);
  const muteNear = (position) => { if (position >= line.start - MUTE_LEAD_MS) effects.mute(true); };
  muteNear(from);
  const { call, fit, hear, hits } = booth.lyric;
  let shown = "";
  let heardAt = -Infinity;
  const guide = () => {
    if (performance.now() - heardAt < 2 * TICK_MS) hear(reached + line.start);
    const text = reached < 0 ? `${Math.ceil(-reached / COUNT_MS)}` : `${hits.size} / ${fit().length} words`;
    if (text === shown) return;
    shown = text;
    const count = h("b", { class: reached < 0 ? "count" : "", "aria-hidden": "true" }, text);
    call.replaceChildren(count);
    if (reached < 0) effects.pop(count);
  };
  booth.finish = () => {
    if (started === null || reached < 200) {
      notify("too_early");
      return stop();
    }
    const ended = voice.audio().currentTime;
    if (Math.abs((ended - started) * 1000 - reached) > STALL_MS) {
      notify("stalled");
      return stop();
    }
    const samples = voice.finishCapture(started, Math.min(ended, started + total / 1000));
    if (!samples) notify("silent_input");
    booth.saving = samples;
    stop();
    if (samples) saveTake(line, samples, previous);
  };
  start(from, (position) => {
    muteNear(position);
    if (player.isPaused()) {
      notify("paused");
      return stop();
    }
    if (position >= line.start - DUCK_MS) player.silence(true);
    reached = position - line.start;
    if (reached >= 0 && (started === null || reached < SETTLE_MS) && player.isPlaying()) {
      started = voice.audio().currentTime - reached / 1000;
    }
    booth.lyric.draw(position);
    guide();
    drawWave(wave, line, booth.peaks, position);
    if (reached >= total || player.hasEnded()) booth.finish();
  }, () => {
    voice.cancelCapture();
    effects.mute(false);
    if (booth.saving) return;
    booth.peaks = previous;
    setPhase("idle");
  });
  voice.startCapture((peak) => {
    if (peak > HEARD_PEAK) heardAt = performance.now();
    if (started !== null) booth.peaks.push({ at: (voice.audio().currentTime - started) * 1000, peak });
  });
  $("notice").hidden = true;
  setPhase("recording");
}

function cancelRecording(code) {
  const busy = booth?.phase === "recording" || booth?.phase === "opening";
  stop();
  if (!busy) return;
  setPhase("idle");
  notify(code);
}

function writeTake(line, options, query = "") {
  const path = `/api/videos/${video.id}/takes/${line.number}${query}`;
  const written = takeSaved.then(() => api(path, options));
  takeSaved = written.catch(() => {});
  return written;
}

async function saveTake(line, samples, previous) {
  const mine = booth;
  const dub = { takes, buffers };
  const { scores } = video;
  let won = null;
  let cleared = false;
  setPhase("saving");
  try {
    const score = scoreTake(samples, voice.audio().sampleRate, line, line.words, mine.lyric.fit());
    const streak = nextCombo(line, score, dub.takes.has(line.number));
    const saved = await writeTake(line, { method: "PUT", body: voice.encodeWav(samples) }, `?score=${score}&combo=${streak.count}`);
    streak.commit();
    won = { ...saved, score, combo: streak.count };
    cleared = !dub.takes.has(line.number) && mine.scene.lines.every((l) => l === line || dub.takes.has(l.number));
    dub.takes.add(line.number);
    scores.set(line.number, saved.best);
    mine.result = won;
    const buffer = voice.audio().createBuffer(1, samples.length, voice.audio().sampleRate);
    buffer.copyToChannel(samples, 0);
    dub.buffers.set(line.number, buffer);
    mine.peaks = peaksOf(samples, 120);
  } catch (error) {
    mine.peaks = previous;
    report(error);
  }
  mine.saving = null;
  mine.phase = "idle";
  if (booth !== mine || dub.takes !== takes || $("stage").hidden || !mine.board.isConnected) {
    if (won) showGame(won.game);
    if (dub.takes === takes && booth.phase === "idle") setPhase("idle");
    return;
  }
  setPhase("idle");
  if (won) celebrate(won, cleared);
}

function watchScreen(index) {
  const scene = video.scenes[index];
  header("watch", scene ? index : undefined);
  const from = scene ? Math.max(0, scene.lines[0].start - LEAD_MS) : 0;
  const to = scene ? Math.min(video.duration, scene.lines.at(-1).end + LEAD_MS) : video.duration;
  const range = scene ? scene.lines : lines;
  let at = from;
  let playing = false;
  const toggle = h("button", { type: "button", class: "pink" });
  const time = h("span", { class: "time" });
  const seek = h("input", { type: "range", min: from, max: to, value: from, step: 100, "aria-label": "Position" });
  const caption = h("p", { class: "caption" });
  const speaker = h("span", { class: "speaker" });
  const draw = (position) => {
    at = Math.min(to, Math.max(from, position));
    const line = range.findLast((l) => at >= l.start && at < l.end);
    seek.value = at;
    seek.style.setProperty("--fill", `${(100 * (at - from)) / (to - from)}%`);
    time.textContent = `${clock(at - from)} / ${clock(to - from)}`;
    caption.textContent = line ? line.text : "";
    speaker.textContent = line ? (dubbed(line) ? "You" : "Original") : "";
    speaker.className = line && dubbed(line) ? "speaker you" : "speaker";
  };
  const label = () => { toggle.replaceChildren(...keyed(playing ? "❚❚ Pause" : "▶ Play", "S", "Space")); };
  const play = async (position) => {
    stop();
    playing = true;
    label();
    await playDub({ from: position, to, cast: lines, solo: false }, draw, () => {
      playing = false;
      label();
      if (at >= to - 200 || player.hasEnded()) draw(from);
    });
  };
  toggle.onclick = () => { if (playing) stop(); else play(at); };
  seek.oninput = () => {
    const target = Number(seek.value);
    stop();
    draw(target);
  };
  seek.onchange = () => play(at);
  const other = scene
    ? h("a", { class: "button gold", href: `#/${video.id}/watch` }, ...keyed("Whole video", "W"))
    : h("a", { class: "button gold", href: `#/${video.id}/watch/${recordingLine().scene}` }, ...keyed(`Scene ${recordingLine().scene + 1} only`, "W"));
  const done = range.filter(dubbed).length;
  controls.replaceChildren(
    h("p", { class: "where" }, scene ? `Scene ${index + 1} of ${video.scenes.length}` : "Whole video", h("b", null, `${done} / ${range.length} lines in your voice`)),
    h("div", { class: "nowplaying" }, speaker, caption),
    seek,
    h("div", { class: "row between" },
      toggle,
      time,
      other));
  keys = { ...tabKeys(), s: () => toggle.click(), " ": () => toggle.click(), w: () => other.click() };
  draw(from);
  label();
}

async function openVideo(id, here, onStage) {
  if (onStage && video?.id === id && dubs.has(id)) return;
  await Promise.all([placeSaved, takeSaved]);
  const loaded = await api(`/api/videos/${id}`);
  if (here !== visit) return;
  video = loaded;
  video.scores = new Map(Object.entries(loaded.scores).map(([line, score]) => [Number(line), score]));
  lines = video.scenes.flatMap((scene) => scene.lines);
  video.scenes.forEach((scene, index) => scene.lines.forEach((line) => { line.scene = index; }));
  lines.forEach((line, number) => { line.number = number; });
  if (!dubs.has(id)) dubs.set(id, { takes: new Set(), buffers: new Map() });
  ({ takes, buffers } = dubs.get(id));
  takes.clear();
  buffers.clear();
  video.takes.forEach((number) => takes.add(number));
  loadWave(loaded);
}

async function loadWave({ id, duration, wave: saved }) {
  if (waveJob && waveJob.id !== id) dropWaveJob();
  if (waves.has(id)) return;
  const job = new AbortController();
  waveJob = { id, control: job };
  waves.set(id, null);
  try {
    const wave = saved ? await savedWave(id) : await makeWave(id, duration, job.signal);
    if (job.signal.aborted) return;
    waves.set(id, wave);
  } catch (error) {
    if (job.signal.aborted) return;
    waves.set(id, false);
    console.warn(error);
    notify("wave_failed");
  }
  if (video.id === id && booth?.phase === "idle") setPhase("idle");
}

async function savedWave(id) {
  const response = await reach(`/api/videos/${id}/wave`);
  if (!response.ok) throw new Error("wave_failed");
  return new Uint8Array(await response.arrayBuffer());
}

async function makeWave(id, duration, signal) {
  await quiet(signal);
  const response = await reach(`/api/videos/${id}/audio`, { method: "POST", headers: { "Content-Type": "application/json" }, body: "{}", signal });
  if (response.status === 409) return savedWave(id);
  if (!response.ok) throw new Error((await response.json()).error);
  const audio = await response.arrayBuffer();
  const wave = await waveOf(audio, duration, () => quiet(signal)).catch(async (error) => {
    if (!signal.aborted) await reach(`/api/videos/${id}/audio`, { method: "DELETE" });
    throw error;
  });
  await api(`/api/videos/${id}/wave`, { method: "PUT", body: wave });
  return wave;
}

async function quiet(signal) {
  while (activity || (booth && booth.phase !== "idle")) await new Promise((resolve) => setTimeout(resolve, 200));
  signal.throwIfAborted();
}

async function route() {
  visit += 1;
  const here = visit;
  cancelRecording("left");
  const [, id, page, index] = location.hash.split("/");
  keys = id ? tabKeys() : {};
  const onStage = page === "record" || page === "watch";
  if (!id || !game) loadGame().catch(report);
  const loading = (text) => h("p", { class: "where" }, text);
  if (onStage) controls.replaceChildren(loading("Loading the player…"));
  else if (!$("stage").hidden) screen.replaceChildren(loading("Loading…"));
  $("stage").hidden = !onStage;
  screen.hidden = onStage;
  $("frame").className = "";
  try {
    if (id) await openVideo(id, here, onStage);
  } catch (error) {
    if (here !== visit) return;
    report(error);
    return location.replace("#/");
  }
  if (here !== visit) return;
  try {
    if (!id) return await homeScreen(here);
    if (!onStage) {
      player.warmUp(video);
      return scenesScreen();
    }
    player.show(video);
    if (page === "record") await recordScreen(lines[index] ?? nextLine());
    else watchScreen(index === undefined ? null : Number(index));
  } catch (error) {
    if (here === visit) report(error);
  }
}

player.listen({
  error(code) {
    stop();
    notify(code);
  },
});

addEventListener("hashchange", route);
function keyName({ key, code }) {
  if (/^[a-z]$/i.test(key)) return key.toLowerCase();
  if (code === "Backquote") return "`";
  return code.startsWith("Key") ? code[3].toLowerCase() : key;
}

addEventListener("keydown", (event) => {
  const action = keys[keyName(event)];
  const typing = event.target.matches("input[type='text'], select") || (event.key === " " && event.target.matches("button, a"));
  if (!action || typing || event.ctrlKey || event.metaKey || event.altKey) return;
  event.preventDefault();
  if (!event.repeat) action();
});
addEventListener("click", (event) => {
  const pressed = event.composedPath().find((element) => element.matches?.("button, a"));
  if (!pressed || pressed.hidden) return;
  effects.press(pressed);
  effects.play(pressed === booth?.record ? "record" : pressed.matches("a") ? "move" : "press");
});
addEventListener("click", ({ detail }) => {
  if (detail && document.activeElement.matches("button, a")) document.activeElement.blur();
});
addEventListener("keydown", ({ key }) => { tabbing = key === "Tab"; });
for (const other of ["keyup", "pointerdown"]) addEventListener(other, () => { tabbing = false; });
addEventListener("blur", () => setTimeout(() => {
  if (!tabbing && document.activeElement.matches("#frame iframe")) document.activeElement.blur();
}));
document.addEventListener("visibilitychange", () => { if (document.hidden) cancelRecording("hidden"); });
route();

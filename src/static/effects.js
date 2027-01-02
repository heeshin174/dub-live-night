import { audio } from "./voice.js";

const VOLUME = 0.35;
const COLORS = ["#ff4d9a", "#35e0ff", "#ffd35c", "#45e07f"];
const CONFETTI_MS = 1500;
const GRAVITY = 0.0016;
const CHEER_MS = 2200;
const LOWEST_COMBO_HZ = 523;
const COMBO_STEPS = [0, 2, 4, 7, 9, 12, 14, 16, 19, 21, 24];
const calm = matchMedia("(prefers-reduced-motion: reduce)");

let speaker = null;
let confetti = null;
let cheers = Promise.resolve();

function output() {
  if (!speaker) {
    speaker = new GainNode(audio(), { gain: VOLUME });
    speaker.connect(audio().destination);
  }
  return speaker;
}

export function mute(muted) {
  output().gain.value = muted ? 0 : VOLUME;
}

function tone(from, to, after, length, type = "triangle", level = 0.5) {
  const begin = audio().currentTime + after;
  const gain = new GainNode(audio(), { gain: 0 });
  gain.gain.setValueAtTime(level, begin);
  gain.gain.exponentialRampToValueAtTime(0.001, begin + length);
  const wave = new OscillatorNode(audio(), { type, frequency: from });
  wave.frequency.setValueAtTime(from, begin);
  wave.frequency.exponentialRampToValueAtTime(to, begin + length);
  wave.connect(gain).connect(output());
  wave.start(begin);
  wave.stop(begin + length);
}

function melody(notes, gap, length) {
  notes.forEach((note, i) => tone(note, note, i * gap, length, "square", 0.25));
}

const SOUNDS = {
  press: () => tone(520, 320, 0, 0.07),
  move: () => tone(380, 620, 0, 0.08),
  record: () => {
    tone(440, 440, 0, 0.06);
    tone(880, 880, 0.06, 0.08);
  },
  hit: (combo) => {
    const root = LOWEST_COMBO_HZ * 2 ** (COMBO_STEPS[Math.min(combo - 1, COMBO_STEPS.length - 1)] / 12);
    melody([root, root * 1.25, root * 1.5], 0.06, 0.18);
  },
  miss: () => tone(240, 110, 0, 0.3),
  clear: () => melody([523, 659, 784, 1047, 784, 1047], 0.1, 0.25),
  level: () => melody([392, 523, 659, 784, 1047, 1319], 0.08, 0.3),
};

export function play(name, ...details) {
  audio().resume();
  SOUNDS[name](...details);
}

export function press(element) {
  if (!calm.matches) element.animate([{ transform: "scale(.93)" }, { transform: "scale(1.03)", offset: 0.6 }, { transform: "none" }], 180);
}

export function rise(elements) {
  if (calm.matches) return;
  elements.forEach((element, i) => element.animate(
    [{ opacity: 0, transform: "translateY(16px)" }, { opacity: 1, transform: "none" }],
    { duration: 260, delay: i * 35, easing: "ease-out", fill: "backwards" }));
}

export function pop(element) {
  if (!calm.matches) element.animate([{ opacity: 0, transform: "scale(2)" }, { opacity: 1, transform: "scale(.92)", offset: 0.6 }, { transform: "none" }], { duration: 320, easing: "ease-out" });
}

export function stopConfetti() {
  confetti?.remove();
  confetti = null;
}

export function burst(element, count) {
  stopConfetti();
  if (calm.matches) return;
  const sheet = document.createElement("canvas");
  sheet.className = "confetti";
  sheet.width = innerWidth;
  sheet.height = innerHeight;
  const pen = sheet.getContext("2d");
  const box = element.getBoundingClientRect();
  const pieces = Array.from({ length: count }, (_, i) => ({
    x: box.left + box.width / 2,
    y: box.top + box.height / 2,
    across: (Math.random() - 0.5) * 1.1,
    up: 0.2 + Math.random() * 0.6,
    size: 5 + Math.random() * 6,
    color: COLORS[i % COLORS.length],
  }));
  confetti = sheet;
  document.body.append(sheet);
  let since = null;
  const draw = (now) => {
    if (confetti !== sheet) return;
    since ??= now;
    const age = now - since;
    if (age > CONFETTI_MS) return stopConfetti();
    pen.clearRect(0, 0, sheet.width, sheet.height);
    pen.globalAlpha = 1 - age / CONFETTI_MS;
    for (const { x, y, across, up, size, color } of pieces) {
      pen.fillStyle = color;
      pen.fillRect(x + across * age, y - up * age + (GRAVITY * age * age) / 2, size, size * 0.6);
    }
    requestAnimationFrame(draw);
  };
  requestAnimationFrame(draw);
}

export function cheer(text) {
  cheers = cheers.then(() => new Promise((resolve) => {
    const banner = document.getElementById("cheer");
    banner.textContent = text;
    pop(banner);
    setTimeout(() => {
      banner.textContent = "";
      resolve();
    }, CHEER_MS);
  }));
}

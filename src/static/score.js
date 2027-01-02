import { STEP_MS } from "./wave.js";

const VOICE_FLOOR = 0.004;
const VOICE_SHARE = 0.12;
const LEAST_CONTRAST = 3;
const BRIDGE_FRAMES = 8;
const SLACK_FRAMES = 5;
const LATEST_LAG_FRAMES = 10;
const EDGE_LIMIT_MS = 900;

const GRADES = [
  { least: 90, name: "Perfect", stars: 3 },
  { least: 75, name: "Great", stars: 2 },
  { least: 50, name: "Good", stars: 1 },
  { least: 0, name: "Miss", stars: 0 },
];

export function gradeOf(score) {
  return GRADES.find(({ least }) => score >= least);
}

function loudness(samples, rate) {
  const size = Math.round((rate * STEP_MS) / 1000);
  return Array.from({ length: Math.floor(samples.length / size) }, (_, i) => {
    let sum = 0;
    for (let j = i * size; j < (i + 1) * size; j += 1) sum += samples[j] * samples[j];
    return Math.sqrt(sum / size);
  });
}

function bridge(frames) {
  let last = -Infinity;
  frames.forEach((on, i) => {
    if (!on) return;
    if (i - last <= BRIDGE_FRAMES) frames.fill(true, last + 1, i);
    last = i;
  });
  return frames;
}

function voicedFrames(samples, rate) {
  const levels = loudness(samples, rate);
  const sorted = levels.toSorted((a, b) => a - b);
  const quiet = sorted[Math.floor(sorted.length * 0.05)] ?? 0;
  const loud = sorted[Math.floor(sorted.length * 0.95)] ?? 0;
  if (loud < VOICE_FLOOR || loud < quiet * LEAST_CONTRAST) return levels.map(() => false);
  const least = Math.max(VOICE_FLOOR, quiet + VOICE_SHARE * (loud - quiet));
  return bridge(levels.map((level) => level >= least));
}

function spokenFrames(line, words, count) {
  const frames = Array(count).fill(false);
  for (const { start, end } of words.length ? words : [line]) {
    frames.fill(true, Math.max(0, Math.floor((start - line.start) / STEP_MS)), Math.max(0, Math.ceil((end - line.start) / STEP_MS)));
  }
  return bridge(frames);
}

function covered(frames, by, lag) {
  let total = 0;
  let met = 0;
  frames.forEach((on, i) => {
    if (!on) return;
    total += 1;
    for (let j = i + lag - SLACK_FRAMES; j <= i + lag + SLACK_FRAMES; j += 1) {
      if (by[j]) {
        met += 1;
        return;
      }
    }
  });
  return met / total;
}

function edge(frames) {
  return Math.max(0, 1 - (Math.abs(frames) * STEP_MS) / EDGE_LIMIT_MS);
}

export function scoreTake(samples, rate, line, ...timings) {
  const voice = voicedFrames(samples, rate);
  if (!voice.includes(true)) return 0;
  return Math.max(...timings.map((words) => match(voice, line, words)));
}

function match(voice, line, words) {
  const spoken = spokenFrames(line, words, Math.ceil((line.end - line.start) / STEP_MS));
  let best = 0;
  for (let lag = 0; lag <= LATEST_LAG_FRAMES; lag += 1) {
    const hit = covered(spoken, voice, lag);
    const clean = covered(voice, spoken, -lag);
    const overlap = hit + clean ? (2 * hit * clean) / (hit + clean) : 0;
    const start = edge(voice.indexOf(true) - lag - spoken.indexOf(true));
    const end = edge(voice.lastIndexOf(true) - lag - spoken.lastIndexOf(true));
    best = Math.max(best, overlap * (0.6 + 0.2 * start + 0.2 * end));
  }
  return Math.round(100 * best);
}

export const STEP_MS = 20;
const RATE = 8000;
const DECODER_DELAY_S = 0.097;

function boxes(view, from, to) {
  const found = [];
  for (let at = from; at + 8 <= to;) {
    const size = view.getUint32(at);
    const type = String.fromCharCode(...new Uint8Array(view.buffer, at + 4, 4));
    if (size < 8 || at + size > to) throw new Error("wave_failed");
    found.push({ type, start: at, body: at + 8, end: at + size });
    at += size;
  }
  return found;
}

function inside(view, box, ...path) {
  return path.reduce((parent, type) => {
    const child = boxes(view, parent.body, parent.end).find((b) => b.type === type);
    if (!child) throw new Error("wave_failed");
    return child;
  }, box);
}

function startOf(view, moof) {
  const { body } = inside(view, moof, "traf", "tfdt");
  return view.getUint8(body) === 1 ? Number(view.getBigUint64(body + 4)) : view.getUint32(body + 4);
}

export async function waveOf(file, duration, turn) {
  const view = new DataView(file);
  const top = boxes(view, 0, file.byteLength);
  const moov = top.find((b) => b.type === "moov");
  const fragments = top.filter((b) => b.type === "moof");
  if (!moov || !fragments.length) throw new Error("wave_failed");
  const header = inside(view, moov, "trak", "mdia", "mdhd").body;
  const timescale = view.getUint32(header + (view.getUint8(header) === 1 ? 20 : 12));
  const context = new OfflineAudioContext(1, 1, RATE);
  const wave = new Uint8Array(Math.ceil(duration / STEP_MS));
  const size = (RATE * STEP_MS) / 1000;
  for (let i = 0; i < fragments.length; i += 1) {
    await turn();
    const end = fragments[i + 1]?.start ?? file.byteLength;
    const piece = await new Blob([file.slice(0, moov.end), file.slice(fragments[i].start, end)]).arrayBuffer();
    const samples = (await context.decodeAudioData(piece)).getChannelData(0);
    const first = Math.round((startOf(view, fragments[i]) / timescale - DECODER_DELAY_S) * RATE);
    samples.forEach((value, j) => {
      const slot = Math.floor((first + j) / size);
      const level = Math.min(255, Math.round(Math.abs(value) * 255));
      if (level > wave[slot]) wave[slot] = level;
    });
  }
  return wave;
}

const LOUD_SHARE = 0.2;
const FADED_SHARE = 0.25;
const REACH_FRAMES = 10;
const AFTER_SOUND_MS = 40;
const SHORTEST_WORD_MS = 100;

export function fitWords(words, wave) {
  if (!words.length) return words;
  const frames = (word) => [Math.floor(word.start / STEP_MS), Math.ceil(word.end / STEP_MS)];
  const first = frames(words[0])[0];
  const last = frames(words.at(-1))[1];
  const loud = LOUD_SHARE * Math.max(0, ...wave.subarray(first, last));
  if (!loud) return words;
  const level = (frame) => wave[frame] ?? 0;
  let previousEnd = -Infinity;
  return words.map((word) => {
    let [a, b] = frames(word);
    if (level(a) < loud) {
      const reach = Math.min(a + REACH_FRAMES, b);
      let onset = a;
      while (onset < reach && level(onset) < loud) onset += 1;
      if (onset < reach) {
        while (onset > a && level(onset - 1) >= loud / 2) onset -= 1;
        a = onset;
      }
    } else {
      let k = a;
      while (k > a - REACH_FRAMES && level(k - 1) >= loud) k -= 1;
      if (k > a - REACH_FRAMES) a = k;
    }
    const faded = Math.max(loud, FADED_SHARE * Math.max(0, ...wave.subarray(a, b)));
    let end = b;
    while (end > a + 1 && level(end - 1) < faded) end -= 1;
    const start = Math.max(previousEnd, Math.min(a * STEP_MS, word.end - STEP_MS), word.start - REACH_FRAMES * STEP_MS);
    const sound = Math.min(word.end, end * STEP_MS + AFTER_SOUND_MS);
    const fitted = { ...word, start, end: Math.max(start + STEP_MS, sound, Math.min(word.end, start + SHORTEST_WORD_MS)) };
    previousEnd = fitted.end;
    return fitted;
  });
}

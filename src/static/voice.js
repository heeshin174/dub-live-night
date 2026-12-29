let context = null;

export function audio() {
  context ??= new AudioContext();
  return context;
}

let microphone = null;
let chunks = null;
let onLevel = () => {};

export async function openMicrophone() {
  await audio().resume();
  if (microphone) return;
  if (!navigator.mediaDevices) throw new Error("insecure_page");
  await audio().audioWorklet.addModule("capture.js");
  const stream = await navigator.mediaDevices.getUserMedia({ audio: { channelCount: 1 } });
  microphone = new MediaStreamAudioSourceNode(audio(), { mediaStream: stream });
  stream.getAudioTracks()[0].addEventListener("ended", () => { microphone = null; });
  const capture = new AudioWorkletNode(audio(), "capture", { numberOfOutputs: 0, channelCount: 1, channelCountMode: "explicit" });
  capture.port.onmessage = ({ data }) => {
    if (!chunks) return;
    chunks.push(data);
    onLevel(data.samples.reduce((peak, value) => Math.max(peak, Math.abs(value)), 0));
  };
  microphone.connect(capture);
}

export function startCapture(listener) {
  chunks = [];
  onLevel = listener;
}

export function cancelCapture() {
  chunks = null;
}

export function finishCapture(startTime, endTime) {
  const first = Math.round(startTime * audio().sampleRate);
  const samples = new Float32Array(Math.max(0, Math.round(endTime * audio().sampleRate) - first));
  let heard = 0;
  for (const chunk of chunks) {
    chunk.samples.forEach((value, i) => {
      const at = chunk.frame + i - first;
      if (at < 0 || at >= samples.length) return;
      samples[at] = value;
      heard += 1;
    });
  }
  chunks = null;
  return heard > samples.length / 2 ? samples : null;
}

export function encodeWav(samples) {
  const step = Math.max(1, Math.floor(audio().sampleRate / 22050));
  const rate = Math.round(audio().sampleRate / step);
  const count = Math.floor(samples.length / step);
  const view = new DataView(new ArrayBuffer(44 + count * 2));
  const text = (at, value) => [...value].forEach((c, i) => view.setUint8(at + i, c.charCodeAt(0)));
  text(0, "RIFF");
  view.setUint32(4, 36 + count * 2, true);
  text(8, "WAVEfmt ");
  view.setUint32(16, 16, true);
  view.setUint16(20, 1, true);
  view.setUint16(22, 1, true);
  view.setUint32(24, rate, true);
  view.setUint32(28, rate * 2, true);
  view.setUint16(32, 2, true);
  view.setUint16(34, 16, true);
  text(36, "data");
  view.setUint32(40, count * 2, true);
  for (let i = 0; i < count; i += 1) {
    let sum = 0;
    for (let j = 0; j < step; j += 1) sum += samples[i * step + j];
    view.setInt16(44 + i * 2, Math.round(Math.max(-1, Math.min(1, sum / step)) * 32767), true);
  }
  return view.buffer;
}

export function playTake(buffer, offset) {
  const source = new AudioBufferSourceNode(audio(), { buffer });
  source.connect(audio().destination);
  source.start(audio().currentTime + Math.max(0, -offset), Math.max(0, offset));
  return source;
}

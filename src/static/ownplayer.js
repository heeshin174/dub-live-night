const ENDED = 0;
const PLAYING = 1;
const PAUSED = 2;
const LOADING = 3;

export function ownPlayer(element, onError) {
  const playVideo = () => {
    element.play().catch((error) => { if (error.name !== "AbortError") onError("file_failed"); });
  };
  return {
    getCurrentTime: () => element.currentTime,
    getPlayerState() {
      if (element.ended) return ENDED;
      if (element.paused) return PAUSED;
      return element.seeking || element.readyState < HTMLMediaElement.HAVE_FUTURE_DATA ? LOADING : PLAYING;
    },
    mute() { element.muted = true; },
    unMute() { element.muted = false; },
    seekTo(seconds) { element.currentTime = seconds; },
    playVideo,
    loadVideoById({ startSeconds }) {
      element.currentTime = startSeconds;
      playVideo();
    },
    pauseVideo() { element.pause(); },
  };
}

export async function checkPlayable(file) {
  const element = document.createElement("video");
  const source = URL.createObjectURL(file);
  try {
    await new Promise((resolve, reject) => {
      element.onloadeddata = resolve;
      element.onerror = reject;
      element.preload = "auto";
      element.muted = true;
      element.src = source;
    });
    if (!element.videoWidth) throw new Error("file_unplayable");
  } catch {
    throw new Error("file_unplayable");
  } finally {
    element.removeAttribute("src");
    element.load();
    URL.revokeObjectURL(source);
  }
}

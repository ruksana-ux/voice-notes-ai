"use client";

/**
 * Small singleton audio controller used for cross-meeting proof playback.
 * Only one proof clip plays at a time; the main WaveSurfer instance is separate.
 */
let sharedAudio: HTMLAudioElement | null = null;

export function stopSharedAudio(): void {
  if (sharedAudio) {
    try {
      sharedAudio.pause();
    } catch {
      // ignore
    }
    sharedAudio = null;
  }
}

export function playAudioAt(url: string, seconds: number): Promise<void> {
  return new Promise((resolve, reject) => {
    stopSharedAudio();
    const audio = new Audio(url);
    sharedAudio = audio;
    let settled = false;

    const finish = (ok: boolean, error?: unknown) => {
      if (settled) return;
      settled = true;
      if (ok) resolve();
      else reject(error instanceof Error ? error : new Error("Unable to play audio"));
    };

    audio.addEventListener(
      "error",
      () => finish(false, new Error("Unable to load audio proof")),
      { once: true },
    );
    audio.addEventListener(
      "ended",
      () => {
        if (sharedAudio === audio) sharedAudio = null;
      },
      { once: true },
    );

    const startPlayback = () => {
      try {
        audio.currentTime = Math.max(0, seconds);
      } catch {
        // Some browsers reject seeking before metadata; playback still starts.
      }
      audio
        .play()
        .then(() => finish(true))
        .catch((error) => finish(false, error));
    };

    if (audio.readyState >= 1) {
      startPlayback();
    } else {
      audio.addEventListener("loadedmetadata", startPlayback, { once: true });
      audio.load();
    }
  });
}

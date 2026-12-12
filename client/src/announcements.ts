import { createBufferManager } from "audiogame-utils/buffers";
import { createSpeech, MODE_ARIA, MODE_TTS, type SpeechVoice } from "audiogame-utils/speech";
import type { StorageInstance } from "audiogame-utils/storage";
import { createMessageHistoryView } from "./messageHistoryView";

export type MessageCategory = "public" | "private" | "system";
export type ReviewDirection = "previous" | "next" | "first" | "last";
export type AnnouncementOutput = typeof MODE_ARIA | typeof MODE_TTS;
/** Built-in speech levels from 0 to 1. Rate and pitch are normal at 0.5. */
type SpeechLevel = "rate" | "pitch" | "volume";
export type SpeechSettings = ReturnType<typeof createAnnouncements>["speechSettings"];

const BUFFERED_SPEECH_WINDOW_MS = 16;

function cleanText(text: string): string {
  return text.replace(/\s+/g, " ").trim();
}

/**
 * Buffered messages and immediate feedback share one visual status and speech backend.
 * Speech goes to the screen reader unless the player saved built-in speech in `storage`.
 */
export function createAnnouncements(options: { status: HTMLElement; history: HTMLElement; storage: StorageInstance }) {
  const { status, history, storage } = options;
  const supported = typeof SpeechSynthesisUtterance === "function"
    && typeof window.speechSynthesis?.speak === "function"
    && typeof window.speechSynthesis.cancel === "function"
    && typeof window.speechSynthesis.getVoices === "function";
  let voices: SpeechVoice[] = [];
  // Each tab must stop the output that owns its queue, even if another tab
  // has since saved a different preference for the next visit.
  let preferredOutput: AnnouncementOutput = storage.get("speechMode") === MODE_TTS ? MODE_TTS : MODE_ARIA;
  let refused = false;
  let availabilityChanged: (() => void) | undefined;
  const backend = createSpeech({
    defaultMode: MODE_ARIA,
    idPrefix: "chgrid-speech",
    // Browsers can start with no voices. Use the default mode without overwriting
    // the player's choice while waiting for voiceschanged.
    storage: {
      ...storage,
      get<T>(key: string, fallback?: T) {
        if (key !== "speechMode") return storage.get(key, fallback);
        return preferredOutput === MODE_TTS && !refused && voices.length ? MODE_TTS as T : fallback;
      },
    },
  });
  const pendingSpeech: string[] = [];
  let speechTimer: number | undefined;

  function clearBufferedSpeech(): void {
    window.clearTimeout(speechTimer);
    speechTimer = undefined;
    pendingSpeech.length = 0;
  }

  function stopOutput() {
    try {
      backend.stop();
    } catch (error) {
      // A browser that refuses cancellation must not prevent logout or a mode change.
      if (backend.getMode() !== MODE_TTS) throw error;
    }
  }

  function stopSpeech() {
    clearBufferedSpeech();
    stopOutput();
  }

  function fallBackToScreenReader() {
    stopOutput();
    refused = true;
    availabilityChanged?.();
  }

  function refreshVoices() {
    if (!supported) return;
    let next: SpeechVoice[];
    try {
      next = backend.getVoices();
    } catch {
      next = [];
    }
    if (!refused && preferredOutput === MODE_TTS && Boolean(voices.length) !== Boolean(next.length)) stopOutput();
    voices = next;
    availabilityChanged?.();
  }
  refreshVoices();
  if (supported && typeof window.speechSynthesis.addEventListener === "function") backend.onVoicesChanged(refreshVoices);

  function speakNow(text: string, interrupt: boolean, fallback = text): void {
    // An interruption would immediately cancel a queued utterance. Keep the
    // batch for polite ARIA delivery only if speech synthesis fails.
    const pending = interrupt ? pendingSpeech.join(" ") : "";
    if (interrupt) clearBufferedSpeech();
    if (backend.getMode() === MODE_TTS) {
      try {
        backend.speak(text, interrupt);
        return;
      } catch {
        fallBackToScreenReader();
      }
    }
    if (pending) backend.speak(pending, false);
    backend.speak(fallback, interrupt);
  }

  function flushBufferedSpeech(): void {
    const text = pendingSpeech.join(" ");
    clearBufferedSpeech();
    if (text) speakNow(text, false);
  }

  const speech = {
    ...backend,
    speak(text: string, interrupt = true) {
      status.textContent = text;
      if (interrupt) {
        speakNow(text, true);
        return;
      }
      // Start the window at the first line so a busy stream can't keep postponing it.
      pendingSpeech.push(text);
      speechTimer ??= window.setTimeout(flushBufferedSpeech, BUFFERED_SPEECH_WINDOW_MS);
    },
  };
  const manager = createBufferManager({ speech });
  const all = manager.createBuffer("All", { maxItems: 10_000 });
  const categories = {
    public: manager.createBuffer("Public", { maxItems: 10_000 }),
    private: manager.createBuffer("Private", { maxItems: 10_000 }),
    system: manager.createBuffer("System", { maxItems: 10_000 }),
  };
  status.removeAttribute("role");
  status.removeAttribute("aria-live");
  const historyView = createMessageHistoryView(history, manager);
  const levels = {
    rate: [backend.getRate, backend.setRate],
    pitch: [backend.getPitch, backend.setPitch],
    volume: [backend.getVolume, backend.setVolume],
  } satisfies Record<SpeechLevel, [() => number, (value: number) => void]>;

  return {
    manager,
    stopSpeech,
    /** Announcement output preferences, saved in the storage passed to `createAnnouncements`. */
    speechSettings: {
      /** Whether this browser can speak through speech synthesis. */
      supported,
      getPreferredOutput: () => preferredOutput,
      getOutput: backend.getMode,
      /** Native controls already announce themselves to screen readers. */
      confirm(text: string) {
        if (backend.getMode() === MODE_TTS) speakNow(text, true, "Using screen reader.");
      },
      /** Stops and discards the old output's speech, then switches. Ignores unavailable built-in speech. */
      setOutput(mode: AnnouncementOutput) {
        if (mode === MODE_TTS && !voices.length) return;
        if (!refused && mode === preferredOutput) return;
        stopSpeech();
        backend.setMode(mode);
        preferredOutput = mode;
        refused = false;
      },
      refreshVoices,
      getVoices: () => voices,
      // Settings matches the ID against the cached list. getVoice() would query
      // the browser again, even during recovery from a failed voice lookup.
      getVoiceId: () => storage.get<string>("speechVoice", ""),
      /** Saves a voice, or returns to the browser default voice for an empty string. */
      setVoiceId(id: string) {
        if (id) backend.setVoice(id);
        else storage.remove("speechVoice");
      },
      getLevel: (level: SpeechLevel) => levels[level][0](),
      setLevel: (level: SpeechLevel, value: number) => levels[level][1](value),
      onAvailabilityChange(handler: () => void) {
        availabilityChanged = handler;
      },
      /** Call from a user gesture so a browser that requires one allows restored built-in speech. */
      prime() {
        if (!supported || refused || preferredOutput !== MODE_TTS) return;
        try {
          backend.primeTts();
        } catch {
          fallBackToScreenReader();
        }
        if (!voices.length) refreshVoices();
      },
    },
    announce(text: string, category: MessageCategory = "system") {
      text = cleanText(text);
      if (!text) return;
      const item = manager.addItem(all, text, { silent: true });
      manager.addItem(categories[category], item, { silent: true });
      speech.speak(text, false);
      if (manager.current !== all && manager.current !== categories[category]) return;
      historyView.render();
    },
    feedback(text: string, interrupt = true) {
      text = cleanText(text);
      if (text) speech.speak(text, interrupt);
    },
    review(direction: ReviewDirection) {
      const actions = {
        previous: () => manager.previousBufferItem(),
        next: () => manager.nextBufferItem(),
        first: () => manager.firstBufferItem(),
        last: () => manager.lastBufferItem(),
      };
      actions[direction]();
      historyView.renderCurrent();
    },
    selectBuffer(direction: ReviewDirection) {
      const actions = {
        previous: () => manager.previousBuffer(),
        next: () => manager.nextBuffer(),
        first: () => manager.firstBuffer(),
        last: () => manager.lastBuffer(),
      };
      actions[direction]();
      historyView.renderCurrent();
    },
    reset() {
      stopSpeech();
      for (const buffer of manager.buffers) manager.clearBuffer(buffer);
      manager.firstBuffer({ silent: true });
      status.textContent = "";
      historyView.reset();
    },
  };
}

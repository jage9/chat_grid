import { createBufferManager } from "audiogame-utils/buffers";
import { createSpeech, MODE_ARIA } from "audiogame-utils/speech";
import { createStorage } from "audiogame-utils/storage";
import { createLiveRegions } from "./liveRegions";
import { createMessageHistoryView } from "./messageHistoryView";

export type MessageCategory = "public" | "private" | "system";
export type ReviewDirection = "previous" | "next" | "first" | "last";

const BUFFERED_SPEECH_WINDOW_MS = 16;

function cleanText(text: string): string {
  return text.replace(/\s+/g, " ").trim();
}

/** Buffered messages and immediate feedback share one visual status and speech backend. */
export function createAnnouncements(options: { status: HTMLElement; history: HTMLElement }) {
  const { status, history } = options;
  const backend = createSpeech({
    storage: createStorage("chgrid-announcements"),
    defaultMode: MODE_ARIA,
    idPrefix: "chgrid-speech",
  });
  backend.setMode(MODE_ARIA);
  // The app's own regions hold each line long enough to be read; see liveRegions.
  const output = createLiveRegions("chgrid-speech");
  const pendingSpeech: string[] = [];
  let speechTimer: number | undefined;

  function clearBufferedSpeech(): void {
    window.clearTimeout(speechTimer);
    speechTimer = undefined;
    pendingSpeech.length = 0;
  }

  function flushBufferedSpeech(): void {
    const text = pendingSpeech.join(" ");
    clearBufferedSpeech();
    if (text) output.speak(text, false);
  }

  const speech = {
    ...backend,
    speak(text: string, interrupt = true) {
      status.textContent = text;
      if (interrupt) {
        flushBufferedSpeech();
        output.speak(text, true);
        return;
      }
      // Start the window at the first line so a busy stream can't keep postponing it.
      pendingSpeech.push(text);
      speechTimer ??= window.setTimeout(flushBufferedSpeech, BUFFERED_SPEECH_WINDOW_MS);
    },
    stop() {
      backend.stop();
      output.stop();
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

  return {
    manager,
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
      clearBufferedSpeech();
      speech.stop();
      for (const buffer of manager.buffers) manager.clearBuffer(buffer);
      manager.firstBuffer({ silent: true });
      status.textContent = "";
      historyView.reset();
    },
  };
}

import { createBufferManager } from "audiogame-utils/buffers";
import { createSpeech, MODE_ARIA } from "audiogame-utils/speech";
import { createStorage } from "audiogame-utils/storage";
import { createMessageHistoryView } from "./messageHistoryView";

export type MessageCategory = "public" | "private" | "system";
export type ReviewDirection = "previous" | "next" | "first" | "last";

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
  const speech = {
    ...backend,
    speak(text: string, interrupt = true) {
      status.textContent = text;
      backend.speak(text, interrupt);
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
    feedback(text: string) {
      text = cleanText(text);
      if (text) speech.speak(text, true);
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
      speech.stop();
      for (const buffer of manager.buffers) manager.clearBuffer(buffer);
      manager.firstBuffer({ silent: true });
      status.textContent = "";
      historyView.reset();
    },
  };
}

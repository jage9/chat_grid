import { createBufferManager, type BufferItem } from "audiogame-utils/buffers";
import { createSpeech, MODE_ARIA } from "audiogame-utils/speech";
import { createStorage } from "audiogame-utils/storage";

export type MessageCategory = "public" | "private" | "system";
export type ReviewDirection = "previous" | "next" | "first" | "last";

/** One retained history and speech path for player messages and UI feedback. */
export function createAnnouncements(options: { status: HTMLElement; history: HTMLElement }) {
  const speech = createSpeech({
    storage: createStorage("chgrid-announcements"),
    defaultMode: MODE_ARIA,
    idPrefix: "chgrid-speech",
  });
  speech.setMode(MODE_ARIA);
  const manager = createBufferManager({ speech });
  const all = manager.createBuffer("All", { maxItems: 10_000 });
  const categories = {
    public: manager.createBuffer("Public", { maxItems: 10_000 }),
    private: manager.createBuffer("Private", { maxItems: 10_000 }),
    system: manager.createBuffer("System", { maxItems: 10_000 }),
  };
  const { status, history } = options;
  status.removeAttribute("role");
  status.removeAttribute("aria-live");
  history.removeAttribute("role");
  history.setAttribute("aria-live", "off");
  const label = document.createElement("label");
  label.textContent = "Message buffer ";
  const select = document.createElement("select");
  select.setAttribute("aria-label", "Message buffer");
  for (const buffer of manager.buffers) {
    const option = document.createElement("option");
    option.value = buffer.name;
    option.textContent = buffer.name;
    select.append(option);
  }
  label.append(select);
  const older = document.createElement("button");
  older.type = "button";
  older.textContent = "Older messages";
  const newer = document.createElement("button");
  newer.type = "button";
  newer.textContent = "Newer messages";
  const list = document.createElement("ol");
  list.setAttribute("aria-label", "Message history");
  history.replaceChildren(label, older, newer, list);
  const windowSize = 100;
  let windowEnd: number | null = null;
  const rows = new Map<BufferItem, HTMLLIElement>();

  function render(reveal?: "latest" | "current") {
    const buffer = manager.current!;
    const end = Math.min(windowEnd ?? buffer.length, buffer.length);
    const start = Math.max(0, end - windowSize);
    select.value = buffer.name;
    older.disabled = start === 0;
    newer.disabled = end === buffer.length;
    list.start = start + 1;
    const visible = buffer.items.slice(start, end);
    const retained = new Set(visible);
    for (const [item, row] of rows) {
      if (retained.has(item)) continue;
      row.remove();
      rows.delete(item);
    }
    let previous: HTMLLIElement | null = null;
    for (const item of visible) {
      let row = rows.get(item);
      if (!row) {
        row = document.createElement("li");
        const time = document.createElement("time");
        const date = new Date(item.time);
        time.dateTime = date.toISOString();
        time.textContent = date.toLocaleTimeString();
        const message = document.createElement("span");
        message.textContent = item.text;
        row.append(time, " ", message);
        rows.set(item, row);
      }
      if (item === buffer.current) row.setAttribute("aria-current", "true");
      else row.removeAttribute("aria-current");
      const next: ChildNode | null = previous ? previous.nextSibling : list.firstChild;
      if (next !== row) list.insertBefore(row, next);
      previous = row;
    }
    const target = reveal === "latest" ? list.lastElementChild : reveal === "current" ? rows.get(buffer.current!) : null;
    target?.scrollIntoView?.({ block: "nearest", inline: "nearest" });
  }
  select.addEventListener("change", () => {
    manager.focusBuffer(select.value);
    renderCurrent();
  });
  older.addEventListener("click", () => {
    windowEnd = Math.max(1, (windowEnd ?? manager.current!.length) - windowSize);
    render();
  });
  newer.addEventListener("click", () => {
    windowEnd = Math.min(manager.current!.length, (windowEnd ?? manager.current!.length) + windowSize);
    render();
  });
  render();

  function renderCurrent() {
    const buffer = manager.current!;
    windowEnd = Math.min(buffer.length, Math.max(windowSize, buffer.position + 1));
    render("current");
  }

  return {
    manager,
    announce(text: string, { category = "system", interrupt = true }: { category?: MessageCategory; interrupt?: boolean } = {}) {
      text = text.replace(/\s+/g, " ").trim();
      if (!text) return;
      const item = manager.addItem(all, text, { silent: true });
      manager.addItem(categories[category], item, { silent: true });
      status.textContent = text;
      speech.speak(text, interrupt);
      windowEnd = null;
      render("latest");
    },
    review(direction: ReviewDirection) {
      const actions = {
        previous: () => manager.previousBufferItem(),
        next: () => manager.nextBufferItem(),
        first: () => manager.firstBufferItem(),
        last: () => manager.lastBufferItem(),
      };
      actions[direction]();
      renderCurrent();
    },
    selectBuffer(direction: ReviewDirection) {
      const actions = {
        previous: () => manager.previousBuffer(),
        next: () => manager.nextBuffer(),
        first: () => manager.firstBuffer(),
        last: () => manager.lastBuffer(),
      };
      actions[direction]();
      renderCurrent();
    },
    reset() {
      speech.stop();
      for (const buffer of manager.buffers) manager.clearBuffer(buffer);
      manager.firstBuffer({ silent: true });
      windowEnd = null;
      status.textContent = "";
      render();
    },
  };
}

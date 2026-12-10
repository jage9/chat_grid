import { createBufferManager, type BufferItem } from "audiogame-utils/buffers";
import { createSpeech, MODE_ARIA } from "audiogame-utils/speech";
import { createStorage } from "audiogame-utils/storage";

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
  const position = document.createElement("p");
  position.setAttribute("aria-label", "History position");
  const list = document.createElement("ol");
  list.setAttribute("aria-label", "Message history");
  history.replaceChildren(label, older, newer, position, list);
  const windowSize = 100;
  // An item anchor keeps a historical page stable when retention evicts older entries.
  // Null follows the latest messages as they arrive.
  let windowAnchor: BufferItem | null = null;
  let lastScrollTop = 0;
  let pausedByScroll = false;
  const rows = new Map<BufferItem, HTMLLIElement>();

  function endPosition() {
    const buffer = manager.current!;
    if (windowAnchor === null) return buffer.length;
    const index = buffer.items.indexOf(windowAnchor);
    return index < 0 ? Math.min(windowSize, buffer.length) : index + 1;
  }

  function setEnd(end: number) {
    pausedByScroll = false;
    const buffer = manager.current!;
    windowAnchor = end >= buffer.length ? null : buffer.items[Math.max(0, end - 1)] ?? null;
  }

  function render(reveal?: "latest" | "current") {
    const top = list.getBoundingClientRect().top;
    const visibleRow = !reveal && windowAnchor !== null && list.clientHeight > 0
      ? Array.from(list.children).find(row => row.getBoundingClientRect().bottom > top)
      : undefined;
    const visibleTop = visibleRow?.getBoundingClientRect().top;
    const buffer = manager.current!;
    const end = endPosition();
    const start = Math.max(0, end - windowSize);
    select.value = buffer.name;
    older.disabled = start === 0;
    newer.disabled = windowAnchor === null;
    position.textContent = buffer.length === 0
      ? `${buffer.name}. No messages.`
      : `${buffer.name}. Messages ${start + 1}–${end} of ${buffer.length}.`;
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
    if (visibleRow?.parentElement === list && visibleTop !== undefined) {
      list.scrollTop += visibleRow.getBoundingClientRect().top - visibleTop;
    }
    target?.scrollIntoView?.({ block: "nearest", inline: "nearest" });
    lastScrollTop = list.scrollTop;
  }
  select.addEventListener("change", () => {
    manager.focusBuffer(select.value);
    renderCurrent();
  });
  older.addEventListener("click", () => {
    setEnd(Math.max(1, endPosition() - windowSize));
    render();
  });
  newer.addEventListener("click", () => {
    setEnd(Math.min(manager.current!.length, endPosition() + windowSize));
    render();
  });
  list.addEventListener("scroll", () => {
    if (list.scrollTop === lastScrollTop) return;
    lastScrollTop = list.scrollTop;
    if (list.scrollHeight - list.clientHeight - list.scrollTop <= 1 && (pausedByScroll || endPosition() === manager.current!.length)) {
      windowAnchor = null;
      pausedByScroll = false;
      render("latest");
    } else if (windowAnchor === null) {
      windowAnchor = manager.current!.items.at(-1) ?? null;
      pausedByScroll = true;
      render();
    }
  });
  render();

  function renderCurrent() {
    const buffer = manager.current!;
    setEnd(Math.min(buffer.length, Math.max(windowSize, buffer.position + 1)));
    if (buffer.current && buffer.position < buffer.length - 1 && windowAnchor === null) {
      windowAnchor = buffer.items.at(-1)!;
    }
    render("current");
  }

  return {
    manager,
    announce(text: string, category: MessageCategory = "system") {
      text = cleanText(text);
      if (!text) return;
      const item = manager.addItem(all, text, { silent: true });
      manager.addItem(categories[category], item, { silent: true });
      speech.speak(text, false);
      if (manager.current !== all && manager.current !== categories[category]) return;
      render(windowAnchor === null ? "latest" : undefined);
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
      windowAnchor = null;
      pausedByScroll = false;
      status.textContent = "";
      render();
    },
  };
}

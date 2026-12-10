import type { BufferItem, BufferManager } from "audiogame-utils/buffers";

/** Present one bounded message list in the game or its native history dialog. */
export function createMessageHistoryView(history: HTMLElement, manager: BufferManager) {
  history.removeAttribute("role");
  history.setAttribute("aria-live", "off");

  const summary = document.createElement("div");
  summary.className = "message-history-summary";
  const category = document.createElement("p");
  category.className = "message-history-category";
  const open = document.createElement("button");
  open.type = "button";
  open.textContent = "History";
  summary.append(category, open);

  const list = document.createElement("ol");
  list.className = "message-history-list";
  list.setAttribute("role", "list");
  list.tabIndex = 0;
  const dialog = document.createElement("dialog");
  dialog.id = "messageHistoryDialog";
  dialog.className = "mobile-command-dialog";
  dialog.setAttribute("aria-label", "Message history");
  const title = document.createElement("h2");
  title.textContent = "Message history";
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
  const paging = document.createElement("div");
  paging.className = "message-history-controls";
  const older = document.createElement("button");
  older.type = "button";
  older.textContent = "Older messages";
  const newer = document.createElement("button");
  newer.type = "button";
  newer.textContent = "Newer messages";
  paging.append(older, newer);
  const position = document.createElement("p");
  position.setAttribute("aria-label", "History position");
  const close = document.createElement("button");
  close.type = "button";
  close.textContent = "Close";
  dialog.append(title, label, paging, position, close);
  history.replaceChildren(summary, list, dialog);

  const windowSize = 100;
  // Null follows incoming messages. An item anchor survives earlier evictions.
  let windowAnchor: BufferItem | null = null;
  let lastScrollTop = 0;
  let pausedByScroll = false;
  let returnFocus: HTMLElement | null = null;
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
    category.textContent = buffer.name;
    select.value = buffer.name;
    list.setAttribute("aria-label", `${buffer.name} messages`);
    older.disabled = start === 0;
    newer.disabled = windowAnchor === null;
    position.textContent = buffer.length === 0
      ? `${buffer.name}. No messages.`
      : `${buffer.name}. Messages ${start + 1}\u2013${end} of ${buffer.length}.`;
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
        const message = document.createElement("span");
        message.textContent = item.text;
        row.append(message);
        rows.set(item, row);
      }
      const timestamp = row.querySelector("time");
      if (dialog.open && !timestamp) {
        const time = document.createElement("time");
        const date = new Date(item.time);
        time.dateTime = date.toISOString();
        time.textContent = `${date.toLocaleTimeString()} `;
        row.prepend(time);
      } else if (!dialog.open) timestamp?.remove();
      if (item === buffer.current) row.setAttribute("aria-current", "true");
      else row.removeAttribute("aria-current");
      const next: ChildNode | null = previous ? previous.nextSibling : list.firstChild;
      if (next !== row) list.insertBefore(row, next);
      previous = row;
    }
    const target = reveal === "current" ? rows.get(buffer.current!)
      : reveal === "latest" || windowAnchor === null ? list.lastElementChild : null;
    if (visibleRow?.parentElement === list && visibleTop !== undefined) {
      list.scrollTop += visibleRow.getBoundingClientRect().top - visibleTop;
    }
    target?.scrollIntoView?.({ block: "nearest", inline: "nearest" });
    lastScrollTop = list.scrollTop;
  }

  function renderCurrent() {
    const buffer = manager.current!;
    setEnd(Math.min(buffer.length, Math.max(windowSize, buffer.position + 1)));
    if (buffer.current && buffer.position < buffer.length - 1 && windowAnchor === null) {
      windowAnchor = buffer.items.at(-1)!;
    }
    render("current");
  }

  function returnList(restoreFocus: boolean) {
    if (list.parentElement !== dialog) return;
    const scrollTop = list.scrollTop;
    history.insertBefore(list, dialog);
    render();
    list.scrollTop = scrollTop;
    lastScrollTop = list.scrollTop;
    if (restoreFocus) (returnFocus?.isConnected ? returnFocus : open).focus();
    returnFocus = null;
  }

  open.addEventListener("click", () => {
    returnFocus = document.activeElement instanceof HTMLElement ? document.activeElement : open;
    const scrollTop = list.scrollTop;
    dialog.insertBefore(list, close);
    dialog.showModal();
    render();
    list.scrollTop = scrollTop;
    lastScrollTop = list.scrollTop;
    close.focus();
  });
  close.addEventListener("click", () => dialog.close());
  dialog.addEventListener("close", () => returnList(true));
  select.addEventListener("change", () => {
    manager.focusBuffer(select.value, { silent: true });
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

  return {
    render,
    renderCurrent,
    reset() {
      if (dialog.open) {
        returnList(false);
        dialog.close();
      }
      windowAnchor = null;
      pausedByScroll = false;
      render();
    },
  };
}

// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { createAnnouncements } from "./announcements";

describe("player announcements", () => {
  beforeEach(() => { vi.useFakeTimers(); document.body.replaceChildren(); });
  afterEach(() => { vi.clearAllTimers(); vi.useRealTimers(); });

  function setup() {
    const status = document.createElement("div");
    const history = document.createElement("section");
    status.setAttribute("role", "status");
    document.body.append(status, history);
    return { ...createAnnouncements({ status, history }), status, history };
  }

  it("records public, private and ordinary feedback in All and one category, speaking once", () => {
    const app = setup();
    const speak = vi.spyOn(app.manager.speech!, "speak");
    app.announce("Mira: Hello", { category: "public", interrupt: false });
    app.announce("Private message", { category: "private", interrupt: false });
    app.announce("Volume 50 percent");
    expect(app.manager.getBuffer("All")!.items.map(item => item.text)).toEqual(["Mira: Hello", "Private message", "Volume 50 percent"]);
    expect(app.manager.getBuffer("Public")!.items.map(item => item.text)).toEqual(["Mira: Hello"]);
    expect(app.manager.getBuffer("Private")!.items.map(item => item.text)).toEqual(["Private message"]);
    expect(app.manager.getBuffer("System")!.items.map(item => item.text)).toEqual(["Volume 50 percent"]);
    expect(speak.mock.calls).toEqual([["Mira: Hello", false], ["Private message", false], ["Volume 50 percent", true]]);
    expect(app.status.textContent).toBe("Volume 50 percent");
    expect(app.status.hasAttribute("role")).toBe(false);
    expect(app.history.textContent).toContain("Mira: Hello");
    expect(app.history.getAttribute("aria-live")).toBe("off");
  });

  it("uses library review without recording it, preserving a cursor as new messages arrive", () => {
    const app = setup();
    app.announce("first");
    app.announce("second");
    app.review("first");
    app.announce("third");
    expect(app.manager.current!.current!.text).toBe("first");
    app.review("next");
    expect(app.manager.current!.current!.text).toBe("second");
    app.selectBuffer("next");
    expect(document.querySelector("#chgrid-speech-assertive")!.textContent).toBe("Public: 0 items");
    app.review("next");
    expect(document.querySelector("#chgrid-speech-assertive")!.textContent).toBe("Public: no items");
    expect(app.manager.getBuffer("All")!.length).toBe(3);
  });

  it("sets the retention limit on every buffer and retains the reviewed item during eviction", () => {
    const app = setup();
    expect(app.manager.buffers.map(buffer => buffer.maxItems)).toEqual([10_000, 10_000, 10_000, 10_000]);
    for (let index = 0; index < 10_000; index++) {
      app.manager.addItem("All", `retained ${index}`, { silent: true });
      app.manager.addItem("System", `retained ${index}`, { silent: true });
    }
    app.announce("overflow");
    expect(app.manager.getBuffer("All")!.length).toBe(10_000);
    expect(app.manager.getBuffer("System")!.length).toBe(10_000);
    expect(app.manager.getBuffer("All")!.items[0].text).toBe("retained 1");
    app.reset();
    for (const buffer of app.manager.buffers) buffer.maxItems = 2;
    app.announce("first");
    app.announce("second");
    app.review("last");
    app.announce("third");
    expect(app.manager.current!.items.map(item => item.text)).toEqual(["second", "third"]);
    expect(app.manager.current!.current!.text).toBe("second");
    app.reset();
    expect(app.manager.buffers.every(buffer => buffer.length === 0 && buffer.position === -1)).toBe(true);
    expect(app.manager.current!.name).toBe("All");
    expect(app.status.textContent).toBe("");
    expect(app.history.querySelectorAll("li")).toHaveLength(0);
  });

  it("windows visible history and allows older retained messages to be viewed", () => {
    const app = setup();
    for (let index = 0; index < 205; index++) app.announce(`message ${index}`);
    expect(app.history.querySelectorAll("li")).toHaveLength(100);
    expect(app.history.querySelector("ol")!.textContent).not.toContain("message 0");
    app.history.querySelector<HTMLButtonElement>("button")!.click();
    expect(app.history.querySelector("ol")!.textContent).toContain("message 5");
    app.review("first");
    expect(app.history.querySelector("ol")!.textContent).toContain("message 0");
    expect(app.manager.current!.length).toBe(205);
  });

  it("normalizes message whitespace and ignores empty announcements", () => {
    const app = setup();
    const speak = vi.spyOn(app.manager.speech!, "speak");
    app.announce("  Hello\n  world\t ");
    app.announce(" \n\t ");
    expect(app.manager.current!.items.map(item => item.text)).toEqual(["Hello world"]);
    expect(app.status.textContent).toBe("Hello world");
    expect(speak.mock.calls).toEqual([["Hello world", true]]);
  });

  it("reuses visible rows and reveals incoming and reviewed messages without moving focus", () => {
    const scroll = vi.fn();
    Object.defineProperty(HTMLElement.prototype, "scrollIntoView", { configurable: true, value: scroll });
    try {
      const app = setup();
      const grid = document.createElement("button");
      document.body.append(grid);
      grid.focus();
      app.announce("first");
      const first = app.history.querySelector("li")!;
      app.announce("second");
      expect(app.history.querySelector("li")).toBe(first);
      expect(scroll.mock.instances.at(-1)).toBe(app.history.querySelector("li:last-child"));
      for (let index = 0; index < 105; index++) app.announce(`extra ${index}`);
      app.review("first");
      const reviewed = app.history.querySelector('[aria-current="true"]');
      expect(reviewed?.textContent).toContain("first");
      expect(scroll.mock.instances.at(-1)).toBe(reviewed);
      app.announce("latest");
      expect(app.history.querySelector("li:last-child")?.textContent).toContain("latest");
      expect(scroll.mock.instances.at(-1)).toBe(app.history.querySelector("li:last-child"));
      expect(document.activeElement).toBe(grid);
    } finally {
      Reflect.deleteProperty(HTMLElement.prototype, "scrollIntoView");
    }
  });
});

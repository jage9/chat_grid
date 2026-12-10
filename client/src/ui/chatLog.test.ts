import { describe, expect, it } from 'vitest';
import { createChatLog } from './chatLog';

/** A minimal element with real child ordering, enough for the log's DOM use. */
function fakeLog() {
  const children: { textContent: string; remove: () => void }[] = [];
  const log = {
    ownerDocument: { createElement: () => {
      const entry = { textContent: '', remove: () => { children.splice(children.indexOf(entry), 1); } };
      return entry;
    } },
    append: (entry: (typeof children)[number]) => { children.push(entry); },
    get childElementCount() { return children.length; },
    get firstElementChild() { return children[0] ?? null; },
    replaceChildren: () => { children.length = 0; },
  };
  return { log: log as unknown as HTMLElement, texts: () => children.map(child => child.textContent) };
}

describe('chat log', () => {
  it('keeps each message, including repeats, as its own entry', () => {
    const { log, texts } = fakeLog(); const chat = createChatLog(log);
    chat.append('Ana: hi'); chat.append('Ana: hi'); chat.append('Bo has logged in.');
    expect(texts()).toEqual(['Ana: hi', 'Ana: hi', 'Bo has logged in.']);
  });
  it('drops the oldest past its limit and clears on reset', () => {
    const { log, texts } = fakeLog(); const chat = createChatLog(log, 2);
    chat.append('one'); chat.append('two'); chat.append('three');
    expect(texts()).toEqual(['two', 'three']);
    chat.reset(); expect(texts()).toEqual([]);
  });
});

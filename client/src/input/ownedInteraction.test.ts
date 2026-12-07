import { expect, it, vi } from 'vitest';
import { createOwnedInteraction } from './ownedInteraction';

it('retires callbacks before cleanup can synchronously invoke them', () => {
  const owner = createOwnedInteraction(), selected = vi.fn(), release = vi.fn();
  owner.delegate<string>({ active: () => true, open: select => () => { release(); select('late'); }, select: selected, cancel: vi.fn() });
  owner.reset(); expect(release).toHaveBeenCalledOnce(); expect(selected).not.toHaveBeenCalled();
});

it('releases a synchronously completed owner without replacing the next interaction', () => {
  const owner = createOwnedInteraction(), first = vi.fn(), replacement = vi.fn();
  owner.delegate<string>({ active: () => true, open: select => { select('now'); return first; }, cancel: vi.fn(),
    select: () => owner.delegate({ active: () => true, open: () => replacement, select: vi.fn(), cancel: vi.fn() }) });
  expect(first).toHaveBeenCalledOnce(); expect(replacement).not.toHaveBeenCalled();
  owner.reset(); expect(replacement).toHaveBeenCalledOnce();
});

it('closes an inactive interaction and ignores repeated callbacks', () => {
  const owner = createOwnedInteraction(), release = vi.fn(), selected = vi.fn();
  let callback: ((value: string) => void) | undefined;
  owner.delegate<string>({ active: () => false, open: select => { callback = select; return release; }, select: selected, cancel: vi.fn() });
  callback!('late'); callback!('again'); owner.reset();
  expect(release).toHaveBeenCalledOnce(); expect(selected).not.toHaveBeenCalled();
});


it.each(['select', 'cancel'] as const)('releases asynchronous %s before running its action, once even when the action throws', completion => {
  const owner = createOwnedInteraction(), release = vi.fn();
  let select!: (value: string) => void, cancel!: () => void;
  const action = vi.fn(() => { expect(release).toHaveBeenCalledOnce(); throw new Error('action failed'); });
  owner.delegate<string>({ active: () => true, open: (selected, cancelled) => { select = selected; cancel = cancelled; return release; }, select: action, cancel: action });
  expect(() => completion === 'select' ? select('value') : cancel()).toThrow('action failed');
  select('late'); cancel(); owner.reset();
  expect(release).toHaveBeenCalledOnce(); expect(action).toHaveBeenCalledOnce();
});

import { describe, expect, it, vi } from 'vitest';
import { createMenuSession, type MenuEntry } from './menuSession';

function setup() {
  const announce = vi.fn(), status = vi.fn();
  const session = createMenuSession<{ title: string; rows: MenuEntry[] }, MenuEntry>({
    rows: request => request.rows, title: request => request.title,
    enter: vi.fn(), announce, status, blip: vi.fn(), pageKeys: true,
  });
  return { session, announce, status };
}

describe('shared menu ownership and selection', () => {
  it('retains selection identity through reorder and nearest row after deletion', () => {
    const { session } = setup();
    const first = { title: 'First', rows: [{ id: 'a', label: 'Alpha' }, { id: 'b', label: 'Beta' }] };
    session.open(first, 'b');
    const second = { title: 'Next', rows: [first.rows[1], first.rows[0]] };
    expect(session.refresh(first, second)).toBe(true);
    expect(session.selected()?.id).toBe('b');
    const third = { title: 'Last', rows: [first.rows[0]] };
    session.refresh(second, third);
    expect(session.selected()?.id).toBe('a');
    expect(session.close(first)).toBe(false);
  });
  it('allows cancellation of empty menus and rejects unavailable selections', () => {
    const { session, status } = setup();
    session.open({ title: 'Empty', rows: [] });
    expect(session.handle('Escape', '')).toEqual({ type: 'cancel' });
    session.open({ title: 'Busy', rows: [{ id: 'x', label: 'Busy', disabled: true, unavailableReason: 'Loading.' }] });
    expect(session.handle('Enter', '')).toEqual({ type: 'none' });
    expect(status).toHaveBeenLastCalledWith('Loading.');
  });

  it('reconciles selection and page movement when the provider reorders its rows in place', () => {
    const { session, status } = setup();
    const rows = 'abcdefghijkl'.split('').map(id => ({ id, label: id.toUpperCase() }));
    session.open({ title: 'Options', rows }, 'b');
    rows.reverse();
    expect(session.selected()?.id).toBe('b');
    rows.reverse();
    expect(session.handle('PageDown', '')).toMatchObject({ type: 'move', index: 11 });
    expect(session.selected()?.id).toBe('l');
    expect(status).toHaveBeenLastCalledWith('L');
  });
  it.each(['Enter', 'Space'])('does not act on a replacement when %s follows a live removal', code => {
    const { session, status } = setup();
    const rows = [{ id: 'a', label: 'Alpha' }, { id: 'b', label: 'Beta' }];
    session.open({ title: 'Options', rows }, 'b');
    rows.reverse();
    expect(session.handle('Enter', '')).toEqual({ type: 'select' });
    expect(session.selected()?.id).toBe('b');
    rows.shift();
    expect(session.handle(code, '')).toEqual({ type: 'none' });
    expect(status).toHaveBeenLastCalledWith('Beta is no longer available. Alpha');
    expect(session.selected()?.id).toBe('a');
    expect(session.handle('Enter', '')).toEqual({ type: 'select' });
  });

  it('keeps a removed selection pending through modifiers and unmatched keys', () => {
    const { session, status } = setup();
    const rows = [{ id: 'a', label: 'Alpha' }, { id: 'b', label: 'Beta' }];
    session.open({ title: 'Options', rows }, 'b');
    rows.pop();
    for (const [code, key] of [['ShiftLeft', 'Shift'], ['Insert', 'Insert'], ['CapsLock', 'CapsLock'], ['ArrowLeft', 'ArrowLeft'], ['KeyZ', 'z']]) {
      expect(session.handle(code, key)).toEqual({ type: 'none' });
    }
    expect(status).not.toHaveBeenCalled();
    expect(session.handle('Enter', 'Enter')).toEqual({ type: 'none' });
    expect(status).toHaveBeenCalledExactlyOnceWith('Beta is no longer available. Alpha');
  });

  it('releases ownership before callbacks open a nested menu', () => {
    const { session } = setup();
    const old = { title: 'Old', rows: [{ id: 'a', label: 'Alpha' }] };
    const next = { title: 'New', rows: [{ id: 'b', label: 'Beta' }] };
    session.open(old);
    expect(session.take()).toBe(old);
    session.open(next);
    expect(session.close(old)).toBe(false);
    expect(session.selected()?.id).toBe('b');
  });
});

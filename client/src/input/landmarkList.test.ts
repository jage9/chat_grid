import { describe, expect, it, vi } from 'vitest';
import { createLandmarkList } from './landmarkList';
import { createWorldReadouts, type ReadoutEntry } from './worldReadouts';

const entry = (id: string, description: string, landmark: string, editable: boolean): ReadoutEntry =>
  ({ id, label: id, x: 0, y: 0, z: 0, location: '', direction: '', carrying: '', description, landmark, editable });

function setup() {
  const send = vi.fn();
  const readouts = createWorldReadouts({ send, context: () => 'ctx' });
  const deps = {
    readouts, updateStatus: vi.fn(), announceMenuEntry: vi.fn(), blip: vi.fn(), cancelSound: vi.fn(),
    setMode: vi.fn(), editLandmark: vi.fn((): 'opened' | 'denied' | 'missing' => 'opened'),
  };
  const list = createLandmarkList(deps);
  const answer = (entries: ReadoutEntry[], text = '') => readouts.handle({
    type: 'world_readout_result', requestId: send.mock.lastCall![0].requestId, kind: 'landmarks', entries, text, hasStructures: false,
  });
  return { list, deps, send, answer };
}

describe('landmark readouts', () => {
  it('R reads the nearest landmark and stays quiet when there is none', () => {
    const t = setup();
    t.list.locate();
    expect(t.send).toHaveBeenLastCalledWith(expect.objectContaining({ type: 'world_readout', kind: 'landmarks' }));
    t.answer([
      entry('ground', 'Ground, platform, here', 'platform', false),
      entry('desk', 'Front desk, named region, here', 'region', false),
    ], 'Front desk, named region, here');
    expect(t.deps.updateStatus).toHaveBeenLastCalledWith('Front desk, named region, here');
    t.deps.updateStatus.mockClear();
    t.list.locate(); t.answer([entry('ground', 'Ground, platform, here', 'platform', false)]);
    t.list.open(); t.answer([]);
    expect(t.deps.updateStatus).not.toHaveBeenCalled();
    expect(t.deps.cancelSound).not.toHaveBeenCalled();
    expect(t.deps.setMode).not.toHaveBeenCalled();
  });

  it('Shift+R lists nearest first and offers Edit only where the grid allows it', () => {
    const t = setup();
    t.list.open();
    t.answer([entry('desk', 'Front desk, named region, here', 'region', true), entry('deck', 'Deck, platform, 3 squares north', 'platform', false)]);
    expect(t.deps.setMode).toHaveBeenLastCalledWith('listLandmarks');
    expect(t.deps.announceMenuEntry).toHaveBeenLastCalledWith('2 landmarks', 'Front desk, named region, here');
    const [edit] = t.list.contextActions();
    expect(edit.label).toBe('Edit');
    edit.run();
    expect(t.deps.editLandmark).toHaveBeenCalledWith('region', 'desk', '');
    // Deleted since the list was read: say so instead of opening anything.
    t.deps.editLandmark.mockReturnValueOnce('missing');
    edit.run();
    expect(t.deps.updateStatus).toHaveBeenLastCalledWith('desk no longer exists.');
    expect(t.deps.cancelSound).toHaveBeenCalledOnce();
    t.list.handleInput('ArrowDown', 'ArrowDown');
    expect(t.deps.updateStatus).toHaveBeenLastCalledWith('Deck, platform, 3 squares north');
    expect(t.list.contextActions()).toEqual([]);
    // No teleport: Enter only reads the entry again.
    t.list.handleInput('Enter', 'Enter');
    expect(t.deps.updateStatus).toHaveBeenLastCalledWith('Deck, platform, 3 squares north');
    expect(t.send).toHaveBeenCalledTimes(1);
  });
});

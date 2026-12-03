import { describe, expect, it, vi } from 'vitest';
import type { WorldItem } from '../state/gameState';
import { createItemActionRequests } from './itemActionRequests';
import { createItemSelection } from './itemSelection';

function setup() {
  const send = vi.fn();
  const requests = createItemActionRequests({ send, context: () => 'normal' });
  const item = { id: 'remote', x: 1, y: 1, z: 0 } as WorldItem;
  const deps = { requests, item: (id: string) => id === item.id ? item : undefined,
    choose: vi.fn(), useDoor: vi.fn(), normal: vi.fn(), status: vi.fn(), cancelCue: vi.fn() };
  return { send, requests, item, deps, controller: createItemSelection(deps) };
}

describe('grid item selection', () => {
  it('requests semantic remote edit and applies the returned target', () => {
    const { controller, send, requests, item } = setup();
    const perform = vi.fn();
    controller.select('edit', perform);
    expect(send.mock.lastCall![0]).toMatchObject({ purpose: 'edit', nearby: false });
    requests.handle({ type: 'item_actions_result', requestId: send.mock.lastCall![0].requestId,
      items: { remote: [{ id: 'edit', label: 'Edit', tooltip: 'Help' }] },
      management: {},
      selection: { purpose: 'edit', title: 'Edit from grid', emptyMessage: 'Grid denial', defaultTargetId: null,
        targets: [{ kind: 'item', id: 'item/remote', itemId: 'remote', label: 'Remote from grid', tooltip: 'Grid help' }] } });
    expect(perform).toHaveBeenCalledWith(item);
  });

  it('uses mixed target ordering, labels, help and empty feedback supplied by the grid', () => {
    const { controller, send, requests, deps } = setup();
    const door = { structureId: 'wall', doorId: 'door', revision: 2, direction: 'north', label: 'Door', discoveryLabel: 'Door north' };
    const targets = [
      { kind: 'door' as const, id: 'door/wall/door', door, label: 'Grid door label', tooltip: 'Grid door help' },
      { kind: 'item' as const, id: 'item/remote', itemId: 'remote', label: 'Grid item label', tooltip: 'Grid item help' },
    ];
    controller.select('use', vi.fn());
    requests.handle({ type: 'item_actions_result', requestId: send.mock.lastCall![0].requestId, items: {}, management: {},
      selection: { purpose: 'use', title: 'Grid title', emptyMessage: 'Grid empty', defaultTargetId: null, targets } });
    expect(deps.choose.mock.lastCall![0]).toMatchObject({ title: 'Grid title', options: targets });
    deps.choose.mock.lastCall![0].onSelect(targets[0].id);
    expect(deps.useDoor).toHaveBeenCalledWith(door, false);
    controller.select('secondaryUse', vi.fn());
    requests.handle({ type: 'item_actions_result', requestId: send.mock.lastCall![0].requestId, items: {}, management: {},
      selection: { purpose: 'secondaryUse', title: 'Grid title', emptyMessage: 'Grid empty', defaultTargetId: null, targets: [] } });
    expect(deps.status).toHaveBeenCalledWith('Grid empty');
  });
});

import { describe, expect, it, vi } from 'vitest';
import fixture from '../state/fixtures/worldReadouts.json';
import { createWorldReadouts, presentArrival } from './worldReadouts';
import { locationArrivalSchema } from '../network/protocol';

it('toggles only navigation labels and their directional sound on a mixed arrival', () => {
  const arrival = locationArrivalSchema.parse(fixture.arrival);
  expect(presentArrival(arrival, true)).toEqual({
    text: arrival.entries.map(entry => entry.label).join(', '),
    directions: [{ dx: 0, dy: 0, dz: 0 }, { dx: 0, dy: 1, dz: 0 }],
  });
  expect(presentArrival(arrival, false)).toEqual({ text: 'Cabinet (widget)', directions: [] });
  const nested = { ...arrival, entries: [arrival.entries[0], { ...arrival.entries[0], label: 'Studio' }] };
  expect(presentArrival(nested, true)).toEqual({ text: 'Closet, Studio', directions: [{ dx: 0, dy: 0, dz: 0 }] });
});

describe('canonical opening-time readouts', () => {
  it('keeps the server item-first order when presenting platform connections', () => {
    const arrival = locationArrivalSchema.parse(fixture.itemBeforeExit);
    expect(presentArrival(arrival, true)).toEqual({
      text: 'Cabinet (widget), Gallery, exit east',
      directions: [{ dx: 1, dy: 0, dz: 0 }],
    });
    expect(presentArrival(arrival, false)).toEqual({ text: 'Cabinet (widget)', directions: [] });
  });
  it('reads and pings a linked platform exit only with Navigation enabled', () => {
    const arrival = locationArrivalSchema.parse(fixture.platformExit);
    expect(presentArrival(arrival, true)).toEqual({
      text: 'Gallery, exit east',
      directions: [{ dx: 1, dy: 0, dz: 0 }],
    });
    expect(presentArrival(arrival, false)).toEqual({ text: '', directions: [] });
  });
  it('presents the server item snapshot across elevations without filtering its targets', () => {
    const send = vi.fn();
    const show = vi.fn();
    const readouts = createWorldReadouts({ send, context: () => 'grid' });
    readouts.request('items', show);
    const reply = { type: 'world_readout_result' as const, requestId: send.mock.lastCall![0].requestId,
      kind: 'items' as const, entries: fixture.crossElevationItems, text: '', hasStructures: false };
    readouts.handle(reply);
    expect(show).toHaveBeenCalledWith(reply);
    expect(readouts.get('items', 'upper-box')?.z).toBe(40);
    expect(readouts.get('items', 'upper-box')?.description).toBe(fixture.crossElevationItems[0].description);
  });

  it('keeps server order and descriptions while ignoring stale navigation replies', () => {
    let context = 'grid';
    const send = vi.fn();
    const show = vi.fn();
    const readouts = createWorldReadouts({ send, context: () => context });
    readouts.request('items', show);
    const requestId = send.mock.lastCall![0].requestId;
    const reply = { type: 'world_readout_result' as const, requestId, kind: 'items' as const,
      entries: fixture.items, text: '', hasStructures: false };
    context = 'settings';
    readouts.handle(reply);
    expect(show).not.toHaveBeenCalled();
    expect(readouts.get('items', 'box')).toBeUndefined();
    readouts.request('items', show);
    readouts.handle({ ...reply, requestId: send.mock.lastCall![0].requestId });
    expect(show).toHaveBeenCalledOnce();
    expect(readouts.get('items', 'box')?.description).toBe(fixture.items[0].description);
    readouts.reset();
    readouts.handle(reply);
    expect(show).toHaveBeenCalledOnce();
  });
});

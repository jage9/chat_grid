import { describe, expect, it } from 'vitest';
import { incomingMessageSchema, itemSchema } from './protocol';

describe('item target protocol messages', () => {
  it('preserves receiver local mixing gain and rejects invalid gains', () => {
    const packet = { type: 'channel_routes', outputs: [{ channelId: 'lobby', sourceId: 'item:radio:emit', gain: 1, localGain: 0.2 }], inputs: [] };
    expect(incomingMessageSchema.parse(packet)).toEqual(packet);
    expect(incomingMessageSchema.safeParse({ ...packet, outputs: [{ ...packet.outputs[0], localGain: 2 }] }).success).toBe(false);
  });
  it('keeps a usable world item when a future editor projects a structured value', () => {
    const item = {
      id: 'widget', type: 'widget', title: 'Widget', x: 0, y: 0, z: 0,
      createdBy: 'builder', updatedBy: 'builder', createdAt: 1, updatedAt: 1,
      version: 1, capabilities: [], params: {}, occupiedOffsets: [],
      editorFields: [{ id: 'gradient', value: { stops: [] } }, { id: 'width', value: 1 }],
    };
    expect(itemSchema.parse(item).editorFields).toEqual([{ id: 'width', value: 1 }]);
    expect(itemSchema.safeParse({ ...item, x: 'bad' }).success).toBe(false);
  });

  it('parses checkpoint previews with the revision required for a safe restore', () => {
    const packet = { type: 'checkpoint_result', action: 'preview', ok: true, message: '', preview: {
      checkpoint: { id: 'saved', label: 'Before remodel', createdAt: 1, createdBy: 'Builder', counts: { items: 3 } },
      worldRevision: 'revision', changes: { items: { added: 1, removed: 2, modified: 0 } }, warnings: [],
    } };
    expect(incomingMessageSchema.parse(packet)).toMatchObject(packet);
    expect(incomingMessageSchema.safeParse({ ...packet, preview: { ...packet.preview, worldRevision: undefined } }).success).toBe(false);
  });

  it('parses transfer and hand target responses as distinct message types', () => {
    const transfer = incomingMessageSchema.parse({
      type: 'item_transfer_targets',
      itemId: 'ground-item',
      targets: [{ userId: 'offline-user', username: 'Offline user', online: false }],
    });
    const hand = incomingMessageSchema.parse({
      type: 'item_hand_targets',
      itemId: 'held-item',
      targets: [{ userId: 'nearby-user', username: 'Nearby user', online: true }],
    });

    expect(transfer.type).toBe('item_transfer_targets');
    expect(hand.type).toBe('item_hand_targets');
  });

  it('accepts hand as an item action result', () => {
    const result = incomingMessageSchema.parse({
      type: 'item_action_result',
      ok: true,
      action: 'hand',
      itemId: 'held-item',
      message: 'Handed item.',
    });

    expect(result).toMatchObject({ type: 'item_action_result', action: 'hand' });
  });

  it('decodes a wall authoring projection with doors as a navigation action', () => {
    const packet = {
      type: 'builder_authoring_result', requestId: 'builder-field-1', kind: 'wall', action: 'inspect',
      ok: true, message: '', targetId: 'wall-1', revision: 'revision-1', entity: { id: 'wall-1' },
      fields: [
        { id: 'doors', label: 'Doors', tooltip: 'Manage doors along this wall.' },
        { id: 'soundTransmission', label: 'Sound transmission', tooltip: 'Set transmission.', valueType: 'number', value: 0.5 },
      ],
    };
    expect(incomingMessageSchema.parse(packet)).toMatchObject(packet);
    expect(incomingMessageSchema.safeParse({
      ...packet,
      fields: [{ ...packet.fields[0], value: [{ id: 'door-1', pin: '1234' }] }, packet.fields[1]],
    }).success).toBe(false);
  });
});

describe('player facing protocol messages', () => {
  it('accepts canonical facing on presence updates and rejects arbitrary degrees', () => {
    const position = incomingMessageSchema.parse({
      type: 'update_position',
      id: 'peer-1',
      x: 4,
      y: 5,
      z: 0,
      facingDeg: 315,
      acousticZoneId: 'floor:0',
    });

    expect(position).toMatchObject({ type: 'update_position', facingDeg: 315 });
    expect(() => incomingMessageSchema.parse({
      type: 'update_position',
      id: 'peer-1',
      x: 4,
      y: 5,
      z: 0,
      facingDeg: 22,
      acousticZoneId: 'floor:0',
    })).toThrow();
  });
});

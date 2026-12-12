import { describe, expect, it } from 'vitest';
import { incomingMessageSchema, wallStructureSchema } from './protocol';

const wall = {
  id: 'tower', title: 'Tower wall', startZ: 0, endZ: 40, startX: 4, startY: 5, orientation: 'vertical', length: 2,
  movementBlocked: true, soundTransmission: 0, occlusionLowpassHz: 800, preset: 'brick', contactSound: '/sounds/wall.ogg',
  doors: [
    { id: 'low', offset: 0, z: 0, title: 'Low', isOpen: false, isLocked: false, hasPin: false, unlockMode: 'none',
      keypadSides: 'both', pinRequiredFor: 'unlock', unlockTimeoutSeconds: 10, revision: 0 },
    { id: 'high', offset: 0, z: 40, title: 'High', isOpen: true, isLocked: false, hasPin: false, unlockMode: 'none',
      keypadSides: 'both', pinRequiredFor: 'unlock', unlockTimeoutSeconds: 10, revision: 0 },
  ],
};

describe('wall structure decoding', () => {
  it('decodes an ordered vertical span with a door at each of two elevations on one edge', () => {
    expect(wallStructureSchema.parse(wall)).toEqual(wall);
    const message = incomingMessageSchema.parse({ type: 'structure_upsert', structure: wall });
    expect(message.type === 'structure_upsert' && message.structure.doors?.map(door => [door.id, door.offset, door.z]))
      .toEqual([['low', 0, 0], ['high', 0, 40]]);
  });

  it('rejects reversed, fractional or single-floor legacy geometry and doors without an elevation', () => {
    for (const invalid of [{ startZ: 41 }, { endZ: 1.5 }, { startZ: -1000001 }]) {
      expect(wallStructureSchema.safeParse({ ...wall, ...invalid }).success).toBe(false);
    }
    const { startZ: _startZ, endZ: _endZ, ...legacy } = wall;
    expect(wallStructureSchema.safeParse({ ...legacy, floorZ: 0, height: 40 }).success).toBe(false);
    const { z: _z, ...flatDoor } = wall.doors[0];
    expect(wallStructureSchema.safeParse({ ...wall, doors: [flatDoor] }).success).toBe(false);
  });
});

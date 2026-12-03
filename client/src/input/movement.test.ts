import bindings from './keyBindings.fixture.json';
import { describe, expect, it } from 'vitest';
import { resolveMovementIntent, touchMovementKey } from './movement';

describe('walking intents', () => {
  it('leaves heading-relative rotation to the server', () => {
    expect(resolveMovementIntent({ ArrowUp: true, ArrowRight: true }, true, bindings)).toEqual({
      type: 'move', dx: 1, dy: 1, relativeToFacing: true,
    });
    expect(resolveMovementIntent({ ArrowUp: true }, false, bindings)).toEqual({
      type: 'move', dx: 0, dy: 1, relativeToFacing: false,
    });
  });

  it('maps arrows and WASD identically without doubling or losing another held key', () => {
    const aliases = ['KeyW', 'KeyS', 'KeyA', 'KeyD'];
    const arrows = ['ArrowUp', 'ArrowDown', 'ArrowLeft', 'ArrowRight'];
    for (let mask = 0; mask < 16; mask++) {
      const keys = Object.fromEntries(aliases.map((key, index) => [key, Boolean(mask & (1 << index))]));
      const arrowKeys = Object.fromEntries(arrows.map((key, index) => [key, Boolean(mask & (1 << index))]));
      expect(resolveMovementIntent(keys, true, bindings)).toEqual(resolveMovementIntent(arrowKeys, true, bindings));
    }
    expect(resolveMovementIntent({ ArrowUp: true, KeyW: true, KeyD: true }, false, bindings).dy).toBe(1);
    expect(resolveMovementIntent({ ArrowUp: false, KeyW: true }, false, bindings).dy).toBe(1);
  });

  it('uses the grid mapping for held keys while touch controls keep their direction', () => {
    const remapped = { KeyJ: 'walkEast', 'Shift+KeyY': 'walkSouth' };
    const keys = { KeyJ: true, KeyW: true, 'Shift+KeyY': true, [touchMovementKey('ArrowUp')]: true };
    expect(resolveMovementIntent(keys, true, remapped)).toEqual({
      type: 'move', dx: 1, dy: 0, relativeToFacing: true,
    });
  });
});

import bindings from './keyBindings.fixture.json';
import { describe, expect, it } from 'vitest';
import { resolveMainModeCommand } from './mainCommandRouter';

describe('walking and shifted authoring shortcuts', () => {
  it.each([
    ['KeyA', 'addItem', 'walkWest'],
    ['KeyD', 'pickupDropItem', 'walkEast'],
    ['KeyW', 'openWorldBuilder', 'walkNorth'],
  ] as const)('reserves plain %s for walking and requires Shift for %s', (code, command, movement) => {
    expect(resolveMainModeCommand(bindings, code, false)).toBe(movement);
    expect(resolveMainModeCommand(bindings, code, true)).toBe(command);
  });
  it('leaves S available for walking', () => {
    expect(resolveMainModeCommand(bindings, 'KeyS', false)).toBe('walkSouth');
  });
});

it('uses remapped and removed bindings from the connected grid', () => {
  const changed = { 'Shift+KeyA': 'speakCoordinates', KeyJ: 'walkEast' };
  expect(resolveMainModeCommand(changed, 'KeyA', true)).toBe('speakCoordinates');
  expect(resolveMainModeCommand(changed, 'KeyJ', false)).toBe('walkEast');
  expect(resolveMainModeCommand(changed, 'KeyC', false)).toBeNull();
});

import type { KeyBindings } from './mainCommandRouter';

const touchDirections = {
  ArrowUp: 'walkNorth', ArrowDown: 'walkSouth', ArrowLeft: 'walkWest', ArrowRight: 'walkEast',
} as const;

export function touchMovementKey(code: keyof typeof touchDirections): string {
  return 'touch:' + touchDirections[code];
}

export function isWalkCommand(command: string | null | undefined): boolean {
  return command === 'walkNorth' || command === 'walkSouth' || command === 'walkEast' || command === 'walkWest';
}

/** Combine held input sources without predicting a coordinate or rotating a stale heading. */
export function resolveMovementIntent(keys: Record<string, boolean>, relativeToFacing: boolean, bindings: KeyBindings): {
  type: 'move'; dx: -1 | 0 | 1; dy: -1 | 0 | 1; relativeToFacing: boolean;
} {
  const held = new Set(Object.keys(keys).filter(key => keys[key]).map(key =>
    key.startsWith('touch:') ? key.slice(6) : bindings[key]));
  const axis = (positive: string, negative: string): -1 | 0 | 1 =>
    held.has(positive) === held.has(negative) ? 0 : held.has(positive) ? 1 : -1;
  return { type: 'move', dx: axis('walkEast', 'walkWest'), dy: axis('walkNorth', 'walkSouth'), relativeToFacing };
}

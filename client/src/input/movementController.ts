import type { MovementPolicy } from '../network/protocol';
import { movementInterval, resolveMovementIntent, type MovementIntent } from './movement';

type ClimbDirection = 'up' | 'down';
type Dependencies = {
  state: { ui: Pick<InterfaceState, 'keysPressed'>; player: { lastMoveTime: number } };
  blocked: () => boolean;
  hasMovementFocus: () => boolean;
  policy: () => MovementPolicy | null;
  fallbackInterval: () => number;
  relativeToFacing: () => boolean;
  canClimb: (direction: ClimbDirection) => boolean;
  send: (intent: MovementIntent) => void;
  now: () => number;
};

/** Preserve one climb request until the grid's movement cadence permits sending it. */
export function createMovementController(deps: Dependencies) {
  let pendingClimb: ClimbDirection | null = null;
  let previousInterval = 0;

  function clear(): void {
    pendingClimb = null;
  }

  function update(): void {
    if (deps.blocked()) { clear(); return; }
    const intent: MovementIntent | null = pendingClimb
      ? { type: 'climb', direction: pendingClimb }
      : deps.hasMovementFocus() ? resolveMovementIntent(deps.state.ui.keysPressed, deps.relativeToFacing()) : null;
    if (!intent) return;
    if (intent.type === 'climb' && !deps.canClimb(intent.direction)) { clear(); return; }
    const now = deps.now();
    const interval = movementInterval(intent, deps.policy(), deps.fallbackInterval());
    const wait = intent.type === 'climb' ? previousInterval : Math.max(interval, previousInterval);
    if (now - deps.state.player.lastMoveTime < wait) return;
    clear();
    deps.state.player.lastMoveTime = now;
    previousInterval = interval;
    deps.send(intent);
  }

  function requestClimb(direction: ClimbDirection): void {
    if (deps.hasMovementFocus() && deps.state.ui.keysPressed.PageUp && deps.state.ui.keysPressed.PageDown) { clear(); return; }
    if (deps.blocked() || !deps.canClimb(direction)) return;
    pendingClimb = direction;
    update();
  }

  return { update, requestClimb, clear,
    reset: () => { clear(); previousInterval = 0; deps.state.player.lastMoveTime = 0; },
  };
}
import type { InterfaceState } from '../state/interfaceState';

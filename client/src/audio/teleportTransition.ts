/** Coordinates the audio half of a server-timed player teleport. */

export type TeleportTransitionPhase = 'start' | 'arrive' | 'complete' | 'cancel';

type Point = { x: number; y: number; z: number };

/**
 * Sources to open early during a teleport. Prepared points keep sources in
 * range; a new source opens only after the grid has planned it, so a fast
 * trip does not open streams the listener would barely hear.
 */
export type AudioPreparation = {
  points: readonly (Point & { acousticZoneId: string })[];
  /** Whether the grid has sent a plan for an anchor or for any role of an owner. */
  planned: (anchorOrOwnerId: string) => boolean;
};
export type TeleportTravel = { origin: Point; destination: Point; durationMs: number; startedAtMs: number };

/** Sample the server-timed route for local spatial playback and rendering. */
export function travelPosition(trip: TeleportTravel, nowMs: number): Point {
  const progress = trip.durationMs > 0
    ? Math.max(0, Math.min(1, (nowMs - trip.startedAtMs) / trip.durationMs))
    : 1;
  return {
    x: trip.origin.x + (trip.destination.x - trip.origin.x) * progress,
    y: trip.origin.y + (trip.destination.y - trip.origin.y) * progress,
    z: trip.origin.z + (trip.destination.z - trip.origin.z) * progress,
  };
}

/** Server event consumed by the teleport transition controller. */
export type TeleportTransitionEvent = {
  phase: TeleportTransitionPhase;
  x: number;
  y: number;
  z: number;
  durationMs: number;
  style?: 'fade' | 'travel';
  message?: string;
  origin?: { x: number; y: number; z: number };
};

export type TeleportTransitionCallbacks = {
  /** Starts the existing teleport cue, which should use the audio bypass bus. */
  onStart?: (event: TeleportTransitionEvent) => void;
  /** Runs at the midpoint, after the server has applied the destination position. */
  onArrive?: (event: TeleportTransitionEvent) => void;
  /** Stops the start cue and plays the existing arrival cue. */
  onComplete?: (event: TeleportTransitionEvent) => void;
  /** Stops the start cue after a server-side cancellation. */
  onCancel?: (event: TeleportTransitionEvent) => void;
};

export type TeleportTransitionControllerOptions = TeleportTransitionCallbacks & {
  /** Schedules the shared positional/world output gain. */
  setWorldTransitionGain: (targetGain: number, durationMs: number) => void;
};

type ActivePhase = 'fadingOut' | 'fadingIn' | 'travel';

const FULL_TRANSITION_DURATION_MS = 2000;
const FULL_GAIN = 1;
const SILENT_GAIN = 0;

function transitionHalfDuration(durationMs: number): number {
  if (!Number.isFinite(durationMs) || durationMs <= 0) {
    return FULL_TRANSITION_DURATION_MS / 2;
  }
  return durationMs / 2;
}

/**
 * Applies server-timed teleport phases to one shared world-audio gain.
 *
 * Position changes remain server authoritative. This controller only tracks
 * whether a transition is active, schedules the two gain ramps, and invokes
 * presentation callbacks for cues and terminal cleanup.
 */
export class TeleportTransitionController {
  private activePhase: ActivePhase | null = null;
  private target: Point | null = null;

  constructor(private readonly options: TeleportTransitionControllerOptions) {}

  /** Returns whether movement should remain blocked by an active transition. */
  isActive(): boolean {
    return this.activePhase !== null;
  }

  /** Returns the active transition's server-authored destination. */
  destination(): Point | null {
    return this.target;
  }

  /** Handles one server transition phase. Stale terminal phases are ignored. */
  handle(event: TeleportTransitionEvent): void {
    const halfDurationMs = transitionHalfDuration(event.durationMs);

    switch (event.phase) {
      case 'start':
        this.activePhase = event.style === 'travel' ? 'travel' : 'fadingOut';
        this.target = { x: event.x, y: event.y, z: event.z };
        if (this.activePhase === 'fadingOut') this.options.setWorldTransitionGain(SILENT_GAIN, halfDurationMs);
        this.options.onStart?.(event);
        return;

      case 'arrive':
        if (this.activePhase === 'travel') {
          this.options.onArrive?.(event);
          return;
        }
        if (this.activePhase !== 'fadingOut') return;
        this.activePhase = 'fadingIn';
        // A silent/disconnected audio bus can report a stale AudioParam value.
        // Arrival always begins at silence, regardless of what was rendering.
        this.options.setWorldTransitionGain(SILENT_GAIN, 0);
        this.options.onArrive?.(event);
        this.options.setWorldTransitionGain(FULL_GAIN, halfDurationMs);
        return;

      case 'complete':
        if (this.activePhase === null) return;
        if (this.activePhase !== 'travel') this.options.setWorldTransitionGain(FULL_GAIN, 0);
        this.activePhase = null;
        this.target = null;
        this.options.onComplete?.(event);
        return;

      case 'cancel':
        if (this.activePhase === null) return;
        if (this.activePhase !== 'travel') this.options.setWorldTransitionGain(FULL_GAIN, 0);
        this.activePhase = null;
        this.target = null;
        this.options.onCancel?.(event);
        return;
    }
  }

  /** Clears local transition state, such as when disconnecting or resetting. */
  reset(): void {
    this.activePhase = null;
    this.target = null;
    this.options.setWorldTransitionGain(FULL_GAIN, 0);
  }
}

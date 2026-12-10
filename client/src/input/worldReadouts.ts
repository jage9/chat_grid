import type { IncomingMessage, OutgoingMessage } from '../network/protocol';

type Result = Extract<IncomingMessage, { type: 'world_readout_result' }>;
export type ReadoutEntry = Result['entries'][number];
export type ReadoutKind = Result['kind'];

/** Apply the listener's Navigation preference to an ordered server arrival. */
export function presentArrival(message: Extract<IncomingMessage, { type: 'location_arrival' }>, navigationEnabled: boolean) {
  const entries = message.entries.filter(entry => navigationEnabled || !entry.navigation);
  const directions = [];
  const heard = new Set<string>();
  for (const { navigation } of entries) {
    if (!navigation) continue;
    const key = `${navigation.dx},${navigation.dy},${navigation.dz}`;
    if (heard.has(key)) continue;
    heard.add(key);
    directions.push(navigation);
  }
  return { text: entries.map(entry => entry.label).join(', '), directions };
}

// Shared by every readout, so a result reaches only the one that asked for it.
let sequence = 0;

/** Correlate opening-time snapshots with the current grid and navigation context. */
export function createWorldReadouts(deps: {
  send: (packet: OutgoingMessage) => void;
  context: () => string;
}) {
  let pending: { id: string; context: string; apply: (result: Result) => void } | null = null;
  const snapshots = new Map<ReadoutKind, ReadoutEntry[]>();
  return {
    rows: (kind: ReadoutKind): readonly ReadoutEntry[] => snapshots.get(kind) ?? [],
    get: (kind: ReadoutKind, id: string) => snapshots.get(kind)?.find(entry => entry.id === id),
    reset() { pending = null; snapshots.clear(); },
    request(kind: ReadoutKind, apply: (result: Result) => void) {
      const requestId = `world-readout-${++sequence}`;
      pending = { id: requestId, context: deps.context(), apply };
      deps.send({ type: 'world_readout', requestId, kind });
    },
    handle(result: Result) {
      if (!pending || result.requestId !== pending.id) return;
      const request = pending;
      pending = null;
      if (request.context !== deps.context()) return;
      snapshots.set(result.kind, result.entries);
      request.apply(result);
    },
  };
}

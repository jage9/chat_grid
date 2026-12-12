import type { AudioChannel, AmbianceRegion, Elevator, Incline, NamedRegion, PeerState, Travelator, WallStructure, WorldItem } from './gameState';
import type { Platform } from './platformGeometry';

type Entities = {
  items: WorldItem;
  peers: PeerState;
  structures: WallStructure;
  platforms: Platform;
  ambiances: AmbianceRegion;
  regions: NamedRegion;
  channels: AudioChannel;
  travelators: Travelator;
  inclines: Incline;
  elevators: Elevator;
};
type Collection = keyof Entities;
export type WorldSnapshot = { [K in Collection]: ReadonlyMap<string, Readonly<Entities[K]>> };
type SnapshotInput = { [K in Collection]?: Iterable<Entities[K]> };
export type WorldChange = {
  [K in Collection]: { kind: 'upsert' | 'remove'; collection: K; id: string; previous?: Readonly<Entities[K]>; current?: Readonly<Entities[K]> }
}[Collection] | { kind: 'replace'; reason: 'welcome' | 'restore' | 'disconnect'; previous: WorldSnapshot; current: WorldSnapshot };

function emptySnapshot(): WorldSnapshot {
  return { items: new Map(), peers: new Map(), structures: new Map(), platforms: new Map(), ambiances: new Map(), regions: new Map(), channels: new Map(), travelators: new Map(), inclines: new Map(), elevators: new Map() };
}

/** Own server-projected world records; readers receive maps and records without write APIs. */
export class WorldState {
  #value = emptySnapshot();
  #listeners = new Set<(change: WorldChange) => void>();

  constructor(private readonly now: () => number = () => performance.now()) {}
  get snapshot(): WorldSnapshot { return this.#value; }
  get items(): WorldSnapshot['items'] { return this.#value.items; }
  get peers(): WorldSnapshot['peers'] { return this.#value.peers; }
  get structures(): WorldSnapshot['structures'] { return this.#value.structures; }
  get platforms(): WorldSnapshot['platforms'] { return this.#value.platforms; }
  get ambiances(): WorldSnapshot['ambiances'] { return this.#value.ambiances; }
  get regions(): WorldSnapshot['regions'] { return this.#value.regions; }
  get channels(): WorldSnapshot['channels'] { return this.#value.channels; }
  get travelators(): WorldSnapshot['travelators'] { return this.#value.travelators; }
  get inclines(): WorldSnapshot['inclines'] { return this.#value.inclines; }
  get elevators(): WorldSnapshot['elevators'] { return this.#value.elevators; }

  subscribe(listener: (change: WorldChange) => void): () => void {
    this.#listeners.add(listener);
    return () => { this.#listeners.delete(listener); };
  }

  upsert<K extends Collection>(collection: K, value: Entities[K]): Readonly<Entities[K]> | undefined {
    const records = this.#value[collection] as Map<string, Readonly<Entities[K]>>;
    const previous = records.get(value.id);
    const current = this.record(collection, value);
    records.set(value.id, current);
    this.emit({ kind: 'upsert', collection, id: value.id, previous, current } as WorldChange);
    return previous;
  }

  remove<K extends Collection>(collection: K, id: string): void {
    const records = this.#value[collection] as Map<string, Readonly<Entities[K]>>;
    const previous = records.get(id);
    if (!records.delete(id)) return;
    this.emit({ kind: 'remove', collection, id, previous } as WorldChange);
  }

  /** Build a complete snapshot before publishing once. Restore may omit unchanged platforms/peers. */
  replaceSnapshot(input: SnapshotInput, reason: 'welcome' | 'restore'): void {
    const previous = this.#value;
    const current = emptySnapshot();
    for (const collection of Object.keys(current) as Collection[]) {
      if (input[collection] === undefined && reason === 'restore' && (collection === 'platforms' || collection === 'peers')) {
        Object.assign(current, { [collection]: previous[collection] });
      } else {
        const values: Iterable<Entities[Collection]> = input[collection] ?? [];
        Object.assign(current, { [collection]: new Map(Array.from(values, value => [value.id, this.record(collection, value)] as const)) });
      }
    }
    this.#value = current;
    this.emit({ kind: 'replace', reason, previous, current });
  }

  clear(): void {
    const previous = this.#value;
    this.#value = emptySnapshot();
    this.emit({ kind: 'replace', reason: 'disconnect', previous, current: this.#value });
  }

  private record<K extends Collection>(collection: K, value: Entities[K]): Readonly<Entities[K]> {
    if ((collection === 'ambiances' || collection === 'elevators') &&
        (('soundPlayback' in value && value.soundPlayback) || ('outsideSoundPlayback' in value && value.outsideSoundPlayback))) {
      return Object.freeze(Object.assign({}, value, { soundPlaybackReceivedAt: value.soundPlaybackReceivedAt ?? this.now() }));
    }
    return Object.freeze(collection === 'items'
      ? { ...value, carrierId: (value as WorldItem).carrierId ?? null, soundPlaybackReceivedAt: (value as WorldItem).soundPlaybackReceivedAt ?? this.now() }
      : { ...value });
  }

  private emit(change: WorldChange): void { for (const listener of this.#listeners) listener(change); }
}

export type AudioAdmissionBounds = { minX: number; minY: number; maxX: number; maxY: number };

type Placement<Owner> = { owner: Owner; bounds: AudioAdmissionBounds };
type Entry<Owner> = Placement<Owner> & { itemId: string; cells: string[] | null };
type Candidates<Owner> = Map<Owner, Set<string>>;

const CELL_SIZE = 32;
const MAX_CELLS_PER_PLACEMENT = 64;

function cell(value: number): number {
  return Math.floor(value / CELL_SIZE);
}

function cover(bounds: AudioAdmissionBounds): string[] | null {
  const startX = cell(bounds.minX), endX = cell(bounds.maxX);
  const startY = cell(bounds.minY), endY = cell(bounds.maxY);
  const count = (endX - startX + 1) * (endY - startY + 1);
  if (![startX, endX, startY, endY].every(Number.isSafeInteger) || count < 1 || count > MAX_CELLS_PER_PLACEMENT) return null;
  const result: string[] = [];
  for (let x = startX; x <= endX; x++) {
    for (let y = startY; y <= endY; y++) result.push(`${x},${y}`);
  }
  return result;
}

function addCandidate<Owner>(candidates: Candidates<Owner>, { owner, itemId }: Entry<Owner>): void {
  let ids = candidates.get(owner);
  if (!ids) {
    ids = new Set();
    candidates.set(owner, ids);
  }
  ids.add(itemId);
}

/** Index conservative horizontal admission bounds. Drivers still decide exact range and height. */
export class ItemAudioIndex<Owner> {
  private readonly entries = new Map<string, Entry<Owner>[]>();
  private readonly buckets = new Map<string, Set<Entry<Owner>>>();
  private readonly oversized = new Set<Entry<Owner>>();

  update(itemId: string, placements: readonly Placement<Owner>[]): Set<Owner> {
    const retired = this.remove(itemId);
    if (!placements.length) return retired;
    const entries = placements.map(placement => ({ ...placement, itemId, cells: cover(placement.bounds) }));
    this.entries.set(itemId, entries);
    for (const entry of entries) {
      retired.delete(entry.owner);
      if (!entry.cells) {
        this.oversized.add(entry);
        continue;
      }
      for (const key of entry.cells) {
        let bucket = this.buckets.get(key);
        if (!bucket) {
          bucket = new Set();
          this.buckets.set(key, bucket);
        }
        bucket.add(entry);
      }
    }
    return retired;
  }

  remove(itemId: string): Set<Owner> {
    const owners = new Set<Owner>();
    for (const entry of this.entries.get(itemId) ?? []) {
      owners.add(entry.owner);
      if (!entry.cells) {
        this.oversized.delete(entry);
        continue;
      }
      for (const key of entry.cells) {
        const bucket = this.buckets.get(key);
        bucket?.delete(entry);
        if (bucket?.size === 0) this.buckets.delete(key);
      }
    }
    this.entries.delete(itemId);
    return owners;
  }

  clear(): void {
    this.entries.clear();
    this.buckets.clear();
    this.oversized.clear();
  }

  query({ x, y }: { x: number; y: number }): Candidates<Owner> {
    const candidates: Candidates<Owner> = new Map();
    for (const entries of [this.buckets.get(`${cell(x)},${cell(y)}`) ?? [], this.oversized]) {
      for (const entry of entries) {
        const { minX, maxX, minY, maxY } = entry.bounds;
        if (minX <= x && x <= maxX && minY <= y && y <= maxY) addCandidate(candidates, entry);
      }
    }
    return candidates;
  }

  /** Include a carried item or occupied enclosure independently of its current bucket. */
  include(candidates: Candidates<Owner>, itemId: string): void {
    for (const entry of this.entries.get(itemId) ?? []) addCandidate(candidates, entry);
  }
}

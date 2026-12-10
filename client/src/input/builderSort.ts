/**
 * World Builder list order: the grid's nearest-first landmark order, taken
 * when World Builder opens. Entities not in it yet, such as one just created,
 * follow in id order.
 */
let rank = new Map<string, number>();

/** Replace the order with the ids of a fresh nearest-first landmark readout. */
export function setBuilderOrder(ids: readonly string[]): void {
  rank = new Map(ids.map((id, index) => [id, index]));
}

/** Compare two builder entities by the current nearest-first order. */
export function compareBuilderEntities(left: { id: string }, right: { id: string }): number {
  const a = rank.get(left.id) ?? Infinity, b = rank.get(right.id) ?? Infinity;
  if (a !== b) return a < b ? -1 : 1;
  return left.id < right.id ? -1 : left.id > right.id ? 1 : 0;
}

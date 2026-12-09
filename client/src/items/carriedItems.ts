import type { WorldItem } from '../state/gameState';
import type { WorldState } from '../state/worldState';

const titleListFormatter = new Intl.ListFormat('en', {
  style: 'long',
  type: 'conjunction',
});

/** An item's title, followed by its quantity when it is a stack of several, as the grid writes it. */
export function itemTitle(item: Pick<WorldItem, 'title' | 'quantity'>): string {
  return (item.quantity ?? 1) > 1 ? `${item.title}, ${item.quantity}` : item.title;
}

function formatTitles(items: Iterable<WorldItem>): string {
  return titleListFormatter.format(Array.from(items, itemTitle));
}

/** Returns the items carried by the requested player in iteration order. */
export function getCarriedItems(items: Iterable<WorldItem>, carrierId: string | null): WorldItem[] {
  if (carrierId === null) return [];
  return Array.from(items).filter((item) => item.carrierId === carrierId);
}

/** Formats a carrying description for appending to a user's spoken or listed name. */
export function formatCarryingSuffix(items: Iterable<WorldItem>, carrierId: string | null): string {
  const carriedItems = getCarriedItems(items, carrierId);
  if (carriedItems.length === 0) return '';
  return `, carrying ${formatTitles(carriedItems)}`;
}

/** Describes the items carried by the local player. */
export function describeHeldItems(items: Iterable<WorldItem>, carrierId: string | null): string {
  const carriedItems = getCarriedItems(items, carrierId);
  if (carriedItems.length === 0) return 'You are holding nothing.';
  return `You are holding ${formatTitles(carriedItems)}.`;
}

/** Moves the items one person carries to that person's new square; the grid no longer sends each one per step. */
export function followCarrier(world: WorldState, carrierId: string, position: { x: number; y: number; z: number }): void {
  for (const item of getCarriedItems(world.items.values(), carrierId)) {
    if (item.x === position.x && item.y === position.y && item.z === position.z) continue;
    const moved: WorldItem = { ...item, x: position.x, y: position.y, z: position.z };
    if (item.endX !== undefined) moved.endX = item.endX + position.x - item.x;
    if (item.endY !== undefined) moved.endY = item.endY + position.y - item.y;
    if (item.endZ !== undefined) moved.endZ = item.endZ + position.z - item.z;
    world.upsert('items', moved);
  }
}

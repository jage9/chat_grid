import { createMenuCursor } from '../input/menuCursor';

export type SelectionContext = 'pickupDrop' | 'delete' | 'edit' | 'use' | 'secondaryUse' | 'inspect' | 'manage' | null;

/** One item interaction's targets and property cursor, shared by its menu and editor. */
export class ItemSelection {
  readonly propertyNavigation = createMenuCursor();
  #candidates: readonly string[] = [];
  #context: SelectionContext = null;
  #itemId: string | null = null;
  #propertyKeys: readonly string[] = [];

  get selectedItemIds(): readonly string[] { return this.#candidates; }
  get selectionContext(): SelectionContext { return this.#context; }
  get selectedItemId(): string | null { return this.#itemId; }
  get itemPropertyKeys(): readonly string[] { return this.#propertyKeys; }

  selectCandidates(context: Exclude<SelectionContext, null>, ids: readonly string[]): void {
    this.#context = context; this.#candidates = [...ids];
  }
  clearCandidates(): void { this.#context = null; this.#candidates = []; }

  openProperties(itemId: string, keys: readonly string[]): void {
    this.#itemId = itemId; this.#propertyKeys = [...keys];
    this.propertyNavigation.open(keys.map(id => ({ id })));
  }
  setPropertyKeys(keys: readonly string[]): void {
    this.#propertyKeys = [...keys]; this.propertyNavigation.reconcile(keys.map(id => ({ id })));
  }
  clearProperties(): void {
    this.#itemId = null; this.#propertyKeys = [];
    this.propertyNavigation.reset();
  }
  reset(): void { this.clearCandidates(); this.clearProperties(); }
}

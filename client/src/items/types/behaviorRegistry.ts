import { type IncomingMessage, type ItemInteractionAction } from '../../network/protocol';
import { itemSessionKindSchema } from '../../network/domains/items';
import { type WorldItem } from '../../state/gameState';
import type { WorldChange } from '../../state/worldState';
import type { GameMode } from '../../state/interfaceState';
import { type CommandDescriptor, type ModeInput } from '../../input/commandTypes';
import { createInteractionBehavior } from './interactionBehavior';
import { createItemEmitterBehavior } from './itemAudio';
import type { AudioLayerState } from '../../types/audio';
import type { SpatialAudioPosition } from '../../audio/audioEngine';
import type { MobileTextEntry } from '../../input/mobileController';
import { ItemAudioIndex } from './itemAudioIndex';
import { ITEM_AUDIO_ROLES, itemAudioId, itemAudioOwner } from '../../audio/worldAudioIdentity';
import { type ItemAudioBehavior, type ItemBehavior, type ItemBehaviorDeps, type ItemBehaviorPlugin, type ItemLocalAction } from './runtimeShared';

const AUDIO_REFRESH_MS = 500;
const packages = import.meta.glob<{ itemBehaviorPlugin: ItemBehaviorPlugin }>('./*/plugin.ts', { eager: true });
const interactionModes: readonly GameMode[] = ['itemInteraction', 'itemInteractionText'];
const installedPlugins = indexPlugins(Object.values(packages).map(entry => entry.itemBehaviorPlugin));

/** Query the declared geometry without constructing an item's runtime. */
export function getItemGeometryHooks(type: string) {
  return installedPlugins.get(type)?.geometry;
}

/** Validate package ownership before constructing any runtime resources. */
export function orderedBehaviorPlugins(plugins: readonly ItemBehaviorPlugin[]): ItemBehaviorPlugin[] {
  const ids = new Set<string>();
  const modes = new Set(interactionModes);
  const sessionKinds = new Set(['interaction']);
  const packets = new Set<IncomingMessage['type']>(['item_interaction_result', 'item_session_closed']);
  const commands = new Set<string>();
  for (const plugin of plugins) {
    if (!plugin.id.trim() || ids.has(plugin.id) || !Number.isFinite(plugin.order)) {
      throw new Error(`Invalid or duplicate item behavior: ${plugin.id}`);
    }
    ids.add(plugin.id);
    for (const kind of plugin.sessionKinds ?? []) {
      if (!itemSessionKindSchema.safeParse(kind).success || sessionKinds.has(kind)) {
        throw new Error(`Invalid or duplicate item session kind: ${kind}`);
      }
      sessionKinds.add(kind);
    }
    for (const packet of plugin.packets ?? []) {
      if (packets.has(packet)) throw new Error(`Duplicate item packet owner: ${packet}`);
      packets.add(packet);
    }
    for (const command of plugin.commands ?? []) {
      if (commands.has(command)) throw new Error(`Duplicate item command owner: ${command}`);
      commands.add(command);
    }
    for (const mode of plugin.modes ?? []) {
      if (mode.startsWith('item:') && /^item:([^/\s]+)\/[^/\s]+$/.exec(mode)?.[1] !== plugin.id) {
        throw new Error(`Invalid item mode namespace: ${mode}`);
      }
      if (modes.has(mode)) throw new Error(`Duplicate item mode owner: ${mode}`);
      modes.add(mode);
    }
  }
  return [...plugins].sort((a, b) => a.order - b.order || a.id.localeCompare(b.id));
}

function indexPlugins(plugins: readonly ItemBehaviorPlugin[]) {
  return new Map(orderedBehaviorPlugins(plugins).map(plugin => [plugin.id, plugin]));
}

/** Runtime registry that composes all per-item client behavior modules. */
export class ItemBehaviorRegistry {
  private readonly plugins: ReadonlyMap<string, ItemBehaviorPlugin>;
  private readonly behaviors: ItemBehavior[] = [];
  private readonly commandOwners = new Map<string, ItemBehavior>();
  private readonly packetOwners = new Map<IncomingMessage['type'], ItemBehavior>();
  private readonly modeOwners = new Map<GameMode, ItemBehavior>();
  private readonly sessionOwners = new Map<string, { behavior: ItemBehavior; modes: readonly GameMode[] }>();
  private ownsResources = true;
  private readonly audioIndex = new ItemAudioIndex<ItemAudioBehavior>();
  private readonly carriedAudioItems = new Map<string, Set<string>>();
  private stopWorldChanges: (() => void) | undefined;
  private audioGeneration = 0;
  private audioRefresh: Promise<void> | undefined;
  private audioRefreshPending = false;
  private lastAudioRefreshAt = -Infinity;
  private lastAudioTile = '';
  private stopSpatialUpdates: (() => void) | undefined;

  constructor(private readonly deps: ItemBehaviorDeps, plugins?: readonly ItemBehaviorPlugin[]) {
    this.plugins = plugins ? indexPlugins(plugins) : installedPlugins;
    try {
      for (const plugin of this.plugins.values()) {
        if (!plugin.create) {
          if (plugin.sessionKinds?.length || plugin.modes?.length || plugin.packets?.length || plugin.commands?.length || plugin.ownsItemPlayback) {
            throw new Error(`Missing item runtime: ${plugin.id}`);
          }
          continue;
        }
        const behavior = plugin.create(deps);
        this.behaviors.push(behavior);
        if ((plugin.packets?.length || plugin.sessionKinds?.length) && !behavior.onIncomingMessage) throw new Error(`Missing packet handler: ${plugin.id}`);
        if (plugin.commands?.length && !behavior.runModeCommand) throw new Error(`Missing command handler: ${plugin.id}`);
        if (plugin.ownsItemPlayback && !behavior.audio) throw new Error(`Missing item playback runtime: ${plugin.id}`);
        for (const packet of plugin.packets ?? []) this.packetOwners.set(packet, behavior);
        for (const command of plugin.commands ?? []) this.commandOwners.set(command, behavior);
        for (const mode of plugin.modes ?? []) this.modeOwners.set(mode, behavior);
        for (const kind of plugin.sessionKinds ?? []) this.sessionOwners.set(kind, { behavior, modes: plugin.modes ?? [] });
      }
      this.behaviors.push(createItemEmitterBehavior(deps, item => !this.plugins.get(item.type)?.ownsItemPlayback));
      const interaction = createInteractionBehavior(deps);
      this.behaviors.push(interaction);
      this.openInteraction = interaction.open;
      for (const mode of interactionModes) this.modeOwners.set(mode, interaction);
      this.sessionOwners.set('interaction', { behavior: interaction, modes: interactionModes });
    } catch (error) {
      try { this.cleanup(); } catch (cleanup) { throw new AggregateError([error, cleanup], 'Item construction failed'); }
      throw error;
    }
  }

  /** Open a server-authored interaction view on an item, such as its rules. */
  openInteraction: (itemId: string, action: ItemInteractionAction) => void = () => {};

  /** Include a package-specific detail in a property announcement when one applies. */
  formatPropertyEcho(previous: WorldItem, item: WorldItem, field: string, value: string): string {
    const plugin = this.plugins.get(item.type);
    return plugin?.formatPropertyEcho?.(previous, item, field, value) ?? value;
  }

  /** Runs per-item initialization hooks after app bootstrap. */
  async initialize(): Promise<void> {
    this.ownsResources = true;
    try {
      for (const behavior of this.behaviors) await behavior.onInit?.();
    } catch (error) {
      this.cleanup();
      throw new AggregateError([error], 'Item initialization failed');
    }
  }

  /** Runs all per-item teardown hooks during disconnect/reset flows. */
  cleanup(): void {
    if (!this.ownsResources) return;
    this.ownsResources = false;
    this.resetWorld();
  }

  /** Release session resources before disconnect or replacing the world snapshot. */
  resetWorld(): void {
    this.stopWorldChanges?.();
    this.stopWorldChanges = undefined;
    this.audioIndex.clear();
    this.carriedAudioItems.clear();
    const errors: unknown[] = [];
    this.resetAudioPlayback(errors);
    for (const behavior of [...this.behaviors].reverse()) {
      try { behavior.onCleanup?.(); } catch (error) { errors.push(error); }
    }
    if (errors.length) console.error('Item cleanup failed', new AggregateError(errors, 'Item cleanup failed'));
  }

  private resetAudioPlayback(errors: unknown[]): void {
    this.audioGeneration++;
    this.audioRefresh = undefined;
    this.audioRefreshPending = false;
    this.lastAudioRefreshAt = -Infinity;
    this.lastAudioTile = '';
    this.stopSpatialUpdates?.();
    this.stopSpatialUpdates = undefined;
    for (const behavior of [...this.behaviors].reverse()) {
      try { behavior.audio?.runtime.cleanupAll(); } catch (error) { errors.push(error); }
    }
  }

  private rebuildAudioIndex(items: Iterable<WorldItem>): void {
    this.audioIndex.clear();
    this.carriedAudioItems.clear();
    for (const item of items) {
      this.updateCarrier(item.id, undefined, item.carrierId);
      this.indexAudioItem(item);
    }
  }

  private updateCarrier(itemId: string, previous?: string | null, current?: string | null): void {
    if (previous === current) return;
    if (previous) {
      const items = this.carriedAudioItems.get(previous);
      items?.delete(itemId);
      if (items?.size === 0) this.carriedAudioItems.delete(previous);
    }
    if (current) {
      let items = this.carriedAudioItems.get(current);
      if (!items) {
        items = new Set();
        this.carriedAudioItems.set(current, items);
      }
      items.add(itemId);
    }
  }

  private indexAudioItem(item: WorldItem): void {
    const carrier = item.carrierId ? this.deps.state.world.peers.get(item.carrierId) : undefined;
    const placements = [];
    for (const { audio } of this.behaviors) {
      if (!audio) continue;
      const bounds = audio.runtime.admissionBounds(item);
      if (!bounds) continue;
      placements.push({ owner: audio, bounds });
      if (carrier && (carrier.x !== item.x || carrier.y !== item.y)) {
        // Position packets can arrive before the corresponding carried-item update.
        const dx = carrier.x - item.x, dy = carrier.y - item.y;
        placements.push({ owner: audio, bounds: {
          minX: bounds.minX + dx, minY: bounds.minY + dy, maxX: bounds.maxX + dx, maxY: bounds.maxY + dy,
        } });
      }
    }
    for (const retired of this.audioIndex.update(item.id, placements)) retired.runtime.cleanup(item.id);
  }

  private onAudioWorldChange(change: WorldChange): void {
    if (change.kind === 'replace') {
      const errors: unknown[] = [];
      this.resetAudioPlayback(errors);
      this.rebuildAudioIndex(change.current.items.values());
      if (errors.length) console.error('Item audio cleanup failed', new AggregateError(errors));
    } else if (change.collection === 'items') {
      this.updateCarrier(change.id, change.previous?.carrierId, change.current?.carrierId);
      if (change.kind === 'remove') {
        const errors: unknown[] = [];
        for (const owner of this.audioIndex.remove(change.id)) {
          try { owner.runtime.cleanup(change.id); } catch (error) { errors.push(error); }
        }
        for (const behavior of this.behaviors) {
          try { behavior.onItemRemoved?.(change.id); } catch (error) { errors.push(error); }
        }
        if (errors.length) console.error('Item audio removal failed', change.id, new AggregateError(errors));
      } else if (change.current) {
        this.indexAudioItem(change.current);
      }
    } else if (change.collection === 'peers'
      && (change.previous?.x !== change.current?.x || change.previous?.y !== change.current?.y)) {
      for (const id of this.carriedAudioItems.get(change.id) ?? []) {
        const item = this.deps.state.world.items.get(id);
        if (item) this.indexAudioItem(item);
      }
    }
  }

  /** Reconcile source admission after movement, item changes, and layer changes. */
  refreshAudio(force = false, listener = this.deps.listener()): Promise<void> {
    if (!this.deps.isSessionRunning()) return Promise.resolve();
    const now = Date.now();
    const tile = `${Math.round(listener.x)},${Math.round(listener.y)},${Math.round(listener.z)}`;
    if (!force && tile === this.lastAudioTile && now - this.lastAudioRefreshAt < AUDIO_REFRESH_MS) {
      return Promise.resolve();
    }
    if (this.audioRefresh) {
      this.audioRefreshPending = true;
      return this.audioRefresh;
    }
    if (!this.stopWorldChanges) {
      this.rebuildAudioIndex(this.deps.state.world.items.values());
      this.stopWorldChanges = this.deps.state.world.subscribe(change => this.onAudioWorldChange(change));
    }
    this.stopSpatialUpdates ??= this.deps.audio.registerSpatialUpdater(position => this.updateSpatialAudio(position));
    const generation = this.audioGeneration;
    this.lastAudioTile = tile;
    this.lastAudioRefreshAt = now;
    const isCurrentItem = (item: WorldItem) => generation === this.audioGeneration && this.deps.state.world.items.get(item.id) === item;
    this.audioRefresh = Promise.resolve().then(async () => {
      if (generation !== this.audioGeneration) return;
      const candidates = this.audioIndex.query(listener);
      const preparation = this.deps.audioPreparation?.() ?? null;
      for (const anchor of preparation?.ids ?? []) {
        const id = itemAudioOwner(anchor);
        if (id) this.audioIndex.include(candidates, id);
      }
      const prepared = (item: WorldItem) => !!preparation && ITEM_AUDIO_ROLES.some(role => preparation.ids.has(itemAudioId(item.id, role)));
      const { player } = this.deps.state;
      for (const id of this.carriedAudioItems.get(player.id ?? '') ?? []) this.audioIndex.include(candidates, id);
      if (player.elevatorItemId) this.audioIndex.include(candidates, player.elevatorItemId);
      for (const { audio } of this.behaviors) {
        if (generation !== this.audioGeneration) return;
        if (!audio) continue;
        const active = new Set(audio.runtime.activeItemIds());
        // During a teleport, open only the sources the grid prepared for the trip.
        const ids = new Set([...candidates.get(audio) ?? []].filter(id => {
          const item = this.deps.state.world.items.get(id);
          return !preparation || (item !== undefined && prepared(item));
        }));
        for (const id of active) ids.add(id);
        const items = Array.from(ids, id => this.deps.state.world.items.get(id)).filter(item => item !== undefined);
        await audio.runtime.sync(items, listener, isCurrentItem, prepared);
      }
    }).finally(() => {
      if (generation !== this.audioGeneration) return;
      this.audioRefresh = undefined;
      if (!this.audioRefreshPending) return;
      this.audioRefreshPending = false;
      return this.refreshAudio(true);
    });
    return this.audioRefresh;
  }

  private updateSpatialAudio(listener: SpatialAudioPosition): void {
    const { items } = this.deps.state.world;
    for (const { audio, onSpatialAudio } of this.behaviors) {
      audio?.runtime.updateSpatialAudio(items, listener);
      onSpatialAudio?.(listener);
    }
  }

  /** Apply the device's latest layer snapshot before refreshing active sources. */
  async applyAudioLayers(layers: Readonly<AudioLayerState>): Promise<void> {
    for (const { audio } of this.behaviors) {
      if (audio) audio.runtime.setLayerEnabled(layers[audio.layer]);
    }
    await this.refreshAudio(true);
  }

  getLocalItemActions(item: WorldItem): ItemLocalAction[] {
    return this.behaviors.flatMap(behavior => behavior.getLocalItemActions?.(item) ?? []);
  }

  /** Forwards incoming messages to behavior-specific use-result hooks. */
  onUseResultMessage(message: IncomingMessage): void {
    for (const behavior of this.behaviors) {
      behavior.onUseResultMessage?.(message);
    }
  }

  /** Lets item behaviors consume custom action-result status handling. */
  onActionResultStatus(message: Extract<IncomingMessage, { type: 'item_action_result' }>): boolean {
    for (const behavior of this.behaviors) {
      if (behavior.onActionResultStatus?.(message)) {
        return true;
      }
    }
    return false;
  }

  /** Runs per-item world-update hooks after state changes. */
  onWorldUpdate(): void {
    for (const behavior of this.behaviors) {
      behavior.onWorldUpdate?.();
    }
  }

  /** Routes property preview changes into per-item behavior hooks. */
  onPropertyPreviewChange(item: WorldItem, key: string, value: unknown): void {
    for (const behavior of this.behaviors) {
      behavior.onPropertyPreviewChange?.(item, key, value);
    }
  }

  /** Gives item behaviors first chance to handle mode input. */
  handleModeInput(mode: GameMode, input: ModeInput): boolean {
    for (const behavior of this.behaviorsForMode(mode)) {
      if (behavior.handleModeInput?.(mode, input)) {
        return true;
      }
    }
    return false;
  }

  /** Gives item behaviors first chance to handle mode key-up events. */
  handleModeKeyUp(mode: GameMode, input: Pick<ModeInput, 'code' | 'shiftKey'>): boolean {
    for (const behavior of this.behaviorsForMode(mode)) {
      if (behavior.handleModeKeyUp?.(mode, input)) {
        return true;
      }
    }
    return false;
  }

  /** Releases keys that item behaviors still treat as held, such as after the window loses focus. */
  releaseHeldKeys(): void {
    for (const behavior of this.behaviors) {
      behavior.releaseHeldKeys?.();
    }
  }

  /** Returns whether any item-owned mode supports opening the command palette. */
  canOpenModeCommandPalette(mode: GameMode): boolean {
    for (const behavior of this.behaviorsForMode(mode)) {
      if (behavior.canOpenModeCommandPalette?.(mode)) {
        return true;
      }
    }
    return false;
  }

  /** Refresh an open palette only for packets that belong to its active behavior. */
  shouldRefreshModeCommands(mode: GameMode, message: IncomingMessage): boolean {
    const owner = this.packetOwners.get(message.type);
    return owner ? owner.canOpenModeCommandPalette?.(mode) ?? false : this.canOpenModeCommandPalette(mode);
  }

  /** Resolves an optional suspended mode that still wants key-up events while another overlay is active. */
  getModeKeyUpTarget(activeMode: GameMode, returnMode: GameMode): GameMode | null {
    for (const behavior of this.behaviors) {
      const target = behavior.getModeKeyUpTarget?.(activeMode, returnMode);
      if (target) {
        return target;
      }
    }
    return null;
  }

  /** Returns palette-visible commands for the active item-owned mode, if any. */
  onModeCommandsOpen(mode: GameMode): void {
    for (const behavior of this.behaviorsForMode(mode)) behavior.onModeCommandsOpen?.(mode);
  }

  /** Returns the most recently accepted commands for the active item-owned mode. */
  getModeCommands(mode: GameMode): Array<CommandDescriptor & { run?: () => void }> {
    const commands: Array<CommandDescriptor & { run?: () => void }> = [];
    for (const behavior of this.behaviorsForMode(mode)) {
      const next = behavior.getModeCommands?.(mode);
      if (next && next.length > 0) {
        commands.push(...next);
      }
    }
    const ids = new Set<string>();
    for (const command of commands) {
      if (ids.has(command.id)) throw new Error(`Duplicate item command: ${command.id}`);
      ids.add(command.id);
    }
    return commands;
  }

  /** Return an item-owned editor for shared keyboard, paste and touch controls. */
  getTextEntry(): MobileTextEntry | null {
    for (const behavior of this.behaviors) {
      const entry = behavior.getTextEntry?.();
      if (entry) return entry;
    }
    return null;
  }

  /** Runs an item-owned mode command by id, returning true when handled. */
  runModeCommand(mode: GameMode, commandId: string): boolean {
    const owner = this.commandOwners.get(commandId);
    if (owner) return owner.runModeCommand?.(mode, commandId) ?? false;
    for (const behavior of this.behaviorsForMode(mode)) {
      if (behavior.runModeCommand?.(mode, commandId)) {
        return true;
      }
    }
    return false;
  }

  /** Gives item behaviors a chance to consume custom incoming packets. */
  async onIncomingMessage(message: IncomingMessage): Promise<boolean> {
    if (message.type === 'item_session_closed' || message.type === 'item_interaction_result') {
      const kind = message.type === 'item_session_closed' ? message.kind : message.sessionKind;
      return this.sessionOwners.get(kind)?.behavior.onIncomingMessage?.(message) ?? false;
    }
    const owner = this.packetOwners.get(message.type);
    if (owner?.onIncomingMessage) return owner.onIncomingMessage(message);
    for (const behavior of this.behaviors) {
      if (behavior.onIncomingMessage && await behavior.onIncomingMessage(message)) {
        return true;
      }
    }
    return false;
  }

  /** Return the navigation modes owned by the package handling this session. */
  sessionModes(kind: string): readonly GameMode[] {
    return this.sessionOwners.get(kind)?.modes ?? [];
  }

  private behaviorsForMode(mode: GameMode): readonly ItemBehavior[] {
    const owner = this.modeOwners.get(mode);
    return owner ? [owner] : this.behaviors;
  }

  /** Notifies behaviors that a peer left so they can release sender-owned runtime state. */
  onPeerLeft(senderId: string): void {
    for (const behavior of this.behaviors) {
      behavior.onPeerLeft?.(senderId);
    }
  }
}

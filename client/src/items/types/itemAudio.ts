import { normalizeDegrees } from '../../audio/spatial';
import { itemAudioId } from '../../audio/worldAudioIdentity';
import { ItemEmitRuntime } from '../../audio/itemEmitRuntime';
import type { WorldItem } from '../../state/gameState';
import { getItemTypeGlobalProperties } from '../itemRegistry';
import type { ItemBehavior, ItemBehaviorDeps, ItemLocalAction } from './runtimeShared';

/** Resolve effective spatial audio settings from item fields and their type defaults. */
export function getItemSpatialConfig(item: WorldItem): { range: number; directional: boolean; facingDeg: number } {
  const defaults = getItemTypeGlobalProperties(item.type);
  const itemRange = Number(item.params.emitRange);
  const configuredRange = Number.isFinite(itemRange) && itemRange > 0 ? itemRange : Number(defaults.emitRange);
  const range = Number.isFinite(configuredRange) && configuredRange > 0 ? configuredRange : 15;
  const directional = typeof item.params.directional === 'boolean' ? item.params.directional : defaults.directional === true;
  const facing = Number(item.params.facing ?? 0);
  return { range, directional, facingDeg: Number.isFinite(facing) ? normalizeDegrees(facing) : 0 };
}

export function reportItemPlaybackFailure(items: ReadonlyMap<string, WorldItem>, itemId: string): void {
  const item = items.get(itemId);
  if (item) console.warn('Item audio playback failed', item.id, item.title);
}

/** Offer a device-local retry and recheck its availability when the menu runs it. */
export function retryAudioAction(
  deps: ItemBehaviorDeps,
  runtime: Pick<ItemEmitRuntime, 'retry' | 'canRetry'>,
  itemId: string,
  ownsPlayback: (item: WorldItem) => boolean,
): ItemLocalAction[] {
  const canRetry = () => {
    const item = deps.state.world.items.get(itemId);
    return item && ownsPlayback(item) && runtime.canRetry(itemId);
  };
  if (!canRetry()) return [];
  return [{
    id: 'retry_audio', label: 'Retry audio', shortcut: '', section: 'Item actions',
    tooltip: 'Retry playback on this device.',
    run: () => {
      if (!canRetry()) return;
      runtime.retry(itemId);
      deps.updateStatus('Retrying audio.');
    },
  }];
}

/** Provide ordinary emit and playlist playback for item types without a custom source. */
export function createItemEmitterBehavior(deps: ItemBehaviorDeps, ownsPlayback: (item: WorldItem) => boolean): ItemBehavior {
  const runtime = new ItemEmitRuntime(deps.audio, deps.resolveSoundUrl, getItemSpatialConfig,
    (item) => deps.itemAcousticMix(itemAudioId(item.id)),
    ownsPlayback, (id) => reportItemPlaybackFailure(deps.state.world.items, id));
  return {
    audio: { layer: 'item', runtime },
    getLocalItemActions: (item) => retryAudioAction(deps, runtime, item.id, ownsPlayback),
  };
}

import { itemAudioId } from '../../../audio/worldAudioIdentity';
import { getItemSpatialConfig, reportItemPlaybackFailure, retryAudioAction } from '../itemAudio';
import type { ItemBehaviorPlugin } from '../runtimeShared';
import { RadioStationRuntime } from './runtime';

/** Own the station's shared stream, positioned outputs, and local retry. */
export const itemBehaviorPlugin: ItemBehaviorPlugin = {
  id: 'radio_station',
  order: 10,
  ownsItemPlayback: true,
  create(deps) {
    const runtime = new RadioStationRuntime(deps.audio, getItemSpatialConfig,
      (item) => deps.itemAcousticMix(itemAudioId(item.id)),
      deps.resolveSoundUrl, (id) => reportItemPlaybackFailure(deps.state.world.items, id));
    return {
      audio: { layer: 'media', runtime },
      getLocalItemActions: (item) => item.type === 'radio_station'
        ? retryAudioAction(deps, runtime, item.id, current => current.type === 'radio_station')
        : [],
    };
  },
};

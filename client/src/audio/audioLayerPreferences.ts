import type { SettingsStore } from '../settings/settingsStore';
import type { AudioLayerState } from '../types/audio';

type Layers = Readonly<AudioLayerState>;

/** Own local layer choices and reconcile their playback projection in order. */
export function createAudioLayerPreferences(deps: {
  settings: Pick<SettingsStore, 'loadAudioLayers' | 'saveAudioLayers'>;
  apply: (layers: Layers, isCurrent: () => boolean) => Promise<void>;
}) {
  let layers: Layers = Object.freeze(deps.settings.loadAudioLayers());
  let requested = 0;
  let applying: Promise<void> | undefined;

  function apply(): Promise<void> {
    requested += 1;
    applying ??= Promise.resolve().then(async () => {
      try {
        for (;;) {
          const version = requested;
          const isCurrent = () => version === requested;
          try {
            await deps.apply(layers, isCurrent);
          } catch (error) {
            if (isCurrent()) throw error;
          }
          if (isCurrent()) return;
        }
      } finally {
        applying = undefined;
      }
    });
    return applying;
  }

  return {
    getSnapshot: () => layers,
    isEnabled: (layer: string) => Object.hasOwn(layers, layer) ? layers[layer as keyof AudioLayerState] : true,
    toggle(layer: keyof AudioLayerState): boolean {
      const enabled = !layers[layer];
      layers = Object.freeze({ ...layers, [layer]: enabled });
      deps.settings.saveAudioLayers(layers);
      return enabled;
    },
    apply,
  };
}

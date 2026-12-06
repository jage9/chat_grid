import type { SpatialMode } from '../audio/spatial';
import type { AudioLayerState } from '../types/audio';

const EFFECT_LEVELS_STORAGE_KEY = 'chatGridEffectLevels';
const AUDIO_INPUT_STORAGE_KEY = 'chatGridAudioInputDeviceId';
const AUDIO_OUTPUT_STORAGE_KEY = 'chatGridAudioOutputDeviceId';
const AUDIO_INPUT_NAME_STORAGE_KEY = 'chatGridAudioInputDeviceName';
const AUDIO_OUTPUT_NAME_STORAGE_KEY = 'chatGridAudioOutputDeviceName';
const SPATIAL_MODE_STORAGE_KEY = 'chatGridSpatialMode';
const AUDIO_OUTPUT_MODE_STORAGE_KEY = 'chatGridAudioOutputMode';
const AUDIO_LAYER_STATE_STORAGE_KEY = 'chatGridAudioLayers';
const MIC_INPUT_GAIN_STORAGE_KEY = 'chatGridMicInputGain';
const MASTER_VOLUME_STORAGE_KEY = 'chatGridMasterVolume';
const PEER_LISTEN_GAINS_STORAGE_KEY = 'chatGridPeerListenGains';
const VOICE_MUTES_STORAGE_KEY = 'chatGridVoiceMutes';
const NICKNAME_STORAGE_KEY = 'spatialChatNickname';
const AUTH_USERNAME_STORAGE_KEY = 'chatGridAuthUsername';
const LEGACY_AUTH_SESSION_TOKEN_STORAGE_KEY = 'chatGridAuthSessionToken';
const MOBILE_CONTROLS_ENABLED_STORAGE_KEY = 'chatGridMobileControlsEnabled';
const MOBILE_CONTROLS_EXPANDED_STORAGE_KEY = 'chatGridMobileControlsExpanded';

type DevicePreference = {
  id: string;
  name: string;
};

type AudioDevicePreferences = {
  input: DevicePreference;
  output: DevicePreference;
};

/**
 * Wraps localStorage reads/writes for client user settings.
 */
export class SettingsStore {
  loadVoiceMutes(scope: string): string[] {
    try {
      const parsed: unknown = JSON.parse(localStorage.getItem(VOICE_MUTES_STORAGE_KEY) || '{}');
      if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) return [];
      const values: unknown = (parsed as Record<string, unknown>)[scope];
      return Array.isArray(values) ? values.filter((value): value is string => typeof value === 'string' && value.length > 0) : [];
    } catch {
      return [];
    }
  }

  saveVoiceMutes(scope: string, userIds: string[]): void {
    try {
      let scopes: Record<string, unknown> = {};
      try {
        const parsed: unknown = JSON.parse(localStorage.getItem(VOICE_MUTES_STORAGE_KEY) || '{}');
        if (parsed && typeof parsed === 'object' && !Array.isArray(parsed)) scopes = parsed as Record<string, unknown>;
      } catch { /* Replace malformed preferences with the current scope. */ }
      localStorage.setItem(VOICE_MUTES_STORAGE_KEY, JSON.stringify({ ...scopes, [scope]: userIds }));
    } catch { /* Keep the in-memory choice when browser storage is unavailable. */ }
  }

  loadEffectLevels(): Partial<Record<'reverb' | 'echo' | 'flanger' | 'high_pass' | 'low_pass' | 'off', number>> | null {
    const raw = localStorage.getItem(EFFECT_LEVELS_STORAGE_KEY);
    if (!raw) return null;
    try {
      return JSON.parse(raw) as Partial<Record<'reverb' | 'echo' | 'flanger' | 'high_pass' | 'low_pass' | 'off', number>>;
    } catch {
      return null;
    }
  }

  saveEffectLevels(levels: Record<string, number>): void {
    localStorage.setItem(EFFECT_LEVELS_STORAGE_KEY, JSON.stringify(levels));
  }

  loadAudioLayers(): AudioLayerState {
    const raw = localStorage.getItem(AUDIO_LAYER_STATE_STORAGE_KEY);
    if (!raw) {
      return { voice: true, item: true, media: true, world: true, navigation: true };
    }
    try {
      const parsed = JSON.parse(raw) as Partial<AudioLayerState>;
      return {
        voice: parsed.voice !== false,
        item: parsed.item !== false,
        media: parsed.media !== false,
        world: parsed.world !== false,
        navigation: parsed.navigation !== false,
      };
    } catch {
      return { voice: true, item: true, media: true, world: true, navigation: true };
    }
  }

  saveAudioLayers(layers: AudioLayerState): void {
    localStorage.setItem(AUDIO_LAYER_STATE_STORAGE_KEY, JSON.stringify(layers));
  }

  loadMicInputGain(): number | null {
    const raw = localStorage.getItem(MIC_INPUT_GAIN_STORAGE_KEY);
    if (!raw) return null;
    const parsed = Number(raw);
    return Number.isFinite(parsed) ? parsed : null;
  }

  saveMicInputGain(value: number): void {
    localStorage.setItem(MIC_INPUT_GAIN_STORAGE_KEY, String(value));
  }

  loadMasterVolume(): number | null {
    const raw = localStorage.getItem(MASTER_VOLUME_STORAGE_KEY);
    if (!raw) return null;
    const parsed = Number(raw);
    return Number.isFinite(parsed) ? parsed : null;
  }

  saveMasterVolume(value: number): void {
    localStorage.setItem(MASTER_VOLUME_STORAGE_KEY, String(value));
  }

  loadPeerListenGains(): Record<string, number> {
    const raw = localStorage.getItem(PEER_LISTEN_GAINS_STORAGE_KEY);
    if (!raw) return {};
    try {
      const parsed = JSON.parse(raw) as Record<string, unknown>;
      const normalized: Record<string, number> = {};
      for (const [key, value] of Object.entries(parsed)) {
        const numeric = Number(value);
        if (!key || !Number.isFinite(numeric)) continue;
        normalized[key] = numeric;
      }
      return normalized;
    } catch {
      return {};
    }
  }

  savePeerListenGains(values: Record<string, number>): void {
    localStorage.setItem(PEER_LISTEN_GAINS_STORAGE_KEY, JSON.stringify(values));
  }

  loadNickname(): string {
    return localStorage.getItem(NICKNAME_STORAGE_KEY) || '';
  }

  saveNickname(value: string): void {
    localStorage.setItem(NICKNAME_STORAGE_KEY, value);
  }

  loadAuthSessionToken(): string {
    // Session token now lives in an HttpOnly cookie managed by the server.
    localStorage.removeItem(LEGACY_AUTH_SESSION_TOKEN_STORAGE_KEY);
    return '';
  }

  saveAuthSessionToken(token: string): void {
    void token;
    localStorage.removeItem(LEGACY_AUTH_SESSION_TOKEN_STORAGE_KEY);
  }

  loadAuthUsername(): string {
    return localStorage.getItem(AUTH_USERNAME_STORAGE_KEY) || '';
  }

  saveAuthUsername(username: string): void {
    if (username) {
      localStorage.setItem(AUTH_USERNAME_STORAGE_KEY, username);
      return;
    }
    localStorage.removeItem(AUTH_USERNAME_STORAGE_KEY);
  }

  loadSpatialMode(): SpatialMode {
    return localStorage.getItem(SPATIAL_MODE_STORAGE_KEY) === 'hrtf' ? 'hrtf' : 'standard';
  }

  saveSpatialMode(value: SpatialMode): void {
    localStorage.setItem(SPATIAL_MODE_STORAGE_KEY, value);
  }

  loadOutputMode(): 'mono' | 'stereo' {
    return localStorage.getItem(AUDIO_OUTPUT_MODE_STORAGE_KEY) === 'mono' ? 'mono' : 'stereo';
  }

  saveOutputMode(value: 'mono' | 'stereo'): void {
    localStorage.setItem(AUDIO_OUTPUT_MODE_STORAGE_KEY, value);
  }

  loadMobileControlsEnabled(): boolean | null {
    const raw = localStorage.getItem(MOBILE_CONTROLS_ENABLED_STORAGE_KEY);
    if (raw === null) return null;
    return raw === 'true';
  }

  saveMobileControlsEnabled(value: boolean): void {
    localStorage.setItem(MOBILE_CONTROLS_ENABLED_STORAGE_KEY, String(value));
  }

  loadMobileControlsExpanded(): boolean {
    return localStorage.getItem(MOBILE_CONTROLS_EXPANDED_STORAGE_KEY) !== 'false';
  }

  saveMobileControlsExpanded(value: boolean): void {
    localStorage.setItem(MOBILE_CONTROLS_EXPANDED_STORAGE_KEY, String(value));
  }

  loadAudioDevicePreferences(): AudioDevicePreferences {
    return {
      input: {
        id: localStorage.getItem(AUDIO_INPUT_STORAGE_KEY) || '',
        name: localStorage.getItem(AUDIO_INPUT_NAME_STORAGE_KEY) || '',
      },
      output: {
        id: localStorage.getItem(AUDIO_OUTPUT_STORAGE_KEY) || '',
        name: localStorage.getItem(AUDIO_OUTPUT_NAME_STORAGE_KEY) || '',
      },
    };
  }

  savePreferredInput(id: string, name: string): void {
    localStorage.setItem(AUDIO_INPUT_STORAGE_KEY, id);
    localStorage.setItem(AUDIO_INPUT_NAME_STORAGE_KEY, name);
  }

  savePreferredOutput(id: string, name: string): void {
    localStorage.setItem(AUDIO_OUTPUT_STORAGE_KEY, id);
    localStorage.setItem(AUDIO_OUTPUT_NAME_STORAGE_KEY, name);
  }
}

export { NICKNAME_STORAGE_KEY };

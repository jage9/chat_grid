// @vitest-environment jsdom
import { beforeEach, describe, expect, it } from 'vitest';
import { SettingsStore } from './settingsStore';
import { resolveMainModeCommand } from '../input/mainCommandRouter';

beforeEach(() => localStorage.clear());
describe('HRTF preference and shortcut', () => {
  it('defaults to standard and remembers either choice', () => {
    const settings = new SettingsStore();
    expect(settings.loadSpatialMode()).toBe('standard');
    settings.saveSpatialMode('hrtf');
    expect(new SettingsStore().loadSpatialMode()).toBe('hrtf');
    settings.saveSpatialMode('standard');
    expect(new SettingsStore().loadSpatialMode()).toBe('standard');
  });
  it('keeps plain 4 for world audio and assigns Shift+4 to HRTF', () => {
    expect(resolveMainModeCommand('Digit4', false)).toBe('toggleWorldLayer');
    expect(resolveMainModeCommand('Digit4', true)).toBe('toggleHrtf');
  });
});

describe('Navigation layer preference', () => {
  it('defaults to on for older settings and remembers either choice', () => {
    localStorage.setItem('chatGridAudioLayers', JSON.stringify({ world: false }));
    const settings = new SettingsStore();
    const layers = settings.loadAudioLayers();
    expect(layers).toMatchObject({ navigation: true, world: false });
    settings.saveAudioLayers({ ...layers, navigation: false });
    expect(new SettingsStore().loadAudioLayers()).toMatchObject({ navigation: false, world: false });
    settings.saveAudioLayers({ ...layers, navigation: true });
    expect(new SettingsStore().loadAudioLayers().navigation).toBe(true);
  });
});

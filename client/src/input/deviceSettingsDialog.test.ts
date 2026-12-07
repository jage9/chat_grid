// @vitest-environment jsdom

import { expect, it, vi } from 'vitest';
import { createDeviceSettingsDialog } from './deviceSettingsDialog';

it('releases the pending settings capture, skips stale device changes and restores focus', async () => {
  document.body.innerHTML = '<button>Settings</button><div class="hidden"><select></select></div>';
  const button = document.querySelector('button')!;
  const dialog = document.querySelector('div')!;
  const firstControl = document.querySelector('select')!;
  let complete!: (ready: boolean) => void;
  const pending = new Promise<boolean>(resolve => { complete = resolve; });
  const releaseCapture = vi.fn(), populateDevices = vi.fn(async () => {});
  const settings = createDeviceSettingsDialog({
    dialog, firstControl, fallbackFocus: () => button,
    ownsCapture: () => true, canCapture: () => true, ensureCapture: () => pending,
    canReleaseCapture: () => true, releaseCapture, populateDevices,
  });
  button.focus();
  settings.open();
  settings.open();
  expect(document.activeElement).toBe(firstControl);
  settings.close();
  settings.close();
  expect(document.activeElement).toBe(button);
  expect(releaseCapture).toHaveBeenCalledOnce();
  complete(true);
  await pending;
  expect(populateDevices).not.toHaveBeenCalled();
});

import { writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { defineConfig, devices } from '@playwright/test';

// A loud 440 Hz tone replaces Chromium's near-silent fake microphone.
const tone = join(tmpdir(), 'chgrid-e2e-tone.wav');
const rate = 48000;
const samples = Buffer.alloc(rate * 2);
for (let i = 0; i < rate; i++) samples.writeInt16LE(Math.round(12000 * Math.sin(2 * Math.PI * 440 * i / rate)), i * 2);
const header = Buffer.alloc(44);
header.write('RIFF', 0); header.writeUInt32LE(36 + samples.length, 4); header.write('WAVEfmt ', 8);
header.writeUInt32LE(16, 16); header.writeUInt16LE(1, 20); header.writeUInt16LE(1, 22);
header.writeUInt32LE(rate, 24); header.writeUInt32LE(rate * 2, 28); header.writeUInt16LE(2, 32); header.writeUInt16LE(16, 34);
header.write('data', 36); header.writeUInt32LE(samples.length, 40);
writeFileSync(tone, Buffer.concat([header, samples]));

// Ports sit away from the usual dev ports so a running local grid is untouched.
const gridPort = process.env.CHGRID_E2E_PORT ??= '8865';
const web = 'http://127.0.0.1:5273';
process.env.CHGRID_E2E_ORIGIN = web;
process.env.CHGRID_E2E_PASSWORD ??= 'e2e-password';

export default defineConfig({
  testDir: 'e2e',
  fullyParallel: false,
  workers: 1,
  forbidOnly: !!process.env.CI,
  retries: 0,
  reporter: process.env.CI ? [['list'], ['github']] : 'list',
  use: {
    baseURL: web,
    trace: 'retain-on-failure',
    ...devices['Desktop Chrome'],
    launchOptions: { args: ['--use-fake-device-for-media-stream', '--use-fake-ui-for-media-stream', `--use-file-for-fake-audio-capture=${tone}`, '--autoplay-policy=no-user-gesture-required'] },
    permissions: ['microphone'],
  },
  projects: [{ name: 'chromium' }],
  webServer: [
    {
      command: 'uv run --project ../server --no-dev python e2e/grid.py',
      env: { PYTHONPATH: '../server' },
      url: `http://127.0.0.1:${gridPort}/auth/session/branding`,
      reuseExistingServer: false,
    },
    {
      command: 'node node_modules/vite/bin/vite.js --host 127.0.0.1 --port 5273 --strictPort',
      url: web,
      reuseExistingServer: false,
    },
  ],
});

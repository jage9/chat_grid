import { defineConfig, devices } from '@playwright/test';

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
    launchOptions: { args: ['--use-fake-device-for-media-stream', '--use-fake-ui-for-media-stream', '--autoplay-policy=no-user-gesture-required'] },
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

import { readFileSync } from 'node:fs';
import { defineConfig } from 'vitest/config';

// The bundle carries its own build number, so a cached version.js can't misreport it.
const versionFile = readFileSync(new URL('./public/version.js', import.meta.url), 'utf8');
const clientBuild = /CHGRID_CLIENT_VERSION\s*=\s*"([^"]+)"/.exec(versionFile)?.[1]
  ?? /CHGRID_VERSION\s*=\s*"([^"]+)"/.exec(versionFile)?.[1] ?? '';

const grid = `127.0.0.1:${process.env.CHGRID_E2E_PORT ?? 8765}`;

export default defineConfig({
  base: './',
  define: { __CHGRID_CLIENT_BUILD__: JSON.stringify(clientBuild) },
  server: {
    host: true,
    port: 5173,
    proxy: {
      '/auth/session/branding': `http://${grid}`,
      '/auth/session/sounds': `http://${grid}`,
      '/ws': {
        target: `ws://${grid}`,
        ws: true,
      },
    },
  },
  test: {
    include: ['src/**/*.test.ts'],
    // Node 25+ defines its own localStorage global, which hides jsdom's in tests.
    execArgv: ['--no-experimental-webstorage'],
  },
});

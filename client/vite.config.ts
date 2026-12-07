import { defineConfig } from 'vitest/config';

const grid = `127.0.0.1:${process.env.CHGRID_E2E_PORT ?? 8765}`;

export default defineConfig({
  base: './',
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

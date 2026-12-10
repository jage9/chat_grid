// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest';
import { loadGridBranding } from './gridBranding';

afterEach(() => vi.unstubAllGlobals());

describe('the pre-login greeting', () => {
  it('waits for the current welcome and renders it as text', async () => {
    const status = document.createElement('div');
    const setName = vi.fn();
    const setStatus = vi.fn((message: string) => { status.textContent = message; });
    const message = 'Welcome to <Studio A> & B.';
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(Response.json({ gridName: 'Studio', welcomeMessage: message })));

    const loading = loadGridBranding('/studio/auth/session/branding', status, setName, setStatus);
    expect(status.textContent).toBe('');
    await loading;
    expect(status.textContent).toBe(message);
    expect(status.childElementCount).toBe(0);
    expect(setStatus).toHaveBeenCalledExactlyOnceWith(message);
    expect(setName).toHaveBeenCalledWith('Studio');
  });

  it.each([Response.json({}), Response.json({ welcomeMessage: '   ' }), new Response('', { status: 404 })])(
    'leaves the greeting empty when none is available', async (response) => {
      vi.stubGlobal('fetch', vi.fn().mockResolvedValue(response));
      const status = document.createElement('div');
      const setStatus = vi.fn();
      await loadGridBranding('/auth/session/branding', status, vi.fn(), setStatus);
      expect(status.textContent).toBe('');
      expect(setStatus).not.toHaveBeenCalled();
    },
  );

  it('keeps a newer connection status when branding arrives late', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(Response.json({ welcomeMessage: 'Studio greeting' })));
    const status = document.createElement('div');
    const setStatus = vi.fn();
    const loading = loadGridBranding('/auth/session/branding', status, vi.fn(), setStatus);
    status.textContent = 'Login failed.';
    await loading;
    expect(status.textContent).toBe('Login failed.');
    expect(setStatus).not.toHaveBeenCalled();
  });

  it('preserves the title and greeting supplied by a newer connection', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(Response.json({ gridName: 'Older', welcomeMessage: 'Old greeting' })));
    const status = document.createElement('div');
    const setName = vi.fn();
    const setStatus = vi.fn();
    await loadGridBranding('/auth/session/branding', status, setName, setStatus, () => false);
    expect(setName).not.toHaveBeenCalled();
    expect(status.textContent).toBe('');
    expect(setStatus).not.toHaveBeenCalled();
  });
});

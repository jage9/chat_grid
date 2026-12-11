import { describe, expect, it, vi } from 'vitest';
import { welcomeMessageSchema } from '../network/protocol';
import { acceptWelcome } from './welcomeHandshake';
import { clientUpdateTarget } from './releaseVersion';

const envelope = {
  type: 'welcome', id: 'joining', users: [],
  player: { id: 'joining', nickname: 'Joining', x: 0, y: 0, z: 0, facingDeg: 0, acousticZoneId: 'floor:0' },
  serverInfo: { instanceId: 'grid', serverVersion: '0.2.5', clientVersion: '0.2.4', minClientVersion: '0.2.3' },
};

describe('welcome admission', () => {
  it('acknowledges lightweight preflight and accepts only the final snapshot', () => {
    const acknowledge = vi.fn();
    const refresh = vi.fn(() => false);
    const beginWorld = vi.fn();
    for (const packet of [
      { ...envelope, preflight: true },
      { ...envelope, preflight: false, serverInfo: { ...envelope.serverInfo, motd: 'The current message' } },
    ]) {
      const message = welcomeMessageSchema.parse(packet);
      if (acceptWelcome(message, refresh, acknowledge)) beginWorld(message);
    }
    expect(acknowledge).toHaveBeenCalledOnce();
    expect(beginWorld).toHaveBeenCalledOnce();
    expect(beginWorld).toHaveBeenCalledWith(expect.objectContaining({ preflight: false, serverInfo: expect.objectContaining({ motd: 'The current message' }) }));
  });

  it.each([true, false])('reloads a stale build on a reconnect welcome with preflight=%s', (preflight) => {
    const acknowledge = vi.fn();
    const serverInfo = { ...envelope.serverInfo, clientVersion: '0.3.125', minClientVersion: '0.3.125' };
    const message = welcomeMessageSchema.parse({ ...envelope, preflight, serverInfo });
    const reload = vi.fn();
    const accepted = acceptWelcome(message, info => {
      const target = clientUpdateTarget('0.3.122', info, '');
      if (!target) return false;
      reload(target);
      return true;
    }, acknowledge);
    expect(accepted).toBe(false);
    expect(reload).toHaveBeenCalledWith('0.3.125');
    expect(acknowledge).not.toHaveBeenCalled();
  });
});

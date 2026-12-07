import { expect, it } from 'vitest';
import { PlayerState } from './playerState';

it('commits the full accepted pose and reports only the changes relevant to presentation', () => {
  const player = new PlayerState();
  player.identify('session'); player.setNickname('Name'); player.occupyElevator('car');
  const previous = player.snapshot;
  const change = player.applyPosition({ x: -40, y: 4, z: 20, facingDeg: 90, acousticZoneId: 'cabin:opaque', ridingTravelatorId: 'belt' });
  expect(change).toMatchObject({ previous, current: player.snapshot, positionChanged: true, facingChanged: true, floorChanged: true, zoneChanged: true });
  expect(player.snapshot).toMatchObject({ id: 'session', nickname: 'Name', x: -40, y: 4, z: 20, facingDeg: 90, acousticZoneId: 'cabin:opaque', ridingTravelatorId: 'belt' });
  expect(previous.x).toBe(20);
  expect(player.applyPosition(player.snapshot)).toMatchObject({ positionChanged: false, facingChanged: false, floorChanged: false, zoneChanged: false });
  player.clearSession();
  expect(player.id).toBeNull(); expect(player.elevatorItemId).toBeNull();
  expect(player.nickname).toBe('Name');
});

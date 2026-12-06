export type Player = {
  id: string | null;
  nickname: string;
  x: number;
  y: number;
  z: number;
  facingDeg: number;
  acousticZoneId: string;
  ridingTravelatorId?: string | null;
  lastMoveTime: number;
};

export type PeerState = {
  id: string;
  userId?: string | null;
  nickname: string;
  x: number;
  y: number;
  z: number;
  facingDeg: number;
  acousticZoneId: string;
  ridingTravelatorId?: string | null;
};

/** Local movement timing is device-owned; placement and peer membership are grid projections. */
export type PlayerState = { player: Player; peers: Map<string, PeerState>; elevatorItemId: string | null };

export function createPlayerState(): PlayerState {
  return {
    player: { id: null, nickname: 'anon', x: 20, y: 20, z: 0, facingDeg: 0, acousticZoneId: 'floor:0', lastMoveTime: 0 },
    peers: new Map(), elevatorItemId: null,
  };
}

type Placement = Pick<Player, 'x' | 'y' | 'z' | 'facingDeg' | 'acousticZoneId' | 'ridingTravelatorId'>;

/** Apply an accepted pose without replacing local input timing or identity. */
export function applyPlayerPlacement(player: Placement, placement: Placement) {
  const changes = {
    positionChanged: player.x !== placement.x || player.y !== placement.y || player.z !== placement.z,
    facingChanged: player.facingDeg !== placement.facingDeg,
    floorChanged: player.z !== placement.z,
    zoneChanged: player.acousticZoneId !== placement.acousticZoneId,
  };
  player.x = placement.x;
  player.y = placement.y;
  player.z = placement.z;
  player.facingDeg = placement.facingDeg;
  player.acousticZoneId = placement.acousticZoneId;
  player.ridingTravelatorId = placement.ridingTravelatorId ?? null;
  return changes;
}

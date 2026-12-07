/** The accepted local identity, pose and occupied enclosure. Input timing stays in input. */
export type Player = Readonly<{
  id: string | null;
  nickname: string;
  x: number;
  y: number;
  z: number;
  facingDeg: number;
  acousticZoneId: string;
  ridingTravelatorId?: string | null;
}>;

type Pose = Pick<Player, 'x' | 'y' | 'z' | 'facingDeg' | 'acousticZoneId' | 'ridingTravelatorId'>;
export type PoseChange = {
  previous: Player;
  current: Player;
  positionChanged: boolean;
  facingChanged: boolean;
  floorChanged: boolean;
  zoneChanged: boolean;
};

export class PlayerState {
  #value: Player = Object.freeze({ id: null, nickname: 'anon', x: 20, y: 20, z: 0, facingDeg: 0, acousticZoneId: 'floor:0' });
  #elevatorItemId: string | null = null;

  get snapshot(): Player { return this.#value; }
  get id(): string | null { return this.#value.id; }
  get nickname(): string { return this.#value.nickname; }
  get x(): number { return this.#value.x; }
  get y(): number { return this.#value.y; }
  get z(): number { return this.#value.z; }
  get facingDeg(): number { return this.#value.facingDeg; }
  get acousticZoneId(): string { return this.#value.acousticZoneId; }
  get ridingTravelatorId(): string | null | undefined { return this.#value.ridingTravelatorId; }
  get elevatorItemId(): string | null { return this.#elevatorItemId; }

  identify(id: string | null): void { this.#value = Object.freeze({ ...this.#value, id }); }
  setNickname(nickname: string): void { this.#value = Object.freeze({ ...this.#value, nickname }); }
  occupyElevator(itemId: string | null): void { this.#elevatorItemId = itemId; }

  /** Commit a complete accepted pose before consumers act on any of its changes. */
  applyPosition(pose: Pose): PoseChange {
    const previous = this.#value;
    const current = Object.freeze({ ...previous, ...pose, ridingTravelatorId: pose.ridingTravelatorId ?? null });
    this.#value = current;
    return {
      previous, current,
      positionChanged: previous.x !== current.x || previous.y !== current.y || previous.z !== current.z,
      facingChanged: previous.facingDeg !== current.facingDeg,
      floorChanged: previous.z !== current.z,
      zoneChanged: previous.acousticZoneId !== current.acousticZoneId,
    };
  }

  /** A disconnected/renewed session must not retain its old identity or enclosure. */
  clearSession(): void { this.identify(null); this.#elevatorItemId = null; }
}

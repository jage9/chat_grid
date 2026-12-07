import type { EffectStage } from './effects';

export type EnvironmentProfile = { id: string; revision: string; effects: readonly EffectStage[] };
type Space = { id: string; effects?: EffectStage[] };

/** Update profile identities at committed events; render-time lookups never scan geometry. */
export class EnvironmentProfiles {
  private readonly profiles = new Map<string, EnvironmentProfile>();

  set(kind: 'platform' | 'region', identity: string, effects: readonly EffectStage[] = []): void {
    const id = `${kind}:${identity}`;
    if (!effects.length) { this.profiles.delete(id); return; }
    const revision = JSON.stringify(effects);
    if (this.profiles.get(id)?.revision === revision) return;
    this.profiles.set(id, { id, revision, effects: effects.map(stage => ({ ...stage })) });
  }

  remove(kind: 'platform' | 'region', identity: string): void {
    this.profiles.delete(`${kind}:${identity}`);
  }

  reset(platforms: Iterable<Space>, regions: Iterable<Space>): void {
    this.profiles.clear();
    for (const space of platforms) this.set('platform', space.id, space.effects);
    for (const space of regions) this.set('region', space.id, space.effects);
  }

  get(identity: string | null | undefined): EnvironmentProfile | undefined {
    return identity ? this.profiles.get(identity) : undefined;
  }
}

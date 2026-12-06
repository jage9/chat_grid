import type { EnvironmentPosition, EnvironmentResolver, RendererEnvironment } from './sourceRenderer';
import type { EffectStage } from './effects';

export type EnvironmentSpace = {
  id: string; effects?: readonly EffectStage[];
};

/** Resolve grid-selected identities against live effects; no device geometry decisions. */
export function createEnvironmentResolver(
  getSpaces: () => Iterable<EnvironmentSpace>,
  getEnvironmentIds: (source: EnvironmentPosition) => {
    sourceEnvironmentId?: string | null; listenerEnvironmentId?: string | null;
  } | undefined,
): EnvironmentResolver {
  return (source, _listener) => {
    const spaces = [...getSpaces()];
    const ids = getEnvironmentIds(source);
    const byId = (id: string | null | undefined): RendererEnvironment | undefined => {
      const space = spaces.find(space => space.id === id);
      return space?.effects?.length ? { id: space.id, effects: space.effects } : undefined;
    };
    return { source: byId(ids?.sourceEnvironmentId), listener: byId(ids?.listenerEnvironmentId) };
  };
}

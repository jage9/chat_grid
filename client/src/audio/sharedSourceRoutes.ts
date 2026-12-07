import { createSourceRenderer, disconnectSourceRenderer, ownSourceRenderer, type SourceRenderer } from './sourceRenderer';
import { sourceRegistry } from './sourceRegistry';
import { audioDiagnostics } from './diagnostics';

type Route = { renderer: SourceRenderer; owners: Set<() => void>; references: number; disposed: boolean };
export type SourceRouteLease = { renderer: SourceRenderer; own(release: () => void): void; release(): void };

/** Mix compatible co-located voices before one transmission and spatial route. */
export class SharedSourceRoutes {
  private readonly contexts = new WeakMap<AudioContext, WeakMap<AudioNode, Map<string, Route>>>();

  acquire(context: AudioContext, destination: AudioNode, ownerId: string, anchor: string | undefined, policy: readonly unknown[],
    layer: 'item' | 'local-feedback' = 'item'): SourceRouteLease {
    let destinations = this.contexts.get(context);
    if (!destinations) { destinations = new WeakMap(); this.contexts.set(context, destinations); }
    let routes = destinations.get(destination);
    if (!routes) { routes = new Map(); destinations.set(destination, routes); }
    const registry = sourceRegistry(context);
    // Missing an authoritative anchor means an independent route, never coordinate inference.
    const key = JSON.stringify([anchor ?? registry.allocateId(), ownerId, layer, ...policy]);
    let route = routes.get(key);
    if (!route) {
      const renderer = createSourceRenderer(context, destination, 'item', {
        id: registry.allocateId(), ownerId, layer, acousticAnchorId: anchor,
      });
      route = { renderer, owners: new Set(), references: 0, disposed: false };
      routes.set(key, route);
      const owned = route;
      ownSourceRenderer(renderer, () => {
        owned.disposed = true;
        owned.references = 0;
        routes.delete(key);
        for (const release of [...owned.owners]) {
          try { release(); } catch (error) {
            audioDiagnostics.report({ sourceId: ownerId, kind: 'lifecycle', detail: String(error) });
          }
        }
        owned.owners.clear();
      });
    }
    const owned = route;
    owned.references++;
    let callback: (() => void) | undefined;
    let released = false;
    const releaseAdapter = () => callback?.();
    return {
      renderer: owned.renderer,
      own: release => {
        if (released || owned.disposed) return;
        callback = release;
        owned.owners.add(releaseAdapter);
      },
      release: () => {
        if (released || owned.disposed) return;
        released = true;
        owned.owners.delete(releaseAdapter);
        if (--owned.references) return;
        routes.delete(key);
        disconnectSourceRenderer(owned.renderer);
      },
    };
  }
}

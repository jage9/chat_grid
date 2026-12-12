import { audioDiagnostics } from './diagnostics';

export type AudioPosition = { x: number; y: number; z: number; acousticZoneId?: string; acousticAnchorId?: string };
export type SourceIdentity = {
  id: string;
  ownerId: string;
  /** Assets, playback clocks and spatial instances deliberately have separate identities. */
  assetId?: string;
  timelineId?: string;
  acousticAnchorId?: string;
  environmentSelection?: { sourceEnvironmentId?: string | null; listenerEnvironmentId?: string | null };
  environmentMode?: 'listener' | 'navigation';
  /** Cancellable buffers must not leave wet samples inside another source's bus. */
  isolateEffects?: boolean;
  layer: string;
};
export type RegisteredSource = SourceIdentity & { position?: AudioPosition; release: () => void };

/** One rendering scene per context, independent of transport connections. */
export class SourceRegistry {
  readonly sources = new Map<string, RegisteredSource>();
  readonly listeners = new Map<string, AudioPosition>();
  private sequence = 0;

  allocateId(): string { return `source:${++this.sequence}`; }

  register(source: RegisteredSource): () => void {
    if (this.sources.has(source.id)) {
      audioDiagnostics.report({ sourceId: source.id, kind: 'lifecycle', detail: 'Duplicate source registration' });
      throw new Error(`Duplicate audio source: ${source.id}`);
    }
    this.sources.set(source.id, source);
    return () => {
      if (this.sources.get(source.id) === source) this.sources.delete(source.id);
    };
  }

  /** Release the owner's sources, optionally limited to a single acoustic anchor. */
  releaseOwner(ownerId: string, acousticAnchorId?: string): void {
    for (const source of [...this.sources.values()]) {
      if (source.ownerId === ownerId && (acousticAnchorId === undefined || source.acousticAnchorId === acousticAnchorId)) {
        try {
          source.release();
        } catch (error) {
          audioDiagnostics.report({ sourceId: source.id, kind: 'lifecycle', detail: String(error) });
        } finally {
          if (this.sources.get(source.id) === source) this.sources.delete(source.id);
        }
      }
    }
  }
}

const registries = new WeakMap<AudioContext, SourceRegistry>();
export function sourceRegistry(context: AudioContext): SourceRegistry {
  let registry = registries.get(context);
  if (!registry) {
    registry = new SourceRegistry();
    registries.set(context, registry);
  }
  return registry;
}

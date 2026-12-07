import { audioDiagnostics } from './diagnostics';

/** Tracks allocations until their playback owner can take responsibility for them. */
export class AudioResourceScope {
  private readonly cleanups: (() => void)[] = [];

  constructor(private readonly sourceId: string) {}

  defer(cleanup: () => void): void { this.cleanups.push(cleanup); }

  node<T extends AudioNode>(node: T): T {
    this.defer(() => node.disconnect());
    return node;
  }

  scheduled<T extends AudioScheduledSourceNode>(node: T): T {
    this.node(node);
    this.defer(() => { try { node.stop(0); } catch { /* May not have started. */ } });
    return node;
  }

  connect(source: AudioNode, destination: AudioNode): void {
    source.connect(destination);
    this.defer(() => source.disconnect(destination));
  }

  /** Transfer these resources to the caller and return their idempotent release. */
  commit(): () => void {
    const cleanups = this.cleanups.splice(0);
    return () => this.release(cleanups);
  }

  rollback(): void { this.release(this.cleanups); }

  private release(cleanups: (() => void)[]): void {
    while (cleanups.length) {
      try { cleanups.pop()!(); }
      catch (error) {
        try { audioDiagnostics.report({ sourceId: this.sourceId, kind: 'lifecycle', detail: String(error) }); }
        catch { /* Reporting cannot interrupt release. */ }
      }
    }
  }
}

export function withAudioResources<T>(sourceId: string, build: (scope: AudioResourceScope) => T): T {
  const scope = new AudioResourceScope(sourceId);
  try { return build(scope); }
  catch (error) {
    scope.rollback();
    throw error;
  }
}

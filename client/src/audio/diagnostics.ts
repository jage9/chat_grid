/** Confirmed missing assets can be surfaced by future World Issues consumers. */
export type AudioDiagnostic = {
  sourceId: string;
  resource?: string;
  kind: 'playback' | 'missing-resource' | 'decode' | 'lifecycle';
  detail?: string;
};

/** Bounds both repeated reports and retained keys; an injectable clock keeps tests deterministic. */
export class AudioDiagnostics {
  private readonly reported = new Map<string, number>();

  constructor(
    private readonly sink: (diagnostic: AudioDiagnostic) => void = diagnostic => console.warn('Audio:', diagnostic),
    private readonly now: () => number = () => Date.now(),
    private readonly cooldownMs = 60_000,
  ) {}

  report(diagnostic: AudioDiagnostic): void {
    const key = JSON.stringify([diagnostic.kind, diagnostic.sourceId, diagnostic.resource]);
    const now = this.now();
    const previous = this.reported.get(key);
    if (previous !== undefined && now - previous < this.cooldownMs) return;
    this.reported.delete(key);
    this.reported.set(key, now);
    if (this.reported.size > 256) this.reported.delete(this.reported.keys().next().value!);
    this.sink(diagnostic);
  }
}

export const audioDiagnostics = new AudioDiagnostics();

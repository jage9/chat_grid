import type { MediaAdapter } from './mediaAdapter';
import { connectEffectStages, disconnectEffectRuntime, type EffectRuntime, type EffectStage } from './effects';
import type { AudioEngine } from './audioEngine';

/** One local audition, routed through the selected output and master volume. */
export class EffectPreview {
  private active?: { adapter: MediaAdapter; element: HTMLAudioElement; source: MediaElementAudioSourceNode; runtime: EffectRuntime | null; url: string };
  private sequence = 0;
  private requested = '';
  private stages: EffectStage[] = [];
  constructor(private audio: AudioEngine, private report: (message: string) => void) {}

  stop(): void {
    this.sequence++;
    this.requested = '';
    if (!this.active) return;
    const { element, adapter, runtime } = this.active;
    this.active = undefined;
    element.onended = null;
    element.onerror = null;
    adapter.dispose();
    disconnectEffectRuntime(runtime);
  }

  update(stages: EffectStage[]): void {
    if (!this.requested || JSON.stringify(this.stages) === JSON.stringify(stages)) return;
    this.stages = stages;
    const active = this.active;
    const ctx = this.audio.context, output = this.audio.getUiOutputDestinationNode();
    if (!active || !ctx || !output) return;
    active.source.disconnect();
    disconnectEffectRuntime(active.runtime);
    active.runtime = connectEffectStages(ctx, active.source, output, stages);
  }

  async toggle(url: string, stages: EffectStage[]): Promise<void> {
    if (this.requested === url && url) { this.stop(); this.report('Preview stopped.'); return; }
    this.stop();
    if (!url) { this.report('No sound is available to preview.'); return; }
    this.requested = url;
    this.stages = stages;
    const seq = this.sequence;
    let adapter: MediaAdapter | null = null;
    let runtime: EffectRuntime | null = null;
    try {
      adapter = await this.audio.createUiMedia(url, {
        route: (source, output) => {
          if (seq === this.sequence) runtime = connectEffectStages(source.context as AudioContext, source, output, this.stages);
        },
      });
      if (seq !== this.sequence) {
        adapter?.dispose();
        disconnectEffectRuntime(runtime);
        return;
      }
      if (!adapter) throw new Error('Audio unavailable');
      const { element, source } = adapter;
      this.active = { adapter, element, source, runtime, url };
      element.onended = () => this.stop();
      element.onerror = () => { this.stop(); this.report('This sound could not be previewed.'); };
      await adapter.play();
      if (seq === this.sequence) this.report('Preview playing.');
    } catch {
      adapter?.dispose();
      if (seq === this.sequence) { this.stop(); this.report('This sound could not be previewed.'); }
    }
  }
}

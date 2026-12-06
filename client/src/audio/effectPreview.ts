import { connectEffectStages, disconnectEffectRuntime, type EffectRuntime, type EffectStage } from './effects';
import type { AudioEngine } from './audioEngine';

/** One local audition, routed through the selected output and master volume. */
export class EffectPreview {
  private active?: { element: HTMLAudioElement; source: MediaElementAudioSourceNode; runtime: EffectRuntime; url: string };
  private sequence = 0;
  private requested = '';
  private stages: EffectStage[] = [];
  constructor(private audio: AudioEngine, private report: (message: string) => void) {}

  stop(): void {
    this.sequence++;
    this.requested = '';
    if (!this.active) return;
    const { element, source, runtime } = this.active;
    this.active = undefined;
    element.onended = null;
    element.onerror = null;
    element.pause();
    source.disconnect();
    disconnectEffectRuntime(runtime);
    element.removeAttribute('src');
    element.load();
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
    try {
      await this.audio.ensureContext();
      if (seq !== this.sequence) return;
      const ctx = this.audio.context, output = this.audio.getUiOutputDestinationNode();
      if (!ctx || !output) throw new Error('Audio unavailable');
      const element = new Audio();
      element.crossOrigin = 'anonymous';
      const source = ctx.createMediaElementSource(element);
      const runtime = connectEffectStages(ctx, source, output, this.stages);
      this.active = { element, source, runtime, url };
      element.onended = () => this.stop();
      element.onerror = () => { this.stop(); this.report('This sound could not be previewed.'); };
      element.src = url;
      await element.play();
      if (seq === this.sequence) this.report('Preview playing.');
    } catch {
      if (seq === this.sequence) { this.stop(); this.report('This sound could not be previewed.'); }
    }
  }
}

import presets from '../../../server/app/effect_presets.json';

export type EffectId = 'reverb' | 'echo' | 'flanger' | 'high_pass' | 'low_pass' | 'distortion' | 'tremolo' | 'ring_modulation' | 'wah' | 'delay' | 'off';

export type EffectPreset = { id: EffectId; label: string; defaultValue: number };

export const EFFECT_SEQUENCE = presets as EffectPreset[];

export const EFFECT_IDS = new Set<EffectId>(EFFECT_SEQUENCE.map((effect) => effect.id));

export type EffectRuntime = {
  nodes: AudioNode[];
  oscillators: OscillatorNode[];
  delays: { node: DelayNode; base: number; perSquare: number; seconds?: number; maxSeconds: number }[];
  tailSeconds: number;
};

const reverbImpulseCache = new WeakMap<AudioContext, Map<string, AudioBuffer>>();

export function clampEffectLevel(value: number): number {
  const clamped = Math.max(0, Math.min(100, value));
  return Math.round(clamped * 10) / 10;
}

export function disconnectEffectRuntime(runtime: EffectRuntime | null): void {
  if (!runtime) return;
  for (const node of runtime.nodes) {
    node.disconnect();
  }
  for (const oscillator of runtime.oscillators) {
    try { oscillator.stop(); } catch { /* A failed factory may not have started it. */ }
    oscillator.disconnect();
  }
}

function feedbackTailSeconds(ctx: AudioContext, delaySeconds: number, feedback: number): number {
  // Web Audio clamps the delay in a feedback loop to at least one render quantum.
  const period = Math.max(delaySeconds, 128 / ctx.sampleRate);
  // Keep the initial delayed pass and the repeats needed to reach -80 dB.
  const repeats = Math.ceil(Math.log(0.0001) / Math.log(feedback));
  return period * (1 + repeats);
}

function connectEffectStage(
  audioCtx: AudioContext,
  connectInput: (target: AudioNode) => void,
  destination: AudioNode,
  { effect, value: effectValue, amount }: EffectStage,
  runtime: EffectRuntime,
): void {
  const own = <T extends AudioNode>(node: T): T => { runtime.nodes.push(node); return node; };
  const ownOscillator = (node: OscillatorNode): OscillatorNode => { runtime.oscillators.push(node); return node; };
  const effectMix = (effect === 'delay' ? Math.max(0, Math.min(100, effectValue)) : clampEffectLevel(effectValue)) / 100;

  if (effect === 'delay') {
    const node = own(audioCtx.createDelay(5));
    const base = effectMix;
    node.delayTime.value = base;
    connectInput(node);
    node.connect(destination);

    runtime.delays.push({ node, base, perSquare: Math.max(0, Math.min(100, amount)) / 10000, maxSeconds: base });
    return;
  }

  if (effect === 'distortion' || effect === 'ring_modulation' || effect === 'tremolo' || effect === 'wah') {
    const depth = clampEffectLevel(amount) / 100;
    if (effect === 'distortion') {
      const shaper = own(audioCtx.createWaveShaper());
      const drive = 1 + 40 * effectMix;
      const curve = new Float32Array(2049);
      for (let i = 0; i < curve.length; i++) {
        const x = 2 * i / (curve.length - 1) - 1;
        curve[i] = x * (1 - depth) + depth * Math.tanh(drive * x) / Math.tanh(drive);
      }
      shaper.curve = curve;
      connectInput(shaper);
      shaper.connect(destination);
      return;
    }
    const oscillator = ownOscillator(audioCtx.createOscillator());
    const modulation = own(audioCtx.createGain());
    oscillator.frequency.value = effect === 'ring_modulation' ? 20 * 2 ** (6 * effectMix) : 0.25 * 2 ** (6 * effectMix);
    oscillator.connect(modulation);
    if (effect === 'wah') {
      const filter = own(audioCtx.createBiquadFilter());
      filter.type = 'bandpass';
      filter.Q.value = 1.5;
      filter.frequency.value = 1000;
      modulation.gain.value = depth * 850;
      modulation.connect(filter.frequency);
      connectInput(filter);
      filter.connect(destination);
    } else {
      const gain = own(audioCtx.createGain());
      const swing = effect === 'tremolo' ? depth / 2 : depth;
      gain.gain.value = 1 - swing;
      modulation.gain.value = swing;
      modulation.connect(gain.gain);
      connectInput(gain);
      gain.connect(destination);
    }
    oscillator.start();
    return;
  }

  if (effect === 'high_pass' || effect === 'low_pass') {
    const filter = own(audioCtx.createBiquadFilter());
    filter.type = effect === 'high_pass' ? 'highpass' : 'lowpass';
    if (effect === 'high_pass') {
      filter.frequency.value = 120 + effectMix * 7000;
    } else {
      filter.frequency.value = 7800 - effectMix * 7750;
    }
    filter.Q.value = 0.7 + effectMix * 8;
    connectInput(filter);
    filter.connect(destination);
    return;
  }

  if (effect === 'echo') {
    // Retune echo curve so 100 ~= previous 80, then increase decay (more fade) by reducing feedback.
    const tunedMix = effectMix * 0.8;
    const delay = own(audioCtx.createDelay(1));
    delay.delayTime.value = 0.04 + tunedMix * 0.76;
    const feedback = own(audioCtx.createGain());
    feedback.gain.value = 0.02 + tunedMix * 0.44;
    const wetGain = own(audioCtx.createGain());
    wetGain.gain.value = 0.08 + tunedMix * 0.92;
    const dryGain = own(audioCtx.createGain());
    dryGain.gain.value = 1 - tunedMix * 0.85;

    connectInput(dryGain);
    dryGain.connect(destination);
    connectInput(delay);
    delay.connect(wetGain);
    wetGain.connect(destination);
    delay.connect(feedback);
    feedback.connect(delay);
    runtime.tailSeconds += feedbackTailSeconds(audioCtx, delay.delayTime.value, feedback.gain.value);
    return;
  }

  if (effect === 'reverb') {
    const convolver = own(audioCtx.createConvolver());
    convolver.buffer = getCachedImpulseResponse(audioCtx, clampEffectLevel(effectValue));
    const wetGain = own(audioCtx.createGain());
    wetGain.gain.value = 0.06 + effectMix * 0.94;
    const dryGain = own(audioCtx.createGain());
    dryGain.gain.value = 1 - effectMix * 0.8;

    connectInput(dryGain);
    dryGain.connect(destination);
    connectInput(convolver);
    convolver.connect(wetGain);
    wetGain.connect(destination);
    runtime.tailSeconds += convolver.buffer.duration;
    return;
  }

  const delay = own(audioCtx.createDelay(0.05));
  delay.delayTime.value = 0.0005 + effectMix * 0.012;
  const feedback = own(audioCtx.createGain());
  feedback.gain.value = 0.04 + effectMix * 0.9;
  const wetGain = own(audioCtx.createGain());
  wetGain.gain.value = 0.05 + effectMix * 0.95;
  const dryGain = own(audioCtx.createGain());
  dryGain.gain.value = 1 - effectMix * 0.82;

  const lfo = ownOscillator(audioCtx.createOscillator());
  lfo.type = 'sine';
  lfo.frequency.value = 0.05 + effectMix * 1.8;
  const lfoGain = own(audioCtx.createGain());
  lfoGain.gain.value = 0.0002 + effectMix * 0.015;

  lfo.connect(lfoGain);
  lfoGain.connect(delay.delayTime);
  lfo.start();

  connectInput(dryGain);
  dryGain.connect(destination);
  connectInput(delay);
  delay.connect(wetGain);
  wetGain.connect(destination);
  delay.connect(feedback);
  feedback.connect(delay);
  runtime.tailSeconds += feedbackTailSeconds(audioCtx, delay.delayTime.value + lfoGain.gain.value, feedback.gain.value);
}

export type EffectStage = { effect: Exclude<EffectId, 'off'>; value: number; amount: number; bypass: boolean };

export function resolveEffectChain(raw: unknown, legacyEffect?: unknown, legacyValue?: unknown): EffectStage[] {
  const stages = Array.isArray(raw) ? raw : [{ effect: legacyEffect, value: legacyValue }];
  return stages.slice(0, 12).flatMap(stage => {
    if (!stage || !EFFECT_IDS.has(stage.effect) || stage.effect === 'off') return [];
    const level = (n: unknown) => typeof n === 'number' && Number.isFinite(n)
      ? stage.effect === 'delay' ? Math.max(0, Math.min(100, n)) : clampEffectLevel(n) : 50;
    return [{ effect: stage.effect, value: level(stage.value), amount: level(stage.amount), bypass: stage.bypass === true }];
  });
}

/** Connect ordered stages. The caller owns and disconnects its input on rebuild. */
export function connectEffectStages(ctx: AudioContext, input: AudioNode, destination: AudioNode, stages: readonly EffectStage[]): EffectRuntime {
  const active = stages.filter(stage => !stage.bypass);
  const runtime: EffectRuntime = { nodes: [], oscillators: [], delays: [], tailSeconds: 0 };
  const inputTargets: AudioNode[] = [];
  let source = input;
  try {
    if (!active.length) input.connect(destination);
    active.forEach((stage, index) => {
      const next = index === active.length - 1 ? destination : ctx.createGain();
      if (next !== destination) runtime.nodes.push(next);
      connectEffectStage(ctx, target => {
        source.connect(target);
        if (source === input) inputTargets.push(target);
      }, next, stage, runtime);
      source = next;
    });
  } catch (error) {
    for (const target of inputTargets) input.disconnect(target);
    disconnectEffectRuntime(runtime);
    throw error;
  }
  return runtime;
}

/** Delay each listener's copy using the same 3D distance used for positioning. */
export function setEffectDistance(runtime: EffectRuntime | null, distance: number): void {
  for (const delay of runtime?.delays ?? []) {
    const { node, base, perSquare } = delay;
    const seconds = Math.min(5, base + Math.max(0, distance) * perSquare);
    if (delay.seconds === seconds) continue;
    if (delay.seconds === undefined) node.delayTime.setValueAtTime(seconds, node.context.currentTime);
    else node.delayTime.setTargetAtTime(seconds, node.context.currentTime, 0.02);
    delay.seconds = seconds;
    delay.maxSeconds = Math.max(delay.maxSeconds, seconds);
  }
}

/** Bound the unplayed tail of the ordered chain, including earlier distance settings. */
export function effectTailSeconds(runtime: EffectRuntime | null): number {
  if (!runtime) return 0;
  return runtime.delays.reduce(
    (seconds, delay) => seconds + Math.max(delay.base, delay.seconds ?? 0, delay.maxSeconds),
    runtime.tailSeconds,
  );
}

/** Returns a cached impulse response for a reverb amount bucket and sample rate. */
function getCachedImpulseResponse(audioCtx: AudioContext, effectValue: number): AudioBuffer {
  const roundedLevel = Math.round(Math.max(0, Math.min(100, effectValue)));
  const cacheKey = `${audioCtx.sampleRate}:${roundedLevel}`;
  let ctxCache = reverbImpulseCache.get(audioCtx);
  if (!ctxCache) {
    ctxCache = new Map<string, AudioBuffer>();
    reverbImpulseCache.set(audioCtx, ctxCache);
  }
  const existing = ctxCache.get(cacheKey);
  if (existing) {
    return existing;
  }
  const mix = roundedLevel / 100;
  const impulse = createImpulseResponse(audioCtx, 0.4 + mix * 4.2, 1 + mix * 3.6);
  ctxCache.set(cacheKey, impulse);
  return impulse;
}

/** Generates a synthetic impulse buffer used by the reverb convolver effect. */
function createImpulseResponse(audioCtx: AudioContext, duration: number, decay: number): AudioBuffer {
  const length = Math.floor(audioCtx.sampleRate * duration);
  const impulse = audioCtx.createBuffer(2, length, audioCtx.sampleRate);
  for (let channel = 0; channel < impulse.numberOfChannels; channel += 1) {
    const data = impulse.getChannelData(channel);
    for (let i = 0; i < length; i += 1) {
      const noise = Math.random() * 2 - 1;
      data[i] = noise * Math.pow(1 - i / length, decay);
    }
  }
  return impulse;
}

import presets from '../../../server/app/effect_presets.json';

export type EffectId = 'reverb' | 'echo' | 'flanger' | 'high_pass' | 'low_pass' | 'distortion' | 'tremolo' | 'ring_modulation' | 'wah' | 'delay' | 'off';

export type EffectPreset = { id: EffectId; label: string; defaultValue: number };

export const EFFECT_SEQUENCE = presets as EffectPreset[];

export const EFFECT_IDS = new Set<EffectId>(EFFECT_SEQUENCE.map((effect) => effect.id));

export type EffectRuntime = {
  nodes: AudioNode[];
  oscillators: OscillatorNode[];
  delays: { node: DelayNode; base: number; perSquare: number; seconds?: number }[];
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
    oscillator.stop();
    oscillator.disconnect();
  }
}

export function connectEffectChain(
  audioCtx: AudioContext,
  input: AudioNode,
  destination: AudioNode,
  effect: EffectId,
  effectValue: number,
  amount = 50,
): EffectRuntime {
  const runtime: EffectRuntime = {
    nodes: [],
    oscillators: [], delays: [],
  };
  const effectMix = (effect === 'delay' ? Math.max(0, Math.min(100, effectValue)) : clampEffectLevel(effectValue)) / 100;

  if (effect === 'off') {
    input.connect(destination);
    return runtime;
  }

  if (effect === 'delay') {
    const node = audioCtx.createDelay(5);
    const base = effectMix;
    node.delayTime.value = base;
    input.connect(node);
    node.connect(destination);
    runtime.nodes.push(node);
    runtime.delays.push({ node, base, perSquare: Math.max(0, Math.min(100, amount)) / 10000 });
    return runtime;
  }

  if (effect === 'distortion' || effect === 'ring_modulation' || effect === 'tremolo' || effect === 'wah') {
    const depth = clampEffectLevel(amount) / 100;
    if (effect === 'distortion') {
      const shaper = audioCtx.createWaveShaper();
      const drive = 1 + 40 * effectMix;
      const curve = new Float32Array(2049);
      for (let i = 0; i < curve.length; i++) {
        const x = 2 * i / (curve.length - 1) - 1;
        curve[i] = x * (1 - depth) + depth * Math.tanh(drive * x) / Math.tanh(drive);
      }
      shaper.curve = curve;
      input.connect(shaper);
      shaper.connect(destination);
      runtime.nodes.push(shaper);
      return runtime;
    }
    const oscillator = audioCtx.createOscillator();
    const modulation = audioCtx.createGain();
    oscillator.frequency.value = effect === 'ring_modulation' ? 20 * 2 ** (6 * effectMix) : 0.25 * 2 ** (6 * effectMix);
    oscillator.connect(modulation);
    if (effect === 'wah') {
      const filter = audioCtx.createBiquadFilter();
      filter.type = 'bandpass';
      filter.Q.value = 1.5;
      filter.frequency.value = 1000;
      modulation.gain.value = depth * 850;
      modulation.connect(filter.frequency);
      input.connect(filter);
      filter.connect(destination);
      runtime.nodes.push(filter);
    } else {
      const gain = audioCtx.createGain();
      const swing = effect === 'tremolo' ? depth / 2 : depth;
      gain.gain.value = 1 - swing;
      modulation.gain.value = swing;
      modulation.connect(gain.gain);
      input.connect(gain);
      gain.connect(destination);
      runtime.nodes.push(gain);
    }
    oscillator.start();
    runtime.nodes.push(modulation);
    runtime.oscillators.push(oscillator);
    return runtime;
  }

  if (effect === 'high_pass' || effect === 'low_pass') {
    const filter = audioCtx.createBiquadFilter();
    filter.type = effect === 'high_pass' ? 'highpass' : 'lowpass';
    if (effect === 'high_pass') {
      filter.frequency.value = 120 + effectMix * 7000;
    } else {
      filter.frequency.value = 7800 - effectMix * 7750;
    }
    filter.Q.value = 0.7 + effectMix * 8;
    input.connect(filter);
    filter.connect(destination);
    runtime.nodes.push(filter);
    return runtime;
  }

  if (effect === 'echo') {
    // Retune echo curve so 100 ~= previous 80, then increase decay (more fade) by reducing feedback.
    const tunedMix = effectMix * 0.8;
    const delay = audioCtx.createDelay(1);
    delay.delayTime.value = 0.04 + tunedMix * 0.76;
    const feedback = audioCtx.createGain();
    feedback.gain.value = 0.02 + tunedMix * 0.44;
    const wetGain = audioCtx.createGain();
    wetGain.gain.value = 0.08 + tunedMix * 0.92;
    const dryGain = audioCtx.createGain();
    dryGain.gain.value = 1 - tunedMix * 0.85;

    input.connect(dryGain);
    dryGain.connect(destination);
    input.connect(delay);
    delay.connect(wetGain);
    wetGain.connect(destination);
    delay.connect(feedback);
    feedback.connect(delay);

    runtime.nodes.push(delay, feedback, wetGain, dryGain);
    return runtime;
  }

  if (effect === 'reverb') {
    const convolver = audioCtx.createConvolver();
    convolver.buffer = getCachedImpulseResponse(audioCtx, clampEffectLevel(effectValue));
    const wetGain = audioCtx.createGain();
    wetGain.gain.value = 0.06 + effectMix * 0.94;
    const dryGain = audioCtx.createGain();
    dryGain.gain.value = 1 - effectMix * 0.8;

    input.connect(dryGain);
    dryGain.connect(destination);
    input.connect(convolver);
    convolver.connect(wetGain);
    wetGain.connect(destination);

    runtime.nodes.push(convolver, wetGain, dryGain);
    return runtime;
  }

  const delay = audioCtx.createDelay(0.05);
  delay.delayTime.value = 0.0005 + effectMix * 0.012;
  const feedback = audioCtx.createGain();
  feedback.gain.value = 0.04 + effectMix * 0.9;
  const wetGain = audioCtx.createGain();
  wetGain.gain.value = 0.05 + effectMix * 0.95;
  const dryGain = audioCtx.createGain();
  dryGain.gain.value = 1 - effectMix * 0.82;

  const lfo = audioCtx.createOscillator();
  lfo.type = 'sine';
  lfo.frequency.value = 0.05 + effectMix * 1.8;
  const lfoGain = audioCtx.createGain();
  lfoGain.gain.value = 0.0002 + effectMix * 0.015;

  lfo.connect(lfoGain);
  lfoGain.connect(delay.delayTime);
  lfo.start();

  input.connect(dryGain);
  dryGain.connect(destination);
  input.connect(delay);
  delay.connect(wetGain);
  wetGain.connect(destination);
  delay.connect(feedback);
  feedback.connect(delay);

  runtime.oscillators.push(lfo);
  runtime.nodes.push(delay, feedback, wetGain, lfoGain, dryGain);
  return runtime;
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
  const runtime: EffectRuntime = { nodes: [], oscillators: [], delays: [] };
  let source = input;
  if (!active.length) input.connect(destination);
  active.forEach((stage, index) => {
    const next = index === active.length - 1 ? destination : ctx.createGain();
    const connected = connectEffectChain(ctx, source, next, stage.effect, stage.value, stage.amount);
    runtime.nodes.push(...connected.nodes);
    runtime.oscillators.push(...connected.oscillators);
    runtime.delays.push(...connected.delays);
    if (next !== destination) runtime.nodes.push(next);
    source = next;
  });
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
  }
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

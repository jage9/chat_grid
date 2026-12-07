import { describe, expect, it, vi } from 'vitest';
import { connectEffectStages, disconnectEffectRuntime, effectTailSeconds, resolveEffectChain, setEffectDistance, type EffectStage } from './effects';

function rig() {
  const param = () => ({ value: 0, setValueAtTime: vi.fn(), setTargetAtTime: vi.fn() });
  function makeNode() {
    const node = { context: { currentTime: 1 }, connect: vi.fn(), disconnect: vi.fn(), start: vi.fn(), stop: vi.fn(),
      delayTime: param(), gain: param(), frequency: param(), Q: param(), curve: null, type: '' };
    return node;
  }
  const createBuffer = vi.fn((numberOfChannels: number, length: number, sampleRate: number) => ({
    numberOfChannels, duration: length / sampleRate, getChannelData: () => new Float32Array(length),
  }));
  const ctx = { sampleRate: 48000, createGain: makeNode, createDelay: makeNode, createWaveShaper: makeNode,
    createOscillator: makeNode, createBiquadFilter: makeNode, createConvolver: makeNode, createBuffer } as unknown as AudioContext;
  const source = makeNode(), output = makeNode();
  const stage = (effect: EffectStage['effect'], bypass = false): EffectStage => ({ effect, value: 2, amount: 10, bypass });
  return { ctx, source, output, stage, createBuffer, connect: (stages: EffectStage[]) =>
    connectEffectStages(ctx, source as unknown as AudioNode, output as unknown as AudioNode, stages) };
}

describe('shared voice and world effect graphs', () => {
  it('preserves hundredth millisecond delays through normalization and rendering', () => {
    const a = rig();
    const stages = resolveEffectChain([{ effect: 'delay', value: 0.001, amount: 0.1 }]);
    expect(stages[0]).toMatchObject({ value: 0.001, amount: 0.1 });
    const chain = a.connect(stages);
    setEffectDistance(chain, 1);
    expect(chain.delays[0].base).toBeCloseTo(0.00001, 10);
    expect(chain.delays[0].perSquare).toBeCloseTo(0.00001, 10);
    expect(chain.delays[0].node.delayTime.setValueAtTime).toHaveBeenCalledWith(0.00002, 1);
  });
  it('sets delay immediately for a new listener and smooths distance changes', () => {
    const a = rig(), b = rig();
    const near = a.connect([a.stage('delay')]), far = b.connect([b.stage('delay')]);
    setEffectDistance(near, 0); setEffectDistance(far, 10);
    expect(near.delays[0].node.delayTime.setValueAtTime).toHaveBeenCalledWith(0.02, 1);
    expect(far.delays[0].node.delayTime.setValueAtTime).toHaveBeenCalledWith(0.03, 1);
    setEffectDistance(far, 20);
    expect(far.delays[0].node.delayTime.setTargetAtTime).toHaveBeenCalledWith(0.04, 1, 0.02);
    expect(near.delays[0].node.delayTime.setTargetAtTime).not.toHaveBeenCalled();
  });
  it('routes the active stages in order and releases their oscillators', () => {
    const a = rig();
    const chain = a.connect(['distortion','tremolo','ring_modulation','wah','delay'].map(effect => a.stage(effect as EffectStage['effect'], effect === 'delay')));
    expect(a.source.connect).toHaveBeenCalledTimes(1);
    expect(chain.oscillators).toHaveLength(3);
    expect(chain.delays).toHaveLength(0);
    disconnectEffectRuntime(chain);
    for (const lfo of chain.oscillators) expect(lfo.stop).toHaveBeenCalledOnce();
  });
});

describe('effect tails', () => {
  it('has no tail for direct, bypassed, or modulation-only routes', () => {
    const a = rig();
    expect(effectTailSeconds(null)).toBe(0);
    expect(effectTailSeconds(a.connect([]))).toBe(0);
    expect(effectTailSeconds(a.connect([a.stage('delay', true), a.stage('reverb', true)]))).toBe(0);
    expect(a.createBuffer).not.toHaveBeenCalled();
    expect(effectTailSeconds(a.connect([a.stage('tremolo'), a.stage('ring_modulation')]))).toBe(0);
  });

  it('keeps the full wet delay and its largest previous distance setting', () => {
    const a = rig();
    const chain = a.connect([{ ...a.stage('delay'), value: 50, amount: 100 }]);
    expect(effectTailSeconds(chain)).toBe(0.5);
    setEffectDistance(chain, 100);
    expect(effectTailSeconds(chain)).toBe(1.5);
    setEffectDistance(chain, 5000);
    expect(effectTailSeconds(chain)).toBe(5);
    setEffectDistance(chain, 0);
    expect(chain.delays[0].seconds).toBe(0.5);
    expect(effectTailSeconds(chain)).toBe(5);
  });

  it('adds the actual impulse buffer duration and all serial stage tails', () => {
    const a = rig();
    const reverb = { ...a.stage('reverb'), value: 37 };
    const wetDelay = { ...a.stage('delay'), value: 50 };
    const chain = a.connect([wetDelay, reverb, wetDelay]);
    const impulse = a.createBuffer.mock.results[0].value;
    expect(effectTailSeconds(a.connect([reverb]))).toBe(impulse.duration);
    expect(effectTailSeconds(chain)).toBeCloseTo(1 + impulse.duration, 10);
  });

  it('includes the first echo and all feedback repeats through -80 dB', () => {
    const a = rig();
    expect(effectTailSeconds(a.connect([{ ...a.stage('echo'), value: 0 }]))).toBeCloseTo(0.16, 10);
    expect(effectTailSeconds(a.connect([{ ...a.stage('echo'), value: 100 }]))).toBeCloseTo(7.128, 10);
  });

  it('bounds flanger repeats using the peak LFO delay and feedback quantum', () => {
    const a = rig();
    expect(effectTailSeconds(a.connect([{ ...a.stage('flanger'), value: 0 }]))).toBeCloseTo(4 * 128 / a.ctx.sampleRate, 10);
    expect(effectTailSeconds(a.connect([{ ...a.stage('flanger'), value: 100 }]))).toBeCloseTo(4.155, 10);
  });
});

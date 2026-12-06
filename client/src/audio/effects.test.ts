import { describe, expect, it, vi } from 'vitest';
import { connectEffectStages, disconnectEffectRuntime, resolveEffectChain, setEffectDistance, type EffectStage } from './effects';

function rig() {
  const param = () => ({ value: 0, setValueAtTime: vi.fn(), setTargetAtTime: vi.fn() });
  function makeNode() {
    const node = { context: { currentTime: 1 }, connect: vi.fn(), disconnect: vi.fn(), start: vi.fn(), stop: vi.fn(),
      delayTime: param(), gain: param(), frequency: param(), Q: param(), curve: null, type: '' };
    return node;
  }
  const ctx = { createGain: makeNode, createDelay: makeNode, createWaveShaper: makeNode,
    createOscillator: makeNode, createBiquadFilter: makeNode } as unknown as AudioContext;
  const source = makeNode(), output = makeNode();
  const stage = (effect: EffectStage['effect'], bypass = false): EffectStage => ({ effect, value: 2, amount: 10, bypass });
  return { ctx, source, output, stage, connect: (stages: EffectStage[]) =>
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

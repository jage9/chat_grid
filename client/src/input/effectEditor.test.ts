import { expect, it, vi } from 'vitest';
import { createEffectEditor } from './effectEditor';
import { incomingMessageSchema, type OutgoingMessage } from '../network/protocol';

it('drives live controls from the grid, previews only on request and ignores late replies', () => {
  const send = vi.fn<(p: Extract<OutgoingMessage, { type: 'effect_editor' }>) => void>();
  const preview = vi.fn(), stopPreview = vi.fn(), status = vi.fn(), close = vi.fn();
  const editor = createEffectEditor({ enter: vi.fn(), active: () => true, send, status, blip: vi.fn(),
    voice: () => [], applyVoice: vi.fn(), updatePreview: vi.fn(), preview, stopPreview });
  editor.open('item', 'speaker', close);
  const receive = (page: string, rows: unknown[], revision: string) => {
    const packet = incomingMessageSchema.parse({ type: 'effect_editor_result', requestId: send.mock.lastCall![0].requestId,
      page, rows, revision, chain: [], ok: true, title: 'Effects', message: '' });
    if (packet.type === 'effect_editor_result') editor.receive(packet);
  };
  receive('chain', [{ id: 'open:0', label: '1. Delay', tooltip: 'Open this effect.' }], '1');
  editor.key('Enter', '', false);
  expect(send.mock.lastCall![0]).toMatchObject({ action: 'open:0', targetId: 'speaker', revision: '1' });
  receive('0', [{ id: 'value', label: 'Base delay, 20 milliseconds', tooltip: 'Adjust the delay.', right: 'value:1' }], '1');
  editor.key('Space', '', false);
  expect(status).toHaveBeenLastCalledWith('Adjust the delay.');
  editor.key('ArrowRight', '', false);
  expect(send.mock.lastCall![0]).toMatchObject({ action: 'value:1', page: '0', revision: '1' });
  receive('0', [{ id: 'value', label: 'Base delay, 30 milliseconds', tooltip: '' }], '2');
  expect(status).toHaveBeenLastCalledWith('Base delay, 30 milliseconds');
  expect(preview).not.toHaveBeenCalled();
  editor.key('Enter', '', true);
  expect(preview).toHaveBeenCalledWith('item', 'speaker', []);
  editor.key('Escape', '', false);
  editor.key('Escape', '', false);
  expect(close).toHaveBeenCalledOnce();
  const count = status.mock.calls.length;
  receive('chain', [], '3');
  expect(status).toHaveBeenCalledTimes(count);
});

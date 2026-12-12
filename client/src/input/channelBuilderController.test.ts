import { readFileSync } from 'node:fs';
import { describe, expect, it, vi } from 'vitest';
import { createInitialState, type AudioChannel } from '../state/gameState';
import { createWorldBuilderController } from './worldBuilderController';
import type { OptionSelectorRequest } from './optionSelector';
import access from './builderAccess.fixture';

const catalog = JSON.parse(readFileSync(new URL('../../../server/app/builder_fields/channel.json', import.meta.url), 'utf8'));

/** A channel as the grid projects it: its editor rows carry the live values. */
function channel(values: Partial<AudioChannel> = {}): AudioChannel {
  const current = { id: 'lobby', name: 'Lobby', volume: 100, regionOutput: 'none' as const, region: '', outside: 'this floor' as const, ...values };
  const fields = catalog
    .filter((row: { context?: string; visibleWhen?: Record<string, string> }) => row.context !== 'list'
      && Object.entries(row.visibleWhen ?? {}).every(([key, value]) => current[key as keyof typeof current] === value))
    .map((row: { id: string }) => row.id in current ? { ...row, value: current[row.id as keyof typeof current] } : row);
  return { ...current, editor: { revision: `rev-${current.volume}-${current.regionOutput}`, fields } };
}

function setup() {
  const state = createInitialState();
  state.session.builderCatalog.root = access.structure;
  state.session.serverCapabilities = ['builder_action_ids'];
  state.session.builderCatalog.channel = catalog;
  const send = vi.fn();
  const updateStatus = vi.fn();
  const announceMenuEntry = vi.fn();
  const openOptionSelector = vi.fn<(request: OptionSelectorRequest) => void>();
  const controller = createWorldBuilderController({
    state, send: packet => { if (packet.type !== 'world_readout') send(packet); }, openConfirmation: vi.fn(),
    updateStatus, announceMenuEntry, blip: vi.fn(), confirm: vi.fn(), cancel: vi.fn(),
    applyTextInputEdit: vi.fn(), setReplaceTextOnNextType: vi.fn(), openOptionSelector,
  });
  controller.open();
  const root = access.structure.map(row => row.id);
  for (let step = 0; step < root.indexOf('channel'); step += 1) controller.handleRoot('ArrowDown', 'ArrowDown');
  controller.handleRoot('Enter', 'Enter');
  return { controller, state, send, announceMenuEntry, openOptionSelector, updateStatus };
}

describe('audio channel builder', () => {
  it('adds a channel from the list and opens existing ones by name', () => {
    const { controller, state, send, announceMenuEntry } = setup();
    expect(announceMenuEntry).toHaveBeenLastCalledWith('Audio channels', 'Add channel');
    controller.handleChannelList('Enter', 'Enter');
    expect(send).toHaveBeenLastCalledWith(expect.objectContaining({ type: 'channel_add' }));

    // The added channel opens once the grid confirms it.
    state.world.upsert('channels', channel());
    controller.handleChannelActionResult({ ok: true, action: 'add', message: 'Added Lobby.', channelId: 'lobby', requestId: send.mock.lastCall![0].requestId });
    expect(announceMenuEntry).toHaveBeenLastCalledWith('Lobby', 'Name: Lobby');
  });

  it('adjusts the volume and chooses a region output through the grid', () => {
    const { controller, state, send, openOptionSelector } = setup();
    state.world.upsert('channels', channel());
    controller.reconcileChannels();
    controller.handleChannelList('ArrowDown', 'ArrowDown');
    controller.handleChannelList('Enter', 'Enter');

    controller.handleChannelActions('ArrowDown', 'ArrowDown');
    controller.handleChannelActions('ArrowLeft', 'ArrowLeft');
    expect(send).toHaveBeenLastCalledWith(expect.objectContaining({
      type: 'channel_update', channelId: 'lobby', field: 'volume', operation: 'previous', expectedRevision: 'rev-100-none',
    }));
    const pending = send.mock.lastCall![0];
    state.world.upsert('channels', channel({ volume: 95 }));
    controller.handleChannelActionResult({ ok: true, action: 'update', message: '95', channelId: 'lobby', requestId: pending.requestId });

    controller.handleChannelActions('ArrowDown', 'ArrowDown');
    controller.handleChannelActions('Enter', 'Enter');
    const request = openOptionSelector.mock.lastCall![0];
    expect(request.options.map(option => option.label)).toEqual(['None', 'Named region', "Input's region"]);
    request.onSelect('named region');
    expect(send).toHaveBeenLastCalledWith(expect.objectContaining({
      type: 'channel_update', field: 'regionOutput', value: 'named region', expectedRevision: 'rev-95-none',
    }));
  });
});

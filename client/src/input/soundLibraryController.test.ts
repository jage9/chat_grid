// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { incomingMessageSchema } from '../network/protocol';
import type { SoundLibraryRequest, SoundLibraryResult } from '../network/soundLibraryProtocol';
import { createSoundLibraryController } from './soundLibraryController';
import type { GameMode } from '../state/gameState';
import type { ConfirmationRequest } from './confirmationController';

const sounds: NonNullable<SoundLibraryResult['sounds']> = [
  { id: 'door', name: 'Door open', source: 'builtin', kind: 'recording', url: '/sounds/door.ogg' },
  { id: 'station', name: 'Airport', source: 'link', kind: 'stream', url: 'https://example.com/airport', canEdit: true, canRemove: true },
];

beforeEach(() => {
  vi.stubGlobal('Audio', class extends EventTarget {
    src = ''; play = vi.fn(async () => {}); pause = vi.fn(); load = vi.fn(); removeAttribute = vi.fn();
  });
});
afterEach(() => { vi.unstubAllGlobals(); document.body.replaceChildren(); });

function setup() {
  const send = vi.fn<(request: SoundLibraryRequest) => boolean>(() => true);
  const status = vi.fn();
  const state = { mode: 'itemProperties' as GameMode, nicknameInput: '', cursorPos: 0 };
  const applyTextInputEdit = vi.fn();
  const grid = document.createElement('button'); document.body.append(grid); grid.focus();
  const confirm = vi.fn<(request: ConfirmationRequest) => void>();
  const controller = createSoundLibraryController({ state, send, status, announce: (title, row) => status(`${title}, ${row}`), focus: () => grid.focus(),
    applyTextInputEdit, setReplaceTextOnNextType: vi.fn(), confirm, url: url => url, previewVolume: () => 0.5, blip: vi.fn() });
  function reply(patch: Partial<SoundLibraryResult>) {
    const response = incomingMessageSchema.parse({ type: 'sound_library_result', requestId: send.mock.lastCall![0].requestId, ok: true, message: '', ...patch });
    if (response.type !== 'sound_library_result') throw new Error('Unexpected packet.');
    controller.result(response);
  }
  const key = (code: string, keyValue = '', shift = false, ctrl = false) => controller.key(code, keyValue, shift, ctrl);
  const enterText = (value: string) => { state.nicknameInput = value; key('Enter'); };
  const action = (id: string) => controller.getContextCommands().find(command => command.id === id)!;
  async function open(purpose: 'manage' | 'one-shot' | 'continuous' = 'continuous', grants = true) {
    const onSelect = vi.fn(), onCancel = vi.fn();
    controller.open({ title: 'Select sound', purpose, allowNone: true, current: 'none', onSelect, onCancel });
    reply({ sounds, canAddLink: grants, canUpload: grants, maxUploadBytes: 25_000_000 });
    await Promise.resolve();
    return { onSelect, onCancel };
  }
  return { controller, send, grid, reply, state, key, enterText, action, open, status, applyTextInputEdit, confirm };
}

describe('sound picker', () => {
  it.each([
    ['sound:station', 'Links, Airport'],
    ['https://example.com/airport', 'Links, Airport'],
    ['sound:door', 'Sounds, Door open, Built-in'],
    ['/sounds/door.ogg', 'Sounds, Door open, Built-in'],
  ])('opens on the assigned resource for %s and lets the builder arrow from it', async (current, label) => {
    const { controller, reply, status, key } = setup();
    controller.open({ title: 'Select sound', purpose: 'continuous', current, onCancel: vi.fn() });
    reply({ sounds, canAddLink: true, canUpload: true });
    await Promise.resolve();
    expect(status.mock.calls).toEqual([[label]]);
    key('ArrowUp');
    expect(status.mock.lastCall).toEqual(['Add']);
    key('Escape');
    expect(status.mock.lastCall).toEqual([`Select sound, ${label.startsWith('Links') ? 'Link' : 'Sound'}`]);
  });

  it('offers Sound then Link with Add first and uses the regular list and return focus', async () => {
    const { open, key, status, controller, grid } = setup();
    const { onSelect } = await open();
    expect(document.querySelector('dialog')).toBeNull();
    expect(status.mock.lastCall).toEqual(['Select sound, Sound']);
    key('Enter');
    expect(status.mock.lastCall).toEqual(['Sounds, Add']);
    key('ArrowDown');
    expect(status.mock.lastCall).toEqual(['Door open, Built-in']);
    expect(document.activeElement).toBe(grid);
    key('Enter', '', true);
    await Promise.resolve();
    expect(status.mock.lastCall).toEqual(['Preview started.']);
    key('Enter', '', true);
    expect(status.mock.lastCall).toEqual(['Preview stopped.']);
    key('Enter');
    expect(onSelect).toHaveBeenCalledWith('sound:door');
    expect(controller.getTextEntry()).toBeNull();
    expect(document.activeElement).toBe(grid);
  });

  it('keeps link editing drafts through denied saves and uses standard text input', async () => {
    const { open, key, status, controller, enterText, action, send, reply, applyTextInputEdit } = setup();
    await open('manage');
    key('ArrowDown'); key('Enter');
    expect(status.mock.lastCall).toEqual(['Links, Add']);
    key('ArrowDown');
    expect(status.mock.lastCall).toEqual(['Airport']);
    action('rename').run();
    expect(controller.getTextEntry()).toMatchObject({ label: 'Name', value: 'Airport', inputMode: 'text' });
    key('KeyA', 'a', false, true);
    expect(applyTextInputEdit).toHaveBeenCalledWith('KeyA', 'a', 120, true, true);
    enterText('Airport feed');
    expect(send.mock.lastCall![0]).toMatchObject({ action: 'rename', soundId: 'station', name: 'Airport feed' });
    reply({ ok: false, message: 'You do not have permission to change this sound.' });
    await Promise.resolve();
    expect(status.mock.lastCall).toEqual(['You do not have permission to change this sound.']);
    expect(controller.getTextEntry()?.value).toBe('Airport feed');
  });

  it('hides Add without its source permission and returns through source choices on Escape', async () => {
    const { open, key, status, state } = setup();
    const { onCancel } = await open('one-shot', false);
    key('Enter');
    expect(status.mock.lastCall).toEqual(['Sounds, Door open, Built-in']);
    key('Escape');
    expect(status.mock.lastCall).toEqual(['Select sound, Sound']);
    key('Escape');
    expect(state.mode).toBe('itemProperties');
    expect(onCancel).toHaveBeenCalledOnce();
  });

  it('adds a linked stream through Name, URL and kind and returns it selected', async () => {
    const { open, key, enterText, controller, send, reply } = setup();
    const { onSelect } = await open();
    key('ArrowDown'); key('Enter'); key('Enter');
    expect(controller.getTextEntry()?.label).toBe('Name');
    enterText('River feed');
    expect(controller.getTextEntry()?.label).toBe('Public audio URL');
    enterText('http://example.com:8000/river');
    key('ArrowDown'); key('Enter');
    expect(send.mock.lastCall![0]).toMatchObject({ action: 'add_link', name: 'River feed', url: 'http://example.com:8000/river', kind: 'stream' });
    reply({ soundId: 'river' }); await Promise.resolve();
    expect(onSelect).toHaveBeenCalledWith('sound:river');
    expect(controller.getTextEntry()).toBeNull();
  });

  it('waits for upload acknowledgments and highlights the uploaded resource', async () => {
    const { open, key, controller, send, reply, enterText, status } = setup();
    await open('manage'); key('Enter'); key('Enter');
    const input = document.querySelector<HTMLInputElement>('input[type="file"]')!;
    const file = new File(['abc'], 'sample.ogg');
    vi.spyOn(file, 'slice').mockImplementation((start = 0, end = 3) => ({ arrayBuffer: async () => new TextEncoder().encode('abc'.slice(start, end)).buffer } as Blob));
    Object.defineProperty(input, 'files', { value: [file] }); input.dispatchEvent(new Event('change'));
    expect(controller.getTextEntry()?.value).toBe('sample'); enterText('Sample');
    expect(send.mock.lastCall![0]).toMatchObject({ action: 'begin_upload', filename: 'sample.ogg', name: 'Sample' });
    reply({ uploadId: 'pending', chunkBytes: 2 });
    await vi.waitFor(() => expect(send.mock.lastCall![0]).toMatchObject({ action: 'upload_chunk', uploadId: 'pending', data: 'YWI=' }));
    reply({});
    await vi.waitFor(() => expect(send.mock.lastCall![0]).toMatchObject({ action: 'upload_chunk', uploadId: 'pending', data: 'Yw==' }));
    reply({});
    await vi.waitFor(() => expect(send.mock.lastCall![0]).toMatchObject({ action: 'finish_upload', uploadId: 'pending' }));
    reply({ soundId: 'sample' });
    await vi.waitFor(() => expect(send.mock.lastCall![0]).toMatchObject({ action: 'list', purpose: 'manage' }));
    reply({ sounds: [...sounds, { id: 'sample', name: 'Sample', kind: 'recording', source: 'upload' }], canUpload: true });
    await Promise.resolve();
    expect(status.mock.lastCall).toEqual(['Sounds, Sample']);
  });

  it('does not reannounce source choices or replace a prompt when a list reply arrives late', async () => {
    const { controller, key, reply, status, action, state } = setup();
    controller.open({ title: 'Select sound', purpose: 'continuous', onCancel: vi.fn() });
    key('ArrowDown');
    const announcements = status.mock.calls.length;
    reply({ sounds, canAddLink: true, canUpload: true }); await Promise.resolve();
    expect(status).toHaveBeenCalledTimes(announcements);
    expect(status.mock.lastCall).toEqual(['Link']);
    key('Enter'); key('ArrowDown');
    controller.reconcileAccess();
    action('rename').run();
    state.nicknameInput = 'New draft';
    const promptAnnouncements = status.mock.calls.length;
    reply({ sounds }); await Promise.resolve();
    expect(status).toHaveBeenCalledTimes(promptAnnouncements);
    expect(controller.getTextEntry()).toMatchObject({ label: 'Name', value: 'New draft' });
  });

  it('preserves a rejected link URL and ignores a held Enter across lists', async () => {
    const { open, key, controller, enterText, reply, status } = setup();
    await open();
    key('ArrowDown'); key('Enter');
    controller.key('Enter', '', false, false, true);
    expect(controller.getTextEntry()).toBeNull();
    key('Enter'); enterText('River'); enterText('https://example.com/river'); key('Enter');
    reply({ ok: false, message: 'This link opens a web page.' }); await Promise.resolve();
    expect(status.mock.lastCall).toEqual(['This link opens a web page.']);
    key('Escape');
    expect(controller.getTextEntry()).toMatchObject({ label: 'Public audio URL', value: 'https://example.com/river' });
  });
});

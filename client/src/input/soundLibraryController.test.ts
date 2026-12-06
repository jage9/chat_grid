// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { incomingMessageSchema } from '../network/protocol';
import type { SoundLibraryRequest, SoundLibraryResult } from '../network/soundLibraryProtocol';
import { createSoundLibraryController } from './soundLibraryController';

const sounds: NonNullable<SoundLibraryResult['sounds']> = [
  { id: 'door', name: 'Door open', source: 'builtin', kind: 'recording', url: '/sounds/door.ogg' },
  { id: 'station', name: 'Airport', source: 'link', kind: 'stream', url: 'https://example.com/airport', canEdit: true, canRemove: true },
];

beforeEach(() => {
  vi.stubGlobal('Audio', class extends EventTarget {
    src = '';
    play = vi.fn(async () => {});
    pause = vi.fn();
    load = vi.fn();
    removeAttribute = vi.fn();
  });
  HTMLDialogElement.prototype.showModal = function () { this.open = true; };
  HTMLDialogElement.prototype.close = function () { this.open = false; };
});

afterEach(() => {
  vi.unstubAllGlobals();
  document.body.replaceChildren();
});

function setup() {
  const send = vi.fn<(request: SoundLibraryRequest) => boolean>(() => true);
  const controller = createSoundLibraryController({ send, url: url => url, previewVolume: () => 0.5, blip: vi.fn() });
  const grid = document.createElement('button');
  document.body.append(grid);
  grid.focus();
  function reply(patch: Partial<SoundLibraryResult>) {
    const response = incomingMessageSchema.parse({
      type: 'sound_library_result', requestId: send.mock.lastCall![0].requestId, ok: true, message: '', ...patch,
    });
    if (response.type !== 'sound_library_result') throw new Error('Unexpected packet.');
    controller.result(response);
  }
  const available = () => document.querySelector<HTMLSelectElement>('select[aria-label="Available sounds"]')!;
  const action = (text: string) => [...document.querySelectorAll('dialog button')].find(element => element.textContent === text) as HTMLButtonElement;
  const status = () => document.querySelector<HTMLElement>('[role="status"]')!.textContent;
  return { controller, send, grid, reply, available, action, status };
}

function key(element: HTMLElement, code: string, options?: KeyboardEventInit) {
  element.dispatchEvent(new KeyboardEvent('keydown', { code, key: code, bubbles: true, cancelable: true, ...options }));
}

describe('sound picker', () => {
  it('uses the grid purpose, browses silently, previews explicitly and returns focus on selection', async () => {
    const { controller, send, grid, reply, available, status } = setup();
    const onSelect = vi.fn();
    controller.open({ title: 'Select use sound', purpose: 'one-shot', allowNone: true, current: 'none', onSelect, onCancel: vi.fn() });
    expect(send.mock.lastCall![0]).toMatchObject({ action: 'list', purpose: 'one-shot' });
    reply({ sounds: [sounds[0]] });
    await Promise.resolve();
    expect(document.activeElement).toBe(available());
    key(available(), 'ArrowDown');
    expect(available().value).toBe('door');
    expect(status()).toBe('Built-in / Door open, recording');
    key(available(), 'Space', { key: ' ' });
    expect(status()).toContain('Shift+Enter');
    key(available(), 'Enter', { shiftKey: true });
    await Promise.resolve();
    expect(status()).toContain('Previewing Door open');
    key(available(), 'Enter', { shiftKey: true, repeat: true });
    expect(status()).toContain('Previewing Door open');
    key(available(), 'Enter', { shiftKey: true });
    expect(status()).toBe('Preview stopped.');
    key(available(), 'Enter');
    expect(onSelect).toHaveBeenCalledWith('sound:door');
    expect(document.activeElement).toBe(grid);
  });

  it('keeps a stale rename draft and presents the server permission denial', async () => {
    const { controller, send, reply, available, action, status } = setup();
    const onCancel = vi.fn();
    controller.open({ title: 'Sound library', purpose: 'manage', onCancel });
    reply({ sounds, canAddLink: true, canUpload: true });
    await Promise.resolve();
    expect(action('Add link')).toBeTruthy();
    key(available(), 'ArrowDown');
    key(available(), 'ContextMenu');
    action('Rename').click();
    const name = document.querySelector<HTMLInputElement>('dialog form input')!;
    name.value = 'Airport feed';
    document.querySelector('dialog form')!.dispatchEvent(new SubmitEvent('submit', { bubbles: true, cancelable: true }));
    expect(send.mock.lastCall![0]).toMatchObject({ action: 'rename', soundId: 'station', name: 'Airport feed' });
    reply({ ok: false, message: 'You do not have permission to change this sound.' });
    await Promise.resolve();
    expect(status()).toBe('You do not have permission to change this sound.');
    expect(name.value).toBe('Airport feed');
    controller.close();
    expect(onCancel).not.toHaveBeenCalled();
  });

  it('waits for each upload acknowledgment and highlights the sound after it is published', async () => {
    const { controller, send, reply, available, action } = setup();
    controller.open({ title: 'Select emitted sound', purpose: 'continuous', onCancel: vi.fn() });
    reply({ sounds, canUpload: true, maxUploadBytes: 25_000_000 });
    await Promise.resolve();
    action('Upload file').click();
    const fileInput = document.querySelector<HTMLInputElement>('input[type="file"]')!;
    const file = new File(['abc'], 'sample.ogg');
    vi.spyOn(file, 'slice').mockImplementation((start = 0, end = 3) => ({
      arrayBuffer: async () => new TextEncoder().encode('abc'.slice(start, end)).buffer,
    } as Blob));
    Object.defineProperty(fileInput, 'files', { value: [file] });
    fileInput.dispatchEvent(new Event('change'));
    document.querySelector('dialog form')!.dispatchEvent(new SubmitEvent('submit', { cancelable: true }));
    expect(send.mock.lastCall![0]).toMatchObject({ action: 'begin_upload', filename: 'sample.ogg', name: 'sample' });
    reply({ uploadId: 'pending', chunkBytes: 2 });
    await vi.waitFor(() => expect(send.mock.lastCall![0]).toMatchObject({ action: 'upload_chunk', uploadId: 'pending', data: 'YWI=' }));
    reply({});
    await vi.waitFor(() => expect(send.mock.lastCall![0]).toMatchObject({ action: 'upload_chunk', uploadId: 'pending', data: 'Yw==' }));
    reply({});
    await vi.waitFor(() => expect(send.mock.lastCall![0]).toMatchObject({ action: 'finish_upload', uploadId: 'pending' }));
    reply({ soundId: 'sample', message: 'Sound uploaded.' });
    await vi.waitFor(() => expect(send.mock.lastCall![0]).toMatchObject({ action: 'list', purpose: 'continuous' }));
    reply({ sounds: [...sounds, { id: 'sample', name: 'Sample', kind: 'recording', source: 'upload' }], canUpload: true });
    await Promise.resolve();
    expect(available().value).toBe('sample');
  });
});

// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { incomingMessageSchema } from '../network/protocol';
import type { SoundLibraryRequest, SoundLibraryResult } from '../network/soundLibraryProtocol';
import { createSoundLibraryController } from './soundLibraryController';
import type { GameMode } from '../state/interfaceState';
import { applyTextInput, shouldReplaceCurrentText } from './textInput';
import type { ConfirmationRequest } from './confirmationController';

const fields = [
  { id: 'name', label: 'Name', tooltip: 'Name this sound in the shared library.', valueType: 'text', minLength: 1, maxLength: 120 },
  { id: 'volume', label: 'Volume', tooltip: 'How loud this sound plays everywhere it is used, as a percent.', valueType: 'number', range: { min: 0, max: 100, step: 1 } },
  { id: 'url', label: 'Public audio URL', tooltip: 'Use a public audio recording, stream or playlist URL.', valueType: 'text', minLength: 1, maxLength: 2048 },
];
const sounds: NonNullable<SoundLibraryResult['sounds']> = [
  { id: 'door', name: 'Door open', source: 'builtin', kind: 'recording', url: '/sounds/door.ogg' },
  { id: 'station', name: 'Airport', source: 'link', kind: 'stream', url: 'https://example.com/airport', canEdit: true, canRemove: true },
];

const intent = (id: string) => ({ id, data: {} });
const client = (adapter: string) => ({ kind: 'client' as const, adapter });
const interaction = (id: string, label: string, target?: string) => ({
  id, label, tooltip: '', executor: { kind: 'interaction' as const, action: intent(target ? `${id}:${target}` : id) },
});
function offers(response: Partial<SoundLibraryResult>): Partial<SoundLibraryResult> {
  if (!response.sounds) return {};
  const actions = [];
  if (response.canAddLink) actions.push({ ...interaction('add', 'Add link'), source: 'link' as const });
  if (response.canUpload) actions.push({ id: 'upload', label: 'Upload file', tooltip: '', source: 'sound' as const, executor: client('sound-library-upload') });
  const resourceActions = Object.fromEntries(response.sounds.map(sound => [sound.id, [
    ...(sound.canEdit ? [
      interaction('test', 'Test source', sound.id),
      interaction('rename', 'Rename', sound.id),
      sound.source === 'link' ? interaction('change_url', 'Change URL', sound.id)
        : { id: 'replace_file', label: 'Replace file', tooltip: '', executor: client('sound-library-upload') },
      interaction('volume', `Volume, ${sound.volume ?? 100} percent`, sound.id),
    ] : []),
    ...(sound.canRemove ? [interaction('remove', 'Delete sound', sound.id)] : []),
  ]]));
  return { actions, resourceActions };
}

class ProbeElement extends EventTarget {
  src = '';
  crossOrigin = '';
  play = vi.fn(async () => {});
  pause = vi.fn();
  load = vi.fn();
  removeAttribute = vi.fn();
}
const probes: ProbeElement[] = [];
beforeEach(() => {
  probes.length = 0;
  vi.stubGlobal('Audio', class extends ProbeElement { constructor() { super(); probes.push(this); } });
});
afterEach(() => { vi.unstubAllGlobals(); document.body.replaceChildren(); });

function setup() {
  const send = vi.fn<(request: SoundLibraryRequest) => boolean>(() => true);
  const status = vi.fn(), cue = vi.fn();
  const state = { mode: 'itemProperties' as GameMode, nicknameInput: '', cursorPos: 0 };
  let replace = false;
  const applyTextInputEdit = vi.fn((code: string, key: string, maxLength: number, _ctrl: boolean, allowReplace: boolean) => {
    const replacement = shouldReplaceCurrentText(code, key, allowReplace && replace);
    replace = replacement.replaceTextOnNextType;
    if (replacement.shouldReplace) { state.nicknameInput = ''; state.cursorPos = 0; }
    const next = applyTextInput(key || code, state.nicknameInput, state.cursorPos, maxLength);
    state.nicknameInput = next.newString; state.cursorPos = next.newCursorPos;
  });
  const grid = document.createElement('button'); document.body.append(grid); grid.focus();
  const confirm = vi.fn<(request: ConfirmationRequest) => void>();
  const closeConfirmation = vi.fn(() => true);
  const adapter = { element: document.createElement('audio'), play: vi.fn(async () => {}), dispose: vi.fn() };
  const createPreview = vi.fn(async (_url: string, _signal: AbortSignal, _gain: number) => adapter);
  const controller = createSoundLibraryController({ state, send, status, announce: (title, row) => status(`${title}, ${row}`), focus: () => grid.focus(),
    applyTextInputEdit, setReplaceTextOnNextType: value => { replace = value; }, confirm, closeConfirmation, url: url => url, createPreview, cue, blip: vi.fn() });
  function reply(patch: Partial<SoundLibraryResult>) {
    const response = incomingMessageSchema.parse({ type: 'sound_library_result', requestId: send.mock.lastCall![0].requestId,
      ok: true, message: '', fields, ...offers(patch), ...patch });
    if (response.type !== 'sound_library_result') throw new Error('Unexpected packet.');
    controller.result(response);
  }
  const key = (code: string, keyValue = '', shift = false, ctrl = false) => controller.key(code, keyValue, shift, ctrl);
  const enterText = (value: string) => { state.nicknameInput = value; key('Enter'); };
  const action = (id: string) => controller.getContextCommands().find(command => command.id === id)!;
  async function replyView(id: 'name' | 'url' | 'volume' | 'delete', value = '') {
    const view = id === 'delete' ? { id, kind: 'confirm', title: 'Delete sound', message: 'Delete Airport?',
      submit: intent('confirm-remove') }
      : { id, kind: 'text', title: fields.find(field => field.id === id)!.label,
        label: fields.find(field => field.id === id)!.label, value, submit: intent(`submit-${id}`) };
    const parsed = incomingMessageSchema.parse({ type: 'sound_library_result', requestId: send.mock.lastCall![0].requestId,
      ok: true, message: '', view });
    if (parsed.type !== 'sound_library_result') throw new Error('Wrong reply type');
    controller.result(parsed);
    await Promise.resolve();
  }
  async function replyLinkForm() {
    reply({ next: client('sound-library-link-form'), view: { id: 'sound-library-link-type', kind: 'list', title: 'Sound type', message: '', focus: '', commands: [], label: 'Text', value: '', maxLength: 1000, submitLabel: 'Save', inserts: [], rows: [
      { id: 'recording', label: 'Recording', tooltip: 'An audio file that ends.', action: intent('type-recording'), shortcut: '', menu: [] },
      { id: 'stream', label: 'Live stream', tooltip: 'A continuous live audio feed.', action: intent('type-stream'), shortcut: '', menu: [] },
      { id: 'playlist', label: 'Playlist', tooltip: 'An M3U or PLS list of public audio URLs.', action: intent('type-playlist'), shortcut: '', menu: [] },
    ] } });
    await Promise.resolve();
  }
  async function open(purpose: 'manage' | 'one-shot' | 'continuous' = 'continuous', grants = true) {
    const onSelect = vi.fn(), onCancel = vi.fn();
    controller.open({ title: 'Select sound', purpose, allowNone: true, current: 'none', onSelect, onCancel });
    reply({ sounds, canAddLink: grants, canUpload: grants, maxUploadBytes: 25_000_000 });
    await Promise.resolve();
    return { onSelect, onCancel };
  }
  return { controller, send, grid, reply, replyView, replyLinkForm, state, key, enterText, action, open, status, applyTextInputEdit, confirm, closeConfirmation, cue, adapter, createPreview };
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
    expect(status.mock.lastCall).toEqual([label.startsWith('Links') ? 'Add link' : 'Upload file']);
    key('Escape');
    expect(status.mock.lastCall).toEqual([`Select sound, ${label.startsWith('Links') ? 'Link' : 'Sound'}`]);
  });

  it('offers Sound then Link with None and the creation action first and uses the regular list and return focus', async () => {
    const { open, key, status, controller, grid, adapter, createPreview } = setup();
    const { onSelect } = await open();
    expect(document.querySelector('dialog')).toBeNull();
    expect(status.mock.lastCall).toEqual(['Select sound, Sound']);
    key('Enter');
    expect(status.mock.lastCall).toEqual(['Sounds, None']);
    key('ArrowDown');
    expect(status.mock.lastCall).toEqual(['Upload file']);
    key('ArrowDown');
    expect(status.mock.lastCall).toEqual(['Door open, Built-in']);
    expect(document.activeElement).toBe(grid);
    key('Enter', '', true);
    await vi.waitFor(() => expect(status.mock.lastCall).toEqual(['Preview started.']));
    expect(createPreview).toHaveBeenCalledOnce();
    expect(createPreview.mock.lastCall![0]).toBe('/sounds/door.ogg');
    expect(adapter.play).toHaveBeenCalledOnce();
    expect(probes).toHaveLength(0);
    expect(status.mock.lastCall).toEqual(['Preview started.']);
    key('Enter', '', true);
    expect(status.mock.lastCall).toEqual(['Preview stopped.']);
    expect(adapter.dispose).toHaveBeenCalledOnce();
    key('Enter');
    expect(onSelect).toHaveBeenCalledWith('sound:door');
    expect(controller.getTextEntry()).toBeNull();
    expect(document.activeElement).toBe(grid);
  });

  it('cancels a pending private preview when the picker closes', async () => {
    const { open, key, createPreview, adapter, status } = setup();
    let finish = (_value: typeof adapter) => {};
    createPreview.mockImplementationOnce(() => new Promise(resolve => { finish = resolve; }));
    const { onSelect } = await open();
    key('Enter'); key('ArrowDown'); key('ArrowDown'); key('Enter', '', true);
    expect(createPreview).toHaveBeenCalledOnce();
    const signal = createPreview.mock.lastCall![1];
    key('Enter');
    expect(onSelect).toHaveBeenCalledOnce();
    expect(signal.aborted).toBe(true);
    finish(adapter);
    await Promise.resolve();
    expect(adapter.play).not.toHaveBeenCalled();
    expect(adapter.dispose).toHaveBeenCalledOnce();
    expect(status.mock.calls).not.toContainEqual(['Preview started.']);
  });

  it('loads a test source silently through the shared media element', async () => {
    const { open, key, action, reply, status, createPreview } = setup();
    await open('manage');
    key('ArrowDown'); key('Enter'); key('ArrowDown');
    action('test').run();
    reply({ message: 'Source is reachable.', next: client('sound-library-test-source') });
    await vi.waitFor(() => expect(probes).toHaveLength(1));
    const [probe] = probes;
    expect(probe.src).toBe('https://example.com/airport');
    expect(probe.crossOrigin).toBe('anonymous');
    probe.dispatchEvent(new Event('canplay'));
    await vi.waitFor(() => expect(status.mock.lastCall).toEqual(['Source is reachable.']));
    expect(status).not.toHaveBeenCalledWith('Testing source.');
    expect(createPreview).not.toHaveBeenCalled();
    expect(probe.play).not.toHaveBeenCalled();
    expect(probe.removeAttribute).toHaveBeenCalledOnce();
  });

  it('keeps link editing drafts through denied saves and uses standard text input', async () => {
    const { open, key, status, controller, enterText, action, send, reply, replyView, applyTextInputEdit } = setup();
    await open('manage');
    key('ArrowDown'); key('Enter');
    expect(status.mock.lastCall).toEqual(['Links, Add link']);
    key('ArrowDown');
    expect(status.mock.lastCall).toEqual(['Airport']);
    action('rename').run();
    expect(send.mock.lastCall![0]).toMatchObject({ action: 'context', interaction: intent('rename:station') });
    await replyView('name', 'Airport');
    expect(controller.getTextEntry()).toMatchObject({ label: 'Name', value: 'Airport', inputMode: 'text' });
    key('KeyA', 'a', false, true);
    expect(applyTextInputEdit).toHaveBeenCalledWith('KeyA', 'a', 120, true, true);
    enterText('Airport feed');
    expect(send.mock.lastCall![0]).toMatchObject({ action: 'context', interaction: intent('submit-name'), value: 'Airport feed' });
    reply({ ok: false, message: 'You do not have permission to change this sound.' });
    await Promise.resolve();
    expect(status.mock.lastCall).toEqual(['You do not have permission to change this sound.']);
    expect(controller.getTextEntry()?.value).toBe('Airport feed');
  });

  it('clears an assigned optional sound from its list and keeps None out of required and management lists', async () => {
    const { controller, reply, status, key } = setup();
    const onSelect = vi.fn();
    controller.open({ title: 'Select sound', purpose: 'continuous', current: 'sound:station', allowNone: true, onSelect, onCancel: vi.fn() });
    reply({ sounds, canAddLink: true }); await Promise.resolve();
    expect(status.mock.lastCall).toEqual(['Links, Airport']);
    key('ArrowUp'); key('ArrowUp');
    expect(status.mock.lastCall).toEqual(['None']);
    key('Enter');
    expect(onSelect).toHaveBeenCalledWith('none');
    controller.open({ title: 'Select ambiance sound', purpose: 'ambiance', current: 'sound:station', onSelect, onCancel: vi.fn() });
    reply({ sounds, canAddLink: true }); await Promise.resolve();
    key('ArrowUp');
    expect(status.mock.lastCall).toEqual(['Add link']);
    key('ArrowUp');
    expect(status.mock.lastCall).toEqual(['Airport']);
    controller.open({ title: 'Sound library', purpose: 'manage', allowNone: true, onCancel: vi.fn() });
    reply({ sounds }); await Promise.resolve();
    key('Enter');
    expect(status.mock.lastCall).toEqual(['Sounds, Door open, Built-in']);
  });

  it('changes only the URL of a linked sound, keeps a rejected draft and returns to its actions', async () => {
    const { open, key, action, controller, enterText, send, reply, replyView, status } = setup();
    await open('manage'); key('ArrowDown'); key('Enter'); key('ArrowDown');
    expect(controller.getContextCommands().map(command => command.label)).toContain('Change URL');
    action('change_url').run();
    await replyView('url', 'https://example.com/airport');
    expect(controller.getTextEntry()).toMatchObject({ label: 'Public audio URL', value: 'https://example.com/airport', inputMode: 'url' });
    enterText('https://example.com/terminal');
    expect(send.mock.lastCall![0]).toMatchObject({ type: 'sound_library', action: 'context', interaction: intent('submit-url'), value: 'https://example.com/terminal' });
    reply({ ok: false, message: 'This link opens a web page.' }); await Promise.resolve();
    expect(controller.getTextEntry()?.value).toBe('https://example.com/terminal');
    key('Escape');
    expect(controller.getTextEntry()).toBeNull();
    expect(status.mock.lastCall).toEqual(['Airport, Preview or stop']);
    key('ArrowDown'); key('ArrowDown'); key('ArrowDown');
    expect(status.mock.lastCall).toEqual(['Change URL']);
    key('Enter'); await replyView('url', 'https://example.com/airport'); enterText('https://example.com/terminal');
    reply({ message: 'Sound replaced.', soundId: 'station' }); await Promise.resolve();
    reply({ sounds: sounds.map(sound => sound.id === 'station' ? { ...sound, url: 'https://example.com/terminal' } : sound), canAddLink: true }); await Promise.resolve();
    expect(status.mock.calls.slice(-2)).toEqual([['Links, Airport'], ['Sound replaced.']]);
  });

  it('sets a library volume from its actions and shows the accepted value', async () => {
    const { open, key, action, controller, enterText, send, reply, replyView, status, createPreview } = setup();
    await open('manage'); key('ArrowDown'); key('Enter'); key('ArrowDown');
    expect(controller.getContextCommands().map(command => command.label)).toContain('Volume, 100 percent');
    action('volume').run();
    await replyView('volume', '100');
    expect(controller.getTextEntry()).toMatchObject({ label: 'Volume', value: '100' });
    enterText('40');
    expect(send.mock.lastCall![0]).toMatchObject({ type: 'sound_library', action: 'context', interaction: intent('submit-volume'), value: '40' });
    reply({ message: 'Volume set to 40 percent.', soundId: 'station' }); await Promise.resolve();
    reply({ sounds: sounds.map(sound => sound.id === 'station' ? { ...sound, volume: 40 } : sound), canAddLink: true }); await Promise.resolve();
    expect(status.mock.calls.slice(-2)).toEqual([['Links, Airport'], ['Volume set to 40 percent.']]);
    expect(controller.getContextCommands().map(command => command.label)).toContain('Volume, 40 percent');
    // A private preview plays at the accepted library volume, including silence.
    action('preview').run();
    await vi.waitFor(() => expect(createPreview).toHaveBeenCalled());
    expect(createPreview.mock.lastCall![2]).toBe(0.4);
    action('preview').run();
    action('volume').run();
    await replyView('volume', '40');
    enterText('0');
    reply({ message: 'Volume set to 0 percent.', soundId: 'station' }); await Promise.resolve();
    reply({ sounds: sounds.map(sound => sound.id === 'station' ? { ...sound, volume: 0 } : sound), canAddLink: true }); await Promise.resolve();
    action('preview').run();
    await vi.waitFor(() => expect(createPreview).toHaveBeenCalledTimes(2));
    expect(createPreview.mock.lastCall![2]).toBe(0);
  });

  it('replaces an uploaded file without asking for a name and returns to its actions on cancel', async () => {
    const { controller, key, action, send, reply, status } = setup();
    const library = [...sounds, { id: 'clip', name: 'Clip', source: 'upload' as const, kind: 'recording' as const, url: '/media/clip', canEdit: true, useCount: 2 }];
    controller.open({ title: 'Sound library', purpose: 'manage', onCancel: vi.fn() });
    reply({ sounds: library, canUpload: true }); await Promise.resolve();
    key('Enter'); key('ArrowDown'); key('ArrowDown');
    expect(status.mock.lastCall).toEqual(['Clip']);
    expect(controller.getContextCommands().map(command => command.label)).toEqual(expect.arrayContaining(['Rename', 'Replace file']));
    action('replace_file').run();
    document.querySelector('input[type="file"]')!.dispatchEvent(new Event('cancel'));
    expect(status.mock.lastCall).toEqual(['Clip, Preview or stop']);
    key('ArrowDown'); key('ArrowDown'); key('ArrowDown');
    expect(status.mock.lastCall).toEqual(['Replace file']);
    key('Enter');
    const input = document.querySelector<HTMLInputElement>('input[type="file"]')!;
    Object.defineProperty(input, 'files', { value: [new File(['abc'], 'newer.ogg')] }); input.dispatchEvent(new Event('change'));
    expect(controller.getTextEntry()).toBeNull();
    expect(send.mock.lastCall![0]).toEqual({ type: 'sound_library', requestId: expect.any(String), action: 'begin_upload', filename: 'newer.ogg', soundId: 'clip' });
    reply({ ok: false, message: 'Finish or cancel a pending sound upload first.' }); await Promise.resolve();
    expect(status.mock.lastCall).toEqual(['Finish or cancel a pending sound upload first.']);
    key('Escape');
    expect(status.mock.lastCall).toEqual(['Sounds, Clip']);
  });

  it('offers the field\'s named sources beside Sound and Link and returns to the chosen one', async () => {
    const { controller, reply, key, status, send } = setup();
    const inserts = [
      { label: 'Result', value: '{result}', tooltip: 'Play the library sound named by the result.' },
      { label: 'Variable, mood', value: '{var:mood}', tooltip: 'Play the library sound named by mood.' },
    ];
    const onSelect = vi.fn();
    controller.open({ title: 'Select Sound', purpose: 'one-shot-playlist', allowNone: true, current: 'none', inserts, onSelect, onCancel: vi.fn() });
    expect(send.mock.lastCall![0]).toMatchObject({ action: 'list', purpose: 'one-shot-playlist' });
    reply({ sounds }); await Promise.resolve();
    expect(status.mock.lastCall).toEqual(['Select Sound, Sound']);
    key('Space', ' ');
    expect(status.mock.lastCall).toEqual(['Choose a built-in or uploaded recording, or a playlist with declared recording lengths.']);
    key('ArrowDown'); key('Space', ' ');
    expect(status.mock.lastCall).toEqual(['Choose a linked recording or a playlist with declared recording lengths.']);
    key('ArrowDown');
    expect(status.mock.lastCall).toEqual(['Result']);
    key('Space', ' ');
    expect(status.mock.lastCall).toEqual(['Play the library sound named by the result.']);
    key('ArrowDown'); key('ArrowDown');
    expect(status.mock.lastCall).toEqual(['None']);
    key('ArrowUp'); key('Enter');
    expect(onSelect).toHaveBeenCalledWith('{var:mood}');

    status.mockClear();
    controller.open({ title: 'Select Sound', purpose: 'one-shot-playlist', allowNone: true, current: '{var:mood}', inserts, onSelect: vi.fn(), onCancel: vi.fn() });
    expect(status.mock.calls).toEqual([['Select Sound, Variable, mood']]);
    reply({ sounds }); await Promise.resolve();
    expect(status.mock.calls).toEqual([['Select Sound, Variable, mood']]);
    key('ArrowUp');
    expect(status.mock.lastCall).toEqual(['Result']);
  });

  it('hides Add without its source permission and returns through source choices on Escape', async () => {
    const { open, key, status, state } = setup();
    const { onCancel } = await open('one-shot', false);
    key('Enter');
    expect(status.mock.lastCall).toEqual(['Sounds, None']);
    key('ArrowDown');
    expect(status.mock.lastCall).toEqual(['Door open, Built-in']);
    key('Escape');
    expect(status.mock.lastCall).toEqual(['Select sound, Sound']);
    key('Escape');
    expect(state.mode).toBe('itemProperties');
    expect(onCancel).toHaveBeenCalledOnce();
  });

  it('adds a linked stream through Name, URL and kind and returns it selected', async () => {
    const { open, key, enterText, controller, send, reply, replyLinkForm, status } = setup();
    const { onSelect } = await open();
    key('ArrowDown'); key('Enter'); key('ArrowDown'); key('Enter');
    await replyLinkForm();
    expect(controller.getTextEntry()?.label).toBe('Name');
    enterText('River feed');
    expect(controller.getTextEntry()).toMatchObject({ label: 'Public audio URL', inputMode: 'url', maxLength: 2048 });
    controller.key('Enter', '', false, false, true);
    expect(controller.getTextEntry()).toMatchObject({ label: 'Public audio URL', inputMode: 'url', maxLength: 2048 });
    enterText('http://example.com:8000/river');
    expect(status.mock.lastCall).toEqual(['Sound type, Recording']);
    key('ArrowDown'); key('Enter');
    expect(send.mock.lastCall![0]).toMatchObject({ action: 'context', interaction: intent('type-stream'), name: 'River feed', url: 'http://example.com:8000/river' });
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
    expect(send.mock.lastCall![0]).toMatchObject({ action: 'begin_upload', purpose: 'manage', filename: 'sample.ogg', name: 'Sample' });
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
    expect(status.mock.calls.flat().filter(message => message.startsWith('Upload'))).toEqual([]);
  });

  it('speaks upload progress only after half a second and then throttles it', async () => {
    vi.useFakeTimers();
    try {
      const { open, key, send, reply, enterText, status } = setup();
      await open('manage'); key('Enter'); key('Enter');
      const input = document.querySelector<HTMLInputElement>('input[type="file"]')!;
      const file = new File(['abc'], 'sample.ogg');
      vi.spyOn(file, 'slice').mockImplementation((start = 0, end = 3) => ({ arrayBuffer: async () => new TextEncoder().encode('abc'.slice(start, end)).buffer } as Blob));
      Object.defineProperty(input, 'files', { value: [file] }); input.dispatchEvent(new Event('change'));
      enterText('Sample');
      const spoken = () => status.mock.calls.flat().filter(message => message.startsWith('Upload'));
      await vi.advanceTimersByTimeAsync(499);
      expect(spoken()).toEqual([]);
      await vi.advanceTimersByTimeAsync(1);
      expect(spoken()).toEqual(['Uploading.']);
      reply({ uploadId: 'pending', chunkBytes: 1 }); await vi.advanceTimersByTimeAsync(0);
      reply({}); await vi.advanceTimersByTimeAsync(2000);
      reply({}); await vi.advanceTimersByTimeAsync(0);
      reply({}); await vi.advanceTimersByTimeAsync(0);
      expect(send.mock.lastCall![0]).toMatchObject({ action: 'finish_upload' });
      expect(spoken()).toEqual(['Uploading.', 'Uploaded 67 percent.']);
    } finally { vi.useRealTimers(); }
  });

  it('does not reannounce source choices or replace a prompt when a list reply arrives late', async () => {
    const { controller, key, reply, replyView, status, action, state, send } = setup();
    controller.open({ title: 'Select sound', purpose: 'continuous', onCancel: vi.fn() });
    key('ArrowDown');
    const announcements = status.mock.calls.length;
    reply({ sounds, canAddLink: true, canUpload: true }); await Promise.resolve();
    expect(status).toHaveBeenCalledTimes(announcements);
    expect(status.mock.lastCall).toEqual(['Link']);
    key('Enter'); key('ArrowDown');
    controller.reconcileAccess();
    const refreshId = send.mock.lastCall![0].requestId;
    action('rename').run();
    await replyView('name', 'Airport');
    state.nicknameInput = 'New draft';
    const promptAnnouncements = status.mock.calls.length;
    controller.result({ type: 'sound_library_result', requestId: refreshId, ok: true, message: '', sounds, fields });
    await Promise.resolve();
    expect(status).toHaveBeenCalledTimes(promptAnnouncements);
    expect(controller.getTextEntry()).toMatchObject({ label: 'Name', value: 'New draft' });
  });

  it('preserves a rejected link URL and ignores a held Enter across lists', async () => {
    const { open, key, controller, enterText, reply, replyLinkForm, status } = setup();
    await open();
    key('ArrowDown'); key('Enter'); key('ArrowDown');
    controller.key('Enter', '', false, false, true);
    expect(controller.getTextEntry()).toBeNull();
    key('Enter'); await replyLinkForm(); enterText('River'); enterText('https://example.com/river'); key('Enter'); key('Enter');
    reply({ ok: false, message: 'This link opens a web page.' }); await Promise.resolve();
    expect(status.mock.lastCall).toEqual(['This link opens a web page.']);
    key('Escape');
    expect(controller.getTextEntry()).toMatchObject({ label: 'Public audio URL', value: 'https://example.com/river' });
  });

  it('uses projected text limits for real typing and a changed constraint without replacing the draft', async () => {
    const { open, key, action, controller, state, reply, replyView, send, status } = setup();
    await open('manage'); key('ArrowDown'); key('Enter'); key('ArrowDown'); action('rename').run();
    await replyView('name', 'Airport');
    for (const character of 'River') key('KeyR', character);
    expect(controller.getTextEntry()).toMatchObject({ value: 'River', maxLength: 120 });
    controller.reconcileAccess();
    reply({ sounds, fields: fields.map(field => field.id === 'name' ? { ...field, maxLength: 3 } : field) }); await Promise.resolve();
    expect(state.nicknameInput).toBe('River');
    expect(controller.getTextEntry()?.maxLength).toBe(3);
    const sent = send.mock.calls.length; key('Enter');
    expect(send).toHaveBeenCalledTimes(sent); expect(status.mock.lastCall![0]).toContain('3');
    key('Backspace'); key('Backspace'); key('Enter');
    expect(send.mock.lastCall![0]).toMatchObject({ action: 'context', interaction: intent('submit-name'), value: 'Riv' });
  });

  it('retires delete confirmation callbacks when the picker closes or is replaced', async () => {
    const { open, key, action, controller, confirm, closeConfirmation, send, state, replyView } = setup();
    await open('manage'); key('ArrowDown'); key('Enter'); key('ArrowDown'); action('remove').run();
    await replyView('delete');
    const old = confirm.mock.lastCall![0];
    controller.close(); const sent = send.mock.calls.length;
    expect(closeConfirmation).toHaveBeenCalledWith(old); expect(state.mode).toBe('itemProperties');
    old.onConfirm(); old.onCancel(); expect(send).toHaveBeenCalledTimes(sent);
    await open('manage'); key('ArrowDown'); key('Enter'); key('ArrowDown'); action('remove').run();
    await replyView('delete');
    const next = confirm.mock.lastCall![0];
    controller.open({ title: 'Another field', purpose: 'one-shot', onCancel: vi.fn() });
    const opened = send.mock.calls.length; next.onConfirm(); next.onCancel();
    expect(send).toHaveBeenCalledTimes(opened); expect(closeConfirmation).toHaveBeenCalledWith(next);
  });

  it('does not apply an old context action after a prompt or refreshed grant replaces its offer', async () => {
    const { open, key, action, controller, reply, replyView, send, confirm } = setup();
    await open('manage'); key('ArrowDown'); key('Enter'); key('ArrowDown');
    const oldRemove = action('remove'); action('rename').run(); await replyView('name', 'Airport'); oldRemove.run();
    expect(confirm).not.toHaveBeenCalled();
    key('Escape'); key('Escape'); const rename = action('rename');
    controller.reconcileAccess(); reply({ sounds: sounds.map(sound => ({ ...sound, canEdit: false, canRemove: false })) }); await Promise.resolve();
    rename.run(); expect(controller.getTextEntry()).toBeNull();
    const sent = send.mock.calls.length; key('KeyD', 'd'); key('Enter');
    expect(send).toHaveBeenCalledTimes(sent);
  });

  it('keeps the selected resource by ID when a background catalog reorders the list', async () => {
    const { open, key, controller, reply, status } = setup();
    await open('manage'); key('ArrowDown'); key('Enter'); key('ArrowDown');
    controller.reconcileAccess();
    reply({ sounds: [{ id: 'aaa', name: 'A first stream', source: 'link', kind: 'stream' }, ...sounds], canAddLink: true }); await Promise.resolve();
    expect(status.mock.lastCall).toEqual(['Links, Airport']);
    key('Enter'); expect(status.mock.lastCall![0]).toBe('Airport, Preview or stop');
  });

  it('releases the active confirmation exactly once before submitting removal', async () => {
    const { open, key, action, confirm, closeConfirmation, send, replyView } = setup();
    await open('manage'); key('ArrowDown'); key('Enter'); key('ArrowDown'); action('remove').run();
    await replyView('delete');
    const dialog = confirm.mock.lastCall![0]; dialog.onConfirm(); dialog.onConfirm();
    expect(closeConfirmation).toHaveBeenCalledOnce();
    expect(send.mock.calls.filter(([packet]) => packet.interaction?.id === 'confirm-remove')).toHaveLength(1);
  });


  it('accepts a retried rename once and preserves the rejected draft and return focus', async () => {
    const { open, key, action, enterText, reply, replyView, controller, status, cue, grid } = setup();
    await open('manage'); key('ArrowDown'); key('Enter'); key('ArrowDown'); action('rename').run();
    await replyView('name', 'Airport');
    enterText('Unsaved draft'); reply({ ok: false, message: 'You do not have permission to change this sound.' }); await Promise.resolve();
    expect(controller.getTextEntry()?.value).toBe('Unsaved draft'); expect(cue.mock.calls).toEqual([[false]]);
    expect(document.activeElement).toBe(grid);
    enterText('Accepted name'); reply({ message: 'Sound renamed.', soundId: 'station' }); await Promise.resolve();
    reply({ sounds: sounds.map(sound => sound.id === 'station' ? { ...sound, name: 'Accepted name' } : sound), canAddLink: true }); await Promise.resolve();
    expect(controller.getTextEntry()).toBeNull(); expect(cue.mock.calls).toEqual([[false], [true]]);
    expect(status.mock.calls.filter(([message]) => message === 'Sound renamed.')).toHaveLength(1);
  });

  it('ignores superseded catalog replies without changing current selection', async () => {
    const { open, key, controller, send, status } = setup();
    await open('manage'); key('ArrowDown'); key('Enter'); key('ArrowDown');
    controller.reconcileAccess(); const older = send.mock.lastCall![0].requestId;
    controller.reconcileAccess(); const newer = send.mock.lastCall![0].requestId;
    controller.result({ type: 'sound_library_result', requestId: newer, ok: true, message: '', sounds, fields, ...offers({ sounds, canAddLink: true }) }); await Promise.resolve();
    const count = status.mock.calls.length;
    controller.result({ type: 'sound_library_result', requestId: older, ok: true, message: '', sounds: [], fields }); await Promise.resolve();
    expect(status).toHaveBeenCalledTimes(count); key('Enter');
    expect(status.mock.lastCall![0]).toBe('Airport, Preview or stop');
  });

  it('rechecks removal after a grant refresh while confirmation is open', async () => {
    const { open, key, action, controller, reply, replyView, send, confirm, status } = setup();
    await open('manage'); key('ArrowDown'); key('Enter'); key('ArrowDown'); action('remove').run();
    await replyView('delete');
    const dialog = confirm.mock.lastCall![0]; controller.reconcileAccess();
    reply({ sounds: sounds.map(sound => ({ ...sound, canRemove: false, canEdit: false })) }); await Promise.resolve();
    const sent = send.mock.calls.length; dialog.onConfirm(); expect(send).toHaveBeenCalledTimes(sent);
    expect(status.mock.lastCall![0]).toBe('This sound action is no longer available.');
  });

});

import type { GameMode } from '../state/interfaceState';
import { createAudioElement, type MediaAdapter } from '../audio/mediaAdapter';
import type { CommandDescriptor } from './commandTypes';
import type { ConfirmationRequest } from './confirmationController';
import type { SoundKind, SoundLibraryRequest, SoundLibraryResult, SoundPurpose, SoundResource } from '../network/soundLibraryProtocol';
import { createMenuCursor } from './menuCursor';
import { createFieldEditorSession } from './fieldEditorSession';
import { createOwnedInteraction } from './ownedInteraction';
import { createPendingAnnouncement } from './pendingAnnouncement';

export type SoundPickerRequest = {
  title: string;
  purpose: SoundPurpose;
  current?: string;
  allowNone?: boolean;
  onSelect?: (value: string) => void;
  onCancel: () => void;
};

type RequestValues = Omit<SoundLibraryRequest, 'type' | 'requestId'>;
type Row = { id: string; label: string; tooltip: string; resource?: SoundResource; run: () => void };
type Source = 'sound' | 'link';
type TextSubmit = (value: string) => void;
type Preview = { id: string; controller: AbortController; timeout: number; dispose?: () => void };
type Dependencies = {
  state: { mode: GameMode; nicknameInput: string; cursorPos: number };
  send: (message: SoundLibraryRequest) => boolean | void;
  url: (url: string) => string;
  status: (message: string) => void;
  announce: (title: string, entry: string) => void;
  focus: () => void;
  applyTextInputEdit: (code: string, key: string, maxLength: number, ctrlKey: boolean, allowReplace: boolean) => void;
  setReplaceTextOnNextType: (replace: boolean) => void;
  confirm: (request: ConfirmationRequest) => void;
  closeConfirmation: (request: ConfirmationRequest) => boolean;
  blip: () => void;
  cue: (ok: boolean) => void;
  createPreview: (url: string, signal: AbortSignal, gain: number) => Promise<Pick<MediaAdapter, 'element' | 'play' | 'dispose'> | null>;
};

function base64(buffer: ArrayBuffer): string {
  let data = '';
  for (const byte of new Uint8Array(buffer)) data += String.fromCharCode(byte);
  return btoa(data);
}

/** Browse the grid's sounds with the same list, text and action controls as other properties. */
export function createSoundLibraryController(deps: Dependencies) {
  const progress = createPendingAnnouncement(deps.status);
  /** Any result, refusal or prompt from this screen supersedes pending progress speech. */
  const status = (message: string) => { progress.cancel(); deps.status(message); };
  const pending = new Map<string, { resolve: (result?: SoundLibraryResult) => void; openingUpload: boolean }>();
  let sequence = 0;
  let picker: SoundPickerRequest | null = null;
  let returnMode: GameMode = 'normal';
  let catalog: SoundLibraryResult | null = null;
  let source: Source | undefined;
  let rows: Row[] = [];
  const navigation = createMenuCursor();
  const dialogs = createOwnedInteraction();
  let filter = '';
  let selectedId: string | undefined;
  let back: () => void = () => {};
  let view: 'sources' | 'list' | 'actions' | 'busy' | 'text' = 'sources';
  let preview: Preview | null = null;
  let cancelPlaybackTest: (() => void) | undefined;
  let uploading: string | undefined;
  let fileInput: HTMLInputElement | undefined;
  let latestRefresh: Promise<SoundLibraryResult | undefined> | undefined;
  const fields = createFieldEditorSession({ state: deps.state, status,
    cue: deps.cue, setReplace: deps.setReplaceTextOnNextType, text: (code, key, maxLength, ctrl = false, replace = false) => deps.applyTextInputEdit(code, key, maxLength, ctrl, replace),
    enter: () => { view = 'text'; deps.state.mode = 'soundLibrary'; deps.focus(); },
  });

  function request(values: RequestValues): Promise<SoundLibraryResult | undefined> {
    const requestId = `sound-library-${++sequence}`;
    return new Promise(resolve => {
      const fail = (message: string): SoundLibraryResult => ({ type: 'sound_library_result', requestId, ok: false, message });
      const timeout = window.setTimeout(() => {
        pending.delete(requestId);
        resolve(fail('The grid did not answer. Try again.'));
      }, 30000);
      pending.set(requestId, { openingUpload: values.action === 'begin_upload', resolve: response => { window.clearTimeout(timeout); resolve(response); } });
      if (deps.send({ type: 'sound_library', requestId, ...values }) === false) result(fail('The grid is disconnected.'));
    });
  }

  function result(message: SoundLibraryResult): void {
    const response = pending.get(message.requestId);
    pending.delete(message.requestId);
    response?.resolve(message);
  }

  function stopPreview(): void {
    if (!preview) return;
    const { controller, timeout, dispose } = preview;
    preview = null;
    window.clearTimeout(timeout);
    controller.abort();
    dispose?.();
  }

  function testPlayback(url: string): Promise<boolean> {
    cancelPlaybackTest?.();
    return new Promise(resolve => {
      let probe: ReturnType<typeof createAudioElement>;
      try { probe = createAudioElement(deps.url(url), { preload: 'auto', reset: true }); }
      catch { resolve(false); return; }
      const { element } = probe;
      const timeout = window.setTimeout(() => finish(false), 8000);
      function finish(ok: boolean): void {
        if (cancelPlaybackTest !== failed) return;
        cancelPlaybackTest = undefined;
        window.clearTimeout(timeout);
        element.removeEventListener('canplay', succeeded);
        element.removeEventListener('error', failed);
        probe.dispose();
        resolve(ok);
      }
      const succeeded = () => finish(true);
      const failed = () => finish(false);
      cancelPlaybackTest = failed;
      element.addEventListener('canplay', succeeded);
      element.addEventListener('error', failed);
      try { element.load(); } catch { failed(); }
    });
  }

  async function togglePreview(resource: SoundResource): Promise<void> {
    if (preview?.id === resource.id) { stopPreview(); status('Preview stopped.'); return; }
    stopPreview();
    const url = resource.url || resource.entries?.[0]?.url;
    if (!url) { status(resource.warning || 'There is no playable source for this sound.'); return; }
    const active: Preview = { id: resource.id, controller: new AbortController(), timeout: window.setTimeout(failed, 10000) };
    preview = active;
    function failed(): void {
      if (preview !== active) return;
      stopPreview();
      status('The browser could not play this sound. Check the link and try Preview again.');
    }
    const ended = () => {
      if (preview !== active) return;
      stopPreview();
      status('Preview finished.');
    };
    try {
      // Preview at the sound's latest accepted library volume.
      const volume = catalog?.sounds?.find(sound => sound.id === resource.id)?.volume ?? resource.volume ?? 100;
      const adapter = await deps.createPreview(deps.url(url), active.controller.signal, volume / 100);
      if (preview !== active) { adapter?.dispose(); return; }
      if (!adapter) { failed(); return; }
      const { element } = adapter;
      active.dispose = () => {
        element.removeEventListener('error', failed);
        element.removeEventListener('ended', ended);
        adapter.dispose();
      };
      element.addEventListener('error', failed, { once: true });
      element.addEventListener('ended', ended, { once: true });
      await adapter.play();
      if (preview === active) { window.clearTimeout(active.timeout); status('Preview started.'); }
    } catch { failed(); }
  }

  function cancelUpload(uploadId: string): void {
    if (uploading === uploadId) uploading = undefined;
    void request({ action: 'cancel_upload', uploadId });
  }

  function close(active: SoundPickerRequest | null = picker): boolean {
    if (!picker || picker !== active) return false;
    dialogs.reset(); fields.reset(); navigation.reset(); progress.cancel(); latestRefresh = undefined;
    picker = null;
    rows = [];
    if (uploading) cancelUpload(uploading);
    for (const [id, response] of pending) {
      if (response.openingUpload) continue;
      response.resolve();
      pending.delete(id);
    }
    fileInput?.remove();
    fileInput = undefined;
    stopPreview();
    cancelPlaybackTest?.();
    if (deps.state.mode === 'soundLibrary') deps.state.mode = returnMode;
    deps.focus();
    return true;
  }

  function closePicker(): void { const active = picker; if (close(active)) active?.onCancel(); }
  function select(value: string): void { const active = picker; if (close(active)) active?.onSelect?.(value); }

  function show(title: string, next: Row[], onBack: () => void, selected?: string): void {
    dialogs.reset(); fields.reset(); progress.cancel();
    rows = next;
    navigation.open(rows, selected);
    back = onBack;
    deps.state.mode = 'soundLibrary';
    deps.focus();
    deps.announce(title, rows[navigation.index]?.label ?? 'No sounds are available.');
  }

  /** Enter the busy view and say what the grid is doing only if it is still working after half a second. */
  function wait(message: string): void {
    const active = picker;
    view = 'busy';
    progress.start(message, () => picker === active && view === 'busy');
  }

  function sources(): void {
    if (!picker) return;
    view = 'sources';
    const options: Row[] = [
      { id: 'sound', label: 'Sound', tooltip: 'Choose a built-in or uploaded recording.', run: () => { source = 'sound'; filter = ''; renderList(); } },
      { id: 'link', label: 'Link', tooltip: 'Choose a linked recording, live stream or playlist.', run: () => { source = 'link'; filter = ''; renderList(); } },
    ];
    if (picker.allowNone) options.push({ id: 'none', label: 'None', tooltip: 'Clear this sound.', run: () => select('none') });
    show(picker.title, options, closePicker, source);
  }

  async function refresh(focusId?: string, message?: string, showList = false): Promise<void> {
    const active = picker;
    if (!active) return;
    const requested = request({ action: 'list', purpose: active.purpose });
    latestRefresh = requested;
    const response = await requested;
    if (!response || picker !== active || latestRefresh !== requested) return;
    catalog = response;
    if (!response.ok) {
      if (view === 'busy' && !source) sources();
      status(response.message);
      return;
    }
    if (!source && view === 'busy') {
      const current = active.current;
      const assigned = response.sounds?.find(sound =>
        current === `sound:${sound.id}` || current === sound.url || current === sound.sourceUrl ||
        (sound.source === 'builtin' && (sound.id === `builtin-${current}` || sound.id === `builtin-ambiance-${current}`)));
      if (assigned) {
        source = assigned.source === 'link' ? 'link' : 'sound';
        selectedId = assigned.id;
        renderList(selectedId);
      } else sources();
      return;
    }
    selectedId = focusId ?? selectedId;
    if (source && (view === 'list' || showList)) renderList(selectedId);
    if (message) status(message);
  }

  function renderList(selected?: string): void {
    if (!picker || !source) return;
    view = 'list';
    const canAdd = source === 'link' ? catalog?.canAddLink : catalog?.canUpload;
    const options: Row[] = picker.allowNone && picker.purpose !== 'manage' ? [{ id: '@none', label: 'None', tooltip: 'Clear this sound.', run: () => select('none') }] : [];
    if (canAdd) options.push(source === 'link'
      ? { id: '@add', label: 'Add link', tooltip: 'Add a public audio link.', run: () => addLink() }
      : { id: '@add', label: 'Upload file', tooltip: `Upload a recording or playlist. Maximum ${Number(catalog?.maxUploadBytes ?? 25_000_000) / 1_000_000} MB.`, run: () => chooseFile() });
    for (const resource of catalog?.sounds ?? []) {
      if ((source === 'link') !== (resource.source === 'link') || !resource.name.toLowerCase().includes(filter.toLowerCase())) continue;
      options.push({ id: resource.id, label: resource.source === 'builtin' ? `${resource.name}, Built-in` : resource.name,
        tooltip: resource.warning || ({ recording: 'A recording with a fixed duration.', stream: 'A live audio feed.', playlist: 'A list of recordings or stations.' })[resource.kind], resource,
        run: () => picker?.purpose === 'manage' ? showActions(resource) : select(`sound:${resource.id}`) });
    }
    if (options.length === 0) options.push({ id: '@empty', label: 'No sounds are available.', tooltip: 'Return to choose Sound or Link, or change the filter.', run: () => {} });
    show(source === 'link' ? 'Links' : 'Sounds', options, sources, selected);
  }

  function prompt(id: string, initial: string, submit: TextSubmit, onBack: () => void): void {
    const active = picker;
    const field = id === 'filter' ? { id, label: 'Filter sounds', tooltip: 'Filter this list by name.', valueType: 'text', maxLength: 120 }
      : catalog?.fields?.find(candidate => candidate.id === id);
    if (!field) { status('The grid has not provided this sound field. Reopen the sound library.'); return; }
    fields.open({ id, label: field.label, value: initial, inputMode: id === 'url' ? 'url' : 'text', metadata: () => id === 'filter' ? field : catalog?.fields?.find(candidate => candidate.id === id),
      active: () => picker === active,
      submit: () => true,
      submitted: () => submit(deps.state.nicknameInput.trim()),
      cancel: () => { fields.reset(); onBack(); return false; },
    });
  }

  function denied(message: string): void {
    view = fields.getTextEntry() ? 'text' : 'actions';
    if (!fields.reject(message)) status(message);
  }

  async function apply(values: RequestValues, resource?: SoundResource): Promise<void> {
    const active = picker;
    wait(values.action === 'rename' || values.action === 'set_volume' ? 'Saving.' : 'Checking source.');
    deps.state.mode = 'soundLibrary';
    const response = await request(values);
    if (!response || picker !== active) return;
    if (!response.ok) { denied(response.message); return; }
    fields.reset(); deps.cue(true);
    if (values.action === 'add_link' && picker?.purpose !== 'manage' && response.soundId) {
      select(`sound:${response.soundId}`);
      return;
    }
    await refresh(response.soundId ?? resource?.id, response.message, true);
  }

  function addLink(): void {
    let name = '';
    let link = '';
    const urlPrompt = () => prompt('url', link, url => {
      link = url.trim();
      const allowed: SoundKind[] = picker?.purpose === 'one-shot' ? ['recording'] : picker?.purpose === 'ambiance' ? ['recording', 'stream'] : ['recording', 'stream', 'playlist'];
      view = 'actions';
      show('Sound type', allowed.map(kind => ({ id: kind, label: ({ recording: 'Recording', stream: 'Live stream', playlist: 'Playlist' })[kind],
        tooltip: ({ recording: 'An audio file that ends.', stream: 'A continuous live audio feed.', playlist: 'An M3U or PLS list of public audio URLs.' })[kind],
        run: () => void apply({ action: 'add_link', name, url: link, kind }) })), urlPrompt);
    }, () => namePrompt());
    const namePrompt = () => prompt('name', name, value => {
      name = value.trim(); urlPrompt();
    }, () => renderList());
    namePrompt();
  }

  function chooseFile(resource?: SoundResource): void {
    const active = picker;
    fileInput?.remove();
    const input = document.createElement('input');
    input.type = 'file'; input.hidden = true;
    input.accept = ['one-shot', 'ambiance'].includes(picker?.purpose ?? '') ? 'audio/*' : 'audio/*,.m3u,.m3u8,.pls';
    fileInput = input;
    input.addEventListener('cancel', () => { input.remove(); if (fileInput !== input) return; fileInput = undefined; if (picker === active) { if (resource) showActions(resource); else renderList(); } });
    input.addEventListener('change', () => {
      const file = input.files?.[0]; input.remove(); if (fileInput !== input) return; fileInput = undefined;
      if (!file || picker !== active) return;
      if (file.size > (catalog?.maxUploadBytes ?? 25_000_000)) { status('This file exceeds the grid upload limit.'); return; }
      if (resource) { void upload(file, undefined, resource); return; }
      prompt('name', file.name.replace(/\.[^.]+$/, ''), name => { void upload(file, name.trim()); }, () => renderList());
    });
    document.body.append(input);
    input.click();
  }

  async function upload(file: File, name: string | undefined, resource?: SoundResource): Promise<void> {
    const active = picker;
    wait('Uploading.');
    const start = await request({ action: 'begin_upload', filename: file.name, name, soundId: resource?.id });
    if (!start?.ok || !start.uploadId || !start.chunkBytes) { if (picker === active && start) denied(start.message); return; }
    const uploadId = start.uploadId;
    if (picker !== active) { cancelUpload(uploadId); return; }
    uploading = uploadId;
    try {
      for (let offset = 0; offset < file.size; offset += start.chunkBytes) {
        const bytes = await file.slice(offset, offset + start.chunkBytes).arrayBuffer();
        if (picker !== active) return;
        const response = await request({ action: 'upload_chunk', uploadId, data: base64(bytes) });
        if (!response || picker !== active) return;
        if (!response.ok) { denied(response.message); return; }
        progress.progress(`Uploaded ${Math.min(100, Math.round((offset + bytes.byteLength) / file.size * 100))} percent.`);
      }
      const completed = await request({ action: 'finish_upload', uploadId });
      if (completed?.ok) uploading = undefined;
      if (!completed || picker !== active) return;
      if (completed.ok) {
        fields.reset(); deps.cue(true);
        if (!resource && picker?.purpose !== 'manage' && completed.soundId) select(`sound:${completed.soundId}`);
        else await refresh(completed.soundId ?? resource?.id, completed.message, true);
      }
      else denied(completed.message);
    } catch { if (picker === active) denied('The browser could not read the upload. Choose the file again.'); }
    finally { if (uploading === uploadId) cancelUpload(uploadId); }
  }

  function resourceActions(resource: SoundResource): Row[] {
    const actions: Row[] = [{ id: 'preview', label: 'Preview or stop', tooltip: 'Start or stop a private preview.', run: () => void togglePreview(resource) }];
    if (picker?.purpose !== 'manage') actions.push({ id: 'choose', label: 'Choose sound', tooltip: 'Use this sound for the current field.', run: () => select(`sound:${resource.id}`) });
    if (resource.canEdit) {
      actions.push({ id: 'test', label: 'Test source', tooltip: 'Check whether the source and browser can load the audio.', run: () => void testSource(resource) });
      actions.push({ id: 'rename', label: 'Rename', tooltip: 'Change the library name while keeping assignments.', run: () => prompt('name', resource.name, name => void apply({ action: 'rename', soundId: resource.id, name: name.trim() }, resource), () => showActions(resource)) });
      if (resource.source === 'link') actions.push({ id: 'change_url', label: 'Change URL', tooltip: `Change the link used by ${resource.useCount ?? 0} sound fields, keeping its name and type.`,
        run: () => prompt('url', resource.sourceUrl ?? resource.url ?? '', url => void apply({ action: 'replace_link', soundId: resource.id, url }, resource), () => showActions(resource)) });
      else actions.push({ id: 'replace_file', label: 'Replace file', tooltip: `Upload a new file for ${resource.useCount ?? 0} sound fields, keeping its name.`, run: () => chooseFile(resource) });
      actions.push({ id: 'volume', label: `Volume, ${resource.volume ?? 100} percent`, tooltip: 'Set how loud this sound plays everywhere it is used.',
        run: () => prompt('volume', String(resource.volume ?? 100), volume => void apply({ action: 'set_volume', soundId: resource.id, volume: Number(volume) }, resource), () => showActions(resource)) });
      if (resource.useCount) actions.push({ id: 'replace_all', label: 'Replace all uses', tooltip: `Assign a different library sound to ${resource.useCount} sound fields.`, run: () => void showReplacements(resource) });
    }
    if (resource.canRemove) actions.push({ id: 'remove', label: 'Delete sound', tooltip: 'Delete this unused library sound.', run: () => confirmRemoval(resource) });
    const active = picker;
    return actions.map(action => ({ ...action, run: () => {
      if (picker !== active) return;
      const current = catalog?.sounds?.find(candidate => candidate.id === resource.id);
      const permitted = current && (action.id === 'preview' || action.id === 'choose'
        || (action.id === 'remove' ? current.canRemove : current.canEdit));
      if (!permitted) { status('This sound action is no longer available.'); return; }
      action.run();
    } }));
  }

  function confirmRemoval(resource: SoundResource): void {
    const active = picker;
    view = 'actions';
    dialogs.delegate<boolean>({ active: () => picker === active,
      open: (select, cancel) => {
        const dialog = { prompt: `Delete ${resource.name}?`, onConfirm: () => select(true), onCancel: cancel };
        deps.confirm(dialog);
        return () => { if (deps.closeConfirmation(dialog) && picker === active) deps.state.mode = 'soundLibrary'; };
      },
      select: () => {
        const current = catalog?.sounds?.find(candidate => candidate.id === resource.id);
        if (!current?.canRemove) { showActions(resource); status('This sound action is no longer available.'); return; }
        void apply({ action: 'remove', soundId: resource.id });
      },
      cancel: () => showActions(resource),
    });
  }

  function showActions(resource: SoundResource): void {
    const current = catalog?.sounds?.find(candidate => candidate.id === resource.id);
    if (!current) { renderList(); status('This sound is no longer available.'); return; }
    view = 'actions'; show(current.name, resourceActions(current), () => renderList(current.id));
  }

  async function testSource(resource: SoundResource): Promise<void> {
    const active = picker;
    wait('Testing source.');
    const response = await request({ action: 'test', soundId: resource.id });
    if (!response || picker !== active) return;
    const url = resource.url || resource.entries?.[0]?.url;
    const playable = !response.ok || !url || await testPlayback(url);
    if (picker !== active) return;
    view = 'actions';
    status(playable ? response.message : 'The grid reached this source, but the browser could not play it.');
  }

  async function showReplacements(resource: SoundResource): Promise<void> {
    const active = picker;
    wait('Finding replacement sounds.');
    const choices = await request({ action: 'list', purpose: 'manage', soundId: resource.id });
    if (!choices || picker !== active) return;
    if (!choices.ok) { showActions(resource); status(choices.message); return; }
    view = 'actions';
    const alternatives = (choices.sounds ?? []).filter(sound => sound.id !== resource.id);
    show('Replace all uses', alternatives.map(sound => ({ id: sound.id, label: sound.name, tooltip: `Replace uses of ${resource.name}.`,
      run: () => void apply({ action: 'replace_all', soundId: resource.id, replacementId: sound.id }, resource) })), () => showActions(resource));
  }

  function key(code: string, keyValue: string, shiftKey = false, ctrlKey = false, repeat = false): void {
    if (!picker) return;
    if (repeat && (code === 'Enter' || code === 'Escape')) return;
    if (code === 'Escape') {
      if (view === 'busy') { closePicker(); return; }
      if (view === 'text') fields.handle(code, keyValue, ctrlKey);
      else back();
      return;
    }
    if (view === 'busy') return;
    if (view === 'text') {
      fields.handle(code, keyValue, ctrlKey);
      return;
    }
    navigation.reconcile(rows);
    if (shiftKey && code === 'Enter' && rows[navigation.index]?.resource) { if (!repeat) void togglePreview(rows[navigation.index].resource!); return; }
    const control = navigation.handle(code, keyValue, rows, { label: entry => entry.label, searchLabel: entry => entry.resource?.name ?? entry.label,
      tooltip: entry => entry.tooltip, updateStatus: status, blip: deps.blip });
    if (control.type === 'move') selectedId = navigation.selectedId;
    else if (control.type === 'select' && !repeat) rows[navigation.index]?.run();
  }

  function getContextCommands(): Array<CommandDescriptor & { run(): void }> {
    if (!picker || view === 'text' || view === 'busy') return [];
    const active = picker;
    const currentRows = rows;
    navigation.reconcile(rows);
    const resource = rows[navigation.index]?.resource;
    const commands = resource ? resourceActions(resource) : [];
    if (view === 'list') commands.push({ id: 'filter', label: 'Filter sounds', tooltip: 'Filter this list by name.', run: () => prompt('filter', filter, value => { filter = value.trim(); renderList(); }, () => renderList(selectedId)) });
    return commands.map(command => ({ id: command.id, label: command.label, tooltip: command.tooltip, shortcut: command.id === 'preview' ? 'Shift+Enter' : '', section: 'Sounds', run: () => { if (picker === active && rows === currentRows && view !== 'text' && view !== 'busy') command.run(); } }));
  }

  function open(active: SoundPickerRequest): void {
    close();
    returnMode = deps.state.mode;
    picker = active; catalog = null; source = undefined; filter = ''; selectedId = undefined;
    if (active.current && active.current !== 'none') {
      wait('Loading sounds.');
      deps.state.mode = 'soundLibrary';
      deps.focus();
    } else sources();
    void refresh();
  }

  return { open, close, result, key, getContextCommands,
    isActive: (request: SoundPickerRequest) => picker === request,
    getTextEntry: () => view === 'text' ? fields.getTextEntry() : null,
    reconcileAccess: () => { if (picker) void refresh(selectedId); },
  };
}

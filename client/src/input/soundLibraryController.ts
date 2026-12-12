import type { GameMode } from '../state/interfaceState';
import { createAudioElement, type MediaAdapter } from '../audio/mediaAdapter';
import type { CommandDescriptor } from './commandTypes';
import type { ConfirmationRequest } from './confirmationController';
import type { SoundLibraryRequest, SoundLibraryResult, SoundPurpose, SoundResource } from '../network/soundLibraryProtocol';
import { createMenuCursor } from './menuCursor';
import { createFieldEditorSession } from './fieldEditorSession';
import { createOwnedInteraction } from './ownedInteraction';
import { createPendingAnnouncement } from './pendingAnnouncement';
import type { ContextActionDescriptor } from '../network/domains/common';
import { dispatchContextAction, type InteractionExecutor } from './contextActionDispatcher';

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
type Source = 'sound' | 'link' | 'playlist';

function sourceOf(resource: SoundResource): Source {
  return resource.kind === 'playlist' ? 'playlist' : resource.source === 'link' ? 'link' : 'sound';
}
type TextSubmit = (value: string) => void;
type Action = InteractionExecutor['action'];
type SoundView = NonNullable<SoundLibraryResult['view']>;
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
      const adapter = await deps.createPreview(deps.url(url), active.controller.signal, volume / 100 * (resource.entries?.[0]?.gain ?? 1));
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

  function sources(refreshOnly = false): void {
    if (!picker) return;
    view = 'sources';
    const options: Row[] = [
      { id: 'sound', label: 'Sound', tooltip: 'Choose a built-in or uploaded recording.', run: () => { source = 'sound'; filter = ''; renderList(); } },
      { id: 'link', label: 'Link', tooltip: 'Choose a linked recording or live stream.', run: () => { source = 'link'; filter = ''; renderList(); } },
    ];
    if (catalog?.actions?.some(row => row.source === 'playlist') || catalog?.sounds?.some(sound => sound.kind === 'playlist')) {
      options.push({ id: 'playlist', label: 'Playlists', tooltip: 'Browse lists of recordings and stations.', run: () => { source = 'playlist'; filter = ''; renderList(); } });
    }
    if (picker.allowNone) options.push({ id: 'none', label: 'None', tooltip: 'Clear this sound.', run: () => select('none') });
    if (refreshOnly) {
      rows = options;
      navigation.reconcile(rows);
    } else show(picker.title, options, closePicker, source);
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
    if (view === 'sources') sources(true);
    if (!source && view === 'busy') {
      const current = active.current;
      const assigned = response.sounds?.find(sound =>
        current === `sound:${sound.id}` || current === sound.url || current === sound.sourceUrl ||
        (sound.source === 'builtin' && (sound.id === `builtin-${current}` || sound.id === `builtin-ambiance-${current}`)));
      if (assigned) {
        source = sourceOf(assigned);
        selectedId = assigned.id;
        renderList(selectedId);
      } else sources();
      return;
    }
    const saved = focusId && response.sounds?.find(row => row.id === focusId);
    if (saved && showList) source = sourceOf(saved);
    selectedId = focusId ?? selectedId;
    if (source && (view === 'list' || showList)) renderList(selectedId);
    if (message) status(message);
  }

  function renderList(selected?: string): void {
    if (!picker || !source) return;
    view = 'list';
    const options: Row[] = picker.allowNone && picker.purpose !== 'manage' ? [{ id: '@none', label: 'None', tooltip: 'Clear this sound.', run: () => select('none') }] : [];
    for (const offer of catalog?.actions ?? []) {
      if (!offer.source || offer.source === source) options.push(offeredAction(offer));
    }
    for (const resource of catalog?.sounds ?? []) {
      if (source !== sourceOf(resource) || !resource.name.toLowerCase().includes(filter.toLowerCase())) continue;
      const label = resource.source === 'builtin' ? `${resource.name}, Built-in` : resource.name;
      const count = resource.kind === 'playlist' && picker.purpose === 'one-shot' ? `, ${resource.eligibleCount ?? 0} usable recording${resource.eligibleCount === 1 ? '' : 's'}` : '';
      options.push({ id: resource.id, label: `${label}${count}`,
        tooltip: resource.warning || ({ recording: 'A recording with a fixed duration.', stream: 'A live audio feed.', playlist: 'A playlist. Live streams and unavailable members are skipped for one-shot playback.' })[resource.kind], resource,
        run: () => picker?.purpose === 'manage' ? showActions(resource) : select(`sound:${resource.id}`) });
    }
    if (options.length === 0) options.push({ id: '@empty', label: 'No sounds are available.', tooltip: 'Return to choose Sound or Link, or change the filter.', run: () => {} });
    show(({ link: 'Links', sound: 'Sounds', playlist: 'Playlists' })[source], options, sources, selected);
  }

  function prompt(id: string, initial: string, submit: TextSubmit, onBack: () => void, offered?: SoundView): void {
    const active = picker;
    const field = id === 'filter' ? { id, label: 'Filter sounds', tooltip: 'Filter this list by name.', valueType: 'text', maxLength: 120 }
      : catalog?.fields?.find(candidate => candidate.id === id) ??
        (offered && { id, label: offered.label, tooltip: '', valueType: 'text', maxLength: offered.maxLength });
    if (!field) { status('The grid has not provided this sound field. Reopen the sound library.'); return; }
    fields.open({ id, label: offered?.label ?? field.label, value: initial, inputMode: id === 'url' ? 'url' : 'text',
      metadata: () => id === 'filter' ? field : catalog?.fields?.find(candidate => candidate.id === id) ?? field,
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

  async function applyIntent(action: Action, resource?: SoundResource, values?: Pick<RequestValues, 'name' | 'url' | 'kind' | 'value'>,
    pendingMessage = 'Working...', publishing = false, offerAvailable?: () => boolean): Promise<void> {
    const active = picker;
    if (!active) return;
    const returnToOffers = () => { if (resource) showActions(resource); else renderList(); };
    wait(pendingMessage);
    deps.state.mode = 'soundLibrary';
    const response = await request({ action: 'context', purpose: active.purpose, interaction: action, ...values });
    if (!response || picker !== active) return;
    if (!response.ok) {
      if (!publishing && !fields.getTextEntry()) returnToOffers();
      denied(response.message);
      return;
    }
    if (response.next) {
      if (response.next.adapter === 'sound-library-link-form' && response.view?.kind === 'list') { addLink(response.view); return; }
      else if (response.next.adapter === 'sound-library-test-source' && resource) await testSource(resource, response.message);
      else { returnToOffers(); status('This sound action needs a newer web app.'); }
      return;
    }
    if (response.view) { presentActionView(response.view, resource, returnToOffers, offerAvailable); return; }
    fields.reset(); deps.cue(true);
    if (publishing && active.purpose !== 'manage' && response.soundId) {
      select(`sound:${response.soundId}`);
      return;
    }
    await refresh(response.soundId ?? resource?.id, response.message, true);
  }

  function presentActionView(offered: SoundView, resource: SoundResource | undefined, onBack: () => void,
    offerAvailable?: () => boolean): void {
    if (offered.kind === 'list') {
      view = 'actions';
      const returnAction = offered.back;
      show(offered.title, offered.rows.map(({ id, label, tooltip, action, sound }) => ({
        id, label, tooltip, run: () => void applyIntent(action, resource),
        resource: sound ? catalog?.sounds?.find(entry => sound.value === `sound:${entry.id}`) : undefined,
      })), returnAction ? () => void applyIntent(returnAction, resource) : onBack, offered.focus || undefined);
      return;
    }
    const action = offered.submit;
    if (!action) { onBack(); status('This sound action is no longer available.'); return; }
    if (offered.kind === 'text') {
      prompt(offered.id, offered.value, value => void applyIntent(action, resource, { value }, 'Saving.'), onBack, offered);
      return;
    }
    const active = picker;
    view = 'actions';
    progress.cancel();
    dialogs.delegate<void>({ active: () => picker === active,
      open: (onConfirm, onCancel) => {
        const request = { prompt: offered.message || offered.title, onConfirm, onCancel };
        deps.confirm(request);
        return () => { if (deps.closeConfirmation(request) && picker === active) deps.state.mode = 'soundLibrary'; };
      },
      select: () => {
        if (offerAvailable && !offerAvailable()) { onBack(); status('This sound action is no longer available.'); return; }
        void applyIntent(action, resource);
      },
      cancel: onBack,
    });
  }

  function addLink(offered: SoundView): void {
    let name = '';
    let link = '';
    const urlPrompt = () => prompt('url', link, url => {
      link = url.trim();
      view = 'actions';
      show(offered.title, offered.rows.map(row => ({ id: row.id, label: row.label, tooltip: row.tooltip,
        run: () => void applyIntent(row.action, undefined, { name, url: link }, 'Checking source.', true) })), urlPrompt);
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
    actions.push(...(catalog?.resourceActions?.[resource.id] ?? []).map(offer => offeredAction(offer, resource)));
    const active = picker;
    return actions.map(action => ({ ...action, run: () => {
      if (picker !== active) return;
      const current = catalog?.sounds?.find(candidate => candidate.id === resource.id);
      if (!current) { status('This sound action is no longer available.'); return; }
      action.run();
    } }));
  }

  function offeredAction(offer: ContextActionDescriptor, resource?: SoundResource): Row {
    const { id, label, tooltip, executor } = offer;
    const available = () => (resource ? catalog?.resourceActions?.[resource.id] : catalog?.actions)?.some(row => row.id === id) ?? false;
    return { id, label, tooltip, run: () => {
      if (!available()) { status('This sound action is no longer available.'); return; }
      dispatchContextAction(executor, {
        client: adapter => {
          if (adapter !== 'sound-library-upload') return false;
          chooseFile(resource);
        },
        interaction: offered => void applyIntent(offered.action, resource, undefined, offered.pendingMessage ?? undefined, false, available),
        unsupported: () => status('This sound action needs a newer web app.'),
      });
    } };
  }

  function showActions(resource: SoundResource): void {
    const current = catalog?.sounds?.find(candidate => candidate.id === resource.id);
    if (!current) { renderList(); status('This sound is no longer available.'); return; }
    view = 'actions'; show(current.name, resourceActions(current), () => renderList(current.id));
  }

  async function testSource(resource: SoundResource, message: string): Promise<void> {
    const active = picker;
    wait('Testing source.');
    const url = resource.url || resource.entries?.[0]?.url;
    const playable = !url || await testPlayback(url);
    if (picker !== active) return;
    view = 'actions';
    status(playable ? message : 'The grid reached this source, but the browser could not play it.');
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
    const commands = resource && view === 'list' ? resourceActions(resource) : [];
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

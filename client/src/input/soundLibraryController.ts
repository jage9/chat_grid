import type {
  SoundKind, SoundLibraryRequest, SoundLibraryResult, SoundPurpose, SoundResource,
} from '../network/soundLibraryProtocol';
import { handleMenuRowKey, restoreMenuRowIndex } from './listController';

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
type FormAction = 'add_link' | 'upload' | 'rename' | 'replace_link';

type Dependencies = {
  send: (message: SoundLibraryRequest) => boolean | void;
  url: (url: string) => string;
  blip: () => void;
  previewVolume: () => number;
};

function button(text: string, action: () => void): HTMLButtonElement {
  const element = document.createElement('button');
  element.type = 'button';
  element.textContent = text;
  element.addEventListener('click', action);
  return element;
}

function field(label: string, control: HTMLInputElement | HTMLSelectElement): HTMLLabelElement {
  const element = document.createElement('label');
  element.append(label, control);
  return element;
}

function base64(buffer: ArrayBuffer): string {
  const bytes = new Uint8Array(buffer);
  let data = '';
  for (const byte of bytes) data += String.fromCharCode(byte);
  return btoa(data);
}

/** Open the shared sound editor, using grid projections for choices and permission. */
export function createSoundLibraryController(deps: Dependencies) {
  const pending = new Map<string, { resolve: (result?: SoundLibraryResult) => void; openingUpload: boolean }>();
  let sequence = 0;
  let picker: SoundPickerRequest | null = null;
  let returnFocus: HTMLElement | null = null;
  let catalog: SoundLibraryResult | null = null;
  let rows: Row[] = [];
  let index = 0;
  let list: HTMLSelectElement | null = null;
  let searchText = '';
  let selectedId: string | undefined;
  let preview: { id: string; audio: HTMLAudioElement; timeout: number } | null = null;
  let cancelPlaybackTest: (() => void) | undefined;
  let uploading: string | undefined;

  const dialog = document.createElement('dialog');
  dialog.className = 'sound-library';
  dialog.setAttribute('aria-labelledby', 'sound-library-title');
  const heading = document.createElement('h2');
  heading.id = 'sound-library-title';
  const content = document.createElement('div');
  const feedback = document.createElement('p');
  feedback.role = 'status';
  feedback.setAttribute('aria-atomic', 'true');
  dialog.append(heading, content, feedback);
  dialog.addEventListener('cancel', (event) => {
    event.preventDefault();
    if (list || !catalog) closePicker();
    else renderList();
  });
  document.body.append(dialog);

  function request(values: RequestValues): Promise<SoundLibraryResult | undefined> {
    const requestId = `sound-library-${++sequence}`;
    return new Promise(resolve => {
      const fail = (message: string): SoundLibraryResult => ({ type: 'sound_library_result', requestId, ok: false, message });
      const timeout = window.setTimeout(() => {
        pending.delete(requestId);
        resolve(fail('The grid did not answer. Try again.'));
      }, 30000);
      pending.set(requestId, {
        openingUpload: values.action === 'begin_upload',
        resolve: response => {
          window.clearTimeout(timeout);
          resolve(response);
        },
      });
      if (deps.send({ type: 'sound_library', requestId, ...values }) === false) {
        result(fail('The grid is disconnected.'));
      }
    });
  }

  function result(message: SoundLibraryResult): void {
    const response = pending.get(message.requestId);
    pending.delete(message.requestId);
    response?.resolve(message);
  }

  function speak(message: string): void { feedback.textContent = message; }

  function stopPreview(): void {
    if (!preview) return;
    const { audio, timeout } = preview;
    preview = null;
    window.clearTimeout(timeout);
    audio.pause();
    audio.removeAttribute('src');
    audio.load();
  }

  function testPlayback(url: string): Promise<boolean> {
    cancelPlaybackTest?.();
    return new Promise(resolve => {
      const audio = new Audio();
      audio.crossOrigin = 'anonymous';
      audio.preload = 'auto';
      const timeout = window.setTimeout(() => finish(false), 8000);
      function finish(ok: boolean): void {
        if (!cancelPlaybackTest) return;
        cancelPlaybackTest = undefined;
        window.clearTimeout(timeout);
        audio.removeEventListener('canplay', succeeded);
        audio.removeEventListener('error', failed);
        audio.removeAttribute('src');
        audio.load();
        resolve(ok);
      }
      const succeeded = (): void => finish(true);
      const failed = (): void => finish(false);
      cancelPlaybackTest = failed;
      audio.addEventListener('canplay', succeeded);
      audio.addEventListener('error', failed);
      audio.src = deps.url(url);
      audio.load();
    });
  }

  async function togglePreview(resource: SoundResource): Promise<void> {
    if (preview?.id === resource.id) {
      stopPreview();
      speak('Preview stopped.');
      return;
    }
    stopPreview();
    const url = resource.url || resource.entries?.[0]?.url;
    if (!url) { speak(resource.warning || 'There is no playable source for this sound.'); return; }
    const audio = new Audio();
    audio.crossOrigin = 'anonymous';
    audio.preload = 'metadata';
    audio.volume = deps.previewVolume();
    function failed(): void {
      if (preview?.audio !== audio) return;
      stopPreview();
      speak('The browser could not play this sound. Check the link and try Preview again.');
    }
    audio.addEventListener('error', failed, { once: true });
    audio.addEventListener('ended', () => {
      if (preview?.audio !== audio) return;
      stopPreview();
      speak('Preview finished.');
    }, { once: true });
    preview = { id: resource.id, audio, timeout: window.setTimeout(failed, 10000) };
    audio.src = deps.url(url);
    speak(`Opening ${resource.name}.`);
    try {
      await audio.play();
      if (preview?.audio !== audio) return;
      window.clearTimeout(preview.timeout);
      speak(`Previewing ${resource.name}. Use Shift+Enter again to stop.`);
    } catch { failed(); }
  }

  function close(active: SoundPickerRequest | null = picker): boolean {
    if (!picker || picker !== active) return false;
    picker = null;
    list = null;
    if (uploading) cancelUpload(uploading);
    for (const [id, response] of pending) {
      if (response.openingUpload) continue;
      response.resolve();
      pending.delete(id);
    }
    stopPreview();
    cancelPlaybackTest?.();
    dialog.close();
    content.replaceChildren();
    returnFocus?.focus({ preventScroll: true });
    returnFocus = null;
    return true;
  }

  function cancelUpload(uploadId: string): void {
    if (uploading === uploadId) uploading = undefined;
    deps.send({ type: 'sound_library', requestId: `sound-library-${++sequence}`, action: 'cancel_upload', uploadId });
  }

  function closePicker(): void {
    const current = picker;
    if (close(current)) current?.onCancel();
  }

  function select(value: string): void {
    const current = picker;
    if (close(current)) current?.onSelect?.(value);
  }

  function show(title: string, elements: HTMLElement[]): void {
    list = null;
    cancelPlaybackTest?.();
    heading.textContent = title;
    content.replaceChildren(...elements);
    speak('');
  }

  async function refresh(focusId?: string, successMessage?: string): Promise<void> {
    const current = picker;
    if (!current) return;
    const response = await request({ action: 'list', purpose: current.purpose });
    if (!response || picker !== current) return;
    catalog = response;
    selectedId = focusId ?? selectedId;
    if (selectedId && !(catalog.sounds ?? []).some(resource => resource.id === selectedId)) {
      selectedId = catalog.sounds?.find(resource => resource.url === current.current
        || resource.id === `builtin-ambiance-${current.current}`)?.id ?? selectedId;
    }
    renderList();
    if (!response.ok) speak(response.message);
    else if (successMessage) speak(successMessage);
  }

  function buildRows(): Row[] {
    if (!picker || !catalog?.ok) return [];
    const needle = searchText.trim().toLowerCase();
    const result: Row[] = (catalog.sounds ?? [])
      .filter(sound => !needle || sound.name.toLowerCase().includes(needle))
      .map(resource => {
        const display = resource.source === 'builtin' ? `Built-in / ${resource.name}` : resource.name;
        return {
          id: resource.id,
          label: `${display}, ${resource.kind}`,
          tooltip: resource.warning || 'Shift+Enter previews or stops. Use the context menu for source actions.',
          resource,
          run: () => picker?.purpose === 'manage' ? showActions(resource) : select(`sound:${resource.id}`),
        };
      });
    if (picker.allowNone && !needle) {
      result.unshift({ id: '@none', label: 'None', tooltip: 'Clear the sound for this field.', run: () => select('none') });
    }
    return result;
  }

  function rowChanged(): void {
    if (!list) return;
    index = Math.max(0, list.selectedIndex);
    selectedId = rows[index]?.id;
  }

  function renderOptions(): void {
    if (!list) return;
    rows = buildRows();
    index = restoreMenuRowIndex(rows, selectedId, index);
    const options: HTMLElement[] = [];
    let builtIn: HTMLOptGroupElement | undefined;
    for (const row of rows) {
      if (row.resource?.source === 'builtin') {
        if (!builtIn) {
          builtIn = document.createElement('optgroup');
          builtIn.label = 'Built-in';
          options.push(builtIn);
        }
        builtIn.append(new Option(`${row.resource.name}, ${row.resource.kind}`, row.id));
      } else {
        builtIn = undefined;
        options.push(new Option(row.label, row.id));
      }
    }
    list.replaceChildren(...options);
    list.selectedIndex = rows.length ? index : -1;
    list.disabled = rows.length === 0;
  }

  function renderList(): void {
    if (!picker) return;
    const search = document.createElement('input');
    search.type = 'search';
    search.value = searchText;
    const options = document.createElement('select');
    options.size = 9;
    options.setAttribute('aria-label', 'Available sounds');
    options.addEventListener('change', rowChanged);
    options.addEventListener('keydown', (event) => {
      if (event.ctrlKey || event.altKey || event.metaKey) return;
      const row = rows[index];
      if (event.code === 'Enter' && event.shiftKey && row?.resource) {
        event.preventDefault();
        if (!event.repeat) void togglePreview(row.resource);
        return;
      }
      if (event.code === 'ContextMenu' || (event.code === 'F10' && event.shiftKey)) {
        event.preventDefault();
        if (!event.repeat && row?.resource) showActions(row.resource);
        return;
      }
      if (event.code === 'Escape') return;
      const navigation = handleMenuRowKey(event.code, event.key, rows, index, {
        label: entry => entry.label,
        searchLabel: entry => entry.resource?.name ?? entry.label,
        tooltip: entry => entry.tooltip,
        updateStatus: speak,
        blip: deps.blip,
      });
      if (navigation.type !== 'none' || event.code === 'Space') event.preventDefault();
      if (navigation.type === 'move') {
        options.selectedIndex = navigation.index;
        rowChanged();
      } else if (navigation.type === 'select' && !event.repeat) row?.run();
    });
    options.addEventListener('dblclick', () => rows[index]?.run());
    options.addEventListener('contextmenu', (event) => {
      event.preventDefault();
      if (event.target instanceof HTMLOptionElement) {
        options.value = event.target.value;
        rowChanged();
      }
      const resource = rows[index]?.resource;
      if (resource) showActions(resource);
    });
    search.addEventListener('input', () => {
      searchText = search.value;
      renderOptions();
      speak(`${rows.length} ${rows.length === 1 ? 'match' : 'matches'}.`);
    });
    const actions = document.createElement('div');
    const choose = button(picker.purpose === 'manage' ? 'Sound actions' : 'Choose sound', () => rows[index]?.run());
    const context = button('Source actions', () => {
      const resource = rows[index]?.resource;
      if (resource) showActions(resource);
      else speak('Select a sound to open its actions.');
    });
    if (picker.purpose !== 'manage') actions.append(choose, context);
    else actions.append(choose);
    if (catalog?.canAddLink) actions.append(button('Add link', () => showForm('add_link')));
    if (catalog?.canUpload) actions.append(button('Upload file', () => showForm('upload')));
    actions.append(button('Close', closePicker));
    show(picker.title, [field('Search sounds', search), options, actions]);
    list = options;
    renderOptions();
    (options.disabled ? search : options).focus();
    if (!rows.length && catalog?.ok) speak('No sounds are available.');
  }

  function showActions(resource: SoundResource): void {
    const actions: HTMLElement[] = [button('Preview or stop', () => void togglePreview(resource))];
    if (resource.canEdit) {
      const test = button('Test source', async () => {
        test.disabled = true;
        speak('Testing source.');
        const response = await request({ action: 'test', soundId: resource.id });
        if (!response || !test.isConnected) return;
        const url = resource.url || resource.entries?.[0]?.url;
        const playable = !response.ok || !url || await testPlayback(url);
        if (!test.isConnected) return;
        test.disabled = false;
        speak(playable ? response.message : 'The grid reached this source, but the browser could not play it.');
      });
      actions.push(test);
      actions.push(button('Rename', () => showForm('rename', resource)));
      const replacement = resource.source === 'link' ? 'replace_link' : 'upload';
      actions.push(button('Replace audio', () => showForm(replacement, resource)));
      if (resource.useCount) actions.push(button('Replace all uses', () => void showReplacements(resource)));
    }
    if (resource.canRemove) {
      actions.push(button('Delete sound', () => {
        const remove = button('Confirm deletion', async () => {
          remove.disabled = true;
          const response = await request({ action: 'remove', soundId: resource.id });
          if (response?.ok) void refresh(undefined, response.message);
          else if (response) { remove.disabled = false; speak(response.message); }
        });
        show(`Delete ${resource.name}?`, [remove, button('Back', () => showActions(resource))]);
        remove.focus();
      }));
    }
    if (picker?.purpose !== 'manage') actions.push(button('Choose sound', () => select(`sound:${resource.id}`)));
    actions.push(button('Back', renderList));
    if (resource.useCount !== undefined) {
      const usage = document.createElement('p');
      usage.textContent = `Used by ${resource.useCount} ${resource.useCount === 1 ? 'sound field' : 'sound fields'}.`;
      actions.push(usage);
    }
    show(resource.name, actions);
    actions[0].focus();
  }

  async function showReplacements(resource: SoundResource): Promise<void> {
    const owner = picker;
    const loading = button('Back', () => showActions(resource));
    show('Replace all uses', [loading]);
    speak(`Finding replacements for ${resource.name}.`);
    loading.focus();
    const choices = await request({ action: 'list', purpose: 'manage', soundId: resource.id });
    if (!choices || picker !== owner || !loading.isConnected) return;
    if (!choices.ok) { speak(choices.message); return; }
    const alternatives = (choices.sounds ?? []).filter(candidate => candidate.id !== resource.id);
    if (!alternatives.length) { speak('There are no replacement sounds available.'); return; }

    const options = document.createElement('select');
    options.append(...alternatives.map(candidate => new Option(candidate.name, candidate.id)));
    const confirm = button('Apply replacement', async () => {
      confirm.disabled = true;
      const replacement = await request({ action: 'replace_all', soundId: resource.id, replacementId: options.value });
      if (!replacement || !confirm.isConnected) return;
      if (replacement.ok) void refresh(resource.id, replacement.message);
      else { confirm.disabled = false; speak(replacement.message); }
    });
    show('Replace all uses', [field(`Replacement for ${resource.name}`, options), confirm, loading]);
    options.focus();
  }

  async function upload(form: HTMLFormElement, file: File, name: string, resource?: SoundResource): Promise<SoundLibraryResult | undefined> {
    const session = picker;
    const start = await request({ action: 'begin_upload', filename: file.name, name, soundId: resource?.id });
    if (!start?.ok || !start.uploadId || !start.chunkBytes) return start;
    const uploadId = start.uploadId;
    if (!form.isConnected || picker !== session) { cancelUpload(uploadId); return; }
    uploading = uploadId;
    const progress = document.createElement('progress');
    progress.max = file.size;
    progress.value = 0;
    progress.setAttribute('aria-label', 'Upload progress');
    form.append(progress);
    try {
      for (let offset = 0; offset < file.size; offset += start.chunkBytes) {
        const bytes = await file.slice(offset, offset + start.chunkBytes).arrayBuffer();
        if (!form.isConnected || picker !== session) return;
        const response = await request({ action: 'upload_chunk', uploadId, data: base64(bytes) });
        if (!response?.ok) return response;
        progress.value = offset + bytes.byteLength;
      }
      const completed = await request({ action: 'finish_upload', uploadId });
      if (completed?.ok && uploading === uploadId) uploading = undefined;
      return completed;
    } finally {
      progress.remove();
      if (uploading === uploadId) cancelUpload(uploadId);
    }
  }

  function showForm(action: FormAction, resource?: SoundResource): void {
    stopPreview();
    const form = document.createElement('form');
    const name = document.createElement('input');
    name.required = true;
    name.maxLength = 120;
    name.value = resource?.name ?? '';
    const url = document.createElement('input');
    url.type = 'url';
    url.required = true;
    url.value = resource?.sourceUrl ?? resource?.url ?? '';
    url.maxLength = 2048;
    const kind = document.createElement('select');
    kind.append(new Option('Recording', 'recording'), new Option('Live stream', 'stream'), new Option('Playlist', 'playlist'));
    kind.value = resource?.kind ?? 'recording';
    if (picker?.purpose === 'one-shot') kind.disabled = true;
    if (picker?.purpose === 'ambiance' || picker?.purpose === 'one-shot') kind.querySelector('option[value="playlist"]')?.remove();
    const file = document.createElement('input');
    file.type = 'file';
    file.required = true;
    file.accept = ['one-shot', 'ambiance'].includes(picker?.purpose ?? '') ? 'audio/*' : 'audio/*,.m3u,.m3u8,.pls';
    file.addEventListener('change', () => {
      if (!name.value && file.files?.[0]) name.value = file.files[0].name.replace(/\.[^.]+$/, '');
    });
    const submit = document.createElement('button');
    submit.type = 'submit';
    submit.textContent = action === 'upload' ? 'Upload' : 'Save';
    const back = button('Back', () => resource ? showActions(resource) : renderList());
    if (action === 'upload') form.append(field('Audio or playlist file', file));
    form.append(field('Name', name));
    if (action.endsWith('link')) form.append(field('Public HTTPS URL', url), field('Sound type', kind));
    form.append(submit, back);
    form.addEventListener('submit', async (event) => {
      event.preventDefault();
      if (submit.disabled) return;
      const current = picker;
      if (!current) return;
      const fileToUpload = file.files?.[0];
      if (action === 'upload' && !fileToUpload) return;
      if (fileToUpload && catalog?.maxUploadBytes && fileToUpload.size > catalog.maxUploadBytes) {
        speak('This file exceeds the grid upload limit.');
        return;
      }
      submit.disabled = back.disabled = true;
      speak(action === 'upload' ? 'Uploading.' : 'Checking source.');
      try {
        const response = action === 'upload' && fileToUpload
          ? await upload(form, fileToUpload, name.value.trim(), resource)
          : await request({
            action: action === 'upload' ? 'begin_upload' : action,
            soundId: resource?.id, name: name.value.trim(),
            ...(action.endsWith('link') ? { url: url.value.trim(), kind: kind.value as SoundKind } : {}),
          });
        if (!response || picker !== current || !form.isConnected) return;
        if (!response.ok) { speak(response.message); return; }
        await refresh(response.soundId ?? resource?.id, response.message);
      } catch {
        if (picker === current) speak('The browser could not read the upload. Choose the file again.');
      } finally {
        submit.disabled = back.disabled = false;
      }
    });
    const title = action === 'upload' ? (resource ? 'Replace audio' : 'Upload sound')
      : action === 'rename' ? 'Rename sound' : resource ? 'Replace link' : 'Add link';
    show(title, [form]);
    if (action === 'upload' && catalog?.maxUploadBytes) {
      speak(`Upload limit ${catalog.maxUploadBytes / 1_000_000} MB.`);
    }
    (action === 'upload' ? file : name).focus();
  }

  function open(active: SoundPickerRequest): void {
    close();
    returnFocus = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    picker = active;
    catalog = null;
    searchText = '';
    index = 0;
    const value = active.current;
    selectedId = value === 'none' || !value ? '@none'
      : value.startsWith('sound:') ? value.slice(6) : value;
    show(active.title, [button('Close', closePicker)]);
    dialog.showModal();
    speak('Loading sounds.');
    void refresh();
  }

  function reconcileAccess(): void {
    if (list) void refresh();
  }

  return { open, close, result, reconcileAccess };
}

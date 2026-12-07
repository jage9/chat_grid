import type { OutgoingMessage, TextCommand } from '../network/protocol';
import type { GameMode } from '../state/interfaceState';
import { ChatSubmissionController } from './chatSubmission';
import type { CommandPrompt } from './commandText';
import { createTextEditorSession, type TextEditorDependencies } from './textEditorSession';

/** Present grid-issued text prompts and keep chat drafts until delivery is acknowledged. */
export function createCommandComposeController(deps: TextEditorDependencies & {
  state: { mode: GameMode };
  send: (packet: OutgoingMessage) => boolean;
  focusGrid: () => void;
  status: (message: string) => void;
  blip: () => void;
  cancel: () => void;
  confirm: () => void;
}) {
  const textEditor = createTextEditorSession(deps);
  let returnMode: GameMode = 'normal';
  const submission = new ChatSubmissionController({
    getDraft: () => deps.state.mode === 'chat' ? deps.state.nicknameInput : null,
    send: deps.send,
    complete: close,
    error: message => { deps.status(message); deps.cancel(); },
    confirm: deps.confirm,
  });

  function reset() {
    submission.reset();
    textEditor.reset();
  }

  function close() {
    reset();
    deps.state.mode = returnMode;
    deps.state.nicknameInput = '';
    deps.state.cursorPos = 0;
    deps.focusGrid();
  }

  function cancel() {
    close();
    deps.status('Cancelled.');
    deps.cancel();
  }

  return {
    reset(): void {
      if (textEditor.getTextEntry() && (deps.state.mode === 'nickname' || deps.state.mode === 'chat')) close();
      else reset();
    },
    handle: textEditor.handle,
    getTextEntry: textEditor.getTextEntry,
    resetDelivery: () => submission.reset(),
    setChatPolicy: (policy: Parameters<typeof submission.setPolicy>[0]) => submission.setPolicy(policy),
    handleChatResult: (result: Parameters<typeof submission.handleResult>[0]) => submission.handleResult(result),
    open(id: TextCommand, prompt: CommandPrompt, targetId?: string): void {
      reset();
      const nickname = id === 'editNickname';
      const privateOnly = id === 'openPrivateChat' && !targetId;
      returnMode = targetId ? 'listUsers' : 'normal';
      deps.state.mode = nickname ? 'nickname' : 'chat';
      textEditor.open({
        value: prompt.initial, replace: nickname, allowReplace: nickname,
        presentation: () => ({
          label: targetId ? prompt.title : prompt.label,
          maxLength: prompt.maxLength, inputMode: 'text', submitLabel: prompt.submitLabel,
        }),
        submit: raw => {
          if (nickname) {
            if (!raw) { cancel(); return; }
            deps.send({ type: 'update_nickname', nickname: raw });
            close();
          } else if (raw.trim().length || targetId || privateOnly) {
            submission.begin(raw, { ...(targetId ? { targetId } : {}), ...(privateOnly ? { privateOnly } : {}) });
          } else cancel();
        },
        cancel,
      });
      deps.focusGrid();
      deps.status(nickname ? `${prompt.label}: ${prompt.initial}`
        : prompt.title === prompt.label ? prompt.title : `${prompt.title}. ${prompt.label}`);
      deps.blip();
    },
  };
}

import type { CheckpointUi, CommandAccess, IncomingMessage } from '../network/protocol';
import type { BuilderCatalog } from './builderCatalog';
import type { OptionSelectorEntry } from '../input/optionSelector';

type Welcome = Extract<IncomingMessage, { type: 'welcome' }>;
type Permissions = Extract<IncomingMessage, { type: 'auth_permissions' }>;
type TextPolicy = NonNullable<NonNullable<Welcome['worldConfig']>['textPolicy']>;
type SessionProjection = {
  running: boolean;
  commandAccess?: CommandAccess;
  serverCapabilities: string[];
  facingLabels?: Record<string, string>;
  textPolicy?: TextPolicy;
  builderCatalog: BuilderCatalog;
  userActions?: OptionSelectorEntry[];
  checkpointUi?: CheckpointUi;
  doorActions: NonNullable<Welcome['doorActions']>;
  elevatorActions: NonNullable<Welcome['elevatorActions']>;
};
export type SessionChange = { kind: 'welcome' | 'permissions' | 'commands' | 'connection' | 'reset'; previous: Readonly<SessionProjection>; current: Readonly<SessionProjection> };

function empty(): SessionProjection { return { running: false, serverCapabilities: [], builderCatalog: {}, doorActions: [], elevatorActions: [] }; }

/** Own effective grid grants and projections for this connection, separately from device preferences. */
export class SessionState {
  #value = empty();
  #listeners = new Set<(change: SessionChange) => void>();
  get snapshot(): Readonly<SessionProjection> { return this.#value; }
  get running(): boolean { return this.#value.running; }
  get commandAccess(): CommandAccess | undefined { return this.#value.commandAccess; }
  get serverCapabilities(): readonly string[] { return this.#value.serverCapabilities; }
  get facingLabels(): Record<string, string> | undefined { return this.#value.facingLabels; }
  get textPolicy(): TextPolicy | undefined { return this.#value.textPolicy; }
  get builderCatalog(): BuilderCatalog { return this.#value.builderCatalog; }
  get userActions(): SessionProjection['userActions'] { return this.#value.userActions; }
  get checkpointUi(): SessionProjection['checkpointUi'] { return this.#value.checkpointUi; }
  get doorActions(): SessionProjection['doorActions'] { return this.#value.doorActions; }
  /** Elevators this player can use from where they stand, as the grid offers them. */
  get elevatorActions(): SessionProjection['elevatorActions'] { return this.#value.elevatorActions; }

  set serverCapabilities(value: readonly string[]) { this.commit('commands', { ...this.#value, serverCapabilities: [...value] }); }
  set builderCatalog(value: BuilderCatalog) { this.commit('commands', { ...this.#value, builderCatalog: value }); }
  set facingLabels(value: SessionProjection['facingLabels']) { this.commit('commands', { ...this.#value, facingLabels: value }); }
  set textPolicy(value: SessionProjection['textPolicy']) { this.commit('commands', { ...this.#value, textPolicy: value }); }
  set userActions(value: SessionProjection['userActions']) { this.commit('commands', { ...this.#value, userActions: value }); }
  set checkpointUi(value: SessionProjection['checkpointUi']) { this.commit('commands', { ...this.#value, checkpointUi: value }); }

  subscribe(listener: (change: SessionChange) => void): () => void {
    this.#listeners.add(listener); return () => { this.#listeners.delete(listener); };
  }

  /** Preflight carries version information only and cannot install gameplay grants. */
  applyWelcome(message: Welcome): void {
    if (message.preflight) return;
    this.commit('welcome', {
      running: true,
      commandAccess: message.uiDefinitions?.commandAccess,
      serverCapabilities: [...(message.serverInfo?.capabilities ?? [])],
      facingLabels: message.uiDefinitions?.facingLabels,
      textPolicy: message.worldConfig?.textPolicy,
      builderCatalog: message.uiDefinitions?.builderCatalog ?? {},
      userActions: message.uiDefinitions?.userActions,
      checkpointUi: message.uiDefinitions?.checkpointUi,
      doorActions: message.doorActions ?? [],
      elevatorActions: message.elevatorActions ?? [],
    });
  }

  applyPermissions(message: Permissions): void {
    this.commit('permissions', { ...this.#value, commandAccess: message.commandAccess,
      ...(message.userActions ? { userActions: message.userActions } : {}),
      ...(message.builderMenu ? { builderCatalog: { ...this.#value.builderCatalog, root: message.builderMenu } } : {}),
      ...(message.checkpointUi ? { checkpointUi: message.checkpointUi } : {}),
    });
  }

  setCommandAccess(commandAccess: CommandAccess | undefined): void { this.commit('commands', { ...this.#value, commandAccess }); }
  setDoorActions(doorActions: SessionProjection['doorActions'], elevatorActions: SessionProjection['elevatorActions'] = []): void {
    this.commit('commands', { ...this.#value, doorActions, elevatorActions });
  }
  setConnected(running: boolean): void { this.commit('connection', { ...this.#value, running }); }
  reset(): void { this.commit('reset', empty()); }

  private commit(kind: SessionChange['kind'], current: SessionProjection): void {
    const previous = this.#value;
    this.#value = current;
    for (const listener of [...this.#listeners]) listener({ kind, previous, current });
  }
}

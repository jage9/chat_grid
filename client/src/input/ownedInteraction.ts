/** Own one nested interaction, retiring its callbacks before releasing its resources. */
export function createOwnedInteraction() {
  let generation = 0;
  let release: (() => void) | undefined;
  function reset(): void {
    generation += 1;
    const previous = release; release = undefined; previous?.();
  }
  return {
    get generation() { return generation; },
    reset,
    delegate<Value>(request: {
      active: () => boolean;
      open: (select: (value: Value) => void, cancel: () => void) => void | (() => void);
      select: (value: Value) => void;
      cancel: () => void;
    }): void {
      reset();
      const owner = generation;
      function finish(action: () => void): void {
        if (owner !== generation) return;
        const active = request.active(); generation += 1;
        const previous = release; release = undefined;
        previous?.();
        if (active) action();
      }
      const next = request.open(value => finish(() => request.select(value)), () => finish(request.cancel));
      if (owner === generation) release = next ?? undefined;
      else next?.();
    },
  };
}

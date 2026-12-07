import type { GameMode } from '../state/interfaceState';

type Routes = { mode: GameMode; commandPaletteReturnMode: GameMode; helpViewerReturnMode: GameMode };

/** Keep local navigation from returning to an interaction the server has ended. */
export function closeItemSessionUi(routes: Routes, modes: readonly GameMode[], matched: boolean): Routes {
  if (!matched) return routes;
  const ended = (mode: GameMode) => modes.includes(mode);
  const closesPalette = ended(routes.commandPaletteReturnMode);
  return {
    mode: ended(routes.mode) || (routes.mode === 'commandPalette' && closesPalette) ? 'normal' : routes.mode,
    commandPaletteReturnMode: closesPalette ? 'normal' : routes.commandPaletteReturnMode,
    helpViewerReturnMode: ended(routes.helpViewerReturnMode) ? 'normal' : routes.helpViewerReturnMode,
  };
}

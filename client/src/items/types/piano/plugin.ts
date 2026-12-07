import { createPianoBehavior } from './behavior';
import type { ItemBehaviorPlugin } from '../runtimeShared';

/** Package-owned runtime registration, discovered by the behavior registry. */
export const itemBehaviorPlugin: ItemBehaviorPlugin = {
  id: 'piano', order: 30, modes: ['pianoUse'], sessionKinds: ['piano'], packets: ['item_piano_note', 'item_piano_status'], create: createPianoBehavior,
};

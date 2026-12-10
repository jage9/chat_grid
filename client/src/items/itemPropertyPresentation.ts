import { type WorldItem } from '../state/gameState';
import {
  getEditableItemPropertyKeys,
  getItemPropertyMetadata,
  ownFieldMetadata,
  getItemPropertyOptionValues,
  itemPropertyLabel,
} from './itemRegistry';
import { describePropertyHelp } from '../input/propertyControls';

/** Builds shared item-property presentation/validation helpers used by item menus and message echoes. */
export function createItemPropertyPresentation(): {
  getItemPropertyValue: (item: WorldItem, key: string) => string;
  isItemPropertyEditable: (item: WorldItem, key: string) => boolean;
  describeItemPropertyHelp: (item: WorldItem, key: string) => string;
} {
  const getItemPropertyValue = (item: WorldItem, key: string): string => {
    const projected = item.editorFields?.find(row => row.id === key)?.displayValue
      ?? item.inspectFields?.find(row => row.id === key)?.displayValue;
    return projected ?? item.display?.[key] ?? '';
  };

  const isItemPropertyEditable = (item: WorldItem, key: string): boolean => getEditableItemPropertyKeys(item).includes(key);

  const describeItemPropertyHelp = (item: WorldItem, key: string): string => {
    const metadata = ownFieldMetadata(item, key) ?? getItemPropertyMetadata(item.type, key);
    return describePropertyHelp(
      itemPropertyLabel(item, key),
      { ...metadata, options: getItemPropertyOptionValues(item.type, key) },
      isItemPropertyEditable(item, key),
      item.editorFields?.find(row => row.id === key)?.value ?? item.params?.[key],
    );
  };

  return {
    getItemPropertyValue,
    isItemPropertyEditable,
    describeItemPropertyHelp,
  };
}

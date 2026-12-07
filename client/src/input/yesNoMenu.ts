export type YesNoOption = {
  id: 'no' | 'yes';
  label: 'No' | 'Yes';
};

export const YES_NO_OPTIONS: readonly YesNoOption[] = [
  { id: 'no', label: 'No' },
  { id: 'yes', label: 'Yes' },
];

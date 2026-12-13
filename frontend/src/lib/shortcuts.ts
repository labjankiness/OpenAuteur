/**
 * Every keyboard shortcut and mouse gesture, shown by the "?" sheet. Keep in step with
 * `hooks/useKeyboardShortcuts.ts` (keys) and the timeline components (gestures).
 */
export interface Shortcut {
  keys: string[];
  action: string;
}

export interface ShortcutGroup {
  title: string;
  items: Shortcut[];
}

export const SHORTCUT_GROUPS: readonly ShortcutGroup[] = [
  {
    title: 'Playback & navigation',
    items: [
      { keys: ['Space'], action: 'Play / pause' },
      { keys: ['←', '→'], action: 'Move the playhead one frame' },
      { keys: ['Shift+←', 'Shift+→'], action: 'Move the playhead one second' },
      { keys: ['Home', 'End'], action: 'Go to the start / end' },
      { keys: ['[', ']'], action: 'Jump to the previous / next marker' },
      { keys: ['+', '='], action: 'Zoom in' },
      { keys: ['-'], action: 'Zoom out' },
      { keys: ['Shift+Z'], action: 'Zoom to fit the whole timeline' },
    ],
  },
  {
    title: 'Editing',
    items: [
      { keys: ['C'], action: 'Razor: split at the playhead (selected clip, else every clip under it)' },
      { keys: ['Delete', 'Backspace'], action: 'Delete the selection' },
      { keys: ['Shift+Delete'], action: 'Ripple delete (close the gaps; LINK CC takes captions along)' },
      { keys: ['Alt+←', 'Alt+→'], action: 'Nudge the selection one frame' },
      { keys: ['Alt+Shift+←', 'Alt+Shift+→'], action: 'Nudge the selection one second' },
      { keys: ['Ctrl+C'], action: 'Copy the selection' },
      { keys: ['Ctrl+X'], action: 'Cut the selection' },
      { keys: ['Ctrl+V'], action: 'Paste at the playhead (overwrites)' },
      { keys: ['Ctrl+Shift+V'], action: 'Insert paste at the playhead (ripples later clips right)' },
      { keys: ['Ctrl+Z'], action: 'Undo' },
      { keys: ['Ctrl+Shift+Z', 'Ctrl+Y'], action: 'Redo' },
      { keys: ['S'], action: 'Toggle snapping' },
      { keys: ['Esc'], action: 'Clear the selection / close menus' },
    ],
  },
  {
    title: 'Markers',
    items: [
      { keys: ['M'], action: 'Add a marker at the playhead' },
      { keys: ['Click'], action: 'Select a marker and jump to it (Delete removes it)' },
      { keys: ['Drag'], action: 'Move a marker on the ruler (snaps)' },
      { keys: ['Double-click', 'Right-click'], action: 'Rename, recolour or delete a marker' },
    ],
  },
  {
    title: 'Mouse',
    items: [
      { keys: ['Shift+click'], action: 'Add / remove a clip from the selection' },
      { keys: ['Drag on empty lane'], action: 'Box select (Shift adds)' },
      { keys: ['Alt+drag'], action: 'Duplicate the clip or selection' },
      { keys: ['Drag clip edge'], action: 'Trim' },
      { keys: ['Drag wedge edge'], action: 'Change the transition length' },
      { keys: ['Right-click clip'], action: 'Clip menu (Split, Duplicate, Duplicate (insert), Transition…)' },
    ],
  },
  {
    title: 'Project',
    items: [
      { keys: ['Ctrl+S'], action: 'Save the project' },
      { keys: ['?'], action: 'Show / hide this sheet' },
    ],
  },
];

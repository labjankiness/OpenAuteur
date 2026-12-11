import { useEffect } from 'react';
import { timelineDuration } from '../lib/timelineOps';
import { useTimelineStore } from '../store/timelineStore';
import { useUiStore } from '../store/uiStore';

function isTyping(target: EventTarget | null): boolean {
  const el = target as HTMLElement | null;
  if (!el) return false;
  const tag = el.tagName;
  return tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT' || el.isContentEditable;
}

/**
 * Space play/pause · C razor split · Delete/Backspace delete selection or the selected marker (Shift = ripple delete) · S snap ·
 * +/- zoom, Shift+Z zoom to fit · ←/→ move playhead one frame (Shift = 1s), Alt+←/→ nudge the selection ·
 * Home/End · M add marker, [/] previous/next marker · Ctrl/Cmd+Z undo, +Shift redo · Ctrl/Cmd+C/X/V
 * copy/cut/paste at playhead, Ctrl/Cmd+Shift+V insert paste · Ctrl/Cmd+S save · ? shortcut sheet.
 * The "?" sheet lists these from `lib/shortcuts.ts`; keep both in step.
 */
export function useKeyboardShortcuts() {
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const s = useTimelineStore.getState();
      const mod = e.ctrlKey || e.metaKey;
      const key = e.key.toLowerCase();
      if (mod && key === 's') {
        // Works even while typing in a field.
        e.preventDefault();
        void s.saveProject();
        return;
      }
      if (isTyping(e.target)) return;
      const ui = useUiStore.getState();
      if (ui.setupOpen || ui.newProjectOpen) return; // modal dialogs handle their own keys
      if (e.key === '?') {
        e.preventDefault();
        s.setShortcutsOpen(!s.shortcutsOpen);
        return;
      }
      if (s.shortcutsOpen) {
        if (e.key === 'Escape') s.setShortcutsOpen(false);
        return; // the sheet is modal
      }

      if (mod && key === 'z') {
        e.preventDefault();
        if (e.shiftKey) s.redo();
        else s.undo();
        return;
      }
      if (mod && key === 'y') {
        e.preventDefault();
        s.redo();
        return;
      }
      if (mod && (key === 'c' || key === 'x' || key === 'v')) {
        // Leave the browser's own copy/paste alone when text is selected on the page.
        if (key !== 'v' && window.getSelection()?.toString()) return;
        e.preventDefault();
        if (key === 'c') s.copySelected();
        else if (key === 'x') s.cutSelected();
        else if (e.shiftKey) s.insertPasteAtPlayhead();
        else s.pasteAtPlayhead();
        return;
      }
      if (mod) return;

      switch (key) {
        case ' ':
          e.preventDefault();
          // Avoid a focused button also receiving the Space "click" (double toggle).
          if (document.activeElement instanceof HTMLElement && document.activeElement !== document.body) {
            document.activeElement.blur();
          }
          s.togglePlay();
          break;
        case 'c':
          s.splitAtPlayhead();
          break;
        case 's':
          s.toggleSnap();
          break;
        case 'z':
          if (e.shiftKey) s.zoomToFit();
          break;
        case 'm':
          s.addMarkerAtPlayhead();
          break;
        case '[':
          s.jumpToMarker(-1);
          break;
        case ']':
          s.jumpToMarker(1);
          break;
        case 'delete':
        case 'backspace':
          if (s.selectedClipIds.length) {
            e.preventDefault();
            s.deleteSelected(e.shiftKey);
          } else if (s.selectedMarkerId) {
            e.preventDefault();
            s.deleteMarker(s.selectedMarkerId);
          }
          break;
        case '=':
        case '+':
          s.setZoom(s.zoom * 1.25);
          break;
        case '-':
          s.setZoom(s.zoom / 1.25);
          break;
        case 'arrowleft':
        case 'arrowright': {
          e.preventDefault();
          const step = (e.shiftKey ? 1 : 1 / s.timeline.fps) * (key === 'arrowleft' ? -1 : 1);
          // Alt nudges the selected clips; otherwise the arrows move the playhead.
          if (e.altKey) s.nudgeSelected(step);
          else s.setPlayhead(s.playhead + step);
          break;
        }
        case 'home':
          s.setPlayhead(0);
          break;
        case 'end':
          s.setPlayhead(timelineDuration(s.timeline));
          break;
        case 'escape':
          s.editMarker(null);
          s.selectMarker(null);
          s.selectClip(null);
          break;
      }
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, []);
}

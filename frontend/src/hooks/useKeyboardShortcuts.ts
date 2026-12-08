import { useEffect } from 'react';
import { timelineDuration } from '../lib/timelineOps';
import { useTimelineStore } from '../store/timelineStore';

function isTyping(target: EventTarget | null): boolean {
  const el = target as HTMLElement | null;
  if (!el) return false;
  const tag = el.tagName;
  return tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT' || el.isContentEditable;
}

/**
 * Space play/pause · C razor split · Delete/Backspace delete selection (Shift = ripple delete) · S snap ·
 * +/- zoom · ←/→ move playhead one frame (Shift = 1s), Alt+←/→ nudge the selection · Home/End · Ctrl/Cmd+Z undo, +Shift redo ·
 * Ctrl/Cmd+C/X/V copy/cut/paste at playhead · Ctrl/Cmd+S save.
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
        case 'delete':
        case 'backspace':
          if (s.selectedClipIds.length) {
            e.preventDefault();
            s.deleteSelected(e.shiftKey);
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
          s.selectClip(null);
          break;
      }
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, []);
}

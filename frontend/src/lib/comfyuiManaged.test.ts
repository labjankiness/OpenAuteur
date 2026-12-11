import { describe, expect, it } from 'vitest';
import type { ComfyUiStatus } from '../types/api';
import { managedAction, managedConfirmText, versionLine } from './comfyuiManaged';

const base: ComfyUiStatus = {
  installed_folder: 'C:/ComfyUI',
  configured_folder: 'C:/ComfyUI',
  default_folder: 'C:/ComfyUI',
  running: false,
  url: 'http://127.0.0.1:8188',
  torch_index: 'cu128',
  torch_indexes: ['cu128', 'cpu'],
  source: 'github',
  steps: [],
  job: { id: null, status: 'idle', step: 0, steps_total: 0, step_label: '', torch_index: '', error: null, lines: [], last_seq: 0 },
  installed_version: 'v0.46.0',
  pinned_version: 'v0.47.0',
  update_available: true,
  health: { ok: true, main_py: true, venv: true, torch_importable: true, torch_version: '2.11', running: false, problems: [] },
};

describe('managed ComfyUI actions', () => {
  it('offers Update when a newer pinned release exists and the install is healthy', () => {
    expect(managedAction(base)).toBe('update');
    expect(managedAction({ ...base, update_available: false })).toBeNull();
  });
  it('offers Repair first when health is bad', () => {
    const bad = { ...base, health: { ...base.health!, ok: false, problems: ['PyTorch cannot be imported in the venv'] } };
    expect(managedAction(bad)).toBe('repair');
    expect(managedAction({ ...bad, installed_folder: null, broken_folder: 'C:/ComfyUI' })).toBe('repair');
  });
  it('shows nothing for an external ComfyUI without a managed folder', () => {
    expect(managedAction({ ...base, installed_folder: null, health: null })).toBeNull();
  });
  it('dialog texts say what stays untouched', () => {
    expect(managedConfirmText('update', base)).toContain('v0.46.0 -> v0.47.0');
    expect(managedConfirmText('update', base)).toContain('not touched');
    const bad = { ...base, health: { ...base.health!, ok: false, problems: ['main.py is missing'] } };
    expect(managedConfirmText('repair', bad)).toContain('main.py is missing');
    expect(versionLine(base)).toBe('ComfyUI v0.46.0 (app uses v0.47.0)');
  });
});

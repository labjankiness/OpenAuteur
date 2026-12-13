import { describe, expect, it } from 'vitest';
import type { UpdateInfo } from '../types/api';
import { shouldShowUpdateNotice, updateSummary } from './updates';

const info = (patch: Partial<UpdateInfo> = {}): UpdateInfo => ({
  current: '0.2.0', latest: '0.3.0', update_available: true, checked: true, enabled: true,
  release_url: 'https://github.com/labjankiness/OpenAuteur/releases/tag/v0.3.0', installer_asset_url: null, notes: null, error: null,
  ...patch,
});

describe('update notice', () => {
  it('shows for a new, undismissed version only', () => {
    expect(shouldShowUpdateNotice(info(), null)).toBe(true);
    expect(shouldShowUpdateNotice(info(), '0.3.0')).toBe(false);
    expect(shouldShowUpdateNotice(info({ latest: '0.4.0' }), '0.3.0')).toBe(true);
    expect(shouldShowUpdateNotice(info({ update_available: false }), null)).toBe(false);
    expect(shouldShowUpdateNotice(info({ enabled: false }), null)).toBe(false);
    expect(shouldShowUpdateNotice(null, null)).toBe(false);
  });

  it('summarises every state', () => {
    expect(updateSummary(info())).toContain('0.3.0 is available');
    expect(updateSummary(info({ update_available: false, latest: '0.2.0' }))).toContain('up to date');
    expect(updateSummary(info({ update_available: false, latest: null, checked: false, error: 'x' }))).toContain('offline');
    expect(updateSummary(info({ enabled: false, update_available: false }))).toContain('off');
  });
});

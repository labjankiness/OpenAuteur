import { describe, expect, it } from 'vitest';
import { shouldShowUpdateNotice } from './updates';
import type { UpdateInfo } from '../types/api';

const info = { current: '0.3.1', latest: '0.3.2', update_available: true, checked: true, enabled: true, release_url: '', installer_asset_url: null, notes: null, error: null } as UpdateInfo;

describe('update notice snooze', () => {
  it('is hidden while snoozed and shown otherwise', () => {
    expect(shouldShowUpdateNotice(info, null, false)).toBe(true);
    expect(shouldShowUpdateNotice(info, null, true)).toBe(false);
    expect(shouldShowUpdateNotice(info, '0.3.2', false)).toBe(false);
  });
});

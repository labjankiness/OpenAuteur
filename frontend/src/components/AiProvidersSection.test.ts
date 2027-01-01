import { describe, expect, it } from 'vitest';
import type { AiProviderInfo, AiProviderState } from '../types/api';
import { chainOrder, choosableProviders } from './AiProvidersSection';

const p = (id: string, state: AiProviderState): AiProviderInfo => ({
  id,
  label: id,
  kind: 'local',
  needs_key: false,
  key_url: null,
  default_model: '',
  models: [],
  description: '',
  model: '',
  status: { state, detail: '' },
  key: null,
});

describe('choosableProviders', () => {
  const list = [p('ollama', 'configured'), p('openai_compat', 'needs_setup'), p('codex_cli', 'ready'), p('blocked_cli', 'not_offered')];

  it('offers only usable providers', () => {
    expect(choosableProviders(list, 'ollama').map((x) => x.id)).toEqual(['ollama', 'codex_cli']);
  });

  it('keeps the current choice even when it needs setup', () => {
    expect(choosableProviders(list, 'openai_compat').map((x) => x.id)).toEqual(['ollama', 'openai_compat', 'codex_cli']);
  });

  it('never offers a provider whose terms forbid the path', () => {
    expect(choosableProviders(list, 'blocked_cli').map((x) => x.id)).toEqual(['ollama', 'codex_cli']);
  });
});

describe('chainOrder', () => {
  it('matches the backend: chosen provider first, no repeats, no mock', () => {
    expect(chainOrder({ llm_provider: 'ollama', llm_fallbacks: ['ollama'] })).toEqual(['ollama']);
    expect(chainOrder({ llm_provider: 'codex_cli', llm_fallbacks: ['ollama', 'mock', 'codex_cli', 'ollama'] })).toEqual(['codex_cli', 'ollama']);
  });
});

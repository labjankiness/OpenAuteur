import { describe, expect, it } from 'vitest';
import type { AiProviderInfo, AiProviderState } from '../types/api';
import { chainOrder, choosableProviders } from './AiProvidersSection';

const p = (id: string, state: AiProviderState): AiProviderInfo => ({
  id,
  label: id,
  kind: 'cloud',
  needs_key: true,
  key_url: null,
  default_model: '',
  models: [],
  description: '',
  model: '',
  status: { state, detail: '' },
  key: null,
});

describe('choosableProviders', () => {
  const list = [p('ollama', 'configured'), p('anthropic', 'needs_key'), p('openai', 'ready'), p('claude_cli', 'not_offered'), p('codex_cli', 'not_installed')];

  it('offers only usable providers', () => {
    expect(choosableProviders(list, 'ollama').map((x) => x.id)).toEqual(['ollama', 'openai']);
  });

  it('keeps the current choice even when it needs setup', () => {
    expect(choosableProviders(list, 'anthropic').map((x) => x.id)).toEqual(['ollama', 'anthropic', 'openai']);
  });

  it('never offers a provider whose terms forbid the path', () => {
    expect(choosableProviders(list, 'claude_cli').map((x) => x.id)).toEqual(['ollama', 'openai']);
  });
});

describe('chainOrder', () => {
  it('matches the backend: chosen provider first, no repeats, no mock', () => {
    expect(chainOrder({ llm_provider: 'ollama', llm_fallbacks: ['ollama'] })).toEqual(['ollama']);
    expect(chainOrder({ llm_provider: 'openai', llm_fallbacks: ['ollama', 'mock', 'openai', 'ollama'] })).toEqual(['openai', 'ollama']);
  });
});

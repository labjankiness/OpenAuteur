import { useEffect, useState } from 'react';
import { api } from '../lib/api';
import type { McpConfig, McpTestResult } from '../types/api';
import { Button, Section } from './ui';

/**
 * Settings → Use from LM Studio (Prompt A11): the mcp.json entry that starts OpenAuteur's MCP server
 * (backend/mcp_server.py), a copy button, and a Test that lists the server's tools.
 */
export function McpSection() {
  const [config, setConfig] = useState<McpConfig | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [copied, setCopied] = useState(false);
  const [test, setTest] = useState<McpTestResult | null>(null);
  const [testing, setTesting] = useState(false);

  useEffect(() => {
    api
      .mcpConfig()
      .then(setConfig)
      .catch((e: unknown) => setError(e instanceof Error ? e.message : String(e)));
  }, []);

  const copy = async () => {
    if (!config) return;
    try {
      await navigator.clipboard.writeText(config.mcp_json);
      setCopied(true);
      window.setTimeout(() => setCopied(false), 2000);
    } catch {
      setError('Copy failed: select the text and copy it by hand.');
    }
  };

  const runTest = async () => {
    setTesting(true);
    try {
      setTest(await api.mcpTest());
    } catch (e) {
      setTest({ ok: false, message: e instanceof Error ? e.message : String(e), tools: [] });
    } finally {
      setTesting(false);
    }
  };

  return (
    <Section title="Use from LM Studio">
      <p className="mb-2 text-[11px] text-zinc-400">
        Chat with OpenAuteur from LM Studio (or Claude Desktop and other MCP apps): make projects, draft and edit plans, follow
        renders and export. Rendering still starts only when you tell the chat to approve a plan.
      </p>
      {error && <div className="mb-2 text-[11px] text-rose-400">{error}</div>}
      {config && (
        <>
          {config.untested && <div className="mb-2 rounded border border-amber-900 bg-amber-950/30 p-1.5 text-[11px] text-amber-200">{config.untested}</div>}
          <ol className="mb-2 ml-4 list-decimal space-y-0.5 text-[11px] text-zinc-300">
            {config.steps.map((s) => (
              <li key={s}>{s}</li>
            ))}
          </ol>
          <div className="relative">
            <pre
              aria-label="mcp.json entry"
              className="max-h-48 overflow-auto rounded border border-zinc-800 bg-zinc-950 p-2 font-mono text-[10px] leading-snug text-zinc-200 select-all"
            >
              {config.mcp_json}
            </pre>
            <Button className="absolute right-1 top-1" onClick={() => void copy()}>
              {copied ? 'Copied ✓' : 'Copy'}
            </Button>
          </div>
          <div className="mt-2 flex items-start gap-2">
            <Button disabled={testing} onClick={() => void runTest()} aria-label="Test the MCP server">
              {testing ? 'Testing…' : 'Test'}
            </Button>
            {test && (
              <span role="status" className={`text-[11px] ${test.ok ? 'text-emerald-400' : 'text-rose-400'}`}>
                {test.ok ? '✓' : '✕'} {test.message}
                {test.tools.length > 0 && <span className="block text-zinc-500">{test.tools.join(', ')}</span>}
              </span>
            )}
          </div>
          <p className="mt-2 text-[10px] text-zinc-500">
            Keep OpenAuteur running while you chat; the server talks to it at {config.api_url}. Pick a model that supports tool
            use. Only add MCP servers you trust.
          </p>
        </>
      )}
    </Section>
  );
}

// OpenAuteur feedback relay (Cloudflare Worker). The landing page posts here; the worker files a GitHub issue
// using a token that never reaches the browser. Setup: see README.md in this folder.
//
// Env: GITHUB_TOKEN (secret; fine-grained, Issues: write on this one repo), REPO ("owner/name"),
//      ALLOW_ORIGIN (the website origin), optional KV namespace RL for a per-IP rate limit.

const KINDS = ['Bug report', 'Feature idea', 'Something to remove or change', 'General feedback'];
const LABELS = { 'Bug report': 'bug', 'Feature idea': 'enhancement', 'Something to remove or change': 'feedback', 'General feedback': 'feedback' };
const EMAIL = /^[^\s@]+@[^\s@]+\.[^\s@]{2,}$/;
const MAX_PER_HOUR = 3;

export function validate(body, now = Date.now()) {
  const kind = String(body.kind || '');
  const message = String(body.message || '').trim();
  const email = String(body.email || '').trim();
  if (body.website) return { ok: false, silent: true }; // honeypot: pretend success
  if (!KINDS.includes(kind)) return { ok: false, error: 'Pick a type.' };
  if (message.length < 20) return { ok: false, error: 'Please write a little more (at least 20 characters).' };
  if (message.length > 4000) return { ok: false, error: 'That message is too long.' };
  if (!EMAIL.test(email) || email.length > 200) return { ok: false, error: 'Please enter a valid email address.' };
  const opened = Number(body.t || 0);
  if (!opened || now - opened < 4000) return { ok: false, silent: true }; // filled in faster than a person can
  return { ok: true, kind, message };
}

export function issuePayload(kind, message) {
  // The email is used only to deter spam. It is never put in the public issue.
  return {
    title: `[${kind}] ${message.replace(/\s+/g, ' ').slice(0, 70)}`,
    body: `${message}\n\n---\n_Sent from the website feedback form._`,
    labels: [LABELS[kind], 'from-website'],
  };
}

function reply(env, status, data) {
  return new Response(JSON.stringify(data), {
    status,
    headers: { 'Content-Type': 'application/json', 'Access-Control-Allow-Origin': env.ALLOW_ORIGIN, Vary: 'Origin' },
  });
}

export default {
  async fetch(request, env) {
    if (request.method === 'OPTIONS') {
      return new Response(null, { status: 204, headers: {
        'Access-Control-Allow-Origin': env.ALLOW_ORIGIN, 'Access-Control-Allow-Methods': 'POST',
        'Access-Control-Allow-Headers': 'Content-Type', Vary: 'Origin' } });
    }
    if (request.method !== 'POST') return reply(env, 405, { error: 'POST only' });
    if (request.headers.get('Origin') !== env.ALLOW_ORIGIN) return reply(env, 403, { error: 'Not allowed.' });
    let body;
    try { body = await request.json(); } catch { return reply(env, 400, { error: 'Bad request.' }); }
    const v = validate(body);
    if (v.silent) return reply(env, 200, { ok: true });
    if (!v.ok) return reply(env, 400, { error: v.error });
    if (env.RL) {
      const key = 'ip:' + (request.headers.get('CF-Connecting-IP') || 'unknown');
      const used = Number(await env.RL.get(key)) || 0;
      if (used >= MAX_PER_HOUR) return reply(env, 429, { error: 'Too many messages. Please try again later.' });
      await env.RL.put(key, String(used + 1), { expirationTtl: 3600 });
    }
    const res = await fetch(`https://api.github.com/repos/${env.REPO}/issues`, {
      method: 'POST',
      headers: { Authorization: `Bearer ${env.GITHUB_TOKEN}`, Accept: 'application/vnd.github+json',
                 'User-Agent': 'openauteur-feedback', 'Content-Type': 'application/json' },
      body: JSON.stringify(issuePayload(v.kind, v.message)),
    });
    if (!res.ok) return reply(env, 502, { error: 'Could not save your feedback. Please try again later.' });
    return reply(env, 200, { ok: true });
  },
};

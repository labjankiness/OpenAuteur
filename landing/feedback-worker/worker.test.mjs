import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
// worker.js has only a default export (so it can be pasted into the Cloudflare dashboard); load its helpers here.
const src = readFileSync(new URL('./worker.js', import.meta.url), 'utf8').replace('export default', 'const worker =');
const { validate, issuePayload } = new Function(src + '\nreturn { validate, issuePayload };')();

const ok = { kind: 'Bug report', message: 'The export button does nothing on my laptop.', email: 'a@b.co', t: 1000, website: '' };
test('accepts a normal message', () => assert.equal(validate(ok, 9000).ok, true));
test('rejects a bad email, a short message and an unknown type', () => {
  assert.match(validate({ ...ok, email: 'nope' }, 9000).error, /email/);
  assert.match(validate({ ...ok, message: 'too short' }, 9000).error, /more/);
  assert.match(validate({ ...ok, kind: 'x' }, 9000).error, /type/);
});
test('honeypot and too-fast submissions are silently dropped', () => {
  assert.equal(validate({ ...ok, website: 'spam.com' }, 9000).silent, true);
  assert.equal(validate(ok, 2000).silent, true);
});
test('the public issue never contains the email', () => {
  const p = issuePayload('Bug report', ok.message);
  assert.ok(!JSON.stringify(p).includes('a@b.co'));
  assert.deepEqual(p.labels, ['bug', 'from-website']);
});

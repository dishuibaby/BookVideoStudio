import assert from 'node:assert/strict';
import { test } from 'node:test';
import { api } from '../frontend/src/api.js';

function deferred() {
  let resolve;
  const promise = new Promise((done) => { resolve = done; });
  return { promise, resolve };
}

test('concurrent 401 responses share one renewal and each request is replayed once', async (t) => {
  const renewalStarted = deferred();
  const finishRenewal = deferred();
  const attempts = new Map();
  let handshakes = 0;

  t.mock.method(globalThis, 'fetch', async (url) => {
    if (url === '/api/session') {
      handshakes += 1;
      if (handshakes > 1) {
        renewalStarted.resolve();
        await finishRenewal.promise;
      }
      return new Response(null, { status: 204 });
    }
    if (url === '/api/health') return Response.json({ ok: true });
    const attempt = (attempts.get(url) ?? 0) + 1;
    attempts.set(url, attempt);
    if (attempt === 1 && url === '/api/projects') {
      await renewalStarted.promise;
    }
    if (attempt === 1 || url === '/api/blocked') {
      return Response.json({ detail: '会话不可用' }, { status: 401 });
    }
    return Response.json({ url });
  });

  assert.deepEqual(await api.get('/api/health'), { ok: true });
  assert.equal(handshakes, 0);
  const settings = api.get('/api/settings');
  const projects = api.get('/api/projects');
  await renewalStarted.promise;
  finishRenewal.resolve();
  assert.deepEqual(await Promise.all([settings, projects]), [
    { url: '/api/settings' },
    { url: '/api/projects' },
  ]);
  assert.equal(handshakes, 2);
  assert.equal(attempts.get('/api/settings'), 2);
  assert.equal(attempts.get('/api/projects'), 2);

  await assert.rejects(api.get('/api/blocked'), { status: 401, message: '会话不可用' });
  assert.equal(attempts.get('/api/blocked'), 2);
});

import test from 'node:test';
import assert from 'node:assert/strict';
import { fromPeer, pairingKey, authorizeToken, musicRequest, appleMusicURL, configureMusicKit } from './web/music-auth.js';

test('messages must come from the known window on the exact origin', () => {
  const peer = {};
  const origin = 'https://matrix.example';
  const event = { source: peer, origin, data: { type: 'ready' } };
  assert.equal(fromPeer(event, peer, origin, 'ready'), true);
  assert.equal(fromPeer({ ...event, source: {} }, peer, origin, 'ready'), false);
  assert.equal(fromPeer({ ...event, origin: 'https://other.example' }, peer, origin, 'ready'), false);
  assert.equal(fromPeer({ ...event, source: null }, null, origin, 'ready'), false);
  assert.equal(fromPeer({ ...event, data: null }, peer, origin, 'ready'), false);
  assert.equal(pairingKey('a'.repeat(64)), 'a'.repeat(64));
  assert.equal(pairingKey('a'.repeat(63)), '');
  assert.equal(pairingKey(['a'.repeat(64)]), '');
});

test('MusicKit must confirm memory-only mode before the app can authorize', async () => {
  const writes = [];
  let persistence = 'localstorage';
  const instance = {
    _createPlayerControllerOptions: () => ({ storekit: { persist: persistence } }),
    authorize: async () => {
      const token = 'user-token';
      if (persistence === 'localstorage' || persistence === 'cookie') writes.push(token);
      return token;
    },
  };
  const sdk = {
    configure: async (options) => {
      assert.deepEqual(options, {
        developerToken: 'developer-token', persist: 'none', app: { name: 'Desk Matrix', build: '1.0' },
      });
      persistence = options.persist;
    },
    getInstance: () => instance,
  };
  const music = await configureMusicKit(sdk, 'developer-token');
  assert.equal(await authorizeToken(music), 'user-token');
  assert.deepEqual(writes, []);

  persistence = 'localstorage';
  const ignoresPersistence = { ...sdk, configure: async () => {} };
  await assert.rejects(configureMusicKit(ignoresPersistence, 'developer-token'), /memory-only storage/);
  const hidesPersistence = { ...sdk, getInstance: () => ({ authorize: instance.authorize }) };
  await assert.rejects(configureMusicKit(hidesPersistence, 'developer-token'), /memory-only storage/);
});

test('authorization accepts a returned token or falls back to the SDK token', async () => {
  assert.equal(await authorizeToken({ authorize: async () => 'returned-token', musicUserToken: 'other' }), 'returned-token');
  assert.equal(await authorizeToken({ authorize: async () => undefined, musicUserToken: 'sdk-token' }), 'sdk-token');
  await assert.rejects(authorizeToken({ authorize: async () => null, musicUserToken: '  ' }), /^Error: Apple Music authorization failed\.$/);
  await assert.rejects(authorizeToken({ authorize: async () => { throw new Error('secret'); } }), /^Error: Apple Music authorization failed\.$/);
});

test('paired requests reject with a fixed message regardless of server or fetch errors', async () => {
  const key = 'a'.repeat(64);
  const body = { action: 'authorize', user_token: 'secret' };
  const safe = /^Error: Apple Music request failed\.$/;
  await assert.rejects(musicRequest(key, body, async () => { throw new Error('secret'); }), safe);
  await assert.rejects(musicRequest(key, body, async () => ({
    ok: false, json: async () => ({ error: 'secret' }),
  })), safe);
  const response = await musicRequest(key, body, async (path, init) => {
    assert.equal(path, '/api/music');
    assert.equal(init.method, 'POST');
    assert.equal(init.headers['X-Flightboard-Key'], key);
    assert.equal(init.headers['Content-Type'], 'application/json');
    assert.equal(init.cache, 'no-store');
    assert.equal(init.mode, 'same-origin');
    assert.equal(init.redirect, 'error');
    assert.deepEqual(JSON.parse(init.body), body);
    return { ok: true, json: async () => ({ connected: true }) };
  });
  assert.equal(response.connected, true);
});

test('only HTTPS Apple Music song links can open', () => {
  const url = 'https://music.apple.com/us/album/test?i=123';
  assert.equal(appleMusicURL(url), url);
  for (const invalid of ['http://music.apple.com', 'https://music.apple.com.evil.test',
    'https://music.apple.com@evil.test', 'https://user@music.apple.com', 'https://music.apple.com:444', 'javascript:alert(1)', null]) {
    assert.equal(appleMusicURL(invalid), '');
  }
});

test('connection status omits absent rows before native DOM string conversion', async () => {
  const { renderMusicStatus } = await import('./web/view-music.js');
  class Element {
    children = [];
    append(...children) { this.children.push(...children); }
    replaceChildren(...children) {
      this.children = children.map((child) => child instanceof Element ? child : String(child));
    }
    setAttribute() {}
    get textContent() {
      return this.children.map((child) => child instanceof Element ? child.textContent : child).join('');
    }
  }
  const globals = {
    Node: Element,
    document: { createElement: () => new Element(), createTextNode: String },
  };
  const originals = Object.entries(globals).map(([name, value]) => {
    const original = Object.getOwnPropertyDescriptor(globalThis, name);
    Object.defineProperty(globalThis, name, { value, configurable: true });
    return [name, original];
  });
  try {
    const summary = new Element();
    renderMusicStatus(summary, { state: 'ready', message: 'Recently played', last_checked: null }, false);
    assert.equal(summary.textContent, 'ConnectedLast checked · No successful check yet');
    renderMusicStatus(summary, { state: 'empty', message: 'No recent tracks.' }, true);
    assert.equal(summary.textContent,
      'Connected · No recent tracksNo recent tracks.Could not refresh status. Check that the Pi is reachable.Last checked · No successful check yet');
  } finally {
    for (const [name, original] of originals) {
      if (original) Object.defineProperty(globalThis, name, original);
      else delete globalThis[name];
    }
  }
});

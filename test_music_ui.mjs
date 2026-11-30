import test from 'node:test';
import assert from 'node:assert/strict';
import { fromPeer, pairingKey, authorizeToken, musicRequest, appleMusicURL, configureMusicKit, musicFailureMessage, musicPolicyFailure } from './web/music-auth.js';

test('artwork presets and brightness slider edit numeric screen options independently', async () => {
  const { execFileSync } = await import('node:child_process');
  const { state, normalizeCatalog } = await import('./web/store.js');
  const { optionsForm } = await import('./web/options.js');
  const raw = JSON.parse(execFileSync('python3', ['-c',
    'import json,catalog; print(json.dumps(catalog.catalog_json()))'], { encoding: 'utf8' }));
  class Element {
    constructor(tag) { this.tagName = tag; this.children = []; this.attrs = {}; this.events = {}; }
    setAttribute(name, value) { this.attrs[name] = value; }
    getAttribute(name) { return this.attrs[name]; }
    addEventListener(name, fn) { this.events[name] = fn; }
    append(...children) { this.children.push(...children); }
    replaceChildren(...children) { this.children = children; }
    set textContent(value) { this.children = [String(value)]; }
    get textContent() { return this.children.map(c => c instanceof Element ? c.textContent : c).join(''); }
  }
  const originals = ['Node', 'document'].map(name => [name, Object.getOwnPropertyDescriptor(globalThis, name)]);
  const previousCatalog = state.catalog;
  Object.defineProperty(globalThis, 'Node', { value: Element, configurable: true });
  Object.defineProperty(globalThis, 'document', { value: {
    createElement: tag => new Element(tag), createTextNode: String,
  }, configurable: true });
  try {
    state.catalog = normalizeCatalog(raw);
    const options = { artwork_look: 'original', artwork_brightness: 100 };
    let changes = 0;
    const skip = Object.keys(state.catalog.blockById.get('music').options)
      .filter(name => !['artwork_look', 'artwork_brightness'].includes(name));
    const form = optionsForm('music', options, () => { changes++; }, { skip });
    const walk = el => [el, ...el.children.filter(c => c instanceof Element).flatMap(walk)];
    const nodes = walk(form);
    const clean = nodes.find(el => el.tagName === 'button' && el.textContent === 'Clean blacks');
    clean.events.click();
    assert.equal(options.artwork_look, 'clean');
    assert.equal(clean.getAttribute('aria-pressed'), 'true');
    assert.equal(options.artwork_brightness, 100);
    const slider = nodes.find(el => el.tagName === 'input' && el.attrs.type === 'range');
    assert.ok(slider, 'Artwork brightness has a range control');
    assert.equal(slider.attrs.min, '25');
    assert.equal(slider.attrs.max, '100');
    slider.value = '75'; slider.events.input();
    assert.equal(options.artwork_brightness, 75);
    assert.equal(options.artwork_look, 'clean');
    assert.equal(nodes.find(el => el.tagName === 'output').textContent, '75%');
    assert.equal(changes, 2);
  } finally {
    state.catalog = previousCatalog;
    for (const [name, descriptor] of originals) {
      if (descriptor) Object.defineProperty(globalThis, name, descriptor);
      else delete globalThis[name];
    }
  }
});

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


test('Apple authorization failures keep only known reason codes, never SDK credentials', async () => {
  for (const field of ['name', 'reason', 'code']) {
    try {
      await authorizeToken({ authorize: async () => { throw {
        [field]: 'AUTHORIZATION_ERROR', message: 'secret-user-token', details: 'secret-developer-token',
      }; } });
      assert.fail('authorization should fail');
    } catch (error) {
      assert.equal(error.code, 'APPLE_AUTHORIZATION_ERROR');
      assert.match(musicFailureMessage('apple', error), /Apple.*authorization/i);
      assert.doesNotMatch(JSON.stringify(error) + musicFailureMessage('apple', error), /secret/);
    }
  }
  await assert.rejects(authorizeToken({ authorize: async () => { throw { name: 'secret-user-token' }; } }),
    error => error.code === 'APPLE_AUTHORIZATION_FAILED' && !JSON.stringify(error).includes('secret'));
});

test('Pi transport failures distinguish expired pairing from Apple consent failure', async () => {
  try {
    await musicRequest('a'.repeat(64), { action: 'authorize', user_token: 'secret' },
      async () => ({ ok: false, status: 401, json: async () => ({ error: 'secret' }) }));
    assert.fail('request should fail');
  } catch (error) {
    assert.equal(error.code, 'PI_HTTP_401');
    assert.match(musicFailureMessage('pi-request', error), /pair/i);
    assert.doesNotMatch(musicFailureMessage('pi-request', error), /subscription|secret/i);
  }
  assert.match(musicFailureMessage('pi-request', new Error('secret')), /Pi/);
  assert.match(musicFailureMessage('pi-verify', null, { state: 'reconnect' }), /verify/i);
  assert.doesNotMatch(musicFailureMessage('pi-verify', null, { error: 'secret' }), /secret/);
});

test('browser policy diagnostics omit URLs and ignore report-only or unrelated violations', () => {
  const event = { disposition: 'enforce', effectiveDirective: 'connect-src',
    blockedURI: 'https://api.music.apple.com/v1/me/storefront?token=secret' };
  const failure = musicPolicyFailure(event);
  assert.equal(failure.code, 'APPLE_CONNECT_BLOCKED');
  assert.match(musicFailureMessage('apple', failure), /browser.*block/i);
  assert.doesNotMatch(JSON.stringify(failure), /secret|storefront/);
  assert.equal(musicPolicyFailure({ ...event, disposition: 'report' }), null);
  assert.equal(musicPolicyFailure({ ...event, effectiveDirective: 'style-src-elem' }), null);
  for (const url of ['https://api.music.apple.com.evil.test/secret', 'https://evil.test/secret', 'data:secret']) {
    assert.equal(musicPolicyFailure({ ...event, blockedURI: url }), null);
  }
});

test('connection page distinguishes an Apple rejection from a Pi rejection after approval', async () => {
  for (const [scenario, expected] of [
    ['apple', /\[APPLE_AUTHORIZATION_ERROR\]/], ['pi', /\[PI_HTTP_401\]/],
  ]) {
    class Control extends EventTarget {
      hidden = true;
      disabled = true;
      textContent = '';
      classList = { toggle() {} };
    }
    const controls = new Map();
    const document = new EventTarget();
    document.getElementById = id => {
      if (!controls.has(id)) controls.set(id, new Control());
      return controls.get(id);
    };
    const window = new EventTarget();
    const origin = 'https://matrix.example';
    const peer = { postMessage() {} };
    window.opener = peer;
    const sdk = {
      _createPlayerControllerOptions: () => ({ storekit: { persist: 'none' } }),
      authorize() {
        if (scenario === 'apple') return Promise.reject({ name: 'AUTHORIZATION_ERROR', message: 'secret' });
        return Promise.resolve('secret-user-token');
      },
    };
    window.MusicKit = { configure: async () => {}, getInstance: () => sdk };
    const actions = [];
    const globals = {
      document, window, location: { origin },
      fetch: async (_url, init) => {
        const { action } = JSON.parse(init.body);
        actions.push(action);
        return action === 'developer_token'
          ? { ok: true, json: async () => ({ developer_token: 'secret-developer-token' }) }
          : { ok: false, status: 401 };
      },
    };
    const originals = Object.entries(globals).map(([name, value]) => {
      const original = Object.getOwnPropertyDescriptor(globalThis, name);
      Object.defineProperty(globalThis, name, { value, configurable: true });
      return [name, original];
    });
    try {
      await import(`./web/music-connect.js?flow-test=${scenario}`);
      const event = new Event('message');
      Object.assign(event, { source: peer, origin, data: { type: 'desk-matrix-music-pair', key: 'a'.repeat(64) } });
      window.dispatchEvent(event);
      await new Promise(resolve => setImmediate(resolve));
      const button = document.getElementById('music-authorize');
      assert.equal(button.disabled, false);
      button.dispatchEvent(new Event('click'));
      await new Promise(resolve => setImmediate(resolve));
      const status = document.getElementById('music-auth-status').textContent;
      assert.match(status, expected);
      assert.doesNotMatch(status, /secret/);
      assert.equal(document.getElementById('music-auth-retry').hidden, false);
      assert.deepEqual(actions, scenario === 'apple' ? ['developer_token'] : ['developer_token', 'authorize']);
    } finally {
      window.dispatchEvent(new Event('pagehide'));
      for (const [name, original] of originals) {
        if (original) Object.defineProperty(globalThis, name, original);
        else delete globalThis[name];
      }
    }
  }
});


test('developer rejection during Pi verification does not ask to reconnect the subscriber', () => {
  const message = musicFailureMessage('pi-verify', null, {
    state: 'error', last_error_http_status: 401, error: 'secret',
  });
  assert.match(message, /developer/i);
  assert.match(message, /\[PI_DEVELOPER_REJECTED\]/);
  assert.doesNotMatch(message, /secret|expired/i);
});


test('diagnostics distinguish recovered retries from failed and manual checks', async () => {
  const { diagnosticResult, diagnosticSummary } = await import('./web/view-music-diagnostics.js');
  const recovered = { source: 'automatic', result: 'success', attempts: [{ status: 401 }, { status: 200 }] };
  const failed = { source: 'automatic', result: 'failed', attempts: [{ status: 401 }] };
  assert.equal(diagnosticResult(recovered), 'Recovered');
  assert.equal(diagnosticResult(failed), 'HTTP 401');
  assert.equal(diagnosticResult({ result: 'failed', attempts: [{ error: 'timeout' }] }), 'Timed out');
  assert.equal(diagnosticResult({ result: 'success', attempts: [{ status: 200 }] }), 'OK');
  assert.equal(diagnosticSummary({ records: [recovered, failed] }), '2 recent checks · 1 successful · 1 failed');
});


test('diagnostics do not describe a failed response body as a healthy HTTP result', async () => {
  const { diagnosticResult } = await import('./web/view-music-diagnostics.js');
  assert.equal(diagnosticResult({ result: 'failed', error: 'invalid_response', attempts: [{ status: 200 }] }), 'Invalid response');
  assert.equal(diagnosticResult({ result: 'failed', attempts: [{ status: 200, error: 'timeout' }] }), 'Timed out');
  assert.equal(diagnosticResult({ result: 'failed', error: 'signing', attempts: [] }), 'Signing failed');
});

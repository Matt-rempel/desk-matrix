import { authorizeToken, configureMusicKit, fromPeer, musicRequest, pairingKey, musicFailureMessage, musicPolicyFailure } from './music-auth.js';

const SDK_URL = 'https://js-cdn.music.apple.com/musickit/v3/musickit.js';
const LOAD_MS = 15000;
const origin = location.origin;
const opener = window.opener;
const status = document.getElementById('music-auth-status');
const authorize = document.getElementById('music-authorize');
const retry = document.getElementById('music-auth-retry');
const reset = document.getElementById('music-auth-reset');
const close = document.getElementById('music-close');
const returnLink = document.getElementById('music-auth-return');

let key = '';
let music = null;
let closed = false;
let pairingTimer;
let policyFailure = null;
function policyViolation(event) {
  policyFailure = musicPolicyFailure(event) || policyFailure;
}
document.addEventListener('securitypolicyviolation', policyViolation);
const activity = new AbortController();

function show(text, isError = false) {
  if (closed) return;
  status.textContent = text;
  status.classList.toggle('music-error', isError);
}

function readyToAuthorize() {
  authorize.disabled = false;
  show('Continue to let Apple Music share your listening history with Desk Matrix.');
}

function loadSDK(signal) {
  if (signal.aborted) return Promise.reject(new Error('MusicKit setup timed out.'));
  if (typeof window.MusicKit?.configure === 'function') return Promise.resolve(window.MusicKit);
  return new Promise((resolve, reject) => {
    const script = document.createElement('script');
    script.src = SDK_URL;
    script.async = true;
    function finish(sdk) {
      document.removeEventListener('musickitloaded', ready);
      signal.removeEventListener('abort', failed);
      script.removeEventListener('load', ready);
      script.removeEventListener('error', failed);
      if (sdk) resolve(sdk);
      else {
        script.remove();
        reject(new Error('MusicKit could not load.'));
      }
    }
    function ready() {
      if (typeof window.MusicKit?.configure === 'function') finish(window.MusicKit);
    }
    function failed() { finish(null); }
    document.addEventListener('musickitloaded', ready);
    script.addEventListener('load', ready);
    script.addEventListener('error', failed);
    signal.addEventListener('abort', failed, { once: true });
    document.head.append(script);
  });
}

function withDeadline(work, signal) {
  return new Promise((resolve, reject) => {
    const abort = () => reject(new Error('MusicKit setup timed out.'));
    if (signal.aborted) { abort(); return; }
    signal.addEventListener('abort', abort, { once: true });
    Promise.resolve().then(work).then(resolve, reject)
      .finally(() => signal.removeEventListener('abort', abort));
  });
}

async function prepare() {
  let developerToken = '';
  retry.hidden = true;
  policyFailure = null;
  authorize.disabled = true;
  show('Loading Apple Music…');
  const controller = new AbortController();
  const abort = () => controller.abort();
  const timer = setTimeout(abort, LOAD_MS);
  activity.signal.addEventListener('abort', abort, { once: true });
  try {
    const credentials = await musicRequest(key, { action: 'developer_token' }, fetch, controller.signal);
    developerToken = credentials?.developer_token;
    if (typeof developerToken !== 'string' || !developerToken.length) throw new Error('Missing developer token.');
    const sdk = await loadSDK(controller.signal);
    const instance = await withDeadline(() => configureMusicKit(sdk, developerToken), controller.signal);
    if (typeof instance?.authorize !== 'function') throw new Error('MusicKit unavailable.');
    if (closed) return;
    music = instance;
    if (instance.isAuthorized || instance.musicUserToken) {
      show('Apple Music found a previous authorization in this browser. Reset it to choose the account for this connection.');
      reset.hidden = false;
    } else {
      readyToAuthorize();
    }
  } catch (error) {
    if (!closed) {
      show(musicFailureMessage('setup', policyFailure || error), true);
      retry.hidden = false;
    }
  } finally {
    developerToken = '';
    clearTimeout(timer);
    activity.signal.removeEventListener('abort', abort);
  }
}

function receive(event) {
  if (!fromPeer(event, opener, origin, 'desk-matrix-music-pair')) return;
  key = pairingKey(event.data.key);
  if (!key) return;
  window.removeEventListener('message', receive);
  clearTimeout(pairingTimer);
  void prepare();
}

reset.addEventListener('click', async () => {
  if (closed || !music || reset.disabled) return;
  reset.disabled = true;
  try {
    await music.unauthorize();
    if (closed) return;
    if (music.isAuthorized || music.musicUserToken) throw new Error('Previous authorization is still active.');
    reset.hidden = true;
    readyToAuthorize();
    authorize.focus();
  } catch {
    show('Could not reset the previous Apple Music authorization. Try again.', true);
    reset.disabled = false;
  }
});

authorize.addEventListener('click', async () => {
  if (closed || !music || authorize.disabled) return;
  authorize.disabled = true;
  show('Waiting for Apple Music authorization…');
  let token = '';
  let stage = 'apple';
  let result = null;
  policyFailure = null;
  try {
    // authorize() starts synchronously from the click, including Apple’s popup.
    token = await authorizeToken(music);
    if (closed) return;
    show('Verifying the connection on the Pi…');
    stage = 'pi-request';
    result = await musicRequest(key, { action: 'authorize', user_token: token }, fetch, activity.signal);
    if (closed) return;
    stage = 'pi-verify';
    if (!result?.connected || !['ready', 'empty'].includes(result.state) || result.error) {
      throw new Error('The account could not be verified.');
    }
    key = '';
    music = null;
    show('Apple Music connected. You can close this tab.');
    opener.postMessage({ type: 'desk-matrix-music-connected' }, origin);
  } catch (error) {
    if (!closed) {
      music = null;
      show(musicFailureMessage(stage, stage === 'apple' && policyFailure ? policyFailure : error, result), true);
      retry.hidden = false;
    }
  } finally {
    token = '';
  }
});

retry.addEventListener('click', () => {
  if (key && !closed) location.reload();
});
close.addEventListener('click', () => window.close());

function cleanup() {
  closed = true;
  key = '';
  music = null;
  activity.abort();
  clearTimeout(pairingTimer);
  window.removeEventListener('message', receive);
  document.removeEventListener('securitypolicyviolation', policyViolation);
}

window.addEventListener('pagehide', cleanup, { once: true });
window.addEventListener('pageshow', (event) => {
  if (event.persisted) location.reload();
});

window.addEventListener('message', receive);
pairingTimer = setTimeout(() => {
  window.removeEventListener('message', receive);
  show('Open the connection tab from Music in your paired Desk Matrix settings.', true);
  returnLink.hidden = false;
}, 5000);
if (opener) opener.postMessage({ type: 'desk-matrix-music-ready' }, origin);

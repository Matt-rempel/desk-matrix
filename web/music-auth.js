// Shared checks for the isolated Apple Music authorization window.
export function fromPeer(event, peer, origin, type) {
  return !!peer && event.source === peer && event.origin === origin && event.data?.type === type;
}

export function pairingKey(value) {
  return typeof value === 'string' && /^[0-9a-f]{64}$/i.test(value) ? value : '';
}

export async function configureMusicKit(sdk, developerToken) {
  const persist = 'none';
  await sdk.configure({ developerToken, persist, app: { name: 'Desk Matrix', build: '1.0' } });
  const music = sdk.getInstance();
  // MusicKit v3 only writes StoreKit credentials in its cookie and localstorage modes.
  // Verify the effective mode because the CDN SDK could change its undocumented option.
  const storekit = music?._createPlayerControllerOptions?.()?.storekit;
  if (storekit?.persist !== persist) throw new Error('MusicKit could not confirm memory-only storage.');
  return music;
}

export async function authorizeToken(music) {
  try {
    const result = await music.authorize();
    if (typeof result === 'string' && result.trim()) return result.trim();
    const token = music.musicUserToken;
    if (typeof token === 'string' && token.trim()) return token.trim();
  } catch (error) {
    // Never retain arbitrary SDK errors: their messages/details can contain tokens.
    const known = ['AUTHORIZATION_ERROR', 'SUBSCRIPTION_ERROR', 'USER_INTERACTION_REQUIRED',
      'ACCESS_DENIED', 'NETWORK_ERROR', 'SERVICE_UNAVAILABLE'];
    const reason = known.find(code => [error?.name, error?.reason, error?.code].includes(code));
    throw connectionError('Apple Music authorization failed.',
      reason ? `APPLE_${reason}` : 'APPLE_AUTHORIZATION_FAILED');
  }
  throw connectionError('Apple Music authorization failed.', 'APPLE_NO_USER_TOKEN');
}

export async function musicRequest(key, body, fetchRequest = fetch, signal) {
  try {
    const response = await fetchRequest('/api/music', {
      method: 'POST',
      cache: 'no-store',
      mode: 'same-origin',
      redirect: 'error',
      signal,
      headers: { 'X-Flightboard-Key': key, 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
    });
    if (response.ok) return await response.json();
    const code = [400, 401, 403, 429, 500, 503].includes(response.status)
      ? `PI_HTTP_${response.status}` : 'PI_REQUEST_FAILED';
    throw connectionError('Apple Music request failed.', code);
  } catch (error) {
    if (error instanceof MusicConnectionError) throw error;
    // Neither fetch errors nor server response bodies are safe to display.
    throw connectionError('Apple Music request failed.', 'PI_REQUEST_FAILED');
  }
}

export function appleMusicURL(value) {
  if (typeof value !== 'string') return '';
  try {
    const url = new URL(value);
    if (url.origin === 'https://music.apple.com' && !url.username && !url.password) return url.href;
  } catch { /* Ignore malformed links. */ }
  return '';
}


class MusicConnectionError extends Error {
  constructor(message, code) { super(message); this.code = code; }
}

function connectionError(message, code) { return new MusicConnectionError(message, code); }

// Only fixed, non-secret diagnostics may leave the authorization flow.
export function musicPolicyFailure(event) {
  if (event?.disposition !== 'enforce') return null;
  const directives = {
    'connect-src': 'APPLE_CONNECT_BLOCKED',
    'form-action': 'APPLE_FORM_BLOCKED',
    'frame-src': 'APPLE_FRAME_BLOCKED',
    'script-src': 'APPLE_SCRIPT_BLOCKED',
    'script-src-elem': 'APPLE_SCRIPT_BLOCKED',
  };
  const code = directives[event.effectiveDirective];
  if (!code) return null;
  try {
    const url = new URL(event.blockedURI);
    if (url.protocol !== 'https:' || !url.hostname.endsWith('.apple.com')) return null;
  } catch { return null; }
  return { code };
}

export function musicFailureMessage(stage, error, result) {
  const messages = {
    APPLE_CONNECT_BLOCKED: 'The browser blocked a request needed by Apple Music.',
    APPLE_FORM_BLOCKED: 'The browser blocked Apple Music’s sign-in form.',
    APPLE_FRAME_BLOCKED: 'The browser blocked Apple Music’s sign-in window.',
    APPLE_SCRIPT_BLOCKED: 'The browser blocked the Apple Music sign-in script.',
    APPLE_AUTHORIZATION_ERROR: 'Apple did not complete authorization after sign-in. Try Safari on your Mac. If it repeats, check that your Media ID has MusicKit enabled.',
    APPLE_SUBSCRIPTION_ERROR: 'Apple could not verify an active Apple Music subscription for this account.',
    APPLE_USER_INTERACTION_REQUIRED: 'Apple needs another sign-in action. Retry and keep the Apple window open until it finishes.',
    APPLE_ACCESS_DENIED: 'Apple Music authorization was declined. Retry if you want to allow access.',
    APPLE_NETWORK_ERROR: 'Apple Music authorization could not reach Apple. Check the connection and retry.',
    APPLE_SERVICE_UNAVAILABLE: 'Apple Music authorization is temporarily unavailable. Try again later.',
    APPLE_NO_USER_TOKEN: 'Apple finished sign-in without returning an account authorization. Try Safari on your Mac.',
    APPLE_AUTHORIZATION_FAILED: 'Apple Music sign-in did not complete. Retry in Safari, allowing the Apple window to finish.',
    PI_HTTP_400: 'The Pi could not accept the connection request. Refresh Music settings and reconnect.',
    PI_HTTP_500: 'The Pi could not finish the Apple Music request. Check Music settings and retry.',
    PI_HTTP_503: 'The Pi’s Apple Music connection service is temporarily unavailable. Try again shortly.',
    APPLE_SETUP_FAILED: 'Could not prepare Apple Music. Check the developer credentials and try again.',
    PI_HTTP_401: 'The Pi no longer recognizes this browser’s pairing. Close this tab, pair the settings page again, then reconnect.',
    PI_HTTP_403: 'The Pi rejected this connection request. Open Music settings at the Pi’s HTTPS address and reconnect.',
    PI_HTTP_429: 'The Pi is limiting connection attempts. Wait before retrying.',
  };
  let code = Object.hasOwn(messages, error?.code) ? error.code : '';
  if (!code && stage === 'pi-verify' && result?.last_error_http_status === 401) {
    return 'Apple rejected the app’s developer credentials, not an account expiry. Check the MusicKit key setup in Music settings. [PI_DEVELOPER_REJECTED]';
  }
  if (!code && stage === 'pi-verify') {
    code = result?.state === 'reconnect' ? 'PI_ACCOUNT_REJECTED' : 'PI_HISTORY_CHECK_FAILED';
    const text = code === 'PI_ACCOUNT_REJECTED'
      ? 'Apple sign-in completed, but the Pi could not verify the account. Check the account subscription and MusicKit credentials, then reconnect.'
      : 'Apple sign-in completed, but the Pi could not read listening history. Check Music settings on the main tab and retry.';
    return `${text} [${code}]`;
  }
  if (!code) {
    code = stage === 'apple' ? 'APPLE_AUTHORIZATION_FAILED'
      : stage === 'setup' ? 'APPLE_SETUP_FAILED' : 'PI_REQUEST_FAILED';
  }
  const text = messages[code] || 'Could not reach the Pi to finish connecting Apple Music. Check the Pi connection and retry.';
  return `${text} [${code}]`;
}

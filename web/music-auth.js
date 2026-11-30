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
  } catch { /* SDK errors can contain credentials. */ }
  throw new Error('Apple Music authorization failed.');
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
  } catch { /* Never propagate errors from authorization requests. */ }
  throw new Error('Apple Music request failed.');
}

export function appleMusicURL(value) {
  if (typeof value !== 'string') return '';
  try {
    const url = new URL(value);
    if (url.origin === 'https://music.apple.com' && !url.username && !url.password) return url.href;
  } catch { /* Ignore malformed links. */ }
  return '';
}

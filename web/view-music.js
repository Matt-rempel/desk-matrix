import { getKey, request } from './api.js';
import { appleMusicURL, fromPeer } from './music-auth.js';
import { mountMusicDiagnostics } from './view-music-diagnostics.js';
import { busy, confirmSheet, h, header, messageLine } from './ui.js';

const MUSIC_API = '/api/music';
const POLL_MS = 10000;
const states = {
  not_configured: 'Setup required',
  not_connected: 'Account not connected',
  ready: 'Connected',
  empty: 'Connected · No recent tracks',
  reconnect: 'Reconnect required',
  error: 'Temporarily unavailable',
};

function externalLink(href, label) {
  return h('a', { href, target: '_blank', rel: 'noopener noreferrer' }, label);
}

function field(input, label) {
  return h('div', { class: 'field' }, h('label', { class: 'field-label', for: input.id }, label), input);
}

function recentTrack(track) {
  const url = appleMusicURL(track?.url);
  return h('div', { class: 'music-track' },
    h('h3', { class: 'eyebrow' }, 'Recently played'),
    h('div', { class: 'row-title' }, track.title || 'Unknown track'),
    track.artist && h('div', { class: 'row-detail' }, track.artist),
    track.album && h('div', { class: 'row-detail' }, track.album),
    url && externalLink(url, 'Open in Apple Music'));
}

export function renderMusicStatus(summary, data, failed) {
  const lastChecked = data?.last_checked && new Date(data.last_checked);
  summary.replaceChildren(...[
    h('p', { class: 'music-state' }, states[data?.state] || 'Connection status unavailable'),
    data?.message && data.state !== 'ready' ? h('p', { class: 'card-note' }, data.message) : null,
    data?.error && h('p', { class: 'card-note music-error' }, data.error),
    failed && h('p', { class: 'card-note music-error' }, 'Could not refresh status. Check that the Pi is reachable.'),
    data?.state === 'error' && data.track && h('p', { class: 'card-note' }, 'Showing the last track Desk Matrix received.'),
    data?.track && recentTrack(data.track),
    h('p', { class: 'card-note' }, 'Last checked · ',
      lastChecked && Number.isFinite(lastChecked.getTime())
        ? h('time', { datetime: lastChecked.toISOString() }, lastChecked.toLocaleString())
        : 'No successful check yet'),
  ].filter(Boolean));
}

export function render(root) {
  root.classList.add('music-page');
  const msg = messageLine();
  const summary = h('div', { class: 'music-summary', role: 'status', 'aria-live': 'polite' }, 'Checking connection…');
  const account = h('section', { class: 'card card-pad music-setup', 'aria-labelledby': 'music-account' });
  const connect = h('button', { type: 'button', class: 'btn btn-primary', hidden: true }, 'Connect Apple Music');
  const check = h('button', { type: 'button', class: 'btn btn-secondary', hidden: true }, 'Test connection');
  const disconnect = h('button', { type: 'button', class: 'btn btn-danger-outline', hidden: true }, 'Disconnect');
  const fields = ['team', 'key'].map((name) => h('input', {
    id: `music-${name}-id`, type: 'text', class: 'input', required: true,
    maxlength: 10, pattern: '[A-Za-z0-9]{10}', autocapitalize: 'characters',
    spellcheck: 'false', autocomplete: 'off',
  }));
  const [teamId, keyId] = fields;
  const file = h('input', { id: 'music-private-key', type: 'file', class: 'input music-key-file', accept: '.p8', required: true });
  const save = h('button', { type: 'submit', class: 'btn btn-primary' }, 'Save developer credentials');
  const form = h('form', { class: 'music-setup', method: 'post', autocomplete: 'off' },
    h('p', { class: 'card-note' }, 'Create a Media ID and a MusicKit-enabled private key with your Apple Developer Program account. ',
      externalLink('https://developer.apple.com/help/account/capabilities/create-a-media-identifier-and-private-key', 'Apple Developer setup')),
    h('div', { class: 'field-pair' }, field(teamId, 'Team ID'), field(keyId, 'Key ID')),
    field(file, 'MusicKit private key (.p8)'),
    h('p', { class: 'card-note' }, 'The Pi stores the signing key. Replacing credentials requires reconnecting Apple Music.'),
    save);
  const setupTitle = h('summary', { class: 'row-title' }, 'Developer credentials');
  const setup = h('details', { class: 'music-developer', open: true }, setupTitle, form);

  root.append(header({ back: '#/device', backLabel: 'Back to device', title: 'Music' }),
    h('p', { class: 'intro' }, 'Show recently played Apple Music tracks and album artwork on Desk Matrix. Listening history can take time to update.'),
    account);
  account.append(h('h2', { id: 'music-account', class: 'row-title' }, 'Apple Music'), summary,
    h('div', { class: 'btn-row music-actions' }, connect, check, disconnect), setup, msg);
  root.append(h('section', { class: 'card card-pad music-setup', 'aria-labelledby': 'music-history' },
    h('h2', { id: 'music-history', class: 'row-title' }, 'Listening History'),
    h('p', { class: 'card-note' }, 'Connect an account with an active Apple Music subscription and enable Use Listening History on each device.'),
    h('ul', { class: 'music-history-list' },
      h('li', null, 'iPhone · Settings → Apps → Music → Use Listening History'),
      h('li', null, 'Mac · Music → Settings → General → Use Listening History')),
    externalLink('https://support.apple.com/en-us/109356', 'Apple’s Listening History guide')));

  let closed = false;
  let posting = false;
  let data = null;
  let refreshFailed = false;
  let polling = null;
  let popup = null;
  let popupWatch;
  const disposeDiagnostics = mountMusicDiagnostics(root, () => { void refresh(); });

  function controls() {
    connect.hidden = !data?.configured || (data.connected && data.state !== 'reconnect');
    connect.textContent = data?.state === 'reconnect' ? 'Reconnect Apple Music' : 'Connect Apple Music';
    connect.disabled = posting;
    check.hidden = !data?.connected;
    check.disabled = posting || !!popup;
    disconnect.hidden = !data?.configured;
    disconnect.disabled = posting || !!popup;
    save.disabled = posting || !!popup;
    for (const input of [...fields, file]) input.disabled = posting || !!popup;
  }

  function showData(next, failed = false) {
    if (closed || (!next && !failed)) return;
    if (next && JSON.stringify(data) === JSON.stringify(next) && refreshFailed === failed) return;
    const wasConfigured = data?.configured;
    if (next) data = next;
    refreshFailed = failed;
    if (data && wasConfigured !== data.configured) setup.open = !data.configured;
    setupTitle.textContent = data?.configured ? 'Replace developer credentials' : 'Developer credentials';
    renderMusicStatus(summary, data, failed);
    controls();
  }

  async function refresh() {
    if (closed || posting || polling) return;
    const controller = new AbortController();
    polling = controller;
    try {
      const next = await request(MUSIC_API, { signal: controller.signal });
      if (polling === controller) showData(next);
    } catch {
      if (polling === controller) showData(null, true);
    } finally {
      if (polling === controller) polling = null;
    }
  }

  async function run(button, label, work, onSuccess, onError) {
    if (closed || posting || popup) return;
    polling?.abort();
    polling = null;
    posting = true;
    busy(button, true, label);
    controls();
    msg.show('');
    try {
      const next = await work();
      if (!closed) {
        showData(next);
        onSuccess(next);
      }
    } catch {
      if (!closed) msg.show(onError, 'error');
    } finally {
      posting = false;
      if (!closed) {
        busy(button, false);
        controls();
      }
    }
  }

  form.addEventListener('submit', (event) => {
    event.preventDefault();
    void run(save, 'Saving…', async () => {
      let privateKey = '';
      try {
        const selected = file.files[0];
        if (!selected || selected.size > 16384) throw new Error('Invalid key file');
        privateKey = await selected.text();
        if (closed) return null;
        return await request(MUSIC_API, { method: 'POST', body: {
          action: 'configure', team_id: teamId.value.toUpperCase(), key_id: keyId.value.toUpperCase(), private_key: privateKey,
        } });
      } finally {
        privateKey = '';
        file.value = '';
      }
    }, () => {
      form.reset();
      setup.open = false;
      msg.show('Developer credentials saved.');
      if (!connect.hidden) connect.focus();
      else check.focus();
    }, 'Could not save developer credentials. Verify the Team ID, Key ID and MusicKit .p8 file, then select the file again.');
  });

  check.addEventListener('click', () => {
    void run(check, 'Checking…', () => request(MUSIC_API, { method: 'POST', body: { action: 'check' } }),
      (next) => {
        const ok = ['ready', 'empty'].includes(next.state);
        msg.show(ok ? 'Connection checked.' : next.message, ok ? 'ok' : 'error');
      }, 'Could not test Apple Music. Check that the Pi is reachable and try again.');
  });

  disconnect.addEventListener('click', async () => {
    if (!await confirmSheet({
      title: 'Disconnect Apple Music?',
      text: 'This removes the account, developer credentials and cached listening history from the Pi. You will need your MusicKit key to set up Apple Music again.',
      confirmLabel: 'Disconnect',
    })) return;
    void run(disconnect, 'Disconnecting…',
      () => request(MUSIC_API, { method: 'POST', body: { action: 'disconnect' } }),
      () => { form.reset(); msg.show('Apple Music disconnected.'); teamId.focus(); },
      'Could not disconnect Apple Music. Check that the Pi is reachable and try again.');
  });

  function releasePopup() {
    clearInterval(popupWatch);
    popup = null;
    controls();
  }

  connect.addEventListener('click', () => {
    if (location.protocol !== 'https:') {
      msg.show('Open the HTTPS address for Desk Matrix to connect Apple Music.', 'error');
      return;
    }
    if (popup && !popup.closed) {
      popup.focus();
      return;
    }
    clearInterval(popupWatch);
    popup = window.open('/music-connect.html', '_blank');
    if (!popup) {
      msg.show('The authorization tab was blocked. Allow pop-ups for Desk Matrix and try again.', 'error');
      return;
    }
    controls();
    msg.show('Continue in the Apple Music connection tab.');
    popupWatch = setInterval(() => {
      if (popup.closed) {
        releasePopup();
        msg.show('');
        void refresh();
      }
    }, 1000);
  });

  function receive(event) {
    if (fromPeer(event, popup, location.origin, 'desk-matrix-music-ready')) {
      popup.postMessage({ type: 'desk-matrix-music-pair', key: getKey() }, location.origin);
    } else if (fromPeer(event, popup, location.origin, 'desk-matrix-music-connected')) {
      releasePopup();
      msg.show('Apple Music connected.');
      polling?.abort();
      polling = null;
      void refresh();
    }
  }
  window.addEventListener('message', receive);
  void refresh();
  const timer = setInterval(refresh, POLL_MS);

  return () => {
    closed = true;
    disposeDiagnostics();
    polling?.abort();
    polling = null;
    clearInterval(timer);
    clearInterval(popupWatch);
    window.removeEventListener('message', receive);
    popup?.close();
    popup = null;
    form.reset();
  };
}

import { request } from './api.js';
import { busy, h, messageLine, toggle } from './ui.js';

const errorLabels = { timeout: 'Timed out', network: 'Network error', invalid_response: 'Invalid response', signing: 'Signing failed' };
const sourceLabels = { automatic: 'Automatic', manual: 'Test connection', connect: 'Connect account', developer_test: 'Developer test' };

export function diagnosticResult(record) {
  const attempts = Array.isArray(record?.attempts) ? record.attempts : [];
  const last = attempts.at(-1);
  if (record?.result === 'success') return attempts.some(a => a.status === 401) ? 'Recovered' : 'OK';
  const error = errorLabels[record?.error] || errorLabels[last?.error];
  return error || (Number.isInteger(last?.status) ? `HTTP ${last.status}` : 'Failed');
}

export function diagnosticSummary(data) {
  const rows = Array.isArray(data?.records) ? data.records : [];
  const good = rows.filter(row => row.result === 'success').length;
  return `${rows.length} recent checks · ${good} successful · ${rows.length - good} failed`;
}

function localTime(value) {
  const date = new Date(value);
  return Number.isFinite(date.getTime()) ? date.toLocaleTimeString() : 'Unknown time';
}

function row(record, openIds) {
  const id = record.id || record.at;
  const result = diagnosticResult(record);
  const attempts = record.attempts || [];
  const entry = h('details', { class: 'music-log-entry', open: openIds.has(id), dataset: { record: id } },
    h('summary', null,
      h('span', { class: 'music-log-time' }, localTime(record.at)),
      h('span', null, sourceLabels[record.source] || 'Check'),
      h('span', { class: record.result === 'success' ? 'music-log-ok' : 'music-error' }, result)),
    h('div', { class: 'music-log-detail' },
      h('p', { class: 'card-note' }, `${attempts.length} attempt${attempts.length === 1 ? '' : 's'} · ${((record.duration_ms || 0) / 1000).toFixed(2)} s · ${record.runtime || 'Unknown runtime'} · Python ${record.python_version || 'unknown'}`),
      ...attempts.map((attempt, index) => h('div', { class: 'music-log-attempt' },
        h('p', null, `Attempt ${index + 1}: ${attempt.status ? `HTTP ${attempt.status}` : 'No response'}${errorLabels[attempt.error] ? ` · ${errorLabels[attempt.error]}` : ''} · ${attempt.duration_ms || 0} ms`),
        attempt.apple_request_id && h('p', { class: 'card-note' }, 'Apple request ID: ', h('code', null, attempt.apple_request_id)),
        Number.isFinite(attempt.server_clock_delta_s) && h('p', { class: 'card-note' }, `Clock difference from Apple: ${attempt.server_clock_delta_s} s`))),
      record.token_fingerprint && h('p', { class: 'card-note' }, `Token fingerprint: ${record.token_fingerprint} · age ${record.token_age_s ?? '?'} s · lifetime ${record.token_lifetime_s ?? '?'} s`),
      record.credential_fingerprint && h('p', { class: 'card-note' }, `Credential fingerprint: ${record.credential_fingerprint}`)));
  return entry;
}

export function mountMusicDiagnostics(root, onStatus = () => {}) {
  const details = h('details', { class: 'card card-pad music-diagnostics' },
    h('summary', { class: 'row-title' }, 'Connection diagnostics'));
  const body = h('div', { class: 'music-diagnostics-body' });
  const summary = h('p', { class: 'card-note', role: 'status' }, 'Open to load recent checks.');
  const waiting = h('p', { class: 'card-note' });
  const list = h('div', { class: 'music-log', 'aria-label': 'Recent music requests' });
  const msg = messageLine();
  const refreshButton = h('button', { type: 'button', class: 'btn btn-secondary' }, 'Refresh log');
  const probe = h('button', { type: 'button', class: 'btn btn-secondary' }, 'Test developer token');
  const download = h('button', { type: 'button', class: 'btn btn-secondary' }, 'Download log');
  const clear = h('button', { type: 'button', class: 'btn btn-secondary' }, 'Clear log');
  let data = null;
  let posting = false;
  let refreshing = false;
  let closed = false;
  const activity = new AbortController();
  const recording = toggle({ label: 'Record requests', pressed: true,
    onChange: value => { void action(recording, '', { action: 'logging', enabled: value }); } });
  const buttons = [refreshButton, probe, download, clear, recording];
  function controls() {
    for (const button of buttons) button.disabled = posting;
    probe.disabled = posting || !data?.configured;
    download.disabled = posting || !data?.records?.length;
    clear.disabled = posting || !data?.records?.length;
  }
  function show(next) {
    if (closed) return;
    data = next;
    recording.setAttribute('aria-pressed', String(next.enabled));
    summary.textContent = diagnosticSummary(next);
    const seconds = Math.max(0, Math.round(next.retry_in_s || 0));
    waiting.textContent = next.waiting_for === 'rate_limit'
      ? `Waiting for Apple’s rate limit: retry in ${seconds} s.`
      : next.waiting_for === 'error_backoff'
        ? `Waiting after a failed request: automatic retry in ${seconds} s.`
        : `Automatic polling: every ${next.poll_interval_s || 5} seconds while a music screen is active.`;
    const openIds = new Set([...list.querySelectorAll('details[open]')].map(entry => entry.dataset.record));
    const rows = next.records || [];
    list.replaceChildren(...(rows.length ? rows.slice(0, 50).map(record => row(record, openIds))
      : [h('p', { class: 'card-note' }, 'No recorded requests yet. Leave a music screen active or run a test.')]));
    controls();
  }
  async function refresh() {
    if (closed || posting || refreshing) return;
    refreshing = true;
    try {
      const next = await request('/api/music/diagnostics', { signal: activity.signal });
      if (!posting) show(next);
    } catch {
      if (!closed) msg.show('Could not load the request log. Check the Pi connection.', 'error');
    } finally { refreshing = false; }
  }
  async function action(button, label, command) {
    if (closed || posting) return;
    posting = true;
    if (label) busy(button, true, label);
    controls();
    msg.show('');
    let failed = false;
    try {
      const next = await request('/api/music', { method: 'POST', body: command, signal: activity.signal });
      show(next);
      if (!closed && next.probe) {
        msg.show(next.probe.ok ? 'Apple accepted the developer token. This test does not read listening history.'
          : next.probe.error === 'rate_limit_wait' ? 'Waiting for Apple’s rate limit before another test.'
            : `Developer test failed${next.probe.status ? `: HTTP ${next.probe.status}` : ''}. Expand the latest check for details.`,
        next.probe.ok ? 'ok' : 'error');
        onStatus();
      }
    } catch {
      failed = true;
      if (!closed) msg.show('Could not complete this diagnostic action. Try refreshing the log.', 'error');
    } finally {
      posting = false;
      if (label) busy(button, false);
      if (!closed) {
        recording.setAttribute('aria-pressed', String(data?.enabled ?? true));
        controls();
        if (failed) void refresh();
      }
    }
  }
  refreshButton.addEventListener('click', () => { void refresh(); });
  probe.addEventListener('click', () => { void action(probe, 'Testing…', { action: 'probe_developer' }); });
  clear.addEventListener('click', () => { void action(clear, 'Clearing…', { action: 'clear_log' }); });
  download.addEventListener('click', () => {
    if (!data || posting) return;
    const url = URL.createObjectURL(new Blob([JSON.stringify(data, null, 2)], { type: 'application/json' }));
    const link = h('a', { href: url, download: 'desk-matrix-music-log.json' });
    link.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  });
  body.append(h('p', { class: 'card-note' }, 'Automatic and manual checks use the same request code. Test connection skips the retry wait; automatic checks wait until they are due.'),
    h('div', { class: 'row' }, h('div', { class: 'row-text' }, h('div', { class: 'row-title' }, 'Record requests'),
      h('div', { class: 'row-detail' }, 'Bounded logs, without keys, tokens or song details.')), recording),
    waiting, summary, h('div', { class: 'music-debug-actions' }, refreshButton, probe, download, clear), msg, list,
    h('p', { class: 'card-note' }, 'Showing up to 50 checks here. Download includes up to 200 checks. Fingerprints identify credentials without exposing them.'));
  details.append(body);
  details.addEventListener('toggle', () => { if (details.open) void refresh(); });
  root.append(details);
  controls();
  const timer = setInterval(() => { if (details.open) void refresh(); }, 5000);
  return () => { closed = true; clearInterval(timer); activity.abort(); };
}

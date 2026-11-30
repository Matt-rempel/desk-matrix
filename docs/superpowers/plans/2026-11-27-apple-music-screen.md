# Apple Music Screen Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [x]`) syntax for tracking.

**Goal:** Add a secure Apple Music connection and a truthful Recently played screen with 32×32 artwork and scrolling details.

**Architecture:** A restricted on-Pi MusicKit credential store signs developer tokens and polls account history independently of the browser. Background providers publish sanitized metadata and processed pixels to the existing shared renderer; a separate connection page hosts Apple's SDK without relaxing the main app policy.

**Tech Stack:** Python 3.11, cryptography for ES256, Pillow for bounded image decoding, existing standard-library HTTP server, vanilla JS and CSS, MusicKit JS v3.

**Spec:** `docs/superpowers/specs/2026-11-27-apple-music-screen-design.md` (approved for implementation by the owner on 2026-11-27).

## Global Constraints

- Native 64×32. Artwork x=0,y=0,w=32,h=32; metadata x=34,w=30.
- Cloud mode is **Recently played**, not verified **Now playing**.
- No fake progress bar, playback-start time, pause/stop detection or active audio-quality claims.
- No credentials in Git, status/preview/export payloads, logs or browser persistence.
- No network or image decoding on the display render thread.
- Python 3.11 compatibility; existing lineup/alerts and strict main-page CSP remain intact.

## Review Focus

- Token and image failures must never leak secrets or substitute fictional live music.
- Expired/revoked tokens require reconnect; retrying 429 honours backoff.
- Artwork redirects cannot reach arbitrary hosts, and images have byte/dimension limits.
- Disconnect must remove personal state and invalidate in-flight/reused provider data.
- Browser-closed operation and actual MusicKit popup behavior require owner credentials for final live verification.

### Task 1: Music service and bounded artwork

**Files:** Create `music.py`, `test_music.py`.

**Interfaces:** `Store(root)` with `status() -> dict`, `configure(data) -> dict`, `developer_token(origin=None) -> str`, `connect(user_token) -> dict`, `disconnect() -> dict`, `poll(force=False) -> dict`. Root is the app state directory; store internals are under root/music. Status is sanitized; track schema is pinned in the execution brief.

- [x] Write failing tests for parser truthfulness, ES256, credential permissions/redaction, connect/poll, backoff, disconnect, corrupt/oversized/untrusted artwork.
- [x] Run tests and verify feature-missing failures.
- [x] Implement history-only normalization, secure atomic persistence, bounded HTTPS fetches, caching and credential lifecycle.
- [x] Run focused tests and record checks.

### Task 2: Screen and provider integration

**Files:** Modify `catalog.py`, `blocks.py`, `providers.py`, `web_server.py`; create `test_music_screen.py`, `test_music_api.py`; extend provider tests as needed.

**Interfaces:** Catalog block `music`, template `music-album`, provider need `music`. `snapshot()['music']` uses `Store.status()` schema. Paired routes GET/POST `/api/music`; actions configure, authorize, check, disconnect, developer_token. Tokens are exposed only to the isolated authorized connection page.

- [x] Write failing tests for gallery registration, placeholders, geometry/clip, last-good/stale state, paired/origin-protected setup APIs, safe main CSP and dynamic preview updates.
- [x] Verify failures, then integrate the new source and compose existing pixel/text layers.
- [x] Verify actual snapshots, not static samples, drive live previews and the physical renderer.

### Task 3: Music setup and screen controls

**Files:** Create `web/view-music.js`, `web/music-connect.html`, `web/music-connect.js`; modify `web/app.js`, `web/view-device.js`, `web/view-customize.js`, `web/options.js` as needed; add focused JS checks.

- [x] Add Device → Music setup, developer key file input, connect/test/reconnect/disconnect, Listening History guidance and last-checked status.
- [x] Implement isolated MusicKit consent page with transient pairing via session-only handoff, deliberate popup interaction, paired token provisioning and precise CSP allowlists.
- [x] Add one music gallery entry and relevant appearance/setup controls with truthful labels and no fake transport controls.
- [x] Verify JS modules and mobile layout; credentials must not remain in DOM or persisted browser storage.

### Task 4: Packaging, review and verification

**Files:** Modify `install.sh`, `deploy-manifest.json`, `.gitignore`, `README.md`; create `docs/APPLE_MUSIC.md`.

- [x] Include runtime modules and dependencies for both system Python web service and venv display service.
- [x] Document MusicKit key creation and exact device setup, history limitations, reconnection and optional Mac helper exclusion.
- [x] Run full Python suite, JS suite, syntax checks and a local browser flow with fixture data.
- [x] Review the complete diff, fix material findings, commit only this feature.
- [x] Report live Apple authorization/panel testing accurately; owner credentials are not assumed available.

## Execution notes

- Feature branch: `feat/apple-music-screen`; existing proposal/research docs are part of this feature.
- The owner authorized implementation. Routine implementation choices and native execution proceed without another plan approval round.
- Live credentials are provisioned through the finished setup UI, never requested in chat.

## Completion evidence

2026-11-29: All six material review findings resolved and independent final review approved. Full Python suite: 331 passed. Web suite: 25 passed. Python 3.11 compilation, shell syntax and Git whitespace checks passed. Mobile browser fixture verified Music setup and album/details editor. Live Apple consent/history and physical panel readability remain unverified until owner credentials are entered. The Pi is reachable, both services active, and both image/signing dependencies are already present in system Python.

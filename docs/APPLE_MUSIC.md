# Apple Music: album artwork and recently played tracks

Desk Matrix shows a 32×32 album cover on the left and song details on the right
of the 64×32 panel. Audio continues on your iPhone or Mac; the Pi needs no speakers.

## Setup

1. Run `sh install.sh` on the Pi. It installs `python3-pil` and
   `python3-cryptography` for both system Python and the display environment,
   which uses `--system-site-packages`. A phone-only update does not install new
   system packages: rerun the installer once for this feature.
2. In your [Apple Developer account](https://developer.apple.com/account/), create
   a MusicKit-enabled Media identifier and its associated Media Services private
   key with MusicKit permissions. Download the `.p8` key, record its ten-character
   **Key ID** and your ten-character **Team ID**, and keep a safe copy. Follow
   [Apple's key instructions](https://developer.apple.com/help/account/capabilities/create-a-media-identifier-and-private-key/).
   An unrelated Apple service key is not interchangeable.
3. Open the Pi's **HTTPS** address in a paired browser. Choose
   **Device → Music → Open Music settings**, enter the IDs, select the `.p8` file,
   and save. Never paste the private key into chat or commit it to Git.
4. Tap **Connect Apple Music**, then **Continue with Apple Music** in the separate
   connection tab. Apple handles sign-in and consent. Allow pop-ups for the Pi's
   site if needed. If iPhone Home Screen mode switches to Safari, return to Music
   settings there and pair Safari if necessary. An active subscription is needed.
5. Enable **Use Listening History** on each listening device. On iPhone, look under
   Settings → Apps → Music; on Mac, Music → Settings → General. Use the same account
   for listening and connection. Check relevant Focus settings if history is missing.
6. Choose **New screen → Music → Recently played**, customize and save it, then add
   it to the lineup or use **Show now**. It does not automatically override NHL
   alerts or other screens.

The Pi verifies the account token before accepting it. Polling then runs without
an open browser. Actual consent and token provisioning on the owner's HTTPS origin
still need to be verified during first connection; offline tests cannot prove that.

## If account connection fails

The connection page reports the step that failed with a safe code in brackets.
It does not print Apple’s raw SDK errors, request URLs, private keys, or tokens.

- `APPLE_AUTHORIZATION_ERROR` / `APPLE_AUTHORIZATION_FAILED`: Apple’s sign-in
  flow did not return a usable account authorization. Retry in Safari on a Mac
  to compare with iPhone Safari. Confirm that the key is associated with a
  **Media ID with MusicKit enabled**; successful catalog requests alone do not
  establish that user authorization works. Apple has also received reports of
  [authorization failures after Allow](https://developer.apple.com/forums/thread/837028).
  That report does not by itself establish the cause on this device.
- `APPLE_*_BLOCKED`: this page received an enforced browser Content Security
  Policy violation for an Apple request during the failed step. Report the code;
  do not disable browser security protections or paste full authorization URLs.
- `PI_HTTP_401`: the settings browser needs pairing again. Close the connection
  tab, pair the main settings page, then retry.
- `PI_HTTP_403`: reopen settings at the Pi’s paired HTTPS address.
- `PI_DEVELOPER_REJECTED`: Apple rejected the app’s developer token (HTTP 401),
  rather than reporting expired subscriber consent. Check the MusicKit key setup.
- `PI_ACCOUNT_REJECTED`: Apple returned authorization, but the Pi could not verify
  it against the history API. Check the subscription and MusicKit setup.
- `PI_HISTORY_CHECK_FAILED` / `PI_REQUEST_FAILED` / other `PI_HTTP_*`: Apple
  authorization and the Pi’s request/verification are separate steps. Check the
  main Music settings status and whether the Pi is reachable before reconnecting.

The setup page must keep an origin-bearing referrer for Apple’s consent window.
The deployed `strict-origin-when-cross-origin` header supplies that for HTTPS;
adding `no-referrer` or `noreferrer` to the Apple popup can break its return path.

## Connection diagnostics and request log

Open **Device → Music → Connection diagnostics**. Recording starts automatically
with this version and can be paused. The section shows the current retry wait,
recent success/failure counts, and automatic, manual, account-connection and
**Test developer token** checks separately. Expand a row for each attempt’s HTTP
status, fixed error category, duration, Apple request UUID when available, clock
difference, Python runtime/version, and short one-way token/credential fingerprints.
The fingerprints help compare processes; they are not usable credentials.

**Test connection** calls the same history-fetch code as automatic polling but
skips the ordinary retry wait. A failed manual test keeps the existing automatic
retry deadline and failure count, so testing cannot postpone the next background
check. Account denial still requires reconnection, and rate-limit deadlines still
apply to all checks. A successful test resumes the normal five-second interval.
The separate **Test developer token** button checks Apple’s documented `/v1/test` endpoint
without sending the account token or changing successful history timestamps.
A rate limit from this test also pauses subsequent Apple requests.

**Refresh log** reads saved diagnostics without contacting Apple. **Download log**
saves the sanitized JSON locally. **Clear log** removes only diagnostics; it does
not disconnect the account. Recording can be paused before clearing if you want
it to stay empty while the display is active. The page shows up to 50 checks and
the download includes the most recent 200. Only actual checks are recorded;
ordinary waits and inactive-screen periods do not generate fake request entries.

Logs rotate between two files of at most 128 KiB each under the private music
state directory. Files use 0600 permissions inside the existing 0700 directory.
Both logging and export use an explicit field allowlist: no signing keys,
developer/user tokens, pairing credentials, request bodies/URLs, song names,
artwork, or raw exception/Apple error messages are retained. Disk errors in this
best-effort log do not interrupt music polling. Disconnect removes the logs and
recording preference together with the account’s other private state.

The paired endpoints are `GET /api/music/diagnostics` and existing-origin-checked
`POST /api/music` actions `logging` (boolean `enabled`), `clear_log`, and
`probe_developer`. The page refreshes diagnostics every five seconds only while
the section is open. These tools identify which requests fail; they do not by
themselves resolve intermittent rejection by Apple’s service.

## History, not live playback

Apple's [recently played tracks API](https://developer.apple.com/documentation/applemusicapi/get-v1-me-recent-played-tracks)
does not provide an account-wide live playback session. The Pi checks at most once
every five seconds while the player needs a music screen. Apple can delay history
updates independently. **Test connection** requests a fresh check but respects
rate-limit backoff. [Tuneshine describes the same limitation](https://links.tuneshine.rocks/help#apple-music).

- Last received artwork stays visible after music stops. No change does not
  establish pause/stop state; replaying a song may not change the history list.
- There is no guessed progress bar or playback-start timestamp. Duration is the
  total track length. **Last checked** means a successful history fetch.
- Missing connection/history/artwork have placeholders. Brief network failures
  retain the last good item with **STALE** on the panel and error details in settings.
- Account authorization rejected with HTTP 403 clears track data and requires
  reconnect. The message reports a rejection; it does not establish expiration.
- HTTP 401 indicates a developer-token authentication problem. It keeps an already
  connected account, artwork and track. A failed history check retries the same
  signed credentials after 0.5 seconds and, if needed, 1.5 seconds. This is at most
  three attempts sharing an eight-second request budget; no further request starts
  if the budget has elapsed. DNS resolution and socket operations can still extend
  actual elapsed time, so this is not a hard end-to-end deadline.
- A successful recovery clears the error and returns to normal five-second polling.
  If all attempts fail with 401, backoff is 30, 60, then at most 120 seconds, rather
  than up to sixteen minutes. Upgrading also releases an older long 401 wait on
  the first poll, while keeping rate-limit deadlines. HTTP 403 is not retried;
  HTTP 429 is not retried and
  Retry-After takes precedence, including when returned during recovery. Other
  failure backoff is unchanged.
- Each history check signs a fresh one-hour developer token;
  that token lifetime does not require hourly account sign-in. See
  [Apple’s response-code definitions](https://developer.apple.com/documentation/applemusicapi/handling-requests-and-responses).
- Status includes `last_error_http_status` (a numeric status or null), cleared after
  a successful check. It does not include Apple response bodies or credentials.
- **Disconnect** removes developer credentials, account token, and personal
  artwork/history caches from the Pi. It does not cancel your subscription.

A future Mac helper could supply the local Music app's actual playback position
and pause state. It is not part of this version and would not observe independent
iPhone playback. Lyrics availability does not provide lyric text, and catalog
audio variants do not establish the currently playing output format.

## Appearance

Two black gutter columns separate artwork from the 30-pixel text column. In
**Customize → Apple Music**, compare three **Artwork look** treatments:

- **Original**: the existing cover pixels, unchanged. The default for existing and
  new screens, so you always have a reference.
- **Clean blacks**: switches pixels with every channel at or below 8/255 fully
  off, then gently remaps the remaining range. Start here for faintly lit black
  backgrounds.
- **Deep contrast**: raises that cutoff to 16/255 and darkens shadows further.
  This may lose subtle photographic detail.

**Artwork brightness** (25–100%) dims only the cover. Start with Clean blacks at
100%; compare 75% if bright areas are still too intense. Keep device brightness
and room lighting constant while testing a dark cover, a colourful cover and a
light cover. Save separate music screens with different treatments to compare
them in your lineup. As with other screen edits, save and **Show now** to see the
chosen treatment on the physical panel.

Adjustments happen after downsampling to 32×32, leaving the source cache intact;
switching presets does not download the cover again. RGB channels scale together
to retain their ratios before rounding. Phone previews use the same processed
pixels, but the final choice needs to be judged on the LEDs. If an exact-zero
black area still lights up, further black clipping is not the solution.

Choose artwork-accent text with a readability fallback, white,
or the screen's custom colour. Screen palettes affect text, not the cover. Global
brightness and night settings still apply.

Hide artist/album rows independently. The bottom detail can show total duration,
release year, genre, track number or Off. Long text scrolls, pages or truncates.
Bitmap fonts transliterate accented Latin characters and substitute unsupported
characters; the web settings retain full names. Web previews and the panel share
processed pixels and the renderer. Before connection, previews show a setup
placeholder rather than a fictional song.

## Private state and errors

Private state is under `$FLIGHTBOARD_STATE_DIR/music/`, normally
`/var/lib/flightboard/music/`, with 0700 directories and atomic 0600 files. Secrets
do not enter normal settings/library/status/preview responses or application logs.
Only the authorized connection page receives a short-lived developer token; the
signing key stays on the Pi. App code does not persist music credentials in browser
storage. The connection page requests a memory-only mode from Apple's current
MusicKit v3 SDK and verifies that the SDK actually selected that mode before
enabling consent. This uses an undocumented SDK option/internal check; if Apple
changes it, connection stops with a retry message rather than silently persisting
the token. Pairing reaches the connection
tab through origin- and window-checked messages, never through a URL.

The main page's strict Content Security Policy stays unchanged. Only the separate
connection page allows the specific Apple SDK/network/frame hosts. API/image reads
have socket timeouts and response limits; streamed reads check a deadline. These
are safeguards, not an absolute end-to-end latency guarantee. Images must come
directly from permitted HTTPS Apple artwork hosts; redirects are closed unread.
Unavailable images do not discard track metadata. The artwork cache has at most
16 entries and a seven-day age limit. HTTP 429 backoff persists across processes
and restarts. No undocumented OAuth refresh flow is used.

Music is not duplicated into the general persistent `data.json` preview cache.
Live previews read the dedicated store, so disconnect cannot restore old history
from that cache. Ordinary live status still includes the current display frame.

## Checks

With Pillow and cryptography installed:

```sh
python3 -m unittest discover -s . -p 'test_*.py'
node --test test_web_api.mjs test_music_ui.mjs
sh -n install.sh
```

Offline tests use generated keys and synthetic responses/images. Live consent,
history freshness on iPhone/Mac and physical-panel readability remain account and
hardware acceptance checks.

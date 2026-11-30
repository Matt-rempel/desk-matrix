# Apple Music artwork screen — proposed design

Date: 2026-11-27

Status: Approved for implementation on 2026-11-27; first version built and reviewed on 2026-11-29. Live Apple account acceptance remains pending.

Target: Desk Matrix, native 64×32 HUB75 panel, existing Pi/Bonnet hardware.

## Intent and confirmed preferences

Add a screen inspired by [Tuneshine](https://www.tuneshine.rocks/): square album
art on the left of the rectangular matrix, with useful music details on the
right. Support Apple Music only. The owner listens on **both iPhone and Mac**.
Continue playing audio through the existing devices and speakers; the Pi is a
display, not a new music player. No additional display hardware is required.

## Integration choices

| Approach | Strength | Limitation | Proposal |
| --- | --- | --- | --- |
| Apple Music account listening history | Covers supported listening-history updates from iPhone and Mac without a permanently running computer helper | Delayed observations; no reliable current position, pause/stop state, or playback start time | Recommended first version |
| Local Mac Music helper | Can report the local Music app's actual track and playback state; enables a progress bar | Mac must be awake and reachable; does not establish what is playing independently on iPhone | Optional second phase |
| Play through a MusicKit web player | Can observe playback controlled by that player | Changes how the owner listens and depends on that player remaining active | Not proposed |

These are recommendations, not an approved implementation choice. A native
iPhone companion is out of scope for the first version; a web page cannot be
assumed to observe the separate Music app continuously in the background.

### Important Apple Music limitation

Use the documented [recently played tracks endpoint](https://developer.apple.com/documentation/applemusicapi/get-v1-me-recent-played-tracks),
not the recently played resources endpoint that can return albums and playlists.
[Tuneshine's own help](https://links.tuneshine.rocks/help) explains that its Apple
Music integration checks changes to recently played tracks and may keep showing
art after playback stops. Listening History must be enabled on each source device.

Cloud mode is **Recently played**, not verified **Now playing**. Polling faster
does not eliminate Apple's history delay. Never start a guessed progress bar from
the time the Pi first observes a track. A stable recent-history list does not
prove that music is still playing or has stopped. Replaying the same track may
not produce a distinguishable new history observation.

## Recommended screen: Album & details

Use one full-panel `music` block so artwork and metadata share one layout and
consistent loading/error states. Offer one gallery template initially, rather
than several nearly identical screens.

```text
                  64 pixels
┌──────────────────────┬────────────────────┐
│                      │ Track title →      │
│                      │ Artist →           │
│    ALBUM ARTWORK      │ Album →            │ 32 pixels
│       32 × 32        │                    │
│                      │ 3:42               │
└──────────────────────┴────────────────────┘
```

The sketch is conceptual: long example labels are not all simultaneously
readable at native resolution. Exact geometry:

- Artwork: `x=0, y=0, w=32, h=32`, preserving the complete square cover.
- Black gutter: columns 32–33.
- Metadata: `x=34, w=30`; title at `y=1, h=7`, artist at `y=11, h=5`,
  album at `y=19, h=5`, optional detail at `y=27, h=5`.
- Use readable bitmap text: 5×7 for the title, 3×5 for supporting details.
  The title fits about five ordinary characters; supporting rows about seven.
  Validate these limits using the actual font metrics, not this approximation.
- Clip each row to its own rectangle. Long text pauses, scrolls slowly, pauses
  again, then repeats. Keep the cover stationary and do not move every row in
  lockstep. Pause/reset scrolling coherently when the track changes. A reduced
  motion option uses static truncation or paging instead.
- Default: white title, muted artist/album, one accent drawn from cover colours
  if it passes a contrast check. Black remains the metadata background.
- Preserve artwork colours when changing text palettes. Global brightness and
  night settings continue to apply. Do not add sparkle, breathing, dithering or
  crossfades by default, particularly while the hardware flicker remains open.
- A missing image uses a small neutral record/music placeholder. Missing
  metadata does not become a literal `null`, invented zero, or fake song.

The right column is narrow: scrolling is a required part of this layout, not an
edge case. If it proves too hard to read on the real panel, evaluate a 24×24
cover variant with a wider text column after reviewing the 32×32 prototype.

## Metadata and controls

The [song attributes](https://developer.apple.com/documentation/applemusicapi/songs/attributes-data.dictionary)
can supply title, artist, album, duration, release date, genres, track number,
content rating, Apple Music URL and, for some classical works, composer/work
details. Treat catalog and library-song responses separately; optional fields
and local-library metadata can be absent.

First-version screen controls:

1. Show artist: on by default.
2. Show album: on by default.
3. Bottom detail: Duration (default), Release year, Genre, Track number, or Off.
4. Text colour: Automatic from artwork, White, or Custom.
5. Long text: Scroll (default), Page, or Truncate.

Keep account setup separate from per-screen appearance. Show full song details
and an **Open in Apple Music** link in the web app, where space is available.
The web app should also say **Recently played**, **Last checked**, and any sync
problem. Do not label a successful poll as the actual playback time.

Do not promise lyrics: `hasLyrics` reports availability, not permission or an
endpoint returning lyrics. Catalog lossless/Atmos availability does not establish
the format currently reaching the listener. No animated audio visualizer without
a real audio signal; any decorative animation must not pretend to measure sound.

## Setup and account connection

Proposed path: **Device → Music → Apple Music → Connect**. The screen editor can
link there when an account is not connected. Include test connection, current
history item, last successful check, Listening History guidance, reconnect, and
disconnect. The authorization browser is needed for connection, not to keep the
display running afterward.

Apple Music personal endpoints require a Music User Token in addition to a
developer token. Follow [User Authentication for MusicKit](https://developer.apple.com/documentation/applemusicapi/user-authentication-for-musickit)
and [Generating Developer Tokens](https://developer.apple.com/documentation/applemusicapi/generating-developer-tokens).
The direct API route needs Apple Developer Program membership and a MusicKit
identifier/key. Do not confuse MusicKit authorization with a generic Sign in
with Apple flow, or request the user's Apple password in Desk Matrix.

The connection proof must establish the supported MusicKit client mechanism for
obtaining a usable Music User Token, transfer it over the paired HTTPS connection
to the Pi, validate it with an authenticated recent-tracks request, and prove
that Python polling continues after the browser closes. A browser-only authorized
session is not sufficient. Reconnection replaces invalid credentials. If the
current SDK cannot support this handoff, report that result and revisit the
integration approach before proceeding; do not scrape the Apple Music website's
cookies or quietly require the connection page to remain open.

The current web app has a strict self-only Content Security Policy. Validate
MusicKit JS authorization on the actual private Tailscale HTTPS origin and target
Safari/Home Screen browsers before promising one-tap setup. Prefer a dedicated
connection page with only the specific Apple SDK/frame/network permissions needed;
retain the existing policy on the main app. Never use wildcard exceptions.
If this origin is unsupported, resolve the supported connection flow during the
integration spike before building the rest of the setup UI.

Store the private signing key and account token in a restricted server-side
credential file outside Git and ordinary library/settings exports. A short-lived
developer token may reach the authorization page; the signing key must not.
Expose only sanitized connection status in previews and APIs. Use existing paired
browser authorization for connection/disconnection requests. Disconnect deletes
account credentials and personal artwork/metadata caches. Verify Apple artwork,
display and cache requirements before retaining assets or distributing the feature.

## Runtime and artwork pipeline

Suggested first polling interval: 30 seconds while a music screen is enabled in
the active lineup or explicitly pinned. This is a proposed app interval, not an
Apple freshness guarantee or documented rate allowance. Share one account poll
across screen instances. Honour rate limiting and back off after errors; avoid
polling per preview or per frame. Pause unused-source polling.

Normalize one provider snapshot with:

- Source mode, track/resource identifier and relevant resource type.
- Title, artist, album and optional catalog details.
- Locally observed/fetched timestamps, clearly separated from playback facts.
- Connection and data state, error category, artwork reference/version.
- Optional playback status, elapsed position, duration and observation time only
  from a future source that can actually report them.

Fetch artwork once per changed asset, using Apple's [artwork URL template](https://developer.apple.com/documentation/applemusicapi/artwork).
Request a modest square source, preserve aspect ratio and downsample to 32×32
off the render thread. A small Pillow dependency is the proposed decoding path;
installer/deployment changes must account for it. Reuse existing RGB/pixel layers
for the renderer rather than fetching images in the browser or on each frame.
Bound cache size/age, encoded response size, decoded dimensions and fetch timeout.
Allow only expected HTTPS artwork hosts and validate redirects; never turn the
artwork endpoint into an unrestricted URL proxy. Publish cache updates atomically.

States: Not connected, Connecting/loading, Recent item available, No history,
Reconnect required, and Temporarily unavailable/stale. Retain the last good item
through brief network failures with an explicit stale state. Proposed no-new-track
behaviour: keep the last item as **Recently played**; an optional age limit may
hide it, but must not be described as detecting a pause. A paused Mac source must
not be silently replaced with history suggesting a different track is live.

## Fit with the current app

Relevant files inspected:

| Area | Proposed change |
| --- | --- |
| `catalog.py` | New music block/options, one gallery template and explicit sample fixture |
| `blocks.py` | Full-panel art/detail composition with clipped text and truthful placeholders |
| `render.py` | Reuse existing `px`/`pts` pixel and text layers; no second display renderer |
| `providers.py` | Nonblocking music source scheduling, timeouts, backoff and sanitized snapshots |
| Proposed `music.py` | API parsing, normalization, history changes, artwork processing/cache |
| `settings.py` and a dedicated credential store | Non-secret source options separated from credentials |
| `web_server.py` | Paired connection/status routes and music preview data; isolated auth page policy |
| `web/view-device.js`, proposed `web/view-music.js` | Connect/reconnect/disconnect and sync diagnostics |
| `web/options.js`, `web/view-customize.js` | Small appearance controls and setup shortcut |
| `player.py` | Normal lineup/pin behaviour; optional future playback takeover only with reliable state |
| `install.sh`, `deploy-manifest.json` | Install dependencies and ship new files without overwriting credentials |

Both the web preview and physical panel must consume the same processed artwork
and render snapshot. Clearly labelled sample data is allowed in the gallery;
the connected device and live editor must not quietly substitute a fictional
currently-playing song. Music is a normal lineup screen in version one. Do not
add automatic music takeover, override NHL games, or alter existing alert priority
as an incidental part of this feature.

## Delivery sequence and acceptance

1. **Connection proof:** On the actual Pi origin, authorize an account and inspect
   recent tracks while switching between iPhone and Mac. Verify Listening History,
   delayed updates, repeat songs, private-origin authorization, supported token
   handoff to Python, operation after closing the browser, and reconnect.
   Record actual behaviour before advertising refresh speed.
2. **Visual prototype:** Show native-resolution cover/detail frames with several
   real covers and short/long metadata. Review 32×32 art, clipping, colours,
   scrolling and placeholders before finalizing the layout.
3. **First version:** Provider/cache, account UI, one screen, lineup/pinning,
   shared preview and installer support. Remains useful with the browser closed.
4. **Optional Mac enhancement:** Separate paired helper reporting local track,
   playing/paused/stopped, position and duration, with a heartbeat and stale-state
   timeout. Real progress can then advance locally between observations, stopping
   on pause and resynchronizing on seek. Prototype local artwork access too.

Tests for implementation should cover empty/library/catalog responses, missing
artwork, non-ASCII names, repeated history, changing tracks within one album,
expired/revoked tokens, rate limits, timeouts, corrupt/oversized images, cache
eviction, disconnect cleanup, preview parity, no secret leakage, no render-thread
network access, and unchanged lineup/alert behaviour. Browser checks cover actual
iPhone Safari/Home Screen and Mac connection flows. Real-panel checks cover
scrolling readability, bright artwork at the existing brightness settings, and
bounded CPU/memory work on Pi 3 and the planned Zero 2 W.

## Decisions for review

Recommended starting scope: cloud listening history, **Album & details** with
32×32 art, normal lineup behaviour, no claimed live progress, and an optional
Mac helper after the first version works. Exact idle retention and richer live
behaviour can be chosen later without blocking the connection proof.

The material product decision before implementation is whether delayed history
is acceptable for the first version. The owner has confirmed iPhone and Mac
listening, but has not yet approved replacing a live now-playing expectation
with history-based display. Exact live account-wide playback is not promised.

#!/usr/bin/env python3
"""Small, dependency-free settings page protected by a random pairing key."""

from __future__ import annotations

import copy
from dataclasses import replace
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import re
import secrets
import socket
import subprocess
import tempfile
import threading
import time
from urllib.parse import parse_qs, urlsplit
from zoneinfo import ZoneInfo

import blocks
import catalog
import music
import flicker
import stocks
from flight_lookup import normalize_flight, request_flight, request_nearby
from player import apply_motion
from library import LIBRARY_PATH, apply_action, load_library, save_library, validate_art, validate_screen
from settings import (DEFAULT_PATH, LEGACY_FIELDS, RUNTIME_DIR, STATE_DIR, load_settings, save_settings,
                      validate_settings)

HERE = Path(__file__).parent
WEB_DIR = HERE / "web"
STATUS_PATH = RUNTIME_DIR / "status.json"
FLICKER_ROOT = STATE_DIR
FLICKER_LIVE_ROOT = RUNTIME_DIR
DATA_PATH = STATE_DIR / "data.json"
TOKEN_PATH = STATE_DIR / "web-token"
PUBLIC_HOST_PATH = STATE_DIR / "public-host"
UPDATE_REQUEST_PATH = STATE_DIR / "update-request.json"
UPDATE_ROOT = Path("/var/lib/desk-matrix-updater")
UPDATE_STATUS_PATH = UPDATE_ROOT / "status.json"
UPDATE_INSTALLED_PATH = UPDATE_ROOT / "installed.sha"
UPDATE_REPO_URL = "https://github.com/Matt-rempel/desk-matrix.git"
UPDATE_BRANCH = "main"
SETTINGS_WRITE_LOCK = threading.Lock()
UPDATE_CHECK_LOCK = threading.Lock()
UPDATE_SHA_RE = re.compile(r"[0-9a-f]{40}\Z")
_update_cache: dict = {"at": 0.0, "current": "", "data": None}
MAX_BODY = 64 * 1024
REQUEST_READ_S = 15  # whole request; the socket timeout only limits each read
MAX_PREVIEW_SCREENS = 40
MAX_PREVIEW_ART = 8
DATA_MAX_AGE_S = 30 * 60
STATIC_RE = re.compile(r"/([a-z0-9-]+)\.(js|css|svg|png)")
STATIC_TYPES = {"js": "text/javascript; charset=utf-8", "css": "text/css; charset=utf-8",
                "svg": "image/svg+xml", "png": "image/png"}
PWA_FILES = {
    "/manifest.webmanifest": ("manifest.webmanifest", "application/manifest+json"),
    "/apple-touch-icon.png": ("apple-touch-icon.png", "image/png"),
    "/icon-192.png": ("icon-192.png", "image/png"),
    "/icon-512.png": ("icon-512.png", "image/png"),
    "/offline.html": ("offline.html", "text/html; charset=utf-8"),
}
POST_ROUTES = ("/api/settings", "/api/display", "/api/library", "/api/preview", "/api/update", "/api/flight-check", "/api/stock-check", "/api/nearby", "/api/flicker", "/api/music")

_catalog_body: bytes | None = None
_data_cache: dict = {"key": None, "data": None}
_data_lock = threading.Lock()


def update_status(*, fresh: bool = False) -> dict:
    """Read updater progress or check the fixed public branch without privilege."""
    try:
        current = UPDATE_INSTALLED_PATH.read_text().strip()
    except OSError:
        return {"state": "not_configured", "message": "Phone updates need one-time setup on the Pi"}
    if not UPDATE_SHA_RE.fullmatch(current):
        return {"state": "not_configured", "message": "The installed version is unknown"}
    if UPDATE_REQUEST_PATH.exists():
        try:
            if time.time() - UPDATE_REQUEST_PATH.stat().st_mtime > 120:
                return {"state": "error", "current": current,
                        "message": "The updater did not start. Run the installer once on the Pi."}
        except OSError:
            pass
        return {"state": "queued", "current": current, "message": "Waiting for the updater"}
    try:
        progress = json.loads(UPDATE_STATUS_PATH.read_text()[:4096])
        age = time.time() - datetime.fromisoformat(progress["updated_at"]).timestamp()
        if isinstance(progress, dict) and 0 <= age < 20 * 60 and (progress.get("state") == "installing"
                or (progress.get("state") == "error" and not fresh)
                or (progress.get("state") == "success" and age < 60 and not fresh)):
            return {"state": progress["state"], "current": current,
                    "target": progress.get("target", ""), "message": str(progress.get("message", ""))[:300]}
    except (OSError, ValueError, KeyError, TypeError, json.JSONDecodeError):
        pass
    with UPDATE_CHECK_LOCK:
        if (not fresh and _update_cache["data"] is not None and _update_cache["current"] == current
                and time.monotonic() - _update_cache["at"] < 60):
            return dict(_update_cache["data"])
        env = os.environ.copy()
        env.update(HOME="/nonexistent", GIT_CONFIG_GLOBAL="/dev/null",
                   GIT_CONFIG_NOSYSTEM="1", GIT_TERMINAL_PROMPT="0", GIT_ALLOW_PROTOCOL="https")
        try:
            result = subprocess.run(["git", "ls-remote", UPDATE_REPO_URL, f"refs/heads/{UPDATE_BRANCH}"],
                                    check=True, capture_output=True, text=True, timeout=8, env=env)
            latest = result.stdout.split()[0]
            if not UPDATE_SHA_RE.fullmatch(latest):
                raise ValueError("Invalid commit from GitHub")
            value = {"state": "up_to_date" if latest == current else "available",
                     "current": current, "latest": latest}
        except (subprocess.CalledProcessError, subprocess.TimeoutExpired, OSError, ValueError, IndexError):
            value = {"state": "check_failed", "current": current,
                     "message": "Could not check GitHub. Try again shortly."}
        _update_cache.update(at=time.monotonic(), current=current, data=value)
        return dict(value)


def request_update(version: str) -> dict:
    if not isinstance(version, str) or not UPDATE_SHA_RE.fullmatch(version):
        raise ValueError("Choose a valid available update")
    status = update_status(fresh=True)
    if status.get("state") != "available" or status.get("latest") != version:
        raise ValueError("That update is no longer available; refresh and try again")
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=STATE_DIR,
                                     prefix=".update-request-", delete=False) as stream:
        temporary = Path(stream.name)
        json.dump({"version": version}, stream)
        stream.flush()
        os.fsync(stream.fileno())
    try:
        os.link(temporary, UPDATE_REQUEST_PATH)
    except FileExistsError as exc:
        raise ValueError("An update is already queued") from exc
    finally:
        temporary.unlink(missing_ok=True)
    return {"state": "queued", "current": status["current"], "target": version}


def catalog_body() -> bytes:
    """GET /api/catalog never changes while the server runs; encode it once."""
    global _catalog_body
    if _catalog_body is None:
        _catalog_body = json.dumps(catalog.catalog_json()).encode()
    return _catalog_body


def _merge_data(base: dict, fresh: dict) -> dict:
    for key, value in fresh.items():
        if value is None:
            continue
        if key in ("feeds", "metar", "nhl", "stocks") and isinstance(value, dict) and isinstance(base.get(key), dict):
            base[key] = {**base[key], **value}
        else:
            base[key] = value
    return base


def preview_data() -> dict:
    """SAMPLE_DATA overlaid by STATE_DIR/data.json when it is under 30 minutes old.

    Parsed once per data.json version; callers get their own copy.
    """
    try:
        stat = DATA_PATH.stat()
        fresh = time.time() - stat.st_mtime < DATA_MAX_AGE_S
        key = (str(DATA_PATH), stat.st_mtime_ns, stat.st_size) if fresh else None
    except OSError:
        key = None
    with _data_lock:
        if _data_cache["data"] is not None and _data_cache["key"] == key:
            result = copy.deepcopy(_data_cache["data"])
            result["music"] = music.Store(DEFAULT_PATH.parent).status()
            return result
        data = catalog.sample_data()
        if key is not None:
            try:
                snapshot = json.loads(DATA_PATH.read_text())
                if isinstance(snapshot, dict):
                    _merge_data(data, snapshot)
            except (OSError, ValueError):
                pass
        _data_cache.update(key=key, data=data)
        result = copy.deepcopy(data)
        result["music"] = music.Store(DEFAULT_PATH.parent).status()
        return result


STOCK_CHECK_TTL_S = 120
_stock_checks: dict[str, tuple[float, dict]] = {}
_stock_lock = threading.Lock()


def checked_quotes() -> dict:
    """Quotes looked up from the editor, so a new ticker previews before the Pi fetches it."""
    now = time.time()
    with _stock_lock:
        for symbol in [k for k, (at, _) in _stock_checks.items() if now - at > 30 * 60]:
            del _stock_checks[symbol]
        return {symbol: {**copy.deepcopy(quote), "age_s": round(now - at)}
                for symbol, (at, quote) in _stock_checks.items()}


def _stamp(value) -> float:
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00")).timestamp()
    except ValueError:
        return 0.0


def check_stock(body, fetch=stocks.fetch_quote) -> dict:
    """POST /api/stock-check: confirm a ticker exists and return its latest quote."""
    if not isinstance(body, dict) or set(body) != {"symbol"}:
        raise ValueError("Send only a ticker symbol")
    symbol = stocks.normalize_symbol(body["symbol"])
    if symbol is None:
        raise ValueError("Enter a ticker such as AAPL, SHOP.TO, ^GSPTSE or BTC-USD")
    now = time.time()
    with _stock_lock:
        cached = _stock_checks.get(symbol)
    if cached and now - cached[0] < STOCK_CHECK_TTL_S:
        quote = cached[1]
    else:
        try:
            quote = fetch(symbol)
        except ValueError as exc:
            if "unknown symbol" in str(exc) or "No data found" in str(exc):
                return {"symbol": symbol, "state": "not_found"}
            return {"symbol": symbol, "state": "error"}
        except Exception:  # noqa: BLE001 - network failures become a retry hint
            return {"symbol": symbol, "state": "error"}
        quote = {**quote, "updated_at": datetime.fromtimestamp(now).astimezone().isoformat(), "error": None}
        with _stock_lock:
            _stock_checks[symbol] = (now, quote)
    return {"symbol": symbol, "state": "found", "name": quote.get("name") or symbol,
            "display": stocks.display_name(symbol), "currency": quote.get("currency") or "",
            "price": stocks.price_text(quote.get("price")),
            "change": stocks.change_texts(quote)[0], "market_open": bool(quote.get("market_open"))}


def frame_hex(pixels) -> str:
    return bytes(channel for pixel in pixels for channel in pixel).hex()


def recent_status() -> dict:
    """Use the two-second status snapshot, not the slower preview data file."""
    try:
        if time.time() - STATUS_PATH.stat().st_mtime > 10:
            return {}
        result = json.loads(STATUS_PATH.read_text())
        return result if isinstance(result, dict) else {}
    except (OSError, ValueError, AttributeError):
        return {}


def flight_results() -> dict:
    return recent_status().get("flights") or {}


def nearby_results(status: dict | None = None) -> dict:
    status = recent_status() if status is None else status
    state = status.get("nearby_state", "checking")
    updated = status.get("nearby_updated_at")
    try:
        fresh = 0 <= time.time() - datetime.fromisoformat(updated).timestamp() <= 60
    except (ValueError, TypeError):
        fresh = False
    return {"state": state if fresh or state == "error" else "checking",
            "planes": (status.get("nearby") or []) if fresh else [], "updated_at": updated}


def check_nearby(body) -> dict:
    if body != {}:
        raise ValueError("Send an empty object to refresh nearby planes")
    request_nearby(DATA_PATH.parent)
    return nearby_results()


def check_flight(body) -> dict:
    if not isinstance(body, dict) or set(body) != {"callsign"}:
        raise ValueError("Send only a flight number or callsign")
    callsign = normalize_flight(body["callsign"])
    request_flight(DATA_PATH.parent, callsign)
    result = flight_results().get(callsign) or {"state": "checking", "resolved": callsign}
    return {"callsign": callsign, **result}


def render_previews(body, settings, lib: dict) -> list[str]:
    """Validate a /api/preview body and render each screen to a frame string."""
    if not isinstance(body, dict) or set(body) - {"screens", "elapsed", "art", "animate"} or "screens" not in body:
        raise ValueError("Send {screens: [...], elapsed?, art?, animate?}")
    screens = body["screens"]
    if not isinstance(screens, list) or len(screens) > MAX_PREVIEW_SCREENS:
        raise ValueError(f"Preview at most {MAX_PREVIEW_SCREENS} screens at once")
    elapsed = body.get("elapsed", 0)
    if isinstance(elapsed, bool) or not isinstance(elapsed, (int, float)) or not 0 <= elapsed <= 86400:
        raise ValueError("elapsed must be 0–86400 seconds")
    animate = body.get("animate", False)
    if not isinstance(animate, bool):
        raise ValueError("animate must be a boolean")
    art = {**catalog.BUILTIN_ART, **{item["id"]: item for item in lib["art"]}}
    drafts = body.get("art", [])
    if not isinstance(drafts, list) or len(drafts) > MAX_PREVIEW_ART:
        raise ValueError(f"Send at most {MAX_PREVIEW_ART} pieces of draft art")
    for draft in drafts:
        if not isinstance(draft, dict):
            raise ValueError("Art must be an object")
        art_id = draft.get("id")
        if art_id in (None, "", "draft"):
            clean = {**validate_art({**draft, "id": "art-" + "0" * 16}), "id": "draft"}
        else:
            clean = validate_art(draft)
        art[clean["id"]] = clean
    clean_screens = []
    for screen in screens:
        clean = validate_screen(screen, preview=True)
        # An unsaved copy of a built-in shows the original's timer and habit samples.
        clean["id"] = clean["id"] or clean["based_on"] or ""
        clean_screens.append(clean)
    sample = blocks.sample_context()
    zone = ZoneInfo(settings.timezone)
    data = preview_data()
    quotes = data.get("stocks") if isinstance(data.get("stocks"), dict) else {}
    for symbol, quote in checked_quotes().items():
        # Prefer whichever is newer: an editor lookup, or the Pi's own quote.
        if _stamp(quote.get("updated_at")) >= _stamp((quotes.get(symbol) or {}).get("updated_at")):
            quotes[symbol] = quote
    if quotes:
        data["stocks"] = quotes
    status = recent_status()
    nearby = nearby_results(status)
    if nearby["state"] == "ready":
        data.setdefault("aircraft", {})["nearby"] = nearby["planes"]
    flights = flight_results()
    if flights:
        aircraft = data.setdefault("aircraft", {})
        aircraft["follow"] = {**(aircraft.get("follow") or {}),
                              **{cs: entry.get("aircraft") for cs, entry in flights.items()}}
        aircraft["follow_status"] = {**(aircraft.get("follow_status") or {}), **flights}
    ctx = blocks.RenderContext(
        now=datetime.now(zone), elapsed=float(elapsed), data=data, animate_clock=animate,
        units={"temp": settings.temp_unit, "distance": settings.distance_unit}, art=art,
        habits={**sample.habits, **lib["habits"]}, timers={**sample.timers, **lib["timers"]})
    frames = []
    for screen in clean_screens:
        pixels = blocks.frame(screen, ctx)
        if animate:
            pixels = apply_motion(pixels, screen["style"]["motion"], ctx.elapsed)
        frames.append(frame_hex(pixels))
    return frames


class BoundedHTTPServer(ThreadingHTTPServer):
    daemon_threads = True
    request_queue_size = 16

    def __init__(self, *args, **kwargs):
        self._slots = threading.BoundedSemaphore(8)
        super().__init__(*args, **kwargs)

    def get_request(self):
        request, address = super().get_request()
        request.settimeout(5)
        return request, address

    def process_request(self, request, client_address):
        if not self._slots.acquire(blocking=False):
            request.close()
            return
        try:
            super().process_request(request, client_address)
        except Exception:
            self._slots.release()
            raise

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            self._slots.release()


class Handler(BaseHTTPRequestHandler):
    def setup(self):
        super().setup()
        self._expired = False
        self._read_timer = threading.Timer(REQUEST_READ_S, self._expire)
        self._read_timer.daemon = True
        self._read_timer.start()

    def finish(self):
        self._read_timer.cancel()
        super().finish()

    def _expire(self):
        # A client that trickles bytes would otherwise hold one of the few slots.
        self._expired = True
        try:
            self.connection.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass

    def parse_request(self):
        # Headers cut off by the deadline must not be handled as a complete request.
        return super().parse_request() and not self._expired

    def _authorized(self) -> bool:
        try:
            expected = TOKEN_PATH.read_text().strip()
        except OSError:
            self._json(503, {"error": "Pairing key is not configured"})
            return False
        supplied = self.headers.get("X-Flightboard-Key", "")
        if len(supplied) != 64 or not secrets.compare_digest(supplied.encode(), expected.encode()):
            self._json(401, {"error": "Enter the pairing key shown during installation"})
            return False
        return True

    def _send(self, status: int, content_type: str, body: bytes):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        if urlsplit(self.path).path == "/music-connect.html":
            self.send_header("Content-Security-Policy", "default-src 'self'; "
                             "script-src 'self' https://js-cdn.music.apple.com; "
                             "connect-src 'self' https://api.music.apple.com https://amp-api.music.apple.com "
                             "https://play.itunes.apple.com https://buy.music.apple.com; "
                             "frame-src https://authorize.music.apple.com https://music.apple.com "
                             "https://appleid.apple.com https://idmsa.apple.com; "
                             "img-src 'self' data:; style-src 'self'; "
                             "form-action 'self' https://authorize.music.apple.com; "
                             "base-uri 'none'; frame-ancestors 'none'")
            self.send_header("Referrer-Policy", "strict-origin-when-cross-origin")
        else:
            self.send_header("Content-Security-Policy", "default-src 'self'; connect-src 'self'; "
                             "script-src 'self'; style-src 'self'; form-action 'self'; "
                             "base-uri 'none'; frame-ancestors 'none'")
        self.end_headers()
        self.wfile.write(body)

    def _json(self, status: int, value):
        self._send(status, "application/json; charset=utf-8", json.dumps(value).encode())

    def _static(self, path: str) -> bool:
        if path == "/":
            name, content_type = "index.html", "text/html; charset=utf-8"
        elif path == "/music-connect.html":
            name, content_type = "music-connect.html", "text/html; charset=utf-8"
        elif path in PWA_FILES:
            name, content_type = PWA_FILES[path]
        else:
            match = STATIC_RE.fullmatch(path)
            if not match:
                return False
            name, content_type = f"{match[1]}.{match[2]}", STATIC_TYPES[match[2]]
        try:
            body = (WEB_DIR / name).read_bytes()
        except OSError:
            return False
        self._send(200, content_type, body)
        return True

    def do_GET(self):
        self._read_timer.cancel()
        path = urlsplit(self.path).path
        if not path.startswith("/api/"):
            if not self._static(path):
                self._json(404, {"error": "Not found"})
            return
        if not self._authorized():
            return
        if path == "/api/settings":
            try:
                self._json(200, load_settings(DEFAULT_PATH).to_dict())
            except (ValueError, json.JSONDecodeError) as exc:
                self._json(500, {"error": f"Settings file is invalid: {exc}"})
        elif path == "/api/catalog":
            self._send(200, "application/json; charset=utf-8", catalog_body())
        elif path == "/api/library":
            try:
                self._json(200, self._library())
            except (ValueError, json.JSONDecodeError) as exc:
                self._json(500, {"error": str(exc)})
        elif path == "/api/status":
            try:
                self._json(200, json.loads(STATUS_PATH.read_text()))
            except (FileNotFoundError, ValueError, json.JSONDecodeError):
                self._json(200, {"state": "starting", "nearby": []})
        elif path == "/api/update":
            self._json(200, update_status(fresh=parse_qs(urlsplit(self.path).query).get("fresh") == ["1"]))
        elif path == "/api/music/diagnostics":
            self._json(200, music.Store(DEFAULT_PATH.parent).diagnostics())
        elif path == "/api/music":
            self._json(200, music.Store(DEFAULT_PATH.parent).status())
        elif path == "/api/flicker":
            self._json(200, flicker.Store(FLICKER_ROOT, FLICKER_LIVE_ROOT).status())
        else:
            self._json(404, {"error": "Not found"})

    def _library(self) -> dict:
        try:
            settings = load_settings(DEFAULT_PATH)
        except (OSError, ValueError):
            settings = None
        with SETTINGS_WRITE_LOCK:  # A first load may create library.json.
            return load_library(LIBRARY_PATH, settings)

    def _origin_allowed(self) -> bool:
        # A browser must send an exact same-origin request. The custom key
        # header also prevents a cross-origin form from submitting settings.
        origin = urlsplit(self.headers.get("Origin", ""))
        if origin.scheme == "https":
            try:
                return origin.netloc == PUBLIC_HOST_PATH.read_text().strip()
            except OSError:
                return False
        return (origin.scheme == "http"
                and self.client_address[0] in ("127.0.0.1", "::1")
                and origin.netloc == self.headers.get("Host"))

    def do_POST(self):
        path = urlsplit(self.path).path
        if path not in POST_ROUTES:
            self._json(404, {"error": "Not found"})
            return
        if not self._authorized():
            return
        if not self._origin_allowed():
            self._json(403, {"error": "Cross-site request rejected"})
            return
        if self.headers.get("Content-Type", "").split(";", 1)[0] != "application/json":
            self._json(415, {"error": "Send JSON"})
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            length = 0
        if length > MAX_BODY:
            self._json(413, {"error": "Request is too large"})
            return
        try:
            if length <= 0:
                raise ValueError("Request is empty")
            body = self.rfile.read(length)
            self._read_timer.cancel()
            if self._expired:
                return
            if len(body) < length:
                raise ValueError("Request is incomplete")
            data = json.loads(body)
            if path == "/api/music":
                self._json(200, self._music_action(data))
                return
            if path == "/api/flicker":
                self._json(200, flicker.Store(FLICKER_ROOT, FLICKER_LIVE_ROOT).action(data, self._library()))
                return
            if path == "/api/nearby":
                self._json(200, check_nearby(data))
                return
            if path == "/api/stock-check":
                self._json(200, check_stock(data))
                return
            if path == "/api/flight-check":
                self._json(200, check_flight(data))
                return
            if path == "/api/update":
                if not isinstance(data, dict) or set(data) != {"version"}:
                    raise ValueError("Send only the selected version")
                self._json(202, request_update(data["version"]))
                return
            if path == "/api/preview":
                settings = load_settings(DEFAULT_PATH)
                frames = render_previews(data, settings, self._library())
                self._json(200, {"frames": frames})
                return
            with SETTINGS_WRITE_LOCK:
                current = load_settings(DEFAULT_PATH)
                if path == "/api/library":
                    library = apply_action(load_library(LIBRARY_PATH, current), data)
                    save_library(library, LIBRARY_PATH)
                    result = library
                else:
                    if path == "/api/display":
                        if (not isinstance(data, dict) or set(data) != {"display_enabled"}
                                or not isinstance(data["display_enabled"], bool)):
                            raise ValueError("Send display_enabled as on or off")
                        settings = replace(current, display_enabled=data["display_enabled"])
                    else:
                        if not isinstance(data, dict):
                            raise ValueError("Settings must be an object")
                        # The separate power button owns display_enabled, and the
                        # lineup in library.json replaced the legacy screen fields:
                        # saving form edits must not change either.
                        form = {key: value for key, value in data.items() if key not in LEGACY_FIELDS}
                        settings = validate_settings({**current.to_dict(), **form,
                                                      "display_enabled": current.display_enabled})
                    save_settings(settings, DEFAULT_PATH)
                    result = settings.to_dict()
        except (RecursionError, OverflowError):
            self._json(400, {"error": "Request contains an invalid value"})
            return
        except (ValueError, TypeError, json.JSONDecodeError) as exc:
            self._json(400, {"error": str(exc)})
            return
        except OSError as exc:
            self._json(500, {"error": f"Could not save: {exc}"})
            return
        self._json(200, result)

    def _music_action(self, data):
        actions = {"configure": {"team_id", "key_id", "private_key"},
                   "authorize": {"user_token"}, "developer_token": set(),
                   "check": set(), "disconnect": set(), "logging": {"enabled"},
                   "clear_log": set(), "probe_developer": set()}
        if not isinstance(data, dict) or not isinstance(data.get("action"), str):
            raise ValueError("Choose a music action")
        action = data["action"]
        if action not in actions or set(data) != actions[action] | {"action"}:
            raise ValueError("Invalid music request fields")
        store = music.Store(DEFAULT_PATH.parent)
        if action == "configure":
            return store.configure({key: data[key] for key in actions[action]})
        if action == "authorize":
            return store.connect(data["user_token"])
        if action == "developer_token":
            return {"developer_token": store.developer_token(self.headers.get("Origin"))}
        if action == "check":
            return store.poll(force=True)
        if action == "logging":
            if type(data["enabled"]) is not bool:
                raise ValueError("Choose whether to record requests.")
            return store.set_logging(data["enabled"])
        if action == "clear_log":
            return store.clear_log()
        if action == "probe_developer":
            return store.probe_developer()
        return store.disconnect()

    def log_message(self, format, *args):
        print("flightboard web:", format % args, flush=True)


def main():
    if not TOKEN_PATH.is_file():
        raise SystemExit("Missing pairing key; run the activation script")
    host = os.environ.get("FLIGHTBOARD_BIND_HOST", "127.0.0.1")
    server = BoundedHTTPServer((host, 8765), Handler)
    print(f"Flightboard settings backend: {host}:8765", flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main()

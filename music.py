"""Apple Music listening history and private state shared by the app processes."""

import base64
from contextlib import contextmanager
from datetime import datetime, timezone
import fcntl
import hashlib
from http.client import HTTPException
import io
import json
import math
from pathlib import Path
import os
import re
import shutil
import tempfile
import time
import unicodedata
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

HISTORY_URL = "https://api.music.apple.com/v1/me/recent/played/tracks?types=songs,library-songs&limit=1"
POLL_INTERVAL = 5
# Failed requests must not retry faster just because healthy polling is faster.
ERROR_RETRY_BASE = 30
AUTH_RETRY_DELAYS = (0.5, 1.5)
AUTH_RETRY_MAX = 120
TIMEOUT = 8
HISTORY_LIMIT = 256 * 1024
ARTWORK_LIMIT = 2 * 1024 * 1024
ARTWORK_DIMENSION_LIMIT = 2048
ARTWORK_CACHE_LIMIT = 16
ARTWORK_CACHE_AGE = 7 * 86400
_MESSAGES = {
    "not_configured": "Set up Apple Music developer credentials.",
    "not_connected": "Connect your Apple Music account.",
    "ready": "Recently played",
    "empty": "No recent tracks in Apple Music listening history.",
    "reconnect": "Reconnect your Apple Music account.",
    "error": "Apple Music is temporarily unavailable.",
}


class _HTTPStatus(Exception):
    def __init__(self, code, retry_after=None):
        self.code = code
        self.retry_after = retry_after


class _InvalidResponse(Exception):
    pass


def _https_host(url):
    if not isinstance(url, str) or not url or len(url) > 2048:
        return None
    if any(char.isspace() or unicodedata.category(char) == "Cc" for char in url) or "\\" in url:
        return None
    try:
        parsed = urlsplit(url)
        if (parsed.scheme == "https" and parsed.username is None and parsed.password is None
                and parsed.port in (None, 443)):
            return parsed.hostname
    except ValueError:
        pass
    return None


def _artwork_url_allowed(url):
    host = _https_host(url)
    return bool(host and re.fullmatch(r"(?:[a-z0-9-]+\.)+mzstatic\.com", host))


class _RejectRedirects(HTTPRedirectHandler):
    def http_error_302(self, req, fp, code, msg, headers):
        # urllib normally drains the redirect body before opening the next URL.
        fp.close()
        raise _InvalidResponse()

    http_error_301 = http_error_303 = http_error_307 = http_error_308 = http_error_302


def _request(url, *, limit, headers=None, timeout=TIMEOUT):
    if url != HISTORY_URL and not _artwork_url_allowed(url):
        raise _InvalidResponse()
    opener = build_opener(ProxyHandler({}), _RejectRedirects())
    deadline = time.monotonic() + timeout
    try:
        with opener.open(Request(url, headers=headers or {}), timeout=timeout) as response:
            size = response.headers.get("Content-Length")
            if size and int(size) > limit:
                raise _InvalidResponse()
            result = bytearray()
            while len(result) <= limit:
                chunk = response.read1(min(65536, limit + 1 - len(result)))
                if time.monotonic() > deadline:
                    raise TimeoutError()
                if not chunk:
                    return bytes(result)
                result.extend(chunk)
            raise _InvalidResponse()
    except HTTPError as exc:
        with exc:
            raise _HTTPStatus(exc.code, exc.headers.get("Retry-After")) from None


def _load_json(path):
    try:
        with path.open(encoding="utf-8") as handle:
            value = json.load(handle)
            return value if isinstance(value, dict) else {}
    except (OSError, ValueError, RecursionError):
        return {}


def _save_json(path, data):
    fd, staged = tempfile.mkstemp(prefix=f".{path.name}-", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(data, handle, ensure_ascii=True, separators=(",", ":"))
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(staged, path)
    finally:
        Path(staged).unlink(missing_ok=True)


def _private_key(data):
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import ec

    key = serialization.load_pem_private_key(data.encode("ascii"), password=None)
    if not isinstance(key, ec.EllipticCurvePrivateKey) or not isinstance(key.curve, ec.SECP256R1):
        raise ValueError()
    return key


def _base64(data):
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _sign(config, origin=None):
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.asymmetric import ec, utils

    issued = int(time.time())
    claims = {"iss": config["team_id"], "iat": issued, "exp": issued + 3600}
    if origin is not None:
        claims["origin"] = [origin]
    header = {"alg": "ES256", "kid": config["key_id"]}
    message = ".".join(_base64(json.dumps(part, separators=(",", ":")).encode())
                       for part in (header, claims))
    der = _private_key(config["private_key"]).sign(message.encode(), ec.ECDSA(hashes.SHA256()))
    r, s = utils.decode_dss_signature(der)
    return f"{message}.{_base64(r.to_bytes(32, 'big') + s.to_bytes(32, 'big'))}"


def _configure_data(data):
    if not isinstance(data, dict) or set(data) != {"team_id", "key_id", "private_key"}:
        raise ValueError("Provide the Team ID, Key ID, and MusicKit private key.")
    for field in ("team_id", "key_id"):
        if not isinstance(data[field], str) or not re.fullmatch(r"[A-Z0-9]{10}", data[field]):
            raise ValueError("Team ID and Key ID must each be 10 uppercase letters or digits.")
    pem = data["private_key"]
    try:
        from cryptography.exceptions import UnsupportedAlgorithm
        from cryptography.hazmat.primitives import serialization
    except ImportError:
        raise ValueError("Apple Music signing support is unavailable.") from None

    try:
        if not isinstance(pem, str) or not 0 < len(pem) <= 4096:
            raise ValueError()
        key = _private_key(pem.strip())
    except (TypeError, ValueError, UnsupportedAlgorithm):
        raise ValueError("Enter a valid P-256 MusicKit private key.") from None
    canonical = key.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption()).decode("ascii")
    return dict(data, private_key=canonical)


def _status(account):
    configured = bool(account.get("config"))
    state = account.get("state", "not_connected" if configured else "not_configured")
    return {
        "state": state,
        "configured": configured,
        "connected": bool(account.get("user_token")),
        "message": _MESSAGES[state],
        "last_checked": account.get("last_checked"),
        "error": account.get("error"),
        "last_error_http_status": account.get("last_error_http_status"),
        "track": account.get("track"),
    }


def _safe_text(text, limit, secrets):
    if not isinstance(text, str) or any(secret in text for secret in secrets):
        return ""
    return "".join(" " if unicodedata.category(char) in ("Cc", "Cs") else char
                   for char in text[:limit]).strip()


def _parse_track(body, secrets):
    try:
        data = json.loads(body)["data"]
        if not isinstance(data, list):
            raise ValueError()
    except (KeyError, TypeError, ValueError, RecursionError):
        raise _InvalidResponse() from None
    if not data:
        return None, ""
    item = data[0]
    if not isinstance(item, dict) or item.get("type") not in ("songs", "library-songs"):
        raise _InvalidResponse()
    attributes = item.get("attributes", {})
    if not isinstance(attributes, dict):
        raise _InvalidResponse()

    def attr(name, limit=256):
        return _safe_text(attributes.get(name), limit, secrets)

    track_id = _safe_text(item.get("id"), 128, secrets)
    if not track_id:
        raise _InvalidResponse()
    duration = attributes.get("durationInMillis")
    track_number = attributes.get("trackNumber")
    year = attr("releaseDate")[:4]
    genres = attributes.get("genreNames")
    url = attr("url", 2049)
    art = attributes.get("artwork")
    template = art.get("url") if isinstance(art, dict) else None
    art_url = ""
    if isinstance(template, str) and len(template) <= 2048 and not any(s in template for s in secrets):
        art_url = template.replace("{w}", "128").replace("{h}", "128").replace("{f}", "jpg")
        art_url = art_url.replace("{c}", "bb")
        if "{" in art_url or "}" in art_url:
            art_url = ""
    return {
        "id": track_id,
        "title": attr("name"),
        "artist": attr("artistName"),
        "album": attr("albumName"),
        "duration_s": duration / 1000 if type(duration) in (int, float) and 0 <= duration <= 86400000 else None,
        "release_year": year if re.fullmatch(r"[0-9]{4}", year) else "",
        "genre": _safe_text(genres[0], 128, secrets) if isinstance(genres, list) and genres else "",
        "track_number": track_number if type(track_number) is int and 0 < track_number <= 9999 else None,
        "url": url if _https_host(url) == "music.apple.com" else "",
        "artwork": None,
    }, art_url


def _decode_artwork(body):
    from PIL import Image

    if len(body) > ARTWORK_LIMIT:
        raise _InvalidResponse()
    try:
        source = Image.open(io.BytesIO(body))
    except Image.DecompressionBombError:
        raise _InvalidResponse() from None
    with source:
        if max(source.size) > ARTWORK_DIMENSION_LIMIT:
            raise _InvalidResponse()
        # Fit the entire cover inside the art square without distorting its colors.
        cover = source.convert("RGB")
        cover.thumbnail((32, 32), Image.Resampling.LANCZOS)
        if max(cover.size) < 32:
            scale = 32 / max(cover.size)
            size = tuple(max(1, round(length * scale)) for length in cover.size)
            cover = cover.resize(size, Image.Resampling.LANCZOS)
        canvas = Image.new("RGB", (32, 32))
        canvas.paste(cover, ((32 - cover.width) // 2, (32 - cover.height) // 2))
        accent = cover.resize((1, 1), Image.Resampling.BOX).tobytes().hex().upper()
    return {"rgb": canvas.tobytes().hex(), "accent": f"#{accent}"}


def _retry_deadline(value, now):
    from email.utils import parsedate_to_datetime

    try:
        value = value.strip()
        if value.isascii() and value.isdecimal():
            return math.ceil(now) + max(60, int(value))
        date = parsedate_to_datetime(value)
        if date.tzinfo is None:
            date = date.replace(tzinfo=timezone.utc)
        return max(now + 60, date.timestamp())
    except (AttributeError, OSError, OverflowError, TypeError, ValueError):
        return now + 60


class Store:
    def __init__(self, root):
        self.directory = Path(root) / "music"
        self.account_path = self.directory / "account.json"
        self.artwork_path = self.directory / "artwork"

    @contextmanager
    def _lock(self):
        self.directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.directory.chmod(0o700)
        fd = os.open(self.directory / "lock", os.O_CREAT | os.O_RDWR, 0o600)
        with os.fdopen(fd, "rb") as handle:
            fcntl.flock(handle, fcntl.LOCK_EX)
            for temp in self.directory.glob(".account.json-*"):
                temp.unlink(missing_ok=True)
            yield

    def _clear_artwork(self):
        if self.artwork_path.exists():
            shutil.rmtree(self.artwork_path)

    def status(self):
        return _status(_load_json(self.account_path))

    def configure(self, data):
        config = _configure_data(data)
        with self._lock():
            account = _load_json(self.account_path)
            if account.get("config") != config:
                self._clear_artwork()
                account = {"config": config}
                _save_json(self.account_path, account)
            return _status(account)

    def developer_token(self, origin=None):
        config = _load_json(self.account_path).get("config")
        if not config:
            raise ValueError(_MESSAGES["not_configured"])
        if origin is not None and _https_host(origin) is None:
            raise ValueError("Provide a valid HTTPS origin.")
        try:
            return _sign(config, origin)
        except (ImportError, KeyError, TypeError, ValueError):
            raise ValueError("Apple Music could not sign a developer token.") from None

    def connect(self, user_token):
        if (not isinstance(user_token, str) or not 0 < len(user_token) <= 16384
                or not user_token.strip() or not all(ord(char) <= 255 for char in user_token)
                or any(unicodedata.category(char) == "Cc" for char in user_token)):
            raise ValueError("Provide a valid Music User Token.")
        with self._lock():
            account = _load_json(self.account_path)
            if not account.get("config") or account.get("rate_until", 0) > time.time():
                return _status(account)
            return self._check(account, user_token, connecting=True)

    def disconnect(self):
        with self._lock():
            self.account_path.unlink(missing_ok=True)
            self._clear_artwork()
            return _status({})

    def poll(self, force=False):
        with self._lock():
            account = _load_json(self.account_path)
            now = time.time()
            token = account.get("user_token")
            next_check = account.get("next_check", 0)
            # Older versions persisted up to sixteen minutes of 401 backoff.
            # Let the first upgraded poll recover without inheriting that wait.
            if account.get("last_error_http_status") == 401 and next_check > now + AUTH_RETRY_MAX:
                next_check = now
            if (not token or account.get("rate_until", 0) > now
                    or (not force and next_check > now)):
                return _status(account)
            return self._check(account, token, connecting=False)

    def _history_request(self, headers):
        # Apple has intermittently rejected valid credentials, then accepted the
        # identical request. Retry only that 401 case, within one shared budget.
        deadline = time.monotonic() + TIMEOUT
        last_error = None
        for attempt in range(len(AUTH_RETRY_DELAYS) + 1):
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                if last_error is not None:
                    raise last_error
                raise TimeoutError()
            try:
                return _request(HISTORY_URL, limit=HISTORY_LIMIT, headers=headers,
                                timeout=min(TIMEOUT, remaining))
            except _HTTPStatus as exc:
                if exc.code != 401 or attempt == len(AUTH_RETRY_DELAYS):
                    raise
                last_error = exc
                delay = AUTH_RETRY_DELAYS[attempt]
                if time.monotonic() + delay >= deadline:
                    raise
                time.sleep(delay)

    def _check(self, account, token, *, connecting):
        replacing = connecting and token != account.get("user_token")
        try:
            developer_token = _sign(account["config"])
            body = self._history_request({
                "Authorization": f"Bearer {developer_token}",
                "Music-User-Token": token,
                "Accept": "application/json",
            })
            pem = account["config"]["private_key"]
            secrets = (token, developer_token, pem, *pem.splitlines())
            track, art_url = _parse_track(body, secrets)
        except _HTTPStatus as exc:
            self._failed(account, exc, replacing=replacing)
        except (OSError, HTTPException, _InvalidResponse, ImportError, KeyError, ValueError):
            self._failed(account)
        else:
            checked = time.time()
            if replacing:
                self._clear_artwork()
            if track is not None:
                track["artwork"] = self._artwork(art_url)
                previous = account.get("track") or {}
                identity = ("id", "title", "artist", "album")
                same_track = not replacing and all(track[field] == previous.get(field) for field in identity)
                observed = previous.get("observed_at") if same_track else None
                track["observed_at"] = observed or datetime.fromtimestamp(time.time(), timezone.utc).isoformat()
            account.update(
                user_token=token, state="ready" if track is not None else "empty", error=None,
                last_error_http_status=None,
                track=track, last_checked=datetime.fromtimestamp(checked, timezone.utc).isoformat(),
                next_check=max(checked + POLL_INTERVAL, time.time()), failures=0, rate_until=0,
            )
        _save_json(self.account_path, account)
        return _status(account)

    def _failed(self, account, exc=None, *, replacing=False):
        now = time.time()
        account["last_error_http_status"] = exc.code if exc else None
        # Apple distinguishes developer authentication (401) from subscriber
        # authentication (403). A bad app token must not destroy user consent.
        if exc and exc.code == 403:
            if replacing and account.get("user_token"):
                account["error"] = "Apple Music could not verify the new account."
                return
            account.pop("user_token", None)
            account.update(state="reconnect", track=None, error="Apple rejected the account authorization (HTTP 403). Reconnect Apple Music.")
            self._clear_artwork()
            return
        if exc and exc.code == 429:
            account["rate_until"] = _retry_deadline(exc.retry_after, now)
            message = "Apple Music is rate limiting requests. Try again later."
        else:
            failures = min(account.get("failures", 0) + 1, 6)
            delay = ERROR_RETRY_BASE * 2 ** (failures - 1)
            if exc and exc.code == 401:
                delay = min(delay, AUTH_RETRY_MAX)
            account.update(failures=failures, next_check=now + delay)
            message = "Apple Music could not be reached or returned an invalid response."
            if exc and exc.code == 401:
                message = "Apple rejected the developer credentials (HTTP 401). "
                message += ("Your account connection has been kept; Desk Matrix will retry automatically."
                            if account.get("user_token") else "Check the MusicKit key setup.")
        account.update(state="error", error=message)

    def _artwork(self, url):
        if not _artwork_url_allowed(url):
            return None
        path = self.artwork_path / (hashlib.sha256(url.encode()).hexdigest() + ".json")
        try:
            self.artwork_path.mkdir(mode=0o700, exist_ok=True)
            now = time.time()
            entries = []
            for entry in self.artwork_path.iterdir():
                stamp = entry.stat().st_mtime
                if entry.suffix != ".json" or now - stamp >= ARTWORK_CACHE_AGE:
                    entry.unlink()
                else:
                    entries.append((stamp, entry))
            cached = _load_json(path)
            if cached:
                os.utime(path, (now, now))
                return cached
            artwork = _decode_artwork(_request(url, limit=ARTWORK_LIMIT))
            for _, entry in sorted(entries)[:max(0, len(entries) - ARTWORK_CACHE_LIMIT + 1)]:
                entry.unlink()
            _save_json(path, artwork)
            os.utime(path, (now, now))
            return artwork
        except (HTTPException, _HTTPStatus, _InvalidResponse, ImportError, OSError, ValueError):
            return None

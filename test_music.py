import base64
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from email.utils import formatdate
import hashlib
import io
import json
from pathlib import Path
import stat
import tempfile
import threading
import unittest
from unittest.mock import MagicMock, patch
from urllib.request import HTTPSHandler

import music

try:
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec, utils
    from PIL import Image
except ImportError:
    ec = Image = None


def decode(segment):
    return base64.urlsafe_b64decode(segment + "=" * (-len(segment) % 4))


def history(**attributes):
    return json.dumps({"data": [{"id": "i.song", "type": "library-songs",
                                 "attributes": attributes}]}).encode()


class MusicStatusTests(unittest.TestCase):
    def test_unconfigured_status_has_no_track(self):
        with tempfile.TemporaryDirectory() as root:
            store = music.Store(root)
            self.assertEqual(store.status()["state"], "not_configured")
            self.assertIsNone(store.poll()["track"])


    def test_artwork_destinations(self):
        rejected = [
            "https://mzstatic.com/cover.jpg",
            "https://is1-ssl.mzstatic.com.example/cover.jpg",
            "https://name:password@is1-ssl.mzstatic.com/cover.jpg",
            "https://is1-ssl.mzstatic.com:444/cover.jpg",
            "http://is1-ssl.mzstatic.com/cover.jpg",
            "https://is1-ssl.mzstatic.com:invalid/cover.jpg",
            "https://is1-ssl.mzstatic.com\n/cover.jpg",
        ]
        for url in rejected:
            with self.subTest(url=url):
                with self.assertRaises(music._InvalidResponse):
                    music._request(url, limit=10)

    def test_live_opener_rejects_redirect_without_reading_body(self):
        for code in (301, 302, 303, 307, 308):
            with self.subTest(code=code):
                response = MagicMock()
                response.code = code
                response.msg = "Redirect"
                response.info.return_value = {
                    "location": "https://is2-ssl.mzstatic.com/cover.jpg",
                    "content-length": str(music.ARTWORK_LIMIT + 1),
                }
                response.read.side_effect = AssertionError("Redirect body was read")
                with patch.object(HTTPSHandler, "https_open", return_value=response) as open_https:
                    with self.assertRaises(music._InvalidResponse):
                        music._request("https://is1-ssl.mzstatic.com/cover.jpg", limit=music.ARTWORK_LIMIT)
                open_https.assert_called_once()
                response.read.assert_not_called()
                response.read1.assert_not_called()
                response.close.assert_called_once()

    def test_streamed_body_size_and_timeout(self):
        with patch("music.build_opener") as build:
            opener = build.return_value
            response = MagicMock()
            opener.open.return_value.__enter__.return_value = response
            response.headers = {"Content-Length": "12"}
            with self.assertRaises(music._InvalidResponse):
                music._request(music.HISTORY_URL, limit=10)
            response.read1.assert_not_called()
            response.headers = {}
            body = io.BytesIO(b"chunked response beyond the requested limit")
            response.read1.side_effect = body.read1
            with self.assertRaises(music._InvalidResponse):
                music._request(music.HISTORY_URL, limit=10)
            self.assertEqual(body.tell(), 11)
            self.assertEqual(opener.open.call_args.kwargs["timeout"], 8)


@unittest.skipUnless(ec is not None and Image is not None, "Music dependencies unavailable")
class MusicTests(unittest.TestCase):
    def setUp(self):
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.root = Path(root.name)
        self.store = music.Store(self.root)
        self.key = ec.generate_private_key(ec.SECP256R1())
        self.config = {
            "team_id": "TEAM123456", "key_id": "KEY1234567",
            "private_key": self.key.private_bytes(
                serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                serialization.NoEncryption()).decode(),
        }
        self.token = "test-user-token"
        self.now = 1700000000
        self.start_patch("music.time.time", lambda: self.now)
        self.sleep = self.start_patch("music.time.sleep")
        self.request = self.start_patch("music._request")
        self.request.return_value = history(name="Été", artistName="Artist", durationInMillis=1500)

    def start_patch(self, name, replacement=None):
        patcher = patch(name) if replacement is None else patch(name, replacement)
        self.addCleanup(patcher.stop)
        return patcher.start()

    def configure(self):
        self.assertEqual(self.store.configure(self.config)["state"], "not_connected")

    def connect(self):
        self.configure()
        result = self.store.connect(self.token)
        self.assertEqual(result["state"], "ready")
        return result

    def test_verify_es256_and_credential_permissions(self):
        self.configure()
        header, claims, signature = self.store.developer_token("https://device.example").split(".")
        self.assertEqual(json.loads(decode(header)), {"alg": "ES256", "kid": "KEY1234567"})
        self.assertEqual(json.loads(decode(claims)), {
            "iss": "TEAM123456", "iat": self.now, "exp": self.now + 3600,
            "origin": ["https://device.example"],
        })
        raw = decode(signature)
        self.assertEqual(len(raw), 64)
        self.key.public_key().verify(
            utils.encode_dss_signature(int.from_bytes(raw[:32], "big"), int.from_bytes(raw[32:], "big")),
            f"{header}.{claims}".encode(), ec.ECDSA(hashes.SHA256()))
        self.assertEqual(stat.S_IMODE((self.root / "music").stat().st_mode), 0o700)
        for entry in (self.root / "music").iterdir():
            self.assertEqual(stat.S_IMODE(entry.stat().st_mode), 0o600)

    def test_stale_track_floor_rate_limit_and_auth_expiry(self):
        first = self.connect()["track"]
        self.assertEqual(first["title"], "Été")
        self.assertEqual(first["duration_s"], 1.5)
        self.assertNotIn(self.token, json.dumps(self.store.status()))
        self.assertNotIn("PRIVATE KEY", json.dumps(self.store.status()))
        args, kwargs = self.request.call_args
        self.assertEqual(args[0], music.HISTORY_URL)
        self.assertEqual(kwargs["headers"]["Music-User-Token"], self.token)
        other = music.Store(self.root)
        self.assertEqual(other.poll()["track"], first)
        self.assertEqual(self.request.call_count, 1)

        self.now += 30
        self.request.side_effect = music._HTTPStatus(429, "1")
        stale = other.poll()
        self.assertEqual(stale["track"], first)
        self.assertTrue(stale["error"])
        self.assertEqual(other.poll(force=True), stale)
        self.assertEqual(self.request.call_count, 2)
        self.now += 60
        self.request.side_effect = music._HTTPStatus(403)
        revoked = other.poll(force=True)
        self.assertEqual(revoked["state"], "reconnect")
        self.assertEqual(revoked["last_error_http_status"], 403)
        self.assertIsNone(revoked["track"])
        self.assertFalse(revoked["connected"])
        self.assertFalse(any(self.token in p.read_text() for p in (self.root / "music").iterdir() if p.is_file()))


    def test_developer_auth_failure_keeps_account_and_recovers_without_consent(self):
        first = self.connect()
        self.now += 30
        self.request.side_effect = music._HTTPStatus(401)
        stale = self.store.poll()
        self.assertEqual(stale["state"], "error")
        self.assertTrue(stale["connected"])
        self.assertEqual(stale["track"], first["track"])
        self.assertEqual(stale["last_checked"], first["last_checked"])
        self.assertEqual(stale["last_error_http_status"], 401)
        self.assertIn("developer", stale["error"].lower())
        self.assertNotIn(self.token, json.dumps(stale))
        attempts = self.request.call_count
        self.request.side_effect = None
        other = music.Store(self.root)
        self.assertEqual(other.poll(), stale)
        self.assertEqual(self.request.call_count, attempts)
        self.now += 30
        recovered = other.poll()
        self.assertEqual(recovered["state"], "ready")
        self.assertTrue(recovered["connected"])
        self.assertIsNone(recovered["error"])
        self.assertIsNone(recovered["last_error_http_status"])
        self.assertEqual(self.request.call_args.kwargs["headers"]["Music-User-Token"], self.token)

    def test_transient_401_recovers_inside_one_poll_without_new_consent(self):
        self.connect()
        self.now += 30
        before = self.request.call_count
        self.request.side_effect = [music._HTTPStatus(401), music._HTTPStatus(401), history(name="Recovered")]
        result = self.store.poll()
        self.assertEqual(result["state"], "ready")
        self.assertEqual(result["track"]["title"], "Recovered")
        self.assertIsNone(result["last_error_http_status"])
        self.assertEqual(self.request.call_count - before, 3)
        calls = self.request.call_args_list[-3:]
        self.assertTrue(all(c.kwargs["headers"] == calls[0].kwargs["headers"] for c in calls))
        self.assertEqual([c.args[0] for c in self.sleep.call_args_list], [0.5, 1.5])
        for call in calls:
            self.assertGreater(call.kwargs["timeout"], 0)
            self.assertLessEqual(call.kwargs["timeout"], 8)

    def test_persistent_401_stops_after_three_attempts_and_keeps_account(self):
        first = self.connect()
        self.now += 30
        before = self.request.call_count
        self.request.side_effect = music._HTTPStatus(401)
        failed = self.store.poll()
        self.assertEqual(self.request.call_count - before, 3)
        self.assertEqual(failed["state"], "error")
        self.assertTrue(failed["connected"])
        self.assertEqual(failed["track"], first["track"])
        self.assertEqual(failed["last_error_http_status"], 401)
        attempts = self.request.call_count
        self.assertEqual(self.store.poll(), failed)
        self.assertEqual(self.request.call_count, attempts)
        for _ in range(6):
            self.now += 120
            self.store.poll()
        saved = json.loads(self.store.account_path.read_text())
        self.assertEqual(saved["next_check"] - self.now, 120)

    def test_failed_manual_check_preserves_automatic_backoff(self):
        first = self.connect()
        self.request.side_effect = music._HTTPStatus(401)
        self.now += 5
        self.store.poll()
        self.now += 30
        self.store.poll()
        scheduled = json.loads(self.store.account_path.read_text())
        self.assertEqual(scheduled["failures"], 2)
        self.now += 50

        result = self.store.poll(force=True)
        saved = json.loads(self.store.account_path.read_text())
        self.assertEqual(result["last_error_http_status"], 401)
        self.assertTrue(result["connected"])
        self.assertEqual(result["track"], first["track"])
        self.assertEqual(saved["next_check"], scheduled["next_check"])
        self.assertEqual(saved["failures"], 2)
        record = self.store.diagnostics()["records"][0]
        self.assertEqual(record["source"], "manual")
        self.assertEqual(record["retry_in_s"], 10)

        self.request.side_effect = None
        self.now += 10
        self.assertEqual(music.Store(self.root).poll()["state"], "ready")

    def test_manual_network_failure_preserves_normal_poll_deadline(self):
        self.connect()
        scheduled = json.loads(self.store.account_path.read_text())["next_check"]
        self.now += 1
        self.request.side_effect = TimeoutError()
        result = self.store.poll(force=True)
        saved = json.loads(self.store.account_path.read_text())
        self.assertEqual(result["state"], "error")
        self.assertEqual(saved["next_check"], scheduled)
        self.assertEqual(saved["failures"], 0)

        self.request.side_effect = None
        self.now += 4
        self.assertEqual(self.store.poll()["state"], "ready")

    def test_manual_check_still_honors_rate_limit_and_account_denial(self):
        self.connect()
        self.request.side_effect = music._HTTPStatus(429, "3600")
        result = self.store.poll(force=True)
        self.assertEqual(result["last_error_http_status"], 429)
        attempts = self.request.call_count
        self.now += 120
        self.assertEqual(self.store.poll(force=True), result)
        self.assertEqual(self.store.poll(), result)
        self.assertEqual(self.request.call_count, attempts)

        self.now += 3480
        self.request.side_effect = music._HTTPStatus(403)
        denied = self.store.poll(force=True)
        self.assertEqual(denied["state"], "reconnect")
        self.assertFalse(denied["connected"])

    def test_auth_retry_respects_request_budget(self):
        self.configure()
        self.request.side_effect = music._HTTPStatus(401)
        # The first response used almost all of the shared eight-second budget.
        with patch("music.time.monotonic", side_effect=[100.0, 100.0, 107.9]):
            failed = self.store.connect(self.token)
        self.assertEqual(failed["last_error_http_status"], 401)
        self.assertEqual(self.request.call_count, 1)
        self.sleep.assert_not_called()

    def test_delayed_worker_does_not_start_request_after_budget(self):
        self.configure()
        self.request.side_effect = music._HTTPStatus(401)
        clock = iter([100.0, 100.0, 100.1, 109.0])
        with patch("music.time.monotonic", side_effect=lambda: next(clock, 109.0)):
            result = self.store.connect(self.token)
        self.assertEqual(result["last_error_http_status"], 401)
        self.assertEqual(self.request.call_count, 1)

    def test_account_denial_is_not_retried(self):
        self.connect()
        self.now += 30
        before = self.request.call_count
        self.request.side_effect = music._HTTPStatus(403)
        result = self.store.poll()
        self.assertEqual(self.request.call_count - before, 1)
        self.assertEqual(result["state"], "reconnect")
        self.assertFalse(result["connected"])
        self.sleep.assert_not_called()

    def test_rate_limit_during_auth_retry_stops_and_honors_deadline(self):
        self.connect()
        self.now += 30
        before = self.request.call_count
        self.request.side_effect = [music._HTTPStatus(401), music._HTTPStatus(429, "3600")]
        result = self.store.poll()
        self.assertEqual(result["last_error_http_status"], 429)
        self.assertEqual(self.request.call_count - before, 2)
        self.request.side_effect = None
        self.now += 120
        self.assertEqual(self.store.poll(force=True), result)
        self.assertEqual(self.request.call_count - before, 2)

    def test_upgrade_retries_old_long_auth_backoff_but_keeps_rate_limit(self):
        self.connect()
        original = json.loads(self.store.account_path.read_text())
        for limited in (False, True):
            with self.subTest(rate_limited=limited):
                saved = dict(original, state="error", last_error_http_status=401,
                             next_check=self.now + 960, failures=6,
                             rate_until=self.now + 3600 if limited else 0)
                with self.store._lock():
                    music._save_json(self.store.account_path, saved)
                before = self.request.call_count
                result = music.Store(self.root).poll()
                self.assertEqual(result["state"], "error" if limited else "ready")
                self.assertEqual(self.request.call_count - before, 0 if limited else 1)

    def test_active_provider_refreshes_every_five_seconds_but_keeps_error_backoff(self):
        from settings import Settings
        from providers import Providers
        from test_providers import InlineExecutor

        self.connect()
        provider = Providers(Settings(), state_dir=self.root, executor=InlineExecutor(),
                             now_fn=lambda: self.now, monotonic_fn=lambda: self.now)
        self.addCleanup(provider.close)
        provider.update({"music"})
        self.now += 4
        provider.update({"music"})
        self.assertEqual(self.request.call_count, 1)
        self.now += 1
        self.request.return_value = history(name="Next track")
        provider.update({"music"})
        self.assertEqual(self.request.call_count, 2)
        self.assertEqual(provider.snapshot()["music"]["track"]["title"], "Next track")

        self.now += 5
        provider.update(set())
        self.assertEqual(self.request.call_count, 2)
        self.request.side_effect = music._HTTPStatus(401)
        provider.update({"music"})
        self.assertEqual(self.request.call_count, 5)
        self.now += 5
        provider.update({"music"})
        self.assertEqual(self.request.call_count, 5)
        self.now += 20
        provider.update({"music"})
        self.assertEqual(self.request.call_count, 5)
        self.now += 5
        provider.update({"music"})
        self.assertEqual(self.request.call_count, 8)

    def test_request_log_distinguishes_sources_and_never_records_credentials(self):
        self.connect()
        path = self.root / "music" / "requests.jsonl"
        self.assertTrue(path.exists(), "connection checks should record safe request diagnostics")
        first_jwt = self.request.call_args.kwargs["headers"]["Authorization"].removeprefix("Bearer ")
        self.now += 5
        self.store.poll()
        self.store.poll(force=True)
        records = [json.loads(line) for line in path.read_text().splitlines()]
        self.assertEqual([r["source"] for r in records], ["connect", "automatic", "manual"])
        self.assertEqual(records[-1]["attempts"][0]["status"], 200)
        self.assertFalse(any(secret in path.read_text() for secret in (self.token, first_jwt, "PRIVATE KEY")))
        self.assertNotIn("Été", path.read_text())
        self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)

    def test_log_keeps_each_retry_and_logging_can_be_disabled(self):
        self.connect()
        path = self.root / "music" / "requests.jsonl"
        self.assertTrue(path.exists())
        self.now += 5
        self.request.side_effect = [music._HTTPStatus(401), history(name="Recovered")]
        self.store.poll()
        record = json.loads(path.read_text().splitlines()[-1])
        self.assertEqual([a["status"] for a in record["attempts"]], [401, 200])
        self.assertEqual(record["result"], "success")
        self.store.set_logging(False)
        previous = path.read_bytes()
        self.request.side_effect = None
        self.now += 5
        self.store.poll()
        self.assertEqual(path.read_bytes(), previous)
        self.assertFalse(self.store.diagnostics()["enabled"])
        self.store.clear_log()
        self.assertEqual(self.store.diagnostics()["records"], [])

    def test_developer_probe_omits_user_token_and_keeps_history_state(self):
        before = self.connect()
        self.request.reset_mock()
        result = self.store.probe_developer()
        self.assertTrue(result["probe"]["ok"])
        self.assertEqual(self.request.call_args.args[0], music.DEVELOPER_TEST_URL)
        self.assertNotIn("Music-User-Token", self.request.call_args.kwargs["headers"])
        self.assertEqual(self.store.status(), before)
        self.assertEqual(result["records"][0]["source"], "developer_test")
        self.assertNotIn(self.token, json.dumps(result))
        self.assertNotIn("PRIVATE KEY", json.dumps(result))

    def test_developer_probe_rate_limit_blocks_further_checks(self):
        self.connect()
        self.request.side_effect = music._HTTPStatus(429, "3600")
        result = self.store.probe_developer()
        self.assertEqual(result["probe"]["status"], 429)
        attempts = self.request.call_count
        self.assertEqual(self.store.probe_developer()["probe"]["error"], "rate_limit_wait")
        self.store.poll(force=True)
        self.assertEqual(self.request.call_count, attempts)

    def test_response_metadata_is_allowlisted(self):
        info = music._response_info({
            "X-Apple-Request-UUID": "daf7bd24-2003-e490-bbf2-62ce39b6c152",
            "Date": formatdate(self.now, usegmt=True), "Authorization": self.token,
        }, 401)
        self.assertEqual(info["status"], 401)
        self.assertEqual(info["server_clock_delta_s"], 0)
        self.assertNotIn(self.token, json.dumps(info))
        self.assertNotIn("apple_request_id", music._response_info({"X-Apple-Request-UUID": self.token}))

    def test_first_connection_developer_rejection_is_not_account_expiry(self):
        self.configure()
        self.request.side_effect = music._HTTPStatus(401)
        failed = self.store.connect(self.token)
        self.assertEqual(failed["state"], "error")
        self.assertEqual(failed["last_error_http_status"], 401)
        self.assertFalse(failed["connected"])
        self.assertIn("developer", failed["error"].lower())
        self.request.side_effect = None
        connected = self.store.connect(self.token)
        self.assertTrue(connected["connected"])
        self.assertIsNone(connected["last_error_http_status"])

    def test_long_retry_after_blocks_normal_and_forced_polls(self):
        self.connect()
        for header_format in (lambda _: "3600", lambda deadline: formatdate(deadline, usegmt=True)):
            with self.subTest(header_format=header_format):
                self.now += 30
                deadline = self.now + 3600
                self.request.side_effect = music._HTTPStatus(429, header_format(deadline))
                stale = self.store.poll()
                self.assertEqual(stale["state"], "error")
                check_count = self.request.call_count
                self.request.side_effect = None
                self.now = deadline - 1
                other = music.Store(self.root)
                self.assertEqual(other.poll(), stale)
                self.assertEqual(other.poll(force=True), stale)
                self.assertEqual(self.request.call_count, check_count)
                self.now = deadline
                self.assertEqual(other.poll()["state"], "ready")
                self.assertEqual(self.request.call_count, check_count + 1)

    def test_observed_at_changes_only_for_a_new_track_or_account(self):
        def iso_time():
            return datetime.fromtimestamp(self.now, timezone.utc).isoformat()

        def process_art(_url):
            self.now += 2

        with patch.object(self.store, "_artwork", side_effect=process_art):
            first = self.connect()["track"]
            self.assertEqual(first["observed_at"], iso_time())
            self.assertNotIn("played_at", first)

            self.now += 30
            self.request.return_value = history(name="Été", artistName="Artist", durationInMillis=3000)
            repeated = self.store.poll()["track"]
            self.assertEqual(repeated["duration_s"], 3)
            self.assertEqual(repeated["observed_at"], first["observed_at"])

            self.now += 30
            self.request.return_value = history(name="Été", artistName="Artist", albumName="New album")
            changed = self.store.poll()["track"]
            self.assertEqual(changed["id"], first["id"])
            self.assertEqual(changed["observed_at"], iso_time())

            self.now += 30
            self.assertEqual(self.store.connect(self.token)["track"]["observed_at"], changed["observed_at"])
            self.assertEqual(self.store.connect("different-user-token")["track"]["observed_at"], iso_time())

    def test_generic_error_keeps_last_good_and_backoff_then_empty(self):
        latest = self.connect()
        self.now += 30
        self.request.side_effect = TimeoutError("error containing a secret test-user-token")
        stale = self.store.poll()
        self.assertEqual(stale["state"], "error")
        self.assertEqual(stale["track"], latest["track"])
        self.assertEqual(stale["last_checked"], latest["last_checked"])
        self.assertNotIn(self.token, json.dumps(stale))
        self.assertEqual(self.store.poll(), stale)
        self.assertEqual(self.request.call_count, 2)
        self.now += 30
        self.request.side_effect = None
        self.request.return_value = b'{"data":[]}'
        empty = self.store.poll()
        self.assertEqual(empty["state"], "empty")
        self.assertIsNone(empty["track"])
        self.assertIsNone(empty["error"])
        self.assertTrue(empty["connected"])

    def test_metadata_url_and_secret_filtering(self):
        self.configure()
        self.request.return_value = history(
            name=self.token, album="Album", artistName="A" * 500,
            url="https://music.apple.com.example/song", trackNumber=True,
            releaseDate="2026-03-15", genreNames=["Jazz"], durationInMillis=-3,
            artwork={"url": "https://localhost/example.jpg"},
        )
        track = self.store.connect(self.token)["track"]
        self.assertEqual(track["title"], "")
        self.assertEqual(len(track["artist"]), 256)
        self.assertEqual(track["release_year"], "2026")
        self.assertEqual(track["genre"], "Jazz")
        self.assertEqual(track["url"], "")
        self.assertIsNone(track["track_number"])
        self.assertIsNone(track["duration_s"])
        self.assertIsNone(track["artwork"])
        self.assertEqual(self.request.call_count, 1)

    def test_failed_verification_and_replacement(self):
        self.configure()
        with self.assertRaises(ValueError):
            self.store.connect("bad\ntoken")
        self.request.side_effect = music._HTTPStatus(403)
        self.assertEqual(self.store.connect(self.token)["state"], "reconnect")
        self.assertFalse(self.store.status()["connected"])
        self.request.side_effect = None
        self.assertEqual(self.store.connect(self.token)["state"], "ready")
        with self.assertRaises(ValueError):
            self.store.configure(dict(self.config, key_id="bad"))
        self.assertEqual(self.store.status()["state"], "ready")
        self.store.configure(dict(self.config, key_id="REPLACED12"))
        self.assertEqual(self.store.status()["state"], "not_connected")
        self.assertIsNone(self.store.status()["track"])
        self.assertEqual(self.store.disconnect()["state"], "not_configured")
        self.assertEqual(list((self.root / "music").iterdir()), [self.root / "music" / "lock"])

    def test_disconnect_serializes_with_poll_but_status_stays_available(self):
        first = self.connect()
        entered, release, disconnect_started = threading.Event(), threading.Event(), threading.Event()

        def fetch(*args, **kwargs):
            entered.set()
            if not release.wait(3):
                raise RuntimeError("test did not release request")
            return history(name="Second")

        def disconnect():
            disconnect_started.set()
            return music.Store(self.root).disconnect()

        self.request.side_effect = fetch
        with ThreadPoolExecutor(max_workers=3) as workers:
            polling = workers.submit(self.store.poll, True)
            try:
                self.assertTrue(entered.wait(2))
                disconnecting = workers.submit(disconnect)
                self.assertTrue(disconnect_started.wait(2))
                self.assertEqual(workers.submit(self.store.status).result(timeout=1), first)
                self.assertFalse(disconnecting.done())
            finally:
                release.set()
            self.assertEqual(polling.result(timeout=2)["track"]["title"], "Second")
            self.assertEqual(disconnecting.result(timeout=2)["state"], "not_configured")
        self.assertIsNone(self.store.status()["track"])

    def test_artwork_cache_and_bounds(self):
        self.configure()
        image = io.BytesIO()
        Image.new("RGB", (128, 64), (50, 100, 150)).save(image, format="PNG")
        template = "https://is1-ssl.mzstatic.com/image/{w}x{h}.{f}"
        art_url = "https://is1-ssl.mzstatic.com/image/128x128.jpg"
        history_calls = 0

        def fetch(url, **kwargs):
            nonlocal history_calls
            if url == music.HISTORY_URL:
                history_calls += 1
                return history(name=f"Song {history_calls}", artwork={"url": template})
            self.assertEqual(url, art_url)
            self.assertEqual(kwargs["limit"], 2 * 1024 * 1024)
            self.assertNotIn("headers", kwargs)
            return image.getvalue()

        self.request.side_effect = fetch
        first = self.store.connect(self.token)["track"]
        self.assertEqual(len(first["artwork"]["rgb"]), 6144)
        self.assertIn("326496", first["artwork"]["rgb"])
        self.assertEqual(first["artwork"]["accent"], "#326496")
        second = self.store.poll(force=True)["track"]
        self.assertEqual(second["artwork"], first["artwork"])
        self.assertNotEqual(second["title"], first["title"])
        self.assertEqual(self.request.call_count, 3)
        cache = self.root / "music" / "artwork"
        self.assertTrue((cache / (hashlib.sha256(art_url.encode()).hexdigest() + ".json")).is_file())
        for index in range(18):
            other = f"https://is1-ssl.mzstatic.com/{index}/128x128.jpg"
            self.request.side_effect = lambda url, **kwargs: (
                history(artwork={"url": other}) if url == music.HISTORY_URL else image.getvalue())
            self.store.poll(force=True)
        self.assertEqual(len(list(cache.iterdir())), 16)

        image = io.BytesIO()
        Image.new("RGB", (2049, 10)).save(image, format="PNG")
        self.request.side_effect = lambda url, **kwargs: (
            history(artwork={"url": template + "?next=1"}) if url == music.HISTORY_URL else image.getvalue())
        self.assertIsNone(self.store.poll(force=True)["track"]["artwork"])
        self.store.disconnect()
        self.assertFalse(cache.exists())


if __name__ == "__main__":
    unittest.main()

from datetime import datetime, timezone
import json
from pathlib import Path
import stat
import tempfile
import unittest
from unittest.mock import patch

import music_diagnostics as diagnostics


def record(number=0):
    return {"id": f"{number:032x}", "at": datetime.fromtimestamp(1700000000 + number, timezone.utc).isoformat(),
            "source": "automatic", "result": "success", "private_key": "secret", "track": "Private song",
            "attempts": [{"status": 200, "duration_ms": 10, "headers": {"Authorization": "secret"},
                          "apple_request_id": "daf7bd24-2003-e490-bbf2-62ce39b6c152"}]}


class DiagnosticsTests(unittest.TestCase):
    def test_rotates_bounded_files_and_returns_newest_allowlisted_records(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(diagnostics, "MAX_BYTES", 1200):
            log = diagnostics.Log(tmp)
            for number in range(20):
                log.append(record(number))
            rows = log.records()
            self.assertEqual(rows[0]["id"], f"{19:032x}")
            self.assertEqual(rows[0]["attempts"][0]["apple_request_id"], "daf7bd24-2003-e490-bbf2-62ce39b6c152")
            self.assertLess(len(rows), 20)
            self.assertNotIn("secret", json.dumps(rows))
            self.assertNotIn("Private song", json.dumps(rows))
            for path in Path(tmp).iterdir():
                self.assertLessEqual(path.stat().st_size, 1200)
                self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
            log.clear()
            self.assertEqual(log.records(), [])

    def test_corrupt_and_extra_fields_cannot_escape_through_read_or_export(self):
        with tempfile.TemporaryDirectory() as tmp:
            log = diagnostics.Log(tmp)
            raw = record()
            raw["attempts"][0]["apple_request_id"] = "secret-user-token"
            raw["token_fingerprint"] = "secret-jwt"
            log.path.write_text(json.dumps(raw) + '\n{"broken"\n' + json.dumps(dict(raw, source=[])) + '\n')
            data = log.records()
            self.assertEqual(len(data), 1)
            self.assertNotIn("secret", json.dumps(data))
            self.assertNotIn("track", data[0])

    def test_logging_failure_cannot_interrupt_the_caller(self):
        with tempfile.TemporaryDirectory() as tmp:
            log = diagnostics.Log(Path(tmp) / "not-created")
            log.append(record())
            self.assertEqual(log.records(), [])

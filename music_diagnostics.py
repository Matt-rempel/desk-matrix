"""Bounded, allowlisted Apple Music request diagnostics; never store request bodies."""

from datetime import datetime, timezone
import json
import math
import os
from pathlib import Path
import re
import uuid

MAX_BYTES = 128 * 1024
MAX_RECORDS = 200
SOURCES = {"automatic", "manual", "connect", "developer_test"}
ERRORS = {"http", "timeout", "network", "invalid_response", "signing", "unknown"}


def _number(value, low, high):
    return type(value) in (int, float) and low <= value <= high and math.isfinite(value)


def _timestamp(value):
    if not isinstance(value, str) or not re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d{1,6})?\+00:00", value):
        return None
    try:
        return datetime.fromisoformat(value).astimezone(timezone.utc).isoformat()
    except ValueError:
        return None


def _choice(value, choices):
    return isinstance(value, str) and value in choices


def sanitize(record):
    if not isinstance(record, dict) or not _choice(record.get("source"), SOURCES):
        return None
    timestamp = _timestamp(record.get("at"))
    if not timestamp or not _choice(record.get("result"), ("success", "failed")):
        return None
    clean = {"at": timestamp, "source": record["source"], "result": record["result"], "attempts": []}
    for name in ("id", "token_fingerprint", "credential_fingerprint"):
        value = record.get(name)
        length = 32 if name == "id" else 12
        if isinstance(value, str) and re.fullmatch(r"[0-9a-f]{%d}" % length, value):
            clean[name] = value
    for name in ("python_version",):
        value = record.get(name)
        if isinstance(value, str) and re.fullmatch(r"\d{1,2}\.\d{1,2}\.\d{1,3}", value):
            clean[name] = value
    if _choice(record.get("runtime"), ("venv", "system")):
        clean["runtime"] = record["runtime"]
    for name in ("duration_ms", "retry_in_s", "token_age_s", "token_lifetime_s"):
        value = record.get(name)
        if _number(value, -86400 if name == "token_age_s" else 0, 86400000):
            clean[name] = round(value)
    if _choice(record.get("error"), ERRORS):
        clean["error"] = record["error"]
    attempts = record.get("attempts")
    for raw in attempts[:3] if isinstance(attempts, list) else []:
        if not isinstance(raw, dict):
            continue
        attempt = {"number": len(clean["attempts"]) + 1}
        if type(raw.get("status")) is int and 100 <= raw["status"] <= 599:
            attempt["status"] = raw["status"]
        if _choice(raw.get("error"), ERRORS):
            attempt["error"] = raw["error"]
        if _number(raw.get("duration_ms"), 0, 86400000):
            attempt["duration_ms"] = round(raw["duration_ms"])
        if _number(raw.get("server_clock_delta_s"), -864000, 864000):
            attempt["server_clock_delta_s"] = round(raw["server_clock_delta_s"], 2)
        value = raw.get("apple_request_id")
        if isinstance(value, str) and re.fullmatch(r"[0-9a-fA-F-]{36}", value):
            try:
                attempt["apple_request_id"] = str(uuid.UUID(value))
            except ValueError:
                pass
        clean["attempts"].append(attempt)
    return clean


class Log:
    def __init__(self, directory):
        self.directory = Path(directory)
        self.path = self.directory / "requests.jsonl"
        self.previous = self.directory / "requests.previous.jsonl"

    def append(self, record):
        # Called under the music Store's cross-process lock. Diagnostics must
        # never make playback fail if the disk is unavailable.
        clean = sanitize(record)
        if clean is None:
            return
        try:
            data = (json.dumps(clean, separators=(",", ":"), allow_nan=False) + "\n").encode()
            if self.path.exists() and self.path.stat().st_size + len(data) > MAX_BYTES:
                self.path.replace(self.previous)
            fd = os.open(self.path, os.O_CREAT | os.O_WRONLY | os.O_APPEND, 0o600)
            with os.fdopen(fd, "ab") as handle:
                os.fchmod(handle.fileno(), 0o600)
                handle.write(data)
        except (OSError, ValueError):
            pass

    def records(self):
        records = []
        # Atomic append/rotation may race a read; tolerate partial final lines.
        for path in (self.previous, self.path):
            try:
                with path.open("rb") as handle:
                    data = handle.read(MAX_BYTES)
                for line in data.splitlines():
                    if len(line) > 8192:
                        continue
                    try:
                        clean = sanitize(json.loads(line))
                    except (ValueError, RecursionError, UnicodeError):
                        continue
                    if clean is not None:
                        records.append(clean)
            except OSError:
                pass
        unique = {record.get("id", record["at"] + record["source"]): record for record in records}
        return sorted(unique.values(), key=lambda record: record["at"], reverse=True)[:MAX_RECORDS]

    def clear(self):
        # Called under the Store lock; only this feature's bounded log files.
        self.path.unlink(missing_ok=True)
        self.previous.unlink(missing_ok=True)

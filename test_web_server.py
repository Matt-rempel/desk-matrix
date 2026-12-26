import http.client
import copy
from datetime import datetime
import json
import os
from pathlib import Path
import socket
import subprocess
import tempfile
from threading import Thread
import time
import unittest
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from unittest.mock import patch

import catalog
import web_server

KEY = "a" * 64
CUSTOM_SCREEN = {"id": "", "name": "Desk", "layout": "two",
                 "slots": [{"block": "time", "color": "#FFFFFF", "options": {}},
                           {"block": "temp", "color": None, "options": {"which": "now"}}],
                 "style": {"palette": "ice", "motion": "still"}, "based_on": None}


class ServerTestCase(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        root = Path(self.directory.name)
        self.settings_path = root / "settings.json"
        self.library_path = root / "library.json"
        self.data_path = root / "data.json"
        (root / "web-token").write_text(KEY)
        (root / "public-host").write_text("flightboard.example.ts.net\n")
        self.update_root = root / "updater"
        self.update_root.mkdir()
        patches = [
            patch.object(web_server, "DEFAULT_PATH", self.settings_path),
            patch.object(web_server, "LIBRARY_PATH", self.library_path),
            patch.object(web_server, "DATA_PATH", self.data_path),
            patch.object(web_server, "STATUS_PATH", root / "status.json"),
            patch.object(web_server, "FLICKER_LIVE_ROOT", root),
            patch.object(web_server, "TOKEN_PATH", root / "web-token"),
            patch.object(web_server, "PUBLIC_HOST_PATH", root / "public-host"),
            patch.object(web_server, "UPDATE_INSTALLED_PATH", self.update_root / "installed.sha"),
            patch.object(web_server, "UPDATE_STATUS_PATH", self.update_root / "status.json"),
            patch.object(web_server, "UPDATE_REQUEST_PATH", root / "update-request.json"),
        ]
        for item in patches:
            item.start()
            self.addCleanup(item.stop)
        web_server._data_cache.update(key=None, data=None)
        web_server._update_cache.update(at=0.0, current="", data=None)
        self.server = web_server.BoundedHTTPServer(("127.0.0.1", 0), web_server.Handler)
        self.thread = Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.base = f"http://127.0.0.1:{self.server.server_port}"

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2)
        self.directory.cleanup()

    def get(self, path, key=KEY):
        headers = {"X-Flightboard-Key": key} if key else {}
        with urlopen(Request(self.base + path, headers=headers)) as response:
            return response.status, response.headers, response.read()

    def get_json(self, path):
        return json.loads(self.get(path)[2])

    def post(self, path, value, origin=None, key=KEY, content_type="application/json", raw=None):
        headers = {"Content-Type": content_type, "Origin": origin or self.base}
        if key:
            headers["X-Flightboard-Key"] = key
        body = raw if raw is not None else json.dumps(value).encode()
        with urlopen(Request(self.base + path, body, headers)) as response:
            return json.load(response)

    def assertStatus(self, code, call, *args, **kwargs):
        with self.assertRaises(HTTPError) as rejected:
            call(*args, **kwargs)
        self.assertEqual(rejected.exception.code, code)
        return json.loads(rejected.exception.read() or b"{}")


class StaticFileTests(ServerTestCase):
    def test_serves_web_directory_with_types_and_csp(self):
        status, headers, body = self.get("/", key=None)
        self.assertEqual(status, 200)
        self.assertEqual(headers["Content-Type"], "text/html; charset=utf-8")
        self.assertEqual(body, (web_server.WEB_DIR / "index.html").read_bytes())
        self.assertIn("script-src 'self'", headers["Content-Security-Policy"])
        self.assertEqual(headers["X-Content-Type-Options"], "nosniff")
        self.assertIn(b'rel="manifest" href="/manifest.webmanifest"', body)
        self.assertIn(b'rel="apple-touch-icon" href="/apple-touch-icon.png"', body)
        for name, content_type in (("app.js", "text/javascript; charset=utf-8"),
                                   ("app.css", "text/css; charset=utf-8"),
                                   ("icon.svg", "image/svg+xml"),
                                   ("sw.js", "text/javascript; charset=utf-8"),
                                   ("view-lineup.js", "text/javascript; charset=utf-8")):
            status, headers, body = self.get("/" + name + "?v=2", key=None)
            self.assertEqual(headers["Content-Type"], content_type)
            self.assertEqual(body, (web_server.WEB_DIR / name).read_bytes())

    def test_pwa_assets_are_public_but_no_settings_are_cached(self):
        status, headers, body = self.get("/manifest.webmanifest", key=None)
        self.assertEqual(status, 200)
        self.assertEqual(headers["Content-Type"], "application/manifest+json")
        manifest = json.loads(body)
        self.assertEqual(manifest["start_url"], "/")
        self.assertEqual(manifest["display"], "standalone")
        self.assertEqual({icon["sizes"] for icon in manifest["icons"]}, {"192x192", "512x512"})
        for name, size in (("icon-192.png", 192), ("icon-512.png", 512),
                           ("apple-touch-icon.png", 180)):
            status, headers, body = self.get("/" + name, key=None)
            self.assertEqual(headers["Content-Type"], "image/png")
            self.assertTrue(body.startswith(b"\x89PNG\r\n\x1a\n"))
            self.assertEqual(int.from_bytes(body[16:20], "big"), size)
            self.assertEqual(int.from_bytes(body[20:24], "big"), size)
        self.assertIn(b"Tailscale", self.get("/offline.html", key=None)[2])
        worker = self.get("/sw.js", key=None)[2]
        self.assertIn(b"event.request.mode !== 'navigate'", worker)
        self.assertNotIn(b"/api/", worker)

    def test_rejects_unknown_and_traversal_paths(self):
        for path in ("/nope.js", "/index.html", "/web_server.py", "/settings.json", "/web-token",
                     "/../web_server.js", "/%2e%2e/web-token", "/..%2fweb_server.py", "/App.js",
                     "/sub/app.js", "/app.js/", "/.js", "/app.json", "//etc/passwd", "/api"):
            with self.subTest(path=path):
                conn = http.client.HTTPConnection("127.0.0.1", self.server.server_port, timeout=5)
                conn.request("GET", path)
                response = conn.getresponse()
                body = response.read()
                conn.close()
                self.assertEqual(response.status, 404)
                self.assertNotIn(KEY.encode(), body)


class ApiTests(ServerTestCase):
    def test_auth_required_on_every_api_route(self):
        for path in ("/api/catalog", "/api/library", "/api/settings", "/api/status"):
            with self.subTest(path=path):
                self.assertStatus(401, self.get, path, key=None)
                self.assertStatus(401, self.get, path, key="b" * 64)
        for path in ("/api/library", "/api/preview", "/api/settings", "/api/display"):
            with self.subTest(path=path):
                self.assertStatus(401, self.post, path, {}, key=None)
                self.assertStatus(403, self.post, path, {}, origin="http://evil.example")
                self.assertStatus(403, self.post, path, {}, origin="https://other.example.ts.net")
                self.assertStatus(415, self.post, path, {}, content_type="text/plain")
        self.assertStatus(404, self.post, "/api/screens", {"action": "clone"})
        self.assertStatus(404, self.get, "/api/screens")

    def test_body_limit(self):
        def raw_post(length, body):
            conn = http.client.HTTPConnection("127.0.0.1", self.server.server_port, timeout=5)
            conn.putrequest("POST", "/api/library")
            for name, value in (("Content-Type", "application/json"), ("Origin", self.base),
                                ("X-Flightboard-Key", KEY), ("Content-Length", str(length))):
                conn.putheader(name, value)
            conn.endheaders()
            conn.send(body)
            response = conn.getresponse()
            data = json.loads(response.read())
            conn.close()
            return response.status, data

        self.assertEqual(raw_post(64 * 1024 + 1, b"{}")[0], 413)
        self.assertEqual(raw_post(0, b"")[0], 400)
        # A request just under the limit is read (and rejected only for its content).
        padding = json.dumps({"action": "unpin", "pad": "x" * (60 * 1024)}).encode()
        status, data = raw_post(len(padding), padding)
        self.assertEqual(status, 400)
        self.assertIn("unknown field", data["error"])

    def test_catalog(self):
        value = self.get_json("/api/catalog")
        for key in ("layouts", "palettes", "blocks", "icons", "motions", "transitions", "builtins", "shelves"):
            self.assertIn(key, value)
        self.assertEqual(value, json.loads(json.dumps(catalog.catalog_json())))

    def test_palette_picker_only_offers_gradients_that_render(self):
        palettes = self.get_json("/api/catalog")["palettes"]
        self.assertNotIn("paper", palettes)
        self.assertNotIn("night", palettes)
        screens = [{**CUSTOM_SCREEN, "layout": "full", "slots": [
            {"block": "text", "color": None, "options": {"text": "COLOR"}}],
                    "style": {"palette": pid, "motion": "still"}} for pid in palettes]
        frames = self.post("/api/preview", {"screens": screens})["frames"]
        for pid, frame in zip(palettes, frames):
            with self.subTest(palette=pid):
                colors = {frame[i:i + 6] for i in range(0, len(frame), 6)} - {"000000"}
                self.assertGreater(len(colors), 8)

    def test_block_font_preview_and_save_use_the_same_choice(self):
        self.check_font_preview_and_save("block")

    def test_max_font_preview_and_save_use_the_same_choice(self):
        self.check_font_preview_and_save("max")

    def test_nhl_logo_scoreboard_previews_and_saves_without_changing_the_pin(self):
        self.data_path.write_text(json.dumps({"nhl": {"CGY": {
            "team": "CGY", "state": "live", "home": "CGY", "away": "SJS", "home_score": 1,
            "away_score": 0, "home_shots": 12, "away_shots": 9, "period": 1,
            "period_type": "REG", "intermission": True}}}))
        before = self.get_json("/api/library")
        item = {**CUSTOM_SCREEN, "layout": "full", "based_on": "nhl-scoreboard",
                "style": {"palette": None, "motion": "still"},
                "slots": copy.deepcopy(catalog.BUILTINS["nhl-scoreboard"]["slots"])}
        plain = copy.deepcopy(item)
        plain["slots"][0]["options"]["show_shots"] = False
        frames = self.post("/api/preview", {"screens": [item, plain]})["frames"]
        self.assertNotEqual(frames[0], frames[1])
        self.assertTrue(all(len(frame) == 12288 for frame in frames))
        saved = self.post("/api/library", {"action": "save_screen", "screen": item})
        self.assertEqual(saved["screens"][-1]["slots"][0]["options"]["display"], "logos")
        self.assertTrue(saved["screens"][-1]["slots"][0]["options"]["show_shots"])
        self.assertEqual(saved["pinned"], before["pinned"])

    def test_multiple_nhl_teams_preview_rotate_and_round_trip_in_screens_and_live_alerts(self):
        self.data_path.write_text(json.dumps({"nhl": {
            "CGY": {"state": "live", "game_id": 1, "home": "CGY", "away": "SJS", "home_score": 1, "away_score": 0},
            "EDM": {"state": "live", "game_id": 2, "home": "VAN", "away": "EDM", "home_score": 0, "away_score": 3}}}))
        item = {**CUSTOM_SCREEN, "layout": "full", "style": {"palette": None, "motion": "still"},
                "slots": [{"block": "nhl", "color": None, "options": {"teams": ["CGY", "EDM"], "display": "logos"}}]}
        first = self.post("/api/preview", {"screens": [item], "elapsed": 0})["frames"][0]
        second = self.post("/api/preview", {"screens": [item], "elapsed": 10})["frames"][0]
        self.assertNotEqual(first, second)
        saved = self.post("/api/library", {"action": "save_screen", "screen": item})
        self.assertEqual(saved["screens"][-1]["slots"][0]["options"]["teams"], ["CGY", "EDM"])
        saved["lineup"]["interrupts"]["nhl_live"].update(enabled=True, teams=["CGY", "EDM"], mode="game")
        after = self.post("/api/library", {"action": "save_lineup", "lineup": saved["lineup"]})
        self.assertEqual(after["lineup"]["interrupts"]["nhl_live"]["teams"], ["CGY", "EDM"])
        self.assertEqual(after["pinned"], saved["pinned"])
        teams = self.get_json("/api/catalog")["nhl_teams"]
        self.assertEqual(len(teams), 32)
        self.assertTrue(all(t["code"] and t["name"] and t["logo"]["rows"] for t in teams))

    def test_font_family_samples_preview_and_save(self):
        faces = self.get_json("/api/catalog")["font_families"]
        self.assertEqual(set(faces), {"standard", "block", "outline", "digital"})
        samples = {face["sample"] for face in faces.values()}
        self.assertEqual(len(samples), 4)
        self.assertTrue(all(len(frame) == 12288 for frame in samples))
        before = self.get_json("/api/library")
        for face in faces:
            item = {**CUSTOM_SCREEN, "layout": "full", "slots": [{"block": "time", "color": "#FFFFFF",
                    "options": {"font_family": face, "font_size": "max"}}]}
            preview = self.post("/api/preview", {"screens": [item]})["frames"][0]
            self.assertEqual(len(preview), 12288)
            saved = self.post("/api/library", {"action": "save_screen", "screen": item})
            self.assertEqual(saved["screens"][-1]["slots"][0]["options"], item["slots"][0]["options"])
            self.assertEqual(saved["pinned"], before["pinned"])

    def check_font_preview_and_save(self, font):
        self.data_path.write_text(json.dumps({"weather": {"temp_c": 7, "high_c": 11, "low_c": -5,
                                                           "code": "sun"}}))
        before = self.get_json("/api/library")
        automatic = {**CUSTOM_SCREEN, "layout": "full", "slots": [
            {"block": "temp", "color": "#FFFFFF", "options": {"which": "now"}}]}
        chunky = copy.deepcopy(automatic)
        chunky["slots"][0]["options"]["font"] = font
        frames = self.post("/api/preview", {"screens": [automatic, chunky]})["frames"]
        self.assertNotEqual(frames[0], frames[1])
        self.assertEqual(self.get_json("/api/library"), before)
        saved = self.post("/api/library", {"action": "save_screen", "screen": chunky})
        self.assertEqual(saved["screens"][-1]["slots"][0]["options"]["font"], font)
        self.assertEqual(saved["pinned"], before["pinned"])

    def test_library_round_trip(self):
        self.settings_path.write_text(json.dumps({"mode": "flight", "flight": "ACA150"}))
        lib = self.get_json("/api/library")
        self.assertTrue(self.library_path.exists())
        self.assertEqual(lib["screens"][0]["name"], "Follow ACA150")
        self.assertEqual(lib["lineup"]["always"][0]["screen_id"], lib["screens"][0]["id"])
        lib = self.post("/api/library", {"action": "save_screen", "screen": CUSTOM_SCREEN})
        new_id = lib["screens"][-1]["id"]
        self.assertRegex(new_id, r"^custom-[0-9a-f]{32}$")
        lib = self.post("/api/library", {"action": "show_now", "screen_id": new_id})
        self.assertEqual(lib["pinned"], {"screen_id": new_id, "until": None})
        lib = self.post("/api/library", {"action": "timer", "timer_id": "focus-pomodoro", "op": "start",
                                         "work_min": 25, "break_min": 5})
        self.assertEqual(lib["timers"]["focus-pomodoro"]["state"], "running")
        lib = self.post("/api/library", {"action": "delete_screen", "screen_id": new_id})
        self.assertIsNone(lib["pinned"])
        self.assertEqual(self.get_json("/api/library"), lib)
        self.assertEqual(json.loads(self.library_path.read_text()), lib)
        error = self.assertStatus(400, self.post, "/api/library", {"action": "explode"})
        self.assertIn("Unknown library action", error["error"])
        self.assertStatus(400, self.post, "/api/library", {"action": "save_screen",
                                                           "screen": {**CUSTOM_SCREEN, "layout": "x"}})
        self.assertStatus(400, self.post, "/api/library", None, raw=b"{bad json")
        self.assertEqual(self.get_json("/api/library"), lib)
        # A corrupt file is reported, never silently replaced.
        self.library_path.write_text('{"version": 7}')
        error = self.assertStatus(500, self.get, "/api/library")
        self.assertIn("library.json is invalid", error["error"])
        self.assertStatus(400, self.post, "/api/library", {"action": "unpin"})

    def test_preview(self):
        builtins = [{key: screen[key] for key in ("id", "name", "layout", "slots", "style", "based_on")}
                    for screen in catalog.BUILTIN_SCREENS[:20]]
        screens = builtins + [CUSTOM_SCREEN] * 20
        started = time.perf_counter()
        frames = self.post("/api/preview", {"screens": screens, "elapsed": 1.5})["frames"]
        self.assertLess(time.perf_counter() - started, 1.0)
        self.assertEqual(len(frames), 40)
        for frame in frames:
            self.assertRegex(frame, r"^[0-9a-f]{12288}$")
        self.assertTrue(any(set(frame) != {"0"} for frame in frames))
        self.assertEqual(self.post("/api/preview", {"screens": []})["frames"], [])
        # Builtin ids, missing ids and missing names are all fine for working copies.
        loose = dict(CUSTOM_SCREEN)
        del loose["id"], loose["name"]
        self.assertEqual(len(self.post("/api/preview", {"screens": [loose]})["frames"]), 1)
        for bad in ({"screens": [CUSTOM_SCREEN] * 41}, {"screens": "x"}, {}, {"screens": [], "x": 1},
                    {"screens": [], "elapsed": -1}, {"screens": [], "animate": 1},
                    {"screens": [{**CUSTOM_SCREEN, "layout": "nope"}]},
                    {"screens": [{**CUSTOM_SCREEN, "id": "../x"}]}, []):
            with self.subTest(bad=bad):
                self.assertStatus(400, self.post, "/api/preview", bad)

    def test_preview_plays_clock_and_motion_frames(self):
        screen = copy.deepcopy(CUSTOM_SCREEN)
        screen["slots"][0]["options"]["colon_blink"] = True
        with patch.object(web_server, "datetime") as clock:
            clock.now.return_value = datetime.fromisoformat("2026-10-14T10:24:00-06:00")
            colon_on = self.post("/api/preview", {"screens": [screen], "animate": True})["frames"][0]
            clock.now.return_value = datetime.fromisoformat("2026-10-14T10:24:01-06:00")
            colon_off = self.post("/api/preview", {"screens": [screen], "animate": True})["frames"][0]
        self.assertNotEqual(colon_on, colon_off)

        screen["style"]["motion"] = "slide"
        initial = self.post("/api/preview", {"screens": [screen], "animate": True, "elapsed": 0})["frames"][0]
        finished = self.post("/api/preview", {"screens": [screen], "animate": True, "elapsed": 0.4})["frames"][0]
        static = self.post("/api/preview", {"screens": [screen], "elapsed": 0})["frames"][0]
        self.assertEqual(set(initial), {"0"})
        self.assertNotEqual(set(finished), {"0"})
        self.assertNotEqual(set(static), {"0"})  # Gallery previews stay readable.

        screen["style"]["motion"] = "breathe"
        bright = self.post("/api/preview", {"screens": [screen], "animate": True, "elapsed": 1})["frames"][0]
        dim = self.post("/api/preview", {"screens": [screen], "animate": True, "elapsed": 3})["frames"][0]
        self.assertNotEqual(bright, dim)

    def test_preview_uses_units_fresh_data_and_draft_art(self):
        temp = {"id": "", "name": "T", "layout": "full",
                "slots": [{"block": "temp", "color": "#FFFFFF", "options": {"which": "now"}}],
                "style": {"palette": None, "motion": "still"}, "based_on": None}
        celsius = self.post("/api/preview", {"screens": [temp]})["frames"][0]
        self.data_path.write_text(json.dumps({"weather": {**catalog.SAMPLE_DATA["weather"], "temp_c": -30.0}}))
        cold = self.post("/api/preview", {"screens": [temp]})["frames"][0]
        self.assertNotEqual(celsius, cold)
        stale = time.time() - 31 * 60
        os.utime(self.data_path, (stale, stale))
        self.assertEqual(self.post("/api/preview", {"screens": [temp]})["frames"][0], celsius)
        self.post("/api/settings", {"temp_unit": "F"})
        self.assertNotEqual(self.post("/api/preview", {"screens": [temp]})["frames"][0], celsius)

        drawing = {"id": "", "name": "Dot", "w": 7, "h": 7, "palette": ["#FF0000"],
                   "frames": ["0" * 49], "fps": 1}
        art_screen = {**temp, "slots": [{"block": "art", "color": None, "options": {"art_id": "draft"}}]}
        empty = self.post("/api/preview", {"screens": [art_screen]})["frames"][0]
        drawn = self.post("/api/preview", {"screens": [art_screen], "art": [drawing]})["frames"][0]
        self.assertNotEqual(empty, drawn)
        self.assertIn("ff0000", drawn)
        self.assertStatus(400, self.post, "/api/preview", {"screens": [art_screen],
                                                           "art": [{**drawing, "frames": ["z" * 49]}]})

    def test_preview_uses_saved_timers_for_builtins(self):
        pomodoro = {key: catalog.BUILTINS["focus-pomodoro"][key]
                    for key in ("id", "name", "layout", "slots", "style", "based_on")}
        sample = self.post("/api/preview", {"screens": [pomodoro]})["frames"][0]
        copy = {**pomodoro, "id": "", "based_on": "focus-pomodoro"}
        self.assertEqual(self.post("/api/preview", {"screens": [copy]})["frames"][0], sample)
        self.post("/api/library", {"action": "timer", "timer_id": "focus-pomodoro", "op": "reset"})
        self.assertNotEqual(self.post("/api/preview", {"screens": [pomodoro]})["frames"][0], sample)

    def test_status_passes_through(self):
        self.assertEqual(self.get_json("/api/status")["state"], "starting")
        status = {"state": "running", "frame": "00" * 1536, "screen_id": "time-big", "moment": None}
        (Path(self.directory.name) / "status.json").write_text(json.dumps(status))
        self.assertEqual(self.get_json("/api/status"), status)


class FlightCheckApiTests(ServerTestCase):
    def test_nearby_picker_requests_a_fresh_list_without_saving_or_pinning(self):
        from flight_lookup import nearby_requested
        self.get_json("/api/library")
        saved_library = self.library_path.read_bytes()
        self.assertStatus(401, self.post, "/api/nearby", {}, key=None)
        self.assertStatus(403, self.post, "/api/nearby", {}, origin="https://elsewhere.example")
        for body in ([], {"lat": 0}, {"callsign": "WS1"}):
            self.assertStatus(400, self.post, "/api/nearby", body)
        self.assertEqual(self.post("/api/nearby", {})["state"], "checking")
        self.assertTrue(nearby_requested(self.data_path.parent))
        plane = {"callsign": "WEN3739", "route": "MSP>YQR", "distance_nm": 5, "altitude_ft": 14075}
        status = {"nearby_state": "ready", "nearby_updated_at": datetime.now().astimezone().isoformat(),
                  "nearby": [plane]}
        path = self.data_path.parent / "status.json"
        path.write_text(json.dumps(status))
        result = self.post("/api/nearby", {})
        self.assertEqual((result["state"], result["planes"]), ("ready", [plane]))
        screen = {**CUSTOM_SCREEN, "layout": "full", "slots": [
            {"block": "flight", "color": "#FFFFFF", "options": {"source": "follow", "callsign": "WEN3739"}}]}
        import blocks
        expected = blocks.frame(screen, blocks.RenderContext(data={"aircraft": {"nearby": [plane]}}))
        self.assertEqual(self.post("/api/preview", {"screens": [screen]})["frames"][0], web_server.frame_hex(expected))
        status["nearby_updated_at"] = "2020-01-01T00:00:00+00:00"
        path.write_text(json.dumps(status))
        self.assertEqual(self.post("/api/nearby", {})["planes"], [])
        status["nearby_state"] = "error"
        path.write_text(json.dumps(status))
        self.assertEqual(self.post("/api/nearby", {})["state"], "error")
        self.assertEqual(self.library_path.read_bytes(), saved_library)
        self.assertFalse(self.settings_path.exists())

    def test_show_selection_produces_three_different_full_flight_previews(self):
        plane = {"callsign": "WS2231", "icao": "WJA2231", "route": "MBJ>YEG",
                 "remaining_min": 127, "progress": .75, "distance_nm": 80, "altitude_ft": 38000}
        self.data_path.write_text(json.dumps({"aircraft": {"nearby": [plane], "tracked": plane}}))
        for source in ("nearby", "follow"):
            screens = [{**CUSTOM_SCREEN, "layout": "full", "slots": [
                {"block": "flight", "color": "#FFFFFF", "options": {
                    "source": source, "callsign": "WS2231", "field": field}}]}
                for field in ("callsign", "route", "detail")]
            frames = self.post("/api/preview", {"screens": screens})["frames"]
            self.assertEqual(len(set(frames)), 3, source)

    def test_check_is_authenticated_validated_and_does_not_save_screen_or_pin(self):
        from flight_lookup import requested_flight
        self.assertStatus(401, self.post, "/api/flight-check", {"callsign": "WS2231"}, key=None)
        self.assertStatus(403, self.post, "/api/flight-check", {"callsign": "WS2231"},
                          origin="https://elsewhere.example")
        for bad in ({}, [], {"callsign": "2231"}, {"callsign": "WS1", "url": "https://example.com"}):
            self.assertStatus(400, self.post, "/api/flight-check", bad)
        self.assertEqual(self.post("/api/flight-check", {"callsign": "ws-2231"}),
                         {"callsign": "WS2231", "state": "checking", "resolved": "WS2231"})
        self.assertEqual(requested_flight(self.data_path.parent), "WS2231")
        self.assertFalse(self.library_path.exists())
        self.assertFalse(self.settings_path.exists())

    def test_check_reports_resolution_and_preview_uses_the_same_flight(self):
        import blocks
        plane = {"callsign": "WS2231", "icao": "WJA2231", "route": "MBJ>YEG"}
        result = {"state": "found", "resolved": "WJA2231", "aircraft": plane}
        (self.data_path.parent / "status.json").write_text(json.dumps({"flights": {"WS2231": result}}))
        self.assertEqual(self.post("/api/flight-check", {"callsign": "WS2231"}),
                         {"callsign": "WS2231", **result})
        screen = {**CUSTOM_SCREEN, "layout": "full", "slots": [
            {"block": "flight", "color": "#FFFFFF", "options": {"source": "follow", "callsign": "WS2231"}}]}
        expected = blocks.frame(screen, blocks.RenderContext(data={"aircraft": {"follow": {"WS2231": plane}}}))
        self.assertEqual(self.post("/api/preview", {"screens": [screen]})["frames"][0],
                         web_server.frame_hex(expected))
        os.utime(self.data_path.parent / "status.json", (1, 1))
        self.assertEqual(self.post("/api/flight-check", {"callsign": "WS2231"})["state"], "checking")


class SettingsApiTests(ServerTestCase):
    def test_settings_api_validates_and_persists(self):
        self.assertEqual(self.get_json("/api/settings")["temp_unit"], "C")
        saved = self.post("/api/settings", {"brightness": 70, "temp_unit": "F", "distance_unit": "km",
                                            "brightness_max": 80, "brightness_follow_lineup": False,
                                            "night_palette": True,
                                            "calendar_ics_url": "https://cal.example.com/a.ics"})
        self.assertEqual((saved["brightness"], saved["temp_unit"], saved["brightness_max"]), (70, "F", 80))
        self.assertEqual(json.loads(self.settings_path.read_text())["calendar_ics_url"],
                         "https://cal.example.com/a.ics")
        for bad in ({"temp_unit": "K"}, {"brightness_max": 0}, {"calendar_ics_url": "ftp://x"},
                    {"unknown": 1}, ["brightness"]):
            with self.subTest(bad=bad):
                self.assertStatus(400, self.post, "/api/settings", bad)
        # Legacy library fields from a form are ignored, not applied or rejected.
        saved = self.post("/api/settings", {"mode": "flight", "flight": "", "clock_screen_id": "x",
                                            "custom_screens": "x", "label": "home"})
        self.assertEqual((saved["mode"], saved["flight"], saved["label"]), ("nearby", "", "HOME"))
        # Secure origins must match the public host file.
        proxied = self.post("/api/settings", {"rotate": 12}, origin="https://flightboard.example.ts.net")
        self.assertEqual(proxied["rotate"], 12)

    def test_display_toggle_is_separate_from_the_form(self):
        off = self.post("/api/display", {"display_enabled": False})
        self.assertFalse(off["display_enabled"])
        self.assertFalse(self.post("/api/settings", {"display_enabled": True,
                                                     "brightness": 50})["display_enabled"])
        self.assertStatus(400, self.post, "/api/display", {"display_enabled": "off"})
        self.assertStatus(400, self.post, "/api/display", {"display_enabled": True, "x": 1})
        self.assertTrue(self.post("/api/display", {"display_enabled": True})["display_enabled"])
        self.assertTrue(json.loads(self.settings_path.read_text())["display_enabled"])

    def test_phone_update_requires_pairing_origin_and_exact_remote_commit(self):
        current, latest = "a" * 40, "b" * 40
        (self.update_root / "installed.sha").write_text(current + "\n")
        remote = subprocess.CompletedProcess([], 0, stdout=f"{latest}\trefs/heads/main\n")
        with patch.object(web_server.subprocess, "run", return_value=remote) as run:
            self.assertEqual(self.get_json("/api/update"),
                             {"state": "available", "current": current, "latest": latest})
            self.assertStatus(401, self.get, "/api/update", key=None)
            self.assertStatus(401, self.post, "/api/update", {"version": latest}, key=None)
            self.assertStatus(403, self.post, "/api/update", {"version": latest},
                              origin="https://attacker.example")
            for bad in ({"version": current}, {"version": latest, "repo": "https://evil.example"},
                        {"version": "main"}, {"command": "sudo reboot"}):
                self.assertStatus(400, self.post, "/api/update", bad)
            queued = self.post("/api/update", {"version": latest})
            self.assertEqual(queued["state"], "queued")
            self.assertEqual(json.loads((Path(self.directory.name) / "update-request.json").read_text()),
                             {"version": latest})
            self.assertStatus(400, self.post, "/api/update", {"version": latest})
            self.assertEqual(run.call_args.args[0][1:3], ["ls-remote", web_server.UPDATE_REPO_URL])

    def test_phone_update_reports_setup_and_progress_without_running_git(self):
        self.assertEqual(self.get_json("/api/update")["state"], "not_configured")
        (self.update_root / "installed.sha").write_text("a" * 40 + "\n")
        (self.update_root / "status.json").write_text(json.dumps({
            "state": "installing", "updated_at": datetime.now().astimezone().isoformat(),
            "target": "b" * 40, "message": "Checking files"}))
        with patch.object(web_server.subprocess, "run") as run:
            progress = self.get_json("/api/update")
            self.assertEqual((progress["state"], progress["message"]), ("installing", "Checking files"))
            run.assert_not_called()

    def test_phone_update_reports_recent_success_during_page_reload(self):
        (self.update_root / "installed.sha").write_text("b" * 40 + "\n")
        (self.update_root / "status.json").write_text(json.dumps({
            "state": "success", "updated_at": datetime.now().astimezone().isoformat(),
            "target": "b" * 40, "message": "Update installed"}))
        with patch.object(web_server.subprocess, "run") as run:
            progress = self.get_json("/api/update")
            self.assertEqual((progress["state"], progress["current"]), ("success", "b" * 40))
            run.assert_not_called()

    def test_malformed_values_get_an_error_response(self):
        self.assertStatus(401, self.get, "/api/settings", key="\xe9" * 64)
        self.assertStatus(400, self.post, "/api/settings", None, raw=b"[" * 60000)
        self.assertStatus(400, self.post, "/api/library", None,
                          raw=b'{"action":"show_now","screen_id":"time-classic","seconds":1e999}')

    def test_trickling_client_is_disconnected_and_frees_its_slot(self):
        with patch.object(web_server, "REQUEST_READ_S", 0.4):
            clients = [socket.create_connection(("127.0.0.1", self.server.server_port)) for _ in range(8)]
            for client in clients:
                self.addCleanup(client.close)
                client.sendall(b"GET / HTTP/1.1\r\n")
            stop = time.monotonic() + 0.8
            while time.monotonic() < stop:
                for client in clients:
                    try:
                        client.sendall(b"X: y\r\n")
                    except OSError:
                        pass
                time.sleep(0.1)
        self.assertEqual(self.get("/", key=None)[0], 200)

    def test_truncated_body_is_rejected(self):
        with socket.create_connection(("127.0.0.1", self.server.server_port)) as client:
            client.sendall((f"POST /api/display HTTP/1.1\r\nHost: x\r\nOrigin: {self.base}\r\n"
                            f"X-Flightboard-Key: {KEY}\r\nContent-Type: application/json\r\n"
                            "Content-Length: 99\r\n\r\n").replace("Host: x", f"Host: {self.base[7:]}").encode()
                           + b'{"display_enabled":false}')
            client.shutdown(socket.SHUT_WR)
            with client.makefile("rb") as response:
                self.assertIn(b" 400 ", response.read())


if __name__ == "__main__":
    unittest.main()

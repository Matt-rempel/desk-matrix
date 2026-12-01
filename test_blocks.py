import json
import unittest
from datetime import datetime, timedelta, timezone

import blocks
import catalog
from blocks import RenderContext, data_needs, frame, render_screen, sample_context
from render import rasterize, WIDTH, HEIGHT

PLAN_IDS = {
    "time-big", "time-classic", "time-analog", "time-words", "time-daybar", "sky-nearby",
    "sky-follow", "sky-radar", "sky-iss", "sky-sun", "weather-now", "weather-hourly",
    "weather-rain", "weather-metar", "focus-pomodoro", "focus-countdown", "focus-streak",
    "focus-nextup", "play-message", "play-pet", "play-life", "play-fire", "play-music",
    "data-market", "nhl-scoreboard", "data-transit", "data-health", "night-clock",
}
MDT = timezone(timedelta(hours=-6))


def lit(pixels):
    return {(i % WIDTH, i // WIDTH) for i, p in enumerate(pixels) if any(p)}


def screen(layout, *slots, palette=None, sid="custom-test"):
    return {"id": sid, "name": "Test", "layout": layout, "style": {"palette": palette, "motion": "still"},
            "slots": [{"block": b, "color": c, "options": o} for b, c, o in slots]}


def one(block, color="#FFFFFF", **options):
    return screen("full", (block, color, options))


def texts(layers):
    return [layer["s"] for layer in layers if layer["t"] == "text"]


class BalancedWeatherTests(unittest.TestCase):
    def context(self, **changes):
        weather = {"temp_c": -3, "high_c": -3, "low_c": -6, "code": "cloud"}
        weather.update(changes)
        return RenderContext(data={"weather": weather})

    def test_full_weather_has_balanced_primary_condition_and_split_extremes(self):
        layers = render_screen(catalog.BUILTINS["weather-now"], self.context(), strict=True)
        self.assertEqual(texts(layers), [["-3°"], ["CLOUDY"], ["H -3°"], ["L -6°"]])
        self.assertEqual((layers[0]["w"], layers[0]["h"]), (21, 21))
        main = layers[1]
        ink = lit(rasterize([main]))
        self.assertEqual(max(y for _, y in ink) - min(y for _, y in ink) + 1, 14)
        self.assertTrue(all(24 <= x < 62 and 0 <= y < 15 for x, y in ink))
        self.assertEqual(layers[-2]["a"], "l")
        self.assertEqual(layers[-1]["a"], "r")
        self.assertEqual(layers[-2]["c"], "#FFB86B")
        self.assertEqual(layers[-1]["c"], "#7CB8FF")

    def test_full_weather_converts_every_temperature_to_fahrenheit(self):
        ctx = self.context()
        ctx.units["temp"] = "F"
        self.assertEqual(texts(render_screen(one("temp"), ctx, strict=True)),
                         [["27°"], ["CLOUDY"], ["H 27°"], ["L 21°"]])

    def test_partial_weather_retains_known_extreme_and_unknown_condition_is_honest(self):
        ctx = self.context(high_c=None, code="unknown")
        self.assertEqual(texts(render_screen(one("temp"), ctx, strict=True)),
                         [["-3°"], ["--"], ["H --"], ["L -6°"]])
        empty = render_screen(one("temp"), RenderContext(), strict=True)
        self.assertEqual(texts(empty), [["--°"], ["--"], ["H --"], ["L --"]])
        self.assertTrue(all(layer.get("c") != "#FFFFFF" for layer in empty))

    def test_condition_matches_each_existing_weather_code_in_now_and_sky_views(self):
        for code, (condition, _, _) in blocks.WEATHER.items():
            for which in ("now", "sky"):
                with self.subTest(code=code, which=which):
                    layers = render_screen(one("temp", which=which), self.context(code=code), strict=True)
                    self.assertEqual(layers[0]["n"], code)
                    self.assertEqual(texts(layers)[1], [condition])

    def test_custom_appearance_changes_primary_only_and_preserves_saved_colours(self):
        ctx = self.context()
        original = render_screen(one("temp", accent="#123456", icon_color="#ABCDEF"), ctx, strict=True)
        self.assertEqual(original[0]["c"], "#ABCDEF")
        self.assertTrue(all(layer["c"] == "#123456" for layer in original[2:]))
        for options in ({"font": "block"}, {"font_family": "outline", "font_size": "max"}):
            styled = render_screen(one("temp", accent="#123456", icon_color="#ABCDEF", **options), ctx, strict=True)
            self.assertEqual(styled[0], original[0])
            self.assertEqual(styled[2:], original[2:])
        forced = render_screen(one("temp", accent="#123456", icon_color="#ABCDEF"), ctx, palette="night")
        self.assertEqual(forced[0]["c"], catalog.LEGACY_PALETTES["night"]["primary"])
        self.assertTrue(all(layer["c"] == catalog.LEGACY_PALETTES["night"]["secondary"]
                            for layer in forced[2:]))

    def test_primary_stays_in_its_region_for_long_negatives_and_saved_fonts(self):
        for value in (-123, -40, -23, 0, 23, 100):
            for options in ({}, {"font": "max"}, {"font_family": "digital", "font_size": "max"}):
                with self.subTest(value=value, options=options):
                    layers = render_screen(one("temp", **options), self.context(temp_c=value), strict=True)
                    ink = lit(rasterize([layers[1]]))
                    self.assertTrue(ink)
                    self.assertTrue(all(24 <= x < 62 and 0 <= y < 15 for x, y in ink))


class TextFontSelectionTests(unittest.TestCase):
    def test_block_temperature_changes_primary_value_but_not_high_low_label(self):
        ctx = sample_context()
        automatic = render_screen(one("temp"), ctx, strict=True)
        chunky = render_screen(one("temp", font="block"), ctx, strict=True)
        self.assertEqual(chunky[-1], automatic[-1])
        self.assertEqual(chunky[0], automatic[0])  # Weather icon is unchanged.
        self.assertEqual(chunky[1]["f"], "block")
        self.assertNotEqual(rasterize(automatic), rasterize(chunky))

    def test_block_style_renders_in_every_supported_block_and_slot(self):
        self.check_adaptive_font("block")

    def test_max_style_renders_in_every_supported_block_and_slot(self):
        self.check_adaptive_font("max")

    def test_family_and_size_keep_secondary_labels_and_other_slots(self):
        ctx = sample_context()
        automatic = render_screen(one("temp"), ctx, strict=True)
        for family in ("standard", "block", "outline", "digital"):
            styled = render_screen(one("temp", font_family=family, font_size="max"), ctx, strict=True)
            self.assertEqual(styled[0], automatic[0])
            self.assertEqual(styled[-1], automatic[-1])
            self.assertEqual(styled[1]["face"], family)
            self.assertEqual(styled[1]["size"], "max")

    def test_new_families_render_in_every_supported_block_and_slot(self):
        for family in ("standard", "block", "outline", "digital"):
            for block in catalog.TEXT_FONT_BLOCKS:
                options = {"font_family": family, "font_size": "max"}
                if block == "text":
                    options["text"] = "HELLO"
                for layout, spec in catalog.LAYOUTS.items():
                    with self.subTest(family=family, block=block, layout=layout):
                        item = screen(layout, *((block, None, options) for _ in spec["slots"]))
                        pixels = rasterize(render_screen(item, sample_context(), strict=True))
                        self.assertEqual(len(pixels), 2048)
                        self.assertTrue(any(any(p) for p in pixels))

    def check_adaptive_font(self, font):
        for block in catalog.TEXT_FONT_BLOCKS:
            options = {"font": font}
            if block == "text":
                options["text"] = "HELLO"
            for layout, slots in catalog.LAYOUTS.items():
                with self.subTest(block=block, layout=layout):
                    item = screen(layout, *((block, None, options) for _ in slots["slots"]))
                    layers = render_screen(item, sample_context(), strict=True)
                    pixels = rasterize(layers)
                    self.assertEqual(len(pixels), 2048)
                    self.assertTrue(any(any(p) for p in pixels))


class FlightLookupRegressionTests(unittest.TestCase):
    def test_nearby_picker_draft_uses_only_the_selected_aircraft(self):
        plane = {"callsign": "WEN3739", "route": "MSP>YQR"}
        ctx = RenderContext(data={"aircraft": {"nearby": [plane], "follow": {"WEN3739": None},
                                              "follow_status": {"WEN3739": {"state": "checking"}}}})
        item = one("flight", source="follow", callsign="WEN3739")
        self.assertIn(["MSP>YQR"], texts(render_screen(item, ctx)))
        ctx.data["aircraft"]["follow_status"]["WEN3739"]["state"] = "not_seen"
        self.assertIn(["NO SIGNAL", "--"], texts(render_screen(item, ctx)))
        other = one("flight", source="follow", callsign="WJA189")
        self.assertIn(["CHECK FLIGHT", "--"], texts(render_screen(other, ctx)))

    def test_full_flight_show_selection_changes_the_headline_and_pixels(self):
        plane = {"callsign": "WS2231", "icao": "WJA2231", "route": "MBJ>YEG",
                 "origin": "MBJ", "destination": "YEG", "remaining_min": 127,
                 "distance_nm": 80, "altitude_ft": 38000, "progress": .75}
        ctx = RenderContext(data={"aircraft": {"nearby": [plane], "tracked": plane}})
        for source in ("nearby", "follow"):
            frames = []
            for field in ("callsign", "route", "detail"):
                item = one("flight", source=source, callsign="WS2231", field=field)
                layers = render_screen(item, ctx)
                expected = {"callsign": "WS2231", "route": "MBJ>YEG",
                            "detail": "2H07 LEFT" if source == "follow" else "80NM 38K"}[field]
                self.assertEqual(texts(layers)[0][0], expected, (source, field))
                frames.append(tuple(frame(item, ctx)))
            self.assertEqual(len(set(frames)), 3, source)

    def test_preview_selects_requested_flight_from_follow_map(self):
        ctx = RenderContext(data={"aircraft": {
            "tracked": {"callsign": "ACA150", "route": "YYC>YYZ"},
            "follow": {"WS2231": {"callsign": "WS2231", "icao": "WJA2231",
                                      "route": "MBJ>YEG"}}}})
        layers = render_screen(one("flight", source="follow", callsign="WS2231"), ctx)
        self.assertIn(["MBJ>YEG"], texts(layers))
        self.assertNotIn(["NOT SEEN", "--"], texts(layers))

    def test_unchecked_preview_does_not_claim_flight_was_not_seen(self):
        layers = render_screen(one("flight", source="follow", callsign="WS2231"),
                               RenderContext(data={"aircraft": {"follow": {}}}))
        self.assertNotIn(["NOT SEEN", "--"], texts(layers))
        self.assertIn("CHECK", str(texts(layers)))

    def test_lookup_states_are_distinct_on_the_display(self):
        for state, message in (("checking", "LOOKING"), ("not_seen", "NO SIGNAL"),
                               ("error", "FEED ERROR")):
            ctx = RenderContext(data={"aircraft": {"follow": {"WS2231": None},
                                  "follow_status": {"WS2231": {"state": state}}}})
            layers = render_screen(one("flight", source="follow", callsign="WS2231"), ctx)
            self.assertIn([message, "--"], texts(layers))


class CatalogTests(unittest.TestCase):
    def test_ascii_preview_shape(self):
        # CONTRIBUTING.md asks for this preview when a screen is added to catalog.py.
        screen = next(s for s in catalog.BUILTIN_SCREENS if s["id"] == "time-classic")
        lines = blocks.ascii_preview(screen).splitlines()
        self.assertEqual(len(lines), HEIGHT)
        self.assertTrue(all(len(line) == WIDTH and set(line) <= {"#", "."} for line in lines))
        self.assertIn("#", "".join(lines))

    def test_builtins_are_valid_screens(self):
        self.assertTrue(PLAN_IDS <= set(catalog.BUILTINS))
        for item in catalog.BUILTIN_SCREENS:
            layout = catalog.LAYOUTS[item["layout"]]
            self.assertEqual(len(item["slots"]), len(layout["slots"]), item["id"])
            for key in ("name", "family", "tag", "source", "style"):
                self.assertIn(key, item)
            for slot in item["slots"]:
                options = catalog.BLOCKS[slot["block"]]["options"]
                self.assertTrue(set(slot["options"]) <= set(options), (item["id"], slot))
            self.assertIn(item["style"]["motion"], catalog.MOTIONS)
            self.assertTrue(item["style"]["palette"] is None or item["style"]["palette"] in catalog.PALETTES)

    def test_block_option_defaults_are_valid(self):
        for block, meta in catalog.BLOCKS.items():
            self.assertIn(block, blocks.RENDERERS)
            for name, spec in meta["options"].items():
                if spec["type"] == "enum":
                    self.assertIn(spec["default"], spec["choices"], (block, name))

    def test_shelves_and_legacy_ids(self):
        shelved = [sid for shelf in catalog.SHELVES for sid in shelf["items"]]
        self.assertEqual([s["id"] for s in catalog.SHELVES],
                         ["time", "sky", "weather", "sports", "markets", "focus", "music", "play", "data", "system"])
        self.assertTrue(set(shelved) <= set(catalog.BUILTINS))
        self.assertTrue(PLAN_IDS <= set(shelved))
        self.assertEqual(next(s["items"] for s in catalog.SHELVES if s["id"] == "sports"),
                         ["nhl-scoreboard"])
        self.assertTrue(catalog.BUILTINS["data-score"]["hidden"])
        self.assertEqual(catalog.LEGACY_IDS["clock-classic"], "time-classic")
        for target in catalog.LEGACY_IDS.values():
            self.assertIn(target, catalog.BUILTINS)
        self.assertEqual([s["block"] for s in catalog.BUILTINS["time-simple"]["slots"]], ["time"])
        self.assertEqual([s["block"] for s in catalog.BUILTINS["time-weekday"]["slots"]], ["time", "weekday"])

    def test_catalog_json(self):
        body = catalog.catalog_json()
        for key in ("layouts", "palettes", "blocks", "icons", "motions", "transitions", "builtins", "shelves"):
            self.assertIn(key, body)
        json.dumps(body)
        body["builtins"][0]["name"] = "changed"
        self.assertNotEqual(catalog.BUILTIN_SCREENS[0]["name"], "changed")

    def test_sample_art_frames_match_size(self):
        for art in catalog.BUILTIN_ART.values():
            self.assertTrue(all(len(f) == art["w"] * art["h"] for f in art["frames"]))


class BuiltinRenderTests(unittest.TestCase):
    def test_every_builtin_renders_with_sample_and_empty_data(self):
        sample = sample_context()
        for item in catalog.BUILTIN_SCREENS:
            for ctx in (sample, RenderContext(now=sample.now), RenderContext(now=sample.now, elapsed=33.3)):
                pixels = rasterize(render_screen(item, ctx, strict=True), ctx.elapsed)
                self.assertEqual(len(pixels), WIDTH * HEIGHT)
                self.assertTrue(lit(pixels), item["id"])

    def test_design_previews(self):
        ctx = sample_context()
        self.assertEqual(texts(render_screen(catalog.BUILTINS["time-classic"], ctx)), [["10:24"], ["FRI 9", "OCT 9", "9"]])
        big = render_screen(catalog.BUILTINS["time-big"], ctx)
        self.assertEqual(big[0]["grad"], ["#FFD23F", "#FF5A36"])
        self.assertEqual(big[1]["c"], "#8C8A84")
        words = texts(render_screen(catalog.BUILTINS["time-words"], ctx))
        self.assertEqual([w[0] for w in words], ["NEARLY", "HALF", "PAST TEN"])
        nearby = texts(render_screen(catalog.BUILTINS["sky-nearby"], ctx))
        self.assertEqual(nearby, [["WJA123", "WJA"], ["YYC>YVR"], ["3.2NM 12K", "3.2NM"]])
        self.assertEqual(texts(render_screen(catalog.BUILTINS["focus-countdown"], ctx))[1][-1], "12D")
        self.assertEqual(texts(render_screen(catalog.BUILTINS["focus-pomodoro"], ctx))[0], ["18:42"])
        self.assertEqual(texts(render_screen(catalog.BUILTINS["focus-nextup"], ctx))[0][0], "NEXT 9:30")
        self.assertEqual(texts(render_screen(catalog.BUILTINS["sky-sun"], ctx))[0][0], "SET 6:51")
        sun = [l for l in render_screen(catalog.BUILTINS["sky-sun"], ctx) if l["t"] == "rect" and l["w"] == 2]
        self.assertTrue(32 <= sun[0]["x"] < WIDTH and 0 <= sun[0]["y"] < 21)

    def test_everything_fits_its_slot(self):
        contexts = (sample_context(), RenderContext(now=sample_context().now))
        for block in catalog.BLOCKS:
            options = {"metar": {"station": "CYYC"}, "feed": {"feed_id": "feed-market", "label": "TSX"},
                       "countdown": {"date": "2026-10-21", "label": "TOKYO"}}.get(block, {})
            for layout_id, layout in catalog.LAYOUTS.items():
                for index, rect in enumerate(layout["slots"]):
                    slots = [("none", None, {})] * len(layout["slots"])
                    slots[index] = (block, "#FFB23F", options)
                    for ctx in contexts:
                        pixels = rasterize(render_screen(screen(layout_id, *slots), ctx, strict=True), 4.2)
                        for x, y in lit(pixels):
                            self.assertTrue(rect["x"] <= x < rect["x"] + rect["w"]
                                            and rect["y"] <= y < rect["y"] + rect["h"],
                                            (block, layout_id, index, x, y))

    def test_bad_screens_do_not_raise(self):
        ctx = sample_context()
        for bad in ({}, {"layout": "nope", "slots": "x"}, {"layout": "two", "slots": [None, {"block": "zzz"}]},
                    {"layout": "full", "slots": [{"block": "time", "color": "red", "options": {"h24": "x", "font": 3}}]}):
            self.assertEqual(len(frame(bad, ctx)), WIDTH * HEIGHT)


class BlockBehaviourTests(unittest.TestCase):
    def setUp(self):
        self.ctx = sample_context()

    def render(self, item, **changes):
        ctx = RenderContext(**{**self.ctx.__dict__, **changes})
        return render_screen(item, ctx, strict=True)

    def test_world_clock(self):
        morning = datetime(2026, 10, 9, 8, 24, tzinfo=MDT)
        london = self.render(one("world_clock", city="LDN"), now=morning)
        self.assertEqual(texts(london), [["15:24"], ["LDN"], ["+7H"]])
        self.assertEqual(london[0]["c"], "#FFFFFF")  # daytime in London
        # Half-hour zones fall back to a decimal when the label leaves no room.
        delhi = self.render(one("world_clock", city="DEL", label="mum"), now=morning)
        self.assertEqual(texts(delhi), [["19:54"], ["MUM"], ["+11:30", "+11.5"]])
        # A different date shows its weekday; night uses the accent (soft blue by default).
        tokyo = self.render(one("world_clock", city="TYO", h24=False), now=morning)
        self.assertEqual(texts(tokyo), [["11:24"], ["TYO"], ["+15H"]])
        self.assertEqual(tokyo[0]["c"], blocks.NIGHT_BLUE)  # 23:24 there
        afternoon = morning.replace(hour=16)
        tomorrow = self.render(one("world_clock", city="TYO"), now=afternoon)
        self.assertEqual(texts(tomorrow), [["07:24"], ["TYO"], ["SAT"]])
        row = self.render(screen("three", ("world_clock", "#FFFFFF", {"city": "NYC"}),
                                 ("none", None, {}), ("none", None, {})), now=morning)
        self.assertEqual(texts(row), [["NYC 10:24", "10:24"]])
        self.assertIsNone(blocks.city_time("XXX", morning))

    def test_pi_alerts(self):
        health = {"cpu_temp_c": 78.4, "under_voltage": True, "throttled": True,
                  "disk_free_pct": 6.2, "offline_s": 720}
        data = {**self.ctx.data, "health": health}
        values = {kind: texts(self.render(one("alert", kind=kind), data=data))
                  for kind in ("hot", "power", "offline", "disk")}
        self.assertEqual(values["hot"], [["PI HOT", "PI H"], ["78°"]])
        self.assertEqual(values["power"][1], ["LOW"])
        self.assertEqual(values["offline"][1], ["12M"])
        self.assertEqual(values["disk"][1], ["6%"])
        fahrenheit = self.render(one("alert", kind="hot"), data=data, units={"temp": "F", "distance": "nm"})
        self.assertEqual(texts(fahrenheit)[1], ["173°"])
        throttled_only = {**data, "health": {**health, "under_voltage": False}}
        self.assertEqual(texts(self.render(one("alert", kind="power"), data=throttled_only))[1], ["SLOW"])
        self.assertEqual(texts(self.render(one("alert", kind="hot"), data={}))[1], ["--"])

    def test_time_options(self):
        afternoon = datetime(2026, 10, 9, 16, 24, 1, tzinfo=MDT)
        self.assertEqual(texts(self.render(one("time", h24=False), now=afternoon)), [["4:24"]])
        self.assertEqual(texts(self.render(one("time"), now=afternoon)), [["16:24"]])
        self.assertEqual(texts(self.render(one("time", colon_blink=True), now=afternoon)), [["16 24"]])
        even = afternoon.replace(second=2)
        self.assertEqual(texts(self.render(one("time", colon_blink=True), now=even)), [["16:24"]])
        self.assertEqual(self.render(one("time", font="5x7"))[0]["f"], "5x7")

    def test_units(self):
        self.assertEqual(texts(self.render(one("temp", which="hilo")))[0][0], "H18 L6")
        self.assertEqual(texts(self.render(screen("two", ("temp", None, {}), ("none", None, {})),
                                           units={"temp": "F", "distance": "nm"}))[0][0], "57°F")
        km = texts(self.render(screen("two", ("flight", None, {"field": "detail"}), ("none", None, {})),
                               units={"temp": "C", "distance": "km"}))
        self.assertEqual(km[0][0], "5.9KM 12K")
        self.assertEqual(texts(self.render(one("iss")))[-1][0], "670NM")

    def test_placeholders_are_dimmed(self):
        empty = RenderContext(now=self.ctx.now)
        layers = render_screen(one("temp", "#FFFFFF"), empty)
        self.assertTrue(all(l.get("c") != "#FFFFFF" for l in layers))
        self.assertEqual(texts(render_screen(one("feed"), empty)), [["SET UP", "SET"]])
        self.assertEqual(texts(render_screen(one("countdown"), empty)), [["SET UP", "SET"]])

    def test_countdown_and_timer(self):
        late = datetime(2026, 10, 21, 9, 0, tzinfo=MDT)
        item = one("countdown", date="2026-10-21", label="trip")
        self.assertEqual(texts(self.render(item, now=late))[1], ["TODAY", "NOW"])
        running = {"x": {"state": "running", "phase": "work", "work_min": 25, "break_min": 5,
                         "ends_at": self.ctx.now.timestamp() + 90, "remaining_s": None, "cycles": 1}}
        item = {**one("timer"), "id": "x"}
        layers = self.render(item, timers=running)
        self.assertEqual(texts(layers)[0], ["1:30"])
        self.assertAlmostEqual(layers[1]["v"], 1 - 90 / 1500)
        self.assertEqual(layers[2]["on"], [1, 0, 0, 0])
        self.assertEqual(texts(self.render(item, timers={}))[0], ["25:00"])

    def test_habit_week(self):
        layers = self.render(catalog.BUILTINS["focus-streak"])
        squares = [l for l in layers if l["t"] == "rect"]
        self.assertEqual(len(squares), 7)
        self.assertEqual([l["c"] == squares[0]["c"] for l in squares], [True] * 5 + [False] * 2)
        self.assertEqual(texts(layers)[1], ["12"])
        layers = self.render(catalog.BUILTINS["focus-streak"], habits={})
        self.assertEqual(texts(layers)[1], ["0"])

    def test_flight_rotates_every_ten_seconds(self):
        item = screen("two", ("flight", None, {}), ("none", None, {}))
        first = texts(self.render(item, elapsed=0))[0][0]
        second = texts(self.render(item, elapsed=10.5))[0][0]
        self.assertEqual((first, second), ("WJA123", "ACA150"))
        follow = one("flight", source="follow", callsign="XX1")
        self.assertIn(["CHECK FLIGHT", "--"], texts(self.render(follow)))

    def test_fuzzy_words(self):
        def words(h, m):
            prefix, middle, last = blocks.fuzzy_words(datetime(2026, 1, 1, h, m))
            return prefix, middle, last[0]
        self.assertEqual(words(10, 24), ("NEARLY", "HALF", "PAST TEN"))
        self.assertEqual(words(10, 0), ("IT'S", "TEN", "O'CLOCK"))
        self.assertEqual(words(10, 58), ("NEARLY", "ELEVEN", "O'CLOCK"))
        self.assertEqual(words(23, 47), ("AFTER", "QUARTER", "TO TWELVE"))
        self.assertEqual(blocks.fuzzy_words(datetime(2026, 1, 1, 7, 15))[2], ["PAST SEVEN", "PAST 7"])

    def test_animation(self):
        art = {"a": {"id": "a", "w": 7, "h": 7, "palette": ["#FF0000", "#00FF00"], "fps": 2,
                     "frames": ["0" * 49, "1" * 49]}}
        item = one("art", art_id="a")
        self.assertNotEqual(frame(item, RenderContext(now=self.ctx.now, art=art, elapsed=0)),
                            frame(item, RenderContext(now=self.ctx.now, art=art, elapsed=0.6)))
        for block in ("life", "fire"):
            first = frame(one(block, "#7CFF8A"), RenderContext(now=self.ctx.now, elapsed=5))
            again = frame(one(block, "#7CFF8A"), RenderContext(now=self.ctx.now, elapsed=5))
            later = frame(one(block, "#7CFF8A"), RenderContext(now=self.ctx.now, elapsed=5.6))
            self.assertEqual(first, again)
            self.assertNotEqual(first, later)
        blocks._LIFE_CACHE.clear()
        self.assertEqual(frame(one("life", "#7CFF8A"), RenderContext(now=self.ctx.now, elapsed=5)),
                         frame(one("life", "#7CFF8A"), RenderContext(now=self.ctx.now, elapsed=5)))

    def test_palettes(self):
        item = screen("two", ("time", None, {}), ("date", None, {}), palette="phosphor")
        layers = self.render(item)
        self.assertEqual(layers[0]["grad"], ["#C2FF70", "#36D99C"])
        self.assertEqual(layers[1]["c"], "#2F8A48")
        plain = self.render(screen("two", ("time", None, {}), ("date", "#123456", {})))
        self.assertEqual((plain[0]["c"], plain[1]["c"]), ("#FFFFFF", "#123456"))
        night = render_screen(catalog.BUILTINS["time-classic"], self.ctx, palette="night")
        self.assertEqual((night[0]["c"], night[1]["c"]), ("#FF3B2F", "#7A1E18"))

    def test_radar_and_sun(self):
        layers = self.render(catalog.BUILTINS["sky-radar"])
        points = [l for l in layers if l["t"] == "pts"][0]["p"]
        self.assertEqual(len(points), 8)
        self.assertTrue(all(0 <= x < 31 and 0 <= y < 31 for x, y, _ in points))
        self.assertEqual(texts(layers)[0], ["7"])


class DataNeedsTests(unittest.TestCase):
    def test_needs(self):
        needs = lambda sid: data_needs(catalog.BUILTINS[sid])
        self.assertEqual(needs("time-classic"), set())
        self.assertEqual(needs("weather-now"), {"weather"})
        self.assertEqual(needs("sky-nearby"), {"aircraft:nearby"})
        self.assertEqual(needs("sky-follow"), set())
        self.assertEqual(needs("weather-metar"), {"metar:CYYC"})
        self.assertEqual(needs("focus-pomodoro"), {"timers"})
        self.assertEqual(needs("focus-nextup"), {"calendar"})
        self.assertEqual(needs("sky-sun"), {"sun"})
        self.assertEqual(needs("sky-iss"), {"iss"})
        self.assertEqual(needs("data-health"), {"health"})
        self.assertEqual(needs("data-market"), {"stock:^GSPTSE", "stock:^GSPC", "stock:AAPL"})
        self.assertEqual(data_needs(one("stock", symbols=["shop.to", "SHOP.TO", "bad symbol"])), {"stock:SHOP.TO"})
        self.assertEqual(data_needs(one("stock")), {"stock:^GSPTSE"})
        follow = one("flight", source="follow", callsign="ac 150")
        self.assertEqual(data_needs(follow), {"aircraft:follow:AC150"})
        mixed = screen("icon2", ("weather_icon", None, {}), ("spark", None, {"source": "feed", "feed_id": "feed-0a1b2c3d"}),
                       ("progress", None, {"source": "timer"}))
        self.assertEqual(data_needs(mixed), {"weather", "feed:feed-0a1b2c3d", "timers"})
        self.assertEqual(data_needs({"slots": [None, "x"]}), set())


if __name__ == "__main__":
    unittest.main()

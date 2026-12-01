from __future__ import annotations

from datetime import datetime, timedelta, timezone
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest import mock
import urllib.error

import blocks
import catalog
import library
import providers
import stocks
import web_server
from render import rasterize
from test_providers import NOW, ProviderTestCase

UTC = timezone.utc
NOW_DT = datetime.fromtimestamp(NOW, UTC)  # Fri 2026-10-09 16:24 UTC, US session open
OPEN = int(datetime(2026, 10, 9, 13, 30, tzinfo=UTC).timestamp())
CLOSE = OPEN + 6 * 3600 + 1800


def chart(symbol="AAPL", price=354.0, previous=358.54, closes=None, start=OPEN, end=CLOSE):
    closes = [359.1, None, 357.2, 356.4, 355.0] if closes is None else closes
    return {"chart": {"error": None, "result": [{
        "meta": {"symbol": symbol, "currency": "USD", "shortName": "Apple Inc.",
                 "regularMarketPrice": price, "chartPreviousClose": previous,
                 "previousClose": 1.0, "regularMarketTime": start + 3000,
                 "currentTradingPeriod": {"regular": {"start": start, "end": end}}},
        "timestamp": [start + 300 * i for i in range(len(closes))],
        "indicators": {"quote": [{"close": closes}]}}]}}


def quote(symbol="AAPL", **extra):
    return {**stocks.parse_chart(chart(symbol), symbol, NOW_DT), "updated_at": "2026-10-09T16:23:00Z",
            "error": None, "age_s": 60, **extra}


def stock_screen(layout="full", **options):
    return {"id": "custom-stock", "layout": layout, "style": {"palette": None, "motion": "still"},
            "slots": [{"block": "stock", "color": "#F4F2EE", "options": options}]}


def texts(layers):
    return [layer["s"] if isinstance(layer["s"], str) else layer["s"][0]
            for layer in layers if layer.get("t") == "text"]


class SymbolTests(unittest.TestCase):
    def test_normalize_and_followed(self):
        self.assertEqual(stocks.normalize_symbol(" shop.to "), "SHOP.TO")
        for good in ("AAPL", "BRK-B", "^GSPTSE", "BTC-USD", "USDCAD=X", "GC=F"):
            self.assertEqual(stocks.normalize_symbol(good), good)
        for bad in ("", "AA PL", "^", "../etc", "A" * 17, None, 5, "AAPL;"):
            self.assertIsNone(stocks.normalize_symbol(bad))
        self.assertEqual(stocks.followed_symbols({"symbols": ["aapl", "AAPL", "bad one", "msft"]}),
                         ["AAPL", "MSFT"])
        self.assertEqual(stocks.followed_symbols({}), ["^GSPTSE"])
        self.assertEqual(stocks.followed_symbols({"symbols": "AAPL"}), ["^GSPTSE"])
        self.assertEqual(len(stocks.followed_symbols({"symbols": [f"A{i}" for i in range(20)]})),
                         stocks.MAX_SYMBOLS)

    def test_display_names(self):
        for symbol, name in (("^GSPTSE", "TSX"), ("SHOP.TO", "SHOP"), ("BTC-USD", "BTC"),
                             ("USDCAD=X", "USDCAD"), ("^FCHI", "FCHI"), ("BRK-B", "BRK-B"),
                             ("CL=F", "OIL"), ("AAPL", "AAPL")):
            self.assertEqual(stocks.display_name(symbol), name)

    def test_chart_url_escapes_symbols(self):
        url = stocks.chart_url("^GSPTSE")
        self.assertTrue(url.startswith("https://query1.finance.yahoo.com/v8/finance/chart/%5EGSPTSE?"))
        self.assertIn("interval=5m", url)


class ParseTests(unittest.TestCase):
    def test_quote_change_series_and_session(self):
        result = stocks.parse_chart(chart(), "AAPL", NOW_DT)
        self.assertEqual(result["price"], 354.0)
        self.assertEqual(result["previous_close"], 358.54)  # chartPreviousClose wins
        self.assertAlmostEqual(result["change"], -4.54)
        self.assertAlmostEqual(result["change_pct"], -1.2662, places=3)
        self.assertEqual(result["series"], [359.1, 357.2, 356.4, 355.0])  # gaps dropped
        self.assertTrue(result["market_open"])
        self.assertEqual(result["session_start"], "2026-10-09T13:30:00Z")
        self.assertAlmostEqual(result["progress"], 1500 / 23400, places=3)

    def test_downsample_keeps_ends(self):
        closes = [float(i) for i in range(200)]
        series = stocks.parse_chart(chart(closes=closes), "AAPL", NOW_DT)["series"]
        self.assertEqual(len(series), stocks.SERIES_POINTS)
        self.assertEqual((series[0], series[-1]), (0.0, 199.0))

    def test_errors(self):
        unknown = {"chart": {"result": None, "error": {"code": "Not Found",
                                                       "description": "No data found, symbol may be delisted"}}}
        with self.assertRaisesRegex(ValueError, "No data found"):
            stocks.parse_chart(unknown, "ZZZZ", NOW_DT)
        with self.assertRaisesRegex(ValueError, "mismatch"):
            stocks.parse_chart(chart("MSFT"), "AAPL", NOW_DT)
        with self.assertRaisesRegex(ValueError, "no price"):
            stocks.parse_chart(chart(price=None), "AAPL", NOW_DT)
        for payload in (None, [], {"chart": {}}, {"chart": {"result": [5]}}):
            with self.assertRaises(ValueError):
                stocks.parse_chart(payload, "AAPL", NOW_DT)

    def test_missing_previous_close_and_session(self):
        payload = chart(previous=None)
        payload["chart"]["result"][0]["meta"]["previousClose"] = None
        payload["chart"]["result"][0]["meta"]["currentTradingPeriod"] = {}
        result = stocks.parse_chart(payload, "AAPL", NOW_DT)
        self.assertIsNone(result["change"])
        self.assertIsNone(result["progress"])
        self.assertFalse(result["market_open"])
        self.assertEqual(stocks.change_texts(result), ["--"])

    def test_fetch_maps_404_and_parses_body(self):
        body = json.dumps(chart()).encode()
        response = mock.MagicMock()
        response.__enter__.return_value.read.return_value = body
        with mock.patch("urllib.request.urlopen", return_value=response) as urlopen:
            self.assertEqual(stocks.fetch_quote("AAPL", NOW_DT)["price"], 354.0)
        self.assertIn("Mozilla", urlopen.call_args[0][0].get_header("User-agent"))
        missing = urllib.error.HTTPError("u", 404, "Not Found", {}, io.BytesIO(b"{}"))
        with mock.patch("urllib.request.urlopen", side_effect=missing):
            with self.assertRaisesRegex(ValueError, "unknown symbol"):
                stocks.fetch_quote("ZZZZ")


class FormatTests(unittest.TestCase):
    def test_prices(self):
        for value, text in ((29512.44, "29,512"), (1234.56, "1,234.6"), (354.0, "354.00"),
                            (0.45123, "0.4512"), (None, "--"), (float("nan"), "--"), (True, "--")):
            self.assertEqual(stocks.price_text(value), text)

    def test_changes(self):
        up = {"change": 1.234, "change_pct": 0.8123}
        self.assertEqual(stocks.change_texts(up), ["+0.81%", "+0.8%", "+1%"])
        self.assertEqual(stocks.change_texts(up, "amount"), ["+1.23", "+1.2", "+1"])
        down = {"change": -0.0123, "change_pct": -12.5}
        self.assertEqual(stocks.change_texts(down)[0], "-12.50%")
        self.assertEqual(stocks.change_texts(down, "amount")[0], "-0.0123")
        self.assertEqual(stocks.change_texts({"change": -1234.5}, "amount"), ["-1,234"])
        self.assertEqual(stocks.change_texts({"change": 0, "change_pct": 0})[0], "0.00%")
        self.assertEqual([stocks.direction(q) for q in (up, down, {"change": 0}, {})], [1, -1, 0, 0])

    def test_status_and_polling(self):
        live = quote()
        self.assertEqual(stocks.quote_status(live, NOW_DT), "")
        self.assertEqual(stocks.quote_status({**live, "age_s": 3600}, NOW_DT), "STALE")
        self.assertEqual(stocks.quote_status({**live, "error": "timeout"}, NOW_DT), "STALE")
        evening = NOW_DT + timedelta(hours=6)
        self.assertEqual(stocks.quote_status(live, evening), "CLOSED")  # kept overnight
        self.assertEqual(stocks.quote_status({"price": None, "error": "HTTP 500"}, NOW_DT), "OFFLINE")
        self.assertEqual(stocks.poll_interval(live, NOW_DT), stocks.OPEN_INTERVAL)
        closed = {**live, "market_open": False}
        self.assertEqual(stocks.poll_interval(closed, evening), stocks.CLOSED_INTERVAL)
        # Just before the bell, wake up for the open rather than waiting 15 minutes.
        self.assertEqual(stocks.poll_interval(closed, NOW_DT.replace(hour=13, minute=25)), 300)
        self.assertEqual(stocks.poll_interval({}, NOW_DT), stocks.CLOSED_INTERVAL)


class ProviderTests(ProviderTestCase):
    def test_fetch_snapshot_interval_and_backoff(self):
        provider = self.make()
        with mock.patch.object(stocks, "fetch_quote", side_effect=lambda s, now: stocks.parse_chart(chart(s), s, now)) as fetch:
            provider.update({"stock:AAPL", "stock:bad one", "stock:aapl"})
        self.assertEqual(fetch.call_count, 1)
        snap = provider.snapshot()["stocks"]["AAPL"]
        self.assertEqual((snap["price"], snap["error"], snap["age_s"]), (354.0, None, 0))
        self.clock.advance(30)
        with mock.patch.object(stocks, "fetch_quote") as fetch:
            provider.update({"stock:AAPL"})
        fetch.assert_not_called()
        self.clock.advance(31)
        with mock.patch.object(stocks, "fetch_quote", side_effect=ValueError("unknown symbol")):
            provider.update({"stock:AAPL"})
        snap = provider.snapshot()["stocks"]["AAPL"]
        self.assertEqual((snap["price"], snap["error"]), (354.0, "unknown symbol"))  # last good kept

    def test_closed_market_polls_slowly(self):
        provider = self.make()
        evening = lambda s, now: stocks.parse_chart(chart(s), s, now + timedelta(hours=6))
        with mock.patch.object(stocks, "fetch_quote", side_effect=evening):
            provider.update({"stock:AAPL"})
        self.clock.advance(stocks.OPEN_INTERVAL + 1)
        with mock.patch.object(stocks, "fetch_quote") as fetch:
            provider.update({"stock:AAPL"})
        fetch.assert_not_called()

    def test_restart_reuses_saved_quotes(self):
        state = Path(self.enterContext(tempfile.TemporaryDirectory()))
        (state / "data.json").write_text(json.dumps({"stocks": {
            "AAPL": quote(), "BAD SYMBOL": quote(), "MSFT": {"symbol": "MSFT", "price": None}}}))
        with mock.patch.object(providers.time, "time", return_value=NOW):
            provider = self.make(state_dir=state)
        self.assertEqual(set(provider.snapshot()["stocks"]), {"AAPL"})


class RenderTests(unittest.TestCase):
    def ctx(self, quotes, elapsed=0.0, now=None):
        return blocks.RenderContext(now=now or NOW_DT, elapsed=elapsed, data={"stocks": quotes})

    def test_card_shows_name_change_price_and_chart(self):
        layers = blocks.render_screen(stock_screen(symbols=["AAPL"]), self.ctx({"AAPL": quote()}), strict=True)
        self.assertEqual(texts(layers)[:3], ["AAPL", "-1.27%", "354.00"])
        lines = [l for l in layers if l["t"] == "line"]
        self.assertTrue(lines and all(l["c"] == blocks.STOCK_DOWN for l in lines))
        self.assertLess(max(l["x2"] for l in lines), 10)  # 25 minutes into the session
        self.assertTrue(any(l["t"] == "pts" for l in layers))

    def test_card_rotation_status_and_missing(self):
        quotes = {"AAPL": quote(), "^GSPTSE": quote("^GSPTSE", error="timeout", age_s=3600)}
        screen = stock_screen(symbols=["AAPL", "^GSPTSE", "MSFT"], change="amount", show_chart=False)
        second = texts(blocks.render_screen(screen, self.ctx(quotes, stocks.ROTATE_S), strict=True))
        self.assertEqual(second[0], "TSX")
        self.assertIn("STALE", second)
        third = texts(blocks.render_screen(screen, self.ctx(quotes, 2 * stocks.ROTATE_S), strict=True))
        self.assertEqual(third, ["MSFT", "LOADING"])
        quotes["MSFT"] = {"symbol": "MSFT", "price": None, "error": "unknown symbol"}
        third = texts(blocks.render_screen(screen, self.ctx(quotes, 2 * stocks.ROTATE_S), strict=True))
        self.assertEqual(third, ["MSFT", "NOT FOUND"])
        evening = texts(blocks.render_screen(screen, self.ctx(quotes, now=NOW_DT + timedelta(hours=6)), strict=True))
        self.assertEqual(evening, ["AAPL", "-4.54", "354.00", "CLOSED"])

    def test_watchlist_pages(self):
        symbols = ["AAPL", "MSFT", "SHOP.TO", "^GSPTSE"]
        quotes = {s: quote(s) for s in symbols}
        screen = stock_screen(symbols=symbols, view="list", change="price")
        first = texts(blocks.render_screen(screen, self.ctx(quotes), strict=True))
        self.assertEqual(first, ["AAPL", "354.00", "MSFT", "354.00", "SHOP", "354.00"])
        layers = blocks.render_screen(screen, self.ctx(quotes, stocks.ROTATE_S), strict=True)
        self.assertEqual(texts(layers), ["TSX", "354.00"])
        self.assertEqual([l["on"] for l in layers if l["t"] == "dots"], [[0, 1]])

    def test_forced_palette_and_small_slots(self):
        quotes = {"AAPL": quote()}
        layers = blocks.render_screen(stock_screen(symbols=["AAPL"]), self.ctx(quotes), palette="ember")
        self.assertNotIn(blocks.STOCK_DOWN, json.dumps(layers))
        for layout in catalog.LAYOUTS:
            screen = {**stock_screen(layout, symbols=["AAPL"]), "slots": [
                {"block": "stock", "color": "#F4F2EE", "options": {"symbols": ["AAPL"], "view": "list"}}] * 3}
            rasterize(blocks.render_screen(screen, self.ctx(quotes), strict=True))

    def test_builtins_preview_with_sample_quotes(self):
        for sid in ("data-market", "market-watchlist"):
            layers = blocks.render_screen(catalog.BUILTINS[sid], blocks.sample_context(), strict=True)
            self.assertNotIn("LOADING", texts(layers))
        self.assertIn("market-watchlist", next(s for s in catalog.SHELVES if s["id"] == "markets")["items"])


class ValidationTests(unittest.TestCase):
    def test_symbols_option(self):
        clean = library.validate_options("stock", {"symbols": ["aapl", " shop.to"], "view": "list"})
        self.assertEqual(clean["symbols"], ["AAPL", "SHOP.TO"])
        for bad in ([], "AAPL", ["AAPL", "aapl"], ["AA PL"], [f"A{i}" for i in range(13)], [5]):
            with self.assertRaises(ValueError):
                library.validate_options("stock", {"symbols": bad})


class StockCheckTests(unittest.TestCase):
    def setUp(self):
        web_server._stock_checks.clear()
        self.addCleanup(web_server._stock_checks.clear)

    def test_found_cached_and_previewed(self):
        fetch = mock.Mock(side_effect=lambda s: stocks.parse_chart(chart(s), s, NOW_DT))
        result = web_server.check_stock({"symbol": "aapl"}, fetch=fetch)
        self.assertEqual({k: result[k] for k in ("symbol", "state", "name", "price", "change")},
                         {"symbol": "AAPL", "state": "found", "name": "Apple Inc.",
                          "price": "354.00", "change": "-1.27%"})
        web_server.check_stock({"symbol": "AAPL"}, fetch=fetch)
        self.assertEqual(fetch.call_count, 1)
        self.assertEqual(web_server.checked_quotes()["AAPL"]["price"], 354.0)

    def test_not_found_error_and_bad_input(self):
        self.assertEqual(web_server.check_stock({"symbol": "ZZZZ"}, fetch=mock.Mock(
            side_effect=ValueError("unknown symbol")))["state"], "not_found")
        self.assertEqual(web_server.check_stock({"symbol": "AAPL"}, fetch=mock.Mock(
            side_effect=OSError("offline")))["state"], "error")
        self.assertEqual(web_server._stock_checks, {})
        for body in ({}, {"symbol": "AA PL"}, {"symbol": "AAPL", "x": 1}, []):
            with self.assertRaises(ValueError):
                web_server.check_stock(body)


if __name__ == "__main__":
    unittest.main()

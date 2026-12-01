"""Small, defensive adapter for Yahoo Finance's public chart data.

One request per symbol returns the latest regular-session price, the previous
close and the day's 5-minute closes for the sparkline. No account or API key is
needed. The endpoint is unofficial: keep requests modest (once a minute per
symbol while its market is open, every 15 minutes while it is closed) and treat
any failure as "keep the last good quote".
"""

from __future__ import annotations

from datetime import datetime, timezone
import json
import math
import re
import urllib.error
import urllib.parse
import urllib.request

API = "https://query1.finance.yahoo.com/v8/finance/chart/"
# Yahoo symbols: AAPL, SHOP.TO, BRK-B, ^GSPTSE, BTC-USD, USDCAD=X, GC=F.
SYMBOL_RE = re.compile(r"\^?[A-Z0-9][A-Z0-9.\-=]{0,15}")
MAX_SYMBOLS = 12
DEFAULT_SYMBOLS = ("^GSPTSE",)
ROTATE_S = 8
LIST_ROWS = 3
OPEN_INTERVAL = 60
CLOSED_INTERVAL = 900
STALE_S = 10 * 60  # an open market quote older than this is shown as stale
SERIES_POINTS = 64
SESSION_MAX_S = 86400
FETCH_TIMEOUT = 10
MAX_BYTES = 512 * 1024
# Yahoo rejects some non-browser user agents with HTTP 429.
USER_AGENT = "Mozilla/5.0 (X11; Linux aarch64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0 Safari/537.36"

# Friendlier panel names for symbols that are cryptic on their own.
SHORT_NAMES = {
    "^GSPTSE": "TSX", "^GSPC": "SPX", "^DJI": "DOW", "^IXIC": "NASDAQ", "^NDX": "NDX",
    "^RUT": "RUSSELL", "^VIX": "VIX", "^FTSE": "FTSE", "^GDAXI": "DAX", "^N225": "NIKKEI",
    "^HSI": "HANG SENG", "GC=F": "GOLD", "SI=F": "SILVER", "CL=F": "OIL", "NG=F": "NAT GAS",
}


def normalize_symbol(value) -> str | None:
    """Uppercase and check a Yahoo symbol; None when it cannot be one."""
    if not isinstance(value, str):
        return None
    symbol = value.strip().upper()
    return symbol if SYMBOL_RE.fullmatch(symbol) else None


def followed_symbols(options: dict) -> list[str]:
    """Saved, valid symbols in order without repeats, or the default index."""
    values = options.get("symbols") if isinstance(options, dict) else None
    symbols = []
    for value in values if isinstance(values, list) else ():
        symbol = normalize_symbol(value)
        if symbol and symbol not in symbols:
            symbols.append(symbol)
    return symbols[:MAX_SYMBOLS] or list(DEFAULT_SYMBOLS)


def display_name(symbol: str) -> str:
    """Short panel name: SHOP.TO → SHOP, BTC-USD → BTC, USDCAD=X → USDCAD, ^GSPTSE → TSX."""
    if symbol in SHORT_NAMES:
        return SHORT_NAMES[symbol]
    name = symbol.lstrip("^")
    if name.endswith("=X"):
        return name[:-2]
    if name.endswith("=F"):
        return name[:-2]
    if re.fullmatch(r"[A-Z0-9]+-(USD|CAD|EUR|GBP|USDT)", name):
        return name.split("-")[0]
    if re.fullmatch(r"[A-Z0-9\-]+\.[A-Z]{1,3}", name):
        return name.rsplit(".", 1)[0]
    return name


def chart_url(symbol: str) -> str:
    query = urllib.parse.urlencode({"range": "1d", "interval": "5m", "includePrePost": "false"})
    return f"{API}{urllib.parse.quote(symbol, safe='')}?{query}"


def _number(value) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    value = float(value)
    return value if math.isfinite(value) else None


def _epoch(value) -> int | None:
    number = _number(value)
    return int(number) if number is not None and 0 < number < 10 ** 11 else None


def _iso(epoch: int | None) -> str | None:
    if epoch is None:
        return None
    return datetime.fromtimestamp(epoch, timezone.utc).isoformat().replace("+00:00", "Z")


def _downsample(values: list[float], size: int = SERIES_POINTS) -> list[float]:
    if len(values) <= size:
        return values
    step = (len(values) - 1) / (size - 1)
    return [values[round(i * step)] for i in range(size)]


def _object(value) -> dict:
    return value if isinstance(value, dict) else {}


def chart_error(payload) -> str | None:
    """Yahoo's own explanation inside an error body, e.g. an unknown symbol."""
    error = _object(_object(_object(payload).get("chart")).get("error"))
    text = error.get("description") or error.get("code")
    return str(text)[:80] if text else None


def parse_chart(payload, symbol: str, now: datetime | None = None) -> dict:
    """The latest quote, previous close and today's closes for one symbol."""
    now = now or datetime.now(timezone.utc)
    results = _object(_object(payload).get("chart")).get("result")
    if not isinstance(results, list) or not results or not isinstance(results[0], dict):
        raise ValueError(chart_error(payload) or "no quote data")
    result = results[0]
    meta = _object(result.get("meta"))
    if str(meta.get("symbol", symbol)).upper() != symbol:
        raise ValueError("quote symbol mismatch")
    price = _number(meta.get("regularMarketPrice"))
    if price is None:
        raise ValueError("no price")
    previous = _number(meta.get("chartPreviousClose")) or _number(meta.get("previousClose"))
    regular = _object(_object(meta.get("currentTradingPeriod")).get("regular"))
    start, end = _epoch(regular.get("start")), _epoch(regular.get("end"))
    if start is None or end is None or not 0 < end - start <= SESSION_MAX_S:
        start = end = None
    stamps = result.get("timestamp") if isinstance(result.get("timestamp"), list) else []
    quotes = _object(result.get("indicators")).get("quote")
    closes = _object(quotes[0]).get("close") if isinstance(quotes, list) and quotes else None
    closes = closes if isinstance(closes, list) else []
    series, last_stamp = [], None
    for stamp, close in zip(stamps, closes):
        value, stamp = _number(close), _epoch(stamp)
        if value is not None and stamp is not None:
            series.append(value)
            last_stamp = stamp
    progress = None
    if start is not None and last_stamp is not None:
        # Where today's line ends, so a morning chart does not stretch the full width.
        progress = round(max(0.0, min(1.0, (last_stamp + 300 - start) / (end - start))), 3)
    epoch_now = now.timestamp()
    market_open = start is not None and start <= epoch_now < end
    change = price - previous if previous is not None else None
    name = meta.get("shortName") or meta.get("longName") or symbol
    return {
        "symbol": symbol, "name": str(name)[:60],
        "currency": str(meta.get("currency") or "")[:8],
        "price": price, "previous_close": previous, "change": change,
        "change_pct": change / previous * 100 if change is not None and previous else None,
        "series": [round(v, 6) for v in _downsample(series)], "progress": progress,
        "market_open": market_open, "market_time": _iso(_epoch(meta.get("regularMarketTime"))),
        "session_start": _iso(start), "session_end": _iso(end),
    }


def fetch_quote(symbol: str, now: datetime | None = None, timeout: float = FETCH_TIMEOUT) -> dict:
    """GET and parse one symbol. Raises ValueError("unknown symbol") for a 404."""
    request = urllib.request.Request(chart_url(symbol), headers={
        "User-Agent": USER_AGENT, "Accept": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            body = response.read(MAX_BYTES + 1)
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            raise ValueError("unknown symbol") from None
        raise
    if len(body) > MAX_BYTES:
        raise ValueError("response too large")
    return parse_chart(json.loads(body), symbol, now)


def poll_interval(quote: dict, now: datetime) -> int:
    """Once a minute in session (or just before it opens); otherwise every 15 minutes."""
    if quote.get("market_open"):
        return OPEN_INTERVAL
    try:
        start = datetime.fromisoformat(str(quote.get("session_start")).replace("Z", "+00:00"))
    except ValueError:
        return CLOSED_INTERVAL
    until = (start - now).total_seconds()
    if 0 < until < CLOSED_INTERVAL:
        return max(OPEN_INTERVAL, int(until))
    return CLOSED_INTERVAL


def price_text(value) -> str:
    """Prices sized for the panel: 29,512 · 1,234.5 · 354.00 · 0.4512."""
    value = _number(value)
    if value is None:
        return "--"
    size = abs(value)
    if size >= 10000:
        return f"{value:,.0f}"
    if size >= 1000:
        return f"{value:,.1f}"
    if size >= 1:
        return f"{value:.2f}"
    return f"{value:.4f}"


def change_texts(quote: dict, mode: str = "percent") -> list[str]:
    """Longest-first candidates for the change, e.g. ['+1.27%', '+1.3%', '+1%']."""
    if mode == "amount":
        change = _number(quote.get("change"))
        if change is None:
            return ["--"]
        sign = "+" if change > 0 else "-" if change < 0 else ""
        size = abs(change)
        digits = (0,) if size >= 1000 else (2, 1, 0) if size >= 1 else (4, 3, 2)
        return [f"{sign}{size:,.{d}f}" for d in digits]
    pct = _number(quote.get("change_pct"))
    if pct is None:
        return ["--"]
    sign = "+" if pct > 0 else "-" if pct < 0 else ""
    return [f"{sign}{abs(pct):.{d}f}%" for d in (2, 1, 0)]


def direction(quote: dict) -> int:
    change = _number(quote.get("change"))
    return 0 if not change else 1 if change > 0 else -1


def is_open(quote: dict, now: datetime) -> bool:
    """Judge the session from its hours, so a quote kept overnight reads as closed."""
    try:
        start = datetime.fromisoformat(str(quote.get("session_start")).replace("Z", "+00:00"))
        end = datetime.fromisoformat(str(quote.get("session_end")).replace("Z", "+00:00"))
    except ValueError:
        return bool(quote.get("market_open"))
    return start <= now < end


def quote_status(quote: dict, now: datetime) -> str:
    """'' when live, else CLOSED, STALE or OFFLINE for the panel's corner."""
    if quote.get("price") is None:
        return "OFFLINE" if quote.get("error") else ""
    age = quote.get("age_s")
    if is_open(quote, now):
        stale = isinstance(age, (int, float)) and not isinstance(age, bool) and age > STALE_S
        return "STALE" if stale or quote.get("error") else ""
    return "CLOSED"

"""Turn a screen (layout + blocks) into layers and pixels for the panel."""

from __future__ import annotations

import math
import re
import unicodedata
import zlib
from dataclasses import dataclass, field, replace
from datetime import date, datetime, timedelta, timezone
from functools import lru_cache
from typing import Callable, NamedTuple
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import catalog
import nhl
import stocks
from nhl_logos import LOGOS as NHL_LOGOS
from clock_faces import draw_face
from airline_logos import LOGOS, airline_for
from render import ICONS, WIDTH, HEIGHT, FONTS, fit_text, font_settings, hex_color, jround, measure, mix, rasterize

WHITE = "#FFFFFF"
INK, MUTED, FAINT, AMBER = catalog.INK, catalog.MUTED, catalog.FAINT, catalog.AMBER
COLOR_RE = re.compile(r"#[0-9A-Fa-f]{6}")
WEEKDAYS = ("MONDAY", "TUESDAY", "WEDNESDAY", "THURSDAY", "FRIDAY", "SATURDAY", "SUNDAY")
MONTHS = ("JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC")
HOUR_WORDS = ("TWELVE", "ONE", "TWO", "THREE", "FOUR", "FIVE", "SIX", "SEVEN", "EIGHT",
              "NINE", "TEN", "ELEVEN")
WEATHER = {"sun": ("SUNNY", "SUN", "#FFC83D"), "cloud": ("CLOUDY", "CLOUD", "#C9D2FF"),
           "rain": ("RAINY", "RAIN", "#7CB8FF"), "snow": ("SNOWY", "SNOW", "#E8F6FF"),
           "storm": ("STORMY", "STORM", "#FFB23F"), "fog": ("FOGGY", "FOG", "#A3A19B"),
           "moon": ("CLEAR", "CLEAR", "#C9D2FF")}
FLIGHT_CATEGORY = {"VFR": "#5AE08A", "MVFR": "#7CB8FF", "IFR": "#FF5A5A", "LIFR": "#FF7AB6"}
ICON_TEXT = {"heart": "<3", "star": "+", "check": "OK", "note": "!"}
FIRE_RAMP = ("#FF3D1F", "#FF7A1F", "#FFB83D", "#FFE9A0")
FLIGHT_ROTATE_S = 10.0
LIFE_RATE, LIFE_CYCLE = 4, 240


class Rect(NamedTuple):
    x: int
    y: int
    w: int
    h: int

    def sub(self, dx: int, dy: int, w: int, h: int) -> Rect:
        return Rect(self.x + dx, self.y + dy, w, h)

    @property
    def full(self) -> bool:
        return self.w >= WIDTH and self.h >= HEIGHT

    @property
    def icon_fits(self) -> bool:
        return self.w >= 7 and self.h >= 7


@dataclass
class RenderContext:
    now: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    elapsed: float = 0.0
    data: dict = field(default_factory=dict)
    units: dict = field(default_factory=lambda: {"temp": "C", "distance": "nm"})
    art: dict = field(default_factory=dict)
    habits: dict = field(default_factory=dict)
    timers: dict = field(default_factory=dict)
    nhl_elapsed: float | None = None
    animate_clock: bool = True
    nhl_postgame: bool = False
    music_elapsed: float | None = None


def _valid_color(value) -> bool:
    if isinstance(value, str):
        return bool(COLOR_RE.fullmatch(value))
    return (isinstance(value, (list, tuple)) and len(value) == 2
            and all(isinstance(v, str) and COLOR_RE.fullmatch(v) for v in value))


def solid(color) -> str:
    return color[0] if isinstance(color, (list, tuple)) else color


def dim(color, amount: float = 0.45) -> str:
    return hex_color(mix("#000000", solid(color), amount))


def paint(color) -> dict:
    return {"grad": list(color)} if isinstance(color, (list, tuple)) else {"c": color}


def T(r: Rect, strings, color, **extra) -> dict:
    """Auto-fit text in a rect, trying each candidate string."""
    strings = [strings] if isinstance(strings, str) else list(strings)
    return {"t": "text", "f": "auto", "s": strings, "x": r.x, "y": r.y, "w": r.w, "h": r.h,
            **paint(color), **extra}


def long_text(r: Rect, text: str, color, **extra) -> dict:
    """Fit text, or scroll it in the largest font the rect's height allows."""
    if not fit_text([text], r.w, r.h)[2]:
        return T(r, [text], color, **extra)
    font = "5x7" if r.h >= 7 else "3x5"
    return {"t": "text", "f": font, "s": text, "x": r.x, "y": r.y, "w": r.w, "h": r.h,
            "scroll": True, **paint(color), **extra}


def icon(name: str, x: int, y: int, color, w: int | None = None, h: int | None = None) -> dict:
    layer = {"t": "icon", "n": name if name in ICONS else "plane", "x": x, "y": y, "c": solid(color)}
    if w:
        layer.update(w=w, h=h)
    return layer


@dataclass
class Slot:
    rect: Rect
    block: str
    color: object
    options: dict
    palette: dict | None
    forced: bool
    screen_id: str
    ctx: RenderContext

    def opt(self, name: str):
        spec = catalog.BLOCKS.get(self.block, {}).get("options", {}).get(name, {})
        value, default = self.options.get(name), spec.get("default")
        kind = spec.get("type")
        if value is None:
            return default
        if kind == "bool":
            return bool(value)
        if kind == "int":
            try:
                return max(spec.get("min", value), min(spec.get("max", value), int(value)))
            except (TypeError, ValueError):
                return default
        if kind == "enum":
            return value if value in spec.get("choices", ()) else default
        if kind == "color":
            return value if _valid_color(value) else default
        return value if isinstance(value, str) else default

    def accent(self, default) -> object:
        value = None if self.forced else self.opt("accent")
        if value:
            return value
        return self.palette["secondary"] if self.palette else default

    def icon_color(self, default) -> str:
        value = None if self.forced else self.opt("icon_color")
        if value:
            return solid(value)
        return solid(self.palette["primary"]) if self.palette else default

    def placeholder(self, strings, rect: Rect | None = None) -> list[dict]:
        return [T(rect or self.rect, strings, dim(self.color))]

    @property
    def data(self) -> dict:
        return self.ctx.data or {}

    def source(self, key: str) -> dict | None:
        value = self.data.get(key)
        return value if isinstance(value, dict) else None

    def local(self, value) -> datetime | None:
        return parse_time(value, self.ctx.now.tzinfo)


def parse_time(value, tz=None) -> datetime | None:
    if isinstance(value, (int, float)):
        moment = datetime.fromtimestamp(value, timezone.utc)
    elif isinstance(value, str):
        try:
            moment = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            return None
        if moment.tzinfo is None:
            moment = moment.replace(tzinfo=timezone.utc)
    else:
        return None
    return moment.astimezone(tz) if tz else moment


def clock_text(moment: datetime, h24: bool) -> str:
    if h24:
        return f"{moment.hour:02d}:{moment.minute:02d}"
    return f"{moment.hour % 12 or 12}:{moment.minute:02d}"


def temp_value(celsius, units: dict) -> int | None:
    if not isinstance(celsius, (int, float)):
        return None
    return jround(celsius * 9 / 5 + 32 if units.get("temp") == "F" else celsius)


def distance_text(nm, units: dict) -> tuple[str, str] | None:
    if not isinstance(nm, (int, float)):
        return None
    km = units.get("distance") == "km"
    value = nm * 1.852 if km else nm
    text = f"{value:.1f}" if value < 10 else str(jround(value))
    return text, "KM" if km else "NM"


def minutes_text(minutes) -> str:
    minutes = max(0, int(minutes))
    return f"{minutes}M" if minutes < 100 else f"{minutes // 60}H{minutes % 60:02d}"


def age_text(seconds) -> str:
    if not isinstance(seconds, (int, float)):
        return "--"
    seconds = int(seconds)
    if seconds < 60:
        return f"{seconds}S"
    if seconds < 3600:
        return f"{seconds // 60}M"
    return f"{seconds // 3600}H"


def rnd(i: float) -> float:
    value = math.sin(i * 127.1 + 311.7) * 43758.5453
    return value - math.floor(value)


# --- time -----------------------------------------------------------------

def b_time(s: Slot) -> list[dict]:
    now, r = s.ctx.now, s.rect
    value = clock_text(now, s.opt("h24"))
    if s.opt("show_seconds"):
        value += f":{now.second:02}"
    if s.opt("colon_blink") and now.second % 2:
        value = value.replace(":", " ")
    font = s.opt("font")
    if s.opt("show_seconds") and font not in ("auto", "block", "max") and measure(value, font)[0] > r.w:
        return [T(r, [value], s.color)]
    if font in ("block", "max") or (font != "auto" and measure(value, font)[1] <= r.h):
        return [{"t": "text", "f": font, "s": value, "x": r.x, "y": r.y, "w": r.w, "h": r.h,
                 "scroll": True, **paint(s.color)}]
    return [T(r, [value], s.color)]


def b_date(s: Slot) -> list[dict]:
    now, r = s.ctx.now, s.rect
    wd, mon, day = WEEKDAYS[now.weekday()][:3], MONTHS[now.month - 1], str(now.day)
    style = s.opt("style")
    if style == "stack" and r.h >= 14:
        half = (r.h - 2) // 2
        return [T(r.sub(0, 0, r.w, half), _weekday_strings(now, r.w), s.color),
                T(r.sub(0, half + 2, r.w, half), [day], s.accent(s.color))]
    if style == "short":
        return [T(r, [f"{wd} {day}", f"{mon} {day}", day], s.color)]
    return [T(r, [f"{wd} {mon} {day}", f"{mon} {day}", f"{wd} {day}", day], s.color)]


def _weekday_strings(now: datetime, width: int) -> list[str]:
    name = WEEKDAYS[now.weekday()]
    return [name, name[:3]] + ([name[0]] if width < measure(name[:3], "3x5")[0] else [])


def b_weekday(s: Slot) -> list[dict]:
    return [T(s.rect, _weekday_strings(s.ctx.now, s.rect.w), s.color)]


NIGHT_BLUE = "#7CB8FF"


def city_time(code: str, now: datetime) -> tuple[datetime, list[str]] | None:
    """Local time in a catalog city and its offset from the device, as candidate
    strings from longest to shortest ("+7H"; "+5:30" or "+5.5")."""
    city = catalog.CITIES.get(code)
    if not city:
        return None
    try:
        there = now.astimezone(ZoneInfo(city[1]))
    except (ZoneInfoNotFoundError, ValueError):
        return None
    minutes = round((there.utcoffset() - now.utcoffset()).total_seconds() / 60)
    sign = "-" if minutes < 0 else "+"
    hours, rest = divmod(abs(minutes), 60)
    if not rest:
        return there, [f"{sign}{hours}H"]
    return there, [f"{sign}{hours}:{rest:02d}", f"{sign}{abs(minutes) / 60:.1f}"]


def b_world(s: Slot) -> list[dict]:
    r, code = s.rect, s.opt("city")
    found = city_time(code, s.ctx.now)
    if not found:
        return s.placeholder(["SET UP", "SET"])
    there, offset = found
    label = (s.opt("label") or code).strip().upper()[:4] or code
    value = clock_text(there, s.opt("h24"))
    if s.opt("show_seconds"):
        value += f":{there.second:02}"
    night = there.hour < 6 or there.hour >= 20
    color = s.accent(NIGHT_BLUE) if night else s.color
    if there.date() != s.ctx.now.date():
        offset = [WEEKDAYS[there.weekday()][:3]]
    if r.full:
        return [T(r.sub(0, 0, r.w, 21), [value], color),
                T(r.sub(0, 23, 31, 9), [label], s.color, a="l"),
                T(r.sub(33, 23, 31, 9), offset, dim(s.color, .7), a="r")]
    return [T(r, [f"{label} {value}", value], color)]


def b_analog(s: Slot) -> list[dict]:
    r, now = s.rect, s.ctx.now
    radius = (min(r.w, r.h) - 1) // 2
    if radius < 3:
        return b_time(s)
    wide = r.w >= 2 * radius + 1 + 12
    cx = r.x + radius if wide else r.x + (r.w - 1) // 2
    cy = r.y + (r.h - 1) // 2
    face = s.opt("face") if not s.forced and s.opt("face") else dim(s.color, 0.25)
    layers = [{"t": "analog", "cx": cx, "cy": cy, "r": radius, "hr": now.hour, "mn": now.minute,
               "c": solid(face), "hc": solid(s.color), "mc": solid(s.accent(s.color))}]
    if s.opt("show_seconds"):
        angle = now.second / 60 * math.tau - math.pi / 2
        layers.append({"t": "line", "x1": cx, "y1": cy,
                       "x2": cx + round((radius - 1) * math.cos(angle)),
                       "y2": cy + round((radius - 1) * math.sin(angle)),
                       "c": solid(s.accent("#FF645B"))})
    side = r.sub(2 * radius + 2, 0, r.w - 2 * radius - 2, (r.h - 2) // 2)
    if wide:
        layers.append(T(side, _weekday_strings(now, side.w)[1:], s.color))
    if wide and r.h >= 16:
        layers.append(T(side._replace(y=r.y + side.h + 2), [str(now.day)], s.accent(s.color)))
    return layers


def fuzzy_words(now: datetime) -> tuple[str, str, list[str]]:
    """Return (prefix, middle, last-line candidates) for a time in words."""
    minutes = now.minute + now.second / 60
    quarter = int((minutes + 7.5) // 15)
    diff = minutes - quarter * 15
    prefix = "NEARLY" if diff < -1 else "AFTER" if diff > 1 else "IT'S"
    hour = now.hour % 12
    after = (hour + 1) % 12
    if quarter in (0, 4):
        h = hour if quarter == 0 else after
        return prefix, HOUR_WORDS[h], ["O'CLOCK"]
    if quarter == 3:
        return prefix, "QUARTER", [f"TO {HOUR_WORDS[after]}", f"TO {after or 12}"]
    middle = "QUARTER" if quarter == 1 else "HALF"
    return prefix, middle, [f"PAST {HOUR_WORDS[hour]}", f"PAST {hour or 12}"]


def b_fuzzy(s: Slot) -> list[dict]:
    r = s.rect
    prefix, middle, last = fuzzy_words(s.ctx.now)
    if r.h >= 16:
        height = (r.h - 2) // 3
        return [T(r.sub(0, 0, r.w, height), [prefix], dim(s.color, 0.38)),
                T(r.sub(0, height + 1, r.w, height), [middle], s.color),
                T(r.sub(0, 2 * (height + 1), r.w, height), last, s.accent(s.color))]
    return [T(r, [f"{middle} {last[0]}", f"{middle} {last[-1]}", middle], s.color)]


# --- weather --------------------------------------------------------------

def b_temp(s: Slot) -> list[dict]:
    weather, r, units = s.source("weather"), s.rect, s.ctx.units
    now = temp_value((weather or {}).get("temp_c"), units)
    high = temp_value((weather or {}).get("high_c"), units)
    low = temp_value((weather or {}).get("low_c"), units)
    which = s.opt("which")
    code = (weather or {}).get("code")
    words = WEATHER.get(code, ("--", "--", MUTED))
    hilo = [f"H{high} L{low}", f"{high}/{low}"] if high is not None and low is not None else ["--"]
    if r.full and which in ("now", "sky"):
        value = [f"{now}°"] if now is not None else ["--°"]
        high_color, low_color = s.accent("#FFB86B"), s.accent("#7CB8FF")
        return [icon(code if code in WEATHER else "cloud", r.x + 1, r.y + 1,
                     s.icon_color(words[2]) if code in WEATHER else dim(s.color), 21, 21),
                T(r.sub(24, 0, 38, 15), value, s.color if now is not None else dim(s.color)),
                T(r.sub(24, 17, 38, 5), words[0],
                  s.accent("#B8BDC8") if code in WEATHER else dim(s.color), f="3x5"),
                T(r.sub(2, 25, 29, 5), f"H {high}°" if high is not None else "H --",
                  high_color if high is not None else dim(high_color), f="3x5", a="l"),
                T(r.sub(33, 25, 29, 5), f"L {low}°" if low is not None else "L --",
                  low_color if low is not None else dim(low_color), f="3x5", a="r")]
    unit = units.get("temp", "C")
    options = {"now": [f"{now}°{unit}", f"{now}°"] if now is not None else None,
               "high": [f"H{high}", f"{high}°"] if high is not None else None,
               "low": [f"L{low}", f"{low}°"] if low is not None else None,
               "hilo": hilo if high is not None and low is not None else None,
               "sky": [f"{now}° {words[0]}", f"{now}° {words[1]}", f"{now}°"] if now is not None else None}
    strings = options.get(which)
    return [T(r, strings, s.color)] if strings else s.placeholder(["--°", "--"])


def b_weather_icon(s: Slot) -> list[dict]:
    weather, r = s.source("weather"), s.rect
    code = (weather or {}).get("code")
    if code not in WEATHER:
        if r.icon_fits:
            return [icon("cloud", r.x, r.y, dim(s.color), r.w, r.h)]
        return s.placeholder(["--"])
    if r.icon_fits:
        return [icon(code, r.x, r.y, s.color, r.w, r.h)]
    return [T(r, [WEATHER[code][0], WEATHER[code][1]], s.color)]


def b_rain(s: Slot) -> list[dict]:
    weather, r = s.source("weather"), s.rect
    if not weather:
        return s.placeholder(["--"])
    minutes = weather.get("rain_in_min")
    if isinstance(minutes, (int, float)):
        value = "NOW" if minutes <= 0 else minutes_text(minutes)
        label = "RAINING" if minutes <= 0 else "RAIN IN"
        small = [f"RAIN {value}", value]
    else:
        value, label, small = "DRY", "NO RAIN", ["NO RAIN", "DRY"]
    if not r.full:
        return [T(r, small, s.color)]
    return [icon("rain", r.x, r.y, s.icon_color("#7CB8FF"), 14, 32),
            T(r.sub(16, 0, r.w - 16, 9), [label, label.split()[0]], s.accent(MUTED)),
            T(r.sub(16, 11, r.w - 16, 21), [value], s.color)]


def b_hourly(s: Slot) -> list[dict]:
    weather, r = s.source("weather"), s.rect
    temps = [temp_value(v, s.ctx.units) for v in (weather or {}).get("hourly_c") or ()]
    temps = [v for v in temps if v is not None]
    if not temps:
        return s.placeholder(["NO DATA", "--"])
    layers = []
    if r.h >= 12:
        header = 9 if r.h >= 24 else 5
        layers.append(T(r.sub(0, 0, r.w, header), [f"NEXT {len(temps)}H", "NEXT"], MUTED))
        r = r.sub(0, header + 2, r.w, r.h - header - 2)
    return layers + [spark(r, temps, s.color, s.accent(None))]


def spark(r: Rect, values: list[float], color, top=None) -> dict:
    values = values[:max(1, r.w)]
    bw = max(1, r.w // len(values))
    total = min(r.w, bw * len(values))
    c2 = top if top else (color[1] if isinstance(color, (list, tuple)) else None)
    layer = {"t": "spark", "x": r.x + (r.w - total) // 2, "y": r.y, "w": total, "h": r.h,
             "d": values, "c": solid(color)}
    if c2:
        layer["c2"] = solid(c2)
    return layer


def b_metar(s: Slot) -> list[dict]:
    r = s.rect
    station = str(s.opt("station") or "").strip().upper()
    if not station:
        return s.placeholder(["SET UP", "SET"])
    report = ((s.source("metar") or {}).get(station))
    if not isinstance(report, dict):
        return s.placeholder([station, "--"])
    category = str(report.get("category") or "--").upper()
    cat_color = FLIGHT_CATEGORY.get(category, MUTED)
    kt, gust = report.get("wind_kt"), report.get("gust_kt")
    if not isinstance(kt, (int, float)):
        wind = ["--"]
    elif kt == 0:
        wind = ["CALM"]
    elif gust:
        wind = [f"{kt}G{gust}KT", f"{kt}G{gust}", f"{kt}KT"]
    else:
        wind = [f"{kt}KT", str(kt)]
    if r.full:
        return [T(r.sub(0, 0, 31, 9), [station], s.color, a="l"),
                T(r.sub(33, 0, 31, 9), [category], cat_color, a="r"),
                icon("wind", r.x, r.y + 11, s.icon_color("#8FD3FF"), 14, 21),
                T(r.sub(16, 11, r.w - 16, 21), wind, s.color)]
    field_ = s.opt("field")
    if field_ == "station":
        return [T(r, [station], s.color)]
    if field_ == "wind":
        return [T(r, wind, s.color)]
    return [T(r, [category], cat_color)]


# --- sky ------------------------------------------------------------------

def _callsign(value) -> str:
    return re.sub(r"[\s-]+", "", str(value or "")).upper()


def _plane(s: Slot) -> tuple[dict | None, str]:
    aircraft = s.source("aircraft") or {}
    if s.opt("source") == "follow":
        wanted = _callsign(s.opt("callsign"))
        follows = aircraft.get("follow")
        if isinstance(follows, dict) and isinstance(follows.get(wanted), dict):
            return follows[wanted], "follow"
        lookup_state = ((aircraft.get("follow_status") or {}).get(wanted) or {}).get("state")
        nearby_match = next((plane for plane in aircraft.get("nearby") or ()
                             if isinstance(plane, dict) and _callsign(plane.get("callsign")) == wanted), None)
        if nearby_match and lookup_state not in ("not_seen", "error"):
            return nearby_match, "follow"
        if isinstance(follows, dict) and wanted in follows:
            return None, "follow"
        tracked = aircraft.get("tracked")
        if isinstance(tracked, dict) and (not wanted or _callsign(tracked.get("callsign")) == wanted):
            return tracked, "follow"
        return None, "follow" if wanted else "setup"
    nearby = [p for p in aircraft.get("nearby") or () if isinstance(p, dict)]
    if not nearby:
        return None, "nearby"
    return nearby[int(s.ctx.elapsed // FLIGHT_ROTATE_S) % len(nearby)], "nearby"


def _flight_strings(s: Slot, plane: dict, mode: str) -> dict[str, list[str]]:
    callsign = _callsign(plane.get("callsign")) or "----"
    prefix = re.match(r"[A-Z]*", callsign).group() or callsign
    route = str(plane.get("route") or "").upper()
    if mode == "follow":
        remaining = plane.get("remaining_min")
        rem = minutes_text(remaining) if isinstance(remaining, (int, float)) else "--"
        detail = [f"{rem} LEFT", rem]
    else:
        dist = distance_text(plane.get("distance_nm"), s.ctx.units)
        alt = plane.get("altitude_ft")
        alt_text = f"{jround(alt / 1000)}K" if isinstance(alt, (int, float)) else ""
        dist_text = "".join(dist) if dist else "--"
        detail = [f"{dist_text} {alt_text}".strip(), dist_text]
    return {"callsign": [callsign, prefix], "route": [route] if route else detail, "detail": detail}


def b_flight(s: Slot) -> list[dict]:
    r = s.rect
    plane, mode = _plane(s)
    if mode == "setup":
        return s.placeholder(["SET UP", "SET"])
    if plane is None:
        status = ((s.source("aircraft") or {}).get("follow_status") or {}).get(
            _callsign(s.opt("callsign")), {}).get("state")
        missing = {"checking": "LOOKING", "not_seen": "NO SIGNAL",
                   "error": "FEED ERROR"}.get(status, "CHECK FLIGHT")
        if not r.full:
            return s.placeholder(["NO PLANES", "NONE", "--"] if mode == "nearby" else
                                 [missing, "CHECK" if status is None else "--"])
        label = ["IN RANGE"] if mode == "nearby" else [_callsign(s.opt("callsign")) or "--"]
        return [icon("plane", r.x, r.y, dim(s.icon_color(AMBER)), 14, 21),
                T(r.sub(16, 0, r.w - 16, 21), ["NONE", "--"] if mode == "nearby" else [missing, "--"], dim(s.color)),
                T(r.sub(0, 23, r.w, 9), label, dim(s.accent(MUTED)))]
    strings = _flight_strings(s, plane, mode)
    if not r.full:
        return [T(r, strings[s.opt("field")], s.color)]
    if mode == "follow":
        return _follow_card(s, plane, strings)
    if LOGOS.get(airline_for(plane), {}).get('placement') == 'wide':
        return _wide_flight_card(s, plane, strings, mode)
    headline, secondary, footer = _flight_card_fields(s, strings)
    return [flight_logo(s, plane),
            T(r.sub(24, 0, r.w - 24, 10), headline, s.color),
            T(r.sub(24, 12, r.w - 24, 9), secondary, s.accent("#8FD3FF")),
            T(r.sub(0, 23, r.w, 9), footer, s.accent(MUTED))]


def _flight_card_fields(s: Slot, strings: dict) -> tuple[list[str], list[str], list[str]]:
    """Show chooses the headline; keep the other two fields as context."""
    order = {"callsign": ("callsign", "route", "detail"),
             "route": ("route", "callsign", "detail"),
             "detail": ("detail", "callsign", "route")}[s.opt("field")]
    return tuple(strings[key] for key in order)


def flight_logo(s: Slot, plane: dict) -> dict:
    """Render square marks beside the text, or a wide wordmark above it."""
    r = s.rect
    logo = LOGOS.get(airline_for(plane))
    if not logo:
        return icon(plane.get("icon") or "plane", r.x, r.y, s.icon_color(AMBER), 22, 22)
    rows, palette = logo['rows'], logo['palette']
    width, height = (r.w, 18) if logo.get('placement') == 'wide' else (22, 22)
    return {'t': 'px', 'x': r.x + (width - len(rows[0])) // 2,
            'y': r.y + (height - len(rows)) // 2, 'rows': rows,
            'pal': {format(i, 'x'): color for i, color in enumerate(palette)}}


def _wide_flight_card(s: Slot, plane: dict, strings: dict, mode: str) -> list[dict]:
    """Keep a horizontal wordmark legible without dropping the flight fields."""
    r = s.rect
    headline, secondary, footer = _flight_card_fields(s, strings)
    headline_w = min(40, max(31, measure(headline[0], '3x5')[0]))
    layers = [flight_logo(s, plane),
              T(r.sub(0, 19, headline_w, 5), headline, s.color),
              T(r.sub(headline_w + 2, 19, r.w - headline_w - 2, 5), secondary, s.accent('#8FD3FF')),
              T(r.sub(0, 27, r.w, 5), footer, s.accent(MUTED))]
    if mode == 'follow':
        progress = plane.get('progress')
        value = max(0.0, min(1.0, float(progress))) if isinstance(progress, (int, float)) else 0.0
        layers.append({'t': 'bar', 'x': r.x, 'y': r.y + 25, 'w': r.w, 'h': 1,
                       'v': value, 'c': s.icon_color(AMBER), 'bg': '#2A2A2E'})
    return layers


def _follow_card(s: Slot, plane: dict, strings: dict) -> list[dict]:
    r = s.rect
    origin = str(plane.get("origin") or "").upper()
    destination = str(plane.get("destination") or "").upper()
    if origin and destination:
        strings = {**strings, "route": [f"{origin}>{destination}"]}
    if LOGOS.get(airline_for(plane), {}).get('placement') == 'wide':
        return _wide_flight_card(s, plane, strings, 'follow')
    headline, secondary, footer = _flight_card_fields(s, strings)
    progress = plane.get("progress")
    value = max(0.0, min(1.0, float(progress))) if isinstance(progress, (int, float)) else 0.0
    accent = s.accent(MUTED)
    marker = max(r.x + 1, min(r.x + r.w - 2, r.x + jround(value * r.w)))
    layers = [flight_logo(s, plane),
              T(r.sub(24, 0, 40, 10), headline, s.color),
              T(r.sub(24, 12, 40, 9), secondary, accent),
              {"t": "bar", "x": r.x, "y": r.y + 24, "w": r.w, "h": 2, "v": value,
               "c": s.icon_color(AMBER), "bg": "#2A2A2E"}]
    if isinstance(progress, (int, float)):
        layers.append({"t": "px", "x": marker - 1, "y": r.y + 23, "rows": [".#.", "###", ".#."],
                       "pal": {"#": solid(s.color)}})
    layers.append(T(r.sub(0, 27, r.w, 5), footer, accent))
    return layers


def b_plane_count(s: Slot) -> list[dict]:
    r = s.rect
    nearby = (s.source("aircraft") or {}).get("nearby")
    if not isinstance(nearby, list):
        return s.placeholder(["--"])
    count = str(len(nearby))
    if r.w >= 16 and r.h >= 7:
        return [icon("plane", r.x, r.y, s.color, 8, r.h), T(r.sub(8, 0, r.w - 8, r.h), [count], s.color)]
    return [T(r, [count], s.color)]


def _bearing(plane: dict) -> float:
    value = plane.get("bearing_deg")
    if isinstance(value, (int, float)):
        return float(value)
    return zlib.crc32(_callsign(plane.get("callsign")).encode()) % 360


def b_radar(s: Slot) -> list[dict]:
    r = s.rect
    nearby = (s.source("aircraft") or {}).get("nearby")
    radius = (min(r.w, r.h) - 1) // 2
    if radius < 4:
        return [T(r, [str(len(nearby))], s.color)] if isinstance(nearby, list) else s.placeholder(["--"])
    wide = r.w >= 2 * radius + 1 + 12
    cx = r.x + radius if wide else r.x + (r.w - 1) // 2
    cy = r.y + (r.h - 1) // 2
    color = solid(s.color)
    ring = dim(color, 0.25) if isinstance(nearby, list) else dim(color, 0.15)
    sweep = math.radians(45 + s.ctx.elapsed * 90)
    layers = [{"t": "circle", "cx": cx, "cy": cy, "r": radius, "c": ring},
              {"t": "circle", "cx": cx, "cy": cy, "r": radius // 2, "c": ring, "dotted": True},
              {"t": "line", "x1": cx, "y1": cy, "x2": cx + math.sin(sweep) * radius,
               "y2": cy - math.cos(sweep) * radius, "c": dim(color, 0.4)}]
    points = [[cx, cy, color]]
    planes = nearby if isinstance(nearby, list) else []
    dists = [p.get("distance_nm") for p in planes if isinstance(p, dict)
             and isinstance(p.get("distance_nm"), (int, float))]
    reach = max([5.0] + dists) * 1.05
    for index, plane in enumerate(p for p in planes if isinstance(p, dict)):
        dist = plane.get("distance_nm")
        if not isinstance(dist, (int, float)):
            continue
        angle, length = math.radians(_bearing(plane)), dist / reach * (radius - 1)
        tone = hex_color(mix(color, WHITE, 0.45)) if index == 0 else color
        points.append([jround(cx + math.sin(angle) * length), jround(cy - math.cos(angle) * length), tone])
    layers.append({"t": "pts", "p": points})
    count = str(len(planes)) if isinstance(nearby, list) else "--"
    side = r.sub(2 * radius + 2, 0, r.w - 2 * radius - 2, r.h)
    if wide and r.h >= 15:
        layers += [T(side._replace(h=r.h - 11), [count], s.color),
                   T(side._replace(y=r.y + r.h - 9, h=9), ["NEAR"], s.accent(dim(color, 0.7)))]
    elif wide:
        layers.append(T(side, [count], s.color))
    return layers


def b_iss(s: Slot) -> list[dict]:
    r, iss = s.rect, s.source("iss")
    km = (iss or {}).get("distance_km")
    if not isinstance(km, (int, float)):
        return s.placeholder(["--"]) if not r.full else [
            icon("iss", r.x + 1, r.y + 1, dim(s.icon_color("#C9D2FF"))),
            T(r.sub(10, 0, r.w - 10, 9), ["ISS"], dim(s.icon_color("#C9D2FF")), a="l"),
            T(r.sub(0, 11, r.w, 21), ["--"], dim(s.color))]
    direction = str(iss.get("direction") or "--").upper()
    if iss.get("overhead"):
        value = ["OVERHEAD", "ABOVE", "UP"]
    else:
        number, unit = distance_text(km / 1.852, s.ctx.units)
        number = str(jround(float(number)))
        value = [f"{number}{unit}", number]
    if r.full:
        brand = s.icon_color("#C9D2FF")
        return [icon("iss", r.x + 1, r.y + 1, brand),
                T(r.sub(10, 0, 25, 9), ["ISS"], brand, a="l"),
                T(r.sub(37, 0, r.w - 37, 9), [direction], s.accent(MUTED), a="r"),
                T(r.sub(0, 11, r.w, 21), value, s.color)]
    field_ = s.opt("field")
    if field_ == "direction":
        return [T(r, [direction], s.color)]
    if field_ == "label":
        return [T(r, ["ISS"], s.color)]
    return [T(r, value, s.color)]


def _sun_event(s: Slot, event: str) -> tuple[str, datetime] | None:
    sun = s.source("sun") or {}
    if event == "next":
        event = sun.get("next_event") if sun.get("next_event") in ("sunrise", "sunset") else "sunset"
        moment = s.local(sun.get("next_at")) or s.local(sun.get(event))
    else:
        moment = s.local(sun.get(event))
    return ("RISE" if event == "sunrise" else "SET", moment) if moment else None


def b_sun_time(s: Slot) -> list[dict]:
    found = _sun_event(s, s.opt("event"))
    if not found:
        return s.placeholder(["--:--", "--"])
    label, moment = found
    text = clock_text(moment, s.opt("h24"))
    return [T(s.rect, [f"{label} {text}", text], s.color)]


def b_sun_arc(s: Slot) -> list[dict]:
    r = s.rect
    if r.w < 24 or r.h < 12:
        return b_sun_time(s)
    found = _sun_event(s, "next")
    footer = 9 if r.h >= 24 else 5
    cx, horizon = r.x + (r.w - 1) // 2, r.y + r.h - footer - 2
    radius = min(horizon - r.y - 1, (r.w - 1) // 2)
    line = dim(s.color, 0.35 if found else 0.2)
    layers = [{"t": "arc", "cx": cx, "cy": horizon, "r": radius, "c": line, "dotted": True},
              {"t": "rect", "x": r.x, "y": horizon, "w": r.w, "h": 1, "c": line}]
    progress = (s.source("sun") or {}).get("daylight_progress")
    if isinstance(progress, (int, float)) and 0 < progress < 1:
        angle = math.pi * (1 - progress)
        sx, sy = cx + radius * math.cos(angle), horizon - radius * math.sin(angle)
        layers.append({"t": "rect", "x": jround(sx) - 1, "y": jround(sy) - 1, "w": 2, "h": 2,
                       "c": solid(s.color)})
    label = r.sub(0, r.h - footer, r.w, footer)
    if not found:
        return layers + [T(label, ["--:--"], dim(s.color))]
    name, moment = found
    text = clock_text(moment, s.opt("h24"))
    return layers + [T(label, [f"{name} {text}", text], s.color)]


# --- focus ----------------------------------------------------------------

def b_countdown(s: Slot) -> list[dict]:
    r = s.rect
    try:
        target = date.fromisoformat(str(s.opt("date"))[:10])
    except ValueError:
        return s.placeholder(["SET UP", "SET"])
    days = (target - s.ctx.now.date()).days
    label = str(s.opt("label") or "").strip().upper()
    if days > 0:
        value = [f"{days} DAY" if days == 1 else f"{days} DAYS", f"{days}D"]
    elif days == 0:
        value = ["TODAY", "NOW"]
    else:
        value = ["DONE", "--"]
    if r.full:
        top = [f"{label} IN", label] if label and days > 0 else [label or "COUNTDOWN", "DAYS"]
        return [T(r.sub(0, 0, r.w, 9), top, s.accent(MUTED)), T(r.sub(0, 11, r.w, 21), value, s.color)]
    if label and days > 0:
        return [T(r, [f"{label} {value[-1]}", *value], s.color)]
    return [T(r, value, s.color)]


def timer_state(s: Slot, timer_id: str | None = None) -> tuple[int, float, int, str]:
    """Return (remaining seconds, progress 0-1, cycles, phase) for a timer."""
    timer = s.ctx.timers.get(timer_id or s.screen_id) or {}
    work = timer.get("work_min") or s.opt("work_min") or 25
    rest = timer.get("break_min") or s.opt("break_min") or 5
    phase = timer.get("phase") if timer.get("phase") in ("work", "break") else "work"
    total = (work if phase == "work" else rest) * 60
    state = timer.get("state")
    if state == "running" and isinstance(timer.get("ends_at"), (int, float)):
        remaining = timer["ends_at"] - s.ctx.now.timestamp()
    elif state == "paused" and isinstance(timer.get("remaining_s"), (int, float)):
        remaining = timer["remaining_s"]
    else:
        remaining = total
    remaining = max(0, min(int(math.ceil(remaining)), 99 * 60 + 59))
    cycles = timer.get("cycles") if isinstance(timer.get("cycles"), int) else 0
    return remaining, 1 - remaining / total if total else 0.0, cycles, phase


def b_timer(s: Slot) -> list[dict]:
    r = s.rect
    remaining, progress, cycles, phase = timer_state(s)
    color = s.color if phase == "work" else s.accent("#5AD1A0")
    value = f"{remaining // 60}:{remaining % 60:02d}"
    if not r.full:
        return [T(r, [value], color)]
    return [T(r.sub(0, 0, r.w, 21), [value], color),
            {"t": "bar", "x": r.x + 1, "y": r.y + 23, "w": r.w - 2, "h": 3, "v": progress,
             "c": solid(color), "bg": dim(color, 0.23)},
            {"t": "dots", "x": r.x + (r.w - 14) // 2, "y": r.y + 29, "n": 4, "size": 2, "gap": 2,
             "on": [1 if i < cycles % 4 else 0 for i in range(4)], "c": solid(color),
             "off": dim(color, 0.23)}]


def b_habit(s: Slot) -> list[dict]:
    r = s.rect
    habit_id = str(s.opt("habit_id") or s.screen_id)
    done = {str(d) for d in s.ctx.habits.get(habit_id) or ()}
    today = s.ctx.now.date()
    monday = today - timedelta(days=today.weekday())
    week = [1 if (monday + timedelta(days=i)).isoformat() in done else 0 for i in range(7)]
    day = today if today.isoformat() in done else today - timedelta(days=1)
    streak = 0
    while day.isoformat() in done and streak < 999:
        streak, day = streak + 1, day - timedelta(days=1)
    if r.w < 27 or r.h < 10:
        return [T(r, [f"{streak} DAYS", f"{streak}D", str(streak)], s.color)]
    if r.full:
        label = str(s.opt("label") or "HABIT").upper()
        layers = [T(r.sub(0, 0, 46, 9), [label], s.accent(MUTED), a="l"),
                  T(r.sub(48, 0, 16, 9), [str(streak)], s.color, a="r")]
        for i, letter in enumerate("MTWTFSS"):
            layers += [{"t": "rect", "x": r.x + 4 + i * 8, "y": r.y + 13,
                        "w": 6, "h": 6, "c": solid(s.color) if week[i] else dim(s.color, .2)},
                       T(r.sub(4 + i * 8, 23, 6, 9), letter,
                         MUTED if i == today.weekday() else FAINT, f="5x7")]
        return layers
    x = r.x + (r.w - 27) // 2
    dots = {"t": "dots", "n": 7, "size": 3, "gap": 1, "on": week, "c": solid(s.color),
            "off": dim(s.color, 0.2), "x": x}
    letters = {"t": "text", "f": "3x5", "s": "MTWTFSS", "x": x, "w": 27, "a": "l", "c": FAINT}
    today_letter = {"t": "text", "f": "3x5", "s": "MTWTFSS"[today.weekday()], "x": x + 4 * today.weekday(),
                    "w": 3, "a": "l", "c": MUTED}
    if r.h >= 16:
        label = str(s.opt("label") or "").upper()
        return [T(r.sub(0, 0, r.w, 5), [label] if label else [""], s.accent(MUTED), a="l"),
                T(r.sub(0, 0, r.w, 5), [str(streak)], s.color, a="r"),
                {**dots, "y": r.y + 6}, {**letters, "y": r.y + 11}, {**today_letter, "y": r.y + 11}]
    return [{**dots, "y": r.y}, {**letters, "y": r.y + 5}, {**today_letter, "y": r.y + 5}]


def b_progress(s: Slot) -> list[dict]:
    r, now = s.rect, s.ctx.now
    source = s.opt("source")
    value, label = None, ""
    if source == "day":
        start = now.replace(hour=0, minute=0, second=0, microsecond=0)
        value, label = (now - start).total_seconds() / 86400, "DAY"
    elif source == "year":
        start = now.replace(month=1, day=1, hour=0, minute=0, second=0, microsecond=0)
        days = 366 if (now.year % 4 == 0 and (now.year % 100 or now.year % 400 == 0)) else 365
        value, label = (now - start).total_seconds() / (days * 86400), "YEAR"
    elif source == "timer":
        value, label = timer_state(s)[1], "TIMER"
    else:
        tracked = (s.source("aircraft") or {}).get("tracked") or {}
        wanted = _callsign(s.opt("callsign"))
        if isinstance(tracked, dict) and (not wanted or _callsign(tracked.get("callsign")) == wanted):
            progress = tracked.get("progress")
            value = float(progress) if isinstance(progress, (int, float)) else None
        label = "FLIGHT"
    bg = dim(s.color, 0.23)
    layers = []
    if r.h >= 12:
        text = [f"{label} {jround(value * 100)}%", f"{jround(value * 100)}%"] if value is not None else ["--"]
        layers.append(T(r.sub(0, 0, r.w, r.h - 7), text, s.color if value is not None else dim(s.color)))
        bar = r.sub(1, r.h - 6, r.w - 2, 3)
    elif r.h >= 6:
        bar = r.sub(1, 1, r.w - 2, 3)
    else:
        height = min(3, r.h)
        bar = r.sub(0, (r.h - height) // 2, r.w, height)
    layers.append({"t": "bar", "x": bar.x, "y": bar.y, "w": bar.w, "h": bar.h,
                   "v": value or 0.0, "c": solid(s.color), "bg": bg})
    if r.h >= 6 and source in ("day", "year") and bar.y + 4 < r.y + r.h:
        layers.append({"t": "pts", "p": [[bar.x + jround(i * (bar.w - 1) / 4), bar.y + 4, FAINT]
                                         for i in range(5)]})
    return layers


def b_calendar(s: Slot) -> list[dict]:
    r, calendar = s.rect, s.source("calendar")
    if calendar is None:
        return s.placeholder(["--"])
    event = calendar.get("next")
    start = s.local(event.get("start")) if isinstance(event, dict) else None
    if not start:
        return s.placeholder(["NO EVENTS", "FREE"])
    clock = clock_text(start, s.opt("h24"))
    when = clock if start.date() == s.ctx.now.date() else f"{WEEKDAYS[start.weekday()][:3]} {clock}"
    times = [f"NEXT {when}", when, clock]
    title = str(event.get("title") or "EVENT").upper()
    if r.full:
        return [T(r.sub(0, 0, r.w, 9), times, s.accent(MUTED)), long_text(r.sub(0, 11, r.w, 21), title, s.color)]
    if s.opt("field") == "time":
        return [T(r, times, s.color)]
    return [long_text(r, title, s.color)]


# --- data -----------------------------------------------------------------

ALERTS = {"hot": ("thermo", "PI HOT"), "power": ("bolt", "POWER"),
          "offline": ("nowifi", "NO NET"), "disk": ("sdcard", "DISK")}


def alert_value(kind: str, health: dict, units: dict) -> str:
    if kind == "hot":
        temp = temp_value(health.get("cpu_temp_c"), units)
        return f"{temp}°" if temp is not None else "--"
    if kind == "power":
        if health.get("under_voltage"):
            return "LOW"
        if health.get("throttled"):
            return "SLOW"
        return "OK" if health.get("under_voltage") is not None else "--"
    if kind == "offline":
        seconds = health.get("offline_s")
        if not isinstance(seconds, (int, float)):
            return "--"
        return minutes_text(seconds / 60) if seconds >= 60 else "OK"
    pct = health.get("disk_free_pct")
    return f"{jround(pct)}%" if isinstance(pct, (int, float)) else "--"


def b_alert(s: Slot) -> list[dict]:
    r, kind = s.rect, s.opt("kind")
    icon_name, label = ALERTS.get(kind, ALERTS["hot"])
    value = alert_value(kind, s.source("health") or {}, s.ctx.units)
    color = s.color if value != "--" else dim(s.color)
    if r.full:
        return [icon(icon_name, r.x, r.y, s.icon_color(solid(s.color))),
                T(r.sub(9, 0, r.w - 9, 9), [label, label[:4]], s.accent(MUTED), a="l"),
                T(r.sub(0, 11, r.w, 21), [value], color)]
    return [T(r, [f"{label} {value}", value], color)]


def b_feed(s: Slot) -> list[dict]:
    r = s.rect
    feed_id = str(s.opt("feed_id") or "")
    label = str(s.opt("label") or "").upper()
    if not feed_id:
        return s.placeholder(["SET UP", "SET"])
    feed = (s.source("feeds") or {}).get(feed_id)
    value = feed.get("value") if isinstance(feed, dict) else None
    series = [v for v in (feed or {}).get("series") or () if isinstance(v, (int, float))] if feed else []
    value_color = s.color if value is not None else dim(s.color)
    text = str(value).upper() if value is not None else ("ERROR" if (feed or {}).get("error") else "--")
    if not r.full:
        if s.opt("field") == "label":
            return [T(r, [label or "--"], s.color)]
        return [long_text(r, text, value_color)]
    accent = s.accent(MUTED)
    name = s.opt("icon")
    if name in ICONS:
        return [icon(name, r.x, r.y, s.icon_color(solid(s.color))),
                T(r.sub(9, 0, r.w - 9, 9), [label], accent, a="l"),
                long_text(r.sub(0, 11, r.w, 21), text, value_color)]
    if len(series) >= 2:
        return [T(r.sub(0, 0, 23, 9), [label], accent, a="l"),
                T(r.sub(25, 0, r.w - 25, 9), [text], value_color, a="r" if label else "c"),
                {"t": "spark", "line": True, "x": r.x, "y": r.y + 11, "w": r.w, "h": r.h - 11,
                 "d": series[-r.w:], "c": solid(s.color), "fill": dim(s.color, 0.2)}]
    return [T(r.sub(0, 0, r.w, 9), [label], accent), long_text(r.sub(0, 11, r.w, 21), text, value_color)]


def _nhl_mark(s: Slot, team: str, x: int, y: int) -> list[dict]:
    logo = NHL_LOGOS.get(team)
    if not logo:
        return [T(Rect(x, y, 14, 14), [team or "---"], s.color, f="3x5")]
    rows, palette = logo["rows"], logo["palette"]
    x += (14 - len(rows[0])) // 2
    y += (14 - len(rows)) // 2
    points = [[x + px, y + py, solid(s.color) if s.forced else palette[int(char, 36)]]
              for py, row in enumerate(rows) for px, char in enumerate(row) if char != "."]
    return [{"t": "pts", "p": points}]


def _nhl_when(s: Slot, game: dict) -> str:
    start = s.local(game.get("start"))
    if not start:
        return "SCHEDULE"
    hour = f"{start.hour:02d}" if s.opt("h24") else str(start.hour % 12 or 12)
    suffix = "" if s.opt("h24") else ("P" if start.hour >= 12 else "A")
    return f"{start:%a} {hour}:{start.minute:02d}{suffix}".upper()


def _nhl_scoreboard(s: Slot, game: dict) -> list[dict]:
    r, team = s.rect, s.opt("team")
    home = game.get("home") == team
    opponent = game.get("away") if home else game.get("home")
    own, other = ("home", "away") if home else ("away", "home")
    value = lambda n: str(n) if isinstance(n, int) and not isinstance(n, bool) and n >= 0 else "-"
    score = f"{value(game.get(own + '_score'))}-{value(game.get(other + '_score'))}"
    status = nhl.game_status(game, s.ctx.now)
    if game.get("state") == "upcoming":
        score, status = "VS", _nhl_when(s, game)
    layers = _nhl_mark(s, team, r.x, r.y + 1) + _nhl_mark(s, opponent, r.x + 50, r.y + 1)
    layers += [T(r.sub(16, 0, 32, 16), [score], s.color, face="standard", size="large"),
               T(r.sub(0, 17, 14, 5), [team], s.color if s.forced else NHL_LOGOS.get(team, {}).get("color", WHITE), f="3x5"),
               T(r.sub(50, 17, 14, 5), [opponent or "---"],
                 s.color if s.forced else NHL_LOGOS.get(opponent, {}).get("color", WHITE), f="3x5")]
    if s.opt("show_shots") and game.get("state") in ("live", "final"):
        shots = f"SH{value(game.get(own + '_shots'))}-{value(game.get(other + '_shots'))}"
        if measure(shots, "3x5")[0] > 32:
            shots = "S" + shots[2:]
        layers.append(T(r.sub(16, 17, 32, 5), [shots], dim(s.color, .75), f="3x5"))
    status_color = s.accent("#FFB23F") if game.get("intermission") or game.get("state") == "upcoming" else s.color
    layers.append(T(r.sub(0, 25, 64, 7), [status], status_color, f="5x7"))
    return layers


def b_nhl(s: Slot) -> list[dict]:
    """Keep both scores and game status visible together."""
    teams = nhl.followed_teams(s.options)
    hockey = s.source("nhl") or {}
    games = nhl.games_for_teams(hockey, teams, live_only=s.ctx.nhl_postgame,
                                include_postgame=s.ctx.nhl_postgame, now=s.ctx.now)
    elapsed = s.ctx.elapsed if s.ctx.nhl_elapsed is None else s.ctx.nhl_elapsed
    team, game = games[int(max(0, elapsed) // nhl.ROTATE_S) % len(games)] if games else (teams[0], hockey.get(teams[0]) or {})
    s = replace(s, options={**s.options, "team": team})
    r = s.rect
    if not r.full:
        return s.placeholder([team])
    if game.get("state") in ("live", "final", "upcoming"):
        return _nhl_scoreboard(s, game)
    top, bottom = r.sub(0, 0, r.w, 10), r.sub(0, 11, r.w, 10)
    accent = s.accent("#FF9A3D")
    state = game.get("state")
    label = "OFFLINE" if game.get("error") else "NO GAME" if state == "none" else "LOADING"
    return [T(top, [f"{team} NHL"], s.color), T(bottom, [label], accent)]


STOCK_UP, STOCK_DOWN = "#5AE08A", "#FF5A5A"


def _stock_color(s: Slot, quote: dict):
    move = stocks.direction(quote)
    if s.forced:
        return s.color if move >= 0 else dim(s.color, .7)
    if move > 0:
        return solid(s.opt("up_color") or STOCK_UP)
    if move < 0:
        return solid(s.opt("down_color") or STOCK_DOWN)
    return MUTED


def _stock_value(s: Slot, quote: dict, card: bool) -> list[str]:
    mode = s.opt("change")
    if mode == "price" and not card:
        return [stocks.price_text(quote.get("price"))]
    return stocks.change_texts(quote, "percent" if mode == "price" else mode)


def _stock_missing(quote: dict) -> str:
    error = str(quote.get("error") or "")
    if "unknown symbol" in error:
        return "NOT FOUND"
    return "OFFLINE" if error else "LOADING"


def _stock_row(s: Slot, r: Rect, symbol: str, quote: dict, card: bool) -> list[dict]:
    """Ticker on the left, change (or price) on the right, sharing one text row."""
    name = stocks.display_name(symbol)
    if quote.get("price") is None:
        value, color = [_stock_missing(quote)], dim(s.color)
    else:
        value, color = _stock_value(s, quote, card), _stock_color(s, quote)
    font = "5x7" if r.h >= 7 else "3x5"
    room = r.w - min(measure(name, font)[0], 24) - 3
    text = next((v for v in value if measure(v, font)[0] <= room), value[-1])
    width = min(r.w, measure(text, font)[0] if measure(text, font)[0] <= room else room)
    if measure(text, font)[0] > room:
        font = "3x5"
        width = min(room, measure(text, font)[0])
    return [T(r.sub(0, 0, r.w - width - 2, r.h), [name, name[:6], name[:4]], s.accent(AMBER), a="l"),
            T(r.sub(r.w - width, 0, width, r.h), [text], color, f=font, a="r")]


def _stock_chart(r: Rect, quote: dict, color) -> list[dict]:
    """Today's closes against a dotted previous-close line; the line ends at 'now'."""
    values = [float(v) for v in quote.get("series") or () if isinstance(v, (int, float))
              and not isinstance(v, bool) and math.isfinite(v)]
    previous = quote.get("previous_close")
    if len(values) < 2:
        return []
    marks = values + ([float(previous)] if isinstance(previous, (int, float)) and math.isfinite(previous) else [])
    low, span = min(marks), (max(marks) - min(marks)) or 1.0
    y_of = lambda v: r.y + r.h - 1 - jround((v - low) / span * (r.h - 1))
    progress = quote.get("progress")
    used = r.w if not isinstance(progress, (int, float)) else max(2, min(r.w, jround(progress * r.w)))
    n = len(values)
    columns = []
    for i in range(used):
        at = i * (n - 1) / max(1, used - 1)
        k = min(n - 2, int(at))
        columns.append(y_of(values[k] + (values[k + 1] - values[k]) * (at - k)))
    layers = []
    if len(marks) > n:
        base = y_of(marks[-1])
        fill = dim(color, .22)
        layers.append({"t": "pts", "p": [[r.x + i, y, fill] for i, top in enumerate(columns)
                                          for y in range(min(top, base) + 1, max(top, base))]})
        layers.append({"t": "pts", "p": [[r.x + i, base, FAINT] for i in range(0, r.w, 2)]})
    layers += [{"t": "line", "x1": r.x + i - 1, "y1": columns[i - 1], "x2": r.x + i, "y2": columns[i],
                "c": solid(color)} for i in range(1, used)]
    return layers


def _stock_card(s: Slot, symbol: str, quote: dict) -> list[dict]:
    r = s.rect
    layers = _stock_row(s, r.sub(0, 0, r.w, 7), symbol, quote, True)
    if quote.get("price") is None:
        return layers
    status = stocks.quote_status(quote, s.ctx.now)
    chart = s.opt("show_chart") and len(quote.get("series") or ()) >= 2 and r.h >= 24
    price_h = 10 if chart else r.h - 9
    status_w = measure(status, "3x5")[0] if status else 0
    price = r.sub(0, 9, r.w - (status_w + 2 if status else 0), price_h)
    layers.append(T(price, [stocks.price_text(quote.get("price"))], s.color, a="l"))
    if status:
        layers.append(T(r.sub(r.w - status_w, 9 + price_h - 5, status_w, 5), [status],
                        s.accent(AMBER) if status == "STALE" else MUTED, f="3x5", a="r"))
    if chart:
        layers += _stock_chart(r.sub(0, 21, r.w, r.h - 21), quote, _stock_color(s, quote))
    return layers


def b_stock(s: Slot) -> list[dict]:
    """A rotating price card with today's chart, or a paged watchlist."""
    symbols = stocks.followed_symbols(s.options)
    data = s.source("stocks") or {}
    quote_of = lambda sym: data.get(sym) if isinstance(data.get(sym), dict) else {}
    tick = int(max(0.0, s.ctx.elapsed) // stocks.ROTATE_S)
    r = s.rect
    if s.opt("view") == "list" and r.h >= 20:
        rows = max(1, min(stocks.LIST_ROWS, (r.h + 4) // 11))
        pages = -(-len(symbols) // rows)
        shown = symbols[(tick % pages) * rows:][:rows]
        layers = []
        for i, symbol in enumerate(shown):
            layers += _stock_row(s, r.sub(0, 1 + i * 11, r.w, 7), symbol, quote_of(symbol), False)
        if pages > 1:
            layers.append({"t": "dots", "x": r.x + r.w - pages * 2 + 1, "y": r.y + r.h - 1, "n": pages,
                           "size": 1, "gap": 1, "on": [int(i == tick % pages) for i in range(pages)],
                           "c": MUTED, "off": FAINT})
        return layers
    symbol = symbols[tick % len(symbols)]
    quote = quote_of(symbol)
    if r.h >= 24:
        return _stock_card(s, symbol, quote)
    return _stock_row(s, r.sub(0, (r.h - 7) // 2, r.w, 7), symbol, quote, False)


def b_spark(s: Slot) -> list[dict]:
    if s.opt("source") == "feed":
        feed = (s.source("feeds") or {}).get(str(s.opt("feed_id") or "")) or {}
        values = [v for v in feed.get("series") or () if isinstance(v, (int, float))]
    else:
        weather = s.source("weather") or {}
        values = [temp_value(v, s.ctx.units) for v in weather.get("hourly_c") or ()]
        values = [v for v in values if v is not None]
    if not values:
        return s.placeholder(["--"])
    return [spark(s.rect, values[-s.rect.w:], s.color, s.accent(None))]


def b_health(s: Slot) -> list[dict]:
    r, health = s.rect, s.source("health")
    if not health:
        return s.placeholder(["--"])
    cpu = temp_value(health.get("cpu_temp_c"), s.ctx.units)
    hot = isinstance(health.get("cpu_temp_c"), (int, float)) and health["cpu_temp_c"] >= 70
    net = health.get("net_ok")
    age = age_text(health.get("feed_age_s"))
    lines = {"cpu": ([f"CPU {cpu}°", f"{cpu}°"] if cpu is not None else ["CPU --", "--"],
                     s.accent(AMBER) if hot else s.color),
             "net": (["NET OK", "OK"] if net else ["NET DOWN", "DOWN"] if net is False else ["NET --", "--"],
                     s.color if net else s.accent(AMBER)),
             "feed": ([f"FEED {age}", age], s.accent(AMBER))}
    if r.full:
        return [T(r.sub(0, y, r.w, 9), *lines[key], a="l")
                for y, key in ((0, "cpu"), (11, "net"), (23, "feed"))]
    strings, color = lines[s.opt("field")]
    return [T(r, strings, color)]


# --- play -----------------------------------------------------------------

def _wrap(text: str, font: str, width: int) -> list[str] | None:
    lines: list[str] = []
    for word in text.split():
        if measure(word, font)[0] > width:
            return None
        if lines and measure(f"{lines[-1]} {word}", font)[0] <= width:
            lines[-1] = f"{lines[-1]} {word}"
        else:
            lines.append(word)
    return lines


def b_text(s: Slot) -> list[dict]:
    r = s.rect
    text = " ".join(str(s.opt("text") or "").upper().split())
    if not text:
        return []
    if "font_family" in s.options or "font_size" in s.options:
        return [T(r, [text], s.color, scroll=True)]
    font = s.opt("font")
    if font != "auto" and (font in ("block", "max") or measure(text, font)[1] <= r.h):
        return [T(r, [text], s.color, f=font, scroll=True)]
    if not fit_text([text], r.w, r.h)[2]:
        return [T(r, [text], s.color)]
    for font, height, gap in (("large", 14, 2), ("big", 10, 2), ("5x7", 7, 2), ("3x5", 5, 1)):
        lines = _wrap(text, font, r.w)
        if not lines or len(lines) < 2:
            continue
        total = len(lines) * height + (len(lines) - 1) * gap
        if total <= r.h:
            top = r.y + (r.h - total) // 2
            return [{"t": "text", "f": font, "s": line, "x": r.x, "y": top + i * (height + gap),
                     "w": r.w, **paint(s.color)} for i, line in enumerate(lines)]
    return [long_text(r, text, s.color)]


def b_icon(s: Slot) -> list[dict]:
    r, name = s.rect, s.opt("name")
    if r.icon_fits or (r.w >= 7 and r.h >= len(ICONS.get(name, ())) > 0):
        return [icon(name, r.x, r.y, s.color, r.w, r.h)]
    return [T(r, [ICON_TEXT.get(name, name.upper()), "*"], s.color)]


def b_art(s: Slot) -> list[dict]:
    r = s.rect
    art_id = str(s.opt("art_id") or "")
    art = s.ctx.art.get(art_id) or catalog.BUILTIN_ART.get(art_id)
    if not isinstance(art, dict) or not art.get("frames"):
        return s.placeholder(["NO ART", "ART", "?"])
    w, h = int(art.get("w") or 0), int(art.get("h") or 0)
    palette = art.get("palette") or []
    frames = art["frames"]
    fps = max(1, min(12, int(art.get("fps") or 1)))
    cells = str(frames[int(s.ctx.elapsed * fps) % len(frames)])
    scale = max(1, min(r.w // max(1, w), r.h // max(1, h)))
    ox, oy = r.x + (r.w - w * scale) // 2, r.y + (r.h - h * scale) // 2
    points = []
    for index, char in enumerate(cells[:w * h]):
        if char == ".":
            continue
        slot = int(char, 16) if char in "0123456789abcdefABCDEF" else -1
        if 0 <= slot < len(palette):
            for dy in range(scale):
                for dx in range(scale):
                    x, y = ox + (index % w) * scale + dx, oy + (index // w) * scale + dy
                    if r.x <= x < r.x + r.w and r.y <= y < r.y + r.h:
                        points.append([x, y, palette[slot]])
    return [{"t": "pts", "p": points}]


_LIFE_CACHE: dict[tuple[int, int, int], tuple[int, frozenset]] = {}


def _life_seed(w: int, h: int, cycle: int, salt: int) -> frozenset:
    return frozenset((x, y) for y in range(h) for x in range(w)
                     if rnd(x * 31 + y * 17 + cycle * 1013 + salt * 7919) > 0.74)


def _life_step(cells: frozenset, w: int, h: int) -> frozenset:
    counts: dict[tuple[int, int], int] = {}
    for x, y in cells:
        for dx in (-1, 0, 1):
            for dy in (-1, 0, 1):
                if dx or dy:
                    key = ((x + dx) % w, (y + dy) % h)
                    counts[key] = counts.get(key, 0) + 1
    return frozenset(p for p, n in counts.items() if n == 3 or (n == 2 and p in cells))


def life_cells(w: int, h: int, elapsed: float) -> frozenset:
    """Conway's life on a torus, deterministic for a given elapsed time."""
    cycle, generation = divmod(int(max(0.0, elapsed) * LIFE_RATE), LIFE_CYCLE)
    key = (w, h, cycle)
    cached = _LIFE_CACHE.get(key)
    step, cells = cached if cached and cached[0] <= generation else (0, _life_seed(w, h, cycle, 0))
    while step < generation:
        following = _life_step(cells, w, h)
        step += 1
        cells = _life_seed(w, h, cycle, step) if len(following) < 3 or following == cells else following
    if len(_LIFE_CACHE) > 8:
        _LIFE_CACHE.clear()
    _LIFE_CACHE[key] = (generation, cells)
    return cells


def b_life(s: Slot) -> list[dict]:
    r = s.rect
    color = solid(s.color)
    low = hex_color(mix("#000000", color, 0.3))
    return [{"t": "pts", "p": [[r.x + x, r.y + y, hex_color(mix(low, color, rnd(x + y * 91)))]
                               for x, y in sorted(life_cells(r.w, r.h, s.ctx.elapsed))]}]


def b_fire(s: Slot) -> list[dict]:
    r = s.rect
    color = solid(s.color)
    ramp = FIRE_RAMP if color.upper() in ("#FF7A1F", WHITE) else (
        dim(color, 0.75), color, hex_color(mix(color, WHITE, 0.4)), hex_color(mix(color, WHITE, 0.75)))
    t = max(0.0, s.ctx.elapsed) * 8
    t0, frac = int(t), t - int(t)
    points = []
    for i in range(r.w):
        def base(k: int) -> float:
            return 4 + math.floor(rnd(i * 3.7 + k * 13.1) * 7) + (3 if i % 6 == 2 else 0)
        height = jround((base(t0) * (1 - frac) + base(t0 + 1) * frac) * r.h / 16)
        for k in range(height):
            level = k / height
            tone = ramp[0] if level < 0.3 else ramp[1] if level < 0.6 else ramp[2] if level < 0.85 else ramp[3]
            points.append([r.x + i, r.y + r.h - 1 - k, tone])
        spark_y = r.h - 1 - height - 2
        if rnd(i * 9.1 + t0 * 5.3) > 0.8 and spark_y >= 0:
            points.append([r.x + i, r.y + spark_y, ramp[1]])
    return [{"t": "pts", "p": points}]


def b_none(s: Slot) -> list[dict]:
    return []


def b_clock_design(s: Slot) -> list[dict]:
    if not s.rect.full:
        return s.placeholder(["FULL PANEL", "CLOCK"])
    family, size = font_settings(s.options)
    raw = s.options.get("design")
    design = raw if isinstance(raw, str) and raw in catalog.LEGACY_TRACKER_UNITS else s.opt("design")
    pixels = draw_face(design, s.ctx.now, h24=s.opt("h24"),
                       show_date=s.opt("show_date"), show_seconds=s.opt("show_seconds"),
                       animate=s.opt("animate") and s.ctx.animate_clock, primary=s.color,
                       accent=s.accent(None), tinted=bool(s.palette), seconds_display=s.opt("seconds_display"),
                       font_family=family, font_size=size, track_unit=s.options.get("track_unit"))
    return [{"t": "pts", "p": [[i % WIDTH, i // WIDTH, pixel]
                                for i, pixel in enumerate(pixels) if any(pixel)]}]


@lru_cache(maxsize=16)
def _music_art_pixels(rgb: str, look: str, brightness: int) -> tuple:
    """Treat the downsampled art without changing the cached source or text.

    Map each pixel's peak, scaling its channels together to retain their ratios.
    The small bounded cache keeps this off the per-frame animation hot path.
    """
    raw = bytes.fromhex(rgb)
    pixels = tuple(tuple(raw[i:i + 3]) for i in range(0, len(raw), 3))
    if look == "original" and brightness == 100:
        return pixels
    cutoff, exponent = {"clean": (8, 1.0), "deep": (16, 1.2)}.get(look, (0, 1.0))
    # Only 256 possible peaks; no per-pixel powers are needed.
    gains = [0.0 if peak <= cutoff else
             (255 * ((peak - cutoff) / (255 - cutoff)) ** exponent) / peak * brightness / 100
             for peak in range(256)]
    return tuple(tuple(max(0, min(255, round(channel * gains[max(pixel)])))
                       for channel in pixel) for pixel in pixels)


def b_music(s: Slot) -> list[dict]:
    """History observations only: no invented playback state or progress."""
    source = s.source("music") or {}
    track = source.get("track")
    track = track if isinstance(track, dict) else None
    r = s.rect
    layers = []
    artwork = (track or {}).get("artwork") or {}
    rgb = artwork.get("rgb") if isinstance(artwork, dict) else None
    if isinstance(rgb, str) and re.fullmatch(r"[0-9a-fA-F]{6144}", rgb):
        pixels = _music_art_pixels(rgb, s.opt("artwork_look"), s.opt("artwork_brightness"))
        layers.append({"t": "pts", "p": [[r.x + i % 32, r.y + i // 32, pixel]
                                          for i, pixel in enumerate(pixels)]})
    else:
        # Neutral record sleeve; no copyrighted sample cover passed off as live.
        layers.extend([{"t": "rect", "x": r.x, "y": r.y, "w": 32, "h": 32, "c": "#111118"},
                       {"t": "circle", "cx": r.x + 16, "cy": r.y + 16, "r": 11, "c": "#5E5C58"},
                       {"t": "circle", "cx": r.x + 16, "cy": r.y + 16, "r": 3, "c": "#B98CFF"}])
    accent = artwork.get("accent") if isinstance(artwork, dict) else None
    if not isinstance(accent, str) or not COLOR_RE.fullmatch(accent):
        accent = WHITE
    channels = tuple(int(accent[i:i+2], 16) / 255 for i in (1, 3, 5))
    def linear(v):
        return v / 12.92 if v <= .04045 else ((v + .055) / 1.055) ** 2.4
    if sum(w * linear(v) for w, v in zip((.2126, .7152, .0722), channels)) < .175:
        accent = WHITE
    mode = s.opt("text_color")
    colour = (s.color if s.forced or mode == "custom" else WHITE if mode == "white"
              else s.color if s.palette else accent)
    elapsed = s.ctx.music_elapsed
    if elapsed is None:
        elapsed = s.ctx.elapsed
        observed = parse_time((track or {}).get("observed_at"))
        if observed is not None:
            elapsed = min(elapsed, max(0.0, (s.ctx.now - observed).total_seconds()))

    def text(value, y, height=5, color=MUTED, phase=0):
        # The physical bitmap fonts are Latin; the web retains the full metadata.
        value = unicodedata.normalize("NFKD", str(value or "")).encode("ascii", "replace").decode().upper()[:300]
        font = "5x7" if height == 7 else "3x5"
        motion = s.opt("text_motion") if s.ctx.animate_clock else "truncate"
        row_elapsed = max(0.0, elapsed - phase * .7)
        if motion == "page" and measure(value, font)[0] > 30:
            pages, chunk = [], ""
            for char in value:
                if chunk and measure(chunk + char, font)[0] > 30:
                    pages.append(chunk)
                    chunk = ""
                chunk += char
            pages.append(chunk)
            value = pages[int(row_elapsed // 4) % len(pages)]
        if value:
            layers.append({"t": "text", "f": font, "s": value, "x": r.x + 34, "y": r.y + y,
                           "w": 30, "h": height, "a": "l", "clip": True,
                           "scroll": motion == "scroll", "_elapsed": row_elapsed, **paint(color)})

    if not track:
        state = source.get("state", "not_configured")
        first, second = {"not_configured": ("APPLE", "SETUP"), "not_connected": ("APPLE", "CONNECT"),
                         "empty": ("NO", "HISTORY"), "reconnect": ("APPLE", "RELINK"),
                         "error": ("MUSIC", "OFFLINE")}.get(state, ("MUSIC", "LOADING"))
        text(first, 5, color=WHITE)
        text(second, 15)
        return layers
    text(track.get("title") or "UNTITLED", 1, 7, colour)
    if s.opt("show_artist"):
        text(track.get("artist"), 11, phase=1)
    if s.opt("show_album"):
        text(track.get("album"), 19, phase=2)
    detail = ""
    kind = s.opt("detail")
    duration = track.get("duration_s")
    if kind == "duration" and isinstance(duration, (int, float)) and math.isfinite(duration) and duration >= 0:
        minutes, seconds = divmod(int(duration), 60)
        detail = f"{minutes}:{seconds:02d}"
    elif kind in ("year", "genre"):
        detail = track.get("release_year" if kind == "year" else "genre")
    elif kind == "track" and track.get("track_number"):
        detail = f"TRK {track['track_number']}"
    if source.get("error") or source.get("state") in ("error", "reconnect"):
        detail = "STALE"
    text(detail, 27, color=colour, phase=3)
    return layers


RENDERERS: dict[str, Callable[[Slot], list[dict]]] = {
    "music": b_music,
    "clock_design": b_clock_design,
    "time": b_time, "date": b_date, "weekday": b_weekday, "temp": b_temp,
    "weather_icon": b_weather_icon, "rain": b_rain, "sun_time": b_sun_time, "flight": b_flight,
    "plane_count": b_plane_count, "countdown": b_countdown, "timer": b_timer, "text": b_text,
    "progress": b_progress, "spark": b_spark, "icon": b_icon, "art": b_art, "feed": b_feed,
    "nhl": b_nhl, "stock": b_stock,
    "calendar_next": b_calendar, "metar": b_metar, "alert": b_alert, "iss": b_iss, "health": b_health,
    "world_clock": b_world, "analog_clock": b_analog, "fuzzy_time": b_fuzzy, "radar": b_radar, "sun_arc": b_sun_arc,
    "hourly_graph": b_hourly, "habit_week": b_habit, "life": b_life, "fire": b_fire, "none": b_none,
}


def _slot_color(value, index: int, palette: dict | None, forced: bool):
    if palette and (forced or not _valid_color(value)):
        return palette["primary"] if index == 0 else palette["secondary"]
    return value if _valid_color(value) else WHITE


def render_screen(screen: dict, ctx: RenderContext, palette: str | None = None,
                  strict: bool = False) -> list[dict]:
    """Build the layer list for a screen. `palette` forces a palette over every slot color."""
    layout = catalog.LAYOUTS.get(screen.get("layout")) or catalog.LAYOUTS["full"]
    style = screen.get("style") if isinstance(screen.get("style"), dict) else {}
    pal = catalog.PALETTE_LOOKUP.get(palette or style.get("palette"))
    forced = palette is not None and pal is not None
    slots = screen.get("slots") if isinstance(screen.get("slots"), list) else []
    layers: list[dict] = []
    for index, rect in enumerate(layout["slots"]):
        slot = slots[index] if index < len(slots) and isinstance(slots[index], dict) else {}
        block = slot.get("block") if slot.get("block") in RENDERERS else "none"
        options = slot.get("options") if isinstance(slot.get("options"), dict) else {}
        s = Slot(Rect(rect["x"], rect["y"], rect["w"], rect["h"]), block,
                 _slot_color(slot.get("color"), index, pal, forced), options, pal, forced,
                 str(screen.get("id") or ""), ctx)
        try:
            slot_layers = RENDERERS[block](s)
        except Exception:
            if strict:
                raise
            slot_layers = s.placeholder(["?"])
        # Font selection changes the main value(s), preserving smaller labels.
        # Block and Max resolve their own size; fixed sizes retain the clock's
        # established fallback behavior when a slot is too short.
        font = s.opt("font")
        styled = "font_family" in options or "font_size" in options
        if styled:
            family, size = font_settings(options)
            text_layers = [layer for layer in slot_layers if layer.get("t") == "text"]
            main_height = max((layer.get("h", s.rect.h) for layer in text_layers), default=0)
            slot_layers = [{**layer, "face": family, "size": size, "scroll": True}
                           if layer.get("t") == "text" and layer.get("h", s.rect.h) == main_height
                           else layer for layer in slot_layers]
        elif font and font != "auto" and block not in ("time", "text"):
            text_layers = [layer for layer in slot_layers if layer.get("t") == "text"]
            main_height = max((layer.get("h", s.rect.h) for layer in text_layers), default=0)
            if font in ("block", "max") or FONTS[font][2] <= main_height:
                slot_layers = [{**{k: v for k, v in layer.items() if k not in ("face", "size")},
                                "f": font, "scroll": True}
                               if layer.get("t") == "text" and layer.get("h", s.rect.h) == main_height
                               else layer for layer in slot_layers]
        layers += [{**layer, "_clip": tuple(s.rect)} for layer in slot_layers]
    return layers


def frame(screen: dict, ctx: RenderContext, palette: str | None = None) -> list[tuple[int, int, int]]:
    """Render a screen to native row-major RGB pixels."""
    return rasterize(render_screen(screen, ctx, palette), ctx.elapsed)


def data_needs(screen: dict) -> set[str]:
    """The provider needs (see Contract 2) for a screen's blocks."""
    needs: set[str] = set()
    for slot in screen.get("slots") or ():
        if not isinstance(slot, dict):
            continue
        block = slot.get("block")
        options = slot.get("options") if isinstance(slot.get("options"), dict) else {}
        if block == "music":
            needs.add("music")
        elif block in ("temp", "weather_icon", "rain", "hourly_graph"):
            needs.add("weather")
        elif block in ("sun_time", "sun_arc"):
            needs.add("sun")
        elif block in ("iss", "calendar_next", "health"):
            needs.add({"iss": "iss", "calendar_next": "calendar", "health": "health"}[block])
        elif block in ("plane_count", "radar"):
            needs.add("aircraft:nearby")
        elif block == "timer":
            needs.add("timers")
        elif block == "flight":
            callsign = _callsign(options.get("callsign"))
            if options.get("source") == "follow":
                if callsign:
                    needs.add(f"aircraft:follow:{callsign}")
            else:
                needs.add("aircraft:nearby")
        elif block == "progress":
            source = options.get("source", "day")
            callsign = _callsign(options.get("callsign"))
            if source == "timer":
                needs.add("timers")
            elif source == "flight" and callsign:
                needs.add(f"aircraft:follow:{callsign}")
        elif block == "metar":
            station = str(options.get("station") or "").strip().upper()
            if station:
                needs.add(f"metar:{station}")
        elif block == "nhl":
            needs.update(f"nhl:{team}" for team in nhl.followed_teams(options))
        elif block == "stock":
            needs.update(f"stock:{symbol}" for symbol in stocks.followed_symbols(options))
        elif block in ("feed", "spark"):
            if block == "spark" and options.get("source", "temp_hourly") != "feed":
                needs.add("weather")
            elif options.get("feed_id"):
                needs.add(f"feed:{options['feed_id']}")
    return needs


def sample_context(now: datetime | None = None, elapsed: float = 0.0) -> RenderContext:
    """A context that reproduces the design previews (Fri Oct 9, 10:24)."""
    return RenderContext(now=now or datetime.fromisoformat(catalog.SAMPLE_NOW), elapsed=elapsed,
                         data=catalog.sample_data(), art=dict(catalog.BUILTIN_ART),
                         habits=dict(catalog.SAMPLE_HABITS), timers=dict(catalog.SAMPLE_TIMERS))


def ascii_preview(screen: dict, ctx: RenderContext | None = None) -> str:
    """Native panel rows ('#' lit, '.' dark) for reviewing a screen in a terminal."""
    pixels = frame(screen, ctx or sample_context())
    return "\n".join("".join("#" if any(pixels[y * WIDTH + x]) else "." for x in range(WIDTH))
                     for y in range(HEIGHT))


if __name__ == "__main__":
    # python3 blocks.py [screen id ...]: print built-in screens with the sample data.
    import sys
    wanted = sys.argv[1:] or [s["id"] for s in catalog.BUILTIN_SCREENS]
    by_id = {s["id"]: s for s in catalog.BUILTIN_SCREENS}
    for screen_id in wanted:
        if screen_id not in by_id:
            raise SystemExit(f"Unknown screen id: {screen_id}")
        print(f"{screen_id} ({by_id[screen_id]['name']})\n{ascii_preview(by_id[screen_id])}\n")

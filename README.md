# Desk Matrix

Desk Matrix turns a Raspberry Pi and a HUB75 RGB matrix into a configurable
desk display. Screens render natively on one **64×32 panel** (2,048 individually
addressable pixels). Everything
it shows is a *screen*: clocks, nearby and followed flights, weather, METAR,
the sun and the ISS, timers, habits, messages, pixel art, NHL scores and
numbers from your own JSON feeds. A private HTTPS settings page on your phone
or computer lets you pick screens from a gallery,
customize them, build your own, draw pixel art, and plan which screens play
at each time of day.

The application files and Linux services still use the `flightboard` name so
existing installations can update without moving settings or changing units.

**Music → Recently played** shows Apple Music album artwork beside song, artist
and album details. Connect through **Device → Music** using your MusicKit developer
key and Apple Music authorization. This uses listening history rather than verified
live playback. Rerun the installer once to add image/signing dependencies; see
[Apple Music setup and limitations](docs/APPLE_MUSIC.md).

Text screens have independent **Font** and **Size** controls. Choose Standard,
Block, Outline or Digital, then use **Max** for a clock that fills the panel.
See [fonts, sizes and existing-screen compatibility](docs/FONTS.md).

The Time gallery also includes twelve full-panel clock and calendar designs, from
split-flap plates and moving dials to week/month views and a pixel runner.
Tracker offers a choice of minutes or seconds on its moving ruler; other clocks have optional
numeric seconds, progress bars or seconds hands. See
[clock designs and controls](docs/CLOCK_DESIGNS.md).

Seeing random flashing pixels or rows? **Device → Display diagnostics → Open
flicker tests** compares software timing and rendering profiles on your chosen
screens for up to 24 hours. Runs continue without the browser and restore normal
settings at the end. See [Debug flicker](docs/FLICKER_DEBUG.md) for instructions
and [software research](docs/FLICKER_RESEARCH.md) for causes and limitations.

The **Markets** screens follow up to 12 stocks, indexes, currencies or crypto
from Yahoo Finance, with no account or API key. **Market** rotates a price card
with today's chart; **Watchlist** shows three tickers at a time. Closed and
stale quotes are labelled. See [tickers, labels and data limits](docs/STOCKS.md).

The **NHL scoreboard** screen keeps team logos, scores, shots and the current
period or intermission visible together. Follow multiple teams with a searchable
picker in Customize and Live alerts; unique games rotate automatically.
See [NHL scoreboard options and live
clock behaviour](docs/NHL_SCOREBOARD.md).

The first installation uses WinSport in Calgary as a sample location. **Change
the location and time zone in settings for your own desk.**

## Hardware

Flight cards use larger, bundled Air Canada, WestJet, United, Delta, American,
Flair and AirSprint artwork on the native 64×32 canvas. Airline badges also appear
in both nearby-plane lists and the flight lookup identity. Nearby and followed flights share the same logo assets and
previews. See [airline artwork sources and layout](docs/AIRLINE_LOGOS.md).

Following a flight? Use **Check flight** in the editor to verify a live position
before saving. See [flight numbers, operating callsigns and lookup states](docs/FLIGHT_TRACKING.md).

### Tested build

- Raspberry Pi 3 Model B, tested with Raspberry Pi OS Lite 64-bit
- One 64×32 P3 HUB75 RGB matrix and Adafruit RGB Matrix Bonnet
- A separate **5 V, at least 2.5 A** micro-USB supply for the Pi
- A separate, correctly polarized 5 V supply sized for the LED panel
- A common ground through the HUB75 signal connector
- MicroSD card and a network connection for the Pi

Check the panel's input connector, GPIO wiring, and power polarity with the
power disconnected. The installer configures the display for this exact
panel and Bonnet (see below). It does not detect wiring. Use a HUB75 adapter
board if you want a simpler and sturdier connection than individual jumpers.
The Pi and panel must each have adequate power; do not power the matrix from
the Pi's GPIO header.

### Planned 64×32 build and gift kit

We plan to test a denser, **64×32 P3 HUB75 panel** with a Raspberry Pi Zero 2 W
and an [Adafruit RGB Matrix Bonnet](https://www.adafruit.com/product/3211).
For a second build, the parts list is:

| Part | What to check |
| --- | --- |
| 64×32 P3 HUB75 panel | Confirm 5 V power, a 16-pin HUB75 input, dimensions and mounting holes. The [panel we are evaluating](https://www.alibaba.com/product-introduction/LED-Matrix-Panel-P3-Indoor-HD_1600188215401.html) advertises a data ribbon and panel power harness. |
| Raspberry Pi Zero 2 W | Choose the **with-header** model, or solder a 40-pin header onto a bare Zero 2 W so the Bonnet can fit. Its Wi-Fi is 2.4 GHz. A used Pi 3 Model B is a larger fallback; that model is already tested with our 32×16 build. |
| RGB Matrix Bonnet | Provides the 16-pin panel connection, level shifting and panel power terminals. `install.sh` configures its GPIO mapping automatically. |
| Pi power | Separate, reliable 5.1 V / 2.5 A micro-USB supply for a Zero 2 W or Pi 3. |
| Panel power | Separate, correctly polarized 5 V supply sized for the panel. A 5 V / 4 A, center-positive 5.5×2.1 mm barrel supply fits the Bonnet's DC input; verify the panel's current requirement. |
| Storage and enclosure | 16 GB or larger microSD card (a spare is fine), plus a printed stand or case and mounting hardware measured after the panel arrives. |

The pictured panel listing includes the ribbon and power harness, so check the
delivered package before buying extra cables. [Adafruit's Bonnet wiring
guide](https://learn.adafruit.com/adafruit-rgb-matrix-bonnet-for-raspberry-pi?view=all)
shows how the harness connects to the Bonnet terminals and recommends powering
the Pi separately. Connect or change wiring only while both supplies are
unplugged.

The 64×32 panel and Bonnet have passed a colour and orientation test on a Pi 3
Model B. The Zero 2 W still needs hardware testing. Screen designs, transitions,
pixel art and web previews now use a native 64×32 canvas. `--panel-scale 2`
sends those pixels directly to the panel. Existing layout IDs and saved screen
selections are retained; old pixel art is enlarged at render time without
rewriting the original artwork. The drawing studio supports 14×14 icons,
32×32 sprites and full 64×32 artwork, and can still edit older drawings.

`--panel-scale 1` is a compatibility option for older 32×16 hardware: it averages
each 2×2 group into one physical pixel. Fine text loses detail in that mode.

`install.sh` sets the display up for a 64×32 panel on an unmodified Adafruit
Bonnet. On a fresh install it writes this systemd override to
`/etc/systemd/system/flightboard.service.d/override.conf`:

```ini
[Service]
ExecStart=
ExecStart=/opt/flightboard/.venv/bin/python /opt/flightboard/flightboard.py --panel-scale 2 --mapping adafruit-hat --software-pulse --gpio-slowdown 2
```

This uses the Bonnet's convenience mode, without a soldered PWM jumper. If an
override already exists, the installer leaves it alone, so re-running
`install.sh` keeps any change you made (with `sudo systemctl edit
flightboard.service`, for example to use the `regular` mapping for a
different HUB75 adapter). Delete the file and re-run `install.sh` to return to
the Bonnet default. Without any override, `flightboard.py` itself still
defaults to 64×32 with the `regular` mapping.

### Fixing flicker (random rows or pixels flashing)

In convenience mode the Pi times every panel pulse in software, so a pulse
stretches whenever Linux interrupts the refresh thread. The matrix driver's
own README says to expect "random brightness glitches" from an unmodified
Bonnet. [Flicker research](docs/FLICKER_RESEARCH.md) has the full analysis.
There are two fixes, and they stack:

1. **Reserve a CPU core for the display** (no hardware change, one reboot):

   ```sh
   cd ~/desk-matrix && git pull --ff-only
   sh display-tuning.sh reserve-core
   sudo reboot
   ```

   This reduces the flashes. It does not remove them.

2. **Switch to hardware-timed pulses** (one soldered wire). Solder a short
   wire between **GPIO4** and **GPIO18** on the Bonnet, as shown in
   [Adafruit's guide](https://learn.adafruit.com/adafruit-rgb-matrix-bonnet-for-raspberry-pi?view=all)
   and the [driver README](https://github.com/hzeller/rpi-rgb-led-matrix#improving-flicker-hardware-patch).
   Then run:

   ```sh
   sh display-tuning.sh hardware-pulse --jumper-soldered
   sudo reboot
   ```

   The script switches the service override to `--mapping adafruit-hat-pwm`
   without `--software-pulse`, and turns onboard audio off, because the audio
   driver uses the same PWM hardware. A jumpered Bonnet still works in the old
   mode: `sh display-tuning.sh software-pulse` returns to it.

`sh display-tuning.sh status` reports both settings. So does **Device →
Display diagnostics → Open flicker tests**, under *Applied settings*.

A **Raspberry Pi Pico 2 W with headers is not a drop-in alternative** to a
Zero 2 W. Pico boards are microcontrollers that do not run Raspberry Pi OS or
use a microSD card, while this application requires Linux, Python packages,
systemd and the Pi matrix driver. A Pico-based display would be a different
hardware and software project. See [Raspberry Pi's Pico documentation](https://www.raspberrypi.com/documentation/microcontrollers/pico-series.html).

## Install on a new Pi

1. Use [Raspberry Pi Imager](https://www.raspberrypi.com/software/) to flash
   Raspberry Pi OS Lite 64-bit. In Imager's customization screen, set a unique
   username and password, Wi-Fi or Ethernet, and enable SSH. Choose a login
   name other than `flightboard` so the web service cannot read your GitHub
   credentials or edit your checkout. Boot the Pi and connect the separately
   powered matrix.
2. Sign in to the Pi over SSH. Get the public repository's clone URL from
   GitHub's **Code** button, and run:

   ```sh
   sudo apt-get update
   sudo apt-get install -y git
   git clone 'https://github.com/Matt-rempel/desk-matrix.git'
   cd desk-matrix
   sh install.sh
   ```

   Cloning a public repo does not require a GitHub login. The Pi user needs
   `sudo`; the installer asks for that password in the Pi terminal.
   It installs build packages, compiles a pinned version of
   [rpi-rgb-led-matrix](https://github.com/hzeller/rpi-rgb-led-matrix), creates
   a dedicated `flightboard` service account if needed, and installs the
   display and settings services at boot. The driver build can take several
   minutes on a Pi 3.
3. The installer guides you through signing the Pi in to
   [Tailscale](https://tailscale.com/docs/install/linux) and enabling private
   HTTPS with Tailscale Serve. Open any approval link it prints in your own
   browser. If sign-in or approval is still pending when the script exits,
   finish it and run `sh install.sh` again.
4. Install Tailscale on the phone or computer that will control the board and
   sign in to the **same tailnet**. Open the private HTTPS pairing link printed
   at the end of installation. The settings page also accepts the pairing key
   pasted into its form. Keep the key and link out of screenshots and chat.
5. Under **Device**, set your **short location label, latitude, longitude,
   and IANA time zone**. For example, Calgary uses `America/Edmonton`.
   Adjust brightness for your panel and power supply.

The web backend listens only on `127.0.0.1:8765` on the Pi. Tailscale Serve
provides the HTTPS address to devices allowed by your tailnet. No router port
forwarding or Tailscale Funnel is needed. Tailscale's HTTPS certificate makes
the Pi's Tailscale DNS name visible in public certificate records; the page
itself remains private to the tailnet. Publishing the source repository does
not publish your Pi's saved settings or pairing key.

### Add the settings page to your Home Screen

On iPhone, connect to Tailscale, open the Pi's HTTPS settings address in
**Safari**, then use **Share → Add to Home Screen**. Name it **Desk Matrix**
and add it. On Android, open the same address in Chrome and choose
**Install app** (or **Add to Home screen**) from the browser menu.

The installed app may have separate browser storage, so enter the key in it
once if prompted. Each browser or installed app remembers its pairing until
you choose **Forget this browser** or clear its site data. Private browsing
may discard it sooner. Keep Tailscale connected to change settings; when the
Pi cannot be reached, the app shows a retry page. The offline page caches no settings,
flight data, or pairing key.

### Update

Once the current installer has run, the paired settings page checks the public
`Matt-rempel/desk-matrix` `main` branch. When a newer commit is available, an
**Update available** banner appears above the tabs. Tap **Install update** on
your phone to update that Pi. The page reports progress and reconnects after
the services restart. A failed health check restores the previous application.
No Pi password is needed for later phone updates.

To verify the update watcher on the Pi, run
`systemctl is-active desk-matrix-update-apply.path`. It should print `active`.
The installed commit is recorded in
`/var/lib/desk-matrix-updater/installed.sha`.

The first setup or upgrade from an older installation still needs one sudo
password entry. On the Pi, from a clean repository checkout, run:

```sh
git pull --ff-only
sh install.sh --no-pairing-link
```

The installer preserves `/var/lib/flightboard` (settings, your screens and
lineup in `library.json`, and the pairing key). It reuses an existing matrix
driver environment and restarts the two services after checking imports. If
an update fails while switching services, it restores the previous
application files, `web/` directory and units. Omit `--no-pairing-link` only if
you want the full private pairing link printed in the terminal.

Phone updates are deliberately limited to the exact current commit on this
public repository's `main` branch. The web page cannot supply a Git URL or a
shell command. A root-owned systemd service performs the install after a paired,
same-origin request. Treat write access to `main` as permission to ship code to
the Pi; review contributions before merging them. Phone updates replace the
application and web files, not OS packages or the matrix driver. If a release
needs new system dependencies, run the full installer manually.

**Upgrading from the mode-based version:** nothing to do by hand. On first
start, your settings are migrated into `library.json`: custom clock screens
become screens in **Your screens**, and the old mode becomes the lineup
(clock → that clock screen, nearby → *Nearby flight*, follow → a *Follow*
copy with your flight number). Location, colors, brightness and night hours
carry over; the old mode fields stay in `settings.json` but are no longer
used. The previous settings page files in `/opt/flightboard` are removed.

### Troubleshooting

```sh
systemctl status flightboard.service flightboard-web.service
journalctl -u flightboard.service -n 50 --no-pager
tailscale serve status
```

To retrieve a lost pairing key **on the Pi**, use
`sudo cat /var/lib/flightboard/web-token`. The key is stored in a file
readable only by the service account and root. A paired browser stores it in
its local site data until you choose **Forget this browser** or clear that data.

The display falls back to software pulse timing whenever the Pi's sound module
is loaded. Onboard audio makes no difference on an unmodified Bonnet, which
always uses software pulses. It must be off for hardware pulses;
`display-tuning.sh hardware-pulse` does that. See
[Fixing flicker](#fixing-flicker-random-rows-or-pixels-flashing).

## What the display shows

The settings page has three tabs.

**Screens** opens on a live copy of the panel, then a gallery of built-in
screens grouped into shelves:

| Shelf | Screens |
| --- | --- |
| Time | Big digits, Classic, Analog, In words, Day progress, Night clock |
| Sky | Nearby flight, Follow a flight, Radar, ISS, Sun arc |
| Weather | Right now, Next 12 hours, Rain soon, METAR |
| Focus | Pomodoro, Countdown, Habit streak, Next up (calendar) |
| Play | Message, Pixel pet, Life, Ember, Now playing |
| Data | Market, Score, Transit, Pi health |

**Right now** pairs a larger weather icon with a smaller temperature, a condition
label and separate high/low values along the bottom. Highs default to warm orange
and lows to cool blue; saved accent colours and palettes still take precedence.
The screen uses your configured temperature units, with dimmed placeholders for
missing readings.

Previews are rendered on the Pi by the same code that drives the panel, so
what you see is what the LEDs show. The Customize and Build editors play the
selected motion and show a clock's blinking colon as it changes. **Customize**
changes a screen's palette,
clock style, second line, options and motion, then **Show now** pins it to the
panel until you return to the lineup, or **Add to lineup** keeps it in
rotation. Pomodoro timers start, pause and reset from the phone; habit
screens take a tap for **Done today**. **Build your own** combines one of six
layouts with blocks (time, date, temperature, flight, countdown, text, feed
value, sparkline, pixel art and more). The **Pixel studio** draws 7×7 icons,
16×16 sprites or full-panel art with up to eight animation frames, ready to
use in a screen. **Planes nearby** lists aircraft in range with a **Follow**
button whenever a flight screen is playing.

The **Sports** shelf starts with **NHL game**. Clone that screen, pick a team
from all 32 clubs, and save it. You can show it now or add it to the lineup.

**Lineup** plans the day. Each *time of day* (for example Morning, 07:00–
09:00 on weekdays) has its own screens, durations and optional brightness;
**Any other time** plays when none match. Moments may cross midnight; the
first match in the list wins. Screens change with a cut, slide, dissolve or
pixel wipe. *Interruptions* break in for a plane overhead (radius, altitude
and duration are adjustable), a finished timer, rain starting soon, or the
ISS passing within about 1,500 km. *Pi alerts* break in when the Pi itself
needs attention: CPU at or above a chosen temperature (75 °C by default),
under-voltage or throttling reported by the Pi firmware, no internet for a
chosen number of minutes (checked with a TCP connection to 1.1.1.1 every
minute, only while that alert is on), or the SD card nearly full. Each
repeats while the problem lasts and re-arms once it clears.
An optional **NHL game live** interruption follows the NHL screen you select,
even when it is not in the lineup. Choose brief alerts at puck drop and score
changes (with an adjustable duration), or keep that screen up for the entire
live game. A pinned screen stays in front; timer and Pi alerts take priority.
The lineup resumes when the game ends or live data becomes stale.

**Device** holds location and time zone, flight radius and rotation, units
(°C/°F, nm/km), brightness (follow the lineup, a maximum, night dimming and
an optional Night red look), the calendar link, custom JSON feeds, and the
display power switch. Off blanks the LEDs immediately while the Pi and page
stay available; it survives a restart and does not cut power to the Pi or
panel. Changes apply without restarting.

Nearby flight shows the closest aircraft and cycles through a few more with
callsign, route, airline, type, distance, altitude and speed when known.
Follow a flight shows route progress when both airports and a recent position
are known: an approximation along a great-circle route, **not an arrival
estimate**. Some flight numbers need the exact ADS-B callsign, such as
`ACA150`. Missing data never blanks a screen: it shows a short placeholder
such as `--` or `NO DATA`.

## Data and limits

Sources need no API keys, run off the display thread with timeouts, keep the
last good value and back off after errors. The page shows each source's age.

- **Aircraft:** positions from [adsb.fi](https://adsb.fi/) through its
  [open data API](https://github.com/adsbfi/opendata) (personal,
  non-commercial use, one request per second; Desk Matrix spaces requests at
  least 1.1 s apart and refreshes about every 20 s). Route, airline and type
  from the [ADSBdb public API](https://github.com/mrjackwills/adsbdb), one
  lookup at a time and cached. Coverage depends on receivers; routes may be
  missing or wrong. This is not an authoritative arrivals board.
- **Weather:** [Open-Meteo](https://open-meteo.com/) forecast for your
  location every 15 minutes. Weather data by Open-Meteo.com, licensed
  [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).
- **METAR:** NOAA [aviationweather.gov](https://aviationweather.gov/) data
  API every 10 minutes for the airport you enter, with observation age.
- **ISS:** [wheretheiss.at](https://wheretheiss.at/) every 30 s, only while
  an ISS screen or interruption needs it.
- **NHL:** the NHL's public club schedule feed for the selected team. The
  built-in **NHL game** screen replaces the old sample Score feed. Clone it to
  choose any NHL team and a 12 or 24 hour puck-drop time. It shows the next
  game, live scores and period/clock, or the recent final score. It refreshes
  every 30 s during a game, every minute close to puck drop, and otherwise
  every five minutes. The NHL feed may change without notice; cached values
  are marked stale if live updates stop.
- **Sun:** sunrise and sunset are calculated on the Pi; no network.
- **Calendar (optional):** a private ICS link, fetched every 15 minutes and
  kept on the Pi. Single events, all-day events and simple daily or weekly
  repeats are understood; complex recurrence rules are not.
- **Custom JSON feeds (optional, up to 10):** any http(s) URL, a dotted path
  to the value (and optionally to a number series), prefix, suffix, and a
  refresh interval of at least 60 s.

Known limits: the ISS screen shows the station's current distance and
direction, not predicted passes. Sports leagues other than NHL, transit
arrivals, market prices and *Now playing* come from your own JSON feeds (for
example from a home-automation server). Weather
alerts are not shown, and the display is not a safety warning channel.

## Development

Run tests on a computer with Python 3.11+ (the matrix driver is imported only
when starting the hardware display). Everything uses the standard library:

```sh
python3 -m unittest discover -s . -p 'test_*.py'
```

Run `python3 flightboard.py --once` on the Pi to test the aircraft feed without
using GPIO, and `python3 blocks.py time-classic` to print a screen as ASCII. See [IDEAS.md](IDEAS.md) for proposed display modes and
[CONTRIBUTING.md](CONTRIBUTING.md) for the shared Git workflow.

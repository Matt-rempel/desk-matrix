#!/bin/sh
# Install or update Desk Matrix on Raspberry Pi OS Lite. Run as a login user.
set -eu

SOURCE_DIR=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd -P)
CODE_DIR=/opt/flightboard
STATE_DIR=/var/lib/flightboard
DRIVER_COMMIT=51d3231e370593b60952b2c3b18d2e3802329f18
SHOW_PAIRING=1
# Python modules installed into $CODE_DIR; the web UI is copied to $CODE_DIR/web.
APP_FILES=$(python3 - "$SOURCE_DIR/deploy-manifest.json" <<'PY'
import json, re, sys
try:
    names = json.load(open(sys.argv[1], encoding="utf-8"))["app_files"]
    if not isinstance(names, list) or not names or len(names) != len(set(names)):
        raise ValueError("Invalid application file list")
    if any(not isinstance(name, str) or not re.fullmatch(r"[a-z][a-z0-9_]*\.py", name)
           or name.startswith("test_") for name in names):
        raise ValueError("Invalid application file name")
    print(" ".join(names))
except (OSError, KeyError, ValueError, TypeError) as exc:
    raise SystemExit(f"Invalid deploy-manifest.json: {exc}")
PY
)
APP_FILES="$APP_FILES deploy-manifest.json"
WEB_REQUIRED="index.html app.css app.js sw.js manifest.webmanifest offline.html icon-192.png icon-512.png apple-touch-icon.png"
# The settings page before the screen gallery redesign kept these in $CODE_DIR.
OBSOLETE_FILES="index.html app.css app.js"
# Every Desk Matrix kit uses one 64x32 HUB75 panel on an unmodified Adafruit
# RGB Matrix Bonnet. A fresh install writes this service override; an existing
# override (for example one from display-tuning.sh hardware-pulse) is kept.
OVERRIDE_DIR=/etc/systemd/system/flightboard.service.d
OVERRIDE="$OVERRIDE_DIR/override.conf"
BONNET_EXEC="/opt/flightboard/.venv/bin/python /opt/flightboard/flightboard.py --panel-scale 2 --mapping adafruit-hat --software-pulse --gpio-slowdown 2"

if [ "${1:-}" = "--no-pairing-link" ] && [ "$#" -eq 1 ]; then
  SHOW_PAIRING=0
elif [ "$#" -ne 0 ]; then
  printf 'Usage: sh install.sh [--no-pairing-link]\n' >&2
  exit 2
fi
if [ "$(id -u)" -eq 0 ]; then
  printf 'Run this as your normal Pi user, without sudo. The script asks for sudo when needed.\n' >&2
  exit 1
fi
if [ ! -r /proc/device-tree/model ] || ! grep -aq 'Raspberry Pi' /proc/device-tree/model; then
  printf 'This installer runs on a Raspberry Pi, not on your laptop.\n' >&2
  exit 1
fi
if ! command -v apt-get >/dev/null 2>&1 || ! command -v systemctl >/dev/null 2>&1; then
  printf 'Raspberry Pi OS or another Debian system with systemd is required.\n' >&2
  exit 1
fi
for file in $APP_FILES flightboard.service flightboard-web.service; do
  if [ ! -f "$SOURCE_DIR/$file" ]; then
    printf 'Missing %s; run the installer from a complete checkout.\n' "$file" >&2
    exit 1
  fi
done
for file in updater.py desk-matrix-update-apply.service desk-matrix-update-apply.path; do
  if [ ! -f "$SOURCE_DIR/$file" ]; then
    printf 'Missing %s; run the installer from a complete checkout.\n' "$file" >&2
    exit 1
  fi
done
for file in $WEB_REQUIRED; do
  if [ ! -f "$SOURCE_DIR/web/$file" ]; then
    printf 'Missing web/%s; run the installer from a complete checkout.\n' "$file" >&2
    exit 1
  fi
done

# The service account owns $STATE_DIR, so it could put a link there. Work on files
# inside it as that account: root would follow a link to any file on the Pi.
as_service() {
  sudo -u flightboard "$@"
}
# Replace $STATE_DIR/$1 (mode $2) with stdin. The rename replaces a link, not its target.
write_state_file() {
  as_service sh -c '
    set -eu
    staged=$(mktemp "$1/.install-XXXXXX")
    trap '\''rm -f "$staged"'\'' EXIT
    cat >"$staged"
    [ -s "$staged" ]
    chmod "$3" "$staged"
    mv -fT "$staged" "$1/$2"
  ' sh "$STATE_DIR" "$1" "$2"
}

sudo -v
printf '\nInstalling Raspberry Pi build packages…\n'
sudo apt-get update
sudo apt-get install -y curl git build-essential cmake python3-dev python3-venv python3-setuptools python3-wheel cython3 python3-pil python3-cryptography

if ! id flightboard >/dev/null 2>&1; then
  sudo useradd --system --user-group --home-dir "$STATE_DIR" --shell /usr/sbin/nologin flightboard
fi
sudo install -d -o root -g root -m 0755 "$CODE_DIR"
sudo install -d -o flightboard -g flightboard -m 0700 "$STATE_DIR"

if [ ! -x "$CODE_DIR/.venv/bin/python" ]; then
  printf '\nCreating the Python environment…\n'
  sudo python3 -m venv --system-site-packages "$CODE_DIR/.venv"
fi
if ! "$CODE_DIR/.venv/bin/python" -c 'import rgbmatrix' >/dev/null 2>&1; then
  printf '\nBuilding the matrix driver. This may take several minutes on a Pi 3…\n'
  sudo env CMAKE_BUILD_PARALLEL_LEVEL=2 "$CODE_DIR/.venv/bin/python" -m pip install --no-input \
    "git+https://github.com/hzeller/rpi-rgb-led-matrix@$DRIVER_COMMIT"
fi

if ! command -v tailscale >/dev/null 2>&1; then
  printf '\nInstalling Tailscale…\n'
  installer=$(mktemp)
  curl -fsSL https://tailscale.com/install.sh -o "$installer"
  sudo sh "$installer"
  rm -f "$installer"
fi
tail_state=$(tailscale status --json 2>/dev/null | python3 -c 'import json,sys; print(json.load(sys.stdin).get("BackendState", ""))' 2>/dev/null || true)
if [ "$tail_state" != Running ]; then
  printf '\nSign the Pi in to Tailscale using the link below.\n'
  sudo tailscale up
fi
tail_state=$(tailscale status --json 2>/dev/null | python3 -c 'import json,sys; print(json.load(sys.stdin).get("BackendState", ""))' 2>/dev/null || true)
if [ "$tail_state" != Running ]; then
  printf 'Tailscale sign-in is pending. Finish it and rerun sh install.sh.\n' >&2
  exit 1
fi
printf '\nEnabling private HTTPS for the settings page…\n'
sudo tailscale serve --bg --https=443 8765
if ! tailscale serve status | grep -Fq 'proxy http://127.0.0.1:8765'; then
  printf 'Tailscale Serve is not ready. Approve its browser link and rerun sh install.sh.\n' >&2
  exit 1
fi
dns_name=$(tailscale status --json | python3 -c 'import json,sys; print((json.load(sys.stdin).get("Self") or {}).get("DNSName", "").rstrip("."))')
if [ -z "$dns_name" ]; then
  printf 'Tailscale did not return a DNS name. Installation stopped before switching services.\n' >&2
  exit 1
fi

# Back up the small application files, the web directory and units. The
# virtual environment and saved settings stay in place across updates.
backup=$(mktemp -d)
for file in $APP_FILES $OBSOLETE_FILES; do
  if [ -f "$CODE_DIR/$file" ]; then cp -p "$CODE_DIR/$file" "$backup/$file"; fi
done
if [ -d "$CODE_DIR/web" ]; then cp -Rp "$CODE_DIR/web" "$backup/web"; fi
for unit in flightboard.service flightboard-web.service; do
  if [ -f "/etc/systemd/system/$unit" ]; then cp -p "/etc/systemd/system/$unit" "$backup/$unit"; fi
done
rollback=1
override_created=0
on_exit() {
  result=$1
  trap - EXIT
  if [ "$result" -ne 0 ] && [ "$rollback" -eq 1 ]; then
    printf '\nInstall failed; restoring the previous application and services.\n' >&2
    for file in $APP_FILES $OBSOLETE_FILES; do
      if [ -f "$backup/$file" ]; then
        sudo install -o root -g root -m 0644 "$backup/$file" "$CODE_DIR/$file"
      else
        sudo rm -f "$CODE_DIR/$file"
      fi
    done
    sudo rm -rf "$CODE_DIR/web" "$CODE_DIR/web.new"
    if [ -d "$backup/web" ]; then
      sudo cp -R "$backup/web" "$CODE_DIR/web"
      sudo chown -hR root:root "$CODE_DIR/web"
      sudo chmod -R go-w "$CODE_DIR/web"
    fi
    for unit in flightboard.service flightboard-web.service; do
      if [ -f "$backup/$unit" ]; then
        sudo install -o root -g root -m 0644 "$backup/$unit" "/etc/systemd/system/$unit"
      else
        sudo systemctl disable --now "$unit" 2>/dev/null || true
        sudo rm -f "/etc/systemd/system/$unit"
      fi
    done
    if [ "$override_created" -eq 1 ]; then
      sudo rm -f "$OVERRIDE"
      sudo rmdir "$OVERRIDE_DIR" 2>/dev/null || true
    fi
    sudo systemctl daemon-reload
    for unit in flightboard-web.service flightboard.service; do
      if [ -f "$backup/$unit" ]; then sudo systemctl restart "$unit" || true; fi
    done
  fi
  rm -rf "$backup"
  exit "$result"
}
trap 'on_exit $?' EXIT

for file in $APP_FILES; do
  sudo install -o root -g root -m 0644 "$SOURCE_DIR/$file" "$CODE_DIR/$file"
done
# Stage the web UI beside the old one, then swap the whole directory.
sudo rm -rf "$CODE_DIR/web.new"
sudo install -d -o root -g root -m 0755 "$CODE_DIR/web.new"
for path in "$SOURCE_DIR"/web/*; do
  if [ -f "$path" ]; then
    sudo install -o root -g root -m 0644 "$path" "$CODE_DIR/web.new/$(basename "$path")"
  fi
done
sudo rm -rf "$CODE_DIR/web"
sudo mv "$CODE_DIR/web.new" "$CODE_DIR/web"
for file in $OBSOLETE_FILES; do
  sudo rm -f "$CODE_DIR/$file"
done
sudo chown -hR root:root "$CODE_DIR"
sudo chmod -R go-w "$CODE_DIR"
printf '%s\n' "$dns_name" | write_state_file public-host 0644
# -h: change a link itself, never the file it points to.
if sudo test -e "$STATE_DIR/web-token"; then
  sudo chown -h flightboard:flightboard "$STATE_DIR/web-token"
fi
if as_service test -f "$STATE_DIR/web-token" && ! as_service test -L "$STATE_DIR/web-token"; then
  as_service chmod 0600 "$STATE_DIR/web-token"
else
  python3 -c 'import secrets; print(secrets.token_hex(32))' | write_state_file web-token 0600
fi
sudo -u flightboard test ! -w "$CODE_DIR/flightboard.py"
sudo -u flightboard test -w "$STATE_DIR"
sudo -u flightboard env FLIGHTBOARD_STATE_DIR="$STATE_DIR" \
  "$CODE_DIR/.venv/bin/python" -c 'import sys; sys.path.insert(0,"/opt/flightboard"); import rgbmatrix, flightboard, player, providers, web_server; from settings import Settings,validate_settings; validate_settings(Settings().to_dict())'
sudo -u flightboard env FLIGHTBOARD_STATE_DIR="$STATE_DIR" \
  /usr/bin/python3 -c 'import sys; sys.path.insert(0,"/opt/flightboard"); import web_server'
sudo -u flightboard test -r "$CODE_DIR/web/index.html"

for unit in flightboard.service flightboard-web.service; do
  sudo install -o root -g root -m 0644 "$SOURCE_DIR/$unit" "/etc/systemd/system/$unit"
done
if [ -f "$OVERRIDE" ]; then
  printf '\nKeeping the existing display settings in %s.\n' "$OVERRIDE"
else
  printf '\nConfiguring the display for the Adafruit RGB Matrix Bonnet…\n'
  sudo install -d -o root -g root -m 0755 "$OVERRIDE_DIR"
  printf '[Service]\nExecStart=\nExecStart=%s\n' "$BONNET_EXEC" | sudo tee "$OVERRIDE" >/dev/null
  sudo chmod 0644 "$OVERRIDE"
  override_created=1
fi
sudo systemctl daemon-reload
sudo systemctl enable flightboard.service flightboard-web.service
sudo systemctl restart flightboard-web.service flightboard.service
sleep 3
systemctl is-active --quiet flightboard-web.service
systemctl is-active --quiet flightboard.service
curl --connect-timeout 3 --max-time 5 -fsS http://127.0.0.1:8765/ -o /dev/null
rollback=0

# The updater runs from a root-owned path. The web service can only place a
# fixed update request in its existing writable state directory.
source_commit=$(git -C "$SOURCE_DIR" rev-parse --verify HEAD 2>/dev/null || true)
if [ -z "$source_commit" ]; then
  printf 'Phone updates require installing from a Git checkout.\n' >&2
  exit 1
fi
sudo install -d -o root -g root -m 0755 /opt/flightboard-updater
sudo install -o root -g root -m 0644 "$SOURCE_DIR/updater.py" /opt/flightboard-updater/updater.py
for unit in desk-matrix-update-apply.service desk-matrix-update-apply.path; do
  sudo install -o root -g root -m 0644 "$SOURCE_DIR/$unit" "/etc/systemd/system/$unit"
done
sudo /usr/bin/python3 /opt/flightboard-updater/updater.py bootstrap "$source_commit"
sudo systemctl daemon-reload
sudo systemctl enable --now desk-matrix-update-apply.path

printf '\nDesk Matrix is running. Settings: https://%s/\n' "$dns_name"
if [ "$SHOW_PAIRING" -eq 1 ]; then
  token=$(as_service cat "$STATE_DIR/web-token")
  printf 'Private pairing link (keep it out of screenshots and chat):\nhttps://%s/#%s\n' "$dns_name" "$token"
else
  printf 'Pairing link hidden. Retrieve the key on the Pi with sudo cat %s/web-token.\n' "$STATE_DIR"
fi
printf 'Set your location and time zone on the settings page.\n'

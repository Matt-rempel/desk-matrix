#!/bin/sh
# Reduce panel flicker on a Raspberry Pi with an Adafruit RGB Matrix Bonnet.
# Run as a login user on the Pi. See docs/FLICKER_RESEARCH.md for the reasons.
#
#   sh display-tuning.sh status
#   sh display-tuning.sh reserve-core            keep Linux off the refresh core
#   sh display-tuning.sh release-core            undo reserve-core
#   sh display-tuning.sh hardware-pulse --jumper-soldered
#                                                after bridging GPIO4 and GPIO18
#   sh display-tuning.sh software-pulse          return to the unmodified-Bonnet mode
#
# Boot changes take effect after a reboot. This script never reboots the Pi.
set -eu

# Overridable for tests; the defaults are the real Raspberry Pi OS locations.
BOOT_DIR=${DESK_MATRIX_BOOT_DIR-}
ETC_DIR=${DESK_MATRIX_ETC_DIR:-/etc}
ISOLATED_FILE=${DESK_MATRIX_ISOLATED_FILE:-/sys/devices/system/cpu/isolated}
MODULES_FILE=${DESK_MATRIX_MODULES_FILE:-/proc/modules}
SUDO=${DESK_MATRIX_SUDO-sudo}
SYSTEMCTL=${DESK_MATRIX_SYSTEMCTL-systemctl}

# The upstream driver README's recommendation for four-core Pis.
CORE_ARGS="isolcpus=domain,managed_irq,3 nohz_full=3 rcu_nocbs=3 irqaffinity=0,1,2"
OVERRIDE="$ETC_DIR/systemd/system/flightboard.service.d/override.conf"
BLACKLIST="$ETC_DIR/modprobe.d/desk-matrix-audio.conf"

if [ -z "$BOOT_DIR" ]; then
  if [ -f /boot/firmware/cmdline.txt ]; then BOOT_DIR=/boot/firmware; else BOOT_DIR=/boot; fi
fi
CMDLINE="$BOOT_DIR/cmdline.txt"
CONFIG="$BOOT_DIR/config.txt"

usage() {
  sed -n '5,10p' "$0" | sed 's/^# \{0,3\}//' >&2
  exit 2
}

need_file() {
  if [ ! -f "$1" ]; then
    printf 'Cannot find %s. Nothing was changed.\n' "$1" >&2
    exit 1
  fi
}

# Replace $1 with the contents of stdin, keeping one backup of the original.
replace_file() {
  target=$1
  staged=$(mktemp)
  cat >"$staged"
  if [ ! -s "$staged" ]; then
    rm -f "$staged"
    printf 'Refusing to write an empty %s. Nothing was changed.\n' "$target" >&2
    exit 1
  fi
  if [ -f "$target" ] && [ ! -f "$target.desk-matrix.bak" ]; then
    $SUDO cp -p "$target" "$target.desk-matrix.bak"
  fi
  $SUDO cp "$staged" "$target.desk-matrix.new"
  $SUDO chmod 0644 "$target.desk-matrix.new" 2>/dev/null || true  # the boot partition is FAT
  $SUDO mv "$target.desk-matrix.new" "$target"
  rm -f "$staged"
}

# The kernel reads only the first line of cmdline.txt.
cmdline_without_core_args() {
  head -n 1 "$CMDLINE" | tr -s ' ' '\n' \
    | grep -v -E '^(isolcpus|nohz_full|rcu_nocbs|irqaffinity)=' | tr '\n' ' ' | sed 's/ *$//'
}

core_reserved_next_boot() {
  head -n 1 "$CMDLINE" | tr -s ' ' '\n' | grep -q -E '^isolcpus=([a-z_]+,)*([0-9,-]*[,-])?3(,|$)'
}

core_reserved_now() {
  [ -r "$ISOLATED_FILE" ] && tr ',' '\n' <"$ISOLATED_FILE" | grep -q -E '^(3|[0-2]-3)$'
}

audio_loaded() {
  [ -r "$MODULES_FILE" ] && grep -q '^snd_bcm2835 ' "$MODULES_FILE"
}

audio_off_next_boot() {
  grep -q -E '^[[:space:]]*dtparam=audio=off' "$CONFIG" && [ -f "$BLACKLIST" ]
}

override_mapping() {
  [ -f "$OVERRIDE" ] || return 0
  grep -E '^ExecStart=.' "$OVERRIDE" | tail -n 1 | sed -n 's/.*--mapping[ =]\([a-z0-9-]*\).*/\1/p'
}

override_software_pulse() {
  [ -f "$OVERRIDE" ] && grep -E '^ExecStart=.' "$OVERRIDE" | tail -n 1 | grep -q -e '--software-pulse'
}

status() {
  need_file "$CMDLINE"
  need_file "$CONFIG"
  if core_reserved_now; then printf 'Refresh core: reserved for the display.\n'
  elif core_reserved_next_boot; then printf 'Refresh core: will be reserved after a reboot.\n'
  else printf 'Refresh core: shared with Linux. Run: sh display-tuning.sh reserve-core\n'; fi
  mapping=$(override_mapping)
  if [ "$mapping" = adafruit-hat-pwm ] && ! override_software_pulse; then
    if audio_loaded; then
      printf 'Pulse timing: hardware pulse is configured, but onboard audio is still loaded, so the display is using software pulses. Reboot the Pi.\n'
    else
      printf 'Pulse timing: hardware (Bonnet with the GPIO4-GPIO18 jumper).\n'
    fi
  elif [ "$mapping" = adafruit-hat ] || [ "$mapping" = adafruit-hat-pwm ]; then
    printf 'Pulse timing: software (unmodified Bonnet). After soldering the GPIO4-GPIO18 jumper, run: sh display-tuning.sh hardware-pulse --jumper-soldered\n'
  else
    printf 'Pulse timing: service mapping is "%s"; this script only switches Bonnet mappings.\n' "${mapping:-regular}"
  fi
}

reserve_core() {
  need_file "$CMDLINE"
  cores=${DESK_MATRIX_CORES:-$(nproc --all 2>/dev/null || printf 4)}
  if [ "$cores" -lt 4 ]; then
    printf 'This Pi has %s CPU core(s); reserving one needs four. Nothing was changed.\n' "$cores" >&2
    exit 1
  fi
  if [ "$(head -n 1 "$CMDLINE")" = "$(cmdline_without_core_args) $CORE_ARGS" ]; then
    printf 'The refresh core is already reserved in %s.\n' "$CMDLINE"
  else
    printf '%s %s\n' "$(cmdline_without_core_args)" "$CORE_ARGS" | replace_file "$CMDLINE"
    printf 'Reserved CPU core 3 for the display in %s (backup: %s.desk-matrix.bak).\n' "$CMDLINE" "$CMDLINE"
  fi
  printf 'Reboot the Pi to apply: sudo reboot\n'
}

release_core() {
  need_file "$CMDLINE"
  printf '%s\n' "$(cmdline_without_core_args)" | replace_file "$CMDLINE"
  printf 'Removed the reserved core from %s. Reboot the Pi to apply: sudo reboot\n' "$CMDLINE"
}

# Rewrite the Bonnet service override: $1 is the mapping, $2 is "software" or "hardware".
set_override() {
  if [ ! -f "$OVERRIDE" ] || [ -z "$(override_mapping)" ]; then
    printf 'No Bonnet service override found at %s.\nCreate it first as described under "Install" in README.md. Nothing was changed.\n' "$OVERRIDE" >&2
    exit 1
  fi
  case $(override_mapping) in
    adafruit-hat|adafruit-hat-pwm) ;;
    *) printf 'The service uses the "%s" mapping, not a Bonnet mapping. Nothing was changed.\n' "$(override_mapping)" >&2
       exit 1 ;;
  esac
  flag=
  if [ "$2" = software ]; then flag=' --software-pulse'; fi
  sed -E "/^ExecStart=./{
    s/ --software-pulse//g
    s/(--mapping[ =])adafruit-hat(-pwm)?/\\1$1/
    s/\$/$flag/
  }" "$OVERRIDE" | replace_file "$OVERRIDE"
  if [ -n "$SYSTEMCTL" ]; then $SUDO $SYSTEMCTL daemon-reload; fi
}

hardware_pulse() {
  if [ "${1:-}" != --jumper-soldered ]; then
    printf 'Hardware pulses need a wire soldered between GPIO4 and GPIO18 on the Bonnet.\nWithout it the panel stays dark or shows garbage in this mode.\nOnce it is soldered, run: sh display-tuning.sh hardware-pulse --jumper-soldered\n' >&2
    exit 2
  fi
  need_file "$CONFIG"
  set_override adafruit-hat-pwm hardware
  # The onboard audio driver owns the PWM hardware that times the pulses.
  if ! grep -q -E '^[[:space:]]*dtparam=audio=off' "$CONFIG"; then
    { sed -E 's/^([[:space:]]*)dtparam=audio=on/\1#dtparam=audio=on/' "$CONFIG"
      printf '\n# Desk Matrix: the matrix driver needs the PWM hardware that onboard audio uses.\ndtparam=audio=off\n'
    } | replace_file "$CONFIG"
  fi
  $SUDO mkdir -p "$(dirname "$BLACKLIST")"
  printf 'blacklist snd_bcm2835\n' | replace_file "$BLACKLIST"
  printf 'Hardware pulse timing is configured and onboard audio is switched off.\nReboot the Pi to apply: sudo reboot\nIf the panel misbehaves afterwards, run: sh display-tuning.sh software-pulse\n'
}

software_pulse() {
  set_override adafruit-hat software
  if [ -n "$SYSTEMCTL" ]; then $SUDO $SYSTEMCTL restart flightboard.service; fi
  printf 'Back to software pulse timing (works with or without the jumper). Onboard audio stays off.\n'
}

case "${1:-}" in
  status) [ "$#" -eq 1 ] || usage; status ;;
  reserve-core) [ "$#" -eq 1 ] || usage; reserve_core ;;
  release-core) [ "$#" -eq 1 ] || usage; release_core ;;
  hardware-pulse) [ "$#" -le 2 ] || usage; hardware_pulse "${2:-}" ;;
  software-pulse) [ "$#" -eq 1 ] || usage; software_pulse ;;
  *) usage ;;
esac

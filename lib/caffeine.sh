#!/usr/bin/env bash
set -euo pipefail

usage() {
  cat <<'EOF2'
Usage: caffeine [toggle|on|off|status]

  toggle  Switch between on and off (default).
  on      Stop idle locking, screen blanking and idle suspend.
  off     Restore normal behavior.
  status  Show whether it is on.

Manual locking, closing the lid and manual suspend are unaffected.
EOF2
}

unit=caffeine
systemctl=("$CAFFEINE_SYSTEMCTL" --user)

is_on() {
  "${systemctl[@]}" --quiet is-active "$unit"
}

restore() {
  idle-screen configure
  xautolock -enable || true
}

# Runs as the transient unit. Its lifetime is the switch: whatever ends it
# (off, logout, crash) also restores the X settings.
hold() {
  local inhibitor
  trap restore EXIT
  trap exit TERM INT
  xautolock -disable || true
  xset s off -dpms
  idle-screen cancel
  "$CAFFEINE_SYSTEMD_INHIBIT" --what=idle --mode=block --who=caffeine \
    --why="Caffeine is on" sleep infinity &
  inhibitor=$!
  wait "$inhibitor"
}

notify() {
  notify-send --app-name=caffeine --expire-time=2000 "Caffeine" "$1" || true
}

on() {
  if ! is_on; then
    "$CAFFEINE_SYSTEMD_RUN" --user --quiet --collect --unit="$unit" --property=PartOf=graphical-session.target "$0" hold
  fi
  notify "On: no locking, blanking or idle suspend"
}

off() {
  if is_on; then
    "${systemctl[@]}" stop "$unit"
  fi
  notify "Off"
}

if (( $# > 1 )); then
  usage >&2
  exit 2
fi

case "${1:-toggle}" in
  toggle) if is_on; then off; else on; fi ;;
  on) on ;;
  off) off ;;
  status) if is_on; then echo on; else echo off; fi ;;
  hold) hold ;;
  -h | --help | help) usage ;;
  *) usage >&2; exit 2 ;;
esac

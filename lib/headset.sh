#!/usr/bin/env bash
set -euo pipefail

usage() {
  cat <<'EOF'
Usage: headset [call|music|status]

  call    Select HSP/HFP mSBC before joining a call.
  music   Select A2DP (LDAC on the Sony WH-1000XM5).
  status  Show the current profile (default).

Connect the headset first. If multiple Bluetooth audio cards are connected,
set HEADSET_CARD to the desired card name shown by `pactl list short cards`.
EOF
}

if (( $# > 1 )); then
  usage >&2
  exit 2
fi

mode=${1:-status}
case "$mode" in
  call) profile=headset-head-unit ;;
  music) profile=a2dp-sink ;;
  status) profile= ;;
  -h|--help) usage; exit 0 ;;
  *) usage >&2; exit 2 ;;
esac

pactl_command=${HEADSET_PACTL:-pactl}
cards=$("$pactl_command" --format=json list cards | jq --arg card "${HEADSET_CARD:-}" '
  [.[] | select(.name | startswith("bluez_card."))
       | select($card == "" or .name == $card)]
')

case $(jq 'length' <<< "$cards") in
  0)
    printf 'No matching Bluetooth audio card found. Connect your headset first.\n' >&2
    exit 1
    ;;
  1) ;;
  *)
    printf 'Multiple Bluetooth audio cards found; set HEADSET_CARD to one of:\n' >&2
    jq -r '.[].name' <<< "$cards" >&2
    exit 1
    ;;
esac

card=$(jq -r '.[0].name' <<< "$cards")
description=$(jq -r '.[0].properties["device.description"] // .[0].name' <<< "$cards")

if [[ "$mode" == status ]]; then
  jq -r '.[0] | "\(.properties["device.description"] // .name): \(.active_profile)"' <<< "$cards"
  exit 0
fi

if ! jq -e --arg profile "$profile" '.[0].profiles[$profile].available == true' <<< "$cards" > /dev/null; then
  printf '%s: profile %s is unavailable.\n' "$description" "$profile" >&2
  exit 1
fi

"$pactl_command" set-card-profile "$card" "$profile"
printf '%s: %s (%s)\n' "$description" "$mode" "$profile"

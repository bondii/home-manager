#!/usr/bin/env bash
set -euo pipefail

# Overrides allow the regression harness to use isolated files. Production
# callers use the kernel interfaces and the shared root-owned lock below.
acpi=${WAKE_ACPI_FILE:-/proc/acpi/wakeup}
pci=${WAKE_PCI_ROOT:-/sys/bus/pci/devices}
lock=${WAKE_LOCK_FILE:-/run/lock/disable-acpi-wake-usbc.lock}

# /proc/acpi/wakeup toggles its input. Hold one lock across reading and writing
# so a power event concurrent with resume cannot toggle a source back on.
exec 9>"$lock"
flock -x 9

for controller in 0000:c6:00.0 0000:c6:00.3 0000:c6:00.4 0000:c6:00.5 0000:c6:00.6; do
  wakeup="$pci/$controller/power/wakeup"
  if [[ -e "$wakeup" ]]; then
    printf '%s\n' disabled > "$wakeup"
  fi
done

# ACPI wakeup is absent on some kernels. PCI suppression still applies there.
if [[ -r "$acpi" ]]; then
  for device in XHC0 XHC3 XHC4 NHI0 NHI1; do
    status=$(awk -v device="$device" '$1 == device { print $3 }' "$acpi")
    if [[ "$status" == '*enabled' ]]; then
      printf '%s\n' "$device" > "$acpi"
    fi
  done
fi

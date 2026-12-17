# ThinkPad NixOS and standalone Home Manager

The `nix-os` branch configures the AMD ThinkPad T16 Gen 4 on NixOS 26.11. The repository stays at `~/.config/home-manager`. Keep using the original branch for the Arch desktop during the transition.

| Flake output | Contents |
| --- | --- |
| `nixosConfigurations.ProgrammeringsPontus` | ThinkPad system with LightDM, X11/i3 and integrated Home Manager for `pontus` |
| `homeConfigurations."pontus@ssh-minimal"` | Standalone headless Home Manager with development tools and Neovim |

## Rollout

The [guided offline installer](docs/guided-installer.md) is a private development image with a [disposable VM test matrix](tests/installer/vm/README.md). Build the Arch CLI with `nix build --no-link .#install-thinkpad`, the image with `nix build --no-link .#thinkpad-installer` and the harness with `nix build --no-link .#installer-vm`. Complete release verification before physical use.

Start with the [installation runbook](docs/installation.md) and [boot recovery guide](docs/recovery.md). They cover the existing Windows and Arch installations, shared boot filesystems, the new encrypted volume and the first manual NixOS boot. The [migration inventory](docs/migration.md) maps the Arch packages and covers selective restoration. Use the [physical acceptance checklist](docs/acceptance.md) on the installed machine.

System and home state versions are 26.11 and 25.05 respectively. The desktop uses native Mesa. The compatibility commands `kitty-gl`, `picom-gl` and `imv-gl` launch the corresponding native applications. NixOS owns PAM, GNOME Keyring and portals. Home Manager owns the SSH agent, xss-lock and the desktop session configuration. The X session imports the actual display and authentication environment.

## Verify without activation

Use a Git checkout. Check free space and the dry-run estimates before fetching either closure. Allow additional room for local builds and normal system use.

```sh
nix flake check --no-build --no-update-lock-file
df -h /nix/store
nix build --dry-run --no-link .#nixosConfigurations.ProgrammeringsPontus.config.system.build.toplevel
nix build --dry-run --no-link '.#homeConfigurations.pontus@ssh-minimal.activationPackage'
```

With enough space, build and run the complete checks.

```sh
nix build --no-link .#nixosConfigurations.ProgrammeringsPontus.config.system.build.toplevel
nix build --no-link '.#homeConfigurations.pontus@ssh-minimal.activationPackage'
nix flake check --no-update-lock-file
```

The full checks also parse the generated i3 configuration and reject errors even if i3 exits successfully. CI evaluates the configurations and builds the lightweight checks. To run these locally in Bash or Zsh, use the following command.

```sh
nix build --no-link --no-update-lock-file .#checks.x86_64-linux.{features,formatting,lint,activation,locking,helpers,editor,wake,installer}
```

The activation check runs isolated hook bodies with a fake dry-run function. The wake tests use temporary PCI and ACPI data. No check switches the system, invokes a real lock, or suspends the laptop. Use `nix develop` for formatting and lint tools.

## Configuration layout

- `hosts/thinkpad/` holds hardware, filesystem identifiers, monitor profiles and desktop feature choices.
- `modules/nixos/` owns system services and boot policy. USB-C wake suppression runs at boot, on power changes and after sleep.
- `hosts/ssh-minimal/` uses the standalone factory in `lib/mkHome.nix`.
- `lib/homeModules.nix` registers shared definitions from `modules/home/`. Both hosts import `modules/home/work.nix` for the two manual, loopback-only Cloud SQL proxies.
- `lib/` also holds packaged helpers. The independent Nixvim and Worktrunk pins are recorded in `flake.lock`.

## Bluetooth headset profiles

The graphical profile installs `headset` for manual Bluetooth audio switching:

```sh
headset call    # HSP/HFP mSBC; run before joining Teams
headset music   # A2DP LDAC on the Sony WH-1000XM5
headset status  # Current profile; also the default with no argument
```

Zsh also provides the `hs` alias: `hs call`, `hs music`, and `hs status`.

Connect the headset before running the command. If multiple Bluetooth audio
cards are connected, prefix the command with
`HEADSET_CARD=bluez_card.AC_80_0A_37_34_1C` to select one.
WirePlumber disables automatic switching into the call profile. The helper uses the Nix-provided PulseAudio client against PipeWire.

## Caffeine

The graphical profile installs `caffeine` to pause automatic locking and
suspend, e.g. while watching a film:

```sh
caffeine         # toggle; also bound to Alt+Shift+x in i3
caffeine on
caffeine off
caffeine status
```

While on it disables the xautolock timer, X screen blanking/DPMS and holds a
logind `idle` inhibitor (logind's `IdleAction=suspend` is otherwise 90 min).
It runs as the transient user unit `caffeine.service`, so ending it (off,
logout) restores the configured timers. Manual lock (Alt+x) and manual suspend still work. Lid closure stays ignored on AC power, on battery and while docked.

## Screen idle timers

The graphical profile turns off the display after 10 minutes of inactivity and
locks after 15 minutes. Input during the five-minute grace period wakes the
display without a password and resets the idle timers. Manual locking uses a pixelated screenshot with a black fallback.
Suspend and hibernate pass the sleep inhibitor to i3lock and cap screenshot
preparation at two seconds before falling back to solid black.

`lib/idleScreen.nix` supplies the display and lock deadlines. Its `xss-lock`
notifier powers off the display only after the screen saver activates, then
checks X's idle time before forcing locking. Automatic DPMS timeouts are
disabled because they can otherwise cause immediate locking. The independent
15-minute `xautolock` timer remains as a fallback through the same `xss-lock`
process. Caffeine cancels any pending notifier without signalling the locker.
An unreadable idle clock requests immediate locking rather than silently
disabling it; unavailable DPMS does not prevent the lock deadline.

The login session's idle hint is set when locking starts. The host's separate
90-minute logind idle-suspend delay may therefore expire around 105 minutes
after the last input; the delay starts when logind considers the session idle.

## Nix `path:` guard

`modules/home/programs/nix.nix` installs `lib/nix-guard.sh` as `nix`, ahead of the
system nix on `PATH`. It refuses a `path:` flake reference that points into a
git work tree (`nix flake check path:.`), because that copies the whole
directory into the world-readable `/nix/store`, including `.git` and gitignored
files such as `.env`. Use `.` instead; `git add -N <file>` makes a new file
visible to it. `NIX_ALLOW_PATH_FLAKE=1` runs the command anyway, and
`/run/current-system/sw/bin/nix` bypasses the guard. It does not cover `builtins.getFlake`,
`path:` inputs inside a `flake.nix`, or a plain directory outside git.

## Feature flags
All flags default to **false** in `modules/home/core/options.nix`:
- `gui`, `dev`, `nixvim`, `fonts`, `stylix`, `laptop`.

Both existing presets set every flag explicitly. The desktop enables all six;
SSH enables `dev`, `nixvim`, and `stylix`. GUI development applications require
both `gui` and `dev`. Laptop display services require `gui` and `laptop`, while
its CLI security-key tools require only `laptop`. Disabling `nixvim` also disables
dependent editor aliases, and picker helpers.

Module overrides read and set `config.pontus.features`. For example:

```nix
extraModules = [ { pontus.features.fonts = false; } ];
```

That ordinary definition overrides the factory's `mkDefault`. The legacy
`features` special argument remains available as deprecated factory input data;
it does not reflect module overrides and must not control module behavior.

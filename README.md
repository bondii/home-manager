# Pontus Home Manager

Modular Home Manager configurations packaged as a Nix flake. It builds per‑user environments (not a NixOS system) and exposes named profiles you can switch to locally or over SSH.

## Why no configuration.nix?
`configuration.nix` is for NixOS system configs. This repo targets user‑level Home Manager via flakes, so profiles are applied with `home-manager switch --flake ...` rather than through NixOS.

## Project structure
- `flake.nix` — Declares inputs and publishes `homeConfigurations` by importing `hosts/` and the factory in `lib/`.
- `lib/mkHome.nix` — Factory that wires `nixpkgs` (with the nixGL overlay), imports module definitions, and supplies host defaults; accepts `extraModules`/`extraSpecialArgs`.
- `modules/` — Reusable modules:
  - `core/` options and cross‑cutting base config (enables HM, XDG, formatting tools).
  - `features/` opt‑in slices gated by `pontus.features.*` (e.g. `dev`, `gui`, `stylix`).
  - `programs/` tool integrations (git, zsh, ssh, nvim).
- `hosts/` — Explicit presets, Arch monitor profiles, and a shared work profile containing manually started Cloud SQL proxy services.
- `modules/programs/nvim/` — Neovim settings, keymaps, plugin, LSP, formatting, and runtime fragments, composed without reordering lists or Lua.
- `tests/` — Feature-boundary assertions and isolated activation, locking, and helper checks.
- `admin/acpi-wake/` — System administrator assets; never installed by Home Manager.

## How pieces relate
- `flake.nix` exposes `homeConfigurations`.
- `hosts/default.nix` defines named profiles using `mkHome`.
- `lib/mkHome.nix` composes `modules/*` and supplies `features` as `mkDefault` values for the options in `modules/core/options.nix`.
- Feature modules activate with `lib.mkIf config.pontus.features.<flag>`.

## Build, test, apply
- List standard outputs: `nix flake show`; list profile names: `nix eval .#homeConfigurations --apply builtins.attrNames`.
- Enter the pinned verification environment: `nix develop`.
- Format: `nix fmt`; lint: `nix develop -c statix check .` and `nix develop -c deadnix --fail .`.
- Evaluate both profiles and all assertions: `nix flake check --no-build --no-update-lock-file`.
- Build both profiles and all checks: `nix flake check --no-update-lock-file`.
- Build one profile without switching: `nix build --no-link '.#homeConfigurations.pontus@arch-desktop.activationPackage'` (or `pontus@ssh-minimal`).
- Preview a switch explicitly: `home-manager switch --flake '.#pontus@arch-desktop' --dry-run`.
- Apply explicitly: `home-manager switch --flake '.#pontus@arch-desktop'`.

CI evaluates both activation derivations and builds lightweight formatting, lint,
feature, activation, locking, helper, and editor checks. Full activation builds run
locally through `nix flake check`; CI does not download/build the entire desktop.
The custom activation tests execute only the selected hook bodies in a dry-run
harness, never the complete activation script against a live home.

## Available profiles
- `pontus` / `pontus@arch-desktop` — full graphical environment.
- `pontus@ssh-minimal` — headless/SSH‑friendly.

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
The tool uses Arch's `/usr/bin/pactl` and only changes the audio profile; it does
not reset Bluetooth or audio services. Manual switching avoids the failing
automatic LDAC-to-call transition observed on the Arch laptop. Keep WirePlumber
auto-switching disabled with:

```sh
wpctl settings --save bluetooth.autoswitch-to-headset-profile false
```

This setting is saved by WirePlumber separately from Home Manager. Replace
`false` with `true` to re-enable automatic switching.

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
logout) restores the configured timers. Manual lock (Alt+x), closing the lid and manual
suspend still work. The tool uses Arch's `/usr/bin/systemd-run` and
`systemd-inhibit`.

## Screen idle timers

The graphical profile turns off the display after 10 minutes of inactivity and
locks after 15 minutes. Input during the five-minute grace period wakes the
display without a password and resets the idle timers. Manual locking and
suspend still lock immediately.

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
after the last input; this configuration does not change the host's logind
settings.

## Nix `path:` guard

`modules/programs/nix.nix` installs `lib/nix-guard.sh` as `nix`, ahead of the
system nix on `PATH`. It refuses a `path:` flake reference that points into a
git work tree (`nix flake check path:.`), because that copies the whole
directory into the world-readable `/nix/store`, including `.git` and gitignored
files such as `.env`. Use `.` instead; `git add -N <file>` makes a new file
visible to it. `NIX_ALLOW_PATH_FLAKE=1` runs the command anyway, and
`/usr/bin/nix` bypasses the guard. It does not cover `builtins.getFlake`,
`path:` inputs inside a `flake.nix`, or a plain directory outside git.

## Feature flags
All flags default to **false** in `modules/core/options.nix`:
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

## Adding things
- New host/profile: add a `mkHome { … }` entry in `hosts/default.nix` and return it under a friendly name (e.g. `"pontus@ssh-minimal"`).
- New always‑on program: create `modules/programs/foo.nix`, then add it to `baseModules` in `lib/mkHome.nix`.
- New feature flag: declare it in `modules/core/options.nix`, implement `modules/features/foo.nix` guarded by `lib.mkIf config.pontus.features.foo`, and import its definition unconditionally in `lib/mkHome.nix`.
- Per‑host override: pass an inline module via `extraModules` in the host’s `mkHome` call.

See `AGENTS.md` for contributor guidelines and coding/testing conventions.

## Arch integration and rollout

The graphical host uses Mesa through Home Manager's
`targets.genericLinux.nixGL` integration. Kitty, Picom, and imv packages are
wrapped directly; `kitty-gl`, `picom-gl`, and `imv-gl` remain compatibility
forwarders. The pinned nixGL overlay's `system` compatibility attribute remains
until the upstream dependency stops requiring it.

Arch supplies `/usr/bin/systemctl`, `/usr/bin/i3lock`, its PAM configuration, and
the graphical session. Preserve those host dependencies. Manual and idle locks
use a pixelated screenshot, falling back to a solid-black background if
preparation fails or the image locker reports an error. Suspend attempts the
same image with a two-second preparation deadline, then uses solid black if
preparation fails or times out. The wrapper holds the sleep inhibitor during
preparation and passes it to i3lock; i3lock releases it when its window is
ready. If an image locker fails after launch, its inherited inhibitor may be
released before the solid fallback is ready. If `/usr/bin/i3lock` is unavailable
or fails, this configuration cannot guarantee that the screen is locked.
Automated tests use a fake locker; they do not validate PAM or actual suspend
behavior.

After choosing to switch the desktop profile, manually verify:

1. Kitty and imv launch through their normal commands and desktop launchers;
   compatibility commands still work and Picom renders normally.
2. The lock keybinding, idle locking, and suspend show the pixelated image,
   accept the correct password, and reject an incorrect password. Check that
   suspend locks before sleep and resumes to the locker. Also check that an
   unavailable screenshot tool falls back to solid black before suspend.
   For idle timing, check that the display powers off after 10 minutes, input
   before 15 minutes wakes it without authentication, and continued inactivity
   locks after 15 minutes. Check caffeine both before blanking and during the
   grace period, then confirm normal timers return when it is turned off.
3. Monitor hotplug selects the expected autorandr profile, and Neovim keymaps,
   completion, formatting, and project tools retain their behavior.

The ACPI workaround is a separate administrator responsibility. Existing
installed files remain untouched by Home Manager. See
[administrator instructions](admin/acpi-wake/README.md) for comparison, backup,
installation, and removal. General npm prefix support remains available, but
activation does not install npm software or access the network.

Keep `home.stateVersion` at its original compatibility value when updating
inputs. Nixvim intentionally retains its independently pinned Nixpkgs input.

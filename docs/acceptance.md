# Physical acceptance after installation

Complete this checklist on the ThinkPad T16 Gen 4 after following [installation.md](installation.md). Record the tested generation, date and observed failures. Build and regression results establish repository properties. Login, devices and sleep require these checks on the installed system. Keep a working Arch boot path, a separate backup and the installer available until acceptance is complete.

## Boot, storage and recovery

- [ ] Boot NixOS from the shared systemd-boot menu and enter the LUKS passphrase once. Confirm `/`, `/home`, `/nix`, `/var/log` and `/home/.snapshots` use the new NixOS storage with the intended subvolumes.
- [ ] Check `lsblk -f`, `findmnt` and `swapon --show`. Only the NixOS encrypted swap LV is active. Arch storage is absent from normal NixOS mounts.
- [ ] Confirm systemd-boot has a five-second timeout and editing disabled after the documented test-boot/default transition. Check free space on both boot filesystems and preserve Arch, Arch LTS, Arch debug and Windows entries.
- [ ] Fully shut down and separately boot Windows, Arch and NixOS. Verify the Windows BitLocker recovery key is available if requested. Never switch systems through an incomplete Windows shutdown.
- [ ] Boot a previous NixOS generation from the menu and review [recovery.md](recovery.md). Keep this result separate from later data restoration checks.

## Login and session services

- [ ] LightDM and Slick Greeter display a functional fallback before local branding is restored. Password login works for `pontus`, UID/GID are 1000, guest login is unavailable, Zsh starts and sudo accepts the intended password.
- [ ] Swedish locale, Swedish console and Europe/Stockholm time are correct. Verify both US and Swedish X11 layouts and Caps Lock switching.
- [ ] GNOME Keyring unlocks with login. A secret stored through `secret-tool` can be retrieved in the user session, and the Azure DevOps integration reads the restored PAT without printing it.
- [ ] Inspect user services and processes. There is one SSH agent, one keyring owner, one portal owner and one screen-locker owner. Logout stops graphical services and the next login supplies the new display environment.
- [ ] Desktop portals open file dialogs correctly from applications. Thunar mounts removable storage and opens archives through the configured archive manager.

## Displays, input and peripherals

- [ ] Internal display brightness and native AMD acceleration work. Inspect `glxinfo -B`, `vulkaninfo --summary` and `vainfo` and exercise actual video playback as well as command output.
- [ ] Test every available autorandr arrangement against `hosts/thinkpad/monitors.nix`. Dock, undock, reconnect Thunderbolt and allow for the monitor's initial link drop. Verify output positions, resolution, refresh rate and primary screen.
- [ ] Test natural touchpad scrolling, TrackPoint flat acceleration at 0.3 and scroll distance 50, and the SlimBlade Pro transformation matrix scaling 0.4.
- [ ] Dygma works in normal and bootloader mode, and Bazecor accesses it as the normal user. Test only the access needed for acceptance before attempting any firmware update.
- [ ] Bolt sees expected Thunderbolt devices. YubiKey/FIDO and PC/SC smartcard applications detect the key. Test actual authentication with a recoverable account or test credential.

## Networking, audio and printing

- [ ] Wi-Fi and Ethernet connect through NetworkManager. Confirm expected local development hostnames resolve on IPv4 and IPv6 and mDNS lookup works.
- [ ] Firewall is enabled and no unintended listening services are exposed. Inspect published Docker ports separately from host listeners.
- [ ] Tailscale and Mullvad are stopped after a fresh boot. Start each manually, check authentication and routing, then stop it. Confirm the daemon does not begin automatically at the next boot.
- [ ] Speakers, built-in microphone, headphone jack and volume controls work through PipeWire.
- [ ] Bluetooth stays powered according to the existing manual preference. Pair or restore the headset, play audio, and manually change headset profiles. Opening a microphone application does not automatically force the headset into its call profile.
- [ ] Follow the XP-970 setup in [migration.md](migration.md). Print normal text and a photo, test the required paper/tray/colour settings, and verify CUPS PDF output and ownership.

## Development and virtualization

- [ ] Neovim, plugins, language servers, formatters, Git, SSH, Zsh helpers, fzf, direnv and Worktrunk work in representative repositories, including repositories with local ignored environment files.
- [ ] Codex, Claude Code, OpenCode, Mise, mkcert and compiler/Python tooling run with locally restored authentication. Rebuild project environments and test any downloaded conventional Linux executable that needs nix-ld.
- [ ] The `kitty-gl`, `picom-gl` and `imv-gl` commands run their native applications. Firefox, Chrome and restored application profiles open correctly.
- [ ] Cloud SQL proxies stay stopped at login, start manually, bind only loopback on ports 1234/4321, and authenticate successfully. Stop them after the test.
- [ ] Docker, Compose and Buildx work as `pontus`. Confirm only intended registries are trusted and no insecure registry exception is active.
- [ ] Connect virt-manager to `qemu:///system`, run a test VM with KVM and UEFI, and check storage/network permissions. Validate a restored VM only after reviewing disk, NVRAM and vTPM paths.

## Locking, power and resume

Perform sleep tests with work saved and recoverable test data. Observe behavior directly and inspect the user/system journals after resume.

- [ ] At 10 minutes idle the display powers off. Input between 10 and 15 minutes wakes it without authentication. At 15 minutes the session is locked and requires the password.
- [ ] `Alt+x` gives an immediate pixelated lock. Password authentication succeeds through NixOS i3lock PAM, and an incorrect password is rejected.
- [ ] `Alt+Shift+x` enables caffeine, prevents the configured idle behavior, and disabling it restores idle behavior. Verify logout does not leave a stale session inhibitor.
- [ ] Suspend while unlocked. The session locks before sleep, then remains locked after resume. Repeat with screenshot capture unavailable to confirm the black fallback, and check that screenshot preparation meets its two-second deadline.
- [ ] Hibernate with recoverable test applications open. Confirm the resume device is the encrypted NixOS swap LV and the session returns locked with application state restored. Test both AC and battery conditions.
- [ ] Closing the lid on battery, AC and while docked follows the configured ignore behavior. Verify logind inactivity produces suspend after 90 minutes when no intended inhibitor is active.
- [ ] Inspect TLP settings on AC and battery across supported profiles. AMD panel brightness management remains disabled and there is no competing power-profile service.
- [ ] Inspect the five configured PCI controller wake states and ACPI sources `XHC0`, `XHC3`, `XHC4`, `NHI0`, `NHI1`. Unplug/replug USB-C power and repeat after resume. The selected sources remain disabled, unrelated wake sources remain unchanged, and power changes do not cause immediate unwanted wakeups.
- [ ] Confirm battery reporting, charging, brightness keys, fans/temperature and extended idle behavior are acceptable. Recheck a docked suspend/resume cycle with external monitors and peripherals attached.

## Maintenance and completion

- [ ] Firmware update discovery, time synchronization, periodic TRIM and Btrfs maintenance are configured. Firmware installation is a separate deliberate action.
- [ ] Snapper creates and cleans home timeline snapshots with limits 12 hourly, seven daily, four weekly and three monthly. Confirm it covers `/home` only and understand that these limits do not bound disk usage.
- [ ] Verify off-device backups and selective restored data. Record remaining compatibility gaps and their workarounds before relying on NixOS for daily work.
- [ ] Keep Arch and its snapshots intact until a separate decision authorizes removal. Retain the boot backups and recovery key after acceptance.

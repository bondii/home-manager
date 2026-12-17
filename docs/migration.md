# Migration inventory and personal data restoration

This inventory was captured with `pacman -Qqe` on 17 December 2026 on the ThinkPad T16 Gen 4. Every explicitly installed Arch package has a disposition below. Nix packages and modules have different dependency boundaries, so an entry may map to a system module or a package already supplied by Home Manager. The existing editor, shell, browser, themes, fonts, shortcuts and development tools remain shared Home Manager configuration. Codex, Claude Code, OpenCode, Mise, mkcert and compiler/build tools supplement that configuration.

Read [installation.md](installation.md) before installation and use [acceptance.md](acceptance.md) after first boot. This document describes later rollout actions. Repository evaluation cannot establish physical hardware parity.

## Explicit Arch package inventory

| Arch package | NixOS equivalent or disposition |
|---|---|
| `accountsservice` | NixOS AccountsService for graphical account metadata |
| `amd-ucode` | hardware.cpu.amd.updateMicrocode |
| `base` | NixOS base system, kernel and systemd modules |
| `base-devel` | gcc, gnumake, cmake, binutils and development shells |
| `bazecor` | Same-named Nix package or NixOS/Home Manager module |
| `bluez` | Same-named Nix package or NixOS/Home Manager module |
| `bluez-utils` | bluez tools, including bluetoothctl |
| `bolt` | Same-named Nix package or NixOS/Home Manager module |
| `brightnessctl` | Same-named Nix package or NixOS/Home Manager module |
| `btrfs-progs` | Same-named Nix package or NixOS/Home Manager module |
| `ccache` | Same-named Nix package or NixOS/Home Manager module |
| `ccid` | Same-named Nix package or NixOS/Home Manager module |
| `clang` | Same-named Nix package or NixOS/Home Manager module |
| `cups` | Same-named Nix package or NixOS/Home Manager module |
| `cups-pdf` | services.printing.cups-pdf, local pdf queue |
| `dmidecode` | Same-named Nix package or NixOS/Home Manager module |
| `dnsmasq` | libvirt-managed private network DNS/DHCP, no general system DNS/DHCP listener |
| `docker` | Same-named Nix package or NixOS/Home Manager module |
| `docker-buildx` | docker-buildx plugin |
| `docker-compose` | Same-named Nix package or NixOS/Home Manager module |
| `edk2-ovmf` | OVMF supplied through libvirt QEMU configuration |
| `efibootmgr` | efibootmgr for manual diagnosis and rollout only |
| `epson-inkjet-printer-escpr` | epson-escpr plus epson-escpr2 for the XP-970, restore the local queue below |
| `ethtool` | Same-named Nix package or NixOS/Home Manager module |
| `fd` | Same-named Nix package or NixOS/Home Manager module |
| `fuse2` | Retired. Nixpkgs 26.11 removed this end-of-life package. Package AppImages with appimageTools or extract them, assess remaining FUSE 2 applications individually |
| `fwupd` | Same-named Nix package or NixOS/Home Manager module |
| `fzf` | Same-named Nix package or NixOS/Home Manager module |
| `git` | Same-named Nix package or NixOS/Home Manager module |
| `gnome-keyring` | Same-named Nix package or NixOS/Home Manager module |
| `greetd` | Intentional omission. LightDM with Slick Greeter is the selected login owner |
| `greetd-tuigreet` | Intentional omission. LightDM with Slick Greeter is the selected login owner |
| `gsfonts` | urw-base35 fonts |
| `gvfs` | Same-named Nix package or NixOS/Home Manager module |
| `i3-wm` | i3 with existing Home Manager configuration |
| `i3lock` | Same-named Nix package or NixOS/Home Manager module |
| `iptables` | NixOS firewall and virtualization-managed rules |
| `kitty` | Same-named Nix package or NixOS/Home Manager module |
| `libfido2` | Same-named Nix package or NixOS/Home Manager module |
| `libnotify` | Same-named Nix package or NixOS/Home Manager module |
| `libva-utils` | Same-named Nix package or NixOS/Home Manager module |
| `libvirt` | Same-named Nix package or NixOS/Home Manager module |
| `lightdm` | Same-named Nix package or NixOS/Home Manager module |
| `lightdm-gtk-greeter` | Intentional omission. Slick Greeter owns the LightDM greeter |
| `lightdm-slick-greeter` | LightDM Slick Greeter module |
| `linux` | boot.kernelPackages = pkgs.linuxPackages_latest from stable 26.11 |
| `linux-firmware` | hardware.enableRedistributableFirmware |
| `linux-lts` | Intentional omission in NixOS. Existing Arch LTS boot entry and files remain available. NixOS kernel headers come through package development environments when needed |
| `linux-lts-headers` | Intentional omission in NixOS. Existing Arch LTS boot entry and files remain available. NixOS kernel headers come through package development environments when needed |
| `luarocks` | Lua 5.4 LuaRocks, use a per-project Lua environment |
| `man-db` | NixOS documentation and man-pages |
| `man-pages` | NixOS documentation and man-pages |
| `mesa` | Native AMDGPU and Mesa through hardware.graphics |
| `mise` | Same-named Nix package or NixOS/Home Manager module |
| `mkcert` | Same-named Nix package or NixOS/Home Manager module |
| `mullvad-vpn` | Mullvad daemon and GUI, manual daemon startup |
| `networkmanager` | NetworkManager module and nm-applet |
| `nix` | NixOS Nix daemon with Home Manager path: guard |
| `nodejs` | Same-named Nix package or NixOS/Home Manager module |
| `noto-fonts` | noto-fonts |
| `noto-fonts-cjk` | noto-fonts-cjk-sans |
| `noto-fonts-emoji` | noto-fonts-color-emoji |
| `npm` | npm bundled with nodejs, existing user prefix retained |
| `nss-mdns` | Avahi NSS mDNS integration |
| `openai-codex` | codex |
| `opencode` | Same-named Nix package or NixOS/Home Manager module |
| `pacman-contrib` | Retired with Arch package management. Use declarative Nix packages and flake updates |
| `pcsc-tools` | Same-named Nix package or NixOS/Home Manager module |
| `pipewire` | PipeWire module with ALSA, PulseAudio compatibility and WirePlumber |
| `pipewire-alsa` | PipeWire module with ALSA, PulseAudio compatibility and WirePlumber |
| `pipewire-pulse` | PipeWire module with ALSA, PulseAudio compatibility and WirePlumber |
| `postgresql-libs` | postgresql client and project-specific Nix library environments |
| `python-google-auth` | Python environment with google-auth, keyring and pip. Keep project dependencies in virtual environments |
| `python-keyring` | Python environment with google-auth, keyring and pip. Keep project dependencies in virtual environments |
| `python-pip` | Python environment with google-auth, keyring and pip. Keep project dependencies in virtual environments |
| `qemu-full` | libvirt QEMU/KVM, virt-manager and OVMF |
| `ripgrep` | Same-named Nix package or NixOS/Home Manager module |
| `rofi` | Same-named Nix package or NixOS/Home Manager module |
| `smartmontools` | Same-named Nix package or NixOS/Home Manager module |
| `snap-pac` | Retired pacman hooks. Home-only Snapper timelines and NixOS generations cover the configured scopes |
| `snapper` | Same-named Nix package or NixOS/Home Manager module |
| `starship` | Same-named Nix package or NixOS/Home Manager module |
| `stow` | Same-named Nix package or NixOS/Home Manager module |
| `tailscale` | Same-named Nix package or NixOS/Home Manager module |
| `thunar` | Same-named Nix package or NixOS/Home Manager module |
| `thunar-archive-plugin` | Thunar archive plugin with file-roller |
| `tlp` | TLP module with supported power-profile settings and radio support |
| `tlp-rdw` | TLP module with supported power-profile settings and radio support |
| `tree` | Same-named Nix package or NixOS/Home Manager module |
| `ttf-jetbrains-mono-nerd` | nerd-fonts.jetbrains-mono |
| `unzip` | Same-named Nix package or NixOS/Home Manager module |
| `vim` | Neovim and preserved vim shell alias |
| `virt-manager` | Same-named Nix package or NixOS/Home Manager module |
| `vulkan-radeon` | Native AMDGPU and Mesa through hardware.graphics |
| `vulkan-tools` | Same-named Nix package or NixOS/Home Manager module |
| `wireplumber` | PipeWire module with ALSA, PulseAudio compatibility and WirePlumber |
| `xclip` | Same-named Nix package or NixOS/Home Manager module |
| `xdg-utils` | Same-named Nix package or NixOS/Home Manager module |
| `xorg-server` | NixOS X11 server |
| `xorg-xinit` | LightDM starts X11. Standalone startx session is intentionally omitted |
| `xorg-xinput` | xinput |
| `xorg-xrandr` | xrandr, autorandr and xplugd hotplug integration |
| `xsel` | Same-named Nix package or NixOS/Home Manager module |
| `xterm` | Same-named Nix package or NixOS/Home Manager module |
| `yay` | Retired with Arch package management. Use declarative Nix packages and flake updates |
| `zathura` | Same-named Nix package or NixOS/Home Manager module |
| `zathura-pdf-mupdf` | Nixpkgs Zathura PDF support |
| `zsh` | Same-named Nix package or NixOS/Home Manager module |
| `zsh-autosuggestions` | Home Manager Zsh autosuggestion and syntaxHighlighting |
| `zsh-history-substring-search` | Home Manager programs.zsh.historySubstringSearch |
| `zsh-syntax-highlighting` | Home Manager Zsh autosuggestion and syntaxHighlighting |

## Development compatibility

Use `nix develop` and project-specific development shells for compilers, native libraries and headers. `nix-ld` provides compatibility for conventional downloaded Linux executables. It does not provide every library, make an arbitrary binary compatible, or replace project dependency declarations. Recreate Python virtual environments and Node modules against the NixOS runtime. Preserve lockfiles and rebuild generated outputs. Confirm tools installed by Mise execute correctly and add libraries to a project shell when required. FUSE 2 applications require individual assessment because the selected Nixpkgs release removed FUSE 2.

The `kitty-gl`, `picom-gl` and `imv-gl` commands remain available and run native applications. No nixGL wrapper is needed. The Nix `path:` guard still rejects store copies of entire Git working trees. Use ordinary Git-backed flake references and make new source files visible with `git add -N` when evaluating changes. Keep ignored data, disk images and credentials out of the store.

## Selective restoration

1. Record selected data sizes before copying. The new partition must hold 36 GiB swap, the built system and expected Nix store growth, selected home data, snapshots and free headroom. The target is at least 150 GiB released from Windows, preferably 200–300 GiB. Keep verified backups on another device. Do not copy all of the Arch home directory over Home Manager-managed files.
2. Restore personal documents and development repositories selectively, preserving file modes and verifying UID/GID 1000 ownership. Preserve uncommitted changes and ignored `.env`, `.envrc.local` and application data in encrypted backups. Rebuild local dependency folders. Restore Git repositories through Git-aware paths so ignored credentials never enter a flake source.
3. Restore SSH private keys into `~/.ssh`, using mode 0700 on the directory and 0600 on private keys. Restore known hosts, authorized keys if used, and cloud authentication state locally. Reauthenticate Google Cloud, Azure, container registries and coding tools where practical. Do not put credential files, password hashes, browser profiles, VPN state or private certificates in Nix expressions or Git.
4. Copy Firefox and Chrome profiles only while browsers are fully closed. Back up the fresh NixOS profiles first. Restore selected application settings separately, checking compatibility and paths. Leave generated desktop/session configuration under Home Manager control.
5. Restore the GNOME Keyring data locally from a protected backup while the session is logged out, or recreate secrets through the login session. Test unlocking through LightDM password login. The Azure DevOps shell integration reads its PAT with `secret-tool`. Recreate it interactively with `secret-tool store --label='Azure DevOps PAT' service azure-devops key AZURE_DEVOPS_EXT_PAT`. Never place the PAT on a command line or in the repository.
6. Restore mkcert's local CA files only from a protected backup if existing certificates must retain trust. Treat `rootCA-key.pem` as a private signing key. Run `mkcert -CAROOT` to locate the active directory, install trust using the supported local administrator/browser procedure, and verify browser trust. NixOS's declarative system trust store may require a local public CA declaration. Keep the CA private key outside that declaration and outside the store.
7. Restore the wallpaper to `~/pictures/wallpapers/default.jpg`. The desktop works with its fallback before restoration. For Slick Greeter branding, replace the fallback symlink itself (use `sudo install -m 0644` on a temporary sibling followed by `sudo mv -T` to the final name). Install public-readable copies at `/var/lib/greeter-branding/background.jpg` and `/var/lib/greeter-branding/logo.png` with traversable parent directories. The greeter fallback remains usable without them. Keep these artwork files outside Git and avoid store-backed file declarations.
8. Recreate containers from Compose definitions and restore database volumes from application-consistent exports. Stop source containers before any cold volume copy. Check engine versions, UID mappings, secrets and bind mounts before starting them. Docker group membership grants root-equivalent control.
9. Shut down VMs and export libvirt XML, storage pools, disk images, NVRAM and any vTPM state consistently. Restore them to chosen NixOS paths and update XML paths, ownership and UEFI firmware references. Never attach the same writable VM disk concurrently from Arch and NixOS. `virsh -c qemu:///system list --all` and virt-manager should show the same intended connection.
10. Restore Wi-Fi/VPN profiles locally or reauthenticate. NetworkManager system connections and daemon state require root ownership and restrictive permissions. Prefer fresh Tailscale and Mullvad login to blindly copying daemon state. Use complete shutdowns when switching operating systems.

## Manual services and network policy

Cloud SQL proxies stay bound to `127.0.0.1`, development on port 1234 and production on port 4321. Start only when needed with `systemctl --user start cloud-sql-proxy-dev` or `systemctl --user start cloud-sql-proxy-prod`. Inspect their journals and stop them after use. Authentication comes from locally restored cloud credentials.

Start VPNs explicitly with `sudo systemctl start tailscaled` or `sudo systemctl start mullvad-daemon`, then authenticate using the respective client. Stop them when finished. Do not enable them unless you deliberately change the approved manual-start policy. Verify Mullvad's own auto-connect preference after login because it controls connection behavior once the daemon is running.

The firewall allows UDP 5353 for Avahi discovery. Avahi publishing is disabled. Check Docker-published ports before starting workloads because container networking can expose ports through its own rules. Bind local development ports to loopback. Keep libvirt's DNS/DHCP inside its virtual networks. Printing and mDNS client integration do not require exposing remote administration services.

The insecure Docker registry exception is disabled. A deliberate local change could add the following NixOS setting, using your actual trusted LAN registry endpoint, followed by a reviewed rebuild. Keep it out of the default configuration.

```nix
virtualisation.docker.daemon.settings."insecure-registries" = [
  "registry.example.internal:5000"
];
```

This permits unencrypted or otherwise insecure registry traffic to that endpoint. Prefer a trusted registry certificate when possible.

## Epson XP-970 and PDF printing

The existing queue name is `EPSON_XP-970`. Its device URI could not be inspected during implementation because the Arch CUPS scheduler was stopped and its printer configuration was root-readable. Do not guess its network address or copy a URI containing credentials into Git.

After installation, discover the actual device and the installed driver through the local CUPS service.

```sh
lpinfo -v
lpinfo -m | grep -iE 'XP.?970|escpr'
```

The pinned ESC/P-R 2 package includes `epson-inkjet-printer-escpr2/Epson-XP-970_Series-epson-escpr2-en.ppd`. The original ESC/P-R package alone lacks the XP-970. Choose the exact device URI reported by `lpinfo -v` and the exact XP-970 model identifier reported by `lpinfo -m`. If discovery is empty, check the printer's IP address, connection and firmware without opening inbound firewall ports. Set shell variables interactively to those two verified values, then create the local queue.

```sh
read -r printerUri
read -r printerModel
sudo lpadmin -p EPSON_XP-970 -E -v "$printerUri" -m "$printerModel"
lpoptions -d EPSON_XP-970
lpstat -v
lpoptions -p EPSON_XP-970 -l
```

Restore paper size, trays, duplex and colour preferences from your recorded settings. Print a test page and a photo to confirm XP-970 behavior. Local queue creation intentionally keeps the machine-specific URI outside the repository. The CUPS PDF module supplies the `pdf` queue. Print a sample using `lp -d pdf document.pdf`, then inspect its output under `/var/spool/cups-pdf-pdf/users/pontus` unless the configured output path has been changed. Check output ownership and contents.

## Snapshots and ongoing space checks

Snapper covers `/home` only, with timeline cleanup retaining 12 hourly, seven daily, four weekly and three monthly snapshots. These are counts, not a byte quota. Large deleted or rewritten files may stay allocated while referenced by snapshots. Check `snapper -c home list`, `btrfs filesystem usage /home` and `df -h` regularly. Keep separate backups. NixOS generations cover system configuration changes, while home snapshots cover selected user data. Neither substitutes for an off-device backup, and the Arch snapshots remain separate.

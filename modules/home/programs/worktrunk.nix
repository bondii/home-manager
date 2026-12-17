{
  config,
  lib,
  pkgs,
  inputs,
  ...
}:
let
  cfg = config.pontus.features;
  worktrunk = inputs.worktrunk.packages.${pkgs.stdenv.hostPlatform.system}.default;
in
lib.mkIf cfg.dev {
  home.packages = [ worktrunk ];

  # Worktrees live under ~/opac/wt/<repo>/<branch>. New worktrees get the
  # developer's own env files from the main checkout: .env and .envrc.local,
  # .envrc where a repo ignores it rather than commits it, and the browser
  # test accounts (VesselCare-webapp's .env.browser and .env.browser.prod).
  # Only gitignored files are copied, so a committed .envrc is never dropped
  # into an older branch as an untracked file. direnv trusts ~/opac already.
  xdg.configFile."worktrunk/config.toml".text = ''
    worktree-path = "${config.home.homeDirectory}/opac/wt/{{ repo }}/{{ branch | sanitize }}"

    [pre-start]
    local-env = """
    for f in .env .envrc .envrc.local .env.browser .env.browser.prod; do
      if [ -f "{{ primary_worktree_path }}/$f" ] &&
        git -C "{{ primary_worktree_path }}" check-ignore -q "$f"; then
        cp -n "{{ primary_worktree_path }}/$f" "$f"
      fi
    done
    """

    # Claude Code keys chat history on the working directory. Point each new
    # worktree's history at the main checkout's, so /resume there lists both.
    # Pre-start so the link exists before a --execute'd claude session begins.
    claude-history = """
    enc() { printf '%s' "$1" | sed 's/[^A-Za-z0-9]/-/g'; }
    projects="$HOME/.claude/projects"
    main="$projects/$(enc "{{ primary_worktree_path }}")"
    wt="$projects/$(enc "{{ worktree_path }}")"
    if [ ! -e "$wt" ] && [ ! -L "$wt" ]; then
      mkdir -p "$main"
      ln -s "$main" "$wt"
    fi
    """
  '';

  programs.zsh.initContent = ''
    eval "$(${worktrunk}/bin/wt config shell init zsh)"
  '';
}

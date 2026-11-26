# Installed as `nix`, ahead of the system nix on PATH.
#
# Refuses a `path:` flake reference that points into a git work tree. Such a
# reference copies the whole directory into the world-readable /nix/store:
# .git, gitignored files such as .env, agent session logs, disk images. A plain
# `.` in a git repository copies tracked files only.
#
# Uses bash builtins only and adds nothing to PATH, so the real nix and
# everything it starts see the caller's environment unchanged.

if [ "${NIX_ALLOW_PATH_FLAKE:-}" != 1 ]; then
  for arg in "$@"; do
    case "$arg" in
      # What follows belongs to the program nix runs, not to nix.
      -- | -c | --command) break ;;
      path:*) ;;
      *) continue ;;
    esac

    dir=${arg#path:}
    dir=${dir%%[#?]*}
    dir=$(cd -- "${dir:-.}" 2>/dev/null && pwd -P) || continue

    probe=$dir
    while [ -n "$probe" ]; do
      if [ -e "$probe/.git" ]; then
        {
          printf "nix: refusing '%s': %s is inside the git work tree %s.\n" "$arg" "$dir" "$probe"
          printf '%s\n' \
            "A path: flake reference copies the whole directory into the world-readable" \
            "/nix/store, including .git and gitignored files such as .env." \
            "Use '.' or the plain directory instead: in a git repository that copies" \
            "tracked files only, and 'git add -N <file>' makes a new file visible." \
            "Set NIX_ALLOW_PATH_FLAKE=1 to run it anyway."
        } >&2
        exit 1
      fi
      probe=${probe%/*}
    done
  done
fi

# The real nix is the first `nix` on PATH that is not this script.
real=
IFS=: read -r -a path_dirs <<<"$PATH"
for path_dir in "${path_dirs[@]}"; do
  candidate=${path_dir:-.}/nix
  if [ -x "$candidate" ] && [ ! "$candidate" -ef "${BASH_SOURCE[0]}" ]; then
    real=$candidate
    break
  fi
done

if [ -z "$real" ]; then
  printf 'nix: the path: guard found no other nix on PATH.\n' >&2
  exit 127
fi

exec "$real" "$@"

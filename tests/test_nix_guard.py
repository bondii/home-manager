#!/usr/bin/env python3
"""Tests for the `nix` wrapper that refuses path: flake references.

The wrapper is passed as an absolute path. A fake nix later on PATH records
its arguments, so no real nix runs and nothing is copied to a store.
"""

import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


class NixGuardTests(unittest.TestCase):
    guard: Path

    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.temp = Path(self.temp_dir.name).resolve()
        self.fake_bin = self.temp / "bin"
        self.fake_bin.mkdir()
        self.seen = self.temp / "seen"
        fake = self.fake_bin / "nix"
        fake.write_text(
            "#!/bin/sh\n"
            'printf \'%s\\n\' "$@" > "$NIX_SEEN"\n'
            'printf \'%s\' "$PATH" > "$NIX_SEEN.path"\n'
            'exit "${FAKE_NIX_EXIT:-0}"\n'
        )
        fake.chmod(0o755)

        self.repo = self.temp / "repo"
        (self.repo / ".git").mkdir(parents=True)
        (self.repo / "sub dir").mkdir()
        self.worktree = self.temp / "worktree"
        self.worktree.mkdir()
        (self.worktree / ".git").write_text("gitdir: elsewhere\n")
        self.plain = self.temp / "plain"
        self.plain.mkdir()

        # The guard is reached through a symlink in a directory that comes
        # first on PATH, as ~/.nix-profile/bin/nix is.
        profile_bin = self.temp / "profile" / "bin"
        profile_bin.mkdir(parents=True)
        self.nix = profile_bin / "nix"
        self.nix.symlink_to(self.guard)
        self.path = f"{profile_bin}:{self.fake_bin}:{os.environ['PATH']}"

    def tearDown(self):
        self.temp_dir.cleanup()

    def run_guard(self, *args, cwd=None, **extra_env):
        env = {**os.environ, "PATH": self.path, "NIX_SEEN": str(self.seen)}
        env.pop("NIX_ALLOW_PATH_FLAKE", None)
        env.update(extra_env)
        return subprocess.run(
            [str(self.nix), *args],
            cwd=cwd or self.plain,
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )

    def passed_on(self):
        return self.seen.read_text().splitlines() if self.seen.exists() else None

    def assert_refused(self, result, reference):
        self.assertEqual(result.returncode, 1)
        self.assertIsNone(self.passed_on())
        self.assertIn(f"refusing '{reference}'", result.stderr)
        self.assertIn("NIX_ALLOW_PATH_FLAKE=1", result.stderr)

    def test_passes_arguments_exit_code_and_path_through(self):
        result = self.run_guard(
            "build", ".#thing", "--print-out-paths", cwd=self.repo, FAKE_NIX_EXIT="7"
        )
        self.assertEqual(result.returncode, 7)
        self.assertEqual(self.passed_on(), ["build", ".#thing", "--print-out-paths"])
        self.assertEqual(Path(f"{self.seen}.path").read_text(), self.path)

    def test_refuses_relative_reference_in_main_checkout(self):
        self.assert_refused(
            self.run_guard("flake", "check", "path:.", cwd=self.repo), "path:."
        )

    def test_refuses_reference_in_linked_worktree(self):
        self.assert_refused(
            self.run_guard("develop", "path:.", cwd=self.worktree), "path:."
        )

    def test_refuses_absolute_reference_with_attribute_and_query(self):
        for suffix in ("#homeConfigurations.me", "?dir=x#pkg", ""):
            reference = f"path:{self.repo}{suffix}"
            with self.subTest(reference=reference):
                self.assert_refused(self.run_guard("build", reference), reference)

    def test_refuses_subdirectory_of_work_tree(self):
        self.assert_refused(
            self.run_guard("build", "path:./sub dir#x", cwd=self.repo),
            "path:./sub dir#x",
        )

    def test_refuses_symlink_into_checkout_with_system_output(self):
        link = self.plain / "linked"
        link.symlink_to(self.repo / "sub dir", target_is_directory=True)
        reference = f"path:{link}#nixosConfigurations.ProgrammeringsPontus"
        self.assert_refused(self.run_guard("build", reference), reference)

    def test_refuses_override_input_into_work_tree(self):
        reference = f"path:{self.repo}"
        self.assert_refused(
            self.run_guard("build", ".#x", "--override-input", "dep", reference),
            reference,
        )

    def test_override_variable_runs_it_anyway(self):
        result = self.run_guard(
            "flake", "check", "path:.", cwd=self.repo, NIX_ALLOW_PATH_FLAKE="1"
        )
        self.assertEqual(result.returncode, 0)
        self.assertEqual(self.passed_on(), ["flake", "check", "path:."])

    def test_allows_reference_outside_any_work_tree(self):
        for reference in ("path:.", f"path:{self.plain}#x", "path:./missing"):
            with self.subTest(reference=reference):
                self.seen.unlink(missing_ok=True)
                result = self.run_guard("build", reference, cwd=self.plain)
                self.assertEqual(result.returncode, 0)
                self.assertEqual(self.passed_on(), ["build", reference])

    def test_ignores_arguments_meant_for_the_started_program(self):
        for separator in ("--", "-c", "--command"):
            with self.subTest(separator=separator):
                self.seen.unlink(missing_ok=True)
                args = ["develop", ".", separator, "tool", "path:."]
                result = self.run_guard(*args, cwd=self.repo)
                self.assertEqual(result.returncode, 0)
                self.assertEqual(self.passed_on(), args)

    def test_fails_loudly_without_another_nix(self):
        result = self.run_guard("--version", PATH=str(self.nix.parent))
        self.assertEqual(result.returncode, 127)
        self.assertIn("no other nix on PATH", result.stderr)


if __name__ == "__main__":
    NixGuardTests.guard = Path(sys.argv.pop(1)).resolve()
    unittest.main()

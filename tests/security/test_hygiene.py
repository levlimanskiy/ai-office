"""Repo hygiene (B6): `.env` is gitignored; the secrets scanner passes.

These guard against committing local credentials. The secrets scanner is the
same tripwire CI runs (scripts/check_no_secrets.py); running it here keeps the
guarantee in the test suite as well.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]


class TestEnvGitignored:
    def test_env_is_listed_in_gitignore(self):
        gitignore = (REPO / ".gitignore").read_text(encoding="utf-8")
        entries = [ln.strip() for ln in gitignore.splitlines() if ln.strip()]
        assert ".env" in entries, ".env must be explicitly listed in .gitignore"

    def test_git_check_ignore_reports_env(self):
        out = subprocess.run(
            ["git", "check-ignore", ".env"],
            capture_output=True, text=True, cwd=REPO,
        )
        assert out.returncode == 0, ".env must be gitignored"

    def test_env_is_not_tracked(self):
        out = subprocess.run(
            ["git", "ls-files", ".env"],
            capture_output=True, text=True, cwd=REPO,
        )
        assert out.stdout.strip() == "", ".env must not be tracked by git"


class TestSecretsScanner:
    def test_check_no_secrets_passes(self):
        out = subprocess.run(
            ["python", "scripts/check_no_secrets.py"],
            capture_output=True, text=True, cwd=REPO,
        )
        assert out.returncode == 0, (
            f"secrets scanner failed:\n{out.stdout}\n{out.stderr}"
        )

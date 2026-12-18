"""Tests for scripts/check_eval_leakage.py (B5).

The script is a standalone stdlib-only tool (not a package), so we load it by
file path. We test the pure helpers (normalize / hash / jaccard / severity)
and the end-to-end behavior (exit code + PASS/FAIL verdict) against the
committed eval sets and few-shot files.
"""

from __future__ import annotations

import importlib.util
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
SCRIPT = REPO / "scripts" / "check_eval_leakage.py"


def _load_module():
    spec = importlib.util.spec_from_file_location("check_eval_leakage", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


mod = _load_module()


class TestNormalize:
    def test_lowercase_and_strip_punctuation(self):
        # Punctuation is removed (not space-padded); case is folded.
        assert mod.normalize("Hello, World!") == "hello world"

    def test_collapses_whitespace(self):
        assert mod.normalize("a   b\t\nc") == "a b c"

    def test_deterministic(self):
        assert mod.normalize("X") == mod.normalize("x")


class TestHash:
    def test_deterministic(self):
        assert mod.hash_text("hello") == mod.hash_text("hello")

    def test_normalization_insensitive(self):
        # Punctuation / case / whitespace differences must not change the hash.
        assert mod.hash_text("Hello, World!") == mod.hash_text("hello   world")

    def test_different_texts_differ(self):
        assert mod.hash_text("a") != mod.hash_text("b")


class TestJaccard:
    def test_identical(self):
        assert mod.jaccard({"a", "b"}, {"a", "b"}) == 1.0

    def test_disjoint(self):
        assert mod.jaccard({"a"}, {"b"}) == 0.0

    def test_partial(self):
        # {a,b} ∩ {b,c} = {b}; union = {a,b,c} -> 1/3
        assert abs(mod.jaccard({"a", "b"}, {"b", "c"}) - 1 / 3) < 1e-9

    def test_empty(self):
        assert mod.jaccard(set(), {"a"}) == 0.0


class TestSeverity:
    def test_eval_vs_fewshot_is_fail(self):
        assert mod.severity_for(frozenset({"eval_v1", "fewshot"}), True) == "FAIL"
        assert mod.severity_for(frozenset({"eval_v2", "fewshot"}), True) == "FAIL"

    def test_dev_vs_fewshot_is_warn(self):
        assert mod.severity_for(frozenset({"dev_v1", "fewshot"}), True) == "WARN"

    def test_intentional_superset_is_info(self):
        assert mod.severity_for(frozenset({"eval_v1", "eval_v2"}), False) == "INFO"

    def test_intentional_subset_is_info(self):
        assert mod.severity_for(frozenset({"eval_v1", "handwritten"}), False) == "INFO"

    def test_unexpected_cross_set_is_warn(self):
        assert mod.severity_for(frozenset({"dev_v1", "eval_v1"}), False) == "WARN"


class TestEndToEnd:
    def test_current_repo_passes(self):
        """The committed sets have no eval<->fewshot contamination, so the
        script must exit 0 and print PASS."""
        proc = subprocess.run(
            [sys.executable, str(SCRIPT)],
            capture_output=True,
            text=True,
            cwd=REPO,
        )
        assert proc.returncode == 0, proc.stdout + proc.stderr
        assert "RESULT: PASS" in proc.stdout
        # The known dev<->fewshot pattern must be surfaced, not hidden.
        assert "dev_v1" in proc.stdout and "fewshot" in proc.stdout

"""Trivial smoke test so `make test` is green from P1 (PLAN.md P1 acceptance)."""


def test_packages_import():
    import app  # noqa: F401
    import pipeline  # noqa: F401

    assert True

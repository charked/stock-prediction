"""Smoke tests to verify the Python project setup."""

from stock_intel.main import get_system_summary


def test_get_system_summary() -> None:
    """Verify that get_system_summary returns expected keys and version."""
    summary = get_system_summary()
    assert summary["project"] == "stock_intel"
    assert summary["version"] == "0.1.0"
    assert len(summary["python_version"]) > 0

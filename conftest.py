"""Root pytest configuration keeping test runs independent of local .env."""

from __future__ import annotations

import os


def pytest_configure(config) -> None:
    """Default AI_MODE=scripted for tests unless explicitly overridden by a test."""
    os.environ.setdefault("AI_MODE", "scripted")

"""Reuse the application test fixtures only when running the perf suite."""
from tests.conftest import fast_hashers, world  # noqa: F401

import pytest

from app import resilience


@pytest.fixture(autouse=True)
def _closed_breakers():
    """Each test starts with every dependency breaker closed (a failure in one test must not leak into the next)."""
    for b in (resilience.DB, resilience.REDIS, resilience.RANKER):
        b.reset()
    yield
    for b in (resilience.DB, resilience.REDIS, resilience.RANKER):
        b.reset()

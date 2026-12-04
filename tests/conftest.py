import pytest

from app import llm, net, observe, sources


@pytest.fixture(autouse=True)
def fresh_network_state():
    """Breakers, counters, rate-limit buckets and the board cache are process-wide; start every test clean."""
    net.reset()
    llm.reset()
    sources._cache.clear()
    for b in observe.LIMITS.values():
        b.state.clear()
    yield
    net.reset()
    sources._cache.clear()

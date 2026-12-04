import os

import pytest

os.environ["INDEX_REFRESH"] = "0"      # tests never refresh the real index in the background

from app import llm, net, observe, sources


@pytest.fixture
def demo_index(monkeypatch, tmp_path):
    """A real job index built from the demo fixtures into a temp file: no network, no embeddings."""
    from app import config, jobindex
    from app.providers import DemoProvider
    monkeypatch.setattr(config, "GEMINI_API_KEY", "")
    monkeypatch.setattr(jobindex, "LOCAL_DB", tmp_path / "jobindex.db")
    monkeypatch.setattr(jobindex, "use_supabase", lambda: False)
    monkeypatch.setattr(jobindex, "store", lambda: jobindex.LocalStore(tmp_path / "jobindex.db"))
    demo = [dict(it, source="demo fixture") for it in DemoProvider().items]
    monkeypatch.setattr(jobindex, "_sources", lambda boards, client: [("demo fixture", lambda: demo)])
    monkeypatch.setattr(jobindex, "INDEX", jobindex.Index())
    jobindex.refresh(boards=[], embed_limit=0)
    return jobindex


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

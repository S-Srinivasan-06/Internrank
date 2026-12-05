"""The small-model client, with replies shaped like Gemma's (prose, code fences, thoughts, bad values)."""
import json

import httpx
import pytest

from app import config, expand, llm


def reply(text, thought=None):
    parts = ([{"text": thought, "thought": True}] if thought else []) + [{"text": text}]
    return httpx.Response(200, json={"candidates": [{"content": {"parts": parts}}]})


def client(handler):
    return httpx.Client(transport=httpx.MockTransport(handler))


@pytest.fixture(autouse=True)
def key(monkeypatch):
    monkeypatch.setattr(config, "GEMINI_API_KEY", "test-key")
    monkeypatch.setattr(config, "GEMINI_MODEL", "gemma-4-26b-a4b-it")


@pytest.mark.parametrize("text,expected", [
    ('{"a": 1}', {"a": 1}),
    ('```json\n{"a": 1}\n```', {"a": 1}),
    ('Sure! Here it is:\n```\n["x", "y"]\n```\nHope that helps.', ["x", "y"]),
    ('The answer is {"a": [1, 2]} as requested.', {"a": [1, 2]}),
    ("I can't help with that.", None),
    ("", None),
])
def test_extract_json_from_small_model_replies(text, expected):
    assert llm.extract_json(text) == expected


def test_calls_the_configured_gemma_model_with_the_key_in_a_header():
    seen = []
    def handler(req):
        seen.append(req)
        return reply('{"ok": true}')
    assert llm.generate_json("hi", client=client(handler)) == {"ok": True}
    assert seen[0].url.path == "/v1beta/models/gemma-4-26b-a4b-it:generateContent"
    assert seen[0].headers["x-goog-api-key"] == "test-key" and "test-key" not in str(seen[0].url)
    assert "responseMimeType" not in json.loads(seen[0].content)["generationConfig"]   # no JSON mode assumed


def test_thought_parts_are_ignored():
    assert llm.generate_json("q", client=client(lambda r: reply('{"x": 1}', thought="Let me think..."))) == {"x": 1}


def test_understand_returns_checked_keywords_and_filters():
    text = ('```json\n{"keywords": ["software engineering intern", "backend intern", "x"], '
            '"filters": {"work_mode": "remote", "country": "mars", "paid_only": true, "salary": 9}}\n```')
    u = expand.llm_understand("wfh sde, paid", client(lambda r: reply(text)))
    assert u["keywords"] == ["wfh sde, paid", "software engineering intern", "backend intern"]   # "x" too short
    assert u["filters"] == {"work_mode": "remote", "paid_only": True}             # bad value and unknown key dropped


def test_model_adds_filters_the_rules_missed_but_never_overrides_them():
    assert expand.search_filters("work from home ML", {"work_mode": "hybrid"}) == {"work_mode": "remote"}
    assert expand.search_filters("ML intern anywhere in europe", {"country": "outside_india"}) == \
        {"work_mode": "remote", "country": "outside_india"}
    assert expand.search_filters("data intern", {"role_type": "research"}) == {"role_type": "research"}


def test_unusable_reply_falls_back_to_rules():
    out = expand.expand("remote sde", client=client(lambda r: reply("Sorry, I cannot do that.")))
    assert out["source"] == "synonym_map" and llm.status()["bad_json"] == 1


def test_no_key_means_no_call(monkeypatch):
    monkeypatch.setattr(config, "GEMINI_API_KEY", "")
    calls = []
    out = expand.expand("remote sde", client=client(lambda r: calls.append(r) or reply("{}")))
    assert out["source"] == "synonym_map" and calls == []


def test_budget_caps_calls(monkeypatch):
    monkeypatch.setattr(config, "LLM_PER_MINUTE", 2)
    calls = []
    def handler(req):
        calls.append(req)
        return reply('{"ok": 1}')
    for i in range(6):
        llm.generate(f"question {i}", client=client(handler))
    # each Gemma model has its own quota: two calls each, then both are skipped for the last two questions
    assert len(calls) == 4 and llm.status()["skipped_over_budget"] == 6       # 2 main-only skips, then 2 + 2
    assert config.GEMINI_BACKUP_MODEL in str(calls[2].url) and llm.status()["calls_today_by_model"] == {
        config.GEMINI_MODEL: 2, config.GEMINI_BACKUP_MODEL: 2}


def test_quota_errors_fall_back_and_are_reported(monkeypatch):
    monkeypatch.setattr(llm.net.time, "sleep", lambda s: None)
    r = llm.generate("q", client=client(lambda req: httpx.Response(429, json={"error": {"message": "Resource exhausted"}})))
    assert r is None and "429" in llm.status()["last_error"] and "test-key" not in llm.status()["last_error"]


def test_city_does_not_let_model_infer_workplace_mode():
    assert expand.search_filters("backend intern in Bengaluru", {"work_mode": "onsite"}) == {"country": "india"}
    assert expand.search_filters("on site backend intern in Bengaluru", {"work_mode": "hybrid"}) == {
        "country": "india", "work_mode": "onsite"
    }


@pytest.mark.parametrize("keywords", ["backend intern", 10, {"backend intern": True}, [None]])
def test_wrong_keyword_shape_uses_fallback(keywords):
    from app import net

    body = json.dumps({"keywords": keywords, "filters": {"work_mode": ["remote"]}})
    out = expand.expand("backend intern", client=client(lambda req: reply(body)))
    assert out["source"] == "synonym_map"
    assert llm.status()["unusable_search_reply"] == 1
    assert llm.status()["bad_json"] == 0
    assert net.all_stats()[f"llm:{config.GEMINI_MODEL}"]["ok"] == 1


def test_non_scalar_and_truthy_non_boolean_model_filters_are_ignored():
    body = '{"keywords": ["backend intern"], "filters": {"work_mode": ["remote"], "paid_only": 1}}'
    out = expand.llm_understand("backend intern", client=client(lambda req: reply(body)))
    assert out["filters"] == {}


def test_http_503_attempts_count_separately_from_unusable_replies(monkeypatch):
    from app import net

    monkeypatch.setattr(llm.net.time, "sleep", lambda s: None)
    out = expand.expand("backend intern", client=client(lambda req: httpx.Response(503)))
    assert out["source"] == "synonym_map"
    assert net.all_stats()[f"llm:{config.GEMINI_MODEL}"]["http_503"] == 2       # main model, one retry
    assert net.all_stats()[f"llm:{config.GEMINI_BACKUP_MODEL}"]["http_503"] == 2  # then the backup, one retry
    assert llm.status()["failed"] == 2
    assert llm.status()["bad_json"] == 0
    assert llm.status()["unusable_search_reply"] == 0

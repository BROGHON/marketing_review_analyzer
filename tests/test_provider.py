import json
from functools import partial

import httpx
import pytest
from fastapi.testclient import TestClient

from app.main import app


@pytest.fixture
def provider(monkeypatch):
    monkeypatch.setenv("MRA_LLM_PROVIDER", "openai-compatible")
    monkeypatch.setenv("MRA_LLM_BASE_URL", "https://provider.test/v1")
    monkeypatch.setenv("MRA_LLM_API_KEY", "test-only")

    def install(handler):
        transport = httpx.MockTransport(handler)
        monkeypatch.setattr(httpx, "AsyncClient", partial(httpx.AsyncClient, transport=transport))

    return install


def analysis(review_id, summary):
    return {"id": review_id, "sentiment": "positive", "topic": "product", "urgency": "low",
            "requires_response": False, "summary": summary, "confidence": 0.8}


def reply(results):
    return httpx.Response(200, json={"choices": [{"message": {"content": json.dumps(results)}}]})


def test_reordered_response_is_matched_by_id(provider):
    provider(lambda request: reply([analysis(1, "second"), analysis(0, "first")]))
    response = TestClient(app).post("/analyze", json={"messages": [{"text": "A"}, {"text": "B"}]})
    assert response.status_code == 200
    assert [item["analysis"]["summary"] for item in response.json()["results"]] == ["first", "second"]


@pytest.mark.parametrize("bad_reply", [
    reply([analysis(0, "one"), analysis(0, "two")]), reply([]), reply([{}]),
    httpx.Response(503), httpx.Response(200, json={"choices": []}),
])
def test_invalid_provider_reply_leaves_no_reviews(provider, bad_reply):
    provider(lambda request: bad_reply)
    client = TestClient(app)
    response = client.post("/messages", json={"text": "A"})
    assert response.status_code == 502
    assert client.get("/reports/summary").json()["total_messages"] == 0


def test_timeout_in_second_chunk_rolls_back_whole_request(provider):
    calls = []
    def handler(request):
        calls.append(request)
        if len(calls) == 2:
            raise httpx.ReadTimeout("simulated")
        return reply([analysis(0, "first")])

    provider(handler)
    client = TestClient(app)
    response = client.post("/analyze", json={"messages": [{"text": "A"}, {"text": "B"}], "batch_size": 1})
    assert response.status_code == 504
    assert len(calls) == 2
    assert client.get("/reports/summary").json()["total_messages"] == 0

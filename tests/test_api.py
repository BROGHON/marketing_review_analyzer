import sqlite3
from contextlib import closing

import pytest
from fastapi.testclient import TestClient

from app.main import app


client = TestClient(app)


def test_health():
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"


def test_analyze_without_persistence():
    response = client.post("/analyze", json={
        "messages": [{"text": "Love the bag", "platform": "instagram"}],
        "persist": False,
    })
    assert response.status_code == 200
    payload = response.json()
    assert payload["analyzed"] == 1
    assert payload["results"][0]["analysis"]["sentiment"] == "positive"


def test_write_lookup_and_report_use_configured_database(tmp_path):
    text = "Configured database review"
    posted = client.post("/messages", json={"text": text})
    assert posted.status_code == 201
    message_id = posted.json()["id"]
    path = tmp_path / "configured.db"
    assert path.is_file()
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as conn:
        row = conn.execute(
            "SELECT m.text FROM messages m JOIN analyses a ON a.message_id=m.id WHERE m.id=?",
            (message_id,),
        ).fetchone()
    assert row == (text,)
    assert client.get(f"/messages/{message_id}").json() == posted.json()
    assert client.get("/reports/summary").json()["analyzed_messages"] == 1
    assert not (tmp_path / "fallback").exists()


@pytest.mark.parametrize(("filename", "content"), [
    ("bad.csv", b"text\n\xff"),
    ("bad.json", b"null"),
    ("bad.json", b"[null]"),
    ("bad.json", b'{"other": []}'),
    ("bad.csv", b'text\n"unterminated'),
])
def test_invalid_upload_returns_client_error(filename, content):
    result = client.post("/ingest/file", files={"file": (filename, content)})
    assert result.status_code == 422


def test_upload_rejects_invalid_batch_size():
    result = client.post("/ingest/file?batch_size=-1", files={"file": ("ok.csv", b"text\nHello")})
    assert result.status_code == 422


def test_uploaded_rows_are_persisted():
    result = client.post("/ingest/file", files={"file": ("ok.csv", b"comment,source\nGreat bag,shop")})
    assert result.status_code == 200
    assert result.json()["results"][0]["message"]["platform"] == "shop"
    assert client.get("/reports/summary").json()["total_messages"] == 1


def test_replay_keeps_id_and_conflicting_batch_rolls_back():
    original = {"platform": "store", "external_id": "r1", "text": "Great bag"}
    first = client.post("/messages", json=original).json()
    repeated = client.post("/messages", json=original).json()
    assert first["id"] == repeated["id"]
    assert first == repeated
    conflict = client.post("/analyze", json={"messages": [
        {"text": "Should roll back"}, {**original, "text": "Changed review"},
    ]})
    assert conflict.status_code == 409
    assert client.get("/reports/summary").json()["total_messages"] == 1


def test_successful_preview_never_inserts_messages():
    msg = {"messages": [{"text": "Late delivery"}, {"text": "Excellent bag"}]}
    for path, payload in [("/messages/batch", msg), ("/analyze", {**msg, "persist": False})]:
        response = client.post(path, json=payload)
        assert response.is_success
        assert [r["id"] for r in response.json()["results"]] == [None, None]
    assert client.get("/reports/summary").json()["total_messages"] == 0


def test_request_size_limits_with_and_without_content_length(monkeypatch):
    monkeypatch.setenv("MRA_MAX_REQUEST_BYTES", "64")
    assert client.post("/analyze", content=b"a" * 65).status_code == 413
    chunks = iter([b"a" * 32, b"b" * 33])
    assert client.post("/analyze", content=chunks).status_code == 413


def test_production_requires_authentication(monkeypatch):
    key = "test-only-credential" * 2
    monkeypatch.setenv("MRA_ENVIRONMENT", "production")
    monkeypatch.setenv("MRA_API_KEY", key)
    assert client.get("/health").status_code == 200
    for path in ("/reports/summary", "/messages/1"):
        assert client.get(path).status_code == 401
    assert client.post("/messages", json={"text": "Review"}).status_code == 401
    assert client.get("/reports/summary", headers={"X-API-Key": key}).status_code == 200


def test_concurrent_replay_inserts_once():
    from concurrent.futures import ThreadPoolExecutor

    review = {"text": "Delivery was great", "platform": "store", "external_id": "stable-id"}
    def post(_):
        return client.post("/messages", json=review)

    with ThreadPoolExecutor(max_workers=4) as pool:
        responses = list(pool.map(post, range(8)))
    assert all(r.status_code == 201 for r in responses)
    assert len({r.json()["id"] for r in responses}) == 1
    assert client.get("/reports/summary").json()["analyzed_messages"] == 1

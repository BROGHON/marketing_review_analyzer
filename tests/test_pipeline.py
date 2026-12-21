import asyncio
from pathlib import Path

import pytest

from app.config import Settings
from app.llm.client import LLMClient
from app.schemas import MessageInput
from app.services.analyzer import Analyzer
from app.services.database import Database
from app.services.ingestion import parse_csv, parse_json


def test_parse_csv_normalizes_aliases():
    messages = parse_csv("comment,source\n  delivery   is late ,Instagram\n")
    assert messages[0].text == "delivery is late"
    assert messages[0].platform == "instagram"


def test_parse_json_accepts_data_wrapper():
    messages = parse_json('{"data": [{"review": "Great product", "platform": "google"}]}')
    assert messages[0].text == "Great product"


def test_batch_analyzer_persists_and_reports(tmp_path: Path):
    db = Database(str(tmp_path / "test.db"))
    analyzer = Analyzer(db, LLMClient(Settings()))
    response = asyncio.run(analyzer.analyze([
        MessageInput(text="Love the product", platform="instagram"),
        MessageInput(text="Delivery is late and I need a refund", platform="google"),
    ], batch_size=1))
    assert response.analyzed == 2
    summary = db.summary()
    assert summary["total_messages"] == 2
    assert summary["analyzed_messages"] == 2
    assert summary["response_required"] == 1


def test_missing_message_returns_none(tmp_path: Path):
    assert Database(str(tmp_path / "test.db")).get_message(99) is None


@pytest.mark.parametrize("settings", [
    {"database_url": "postgresql://host/db"}, {"database_url": "sqlite:///:memory:"},
    {"llm_provider": "typo"}, {"environment": "production"}, {"batch_size": 0},
])
def test_invalid_configuration_is_rejected(settings):
    from pydantic import ValidationError

    with pytest.raises(ValidationError):
        Settings(**settings)


def test_analysis_write_failure_rolls_back_message(tmp_path, monkeypatch):
    import sqlite3

    db = Database(str(tmp_path / "rollback.db"))
    def fail_write(*args):
        raise sqlite3.OperationalError("simulated failure")

    monkeypatch.setattr(db, "_insert_analysis", fail_write)
    with pytest.raises(sqlite3.OperationalError):
        asyncio.run(Analyzer(db).analyze([MessageInput(text="Hello")]))
    assert db.summary()["total_messages"] == 0


def test_replay_preserves_legacy_duplicate_reviews(tmp_path):
    from app.services.database import ReviewConflict

    db = Database(str(tmp_path / "legacy.db"))
    review = MessageInput(text="Original", external_id="legacy")
    first = db.insert_message(review)
    second = db.insert_message(review)
    with pytest.raises(ReviewConflict):
        asyncio.run(Analyzer(db).analyze([review]))
    assert db.get_message(first).message == db.get_message(second).message == review
    assert db.summary()["total_messages"] == 2


def test_legacy_message_without_analysis_can_be_completed(tmp_path):
    db = Database(str(tmp_path / "legacy.db"))
    review = MessageInput(text="Original", external_id="legacy")
    original_id = db.insert_message(review)
    result = asyncio.run(Analyzer(db).analyze([review]))
    assert result.results[0].id == original_id
    assert db.summary()["analyzed_messages"] == db.summary()["total_messages"] == 1


def test_import_keeps_numeric_external_id_zero():
    messages = parse_json('[{"id": 0, "text": "Original"}]')
    assert messages[0].external_id == "0"

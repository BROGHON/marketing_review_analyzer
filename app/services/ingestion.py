import csv
import io
import json
from datetime import datetime
from typing import Any, Iterable

from app.config import get_settings
from app.schemas import MessageInput
from app.utils.text import normalize_text


def normalize_record(record: dict[str, Any]) -> MessageInput:
    if not isinstance(record, dict):
        raise ValueError("Each review must be an object")
    text = record.get("text") or record.get("message") or record.get("comment") or record.get("review")
    if not text or not isinstance(text, str):
        raise ValueError("Record must contain one of: text, message, comment, review")
    created_at = record.get("created_at") or record.get("date") or record.get("timestamp")
    if isinstance(created_at, str) and created_at:
        created_at = datetime.fromisoformat(created_at.replace("Z", "+00:00"))
    external_id = record.get("external_id")
    if external_id is None or external_id == "":
        external_id = record.get("id")
    if type(external_id) is int:
        external_id = str(external_id)
    platform = record.get("platform") or record.get("source") or "unknown"
    if not isinstance(platform, str):
        raise ValueError("Platform must be text")
    return MessageInput(
        text=normalize_text(text, get_settings().max_text_length),
        platform=platform.lower(),
        created_at=created_at,
        author_id=record.get("author_id") or record.get("customer_id") or record.get("author"),
        external_id=external_id,
    )


def normalize_records(records: Iterable[dict[str, Any]]) -> list[MessageInput]:
    messages = []
    for row in records:
        if len(messages) == 10000:
            raise ValueError("An upload can contain at most 10000 reviews")
        messages.append(normalize_record(row))
    if not messages:
        raise ValueError("The file must contain at least one review")
    return messages


def parse_csv(content: str) -> list[MessageInput]:
    return normalize_records(csv.DictReader(io.StringIO(content), strict=True))


def parse_json(content: str) -> list[MessageInput]:
    payload = json.loads(content)
    records = payload.get("messages", payload.get("data")) if isinstance(payload, dict) else payload
    if not isinstance(records, list):
        raise ValueError("JSON must be an array or an object containing messages/data")
    return normalize_records(records)

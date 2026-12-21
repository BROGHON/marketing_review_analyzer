from __future__ import annotations

import sqlite3
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from app.config import ROOT_DIR, get_settings
from app.schemas import AnalysisResult, MessageAnalysis, MessageInput


class ReviewConflict(ValueError):
    """An external identifier cannot unambiguously identify this review."""


class Database:
    def __init__(self, path: str | None = None):
        self.path = path or str(ROOT_DIR / "data" / "marketing_reviews.db")
        Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        self.init_schema()

    def connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.path)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        return conn

    def init_schema(self) -> None:
        with closing(self.connect()) as conn:
            conn.executescript("""
            CREATE TABLE IF NOT EXISTS messages (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                platform TEXT NOT NULL,
                text TEXT NOT NULL,
                created_at TEXT,
                author_id TEXT,
                external_id TEXT,
                inserted_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS analyses (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                message_id INTEGER NOT NULL UNIQUE REFERENCES messages(id),
                sentiment TEXT NOT NULL,
                topic TEXT NOT NULL,
                urgency TEXT NOT NULL,
                requires_response INTEGER NOT NULL,
                summary TEXT NOT NULL,
                confidence REAL NOT NULL,
                analyzed_at TEXT NOT NULL,
                model TEXT
            );
            CREATE INDEX IF NOT EXISTS idx_messages_platform ON messages(platform);
            CREATE INDEX IF NOT EXISTS idx_messages_external ON messages(platform, external_id)
                WHERE external_id IS NOT NULL;
            CREATE INDEX IF NOT EXISTS idx_analyses_sentiment ON analyses(sentiment);
            CREATE INDEX IF NOT EXISTS idx_analyses_topic ON analyses(topic);
            """)

    def insert_message(self, message: MessageInput) -> int:
        with closing(self.connect()) as conn, conn:
            return self._insert_message(conn, message)

    @staticmethod
    def _insert_message(conn: sqlite3.Connection, message: MessageInput) -> int:
        cur = conn.execute(
            "INSERT INTO messages(platform,text,created_at,author_id,external_id,inserted_at) VALUES (?,?,?,?,?,?)",
            (message.platform, message.text, message.created_at.isoformat() if message.created_at else None,
             message.author_id, message.external_id, datetime.now(timezone.utc).isoformat()),
        )
        return int(cur.lastrowid)

    def insert_analysis(self, message_id: int, analysis: AnalysisResult) -> None:
        with closing(self.connect()) as conn, conn:
            self._insert_analysis(conn, message_id, analysis, datetime.now(timezone.utc))

    @staticmethod
    def _insert_analysis(conn: sqlite3.Connection, message_id: int, analysis: AnalysisResult, analyzed_at: datetime) -> None:
        conn.execute(
            """INSERT INTO analyses(message_id,sentiment,topic,urgency,requires_response,summary,confidence,analyzed_at,model)
               VALUES(?,?,?,?,?,?,?,?,?)
               ON CONFLICT(message_id) DO UPDATE SET sentiment=excluded.sentiment, topic=excluded.topic,
               urgency=excluded.urgency, requires_response=excluded.requires_response, summary=excluded.summary,
               confidence=excluded.confidence, analyzed_at=excluded.analyzed_at, model=excluded.model""",
            (message_id, analysis.sentiment, analysis.topic, analysis.urgency, int(analysis.requires_response),
             analysis.summary, analysis.confidence, analyzed_at.isoformat(), analysis.model),
        )

    def save_batch(self, results: list[MessageAnalysis]) -> None:
        # A write lock makes the identity lookup and insert safe across concurrent requests.
        saved = []
        with closing(self.connect()) as conn, conn:
            conn.execute("BEGIN IMMEDIATE")
            for result in results:
                if result.analysis is None or result.analyzed_at is None:
                    raise ValueError("A saved review must have an analysis and timestamp")
                message = result.message
                existing = self._find_external(conn, message) if message.external_id else None
                if existing and existing.analysis is not None:
                    saved.append(existing)
                    continue
                message_id = existing.id if existing else self._insert_message(conn, message)
                self._insert_analysis(conn, message_id, result.analysis, result.analyzed_at)
                saved.append(result.model_copy(update={"id": message_id}))
        results[:] = saved

    def _find_external(self, conn: sqlite3.Connection, message: MessageInput) -> MessageAnalysis | None:
        rows = conn.execute(
            "SELECT id FROM messages WHERE platform=? AND external_id=? LIMIT 2",
            (message.platform, message.external_id),
        ).fetchall()
        if not rows:
            return None
        if len(rows) > 1:
            raise ReviewConflict("Multiple stored reviews use this platform and external ID")
        existing = self._get_message(conn, rows[0]["id"])
        if existing.message != message:
            raise ReviewConflict("This platform and external ID already identify different review data")
        return existing

    def get_message(self, message_id: int) -> MessageAnalysis | None:
        if not 0 < message_id <= 2**63 - 1:
            return None
        with closing(self.connect()) as conn:
            return self._get_message(conn, message_id)

    @staticmethod
    def _get_message(conn: sqlite3.Connection, message_id: int) -> MessageAnalysis | None:
        row = conn.execute("""SELECT m.*, a.sentiment, a.topic, a.urgency, a.requires_response,
                a.summary, a.confidence, a.analyzed_at, a.model FROM messages m LEFT JOIN analyses a ON m.id=a.message_id
                WHERE m.id=?""", (message_id,)).fetchone()
        if not row:
            return None
        message = MessageInput(text=row["text"], platform=row["platform"], created_at=row["created_at"],
                               author_id=row["author_id"], external_id=row["external_id"])
        analysis = None if row["sentiment"] is None else AnalysisResult(
            sentiment=row["sentiment"], topic=row["topic"], urgency=row["urgency"],
            requires_response=bool(row["requires_response"]), summary=row["summary"],
            confidence=row["confidence"], model=row["model"])
        return MessageAnalysis(id=row["id"], message=message, analysis=analysis,
                               analyzed_at=row["analyzed_at"])

    def summary(self) -> dict[str, Any]:
        with closing(self.connect()) as conn:
            conn.execute("BEGIN")
            total = conn.execute("SELECT COUNT(*) FROM messages").fetchone()[0]
            analyzed = conn.execute("SELECT COUNT(*) FROM analyses").fetchone()[0]
            sentiments = {r["sentiment"]: r["n"] for r in conn.execute("SELECT sentiment, COUNT(*) n FROM analyses GROUP BY sentiment")}
            urgency = {r["urgency"]: r["n"] for r in conn.execute("SELECT urgency, COUNT(*) n FROM analyses GROUP BY urgency")}
            topics = [{"topic": r["topic"], "count": r["n"]} for r in conn.execute("SELECT topic, COUNT(*) n FROM analyses GROUP BY topic ORDER BY n DESC LIMIT 10")]
            response_required = conn.execute("SELECT COUNT(*) FROM analyses WHERE requires_response=1").fetchone()[0]
        percentages = {key: round(value / analyzed * 100, 1) for key, value in sentiments.items()} if analyzed else {}
        return {"total_messages": total, "analyzed_messages": analyzed, "sentiment_distribution": sentiments,
                "sentiment_percentages": percentages, "urgency_distribution": urgency,
                "top_topics": topics, "response_required": response_required}


def get_db() -> Database:
    return Database(get_settings().database_url.removeprefix("sqlite:///"))

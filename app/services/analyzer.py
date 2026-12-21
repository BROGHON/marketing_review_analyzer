from __future__ import annotations

from asyncio import to_thread
from datetime import datetime, timezone

from app.config import get_settings
from app.llm.client import LLMClient, ProviderError
from app.schemas import BatchAnalyzeResponse, MessageAnalysis, MessageInput
from app.services.database import Database


class Analyzer:
    def __init__(self, db: Database, client: LLMClient | None = None):
        self.db = db
        self.client = client or LLMClient(get_settings())

    async def analyze(self, messages: list[MessageInput], batch_size: int | None = None, persist: bool = True) -> BatchAnalyzeResponse:
        size = get_settings().batch_size if batch_size is None else batch_size
        if not 1 <= size <= 500:
            raise ValueError("batch_size must be between 1 and 500")
        results: list[MessageAnalysis] = []
        for start in range(0, len(messages), size):
            chunk = messages[start:start + size]
            analyses = await self.client.analyze_messages(chunk)
            if len(analyses) != len(chunk):
                raise ProviderError("Classification provider returned an unexpected result count")
            for message, analysis in zip(chunk, analyses):
                results.append(MessageAnalysis(message=message, analysis=analysis,
                                               analyzed_at=datetime.now(timezone.utc)))
        if persist:
            await to_thread(self.db.save_batch, results)
        return BatchAnalyzeResponse(total=len(messages), analyzed=len(results), results=results)

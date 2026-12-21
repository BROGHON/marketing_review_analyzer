from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field, field_validator


Sentiment = Literal["positive", "neutral", "negative"]
Urgency = Literal["low", "medium", "high"]


class MessageInput(BaseModel):
    text: str = Field(min_length=1, max_length=4000)
    platform: str = Field(default="unknown", min_length=1, max_length=50)
    created_at: datetime | None = None
    author_id: str | None = Field(default=None, max_length=255)
    external_id: str | None = Field(default=None, max_length=255)

    @field_validator("text")
    @classmethod
    def clean_text(cls, value: str) -> str:
        value = " ".join(value.split())
        if not value:
            raise ValueError("text cannot be empty")
        return value


class AnalysisResult(BaseModel):
    sentiment: Sentiment
    topic: str
    urgency: Urgency
    requires_response: bool
    summary: str
    confidence: float = Field(ge=0, le=1)
    model: str | None = None


class MessageAnalysis(BaseModel):
    id: int | None = None
    message: MessageInput
    analysis: AnalysisResult | None = None
    analyzed_at: datetime | None = None


class BatchMessageInput(BaseModel):
    messages: list[MessageInput] = Field(min_length=1, max_length=10000)


class BatchAnalyzeRequest(BatchMessageInput):
    batch_size: int | None = Field(default=None, ge=1, le=500)
    persist: bool = True


class BatchAnalyzeResponse(BaseModel):
    total: int
    analyzed: int
    results: list[MessageAnalysis]


class SummaryReport(BaseModel):
    total_messages: int
    analyzed_messages: int
    sentiment_distribution: dict[str, int]
    sentiment_percentages: dict[str, float]
    urgency_distribution: dict[str, int]
    top_topics: list[dict[str, int | str]]
    response_required: int


class HealthResponse(BaseModel):
    status: str
    provider: str
    model: str

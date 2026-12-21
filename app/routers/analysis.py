import csv
from typing import Annotated

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile

from app.config import get_settings
from app.schemas import BatchAnalyzeRequest, BatchAnalyzeResponse, BatchMessageInput, MessageAnalysis, MessageInput, SummaryReport
from app.services.analyzer import Analyzer
from app.services.database import get_db
from app.services.ingestion import parse_csv, parse_json

router = APIRouter()


def get_analyzer() -> Analyzer:
    return Analyzer(get_db())


AnalyzerDependency = Annotated[Analyzer, Depends(get_analyzer)]


@router.post("/messages", response_model=MessageAnalysis, status_code=201)
async def create_message(message: MessageInput, analyzer: AnalyzerDependency) -> MessageAnalysis:
    result = await analyzer.analyze([message], persist=True)
    return result.results[0]


@router.post("/messages/batch", response_model=BatchAnalyzeResponse, status_code=201)
async def create_messages(request: BatchMessageInput, analyzer: AnalyzerDependency) -> BatchAnalyzeResponse:
    return await analyzer.analyze(request.messages, persist=False)


@router.post("/analyze", response_model=BatchAnalyzeResponse)
async def analyze(request: BatchAnalyzeRequest, analyzer: AnalyzerDependency) -> BatchAnalyzeResponse:
    return await analyzer.analyze(request.messages, request.batch_size, request.persist)


@router.post("/ingest/file", response_model=BatchAnalyzeResponse)
async def ingest_file(
    analyzer: AnalyzerDependency, file: UploadFile = File(...),
    batch_size: Annotated[int | None, Query(ge=1, le=500)] = None,
) -> BatchAnalyzeResponse:
    try:
        content = (await file.read()).decode("utf-8-sig")
        messages = parse_json(content) if file.filename and file.filename.lower().endswith(".json") else parse_csv(content)
    except (UnicodeDecodeError, RecursionError) as exc:
        raise HTTPException(status_code=422, detail="Expected a UTF-8 CSV or JSON review file") from exc
    except (ValueError, csv.Error) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return await analyzer.analyze(messages, batch_size=batch_size, persist=True)


@router.get("/messages/{message_id}", response_model=MessageAnalysis)
def get_message(message_id: int) -> MessageAnalysis:
    result = get_db().get_message(message_id)
    if result is None:
        raise HTTPException(status_code=404, detail="Message not found")
    return result


@router.get("/reports/summary", response_model=SummaryReport)
def get_summary() -> SummaryReport:
    return SummaryReport(**get_db().summary())


@router.get("/health")
def health() -> dict[str, str]:
    settings = get_settings()
    return {"status": "ok", "provider": settings.llm_provider, "model": settings.llm_model}

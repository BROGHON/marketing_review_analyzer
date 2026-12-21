# Marketing Review Analyzer

A first-version ingestion and batch-analysis system for comments, DMs, and reviews. It accepts normalized messages or CSV/JSON exports, analyzes them in configurable batches, persists results in SQLite, and exposes summaries through FastAPI.

## Quick start

```bash
cd marketing_review_analyzer
python3 -m venv .venv
source .venv/bin/activate
pip install -e .
uvicorn app.main:app --reload
```

Open `http://127.0.0.1:8000/docs` for interactive API documentation.

The default provider is a deterministic rule-based mock, so the project runs without API keys. To use an OpenAI-compatible provider, create `.env`:

```env
MRA_LLM_PROVIDER=openai-compatible
MRA_LLM_API_KEY=your-key
MRA_LLM_BASE_URL=https://api.example.com/v1
MRA_LLM_MODEL=your-model
MRA_BATCH_SIZE=50
```

## Try the sample CSV

```bash
curl -X POST http://127.0.0.1:8000/ingest/file \
  -F file=@data/raw/sample_comments.csv
curl http://127.0.0.1:8000/reports/summary
```

## API surface

| Method | Endpoint | Purpose |
|---|---|---|
| GET | `/health` | Process liveness and configured provider/model names |
| POST | `/messages` | Analyze and persist one message |
| POST | `/messages/batch` | Analyze a batch without persistence |
| POST | `/analyze` | Analyze a batch with configurable batch size and persistence |
| POST | `/ingest/file` | Ingest CSV or JSON and persist analyses |
| GET | `/messages/{id}` | Retrieve a stored message and analysis |
| GET | `/reports/summary` | Sentiment, urgency, topic, and response summary |

## Input formats

CSV columns can include `text` (or `message`, `comment`, `review`), `platform` (or `source`), `created_at` (or `date`, `timestamp`), `author_id` (or `customer_id`, `author`), and `external_id` (or `id`). JSON accepts an array or `{ "messages": [...] }` / `{ "data": [...] }`.

## Architecture

`ingestion → normalization → configurable batch processor → provider abstraction → structured Pydantic output → SQLite → FastAPI reports`.

The LLM client is isolated from the analyzer, and the analyzer is isolated from HTTP. This allows a future scheduled worker, CLI, LangGraph node, or alternate provider to reuse the same pipeline.

## Development

```bash
python -m pip install -e ".[test]"
python -m pytest -q
```

The SQLite database is created automatically at `data/marketing_reviews.db` and is ignored by Git.

## Single-team production deployment

This service uses a shared API key and a single team's SQLite database. All holders of the key can read and write that team's reviews. The default development configuration is for loopback use.

1. Install the project into a dedicated Python 3.11+ environment with `python -m pip install .`.
2. Set `MRA_ENVIRONMENT=production` and provision `MRA_API_KEY` in the service's secret store. Use a randomly generated secret of at least 32 characters. Send it as the `X-API-Key` header on all requests except `GET /health`. Production startup rejects a missing or short key.
3. Set `MRA_DATABASE_URL` to a persistent SQLite file on local disk, for example `sqlite:////var/lib/marketing/reviews.db` on Linux or `sqlite:///C:/MarketingData/reviews.db` on Windows. Give the service account write access to the directory. When upgrading, select the file containing your existing reviews and take a SQLite backup first. Changing the setting selects another file. Existing rows stay in their original file.
4. Start `python -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --workers 1 --limit-concurrency 32` behind a TLS reverse proxy. Set request timeouts, rate limits and a body limit at the proxy. Run the process under a service manager. The application also caps each POST at 8 MiB by default, including multipart overhead (`MRA_MAX_REQUEST_BYTES`), and accepts up to 10,000 reviews per request.
5. Check liveness with `GET /health`, then use an authenticated `GET /reports/summary` to check storage access. Verify classification with a synthetic `POST /analyze` with `persist=false`. Use the intended provider for this check. The default `mock` classifier uses keyword rules. For a remote provider, configure its model ID, HTTPS URL and credentials as shown above. Review text is sent to that provider. Validate its labels on representative reviews before using them to prioritize customer requests.

### Failure and retry behavior

A persisted request saves all reviews and analyses in one database transaction. Upload validation errors return 422, bodies above the configured limit return 413, and provider failures return 502 or 504. Competing SQLite writers that exhaust the lock timeout receive 503. A failed provider call or database transaction leaves zero new rows from that request.

For replayable imports supply a stable `external_id` and `platform`. An identical review with that identity returns the stored ID and analysis. Conflicting content or ambiguous historic duplicates return 409. Records without an external ID get a new ID on each successful submission, so replay after a lost response can duplicate them. A replay can still incur a classification call. Legacy rows remain readable by ID.

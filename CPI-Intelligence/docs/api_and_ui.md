# Gate 8 — FastAPI Backend & React UI

## 1. FastAPI Endpoints (`/api/v1`)

| Method & Path | Purpose |
|---|---|
| `POST /api/v1/query` | Natural-language CPI query via the 5-role workflow (`VALID`, `NEEDS_CLARIFICATION`, `NO_DATA`, `INVALID_RESULT`, `TOOL_ERROR`, `UNSUPPORTED_REQUEST`) |
| `GET /api/v1/cpi` | Paginated, sorted, and filtered CPI observations |
| `GET /api/v1/cpi/trends` | Chronological time-series trends (`INDEX_VALUE`, `INFLATION_RATE`, or `BOTH` with explicit units) |
| `GET /api/v1/cpi/compare` | Compare across `period`, `geography`, `sector`, or `category` with unit-safe deltas & partial comparison flags |
| `GET /api/v1/metadata` | Live database geographies, sectors, `220` categories, measures, periods, and `10` source datasets |
| `GET /api/v1/health` | Distinguishes primary PostgreSQL availability from optional Neo4j and Ollama status |

OpenAPI interactive docs are served at `/docs` and `/openapi.json`.

## 2. React + TypeScript UI (`frontend/`)

Responsive 6-page statistical dashboard (`Overview`, `Ask CPI`, `Explore Data`, `Trends`, `Compare`, `About Data`) built with Vite, Tailwind CSS, and Recharts. Internal engineering terms are hidden from end-user views.

## 3. Run & Test Commands (Windows PowerShell)

```powershell
# Start Backend API (from CPI-Intelligence/)
uvicorn backend.main:app --reload --port 8000

# Start Frontend Dev Server (from CPI-Intelligence/frontend/)
npm run dev

# Run Tests
pytest tests/test_api.py -v
cd frontend ; npm test ; npm run build
```

# DevTrace

DevTrace is an incremental, security-conscious CI/CD failure investigation backend. Milestone 1 accepts raw pipeline logs and performs deterministic, explainable analysis before any future AI reasoning is introduced.

## What is implemented

- FastAPI service with health, readiness, and log-analysis endpoints.
- Deterministic detection for dependency, test, build, Docker, network, and permission failures.
- Evidence containing exact source line numbers and redacted log excerpts.
- Conservative probable-cause statements and bounded confidence scores.
- Secret redaction before logs are analyzed or returned.
- A default-deny tool-permission policy with human approval required for write/destructive actions.
- Unit and API tests.

## Quick start

Requires Python 3.11 or newer.

```bash
python -m venv .venv
.venv\\Scripts\\Activate.ps1
pip install -r requirements.txt
$env:PYTHONPATH = "src"
uvicorn devtrace.main:app --reload
```

Open `http://127.0.0.1:8000/docs` for the interactive OpenAPI UI.

## API example

```bash
curl -X POST http://127.0.0.1:8000/api/v1/analyze-logs \
  -H "Content-Type: application/json" \
  -d '{"logs":"Installing dependencies\\nERROR: Could not find a version that satisfies the requirement unknown-lib"}'
```

The API deliberately returns only redacted excerpts, never the full submitted log. See [docs/milestone-1.md](docs/milestone-1.md) for the response contract, confidence limitations, and future scope.

## Test

```bash
$env:PYTHONPATH = "src"
pytest
```

## Container

```bash
docker build -t devtrace .
docker run --rm -p 8000:8000 devtrace
```

## Deliberately deferred

LangGraph agents, LLM reasoning, MCP integrations, RAG, GitHub integration, PostgreSQL, Redis, background workers, and OpenTelemetry are not implemented in this milestone. The current service should not be described as production ready.


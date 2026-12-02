# DevTrace

DevTrace is an incremental, security-conscious CI/CD failure investigation backend. Milestone 1 accepts raw pipeline logs and performs deterministic, explainable analysis before any future AI reasoning is introduced.

## What is implemented

- FastAPI service with health, readiness, and log-analysis endpoints.
- Deterministic detection for dependency, test, build, Docker, network, and permission failures.
- Evidence containing exact source line numbers and redacted log excerpts.
- Conservative probable-cause statements and bounded confidence scores.
- Secret redaction before logs are analyzed or returned.
- A default-deny tool-permission policy with human approval required for write/destructive actions.
- Read-only GitHub REST integration for repositories, workflow runs, and failed-run log analysis.
- A separate read-only MCP server exposing the same GitHub, deterministic-analysis, and investigation services.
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

## GitHub Actions integration

Create a **fine-grained personal access token** restricted to the repositories DevTrace should inspect. Grant only **Metadata: Read** and **Actions: Read** permissions. Store it in your local environment; never commit it:

```powershell
$env:DEVTRACE_GITHUB_TOKEN = "your-token"
```

Alternatively, copy `.env.example` to a local `.env` file and load it through your development environment. DevTrace does not load `.env` files itself and never returns the token.

Read-only endpoints:

- `GET /api/v1/github/repositories`
- `GET /api/v1/github/repositories/{owner}/{repo}/workflow-runs?status=failure`
- `GET /api/v1/github/repositories/{owner}/{repo}/workflow-runs/{run_id}/analysis`

The analysis endpoint verifies the selected run concluded with `failure`, downloads its GitHub-provided log archive, removes credentials before evidence extraction, and returns the existing deterministic analysis format. See [docs/milestone-2.md](docs/milestone-2.md) for limitations and error behavior.

## AI investigation (optional)

`POST /api/v1/investigate-logs` adds an evidence-grounded LangGraph investigation without changing `POST /api/v1/analyze-logs`. It always returns the deterministic baseline. Gemini is optional: when disabled, unconfigured, unavailable, timed out, or invalid, the endpoint returns a deterministic fallback report.

```powershell
$env:DEVTRACE_AI_ENABLED = "true"
$env:GEMINI_API_KEY = "your-key"
$env:DEVTRACE_GEMINI_MODEL = "gemini-2.5-flash"
```

Only redacted and context-bounded evidence is sent to Gemini. See [docs/milestone-3.md](docs/milestone-3.md) for the graph, evidence-verification rules, and limitations.

## MCP server (Milestone 4)

DevTrace also exposes five read-only tools to MCP-compatible clients: repository and workflow-run listing, failed-run log retrieval, deterministic log analysis, and evidence-grounded failed-workflow investigation. The MCP server is separate from FastAPI and reuses the existing services; it does not add shell, filesystem, arbitrary HTTP, GitHub write, or credential-management tools.

For a local client, use the secure stdio default:

```json
{
  "mcpServers": {
    "devtrace": {
      "command": "C:\\path\\to\\DevTrace\\.venv\\Scripts\\python.exe",
      "args": ["-m", "devtrace.mcp_server"],
      "env": {
        "DEVTRACE_GITHUB_TOKEN": "set-this-in-your-client-secret-store"
      }
    }
  }
}
```

For localhost-only Streamable HTTP development, set `DEVTRACE_MCP_TRANSPORT=streamable-http` and run `python -m devtrace.mcp_server`; it listens at `http://127.0.0.1:8001/mcp` by default. See [docs/milestone-4.md](docs/milestone-4.md) for tool schemas, configuration, security controls, and transport limitations.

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

RAG, PostgreSQL, Redis, background workers, and application-level observability are not implemented in this milestone. The current service should not be described as production ready.


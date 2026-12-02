# Milestone 4: MCP server integration

## Scope and architecture

Milestone 4 adds a separate, read-only Model Context Protocol (MCP) server using the official Python MCP SDK. It intentionally does not mount MCP on the FastAPI application: `devtrace.main:app` remains the independent HTTP API, while `python -m devtrace.mcp_server` starts the MCP process.

The adapter is deliberately thin:

```text
MCP client
  -> DevTraceMCPTools (strict input validation + read-only policy)
  -> GitHubIntegrationService / LogAnalyzer / InvestigationService
  -> existing GitHub REST client, deterministic analyzer, LangGraph graph, optional Gemini provider
```

`GitHubIntegrationService` continues to enforce that a workflow run has conclusion `failure` before downloading its archive. ZIP validation, redirect header stripping, request timeouts, secret redaction, deterministic evidence extraction, LangGraph citation checks, and optional-provider fallback are reused rather than reimplemented.

## Available tools

All results have either `{ "ok": true, "result": ... }` or a safe `{ "ok": false, "error": { "code", "message" } }` shape. Provider response bodies, exception details, tokens, and archive URLs are not included in errors.

| Tool | Typed inputs | Result |
| --- | --- | --- |
| `list_repositories` | `page: int = 1` (1–10,000), `per_page: int = 30` (1–100) | A bounded page from the configured token's accessible repositories. |
| `list_workflow_runs` | `owner`, `repo` (GitHub identifier format), optional validated status, bounded pagination | Workflow metadata for a selected repository. |
| `fetch_failed_workflow_logs` | `owner`, `repo`, `run_id: positive int` | Failed-run metadata, redacted filenames, and a redacted log excerpt capped at 12,000 characters. |
| `analyze_ci_logs` | `logs: str`, nonblank and at most 1 MB | Existing deterministic analysis response. |
| `investigate_failed_workflow` | `owner`, `repo`, `run_id: positive int` | Existing LangGraph investigation response, including the deterministic baseline and optional verified AI hypotheses. |

All repository and run identifiers are revalidated inside the handler. Invalid inputs never reach a service or provider. The externally generated MCP schema reflects the typed function signatures, while the handler applies stricter bounds and validation before calling DevTrace services.

## Local setup

Install the project dependencies, including the official `mcp` SDK:

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
$env:PYTHONPATH = "src"
$env:DEVTRACE_GITHUB_TOKEN = "your-fine-grained-read-only-token"
```

The GitHub token must be a fine-grained token scoped to selected repositories with **Metadata: Read** and **Actions: Read** only. Gemini remains optional; set `DEVTRACE_AI_ENABLED=true` and `GEMINI_API_KEY` only if optional AI investigation is desired.

### Stdio (recommended for local clients)

```powershell
python -m devtrace.mcp_server
```

Example generic client configuration (use the client’s secret store rather than committing a token):

```json
{
  "mcpServers": {
    "devtrace": {
      "command": "C:\\absolute\\path\\to\\.venv\\Scripts\\python.exe",
      "args": ["-m", "devtrace.mcp_server"],
      "env": { "DEVTRACE_GITHUB_TOKEN": "provided-by-client-secret-store" }
    }
  }
}
```

### Streamable HTTP (localhost development only)

```powershell
$env:DEVTRACE_MCP_TRANSPORT = "streamable-http"
$env:DEVTRACE_MCP_HOST = "127.0.0.1"
$env:DEVTRACE_MCP_PORT = "8001"
python -m devtrace.mcp_server
```

The endpoint is `http://127.0.0.1:8001/mcp`. The entry point accepts only `127.0.0.1`, `localhost`, or `::1` as `DEVTRACE_MCP_HOST`; the SDK’s default local host protections remain enabled. The server uses stateless JSON responses and caps MCP request bodies at 1.1 MB. It does not implement application authentication, TLS termination, OAuth, rate limiting, an external hostname allowlist, or a production reverse-proxy deployment. Do not expose this mode on a network without designing and testing those controls.

## Security model

- The existing default-deny `ToolPermissionPolicy` explicitly allowlists only the five MCP tool names as `READ`; the MCP server exposes no write or destructive GitHub operation.
- Unknown tool names are denied. The server has no shell execution, arbitrary filesystem access, arbitrary HTTP request, or GitHub write capability.
- GitHub and Gemini credentials are read only from environment variables and are never serialized, logged by DevTrace, or returned in output.
- GitHub calls remain GET-only. The existing client strips `Authorization` before following GitHub’s temporary log-download redirect and intentionally maps errors to safe public messages.
- The archive safety limits and path traversal checks from Milestone 2 are reused. Exposed log output is redacted and capped at 12,000 characters; direct log analysis remains capped at 1 MB.
- AI investigation sends only redacted, context-bounded evidence to Gemini and retains hypotheses only after citation/category verification. Missing credentials, provider failures, timeouts, or malformed provider output fall back to deterministic analysis.

## Testing

```powershell
$env:PYTHONPATH = "src"
python -m pytest -q
python -m compileall -q src
```

The MCP tests use service doubles and mock-like provider behavior; they do not require a GitHub token, Gemini key, or network connection. They cover tool registration, service delegation, strict validation, policy denial, failed-run gating, redaction before optional AI invocation, provider fallback, and safe GitHub errors. One test invokes `analyze_ci_logs` through the official SDK's in-process client. Existing API tests continue to exercise FastAPI compatibility.

## Limitations

- No external stdio or Streamable HTTP MCP client, live GitHub request, or live Gemini request was exercised in this milestone. The official SDK's in-process client was tested.
- The server is intentionally stateless and has no persistent authorization, tenancy, audit-log, rate-limit, or production deployment layer.
- `fetch_failed_workflow_logs` returns a bounded excerpt, not an unbounded archive or full raw log.
- GitHub token permissions are constrained by documentation and client behavior; they should also be enforced by the token configuration itself.

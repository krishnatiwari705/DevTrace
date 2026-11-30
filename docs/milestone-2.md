# Milestone 2: GitHub Actions integration

## Read-only request flow

1. The API request is validated for bounded pagination and safe repository/run identifiers.
2. `GitHubIntegrationService` obtains `DEVTRACE_GITHUB_TOKEN` from the process environment.
3. `GitHubClient` makes only GitHub REST `GET` requests for repositories, workflow runs, a selected run, and its logs.
4. The selected run must have `conclusion: failure`; successful or incomplete runs return HTTP 409 and are not downloaded.
5. GitHub's log endpoint redirects to a temporary HTTPS download URL. DevTrace removes the Authorization header before following that redirect.
6. ZIP log text is bounded, combined with source file labels, redacted, and analyzed by the existing deterministic `LogAnalyzer`.

No token, raw full log, upstream response body, or GitHub permission object is returned by the API.

## Environment setup

For local development, create a fine-grained GitHub personal access token with access only to selected repositories and these read-only permissions:

- **Metadata: Read** — repository listing metadata.
- **Actions: Read** — workflow runs and logs.

Set `DEVTRACE_GITHUB_TOKEN` in the process environment. `.env`, `.env.*`, and virtual-environment folders are ignored by Git; `.env.example` contains no secret and is safe to commit.

For production, inject the same value through the deployment platform's secret manager rather than a file. The configuration boundary is intentionally small so a later GitHub App installation-token provider can replace a personal token without changing API routes or analysis behavior.

## Endpoints and errors

- `GET /api/v1/github/repositories?page=1&per_page=30`
- `GET /api/v1/github/repositories/{owner}/{repo}/workflow-runs?status=failure`
- `GET /api/v1/github/repositories/{owner}/{repo}/workflow-runs/{run_id}/analysis`

Missing local configuration returns 503. Invalid owner, repository, pagination, or run ID values return FastAPI validation errors (422). GitHub authentication failures return 401, permission failures 403, rate limiting 429, and unavailable resources/logs 404. Logs above the current 1 MB uncompressed analysis limit return 413.

## Limitations

GitHub logs can expire or be unavailable. This release supports only completed runs whose conclusion is `failure`, only the first page requested by the caller, and ZIP archives whose extracted text fits the existing 1 MB analyzer safety bound. Evidence line numbers refer to DevTrace's combined archive text, which includes a one-line file label before each log file. Secret redaction is best-effort and does not guarantee recognition of every possible credential representation.

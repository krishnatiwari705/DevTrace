# Milestone 1 design

## Analysis flow

1. FastAPI validates that `logs` is a non-empty string no larger than 1,000,000 characters.
2. The redactor replaces common token, credential, and private-key patterns while preserving line breaks.
3. The deterministic engine numbers the redacted lines and evaluates narrowly scoped failure patterns.
4. Findings contain only redacted evidence excerpts, exact line numbers, a probable cause, and a confidence score.

The implementation never sends logs to a model and does not execute tools. Its tool policy is a reusable policy boundary for a later integration layer.

## Confidence and limitations

Confidence is a bounded heuristic derived from the number of matching deterministic signals. It indicates pattern support, not proof of root cause. A log may contain downstream symptoms, incomplete output, or failures not covered by the rules. Findings therefore use the term **probable** and avoid claims of certainty.

## Endpoint contract

`POST /api/v1/analyze-logs`

```json
{
  "logs": "line one\nERROR: Could not find a version that satisfies the requirement demo-package"
}
```

The response provides `line_count`, a list of `findings`, and whether secrets were redacted. Every `evidence` item has its original one-based `line_number`. The full raw log is intentionally omitted from the response.

## Security boundary

Redaction is defense in depth, not a guarantee against every secret format. Supported formats include Basic and Bearer authorization values, Cookie and Set-Cookie values, PEM/SSH private keys, AWS access-key IDs and labeled secret/session values, GitHub tokens, Google API keys, and common Slack, Stripe, npm, GitLab, PyPI, and OpenAI token formats. The API and `LogAnalyzer` both enforce a 1,000,000-character input limit. `ToolPermissionPolicy` denies unknown tools and permits write or destructive tools only when a caller supplies explicit human approval. A future tool executor must enforce this policy immediately before every tool action.


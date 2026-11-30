# Milestone 3: LangGraph AI investigation

## Scope

Milestone 3 adds an optional, evidence-grounded AI investigation path. It does not change the deterministic analysis endpoint and does not add GitHub write operations, MCP tools, RAG, persistence, or autonomous shell/tool execution.

## Graph architecture

`InvestigationService` compiles a LangGraph `StateGraph` with this flow:

```text
prepare_evidence → deterministic_analysis → classify_failure → select_context
                                                              ├─ provider available → ai_investigation → verify_evidence → END
                                                              └─ unavailable        → finalize_fallback → END
```

- **prepare_evidence** receives an already-redacted log, numbers it, and preserves original line positions.
- **deterministic_analysis** reuses `LogAnalyzer`; its findings remain in every final response.
- **classify_failure** derives supported categories and relevant evidence lines strictly from deterministic findings.
- **select_context** selects evidence neighborhoods and enforces a 12,000-character Gemini context budget.
- **ai_investigation** calls Gemini once through `GeminiProvider` with JSON-schema output and no tools.
- **verify_evidence** rejects the entire AI output if it cites a nonexistent/repeated line or a category not supported by deterministic findings.
- **finalize_fallback** returns the deterministic baseline when AI is disabled or unavailable.

## Gemini setup

Gemini is disabled by default. For local development set:

```powershell
$env:DEVTRACE_AI_ENABLED = "true"
$env:GEMINI_API_KEY = "your-key"
$env:DEVTRACE_GEMINI_MODEL = "gemini-2.5-flash"  # optional
$env:DEVTRACE_GEMINI_TIMEOUT_SECONDS = "15"      # bounded to 1–30 seconds
```

The adapter calls Gemini's structured-output REST interface with an `x-goog-api-key` request header. API keys are never included in response models, prompts, exceptions, or application logs.

## API contract

`POST /api/v1/investigate-logs`

```json
{
  "logs": "setup\nPermission denied: /deployment-target"
}
```

The response separates `deterministic_analysis`, `confirmed_observations`, AI `hypotheses`, and `ai_status`. A hypothesis contains only a statement, allowed category, confidence, uncertainty, and verified evidence excerpts; the API does not return model-provided excerpts or commands.

## Fallback and security

No Gemini key, disabled AI, timeouts, network failures, malformed JSON, schema-validation errors, or unsupported citations produce `ai_status: "fallback"`. Deterministic findings remain available in all cases.

Only pre-redacted logs reach graph state and the provider. Provider context is bounded; model output is schema-validated; and citations are resolved against source line numbers before a hypothesis is retained. These controls improve grounding but cannot prove the semantic truth of an AI hypothesis. Treat hypotheses as uncertain investigation leads, not confirmed root causes.

## Limitations

This release has no live Gemini integration test, no multi-turn agent memory, no tool execution, no human approval flow for AI actions, and no automatic remediation. It does not guarantee redaction of every possible credential representation or detect every contradiction a language model might express beyond its category and evidence-line checks.

"""Deterministic, evidence-based CI/CD log analysis."""

from __future__ import annotations

import re
from dataclasses import dataclass

from devtrace.models.analysis import (
    MAX_LOG_CHARACTERS,
    AnalyzeLogsResponse,
    Evidence,
    FailureCategory,
    Finding,
)
from devtrace.security.redaction import SecretRedactor


@dataclass(frozen=True)
class DetectionRule:
    """A narrowly scoped pattern linked to one supported failure category."""

    rule_id: str
    category: FailureCategory
    pattern: re.Pattern[str]
    root_cause: str


_LIMITATIONS = (
    "This is a deterministic pattern match, not proof of root cause. "
    "The relevant upstream failure may be absent or outside the submitted log."
)
_MAX_EVIDENCE_PER_FINDING = 5


class LogAnalyzer:
    """Analyze redacted logs using transparent, local matching rules only."""

    _rules: tuple[DetectionRule, ...] = (
        DetectionRule(
            "dependency.package_not_found",
            FailureCategory.DEPENDENCY,
            re.compile(r"(Could not find a version that satisfies|No matching distribution found)", re.I),
            "A requested dependency version or package could not be resolved from the configured package index.",
        ),
        DetectionRule(
            "dependency.npm_resolution",
            FailureCategory.DEPENDENCY,
            re.compile(r"npm ERR! code (E404|ERESOLVE|ETARGET)", re.I),
            "npm could not resolve the requested package or dependency graph.",
        ),
        DetectionRule(
            "test.pytest_failure",
            FailureCategory.TEST,
            re.compile(r"=+ FAILURES =+|\bFAILED\b.*::|\bAssertionError\b", re.I),
            "One or more tests failed; inspect the assertion or test identifier in the evidence.",
        ),
        DetectionRule(
            "test.generic_failure",
            FailureCategory.TEST,
            re.compile(r"\btests? failed\b|\btest failure\b", re.I),
            "The test runner reported failing tests.",
        ),
        DetectionRule(
            "build.compiler_error",
            FailureCategory.BUILD,
            re.compile(r"\b(BUILD FAILED|compilation failed|error TS\d+|compile error)\b", re.I),
            "Compilation or build tooling reported an error.",
        ),
        DetectionRule(
            "docker.daemon_unavailable",
            FailureCategory.DOCKER,
            re.compile(r"Cannot connect to the Docker daemon|docker: .*error|failed to solve", re.I),
            "Docker could not complete the requested operation; the daemon, image build, or command should be checked.",
        ),
        DetectionRule(
            "network.connectivity",
            FailureCategory.NETWORK,
            re.compile(r"(connection (?:timed out|refused|reset)|Could not resolve host|temporary failure in name resolution|network is unreachable)", re.I),
            "A network connection or DNS lookup failed while the pipeline was running.",
        ),
        DetectionRule(
            "network.tls",
            FailureCategory.NETWORK,
            re.compile(r"(SSL certificate problem|certificate verify failed)", re.I),
            "TLS certificate validation failed while contacting a remote service.",
        ),
        DetectionRule(
            "permission.denied",
            FailureCategory.PERMISSION,
            re.compile(r"(permission denied|access denied|\bEACCES\b|HTTP 403|status code 403)", re.I),
            "The pipeline identity or process lacks permission for a requested resource or operation.",
        ),
    )

    def __init__(self, redactor: SecretRedactor | None = None) -> None:
        self._redactor = redactor or SecretRedactor()

    def analyze(self, raw_logs: str) -> AnalyzeLogsResponse:
        """Redact, number, and deterministically analyze a non-empty log string."""
        if not isinstance(raw_logs, str):
            raise TypeError("raw_logs must be a string")
        if not raw_logs:
            raise ValueError("raw_logs must not be empty")
        if len(raw_logs) > MAX_LOG_CHARACTERS:
            raise ValueError(f"raw_logs must not exceed {MAX_LOG_CHARACTERS} characters")

        redaction = self._redactor.redact(raw_logs)
        lines = redaction.text.splitlines() or [redaction.text]
        findings: dict[FailureCategory, list[Evidence]] = {}
        causes: dict[FailureCategory, str] = {}

        for line_number, line in enumerate(lines, start=1):
            for rule in self._rules:
                if rule.pattern.search(line):
                    evidence = findings.setdefault(rule.category, [])
                    if len(evidence) < _MAX_EVIDENCE_PER_FINDING:
                        evidence.append(
                            Evidence(
                                line_number=line_number,
                                excerpt=self._bounded_excerpt(line),
                                rule_id=rule.rule_id,
                            )
                        )
                    causes.setdefault(rule.category, rule.root_cause)

        response_findings = [
            Finding(
                category=category,
                probable_root_cause=causes[category],
                confidence=self._confidence(len(evidence)),
                evidence=evidence,
                limitations=_LIMITATIONS,
            )
            for category, evidence in findings.items()
        ]
        return AnalyzeLogsResponse(
            line_count=len(lines),
            secrets_redacted=redaction.redacted,
            findings=response_findings,
        )

    @staticmethod
    def _confidence(signal_count: int) -> float:
        """Return conservative, documented pattern-support confidence."""
        return min(0.9, round(0.55 + (0.1 * signal_count), 2))

    @staticmethod
    def _bounded_excerpt(line: str, limit: int = 500) -> str:
        """Bound response size while retaining a readable piece of evidence."""
        return line if len(line) <= limit else f"{line[: limit - 3]}..."


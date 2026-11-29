"""Best-effort credential redaction that preserves source line positions."""

from __future__ import annotations

import re
from dataclasses import dataclass


REDACTED_VALUE = "[REDACTED]"


@dataclass(frozen=True)
class RedactionResult:
    """Redacted text and an indicator that any replacement was made."""

    text: str
    redacted: bool


class SecretRedactor:
    """Mask scoped credential formats before analysis or response rendering."""

    _private_key = re.compile(
        r"-----BEGIN (?:[A-Z0-9]+ )*PRIVATE KEY-----[\s\S]*?"
        r"-----END (?:[A-Z0-9]+ )*PRIVATE KEY-----", re.IGNORECASE,
    )
    _authorization_basic = re.compile(r"(?i)(\bAuthorization\s*:\s*Basic\s+)([^\s;,]+)")
    _authorization_bearer = re.compile(r"(?i)(\bAuthorization\s*:\s*Bearer\s+)([^\s;,]+)")
    _bare_bearer = re.compile(r"(?i)(\bBearer\s+)([A-Za-z0-9._~+/=-]{8,})")
    _cookie_header = re.compile(
        r"(?i)(?P<prefix>\b(?P<header>Cookie|Set-Cookie)\s*:\s*)(?P<value>[^\r\n]*)"
    )
    _named_value = re.compile(
        r"(?i)(\b(?:password|passwd|secret|token|api[_-]?key|access[_-]?key|"
        r"client[_-]?secret|private[_-]?token|auth[_-]?token|"
        r"aws[_-]?secret[_-]?access[_-]?key|aws[_-]?access[_-]?key[_-]?id|"
        r"aws[_-]?session[_-]?token)\s*[:=]\s*)([^\s'\"`,;]+)"
    )
    _credential_values: tuple[re.Pattern[str], ...] = (
        re.compile(r"\b(?:AKIA|ASIA|AGPA|AIDA|AROA)[A-Z0-9]{16}\b"),
        re.compile(r"\bgh[pousr]_[A-Za-z0-9_]{20,}\b"),
        re.compile(r"\bgithub_pat_[A-Za-z0-9_]{20,}\b"),
        re.compile(r"\bAIza[0-9A-Za-z_-]{20,}\b"),
        re.compile(r"\bxox[a-z]-[A-Za-z0-9-]{10,}\b", re.IGNORECASE),
        re.compile(r"\bxapp-[A-Za-z0-9-]{10,}\b", re.IGNORECASE),
        re.compile(r"\b(?:sk|rk)_(?:live|test)_[A-Za-z0-9]{16,}\b"),
        re.compile(r"\bnpm_[A-Za-z0-9]{20,}\b"),
        re.compile(r"\bglpat-[A-Za-z0-9_-]{20,}\b"),
        re.compile(r"\bpypi-[A-Za-z0-9_-]{20,}\b", re.IGNORECASE),
        re.compile(r"\bsk-(?:proj-)?[A-Za-z0-9_-]{20,}\b"),
    )
    _safe_set_cookie_attributes = frozenset({
        "comment", "domain", "expires", "httponly", "max-age", "partitioned",
        "path", "priority", "samesite", "secure", "version",
    })

    def redact(self, text: str) -> RedactionResult:
        """Return a redacted copy without changing its newline structure."""
        result = text
        redacted = False

        for pattern, replacement in (
            (self._private_key, self._preserving_replacement),
            (self._authorization_basic, self._preserve_prefix),
            (self._authorization_bearer, self._preserve_prefix),
            (self._bare_bearer, self._preserve_prefix),
        ):
            result, count = pattern.subn(replacement, result)
            redacted = redacted or count > 0

        result, count = self._cookie_header.subn(self._redact_cookie_header, result)
        redacted = redacted or count > 0
        result, count = self._named_value.subn(self._preserve_prefix, result)
        redacted = redacted or count > 0

        for pattern in self._credential_values:
            result, count = pattern.subn(REDACTED_VALUE, result)
            redacted = redacted or count > 0

        return RedactionResult(text=result, redacted=redacted)

    @staticmethod
    def _preserve_prefix(match: re.Match[str]) -> str:
        """Retain a useful label or auth scheme while masking only its value."""
        return f"{match.group(1)}{REDACTED_VALUE}"

    @classmethod
    def _redact_cookie_header(cls, match: re.Match[str]) -> str:
        """Mask cookie values but preserve standard Set-Cookie attributes."""
        is_set_cookie = match.group("header").lower() == "set-cookie"
        redacted_pieces: list[str] = []
        for piece in match.group("value").split(";"):
            name, separator, value = piece.partition("=")
            safe_attribute = is_set_cookie and name.strip().lower() in cls._safe_set_cookie_attributes
            if separator and not safe_attribute:
                redacted_pieces.append(f"{name}{separator}{REDACTED_VALUE}")
            else:
                redacted_pieces.append(piece)
        return f"{match.group('prefix')}{';'.join(redacted_pieces)}"

    @staticmethod
    def _preserving_replacement(match: re.Match[str]) -> str:
        """Mask a multi-line secret while retaining its exact newline sequences."""
        return REDACTED_VALUE + "".join(re.findall(r"\r\n|\r|\n", match.group(0)))


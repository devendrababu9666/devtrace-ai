"""Sensitive-data scan for collected records.

Reuses the commit-time secret patterns from scripts/hooks/scan_staged_secrets.py (API keys,
access tokens, private keys, JWTs, password assignments) and adds dataset-specific checks:
email addresses, credentials embedded in URLs, local user paths, this machine's hostname,
public IPv4 addresses, confidentiality markers and owner-supplied terms.

Findings never contain the matched value: only its kind, the field path and a short hash.
Any finding sets ``redaction.status = needs_review``; nothing is redacted or exported automatically.
"""

from __future__ import annotations

import ipaddress
import os
import re
import socket
from collections.abc import Iterator
from typing import Any

from collector.common import sha256_text
from scripts.hooks.scan_staged_secrets import PATTERNS as SECRET_PATTERNS

SCANNER = "devtrace-sensitive/1"

EMAIL = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
EMAIL_ALLOW = re.compile(
    r"(?i)^(noreply@anthropic\.com|[^@]+@users\.noreply\.github\.com|[^@]+@example\.(com|org|net|invalid)"
    r"|[^@]+@[^@]+\.invalid)$"
)
EXTRA_PATTERNS: dict[str, re.Pattern[str]] = {
    "url_credentials": re.compile(r"\b[a-z][a-z0-9+.-]*://[^/\s:@]+:[^/\s@]+@"),
    "windows_user_path": re.compile(r"(?i)\b[A-Z]:(?:\\\\|\\|/)Users(?:\\\\|\\|/)(?!Public\b)[^\\/\s\"']+"),
    "posix_home_path": re.compile(r"(?<![\w.])/(?:home|Users)/(?!runner\b|user\b)[A-Za-z0-9._-]+/"),
    "confidential_marker": re.compile(
        r"\b(?:CONFIDENTIAL|INTERNAL USE ONLY|INTERNAL ONLY|DO NOT DISTRIBUTE|"
        r"TRADE SECRET)\b"
    ),
}
IPV4 = re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b")
# Fields that only ever hold hashes, ids or fixed vocabularies.
SKIP_FIELDS = {
    "record_id",
    "content_sha256",
    "email_sha256",
    "hostname_sha256",
    "fingerprint",
    "schema_version",
    "record_type",
    "classification",
    "status",
    "scanner",
}


def _strings(value: Any, path: str = "") -> Iterator[tuple[str, str]]:
    if isinstance(value, str):
        yield path, value
    elif isinstance(value, dict):
        for key, item in value.items():
            if key not in SKIP_FIELDS:
                yield from _strings(item, f"{path}.{key}" if path else key)
    elif isinstance(value, list):
        for i, item in enumerate(value):
            yield from _strings(item, f"{path}[{i}]")


class SensitiveScanner:
    def __init__(self, hostname: str | None = None, extra_terms: list[str] | None = None) -> None:
        host = hostname if hostname is not None else socket.gethostname()
        self.hostname_re = re.compile(rf"(?i)(?<![\w-]){re.escape(host)}(?![\w-])") if host and len(host) >= 3 else None
        terms = (
            extra_terms
            if extra_terms is not None
            else [t.strip() for t in os.environ.get("DEVTRACE_SENSITIVE_TERMS", "").split(",") if t.strip()]
        )
        self.terms_re = re.compile("|".join(re.escape(t) for t in terms), re.IGNORECASE) if terms else None

    def scan_text(self, text: str) -> list[tuple[str, str]]:
        """Return (kind, matched_value) pairs. Callers must not persist matched_value."""
        hits: list[tuple[str, str]] = []
        for kind, pattern in {**SECRET_PATTERNS, **EXTRA_PATTERNS}.items():
            hits += [(kind, m.group(0)) for m in pattern.finditer(text)]
        hits += [("email_address", m.group(0)) for m in EMAIL.finditer(text) if not EMAIL_ALLOW.match(m.group(0))]
        for m in IPV4.finditer(text):
            try:
                ip = ipaddress.IPv4Address(m.group(0))
            except ValueError:
                continue
            if ip.is_global:
                hits.append(("public_ip_address", m.group(0)))
        if self.hostname_re:
            hits += [("hostname", m.group(0)) for m in self.hostname_re.finditer(text)]
        if self.terms_re:
            hits += [("owner_listed_term", m.group(0)) for m in self.terms_re.finditer(text)]
        return hits

    def scan_record(self, record: dict[str, Any]) -> dict[str, Any]:
        findings, seen = [], set()
        for field, text in _strings(record):
            for kind, value in self.scan_text(text):
                key = (kind, field, sha256_text(value)[:12])
                if key not in seen:
                    seen.add(key)
                    findings.append({"kind": kind, "field": field, "fingerprint": key[2]})
        return {"status": "needs_review" if findings else "clean", "scanner": SCANNER, "findings": findings}

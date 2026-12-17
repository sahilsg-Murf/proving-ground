"""Scope tests: one cheap authenticated request per provider.

The result is only ``passed``, ``rejected``, ``error`` or ``not available``. Response
bodies are never read into output, because some APIs echo the request back.
"""

from __future__ import annotations

import urllib.error
import urllib.request
from dataclasses import dataclass

from ..redact import Secret, scrub


@dataclass(frozen=True)
class ScopeResult:
    provider: str
    state: str  # "passed" | "rejected" | "error" | "not available"
    detail: str = ""


def build_request(spec: dict, key: Secret) -> urllib.request.Request:
    if not str(spec.get("url", "")).startswith("https://"):
        raise ValueError("scope tests call https:// URLs only")
    headers = {k: str(v) for k, v in (spec.get("headers") or {}).items()}
    prefix = spec.get("prefix", "")
    headers[spec["header"]] = f"{prefix}{key.reveal()}"
    headers.setdefault("User-Agent", "proving-ground-scope-test")
    method = spec.get("method", "GET").upper()
    data = spec.get("body", "").encode() if method != "GET" else None
    return urllib.request.Request(  # noqa: S310 - scheme checked above
        spec["url"], data=data, headers=headers, method=method
    )


def scope_test(provider: str, spec: dict | None, key: Secret | None, opener=None) -> ScopeResult:
    if key is None:
        return ScopeResult(provider, "error", "key missing")
    if not spec or not spec.get("url"):
        return ScopeResult(provider, "not available", "no scope test defined for this provider")
    open_ = opener or urllib.request.urlopen
    try:
        req = build_request(spec, key)
        with open_(req, timeout=float(spec.get("timeout", 10))) as resp:
            code = getattr(resp, "status", 200)
    except urllib.error.HTTPError as exc:
        code = exc.code
    except Exception as exc:  # noqa: BLE001
        return ScopeResult(provider, "error", f"{type(exc).__name__}: {scrub(str(exc))}")
    ok = spec.get("ok_status") or [200]
    if code in ok:
        return ScopeResult(provider, "passed")
    if code in (401, 403):
        return ScopeResult(provider, "rejected", f"HTTP {code}")
    return ScopeResult(provider, "error", f"HTTP {code}")

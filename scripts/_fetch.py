"""Shared HTTP fetch layer. Python 3 stdlib only."""
from __future__ import annotations

import gzip
import io
import os
import socket
import ssl
import time
import ipaddress
from datetime import datetime, timezone
from typing import Any, Optional
from urllib.error import HTTPError, URLError
from urllib.parse import urlparse
from urllib.request import Request, urlopen

SKILL_VERSION = "1.0.0"

_DEFAULT_UA = os.environ.get(
    "AMAZING_SEO_UA",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0.0.0 Safari/537.36",
)

_BASE_HEADERS = {
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
    "Accept-Encoding": "gzip, deflate",
}


class SSRFBlocked(Exception):
    """Raised when a target URL resolves to a private / internal address."""


class FetchResult:
    def __init__(self, url: str, status_code: int, headers: dict, text: str):
        self.url = url
        self.status_code = status_code
        self.headers = {k.lower(): v for k, v in headers.items()}
        self.text = text


def _check_ssrf(url: str) -> None:
    host = urlparse(url).hostname
    if not host:
        return
    try:
        infos = socket.getaddrinfo(host, None)
    except socket.gaierror:
        return
    for info in infos:
        try:
            ip = ipaddress.ip_address(info[4][0])
        except ValueError:
            continue
        if ip.is_private or ip.is_loopback or ip.is_reserved or ip.is_link_local:
            raise SSRFBlocked(f"blocked: {host} resolves to non-public address {ip}")


def fetch(url, *, timeout=15, ua=None, headers=None, max_retries=2, allow_private=False):
    if not allow_private:
        _check_ssrf(url)
    final_headers = dict(_BASE_HEADERS)
    final_headers["User-Agent"] = ua or _DEFAULT_UA
    if headers:
        final_headers.update(headers)
    last_exc = None
    for attempt in range(max_retries + 1):
        req = Request(url, headers=final_headers, method="GET")
        try:
            with urlopen(req, timeout=timeout, context=ssl.create_default_context()) as r:
                raw = r.read()
                if r.headers.get("Content-Encoding", "").lower() == "gzip":
                    raw = gzip.GzipFile(fileobj=io.BytesIO(raw)).read()
                text = raw.decode("utf-8", errors="replace")
                return FetchResult(r.geturl(), r.status, dict(r.headers), text)
        except HTTPError as e:
            if 500 <= e.code < 600 and attempt < max_retries:
                time.sleep(0.5 * (2 ** attempt))
                continue
            body = e.read().decode("utf-8", errors="replace") if e.fp else ""
            return FetchResult(e.geturl(), e.code, dict(e.headers or {}), body)
        except (URLError, socket.timeout, OSError) as e:
            last_exc = e
            if attempt < max_retries:
                time.sleep(0.5 * (2 ** attempt))
                continue
            raise
    raise last_exc


def result_envelope(
    target: str,
    response: Optional[FetchResult],
    checker: str,
    **payload: Any,
) -> dict:
    """Wrap a checker's output in the standard envelope.

    Args:
        target:    The URL the caller was asked to check (pre-redirect input).
        response:  FetchResult from a successful fetch, or None if the checker
                   didn't fetch directly.
        checker:   The checker filename (e.g. "robots_checker.py").
        payload:   Checker-specific fields. Include `issues` (list of dicts
                   with `severity` + `text`) when there are findings.
    """
    envelope = {
        "target": target,
        "final_url": response.url if response is not None else None,
        "http_status": response.status_code if response is not None else None,
        "checker": checker,
        "skill_version": SKILL_VERSION,
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }
    envelope.update(payload)
    return envelope


def finding(severity: str, text: str, evidence: Any | None = None) -> dict:
    """Construct a standardized finding dict.

    severity: 'P0' (blocks indexing / penalty), 'P1' (significant ranking
              impact), 'P2' (optimization opportunity).
    text:     Human-readable, prefer specific numbers.
    evidence: Optional structured data.
    """
    if severity not in ("P0", "P1", "P2"):
        raise ValueError(f"severity must be P0/P1/P2, got {severity!r}")
    f = {"severity": severity, "text": text}
    if evidence is not None:
        f["evidence"] = evidence
    return f

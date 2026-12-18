#!/usr/bin/env python3
"""Redirect chain + canonical alignment deterministic checker.

Follows redirects hop-by-hop (redirects not auto-followed so each hop is
recorded) and reports the chain, HTTP->HTTPS upgrade, 301 vs 302 mix,
loop detection, and canonical alignment on the final URL.

Exit codes: 0 = clean, 1 = fetch failed, 2 = issues found.
Usage: redirect_chain_checker.py <url> [--max-hops N] [--all-variants]
"""
from __future__ import annotations

import argparse
import json
import sys
from urllib.error import HTTPError
from urllib.parse import urljoin, urlparse
from urllib.request import HTTPRedirectHandler, Request, build_opener

from _fetch import (
    _BASE_HEADERS,
    _DEFAULT_UA,
    _check_ssrf,
    finding,
    result_envelope,
)
from parse_html import parse_html

_DEFAULT_MAX_HOPS = 10


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _fetch_no_redirect(url: str, allow_private: bool = False):
    """GET without following redirects. Returns (status, headers, body_text)."""
    if not allow_private:
        _check_ssrf(url)
    headers = dict(_BASE_HEADERS)
    headers["User-Agent"] = _DEFAULT_UA
    req = Request(url, headers=headers, method="GET")
    opener = build_opener(_NoRedirect())
    try:
        with opener.open(req, timeout=15) as r:
            raw = r.read()
            return r.status, dict(r.headers), raw.decode("utf-8", errors="replace")
    except HTTPError as e:
        body = e.read().decode("utf-8", errors="replace") if e.fp else ""
        return e.code, dict(e.headers or {}), body


def _follow(url: str, max_hops: int, allow_private: bool = False) -> dict:
    """Walk redirects manually, recording each hop."""
    chain = []
    seen = set()
    current = url

    for _ in range(max_hops + 1):
        if current in seen:
            chain.append({"url": current, "status": None, "error": "loop detected"})
            return {"chain": chain, "final_url": None, "loop": True}
        seen.add(current)

        try:
            status, headers, body = _fetch_no_redirect(current, allow_private)
        except Exception as e:
            chain.append({"url": current, "status": None, "error": str(e)})
            return {"chain": chain, "final_url": None, "fetch_error": True}

        location = headers.get("Location") or headers.get("location")
        entry = {"url": current, "status": status, "location": location}
        chain.append(entry)

        if status in (301, 302, 303, 307, 308):
            if not location:
                entry["error"] = f"{status} without Location header"
                return {"chain": chain, "final_url": None}
            current = urljoin(current, location)
            continue

        return {"chain": chain, "final_url": current, "final_body": body,
                "final_headers": headers}

    chain.append({"warning": f"max_hops ({max_hops}) exceeded"})
    return {"chain": chain, "final_url": None, "max_hops_exceeded": True}


def _extract_canonical(html: str, base_url: str):
    return parse_html(html, base_url=base_url).get("canonical")


def _norm(url: str) -> str:
    """Lowercase host, strip default port, normalise trailing slash for compare."""
    p = urlparse(url)
    host = (p.hostname or "").lower()
    port = p.port
    netloc = host if not port or port in (80, 443) else f"{host}:{port}"
    path = p.path or "/"
    if path != "/" and path.endswith("/"):
        path = path.rstrip("/")
    return f"{p.scheme}://{netloc}{path}"


def _variants(url: str) -> list:
    """http/https x apex/www variants of the input URL, path preserved."""
    if not url.startswith(("http://", "https://")):
        url = "https://" + url
    p = urlparse(url)
    host = (p.hostname or "").lower()
    apex = host[4:] if host.startswith("www.") else host
    path = p.path or "/"
    return [f"{scheme}://{h}{path}"
            for scheme in ("https", "http") for h in (apex, f"www.{apex}")]


def _severity_for(text: str) -> str:
    t = text.lower()
    if "loop" in t:
        return "P0"
    if "canonical" in t or "no upgrade" in t or "longer than" in t:
        return "P1"
    if "recommend" in t and "hops" in t:
        return "P1"
    return "P2"


def _run_all_variants(url: str, max_hops: int, allow_private: bool = False) -> int:
    """Chase every scheme/host variant — catches 2-hop http://www chains that
    single-URL checks never exercise."""
    report, issue_strings = [], []
    for v in _variants(url):
        res = _follow(v, max_hops, allow_private)
        chain = res["chain"]
        hops = max(0, len(chain) - 1)
        entry = {
            "input": v,
            "hop_count": hops,
            "status_codes": [h["status"] for h in chain if h.get("status")],
            "final_url": res.get("final_url"),
        }
        if res.get("fetch_error"):
            entry["error"] = chain[-1].get("error")
        if res.get("loop"):
            entry["error"] = "redirect loop"
            issue_strings.append(f"{v}: redirect loop")
        if hops >= 2 and res.get("final_url"):
            issue_strings.append(
                f"{v} resolves in {hops} hops (ideal: 1) — "
                + " -> ".join(h.get("url", "?") for h in chain))
        report.append(entry)
    finals = {r["final_url"] for r in report if r.get("final_url")}
    if len(finals) > 1:
        issue_strings.append(
            f"variants resolve to {len(finals)} different final URLs: {sorted(finals)}")
    issues = [finding(_severity_for(s), s) for s in issue_strings]
    out = result_envelope(url, None, "redirect_chain_checker.py")
    out.update({"input_url": url, "mode": "all-variants",
                "variants": report, "issues": issues})
    print(json.dumps(out, indent=2, ensure_ascii=False))
    return 2 if issues else 0


def main() -> int:
    ap = argparse.ArgumentParser(description="Redirect chain checker")
    ap.add_argument("url")
    ap.add_argument("--max-hops", type=int, default=_DEFAULT_MAX_HOPS)
    ap.add_argument("--all-variants", action="store_true",
                    help="also chase http/https x apex/www variants of the URL")
    ap.add_argument("--allow-private", action="store_true")
    args = ap.parse_args()

    if args.all_variants:
        return _run_all_variants(args.url, args.max_hops, args.allow_private)

    result = _follow(args.url, args.max_hops, args.allow_private)
    chain = result["chain"]
    issue_strings = []
    out = {
        "input_url": args.url,
        "hop_count": max(0, len(chain) - 1),
        "chain": chain,
        "final_url": result.get("final_url"),
    }

    if result.get("loop"):
        issue_strings.append("redirect loop detected")
    if result.get("max_hops_exceeded"):
        issue_strings.append(f"chain longer than {args.max_hops} hops")
    if result.get("fetch_error"):
        out["issues"] = []
        out.update(result_envelope(args.url, None, "redirect_chain_checker.py"))
        out.update({"input_url": args.url, "hop_count": out["hop_count"],
                    "chain": chain, "final_url": None})
        print(json.dumps(out, indent=2, ensure_ascii=False))
        return 1

    statuses = [h["status"] for h in chain if h.get("status")]
    out["status_codes"] = statuses
    redirect_statuses = [s for s in statuses if 300 <= s < 400]
    if redirect_statuses:
        out["redirect_types"] = {
            "301_permanent": redirect_statuses.count(301),
            "302_temporary": redirect_statuses.count(302),
            "303_see_other": redirect_statuses.count(303),
            "307_temp_preserve": redirect_statuses.count(307),
            "308_perm_preserve": redirect_statuses.count(308),
        }

    schemes_in_chain = [urlparse(h["url"]).scheme for h in chain if h.get("url")]
    if "http" in schemes_in_chain and "https" in schemes_in_chain:
        out["http_to_https_upgrade"] = True
    elif schemes_in_chain and schemes_in_chain[0] == "http" and "https" not in schemes_in_chain:
        out["http_only_no_upgrade"] = True
        issue_strings.append("HTTP requested, no upgrade to HTTPS happened")

    if out["hop_count"] >= 3:
        issue_strings.append(f"redirect chain has {out['hop_count']} hops (recommend <=1)")
    elif out["hop_count"] >= 2:
        issue_strings.append(f"redirect chain has {out['hop_count']} hops (1 is the ideal)")

    for h in chain:
        if h.get("status") == 302 and h.get("location"):
            from_host = urlparse(h["url"]).hostname or ""
            to_host = urlparse(h["location"]).hostname or ""
            if from_host != to_host:
                issue_strings.append(
                    f"302 (temporary) used for host change {from_host} -> {to_host}; "
                    "use 301 if permanent"
                )

    if result.get("final_url") and result.get("final_body"):
        canonical = _extract_canonical(result["final_body"], result["final_url"])
        out["canonical"] = canonical
        if canonical:
            if _norm(canonical) != _norm(result["final_url"]):
                out["canonical_mismatch"] = {
                    "canonical": canonical,
                    "final_url": result["final_url"],
                    "canonical_norm": _norm(canonical),
                    "final_norm": _norm(result["final_url"]),
                }
                issue_strings.append("canonical tag does not match the resolved final URL")
        else:
            issue_strings.append("no canonical tag on final page")

    issues = [finding(_severity_for(s), s) for s in issue_strings]
    out["issues"] = issues
    out.update(result_envelope(args.url, None, "redirect_chain_checker.py"))
    out.update({"input_url": args.url, "hop_count": max(0, len(chain) - 1),
                "chain": chain, "final_url": result.get("final_url"),
                "issues": issues})
    print(json.dumps(out, indent=2, ensure_ascii=False))
    return 2 if issues else 0


if __name__ == "__main__":
    sys.exit(main())

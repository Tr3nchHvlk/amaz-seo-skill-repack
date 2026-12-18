#!/usr/bin/env python3
"""Broken-link checker for a single page.

Extracts every a/link/script/img/source/iframe/video URL (plus CSS
backgrounds), probes each unique link concurrently (HEAD with GET
fallback), and classifies 4xx / 5xx / auth-gated / redirects.

Exit codes: 0 = no broken links, 1 = fetch failed, 2 = issues found.
Usage: broken_links_checker.py <url> [--max-links N] [--internal-only]
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from html.parser import HTMLParser
from urllib.error import HTTPError, URLError
from urllib.parse import urljoin, urlparse
from urllib.request import HTTPRedirectHandler, Request, build_opener

from _fetch import fetch, finding, result_envelope

_CSS_URL_RE = re.compile(r'url\(["\']?([^"\')]+)["\']?\)', re.IGNORECASE)
_SKIP_SCHEMES = ("mailto:", "tel:", "javascript:", "#", "data:")


class _LinkCollector(HTMLParser):
    def __init__(self, base_url: str):
        super().__init__(convert_charrefs=True)
        self.base_url = base_url
        self.found = []

    def _push(self, kind: str, raw):
        if not raw:
            return
        raw = raw.strip()
        if not raw or raw.startswith(_SKIP_SCHEMES):
            return
        absolute = urljoin(self.base_url, raw).split("#", 1)[0]
        self.found.append({"kind": kind, "url": absolute})

    def handle_starttag(self, tag, attrs):
        a = {k: (v or "") for k, v in attrs}
        if tag == "a":
            self._push("a", a.get("href"))
        elif tag == "link":
            rel = a.get("rel", "").lower() or "unknown"
            self._push(f"link[{rel}]", a.get("href"))
        elif tag == "script":
            self._push("script", a.get("src"))
        elif tag == "img":
            self._push("img", a.get("src"))
        elif tag == "source":
            src = a.get("src")
            if not src and a.get("srcset"):
                src = a["srcset"].split(",")[0].strip().split()[0]
            self._push("source", src)
        elif tag == "iframe":
            self._push("iframe", a.get("src"))
        elif tag == "video":
            self._push("video", a.get("src"))
        if a.get("style"):
            for match in _CSS_URL_RE.finditer(a["style"]):
                self._push("css-background", match.group(1))


def _extract_all_links(html: str, base_url: str) -> list:
    """Pull every URL reference from the page. Returns [{kind, url}]."""
    c = _LinkCollector(base_url)
    c.feed(html)
    c.close()
    seen = set()
    dedup = []
    for f in c.found:
        if f["url"] in seen:
            continue
        seen.add(f["url"])
        dedup.append(f)
    return dedup


class _CountingRedirect(HTTPRedirectHandler):
    def __init__(self):
        self.count = 0

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        self.count += 1
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _request_status(url: str, method: str):
    """Returns (status, final_url, redirect_count). Raises on network errors."""
    handler = _CountingRedirect()
    opener = build_opener(handler)
    req = Request(url, headers={"User-Agent":
        "Mozilla/5.0 (compatible; amazing-seo-skill/broken-links)"}, method=method)
    try:
        with opener.open(req, timeout=10) as r:
            return r.status, r.geturl(), handler.count
    except HTTPError as e:
        return e.code, e.geturl(), handler.count


def _probe(url: str) -> dict:
    """HEAD with GET fallback. Returns status, final_url, redirects, error."""
    try:
        status, final_url, redirects = _request_status(url, "HEAD")
        if status in (405, 403, 501) or status >= 500:
            status, final_url, redirects = _request_status(url, "GET")
        return {
            "status": status,
            "final_url": final_url if final_url != url else None,
            "redirect_count": redirects,
            "error": None,
        }
    except (URLError, OSError, ValueError) as e:
        return {"status": None, "final_url": None, "redirect_count": 0,
                "error": str(e)[:200]}


def _classify(status, redirect_count: int) -> str:
    if status is None:
        return "unreachable"
    if status >= 500:
        return "5xx"
    if status == 410:
        return "gone"
    if status in (401, 403, 429):
        return "auth_gated"
    if status >= 400:
        return "4xx"
    if status >= 300:
        return "redirect"
    return "ok"


def main() -> int:
    ap = argparse.ArgumentParser(description="Broken-link checker")
    ap.add_argument("url")
    ap.add_argument("--max-links", type=int, default=200)
    ap.add_argument("--workers", type=int, default=8)
    ap.add_argument("--internal-only", action="store_true")
    ap.add_argument("--external-only", action="store_true")
    ap.add_argument("--allow-private", action="store_true")
    args = ap.parse_args()

    try:
        r = fetch(args.url, timeout=15, allow_private=args.allow_private)
    except Exception as e:
        print(json.dumps(result_envelope(args.url, None, "broken_links_checker.py",
                                         error=str(e), issues=[]), indent=2))
        return 1

    target_host = urlparse(r.url).netloc
    links = _extract_all_links(r.text, r.url)

    for link in links:
        link["internal"] = urlparse(link["url"]).netloc == target_host

    if args.internal_only:
        links = [l for l in links if l["internal"]]
    if args.external_only:
        links = [l for l in links if not l["internal"]]

    if len(links) > args.max_links:
        links_to_probe = links[:args.max_links]
        truncated = True
    else:
        links_to_probe = links
        truncated = False

    results = []
    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        future_map = {pool.submit(_probe, l["url"]): l for l in links_to_probe}
        for fut in as_completed(future_map):
            link = future_map[fut]
            probe = fut.result()
            verdict = _classify(probe["status"], probe["redirect_count"])
            results.append({
                "url": link["url"],
                "kind": link["kind"],
                "internal": link["internal"],
                "status": probe["status"],
                "final_url": probe["final_url"],
                "redirect_count": probe["redirect_count"],
                "verdict": verdict,
                "error": probe["error"],
            })

    broken_4xx = [x for x in results if x["verdict"] == "4xx"]
    gone = [x for x in results if x["verdict"] == "gone"]
    server_5xx = [x for x in results if x["verdict"] == "5xx"]
    unreachable = [x for x in results if x["verdict"] == "unreachable"]
    redirects = [x for x in results if x["verdict"] == "redirect"]
    auth_or_rate = [x for x in results if x["verdict"] == "auth_gated"]

    issues = []
    if server_5xx:
        issues.append(finding("P0", f"{len(server_5xx)} 5xx-error links",
                              {"urls": [x["url"] for x in server_5xx[:10]]}))
    if broken_4xx:
        internal_4xx = [x for x in broken_4xx if x["internal"]]
        if internal_4xx:
            issues.append(finding("P1", f"{len(internal_4xx)} internal 4xx links",
                                  {"urls": [x["url"] for x in internal_4xx[:10]]}))
        external_4xx = [x for x in broken_4xx if not x["internal"]]
        if external_4xx:
            issues.append(finding("P2", f"{len(external_4xx)} external 4xx links",
                                  {"urls": [x["url"] for x in external_4xx[:10]]}))
    if gone:
        issues.append(finding("P1", f"{len(gone)} 410-Gone links",
                              {"urls": [x["url"] for x in gone[:10]]}))
    if unreachable:
        issues.append(finding("P1", f"{len(unreachable)} unreachable links",
                              {"urls": [x["url"] for x in unreachable[:10]]}))
    if auth_or_rate:
        issues.append(finding("P2",
            f"{len(auth_or_rate)} auth-gated 401/403/429 links (soft signal — verify manually)"))
    if len(redirects) > 5:
        issues.append(finding("P2",
            f"{len(redirects)} redirected links (update to final URLs)"))

    out = result_envelope(
        args.url, r, "broken_links_checker.py",
        total_links_on_page=len(links),
        links_probed=len(links_to_probe),
        truncated=truncated,
        summary={
            "4xx": len(broken_4xx),
            "gone": len(gone),
            "5xx": len(server_5xx),
            "unreachable": len(unreachable),
            "redirect": len(redirects),
            "auth_gated": len(auth_or_rate),
            "ok": sum(1 for x in results if x["verdict"] == "ok"),
        },
        broken_links=broken_4xx + gone,
        server_errors=server_5xx,
        unreachable=unreachable[:20],
        redirects=redirects[:20],
        needs_manual_verification=auth_or_rate[:20],
        issues=issues,
    )
    print(json.dumps(out, indent=2, ensure_ascii=False))
    return 2 if issues else 0


if __name__ == "__main__":
    sys.exit(main())

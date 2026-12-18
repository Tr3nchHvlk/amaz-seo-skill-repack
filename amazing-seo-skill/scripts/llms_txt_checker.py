#!/usr/bin/env python3
"""llms.txt deterministic checker.

Validates /llms.txt at a domain root against the proposed llmstxt.org spec:
existence, structure (H1 title, blockquote summary, sections), link density,
and link validity (HEAD probe, capped at 30).

Exit codes: 0 = clean, 1 = fetch failed, 2 = issues found.
Usage: llms_txt_checker.py <domain_or_url> [--skip-links] [--allow-private]
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from urllib.error import HTTPError, URLError
from urllib.parse import urljoin, urlparse
from urllib.request import HTTPRedirectHandler, Request, build_opener

from _fetch import fetch, finding, result_envelope


def normalize(target: str) -> str:
    """Return https://<host> without trailing slash."""
    if not target.startswith(("http://", "https://")):
        target = "https://" + target
    p = urlparse(target)
    return f"{p.scheme}://{p.netloc}"


def analyze(text: str) -> dict:
    lines = text.splitlines()
    non_blank = [ln for ln in lines if ln.strip()]
    headings_h1 = [ln for ln in lines if ln.startswith("# ") and not ln.startswith("## ")]
    headings_h2 = [ln for ln in lines if ln.startswith("## ")]
    blockquote = [ln for ln in lines if ln.lstrip().startswith(">")]
    md_links = re.findall(r"\[([^\]]+)\]\(([^)]+)\)", text)

    addresses_llm = bool(re.search(
        r"\b(if you (are|'re) an? (ai|assistant|language model|llm|chatbot)|"
        r"(ai|llm) (assistants?|search engines?|crawlers?))\b",
        text, re.IGNORECASE,
    ))
    has_recommendations = bool(re.search(r"\brecommend(?:ation)?s?\b", text, re.IGNORECASE))
    has_facts_section = any("fact" in h.lower() for h in headings_h2)

    return {
        "byte_size": len(text.encode("utf-8")),
        "line_count": len(lines),
        "non_blank_lines": len(non_blank),
        "h1_count": len(headings_h1),
        "h1_first": headings_h1[0].strip() if headings_h1 else None,
        "h2_count": len(headings_h2),
        "h2_titles": [h.strip("# ").strip() for h in headings_h2],
        "blockquote_count": len(blockquote),
        "blockquote_first": blockquote[0].strip() if blockquote else None,
        "markdown_link_count": len(md_links),
        "has_h1": bool(headings_h1),
        "links": len(md_links),
        "addresses_llm_directly": addresses_llm,
        "has_recommendations_language": has_recommendations,
        "has_key_facts_section": has_facts_section,
    }


def score_file(stats: dict):
    """Return (0-100 score, list of issues). Structure-first scoring: a
    minimal well-formed file (title + summary + one section + a link) is
    clean; AEO-language heuristics stay informational in `analyze`."""
    issues = []
    score = 100

    if stats["h1_count"] == 0:
        score -= 25
        issues.append("missing # Title heading (recommended: site/product name)")
    if stats["h1_count"] > 1:
        score -= 5
        issues.append(f"{stats['h1_count']} H1 headings — should be 1")
    if stats["blockquote_count"] == 0:
        score -= 15
        issues.append("missing > description blockquote (recommended: 1-line tagline)")
    if stats["h2_count"] == 0:
        score -= 20
        issues.append("no ## sections found — file lacks structure")
    if stats["non_blank_lines"] < 4:
        score -= 20
        issues.append(f"file too short ({stats['non_blank_lines']} non-blank lines)")
    if stats["markdown_link_count"] == 0:
        score -= 10
        issues.append("no markdown links — consider linking to important pages")

    return max(0, score), issues


class _CountingRedirect(HTTPRedirectHandler):
    def __init__(self):
        self.count = 0

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        self.count += 1
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _check_links(text: str, base_url: str, max_links: int = 30) -> dict:
    """HEAD-check every markdown link in the file (capped at max_links)."""
    md_links = re.findall(r"\[([^\]]+)\]\(([^)]+)\)", text)
    seen = set()
    targets = []
    for _, href in md_links:
        absolute = urljoin(base_url, href.strip())
        if absolute in seen:
            continue
        seen.add(absolute)
        targets.append(absolute)
        if len(targets) >= max_links:
            break

    def _probe(url):
        for method in ("HEAD", "GET"):
            try:
                handler = _CountingRedirect()
                opener = build_opener(handler)
                req = Request(url, headers={"User-Agent":
                    "amazing-seo-skill/llms-txt-link-check"}, method=method)
                try:
                    with opener.open(req, timeout=10) as r:
                        status = r.status
                except HTTPError as e:
                    status = e.code
                if status not in (405, 403) and status < 400:
                    return url, status, None
                if method == "GET":
                    return url, status, None
            except (URLError, OSError) as e:
                return url, None, str(e)
        return url, None, "unreachable"

    results = []
    if not targets:
        return {"links_total": 0, "links_checked": 0, "broken": [], "unreachable": []}

    with ThreadPoolExecutor(max_workers=min(8, len(targets))) as pool:
        for fut in as_completed(pool.submit(_probe, u) for u in targets):
            url, status, err = fut.result()
            results.append({"url": url, "status": status, "error": err})

    broken = [r for r in results if r["status"] is not None and r["status"] >= 400]
    unreachable = [r for r in results if r["status"] is None]
    return {
        "links_total": len(md_links),
        "links_checked": len(targets),
        "broken_count": len(broken),
        "unreachable_count": len(unreachable),
        "broken": broken,
        "unreachable": unreachable,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="llms.txt checker")
    ap.add_argument("target")
    ap.add_argument("--skip-links", action="store_true")
    ap.add_argument("--allow-private", action="store_true")
    args = ap.parse_args()

    base = normalize(args.target)
    url = f"{base}/llms.txt"

    try:
        r = fetch(url, timeout=10, allow_private=args.allow_private)
    except Exception as e:
        print(json.dumps(result_envelope(args.target, None, "llms_txt_checker.py",
                                         error=str(e), issues=[]), indent=2))
        return 1

    if r.status_code != 200:
        issues = [finding("P1",
            "no llms.txt at site root — create one for AI-crawler/AEO clarity")]
        out = result_envelope(args.target, r, "llms_txt_checker.py",
                              exists=False, score=0, issues=issues,
                              recommendation="Create /llms.txt at site root. Format: "
                              "# Title\\n> One-line description\\n\\n## Section\\n- bullets/links")
        print(json.dumps(out, indent=2, ensure_ascii=False))
        return 2

    stats = analyze(r.text)
    score, issue_strings = score_file(stats)
    issues = [finding("P2", s) for s in issue_strings]
    out = {
        "exists": True,
        "stats": stats,
        "score": score,
        "content_type": r.headers.get("content-type", "?"),
    }

    if not args.skip_links:
        link_check = _check_links(r.text, base)
        out["link_validity"] = link_check
        if link_check.get("broken_count", 0) > 0:
            issues.append(finding("P2",
                f"{link_check['broken_count']} of {link_check['links_checked']} linked URLs return 4xx/5xx",
                {"broken": link_check["broken"][:10]}))
            score = max(0, score - min(20, link_check["broken_count"] * 3))
            out["score"] = score

    out["issues"] = issues
    env = result_envelope(args.target, r, "llms_txt_checker.py")
    out.update({k: env[k] for k in ("target", "final_url", "http_status",
                                    "checker", "skill_version", "generated_at")})
    print(json.dumps(out, indent=2, ensure_ascii=False))
    return 2 if issues else 0


if __name__ == "__main__":
    sys.exit(main())

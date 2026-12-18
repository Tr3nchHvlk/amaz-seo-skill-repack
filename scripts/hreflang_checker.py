#!/usr/bin/env python3
"""Hreflang / international SEO deterministic checker.

Extracts hreflang declarations from <link rel="alternate"> tags and HTTP Link
headers, then validates BCP-47 codes, x-default, self-reference, duplicates,
and optional return-link reciprocity.

Exit codes: 0 = clean, 1 = fetch failed, 2 = issues found.
Usage: hreflang_checker.py <url> [--check-reciprocity] [--allow-private]
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from html.parser import HTMLParser
from urllib.parse import urljoin

from _fetch import fetch, finding, result_envelope

BCP47 = re.compile(
    r"^(?:x-default|[a-z]{2,3}(?:-[A-Z]{2})?(?:-[a-z]{4})?(?:-[A-Z]{2})?)$",
    re.IGNORECASE)


class _HreflangCollector(HTMLParser):
    def __init__(self, base_url: str):
        super().__init__(convert_charrefs=True)
        self.base_url = base_url
        self.decls = []

    def handle_starttag(self, tag, attrs):
        if tag != "link":
            return
        a = {k: (v or "") for k, v in attrs}
        rel = a.get("rel", "").lower()
        lang = a.get("hreflang")
        href = a.get("href")
        if "alternate" in rel and lang and href:
            self.decls.append({"lang": lang, "href": urljoin(self.base_url, href),
                               "source": "html"})


def extract_from_html(html: str, base_url: str) -> list:
    c = _HreflangCollector(base_url)
    c.feed(html)
    c.close()
    return c.decls


def extract_from_headers(headers: dict, base_url: str) -> list:
    link_hdr = headers.get("Link") or headers.get("link") or ""
    out = []
    for raw in re.split(r",\s*(?=<)", link_hdr):
        m = re.match(r"<([^>]+)>(.*)", raw.strip())
        if not m:
            continue
        href, params = m.group(1), m.group(2)
        if 'rel="alternate"' not in params:
            continue
        lang_m = re.search(r'hreflang="([^"]+)"', params)
        if lang_m:
            out.append({"lang": lang_m.group(1),
                        "href": urljoin(base_url, href), "source": "header"})
    return out


def validate(url: str, decls: list, check_reciprocity: bool) -> dict:
    issues = []
    self_url = url.rstrip("/")
    langs_seen = {}

    for d in decls:
        if not BCP47.match(d["lang"]):
            issues.append(f"invalid hreflang code: {d['lang']!r} for {d['href']}")
        langs_seen.setdefault(d["lang"], []).append(d["href"])

    for lang, urls in langs_seen.items():
        unique = set(urls)
        if len(unique) > 1:
            issues.append(
                f"hreflang={lang!r} points to {len(unique)} different URLs: {sorted(unique)}")

    if "x-default" not in {d["lang"].lower() for d in decls}:
        issues.append("missing x-default — recommended for unmatched language/region requests")

    declared_hrefs = {d["href"].rstrip("/") for d in decls}
    if self_url not in declared_hrefs:
        issues.append(
            f"missing self-reference: current URL {self_url} not declared as any hreflang variant")

    reciprocity_problems = []
    if check_reciprocity and decls:
        targets = [d for d in decls if d["href"].rstrip("/") != self_url]

        def _check_one(d):
            try:
                r = fetch(d["href"], timeout=15)
                back = (extract_from_html(r.text, d["href"])
                        + extract_from_headers(dict(r.headers), d["href"]))
                back_hrefs = {b["href"].rstrip("/") for b in back}
                if self_url not in back_hrefs:
                    return {"target": d["href"], "lang": d["lang"],
                            "missing_return_link": True}
                return None
            except Exception as e:
                return {"target": d["href"], "lang": d["lang"], "error": str(e)}

        with ThreadPoolExecutor(max_workers=min(8, max(1, len(targets)))) as pool:
            for fut in as_completed(pool.submit(_check_one, d) for d in targets):
                problem = fut.result()
                if problem:
                    reciprocity_problems.append(problem)

    return {"issues": issues, "reciprocity_problems": reciprocity_problems}


def _severity_for(text: str) -> str:
    t = text.lower()
    if "self-reference" in t or "invalid hreflang" in t:
        return "P1"
    return "P2"


def main() -> int:
    ap = argparse.ArgumentParser(description="Hreflang checker")
    ap.add_argument("url")
    ap.add_argument("--check-reciprocity", action="store_true")
    ap.add_argument("--allow-private", action="store_true")
    args = ap.parse_args()

    try:
        r = fetch(args.url, allow_private=args.allow_private)
    except Exception as e:
        print(json.dumps(result_envelope(args.url, None, "hreflang_checker.py",
                                         error=str(e), issues=[]), indent=2))
        return 1

    decls = extract_from_html(r.text, r.url) + extract_from_headers(dict(r.headers), r.url)
    validation = validate(args.url, decls, args.check_reciprocity)

    issues = [finding(_severity_for(s), s) for s in validation["issues"]]
    for problem in validation["reciprocity_problems"]:
        if problem.get("missing_return_link"):
            issues.append(finding("P1",
                f"non-reciprocal hreflang: {problem['target']} does not link back"))
        elif problem.get("error"):
            issues.append(finding("P2",
                f"could not verify reciprocity for {problem['target']}: {problem['error']}"))

    out = result_envelope(
        args.url, r, "hreflang_checker.py",
        declarations_count=len(decls),
        languages=sorted({d["lang"] for d in decls}),
        declarations=decls,
        reciprocity_problems=validation["reciprocity_problems"],
        issues=issues,
    )
    print(json.dumps(out, indent=2, ensure_ascii=False))
    return 2 if issues else 0


if __name__ == "__main__":
    sys.exit(main())

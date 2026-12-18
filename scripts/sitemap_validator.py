#!/usr/bin/env python3
"""XML sitemap deterministic validator.

Fetches a sitemap URL (or auto-discovers /sitemap.xml), follows sitemap-index
recursively, and reports XML validity, URL counts vs protocol limits (50k /
50 MiB), HTTPS-only, lastmod sanity, deprecated <priority>/<changefreq>,
sample HTTP status, and optional robots.txt cross-reference.

Exit codes: 0 = clean, 1 = fetch failed, 2 = issues found.
Usage: sitemap_validator.py <sitemap_url_or_domain> [--sample N] [--check-robots]
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor, as_completed
from urllib.parse import urlparse

from _fetch import fetch, finding, result_envelope

_PROTOCOL_URL_LIMIT = 50_000
_PROTOCOL_SIZE_LIMIT_BYTES = 50 * 1024 * 1024
_LASTMOD_RE = re.compile(
    r"^\d{4}-\d{2}-\d{2}(?:T\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:\d{2})?)?$"
)


def normalize_target(target: str) -> str:
    """Accept either a sitemap URL or a domain; return a sitemap URL to try."""
    if not target.startswith(("http://", "https://")):
        target = "https://" + target
    if "sitemap" in target.lower() or target.endswith(".xml"):
        return target
    return target.rstrip("/") + "/sitemap.xml"


def _local(tag: str) -> str:
    return tag.split("}")[-1].lower()


def _parse_sitemap(text: str) -> dict:
    """Parse one sitemap document. Returns {kind, entries, issues}."""
    try:
        root = ET.fromstring(text)
    except ET.ParseError as e:
        return {"parse_error": str(e)}

    root_kind = _local(root.tag)

    if root_kind == "sitemapindex":
        entries = []
        for sm in root:
            if _local(sm.tag) != "sitemap":
                continue
            loc = lastmod = None
            for child in sm:
                name = _local(child.tag)
                if name == "loc":
                    loc = (child.text or "").strip()
                elif name == "lastmod":
                    lastmod = (child.text or "").strip()
            if loc:
                entries.append({"loc": loc, "lastmod": lastmod or None})
        return {"kind": "sitemapindex", "entries": entries, "issues": []}

    if root_kind == "urlset":
        entries = []
        for u in root:
            if _local(u.tag) != "url":
                continue
            loc = lastmod = None
            has_priority = has_changefreq = False
            for child in u:
                name = _local(child.tag)
                if name == "loc":
                    loc = (child.text or "").strip()
                elif name == "lastmod":
                    lastmod = (child.text or "").strip()
                elif name == "priority":
                    has_priority = True
                elif name == "changefreq":
                    has_changefreq = True
            if loc:
                entries.append({"loc": loc, "lastmod": lastmod or None,
                                "has_priority": has_priority,
                                "has_changefreq": has_changefreq})
        return {"kind": "urlset", "entries": entries, "issues": []}

    return {"kind": "unknown", "entries": [],
            "issues": ["root element is neither <urlset> nor <sitemapindex>"]}


def _check_url_status(url: str, allow_private: bool = False):
    """Return (url, status_or_None, error_or_None)."""
    try:
        r = fetch(url, timeout=10, allow_private=allow_private)
        return url, r.status_code, None
    except Exception as e:
        return url, None, str(e)


def _validate_entries(entries: list) -> dict:
    """Run per-urlset checks. Returns counters plus a readable issues list."""
    https_violations = [e["loc"] for e in entries if e["loc"].startswith("http://")]
    bad_lastmod = [e["loc"] for e in entries
                   if e["lastmod"] and not _LASTMOD_RE.match(e["lastmod"])]
    priority_uses = [e["loc"] for e in entries if e.get("has_priority")]
    changefreq_uses = [e["loc"] for e in entries if e.get("has_changefreq")]

    lastmods = [e["lastmod"] for e in entries if e["lastmod"]]
    all_identical_lastmod = (
        len(entries) > 10
        and len(set(lastmods)) == 1
        and len(lastmods) == len(entries)
    )
    no_lastmod_at_all = len(entries) > 5 and not lastmods

    issues = []
    if https_violations:
        issues.append(f"non-https URLs in sitemap ({len(https_violations)} found)")
    if bad_lastmod:
        issues.append(f"malformed lastmod values ({len(bad_lastmod)} found)")
    if priority_uses:
        issues.append(f"deprecated <priority> tag on {len(priority_uses)} URLs")
    if changefreq_uses:
        issues.append(f"deprecated <changefreq> tag on {len(changefreq_uses)} URLs")
    if all_identical_lastmod:
        issues.append("all lastmod values identical — bulk-update smell")
    if no_lastmod_at_all:
        issues.append("no lastmod values anywhere in the sitemap")

    return {
        "non_https_urls": https_violations[:20],
        "non_https_url_count": len(https_violations),
        "malformed_lastmod_urls": bad_lastmod[:20],
        "malformed_lastmod_count": len(bad_lastmod),
        "priority_tag_usage_count": len(priority_uses),
        "changefreq_tag_usage_count": len(changefreq_uses),
        "all_lastmod_identical": all_identical_lastmod,
        "missing_lastmod_entirely": no_lastmod_at_all,
        "issues": issues,
    }


def _check_robots_reference(domain: str, sitemap_url: str, allow_private: bool = False) -> dict:
    """Optional cross-check: is the sitemap declared in /robots.txt?"""
    try:
        r = fetch(f"{domain}/robots.txt", timeout=10, allow_private=allow_private)
        if r.status_code != 200:
            return {"robots_status": r.status_code, "referenced_in_robots": None}
        referenced = sitemap_url in r.text
        return {"robots_status": 200, "referenced_in_robots": referenced}
    except Exception as e:
        return {"robots_status": None, "robots_error": str(e),
                "referenced_in_robots": None}


def _severity_for(text: str) -> str:
    t = text.lower()
    if "protocol limit" in t:
        return "P0"
    if "non-https" in t or "non-200" in t or "malformed" in t:
        return "P1"
    return "P2"


def main() -> int:
    ap = argparse.ArgumentParser(description="XML sitemap validator")
    ap.add_argument("target")
    ap.add_argument("--sample", type=int, default=20,
                    help="number of URLs to HTTP-check (default: 20)")
    ap.add_argument("--check-robots", action="store_true",
                    help="cross-reference against /robots.txt Sitemap: directives")
    ap.add_argument("--allow-private", action="store_true")
    args = ap.parse_args()

    sitemap_url = normalize_target(args.target)
    domain_root = f"{urlparse(sitemap_url).scheme}://{urlparse(sitemap_url).netloc}"

    try:
        r = fetch(sitemap_url, timeout=15, allow_private=args.allow_private)
    except Exception as e:
        print(json.dumps(result_envelope(args.target, None, "sitemap_validator.py",
                                         error=str(e), issues=[]), indent=2))
        return 1

    if r.status_code != 200:
        print(json.dumps(result_envelope(
            args.target, r, "sitemap_validator.py",
            error=f"HTTP {r.status_code}", issues=[]), indent=2))
        return 1

    parsed = _parse_sitemap(r.text)
    byte_size = len(r.text.encode("utf-8"))
    out = {
        "url": sitemap_url,
        "byte_size": byte_size,
        "kind": parsed.get("kind"),
        "exceeds_size_limit": byte_size > _PROTOCOL_SIZE_LIMIT_BYTES,
    }

    if parsed.get("parse_error"):
        out["issues"] = [finding("P1", f"XML parse error: {parsed['parse_error']}")]
        out.update(result_envelope(args.target, r, "sitemap_validator.py"))
        out.update({"url": sitemap_url, "byte_size": byte_size,
                    "kind": parsed.get("kind"), "parse_error": parsed["parse_error"]})
        print(json.dumps(out, indent=2, ensure_ascii=False))
        return 2

    all_url_entries = []
    if parsed["kind"] == "sitemapindex":
        out["child_sitemaps"] = [e["loc"] for e in parsed["entries"]]
        child_results = []
        for child in parsed["entries"]:
            try:
                cr = fetch(child["loc"], timeout=15, allow_private=args.allow_private)
                if cr.status_code == 200:
                    child_parsed = _parse_sitemap(cr.text)
                    if child_parsed.get("kind") == "urlset":
                        all_url_entries.extend(child_parsed["entries"])
                        child_results.append({"url": child["loc"],
                                              "url_count": len(child_parsed["entries"]),
                                              "byte_size": len(cr.text.encode("utf-8"))})
                    else:
                        child_results.append({"url": child["loc"],
                                              "warning": "nested index or unknown"})
                else:
                    child_results.append({"url": child["loc"],
                                          "error": f"HTTP {cr.status_code}"})
            except Exception as e:
                child_results.append({"url": child["loc"], "error": str(e)})
        out["children"] = child_results
    elif parsed["kind"] == "urlset":
        all_url_entries = parsed["entries"]

    out["total_url_count"] = len(all_url_entries)
    out["exceeds_url_limit_per_file"] = (
        parsed["kind"] == "urlset" and len(all_url_entries) > _PROTOCOL_URL_LIMIT
    )

    if all_url_entries:
        out["validation"] = _validate_entries(all_url_entries)

    if all_url_entries and args.sample > 0:
        sample_urls = [e["loc"] for e in all_url_entries[:args.sample]]
        status_results = {}
        with ThreadPoolExecutor(max_workers=8) as pool:
            futures = [pool.submit(_check_url_status, u, args.allow_private)
                       for u in sample_urls]
            for fut in as_completed(futures):
                url, status, err = fut.result()
                status_results[url] = {"status": status, "error": err}
        out["sample_status_check"] = {
            "sampled": len(sample_urls),
            "non_200_count": sum(1 for v in status_results.values()
                                 if v["status"] not in (None, 200)),
            "errors_count": sum(1 for v in status_results.values() if v["error"]),
            "non_200_urls": [u for u, v in status_results.items()
                             if v["status"] is not None and v["status"] != 200][:20],
        }

    if args.check_robots:
        out["robots_cross_check"] = _check_robots_reference(
            domain_root, sitemap_url, args.allow_private)

    issue_strings = []
    v = out.get("validation", {})
    issue_strings.extend(v.get("issues", []))
    if out.get("exceeds_url_limit_per_file"):
        issue_strings.append("urlset exceeds 50k URL protocol limit")
    if out.get("exceeds_size_limit"):
        issue_strings.append("sitemap exceeds 50 MiB protocol limit")
    if out.get("sample_status_check", {}).get("non_200_count", 0) > 0:
        issue_strings.append("sampled URLs return non-200")

    issues = [finding(_severity_for(s), s) for s in issue_strings]
    envelope = result_envelope(args.target, r, "sitemap_validator.py")
    out["issues"] = issues
    out.update({k: envelope[k] for k in ("target", "final_url", "http_status",
                                         "checker", "skill_version", "generated_at")})
    print(json.dumps(out, indent=2, ensure_ascii=False))
    return 2 if issues else 0


if __name__ == "__main__":
    sys.exit(main())

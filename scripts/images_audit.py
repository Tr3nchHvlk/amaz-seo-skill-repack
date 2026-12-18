#!/usr/bin/env python3
"""Image-optimization deterministic audit for a single page.

Reports alt-text coverage, format mix (WebP/AVIF target), width/height for
CLS, lazy-loading on below-fold images, and file-size flags.

Exit codes: 0 = no critical issues, 1 = fetch failed, 2 = issues found.
Usage: images_audit.py <url> [--no-size-probe] [--allow-private]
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

_SIZE_WARN = 200 * 1024
_SIZE_CRIT = 500 * 1024
_NEXT_GEN_TARGET_PCT = 70
_CSS_URL_RE = re.compile(
    r'background(?:-image)?\s*:\s*url\(["\']?([^"\')]+)["\']?\)', re.IGNORECASE)


def _format_from_url(url: str):
    """Guess image format from URL extension or query."""
    path = urlparse(url).path.lower()
    for ext in ("avif", "webp", "jpg", "jpeg", "png", "gif", "svg"):
        if path.endswith("." + ext) or f".{ext}?" in url.lower():
            return "jpeg" if ext == "jpg" else ext
    return None


class _ImageCollector(HTMLParser):
    def __init__(self, base_url: str):
        super().__init__(convert_charrefs=True)
        self.base_url = base_url
        self.out = []

    def handle_starttag(self, tag, attrs):
        a = {k: (v or "") for k, v in attrs}
        if tag == "img":
            src = a.get("src") or a.get("data-src") or ""
            if not src or src.startswith("data:"):
                return
            self.out.append({
                "src": urljoin(self.base_url, src),
                "alt": a.get("alt"),
                "alt_present": "alt" in a,
                "width": a.get("width") or None,
                "height": a.get("height") or None,
                "loading": (a.get("loading") or "").lower() or None,
                "fetchpriority": (a.get("fetchpriority") or "").lower() or None,
                "srcset": a.get("srcset") or None,
                "from": "img",
            })
        elif tag == "source":
            srcset = a.get("srcset")
            if not srcset:
                return
            first_src = srcset.split(",")[0].strip().split()[0]
            if first_src and not first_src.startswith("data:"):
                self.out.append({
                    "src": urljoin(self.base_url, first_src),
                    "alt": None, "alt_present": False,
                    "width": None, "height": None,
                    "loading": None, "fetchpriority": None,
                    "srcset": srcset,
                    "from": "source",
                })
        if a.get("style"):
            for match in _CSS_URL_RE.finditer(a["style"]):
                url = match.group(1)
                if url.startswith("data:"):
                    continue
                self.out.append({
                    "src": urljoin(self.base_url, url),
                    "alt": None, "alt_present": False,
                    "width": None, "height": None,
                    "loading": None, "fetchpriority": None,
                    "srcset": None,
                    "from": "css-background",
                })


def _extract_images(html: str, base_url: str) -> list:
    c = _ImageCollector(base_url)
    c.feed(html)
    c.close()
    seen = set()
    dedup = []
    for img in c.out:
        if img["src"] in seen:
            continue
        seen.add(img["src"])
        dedup.append(img)
    return dedup


class _CountingRedirect(HTTPRedirectHandler):
    def __init__(self):
        self.count = 0

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        self.count += 1
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _probe_size(url: str):
    """HEAD probe, return (Content-Length or None, error or None)."""
    try:
        handler = _CountingRedirect()
        opener = build_opener(handler)
        req = Request(url, headers={"User-Agent":
            "Mozilla/5.0 (compatible; amazing-seo-skill/images-audit)"}, method="HEAD")
        try:
            with opener.open(req, timeout=10) as r:
                cl = r.headers.get("Content-Length")
        except HTTPError as e:
            cl = e.headers.get("Content-Length") if e.headers else None
        return (int(cl) if cl else None, None)
    except (URLError, OSError, ValueError) as e:
        return (None, str(e)[:120])


def main() -> int:
    ap = argparse.ArgumentParser(description="Image optimization audit")
    ap.add_argument("url")
    ap.add_argument("--max-images", type=int, default=100)
    ap.add_argument("--no-size-probe", action="store_true",
                    help="skip HEAD probe of every image — much faster")
    ap.add_argument("--workers", type=int, default=8)
    ap.add_argument("--allow-private", action="store_true")
    args = ap.parse_args()

    try:
        r = fetch(args.url, timeout=15, allow_private=args.allow_private)
    except Exception as e:
        print(json.dumps(result_envelope(args.url, None, "images_audit.py",
                                         error=str(e), issues=[]), indent=2))
        return 1

    images = _extract_images(r.text, r.url)[:args.max_images]
    for img in images:
        img["format"] = _format_from_url(img["src"])

    if not args.no_size_probe and images:
        with ThreadPoolExecutor(max_workers=args.workers) as pool:
            future_map = {pool.submit(_probe_size, i["src"]): i for i in images}
            for fut in as_completed(future_map):
                img = future_map[fut]
                size, err = fut.result()
                img["bytes"] = size
                img["probe_error"] = err

    total = len(images)
    if total == 0:
        out = result_envelope(args.url, r, "images_audit.py",
                              total_images=0, issues=[])
        print(json.dumps(out, indent=2, ensure_ascii=False))
        return 0

    missing_alt = [i for i in images if not i["alt_present"] and i["from"] == "img"]
    empty_alt = [i for i in images if i["alt"] == "" and i["from"] == "img"]
    with_alt = [i for i in images if i["alt"] and i["from"] == "img"]
    img_count = sum(1 for i in images if i["from"] == "img")

    fmt_count = {}
    for i in images:
        fmt = i.get("format") or "unknown"
        fmt_count[fmt] = fmt_count.get(fmt, 0) + 1
    next_gen = sum(fmt_count.get(f, 0) for f in ("webp", "avif", "svg"))
    next_gen_pct = round(100 * next_gen / total)

    needs_dims = [i for i in images if i["from"] in ("img", "source")]
    missing_dims = [i for i in needs_dims if not i["width"] or not i["height"]]

    img_only = [i for i in images if i["from"] == "img"]
    below_fold = img_only[3:]
    not_lazy = [i for i in below_fold if i["loading"] != "lazy"]

    big = [i for i in images if i.get("bytes") and i["bytes"] >= _SIZE_WARN]
    huge = [i for i in images if i.get("bytes") and i["bytes"] >= _SIZE_CRIT]
    png_photographs = [
        i for i in images
        if i.get("format") == "png" and i.get("bytes") and i["bytes"] > 100 * 1024
    ]

    coverage_pct = round(100 * len(with_alt) / img_count) if img_count else 100
    issues = []
    if img_count and coverage_pct < 90:
        issues.append(finding("P1",
            f"alt coverage {coverage_pct}% ({len(missing_alt)}/{img_count} <img> missing alt) — accessibility + Image Search impact",
            {"sample_urls": [i["src"] for i in missing_alt[:5]]}))
    if missing_dims:
        issues.append(finding("P2",
            f"{len(missing_dims)} images without width/height — CLS regression risk",
            {"sample_urls": [i["src"] for i in missing_dims[:5]]}))
    if huge:
        issues.append(finding("P1",
            f"{len(huge)} images >= 500KB — LCP regression almost certain",
            {"samples": [{"src": i["src"], "bytes": i["bytes"]} for i in huge[:5]]}))
    elif big:
        issues.append(finding("P2",
            f"{len(big)} images >= 200KB — LCP hit on slow networks",
            {"samples": [{"src": i["src"], "bytes": i["bytes"]} for i in big[:5]]}))
    if next_gen_pct < _NEXT_GEN_TARGET_PCT:
        issues.append(finding("P2",
            f"only {next_gen_pct}% next-gen format (WebP/AVIF/SVG); target >= {_NEXT_GEN_TARGET_PCT}%"))
    if png_photographs:
        issues.append(finding("P2",
            f"{len(png_photographs)} large PNGs that look like photos — convert to JPEG/WebP"))
    if below_fold and len(not_lazy) > len(below_fold) * 0.5:
        issues.append(finding("P2",
            f'{len(not_lazy)}/{len(below_fold)} below-fold images missing loading="lazy"'))

    out = result_envelope(
        args.url, r, "images_audit.py",
        total_images=total,
        image_sources={
            "img_tag": img_count,
            "source_tag": sum(1 for i in images if i["from"] == "source"),
            "css_background": sum(1 for i in images if i["from"] == "css-background"),
        },
        alt_coverage={
            "img_tag_total": img_count,
            "missing_alt_attr": len(missing_alt),
            "empty_alt_decorative": len(empty_alt),
            "has_alt_text": len(with_alt),
            "coverage_pct": coverage_pct,
        },
        format_mix=fmt_count,
        next_gen_format_pct=next_gen_pct,
        dimensions={"needs_dims": len(needs_dims), "missing_dims": len(missing_dims)},
        lazy_loading={"below_fold_estimate": len(below_fold),
                      "missing_lazy": len(not_lazy)},
        size_findings={"warn_count_200kb": len(big),
                       "critical_count_500kb": len(huge),
                       "png_photographs": len(png_photographs)},
        samples={
            "missing_alt": [i["src"] for i in missing_alt[:5]],
            "missing_dims": [i["src"] for i in missing_dims[:5]],
            "huge_images": [{"src": i["src"], "bytes": i["bytes"]} for i in huge[:5]],
            "png_photographs": [{"src": i["src"], "bytes": i["bytes"]}
                                for i in png_photographs[:5]],
        },
        issues=issues,
    )
    print(json.dumps(out, indent=2, ensure_ascii=False))
    return 2 if issues else 0


if __name__ == "__main__":
    sys.exit(main())

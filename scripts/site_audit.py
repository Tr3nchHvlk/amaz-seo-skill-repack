#!/usr/bin/env python3
"""Site-wide audit: sample sitemap URLs, run page_score per URL, aggregate.

Replaces the source's tools/site_audit.sh + crawl dispatcher. There is no
deep crawler: sampling depth is the --limit knob.

Exit codes: 0 = done, 1 = sitemap fetch failed.
Usage: site_audit.py <domain> [--limit N] [--no-psi] [--format markdown|json]
"""
from __future__ import annotations

import argparse
import json
import statistics
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from sitemap_validator import _parse_sitemap
from _fetch import fetch

SCRIPTS_DIR = Path(__file__).resolve().parent
PY = sys.executable


def fetch_sitemap_urls(domain: str, limit: int, allow_private: bool = False) -> list:
    if not domain.startswith("http"):
        domain = "https://" + domain
    sitemap_url = domain.rstrip("/") + "/sitemap.xml"
    resp = fetch(sitemap_url, allow_private=allow_private)
    if resp.status_code != 200:
        raise SystemExit(f"exit 1: cannot fetch {sitemap_url} (HTTP {resp.status_code})")
    parsed = _parse_sitemap(resp.text)
    locs = [e["loc"] for e in parsed["entries"]]
    if parsed["kind"] == "sitemapindex":
        locs = []
        for child in parsed["entries"][:5]:
            child_resp = fetch(child["loc"], allow_private=allow_private)
            if child_resp.status_code == 200:
                locs.extend(e["loc"] for e in _parse_sitemap(child_resp.text)["entries"])
    if not locs:
        raise SystemExit("exit 1: sitemap contains no URLs")
    if len(locs) <= limit:
        return locs
    step = len(locs) / limit
    return [locs[int(i * step)] for i in range(limit)]


def run_page_score(url: str, extra_args: list) -> dict:
    cmd = [PY, str(SCRIPTS_DIR / "page_score.py"), url, "--format", "json"] + extra_args
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=300)
        return json.loads(proc.stdout)
    except (subprocess.TimeoutExpired, json.JSONDecodeError) as exc:
        return {"target": url, "score": None, "issues": [], "error": str(exc)}


def aggregate_site(page_summaries: list) -> dict:
    scored = [p for p in page_summaries if p.get("score") is not None]
    scores = [p["score"] for p in scored]
    mean = statistics.fmean(scores) if scores else 0.0
    stdev = statistics.pstdev(scores) if len(scores) > 1 else 0.0
    underperformers = [p["url"] for p in scored if p["score"] < mean - stdev]
    counts: dict = {}
    for page in page_summaries:
        for issue in page.get("issues", []):
            entry = counts.setdefault(issue["text"], {
                "text": issue["text"], "severity": issue["severity"], "count": 0,
            })
            entry["count"] += 1
    recurring = sorted(
        (e for e in counts.values() if e["count"] >= 2),
        key=lambda e: (-e["count"], e["text"]),
    )
    return {
        "pages_audited": len(page_summaries),
        "site_score": round(mean, 1),
        "underperformers": underperformers,
        "recurring": recurring,
        "per_page": [
            {"url": p["url"], "score": p.get("score"),
             "worst": min((i["severity"] for i in p.get("issues", [])), default=None)}
            for p in page_summaries
        ],
    }


def _render_markdown(domain: str, summary: dict) -> str:
    lines = [
        f"# Site Audit Report — {domain}",
        "",
        f"**Site Score: {summary['site_score']}/100** "
        f"(mean of {summary['pages_audited']} sampled pages)",
        "",
        "_Site-level categories unavailable — see per-page JSON._",
        "",
        "## Recurring findings (across pages)",
    ]
    if summary["recurring"]:
        lines += ["", "| Severity | Finding | Pages |", "|----------|---------|-------|"]
        for e in summary["recurring"]:
            lines.append(f"| {e['severity']} | {e['text']} | {e['count']} |")
    else:
        lines.append("")
        lines.append("None recurring — findings are page-specific.")

    lines += ["", "## Under-performers (>1σ below mean)"]
    if summary["underperformers"]:
        lines += [f"- {u}" for u in summary["underperformers"]]
    else:
        lines.append("None.")

    lines += ["", "## Per-page summary"]
    for p in summary["per_page"]:
        worst = f" worst={p['worst']}" if p.get("worst") else ""
        lines.append(f"- {p['url']} — score {p['score']}{worst}")
    return "\n".join(lines)


def main() -> int:
    ap = argparse.ArgumentParser(description="Sitemap-sampled site audit")
    ap.add_argument("domain")
    ap.add_argument("--limit", type=int, default=20)
    ap.add_argument("--no-psi", action="store_true",
                    help="skip the CWV slot in page_score (flag name kept for "
                         "source CLI compatibility)")
    ap.add_argument("--allow-private", action="store_true")
    ap.add_argument("--format", choices=["markdown", "json"], default="markdown")
    args = ap.parse_args()

    urls = fetch_sitemap_urls(args.domain, args.limit, args.allow_private)
    extra_args = []
    if args.no_psi:
        extra_args.append("--no-psi")
    if args.allow_private:
        extra_args.append("--allow-private")

    page_summaries = []
    with ThreadPoolExecutor(max_workers=4) as pool:
        futures = [pool.submit(run_page_score, u, extra_args) for u in urls]
        for fut in futures:
            data = fut.result()
            page_summaries.append({
                "url": data.get("target"),
                "score": data.get("score"),
                "issues": data.get("issues", []),
                "error": data.get("error"),
            })

    summary = aggregate_site(page_summaries)
    if args.format == "json":
        print(json.dumps({"domain": args.domain, "summary": summary,
                          "pages": page_summaries}, indent=2, ensure_ascii=False))
    else:
        print(_render_markdown(args.domain, summary))
    return 0


if __name__ == "__main__":
    sys.exit(main())

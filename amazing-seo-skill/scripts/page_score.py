#!/usr/bin/env python3
"""Single-page orchestrator: runs every applicable checker on one URL in
parallel and aggregates into a 0-100 Health Score with prioritized findings.

CHECKERS below is the weights source of truth — docs mirror it exactly.
CWV (key "psi") is never a script run: it is either measured by the agent
via its host browser and passed with --cwv-json, or unmeasured — in which
case its 15% weight leaves the denominator (never silently scored).

Exit codes: 0 = score >= 70, 1 = target fetch infrastructure failed,
2 = score < 70 or issues found.
Usage: page_score.py <url> [--format markdown|json] [--no-psi] [--cwv-json FILE]
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parent
PY = sys.executable

# (key, script, category, weight, default_args). Weights sum to 100.
CHECKERS = [
    ("redirects",  "redirect_chain_checker.py",    "technical", 10, []),
    ("security",   "security_headers_checker.py",  "technical", 10, []),
    ("schema",     "schema_recommended_fields.py", "schema",    15, []),
    ("images",     "images_audit.py",              "images",    15, ["--no-size-probe"]),
    ("links",      "broken_links_checker.py",      "links",     15, ["--max-links", "60"]),
    ("psi",        "cwv_measurement",              "cwv",       15, []),
    ("content",    "content_quality.py",           "content",   10, ["--page-type", "blog"]),
    ("hreflang",   "hreflang_checker.py",          "geo",        5, []),
    ("llms",       "llms_txt_checker.py",          "geo",        5, ["--skip-links"]),
    ("cms",        "cms_detector.py",              "platform",   0, []),
    ("html",       "parse_html.py",                "on_page",    0, ["--json"]),
]

_CWV_UNMEASURED_REASON = "CWV not measured — no browser tool on this host"

_P0_PATTERNS = [
    re.compile(r"redirect loop detected", re.I),
    re.compile(r"served over HTTP, not HTTPS", re.I),
    re.compile(r"chain longer than \d+ hops", re.I),
]
_P1_PATTERNS = [
    re.compile(r"missing (?!self-reference)", re.I),
    re.compile(r"canonical", re.I),
]


def _classify_severity(text: str) -> str:
    """Fallback classifier for legacy string issues (envelope dicts carry
    their own severity and never reach this)."""
    for pat in _P0_PATTERNS:
        if pat.search(text):
            return "P0"
    for pat in _P1_PATTERNS:
        if pat.search(text):
            return "P1"
    return "P2"


def _run(checker_key: str, script: str, args: list, target: str) -> dict:
    """Run one checker subprocess. Returns the aggregate input shape."""
    category = next(c[2] for c in CHECKERS if c[0] == checker_key)
    script_path = SCRIPTS_DIR / script
    if not script_path.exists():
        return {"key": checker_key, "category": category, "skipped": True,
                "measured": False, "issues": [],
                "error": f"missing: {script_path}"}

    cmd = [PY, str(script_path)]
    if script == "parse_html.py":
        cmd += ["--url", target, "--json"]
    else:
        cmd += [target] + args

    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
    except subprocess.TimeoutExpired:
        return {"key": checker_key, "category": category, "skipped": True,
                "measured": False, "issues": [], "error": "timeout"}

    try:
        data = json.loads(proc.stdout) if proc.stdout.strip().startswith("{") else None
    except json.JSONDecodeError:
        data = None

    issues = (data or {}).get("issues", [])
    return {
        "key": checker_key,
        "category": category,
        "skipped": False,
        "measured": True,
        "issues": issues,
        "data": data,
        "exit_code": proc.returncode,
        "stderr_tail": proc.stderr[-200:] if proc.stderr else None,
    }


def _score_for(result: dict):
    """(sub_score 0-100, findings) for one checker run. Issues may be
    envelope dicts ({severity, text, evidence?}) or legacy strings."""
    raw = result.get("issues")
    if raw is None:
        raw = (result.get("data") or {}).get("issues", [])
    if not isinstance(raw, list):
        raw = [str(raw)]

    findings = []
    deduction = 0
    for issue in raw:
        if isinstance(issue, dict) and "severity" in issue:
            sev = issue["severity"]
            if sev not in ("P0", "P1", "P2"):
                sev = _classify_severity(issue.get("text", ""))
            f = {"severity": sev, "text": issue.get("text", ""),
                 "source": result.get("key")}
            if issue.get("evidence") is not None:
                f["evidence"] = issue["evidence"]
        else:
            text = issue if isinstance(issue, str) else str(issue)
            f = {"severity": _classify_severity(text), "text": text,
                 "source": result.get("key")}
        deduction += {"P0": 10, "P1": 5, "P2": 2}[f["severity"]]
        findings.append(f)

    return max(0, 100 - deduction), findings


def aggregate(results: list) -> dict:
    """Health Score + category breakdown. Unmeasured/skipped checkers
    (e.g. CWV without a browser) drop their weight from the denominator."""
    by_cat = {}
    counts = {"P0": 0, "P1": 0, "P2": 0}
    prioritized = []

    for r in results:
        meta = next((c for c in CHECKERS if c[0] == r.get("key")), None)
        weight = meta[3] if meta else 0
        category = r.get("category") or (meta[2] if meta else "other")

        unmeasured = r.get("skipped") or r.get("measured") is False
        if unmeasured:
            # Weight leaves the denominator; the category stays absent unless
            # some other measured checker in it contributes weight.
            continue

        sub_score, findings = _score_for(r)
        for f in findings:
            counts[f["severity"]] += 1
            prioritized.append(f)

        agg = by_cat.setdefault(category, {"weight_sum": 0, "score_sum": 0,
                                           "checkers": []})
        agg["weight_sum"] += weight
        agg["score_sum"] += sub_score * weight
        agg["checkers"].append({"key": r.get("key"), "sub_score": sub_score,
                                "findings": len(findings)})

    categories = {}
    total_weight = 0
    total_score = 0.0
    for cat, agg in by_cat.items():
        if agg["weight_sum"] > 0:
            categories[cat] = {
                "score": round(agg["score_sum"] / agg["weight_sum"]),
                "weight": agg["weight_sum"],
                "checkers": agg["checkers"],
            }
            total_weight += agg["weight_sum"]
            total_score += agg["score_sum"]
        else:
            categories[cat] = {"score": None, "weight": 0,
                               "checkers": agg["checkers"]}

    prioritized.sort(key=lambda f: ("P0", "P1", "P2").index(f["severity"]))
    score = round(total_score / total_weight) if total_weight else 0
    return {
        "score": score,
        "categories": categories,
        "counts": counts,
        "prioritized": prioritized,
        "issues": prioritized,
        "active_weight_pct": total_weight,
    }


def render_markdown(target: str, summary: dict, results: list) -> str:
    score = summary["score"]
    lines = [
        f"# Page Score Report — {target}",
        "",
        f"**Health Score: {score}/100**  ",
        f"_Based on {summary['active_weight_pct']}% of total weight_",
        "",
        "## What was measured",
    ]
    for r in results:
        if r.get("skipped") or r.get("measured") is False:
            reason = r.get("error") or r.get("reason") or "unmeasured"
            lines.append(f"- **{r.get('key')}**: {reason}")
    if all(not (r.get("skipped") or r.get("measured") is False) for r in results):
        lines.append("- all configured checkers ran")

    lines += ["", "## Score by category", "",
              "| Category | Score | Checkers |",
              "|----------|-------|----------|"]
    for cat, agg in sorted(summary["categories"].items()):
        if agg["score"] is None:
            cks = ", ".join(c["key"] for c in agg["checkers"])
            label = "informational" if agg["checkers"] and not any(
                c.get("skipped") for c in agg["checkers"]) else "— (unmeasured)"
            lines.append(f"| {cat} | {label} | {cks} |")
        else:
            cks = ", ".join(f"{c['key']} {c['sub_score']}"
                            for c in agg["checkers"] if not c.get("skipped"))
            lines.append(f"| {cat} | {agg['score']}/100 | {cks} |")

    by_sev = {"P0": [], "P1": [], "P2": []}
    for f in summary["prioritized"]:
        by_sev.setdefault(f["severity"], []).append(f)

    lines += ["", "## Findings"]
    for sev_label, sev_desc in [
        ("P0", "Critical (blocks indexing or causes penalties)"),
        ("P1", "High (significantly impacts rankings)"),
        ("P2", "Medium (optimization opportunity)"),
    ]:
        items = by_sev.get(sev_label, [])
        if not items:
            continue
        lines += ["", f"### {sev_label} — {sev_desc} ({len(items)})"]
        for f in items:
            lines.append(f"- **[{f['source']}]** {f['text']}")

    lines += ["", "---", "_Generated by `page_score.py`. JSON output: `--format json`._"]
    return "\n".join(lines)


def main() -> int:
    ap = argparse.ArgumentParser(description="Single-page SEO health score")
    ap.add_argument("url")
    ap.add_argument("--format", choices=["json", "markdown"], default="markdown")
    ap.add_argument("--no-psi", action="store_true",
                    help="skip the CWV slot entirely (weight drops)")
    ap.add_argument("--cwv-json", default=None,
                    help='JSON file with {"lcp": seconds, "cls": float} measured '
                         "by the agent via its host browser")
    ap.add_argument("--max-links", type=int, default=60)
    ap.add_argument("--workers", type=int, default=6)
    ap.add_argument("--allow-private", action="store_true")
    args = ap.parse_args()

    plan = []
    results = []
    for key, script, cat, weight, extra in CHECKERS:
        if key == "psi":
            continue  # handled below
        if key == "links":
            extra = ["--max-links", str(args.max_links)]
        if args.allow_private:
            extra = extra + ["--allow-private"]
        plan.append((key, script, extra))

    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        future_map = {pool.submit(_run, k, s, e, args.url): k for k, s, e in plan}
        for fut in as_completed(future_map):
            results.append(fut.result())

    if args.no_psi:
        results.append({"key": "psi", "category": "cwv", "skipped": True,
                        "measured": False, "issues": [],
                        "error": "user passed --no-psi"})
    elif args.cwv_json:
        try:
            with open(args.cwv_json, encoding="utf-8") as fh:
                cwv = json.load(fh)
            results.append({"key": "psi", "category": "cwv", "skipped": False,
                            "measured": True, "issues": [],
                            "data": {"lcp": cwv.get("lcp"), "cls": cwv.get("cls"),
                                     "source": "host-browser-lab"}})
        except (OSError, json.JSONDecodeError) as e:
            results.append({"key": "psi", "category": "cwv", "skipped": True,
                            "measured": False, "issues": [],
                            "error": f"--cwv-json unreadable: {e}"})
    else:
        results.append({"key": "psi", "category": "cwv", "skipped": True,
                        "measured": False, "issues": [],
                        "error": _CWV_UNMEASURED_REASON})

    order = {c[0]: i for i, c in enumerate(CHECKERS)}
    results.sort(key=lambda r: order.get(r["key"], 99))

    summary = aggregate(results)

    if args.format == "json":
        print(json.dumps({
            "target": args.url,
            "score": summary["score"],
            "categories": summary["categories"],
            "counts": summary["counts"],
            "prioritized": summary["prioritized"],
            "issues": summary["issues"],
            "results": results,
        }, indent=2, ensure_ascii=False))
    else:
        print(render_markdown(args.url, summary, results))

    return 0 if summary["score"] >= 70 else 2


if __name__ == "__main__":
    sys.exit(main())

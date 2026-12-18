#!/usr/bin/env python3
"""AEO citation probe via OpenRouter. One key, many models. Stdlib only.

For each query, ask N models whether/what they answer, then measure whether
the target domain is cited (URL or bare mention).

Key resolution order (ask-or-skip is the AGENT's job — this script exits 1
with a clear message when no key is found):
  1. OPENROUTER_API_KEY in the environment
  2. references/openrouter-api-key.txt (single line, never written by us)

Exit codes: 0 = ran clean, 1 = key-or-network failure / refused run,
2 = no model cited the domain.
Usage: aeo_openrouter.py <domain> "<query>" [more...] [--models M1,M2] [--max-queries N]
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from pathlib import Path
from typing import Callable, Optional
from urllib.request import Request, urlopen

OPENROUTER_URL = "https://openrouter.ai/api/v1/chat/completions"
KEY_FILE = Path(__file__).resolve().parent.parent / "references" / "openrouter-api-key.txt"
# Cross-provider defaults; override with --models or AEO_MODELS (comma-separated).
DEFAULT_MODELS = [
    "perplexity/sonar",
    "openai/gpt-4o-mini",
    "anthropic/claude-3.5-haiku",
    "google/gemini-flash-1.5",
    "x-ai/grok-2-1212",
]

_URL_RE = re.compile(r"https?://([a-z0-9.-]+\.[a-z]{2,})[^\s)\]\"']*", re.I)


def resolve_api_key(env=os.environ, key_file: Optional[Path] = KEY_FILE) -> Optional[str]:
    key = (env.get("OPENROUTER_API_KEY") or "").strip()
    if key:
        return key
    if key_file and key_file.exists():
        file_key = key_file.read_text(encoding="utf-8").strip()
        return file_key or None
    return None


def extract_citations(response_text: str, domain: str) -> list:
    """Unique cited URLs whose host contains the domain, plus one
    `mention:<domain>` marker when the bare domain appears outside those URLs."""
    text = response_text or ""
    cites, seen = [], set()
    stripped = text
    for match in _URL_RE.finditer(text):
        if domain.lower() in match.group(1).lower() and match.group(0) not in seen:
            seen.add(match.group(0))
            cites.append(match.group(0))
            stripped = stripped.replace(match.group(0), " ")
    if domain.lower() in stripped.lower():
        cites.append(f"mention:{domain}")
    return cites


def post_chat(api_key: str, model: str, prompt: str) -> dict:
    body = json.dumps({
        "model": model,
        "messages": [{"role": "user", "content": prompt}],
    }).encode("utf-8")
    req = Request(OPENROUTER_URL, data=body, method="POST", headers={
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    })
    with urlopen(req, timeout=60) as r:
        return json.loads(r.read().decode("utf-8"))


def probe(model: str, prompt: str, api_key: str, domain: str,
          poster: Callable = post_chat) -> dict:
    try:
        payload = poster(api_key, model, prompt)
        content = payload["choices"][0]["message"]["content"] or ""
        return {"model": model, "answered": True, "content": content,
                "cited": extract_citations(content, domain)}
    except Exception as exc:  # transport or shape failure — never abort the run
        return {"model": model, "answered": False, "content": "", "cited": [],
                "error": str(exc)}


def run_probe(domain: str, queries: list, models: list, api_key: str,
              poster: Callable = post_chat) -> dict:
    results = []
    citing_cells = 0
    total_cells = 0
    for query in queries:
        for model in models:
            out = probe(model, query, api_key, domain, poster=poster)
            total_cells += 1
            if out["cited"]:
                citing_cells += 1
            results.append({
                "model": model, "query": query,
                "answered": out["answered"], "cited": out["cited"],
                "error": out.get("error"),
            })
    citation_rate = round(100 * citing_cells / total_cells) if total_cells else 0
    issues = []
    if citation_rate == 0:
        for query in queries:
            issues.append({"severity": "P2",
                           "text": f"no model cited {domain} for {query!r}"})
    return {
        "domain": domain, "queries": queries, "models": models,
        "results": results, "citation_rate": citation_rate, "issues": issues,
    }


def _render_markdown(report: dict) -> str:
    lines = [
        f"# AEO Citation Probe — {report['domain']}",
        "",
        f"**Citation rate: {report['citation_rate']}%** "
        f"({len(report['models'])} models x {len(report['queries'])} queries)",
        "",
        "| Model | Query | Answered | Cited |",
        "|-------|-------|----------|-------|",
    ]
    for r in report["results"]:
        cited = ", ".join(r["cited"]) if r["cited"] else "—"
        lines.append(f"| {r['model']} | {r['query']} | {r['answered']} | {cited} |")
    if report["issues"]:
        lines += ["", "## Findings"]
        for i in report["issues"]:
            lines.append(f"- [{i['severity']}] {i['text']}")
    return "\n".join(lines)


def main() -> int:
    ap = argparse.ArgumentParser(description="AEO citation probe via OpenRouter")
    ap.add_argument("domain")
    ap.add_argument("queries", nargs="+")
    ap.add_argument("--models", default=None,
                    help="comma-separated model IDs (default: DEFAULT_MODELS)")
    ap.add_argument("--max-queries", type=int, default=5)
    ap.add_argument("--format", choices=["json", "markdown"], default="markdown")
    args = ap.parse_args()

    if len(args.queries) > args.max_queries:
        print("exit 1: refusing to run more queries than --max-queries "
              f"({len(args.queries)} > {args.max_queries}) — confirm the query "
              "count with the user first (each query x model is a billed call).",
              file=sys.stderr)
        return 1

    api_key = resolve_api_key()
    if not api_key:
        print(json.dumps({"error":
            "No OpenRouter key. Agent: ask the user for a key or explicit skip.",
            "issues": []}, indent=2))
        return 1

    if args.models:
        models = [m.strip() for m in args.models.split(",") if m.strip()]
    elif os.environ.get("AEO_MODELS"):
        models = [m.strip() for m in os.environ["AEO_MODELS"].split(",") if m.strip()]
    else:
        models = list(DEFAULT_MODELS)

    report = run_probe(args.domain, args.queries, models, api_key)

    if args.format == "json":
        print(json.dumps(report, indent=2, ensure_ascii=False))
    else:
        print(_render_markdown(report))
    return 2 if report["citation_rate"] == 0 else 0


if __name__ == "__main__":
    sys.exit(main())

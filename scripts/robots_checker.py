#!/usr/bin/env python3
"""robots.txt deterministic checker.

Fetches /robots.txt at a domain root and reports existence, sitemap
references, per-user-agent Allow/Disallow rules for standard search bots and
known AI/LLM crawlers, and common mistakes (directive typos, missing
wildcard group, blocking CSS/JS).

Exit codes: 0 = clean, 1 = fetch failed / file missing, 2 = issues found.
Usage: robots_checker.py <domain_or_url> [--allow-private]
"""
from __future__ import annotations

import argparse
import json
import sys
from urllib.parse import urlparse

from _fetch import fetch, finding, result_envelope

# AI crawler taxonomy: (token in robots.txt, owner, purpose). These literal
# tokens are robots.txt domain data — match them exactly as webmasters write them.
AI_CRAWLERS = [
    ("GPTBot",             "OpenAI",       "Training data crawl"),
    ("OAI-SearchBot",      "OpenAI",       "Search-in-ChatGPT index"),
    ("ChatGPT-User",       "OpenAI",       "User-triggered fetch in ChatGPT"),
    ("ClaudeBot",          "Anthropic",    "Web crawl (training data)"),
    ("Claude-User",        "Anthropic",    "User-triggered fetch in the assistant product"),
    ("anthropic-ai",       "Anthropic",    "Legacy token (pre-2024)"),
    ("Claude-Web",         "Anthropic",    "Legacy token; superseded by Claude-User"),
    ("PerplexityBot",      "Perplexity",   "Index crawler for Perplexity AI search"),
    ("Perplexity-User",    "Perplexity",   "User-triggered fetch when answering"),
    ("Google-Extended",    "Google",       "Gemini training opt-out (not Search/AI Overviews)"),
    ("Googlebot",          "Google",       "Google Search index"),
    ("Bingbot",            "Microsoft",    "Bing Search index (also Copilot)"),
    ("Applebot",           "Apple",        "Apple Search / Siri"),
    ("Applebot-Extended",  "Apple",        "Apple Intelligence training opt-out"),
    ("meta-externalagent", "Meta",         "AI training crawl (Llama models)"),
    ("meta-externalfetcher", "Meta",       "User-initiated link fetches"),
    ("Bytespider",         "ByteDance",    "TikTok/Doubao AI training"),
    ("CCBot",              "Common Crawl", "Open dataset reused to train many LLMs"),
    ("cohere-ai",          "Cohere",       "Cohere models training"),
    ("Diffbot",            "Diffbot",      "Knowledge graph + AI extraction"),
]


def normalize(target: str) -> str:
    if not target.startswith(("http://", "https://")):
        target = "https://" + target
    p = urlparse(target)
    return f"{p.scheme}://{p.netloc}"


def parse_robots(text: str) -> dict:
    """Parse robots.txt into {user_agent: [(directive, path), ...]} + sitemaps."""
    groups: dict = {}
    sitemaps = []
    current_uas = []
    prev_directive_was_ua = False

    for raw_line in text.splitlines():
        line = raw_line.split("#", 1)[0].strip()
        if not line:
            prev_directive_was_ua = False
            continue
        if ":" not in line:
            continue
        directive, _, value = line.partition(":")
        directive = directive.strip().lower()
        value = value.strip()

        if directive == "user-agent":
            if not prev_directive_was_ua:
                current_uas = [value]
            else:
                current_uas.append(value)
            groups.setdefault(value, [])
            prev_directive_was_ua = True
        elif directive == "sitemap":
            sitemaps.append(value)
            prev_directive_was_ua = False
        elif directive in {"allow", "disallow", "crawl-delay"}:
            for ua in current_uas or ["*"]:
                groups.setdefault(ua, []).append((directive, value))
            prev_directive_was_ua = False
        else:
            prev_directive_was_ua = False

    return {"groups": groups, "sitemaps": sitemaps}


def effective_for(groups: dict, ua: str) -> list:
    """Match robots.txt rules for a user-agent, falling back to '*'."""
    for token, rules in groups.items():
        if token.lower() == ua.lower():
            return rules
    return groups.get("*", [])


def is_path_blocked(rules: list, path: str) -> bool:
    """Apply Allow/Disallow rules to a path using longest-match precedence."""
    matches = []
    for directive, pattern in rules:
        if directive not in ("allow", "disallow"):
            continue
        if not pattern:
            if directive == "disallow":
                matches.append((len(pattern), directive, False))
            continue
        if path.startswith(pattern.replace("*", "")):
            matches.append((len(pattern), directive, directive == "disallow"))

    if not matches:
        return False
    matches.sort(key=lambda m: (m[0], 0 if m[1] == "allow" else 1), reverse=True)
    return matches[0][2]


def detect_issues(parsed: dict, raw_text: str) -> list:
    issues = []

    if not parsed["groups"]:
        issues.append("no User-agent groups found — file may be malformed")

    for line_no, raw_line in enumerate(raw_text.splitlines(), 1):
        line = raw_line.split("#", 1)[0].strip()
        if not line or ":" not in line:
            continue
        d, _, _ = line.partition(":")
        d = d.strip()
        if d.lower() in {"user-agent", "allow", "disallow", "sitemap", "crawl-delay"}:
            continue
        if d.lower() in {"useragent", "user agent", "dissallow", "dissalow", "alow"}:
            issues.append(f"line {line_no}: probable typo in directive '{d}'")

    if "*" not in parsed["groups"]:
        issues.append("no User-agent: * group defined — wildcard fallback missing")

    if not parsed["sitemaps"]:
        issues.append("no Sitemap: reference found in robots.txt")

    star_rules = parsed["groups"].get("*", [])
    for directive, pattern in star_rules:
        if directive == "disallow" and pattern in {"/css/", "/js/", "/css", "/js"}:
            issues.append(
                f"User-agent: * disallows {pattern!r} — Google needs CSS/JS to render"
            )

    return issues


def _severity_for(text: str) -> str:
    t = text.lower()
    if "malformed" in t or "css/js" in t:
        return "P1"
    return "P2"


def check_sitemap_reachable(sitemap_url: str, allow_private: bool = False) -> dict:
    try:
        r = fetch(sitemap_url, timeout=10, allow_private=allow_private)
        return {"url": sitemap_url, "status": r.status_code,
                "reachable": r.status_code < 400}
    except Exception as e:
        return {"url": sitemap_url, "status": None, "reachable": False,
                "error": str(e)}


def main() -> int:
    ap = argparse.ArgumentParser(description="robots.txt checker")
    ap.add_argument("target")
    ap.add_argument("--allow-private", action="store_true")
    args = ap.parse_args()

    base = normalize(args.target)
    url = f"{base}/robots.txt"

    try:
        r = fetch(url, timeout=10, allow_private=args.allow_private)
    except Exception as e:
        print(json.dumps(result_envelope(args.target, None, "robots_checker.py",
                                         error=str(e), issues=[]), indent=2))
        return 1

    if r.status_code != 200:
        print(json.dumps(result_envelope(
            args.target, r, "robots_checker.py",
            exists=False, error=f"HTTP {r.status_code}", issues=[],
        ), indent=2, ensure_ascii=False))
        return 1

    parsed = parse_robots(r.text)
    issue_strings = detect_issues(parsed, r.text)
    issues = [finding(_severity_for(s), s) for s in issue_strings]

    bot_access = []
    for token, owner, purpose in AI_CRAWLERS:
        rules = effective_for(parsed["groups"], token)
        bot_access.append({
            "bot": token,
            "owner": owner,
            "purpose": purpose,
            "root_blocked": is_path_blocked(rules, "/"),
            "rule_source": "specific" if any(
                g.lower() == token.lower() for g in parsed["groups"]) else "wildcard",
        })

    ai_blocked = [b["bot"] for b in bot_access if b["root_blocked"]]
    ai_allowed = [b["bot"] for b in bot_access if not b["root_blocked"]]

    out = result_envelope(
        args.target, r, "robots_checker.py",
        exists=True,
        byte_size=len(r.text.encode("utf-8")),
        sitemaps=[check_sitemap_reachable(s, args.allow_private)
                  for s in parsed["sitemaps"]],
        user_agent_groups=sorted(parsed["groups"].keys()),
        issues=issues,
        bot_access=bot_access,
        summary={
            "ai_crawlers_blocked": ai_blocked,
            "ai_crawlers_allowed": ai_allowed,
            "sitemap_count": len(parsed["sitemaps"]),
            "issues_count": len(issues),
        },
    )
    print(json.dumps(out, indent=2, ensure_ascii=False))
    return 2 if issues else 0


if __name__ == "__main__":
    sys.exit(main())

---
name: amazing-seo
description: >-
  SEO, AEO, and GEO analysis for any website (SaaS, e-commerce, local,
  publisher, agency). Full-site audits, single-page deep-dive, technical
  SEO (crawl, index, Core Web Vitals, JS rendering), Schema.org detection,
  validation and generation, E-E-A-T content quality, image optimization,
  sitemaps, hreflang, and Generative/Answer Engine Optimization (AI
  Overviews, ChatGPT, Perplexity, Gemini citations). Deterministic Python
  checkers when python3 is available, host browser tools for CWV and JS
  checks, OpenRouter for live AEO probing. Triggers on SEO, audit, schema,
  Core Web Vitals, sitemap, E-E-A-T, AI Overviews, GEO, AEO, technical
  SEO, hreflang.
---

# Amazing SEO Skill (portable)

Single entry point for SEO/AEO/GEO analysis in any agent host. Combines
agent reasoning, deterministic checkers, host-browser measurement, and
multi-model citation probing into one workflow with explicit fallbacks.

## Capability tiers — detect these first

| Tier | Requires | Unlocks |
|------|----------|---------|
| C0 | web fetch | reasoning workflows: audits from fetched HTML, schema generation, planning |
| C1 | + `python3` | deterministic checkers → **Confirmed** findings, `page_score`, `site_audit` |
| C2 | + host browser tooling (Playwright MCP or equivalent) | JS-render diffs, lab CWV (LCP/CLS via `evaluate` — INP is never fabricated), visual/mobile checks |
| C3 | + `OPENROUTER_API_KEY` | live AEO multi-model citation probing |

State the active tiers in every report header. **Never silently skip a
tier:** report unmeasured surfaces ("CWV not measured — no browser tool on
this host") or ask the user (AEO key: ask for a key or an explicit skip;
record a skip as "AEO probing skipped by user"). If the host supports task
delegation, parallel sub-agents can run module stages concurrently;
otherwise run them sequentially inline.

## Quick Reference

| Command | What it does | Tier |
|---------|--------------|------|
| `audit <domain>` | Full-site audit (`site_audit.py` sitemap-sampled) + module synthesis | C0-C1 |
| `page <url>` | Single-page deep-dive → 0-100 Health Score + prioritized findings | C1 |
| `report` | Render findings into a polished Markdown report | any |
| `technical <url>` | Technical SEO across 9 categories | C0-C1 |
| `cms <url>` | Detect CMS/framework (24+ platforms) + platform tips | C1 |
| `js_render <url>` | Raw HTML vs browser-rendered DOM diff (canonical/schema render-only = P0) | C2 |
| `content <url>` | Content quality + E-E-A-T + citable passages | C1 |
| `schema <url>` | Detect, validate, generate Schema.org markup | C0-C1 |
| `images <url>` | Image optimization (alt, format, dims, lazy, size) | C1 |
| `links <url>` | Broken-link audit (4xx / 5xx / auth-gated) | C1 |
| `security <url>` | Security-headers audit | C1 |
| `sitemap <url \| generate>` | Analyze or generate XML sitemaps | C1 |
| `geo <url>` | AI Overviews / Generative Engine Optimization readiness | C0-C1 |
| `aeo <domain> "<query>" …` | Live AEO citation probe (OpenRouter multi-model) | C3 |
| `hreflang [url]` | Hreflang/i18n audit and generation | C0-C1 |
| `plan <industry>` | Strategic SEO plan from industry template | C0 |

## Modules

Load only the module the task needs: `skills/audit.md`, `page.md`,
`technical.md`, `content.md`, `schema.md`, `images.md`, `sitemap.md`,
`geo.md` (geo + aeo), `hreflang.md`, `plan.md`.

## Deterministic checkers (C1)

Each script runs standalone: `python3 scripts/<name>.py <url>`, JSON on
stdout, exit `0` clean / `1` fetch failed / `2` issues found. Use them for
**Confirmed** findings; fall back to reasoning (labelled **Likely** /
**Hypothesis**) only when no checker covers the surface.

| Checker | Verifies |
|---------|----------|
| `robots_checker.py` | robots.txt structure, per-AI-crawler rules, sitemap refs |
| `sitemap_validator.py` | XML validity, index recursion, 50k/50MiB limits, lastmod sanity |
| `redirect_chain_checker.py` | hop trace, 301/302 mix, loops, canonical alignment |
| `security_headers_checker.py` | HSTS, CSP, XFO, mixed content |
| `broken_links_checker.py` | 4xx / 5xx / auth-gated link split |
| `images_audit.py` | alt coverage, format mix, dims, lazy, size flags |
| `hreflang_checker.py` | BCP-47 codes, x-default, self-reference, reciprocity |
| `schema_recommended_fields.py` | per-item required/recommended coverage |
| `llms_txt_checker.py` | llms.txt presence, structure, link validity |
| `cms_detector.py` | 24+ platforms + tips |
| `content_quality.py` | word-count baselines, Flesch, stuffing, byline/dates, passages |
| `page_score.py` | single-page orchestrator → Health Score |
| `site_audit.py` | sitemap sample → site-wide report (`--limit N`; no deep crawler) |
| `aeo_openrouter.py` | multi-model citation probe (C3; ask-or-skip key contract) |

## Scoring

SEO Health Score 0-100; weights live in `scripts/page_score.py:CHECKERS`
and this table mirrors them exactly:

| Category | Weight | Evidence |
|----------|--------|----------|
| Technical | 20% | redirects (10) + security headers (10) |
| Schema | 15% | `schema_recommended_fields` |
| Images | 15% | `images_audit` |
| Links | 15% | `broken_links_checker` |
| Performance (CWV) | 15% | C2 lab LCP/CLS; **if unmeasured the weight leaves the denominator** |
| Content | 10% | `content_quality` |
| GEO | 10% | hreflang (5) + llms.txt (5) |
| On-page / platform | 0% | informational |

AEO citation rate is reported as its **own** score, never blended in.
Priority: **Critical** (blocks indexing/penalties) → **High** (1 week) →
**Medium** (1 month) → **Low** (backlog). Confidence: **Confirmed** (checker
or browser measurement) / **Likely** (reasoning + signal) / **Hypothesis**
(reasoning alone).

## Report contract

Markdown default, `--format json` for machines. Every report: (1) header
with target, date, active tiers, and what was not measured and why;
(2) Health Score + category breakdown; (3) findings table with severity,
confidence, and evidence pointer (checker name or reasoning); (4)
prioritized action plan.

## Industry detection

Detect from homepage signals — SaaS (pricing, /features, "free trial"),
Local Service (phone, address, service area), E-commerce (/products,
"add to cart", Product schema), Publisher (/blog, Article schema, author
pages), Agency (/case-studies, portfolio) — then apply
`industry/<type>.md`. Default: `industry/generic.md`.

## Quality gates (hard rules — override any contrary suggestion)

- 30+ location pages → WARNING (60%+ unique content required)
- 50+ location pages → HARD STOP (require user justification)
- Never recommend HowTo schema (deprecated September 2023)
- FAQ schema only for government and healthcare sites
- Core Web Vitals use INP, never FID
- Never suggest doorway pages or thin content at scale

Full thresholds in `references/quality-gates.md`; also
`references/cwv-thresholds.md`, `references/schema-types.md`,
`references/eeat-framework.md`, `references/severity-rubric.md` — load
on demand, never all at once.

## Keyless degradations (never silently drop a surface)

- No C2 browser → CWV unmeasured (weight drops), JS-render check reported
  as not performed, visual checks skipped with a note
- No C3 key → ask the user for an OpenRouter key or an explicit skip
  (`references/aeo-openrouter.md`)
- No checker covers a surface → reason it explicitly and label the
  confidence level accordingly

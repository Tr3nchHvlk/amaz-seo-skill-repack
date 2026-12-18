---
name: seo-audit
description: >
  Full website SEO audit via sitemap-sampled page scoring, business-type
  detection, and module synthesis. Use when user says "audit", "full SEO
  check", "analyze my site", or "website health check".
---

# Full Website SEO Audit

## Fast path — one command

For most audits, run the site orchestrator (parallelises `page_score.py`
across N URLs sampled from the sitemap and emits a single Markdown report):

```
python3 scripts/site_audit.py <domain> --limit 20 > REPORT.md
python3 scripts/site_audit.py <domain> --limit 50 --no-psi    # faster, no CWV
```

The report includes overall Health Score, top recurring findings across
pages, under-performers (>1σ below mean), and per-page summary. Use the
detailed process below when you need editorial control or specific
category deep-dives.

## Process

1. **Sample the sitemap** (FIRST STEP): `python3 scripts/site_audit.py
   https://TARGET_DOMAIN --limit N`. There is no deep crawler — sampling
   depth is the `--limit` knob; pick N ≥ 20 for representative coverage
   and raise it for small sites.

2. **Fetch homepage** — retrieve HTML for business type detection
3. **Detect business type** — analyze homepage signals per the orchestrator
4. **Analyze the sampled page data** — the per-page JSON carries status,
   titles, H1, canonicals, schema, findings; aggregate patterns by template
5. **Delegate to module stages** (delegate to parallel sub-agents if the
   host supports task delegation; otherwise run these stages sequentially
   inline):
   - `skills/technical.md` — robots.txt, sitemaps, canonicals, Core Web Vitals, security headers
   - `skills/content.md` — E-E-A-T, readability, thin content, AI citation readiness
   - `skills/schema.md` — detection, validation, generation recommendations
   - `skills/sitemap.md` — structure analysis, quality gates, missing pages
   - `skills/geo.md` — AI-search readiness
   - Performance/visual (tier C2) — LCP/CLS measurement and above-fold
     checks via the host browser tooling
6. **Backlink/keyword data** (optional): if your host exposes SEO or
   backlink tools (or the user supplies exports), cross-reference traffic
   with technical issues — pages with traffic but technical issues are
   priority fixes. Otherwise note this layer as unavailable; never invent
   metrics.
7. **Score** — aggregate into SEO Health Score (0-100)
8. **Report** — generate prioritized action plan (report contract in the
   orchestrator: active tiers, unmeasured surfaces, findings table,
   prioritized plan)

## Sampling Configuration

```
Default sample: 20 URLs (evenly spaced across the sitemap)
Respect robots.txt: Yes (site_audit fetches /sitemap.xml via the guarded fetcher)
Timeout per page: 120 seconds (page_score internal parallelism handles the rest)
Concurrent pages: 4
```

## Output

- **Markdown report** — comprehensive findings (default stdout)
- **JSON** — `--format json` for programmatic processing
- Optional screenshots via the host browser tooling (tier C2)

## Scoring Weights

**Source of truth: `scripts/page_score.py:CHECKERS`.**

| Category | Weight | Checkers |
|----------|--------|----------|
| Technical | 20% | redirects + security headers |
| Schema | 15% | schema required+recommended fields |
| Images | 15% | alt / format / dims / lazy |
| Links | 15% | broken links per page |
| Performance (CWV) | 15% | host-browser lab LCP/CLS (tier C2); weight drops from the denominator when unmeasured |
| Content | 10% | Flesch + E-E-A-T + density |
| GEO | 10% | hreflang + llms.txt |
| Informational | 0% | parse_html + cms_detector (no score impact) |

## Report Structure

### Executive Summary
- Overall SEO Health Score (0-100)
- Business type detected
- Top 5 critical issues
- Top 5 quick wins

### Technical SEO
- Crawlability issues
- Indexability problems
- Security concerns
- Core Web Vitals status

### Content Quality
- E-E-A-T assessment
- Thin content pages
- Duplicate content issues
- Readability scores

### On-Page SEO
- Title tag issues
- Meta description problems
- Heading structure
- Internal linking gaps

### Schema & Structured Data
- Current implementation
- Validation errors
- Missing opportunities

### Performance
- LCP, INP, CLS scores
- Resource optimization needs
- Third-party script impact

### Images
- Missing alt text
- Oversized images
- Format recommendations

### AI Search Readiness
- Citability score
- Structural improvements
- Authority signals

## Priority Definitions

- **Critical**: Blocks indexing or causes penalties (fix immediately)
- **High**: Significantly impacts rankings (fix within 1 week)
- **Medium**: Optimization opportunity (fix within 1 month)
- **Low**: Nice to have (backlog)

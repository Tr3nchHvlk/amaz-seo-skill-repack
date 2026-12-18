# AEO probing with OpenRouter

## What it measures

For each query, the probe asks several models the same question and records
whether each one **cites the target domain** (as a URL or bare mention). The
aggregate citation rate (0-100) is a snapshot of Answer Engine Optimization
visibility across providers — it is reported as its own score and never
blended into the SEO Health Score.

## Getting a key

Create a key at <https://openrouter.ai/keys>. Provide it in one of two places
(checked in this order):

1. Environment: `export OPENROUTER_API_KEY=sk-or-...`
2. `references/openrouter-api-key.txt` — one line, the key only. This file is
   gitignored by the package; the skill never writes it.

## Ask-or-skip contract (for the agent)

Before any AEO work, resolve the key. If neither source has one, **ask the
user explicitly**: provide an OpenRouter key, or confirm skipping AEO
probing. A confirmed skip is recorded in the report as "AEO probing skipped
by user". An unconfirmed absence blocks the AEO step — never silently drop
the layer and never invent citation numbers.

## Cost guardrails

Each query x model is a billed call. The script refuses query sets larger
than `--max-queries` (default 5) and asks that the count be confirmed with
the user first.

## Model selection

Default models live in `DEFAULT_MODELS` at the top of
`scripts/aeo_openrouter.py` (cross-provider: search-native plus general
models). Model IDs drift over time — override per run with `--models
id1,id2` or the `AEO_MODELS` environment variable.

## Usage

```
python3 scripts/aeo_openrouter.py <domain> "query one" "query two" --format json
```

Exit codes: `0` ran clean, `1` no key / network failure / refused run,
`2` no model cited the domain.

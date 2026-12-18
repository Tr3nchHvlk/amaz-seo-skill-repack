# Amazing SEO Skill (portable)

Agent-agnostic SEO/AEO/GEO skill. Copy this folder into your host's skill
directory (most hosts use a `skills/` folder under their config directory —
check your host's docs) and start with "audit example.com".

Requirements: none for C0 reasoning; `python3` (stdlib only) for the
deterministic checkers; a host browser tool for CWV/JS checks; an OpenRouter
key for AEO probing. See `SKILL.md` for the command surface and capability
tiers.

Smoke checklist (2 minutes, against any live site):

1. `python3 scripts/page_score.py <url> --format json`
2. `python3 scripts/redirect_chain_checker.py <url>`
3. `python3 scripts/sitemap_validator.py <domain>/sitemap.xml`
4. Ask the agent to run `js_render <url>` with its browser tool
5. `python3 scripts/aeo_openrouter.py <domain> "best <thing> tools"` with a key

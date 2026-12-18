#!/usr/bin/env python3
"""CMS / framework detector for a target URL.

Combines three signals — HTML body content, HTTP response headers, and the
<meta name="generator"> tag — with weighted matching across 24+ platforms.
Reports the winning platform with tailored SEO tips.

Exit codes: 0 = ran clean (detection is informational), 1 = fetch failed.
Usage: cms_detector.py <url> [--allow-private]
"""
from __future__ import annotations

import argparse
import json
import re
import sys

from _fetch import fetch, result_envelope

# Each entry: (CMS name, body_patterns, header_patterns, generator_patterns, hint_url_segments)
_CMS_RULES = [
    ("WordPress", [
        r"/wp-content/", r"/wp-includes/", r"/wp-json/", r"wp-emoji",
        r"<link[^>]+wp-includes", r"id=\"wp-",
    ], [
        ("x-powered-by", r"WordPress"), ("link", r"wp.me"),
    ], [r"WordPress(?:\s|\b)"], ["/wp-admin/", "/wp-login.php"]),

    ("Shopify", [
        r"cdn\.shopify\.com", r"\.myshopify\.com", r"/cdn/shop/",
        r"Shopify\.theme", r"Shopify\.shop", r"Shopify\.routes",
        r"shopify-checkout-api-token", r"Shopify_PaymentButton",
        r"__st\b", r"shopifycloud", r"shopify-features",
    ], [
        ("x-shopify-stage", r".+"), ("x-shopid", r".+"),
        ("x-shardid", r".+"), ("server", r"cloudflare.*shopify"),
        ("x-sorting-hat-podid", r".+"), ("x-shopify-shop-api-call-limit", r".+"),
    ], [r"Shopify"], ["/products/", "/collections/", "/cart/", "/checkout/"]),

    ("Webflow", [
        r"webflow\.com/assets", r"\.webflow\.io", r"data-wf-",
        r"w-mod-", r"class=\"w-",
    ], [("x-webflow-context", r".+")], [r"Webflow"], []),

    ("Wix", [
        r"wixstatic\.com", r"static\.parastorage\.com",
        r"wix\.com/\?utm_source", r"data-wix-",
    ], [("x-wix-request-id", r".+")], [r"Wix\.com"], []),

    ("Squarespace", [
        r"squarespace-cdn\.com", r"squarespace\.com",
        r"static1\.squarespace\.com", r"data-controller=\"PageLoader\"",
    ], [("x-squarespace-request-id", r".+")], [r"Squarespace"], []),

    ("Ghost", [
        r"/content/images/", r"ghost-sdk", r"data-ghost",
    ], [("x-powered-by", r"Express")], [r"Ghost\s+\d"], ["/ghost/"]),

    ("Drupal", [
        r"/sites/default/files/", r"/modules/", r"drupal\.js",
        r"Drupal\.settings",
    ], [("x-generator", r"Drupal"), ("x-drupal-cache", r".+")], [r"Drupal\s+\d"], ["/user/login"]),

    ("Joomla", [
        r"/media/system/", r"/components/com_", r"Joomla!",
    ], [("x-powered-by", r"PHP")], [r"Joomla!"], ["/administrator/"]),

    ("Magento", [
        r"Mage\.Cookies", r"/static/version", r"static/frontend/",
        r"Magento_",
    ], [], [r"Magento"], ["/checkout/cart/"]),

    ("Adobe Commerce", [
        r"AdobeCommerce", r"Adobe Commerce",
    ], [], [r"Adobe\s+Commerce"], []),

    ("HubSpot CMS", [
        r"hs-scripts\.com", r"hubspotusercontent", r"hubspotcms\.com",
        r"hubspot\.com/_hcms",
    ], [("x-hs-ad-id", r".+")], [r"HubSpot"], []),

    ("BigCommerce", [
        r"cdn11?\.bigcommerce\.com", r"bigcommerce-cdn",
    ], [("x-bc-apex-domain", r".+")], [r"BigCommerce"], []),

    ("PrestaShop", [
        r"PrestaShop", r"/themes/[^/]+/assets/",
    ], [("x-powered-by", r"PrestaShop")], [r"PrestaShop"], []),

    ("TYPO3", [
        r"typo3conf/", r"typo3temp/",
    ], [("x-typo3-parsetime", r".+")], [r"TYPO3"], []),

    ("Sitecore", [
        r"/-/media/", r"Sitecore",
    ], [("x-aspnet-version", r".+"), ("x-sitecore", r".+")], [r"Sitecore"], []),

    ("Contentful", [r"images\.ctfassets\.net", r"contentful"], [], [], []),
    ("Sanity", [r"cdn\.sanity\.io"], [], [], []),
    ("Strapi", [r"strapi-cdn"], [("x-powered-by", r"Strapi")], [r"Strapi"], []),

    ("Next.js", [
        r"_next/static", r"__NEXT_DATA__", r"_next/image",
    ], [("x-powered-by", r"Next\.js")], [r"Next\.js"], []),
    ("Nuxt", [
        r"__NUXT__", r"_nuxt/",
    ], [("x-powered-by", r"Nuxt")], [r"Nuxt"], []),
    ("Gatsby", [r"___gatsby", r"gatsby-"], [], [r"Gatsby\s+\d"], []),
    ("Hugo", [r"<!-- Mirrored from", r"hugo\s+\d"], [], [r"Hugo\s+\d"], []),
    ("Jekyll", [r"jekyll-"], [], [r"Jekyll"], []),
    ("Astro", [r"astro-island", r"\?astro="], [], [r"Astro"], []),
    ("Eleventy", [r"11ty\.", r"eleventy"], [], [r"Eleventy"], []),
]

_CMS_TIPS = {
    "WordPress": [
        "Use Yoast SEO or Rank Math plugin for metadata management",
        "Enable XML sitemap via plugin; ensure /wp-sitemap.xml is referenced in robots.txt",
        "Watch for orphan attachment pages — set to 'noindex' or redirect",
    ],
    "Shopify": [
        "Avoid duplicate-collection paths — set canonical on filtered URLs",
        "Use Shopify's JSON-LD product templates in theme.liquid",
        "Beware /products/<id> vs /collections/<c>/products/<id> duplication",
    ],
    "Webflow": [
        "CMS collections paginate at 100 items per page — plan accordingly",
        "Sitemap auto-generated; verify it's in robots.txt",
        "Use Webflow's Open Graph tags from CMS fields",
    ],
    "Wix": [
        "Verify rendered HTML (Wix uses heavy client-side JS — run the js_render check with your host browser)",
        "Wix Stores duplicates can be controlled via SEO Pages settings",
    ],
    "Squarespace": [
        "Custom URLs preferred — avoid /pages-id default slugs",
        "Configure 301 redirects via URL Mappings for legacy URLs",
    ],
    "Next.js": [
        "Verify generateMetadata is used for dynamic routes",
        "Sitemap.ts and robots.ts in App Router for SEO basics",
        "Watch for client-side-only data — ensure SSR for critical SEO content",
    ],
    "Drupal": [
        "Pathauto + Metatag modules handle URL/meta automation",
        "Disable taxonomy-term pages if they overlap with content pages",
    ],
    "Magento": [
        "Layered-nav filters generate duplicate URLs — set canonical aggressively",
        "Disable trailing-slash and case variants in URL rewrites",
    ],
    "Ghost": [
        "Built-in SEO is solid; verify image alt text per post",
        "Custom canonical URLs available in post settings",
    ],
}


def _compile_rules():
    compiled = []
    for name, body, headers, gens, hints in _CMS_RULES:
        body_compiled = [re.compile(p, re.IGNORECASE) for p in body]
        gen_compiled = [re.compile(p, re.IGNORECASE) for p in gens]
        compiled.append((name, body_compiled, headers, gen_compiled, hints))
    return compiled


_COMPILED = _compile_rules()


def _detect(html: str, headers: dict, final_url: str) -> dict:
    """Score every CMS. Returns {platform, confidence, signals, tips, candidates}."""
    headers_lower = {k.lower(): v for k, v in headers.items()}
    gen_match = re.search(
        r'<meta\s+name=["\']generator["\']\s+content=["\']([^"\']+)["\']',
        html, re.IGNORECASE,
    )
    generator = gen_match.group(1) if gen_match else ""

    candidates = []
    for name, body_pats, header_pats, gen_pats, hints in _COMPILED:
        signals = []
        score = 0

        body_hits = sum(1 for p in body_pats if p.search(html))
        if body_hits:
            score += min(5, body_hits) * 15
            signals.append(f"{body_hits} body pattern(s)")

        for hkey, hpat in header_pats:
            val = headers_lower.get(hkey, "")
            if val and re.search(hpat, val, re.IGNORECASE):
                score += 35
                signals.append(f"header {hkey}={val[:40]}")

        for gp in gen_pats:
            if gp.search(generator):
                score += 50
                signals.append(f"generator={generator[:60]}")
                break

        for hint in hints:
            if hint in final_url:
                score += 10
                signals.append(f"url contains {hint}")

        if score > 0:
            candidates.append({
                "cms": name,
                "score": min(score, 100),
                "signals": signals,
                "tips": _CMS_TIPS.get(name, []),
            })

    candidates.sort(key=lambda c: (-c["score"], -len(c["signals"])))
    top = candidates[0] if candidates else None
    # Threshold 30: one platform-specific header (35 pts) is decisive enough.
    platform = top["cms"] if top and top["score"] >= 30 else "Unknown"
    return {
        "generator_meta": generator or None,
        "platform": platform,
        "confidence": top["score"] if top else 0,
        "signals": top["signals"] if top else [],
        "tips": (top["tips"] if top else []),
        "candidates": candidates,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="CMS / framework detector")
    ap.add_argument("url")
    ap.add_argument("--allow-private", action="store_true")
    args = ap.parse_args()

    url = args.url
    if not url.startswith(("http://", "https://")):
        url = "https://" + url

    try:
        r = fetch(url, timeout=15, allow_private=args.allow_private)
    except Exception as e:
        print(json.dumps(result_envelope(url, None, "cms_detector.py",
                                         error=str(e), issues=[]), indent=2))
        return 1

    result = _detect(r.text, dict(r.headers), r.url)

    out = result_envelope(
        url, r, "cms_detector.py",
        generator_meta=result["generator_meta"],
        platform=result["platform"],
        confidence=result["confidence"],
        signals=result["signals"],
        tips=result["tips"],
        all_candidates=result["candidates"][:5],
        issues=[],
    )
    print(json.dumps(out, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())

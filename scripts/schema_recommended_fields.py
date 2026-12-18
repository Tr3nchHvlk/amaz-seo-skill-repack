#!/usr/bin/env python3
"""Schema.org recommended-fields checker.

Extracts every JSON-LD script (including @graph) and reports per item:
required fields present/missing (rich-result eligibility), recommended
fields present/missing, and a 0-100 completeness score.

Tables are kept in sync with references/schema-types.md. Per Google's
Article rich-result docs there are no strictly required Article fields in
practice — `headline` is listed as required here as the minimal marker.

Exit codes: 0 = clean, 1 = fetch failed, 2 = issues found.
Usage: schema_recommended_fields.py <url> [--allow-private]
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from html.parser import HTMLParser

from _fetch import fetch, finding, result_envelope

REQUIRED = {
    "Article":         ["headline"],
    "BlogPosting":     ["headline"],
    "NewsArticle":     ["headline"],
    "Product":         ["name"],
    "Offer":           ["price", "priceCurrency", "availability"],
    "Organization":    ["name", "url"],
    "LocalBusiness":   ["name", "address", "telephone"],
    "Review":          ["reviewRating", "author", "itemReviewed"],
    "AggregateRating": ["ratingValue", "reviewCount"],
    "BreadcrumbList":  ["itemListElement"],
    "Event":           ["name", "startDate", "location"],
    "JobPosting":      ["title", "description", "datePosted", "hiringOrganization"],
    "VideoObject":     ["name", "description", "thumbnailUrl", "uploadDate"],
    "Recipe":          ["name", "image", "recipeIngredient", "recipeInstructions"],
    "Course":          ["name", "description", "provider"],
    "WebSite":         ["name", "url"],
    "WebPage":         ["name"],
    "Person":          ["name"],
    "FAQPage":         ["mainEntity"],
    "ImageObject":     ["contentUrl"],
    "SoftwareApplication": ["name", "operatingSystem", "applicationCategory"],
    "WebApplication":  ["name", "applicationCategory"],
    "ProfilePage":     ["mainEntity"],
    "DiscussionForumPosting": ["headline", "author", "datePublished"],
}

RECOMMENDED = {
    "Article": [
        "headline", "author", "datePublished", "dateModified", "image",
        "publisher", "mainEntityOfPage", "description", "articleSection",
        "inLanguage", "wordCount", "keywords",
    ],
    "BlogPosting": [
        "headline", "author", "datePublished", "dateModified", "image",
        "publisher", "mainEntityOfPage", "description", "articleSection",
        "inLanguage", "wordCount", "keywords",
    ],
    "NewsArticle": [
        "headline", "author", "datePublished", "dateModified", "image",
        "publisher", "mainEntityOfPage", "description", "dateline",
    ],
    "Organization": [
        "name", "url", "logo", "contactPoint", "sameAs", "description",
        "address", "founder", "foundingDate",
    ],
    "LocalBusiness": [
        "name", "address", "telephone", "openingHours", "geo", "priceRange",
        "url", "image", "aggregateRating", "review",
    ],
    "Product": [
        "name", "image", "description", "sku", "brand", "offers",
        "review", "aggregateRating", "gtin", "mpn", "category",
    ],
    "Offer": [
        "price", "priceCurrency", "availability", "url", "validFrom",
        "priceValidUntil", "itemCondition", "seller",
    ],
    "Service": ["name", "provider", "areaServed", "description", "offers", "serviceType"],
    "Review": ["reviewRating", "author", "itemReviewed", "reviewBody", "datePublished", "publisher"],
    "AggregateRating": ["ratingValue", "reviewCount", "bestRating", "worstRating", "ratingCount"],
    "BreadcrumbList": ["itemListElement"],
    "WebSite": ["name", "url", "potentialAction", "description", "inLanguage"],
    "WebPage": [
        "name", "description", "url", "datePublished", "dateModified",
        "primaryImageOfPage", "breadcrumb", "inLanguage", "isPartOf",
    ],
    "Person": ["name", "jobTitle", "url", "sameAs", "image", "worksFor", "description"],
    "VideoObject": [
        "name", "description", "thumbnailUrl", "uploadDate", "duration",
        "contentUrl", "embedUrl", "publisher", "interactionStatistic",
    ],
    "ImageObject": ["contentUrl", "caption", "creator", "copyrightHolder", "license", "width", "height"],
    "Event": [
        "name", "startDate", "endDate", "location", "organizer", "offers",
        "eventStatus", "eventAttendanceMode", "description", "image",
    ],
    "JobPosting": [
        "title", "description", "datePosted", "hiringOrganization",
        "jobLocation", "employmentType", "baseSalary", "validThrough",
    ],
    "Course": ["name", "description", "provider", "hasCourseInstance", "offers", "educationalLevel"],
    "DiscussionForumPosting": ["headline", "author", "datePublished", "text", "url", "interactionStatistic"],
    "ProductGroup": ["name", "productGroupID", "variesBy", "hasVariant"],
    "ProfilePage": ["mainEntity", "name", "url", "description", "sameAs", "dateCreated", "dateModified"],
    "SoftwareApplication": [
        "name", "operatingSystem", "applicationCategory", "offers",
        "aggregateRating", "url", "description", "screenshot", "softwareVersion",
    ],
    "WebApplication": [
        "name", "applicationCategory", "offers", "browserRequirements",
        "featureList", "url", "description",
    ],
    "FAQPage": ["mainEntity", "name"],
}


class _JsonLdCollector(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.blocks_text = []
        self._capture = False
        self._buf = []

    def handle_starttag(self, tag, attrs):
        if tag != "script":
            return
        a = {k: (v or "") for k, v in attrs}
        if re.match(r"application/ld\+json", a.get("type", ""), re.I):
            self._capture = True
            self._buf = []

    def handle_endtag(self, tag):
        if tag == "script" and self._capture:
            self.blocks_text.append("".join(self._buf))
            self._capture = False

    def handle_data(self, data):
        if self._capture:
            self._buf.append(data)


def extract_jsonld_blocks(html: str) -> list:
    c = _JsonLdCollector()
    c.feed(html)
    c.close()
    blocks = []
    for text in c.blocks_text:
        text = text.strip()
        if not text:
            continue
        try:
            blocks.append(json.loads(text))
        except json.JSONDecodeError:
            blocks.append({"_parse_error": True, "_raw": text[:200]})
    return blocks


def flatten_items(blocks: list) -> list:
    """Walk @graph, lists, and nested items to collect all top-level items."""
    items = []
    for block in blocks:
        if isinstance(block, list):
            for b in block:
                items.extend(flatten_items([b]))
            continue
        if not isinstance(block, dict):
            continue
        if block.get("_parse_error"):
            items.append(block)
            continue
        if "@graph" in block and isinstance(block["@graph"], list):
            for g in block["@graph"]:
                items.extend(flatten_items([g]))
        if "@type" in block:
            items.append(block)
    return items


def evaluate(item: dict) -> dict:
    if item.get("_parse_error"):
        return {"type": "_parse_error", "completeness": None,
                "missing_required": [], "missing_recommended": [],
                "raw_excerpt": item.get("_raw", "")[:120]}

    raw_type = item.get("@type")
    if isinstance(raw_type, list):
        primary_type = raw_type[0] if raw_type else "Unknown"
    else:
        primary_type = raw_type or "Unknown"

    required = REQUIRED.get(primary_type, [])
    recommended = RECOMMENDED.get(primary_type, [])

    present_req = [f for f in required if f in item]
    missing_req = [f for f in required if f not in item]
    present_rec = [f for f in recommended if f in item]
    missing_rec = [f for f in recommended if f not in item]

    if recommended:
        completeness = round(100 * len(present_rec) / len(recommended))
    else:
        completeness = None

    return {
        "type": primary_type,
        "all_types": raw_type if isinstance(raw_type, list) else [primary_type],
        "completeness": completeness,
        "missing_required": missing_req,
        "missing_recommended": missing_rec,
        "present_required": present_req,
        "present_recommended": present_rec,
        "has_datePublished": "datePublished" in item,
        "has_dateModified": "dateModified" in item,
        "has_author": "author" in item,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="Schema.org recommended-fields checker")
    ap.add_argument("url")
    ap.add_argument("--allow-private", action="store_true")
    args = ap.parse_args()

    try:
        r = fetch(args.url, allow_private=args.allow_private)
    except Exception as e:
        print(json.dumps(result_envelope(args.url, None, "schema_recommended_fields.py",
                                         error=str(e), issues=[]), indent=2))
        return 1

    blocks = extract_jsonld_blocks(r.text)
    items = flatten_items(blocks)
    evaluations = [evaluate(it) for it in items]

    issues = []
    for e in evaluations:
        if e["type"] in ("_parse_error", "Unknown"):
            if e["type"] == "_parse_error":
                issues.append(finding("P1", "JSON-LD block failed to parse",
                                      {"raw_excerpt": e.get("raw_excerpt", "")}))
            continue
        if e.get("missing_required"):
            issues.append(finding("P1",
                f"{e['type']}: missing required fields {e['missing_required']}"))
        if e.get("completeness") is not None and e["completeness"] < 60:
            issues.append(finding("P2",
                f"{e['type']}: completeness {e['completeness']}% — missing {e['missing_recommended'][:5]}"))

    out = result_envelope(
        args.url, r, "schema_recommended_fields.py",
        schema_blocks_in_html=len(blocks),
        schema_items_total=len(items),
        items=evaluations,
        issues=issues,
    )
    print(json.dumps(out, indent=2, ensure_ascii=False))
    return 2 if issues else 0


if __name__ == "__main__":
    sys.exit(main())

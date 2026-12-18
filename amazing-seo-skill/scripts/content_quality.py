#!/usr/bin/env python3
"""Content quality deterministic checker for a single page.

Reports word count vs page-type baseline, Flesch reading ease, sentence and
paragraph length, keyword density (stuffing at >5%), AI-generation marker
phrases (heuristic — never assert AI-authorship as fact), 134-200 word
citable passages, and E-E-A-T byline/date signals.

Exit codes: 0 = clean, 1 = fetch failed, 2 = issues found.
Usage: content_quality.py <url> [--target-keyword "<phrase>"] [--page-type blog|service|home]
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter
from html.parser import HTMLParser

from _fetch import fetch, finding, result_envelope
from parse_html import extract_paragraphs, parse_html

_PAGE_TYPE_MIN_WORDS = {
    "home": 500, "service": 800, "blog": 1500,
    "product": 300, "category": 400, "location": 600, "landing": 600,
    "about": 400, "faq": 800,
}

_AI_MARKERS = [
    r"\bin today's (?:fast-paced |digital |modern )?(?:world|era|age)\b",
    r"\bin (?:the |an? |today's )?(?:ever[\s-]?(?:changing|evolving))\b",
    r"\bplays a (?:crucial|vital|pivotal|significant|important) role\b",
    r"\bat the end of the day\b",
    r"\bit's (?:important|essential|crucial) to note that\b",
    r"\bdelve into\b", r"\bdive deep into\b", r"\bunlock the (?:secrets|potential)\b",
    r"\bnavigate the (?:complexities|landscape|world) of\b",
    r"\bstreamline (?:your|the) (?:workflow|process)\b",
    r"\bharness the power of\b", r"\bcutting[\s-]?edge\b",
    r"\brevolutionize (?:the |your )\w+\b",
    r"\bin conclusion,\s", r"\bto sum up,\s",
]

_AI_MARKER_RE = [re.compile(p, re.IGNORECASE) for p in _AI_MARKERS]

_VISIBLE_DATE_RE = re.compile(
    r"(?:January|February|March|April|May|June|July|August|September|October|November|December)"
    r"\s+\d{1,2},\s+\d{4}|\b\d{4}-\d{2}-\d{2}\b")

_STOPWORDS = {
    "the", "and", "for", "are", "but", "not", "you", "with", "from", "this",
    "that", "have", "has", "was", "were", "will", "would", "can", "could",
    "all", "any", "your", "their", "they", "them", "our", "out", "what",
    "when", "where", "which", "who", "how", "more", "most", "other", "some",
    "such", "than", "into", "about", "also", "very", "just", "only", "yes",
    "much", "well", "make", "made", "many", "even",
}


def _flesch_reading_ease(words: list, sentences: int) -> float:
    """Standard Flesch formula (English). Higher = easier."""
    if not words or sentences == 0:
        return 0.0

    def _syllables(w: str) -> int:
        w = w.lower()
        vowels = "aeiouy"
        count = 0
        prev_was_vowel = False
        for ch in w:
            is_vowel = ch in vowels
            if is_vowel and not prev_was_vowel:
                count += 1
            prev_was_vowel = is_vowel
        if w.endswith("e") and count > 1:
            count -= 1
        return max(1, count)

    total_syllables = sum(_syllables(w) for w in words)
    asl = len(words) / sentences
    asw = total_syllables / len(words)
    return round(206.835 - 1.015 * asl - 84.6 * asw, 1)


def _sentences(text: str) -> list:
    return [s.strip() for s in re.split(r'(?<=[.!?])\s+', text) if s.strip()]


def _keyword_density(words: list, top_n: int = 10) -> list:
    """Top non-stopword tokens; density is share of ALL tokens. >5% = stuffing."""
    total = len(words) or 1
    counter = Counter(w.lower() for w in words if w.lower() not in _STOPWORDS)
    out = []
    for token, count in counter.most_common(top_n):
        density = 100 * count / total
        out.append({"token": token, "count": count, "density": round(density, 2),
                    "flag": "stuffing" if density > 5 else None})
    return out


def _extract_passages(html: str, min_w: int = 134, max_w: int = 200) -> list:
    """Find paragraphs in the min_w-max_w word range (optimal for AI citation)."""
    passages = []
    for text in extract_paragraphs(html):
        wc = len(re.findall(r"\b\w+\b", text))
        if min_w <= wc <= max_w:
            passages.append({"word_count": wc,
                             "excerpt": text[:160] + ("..." if len(text) > 160 else "")})
    return passages


def _ai_marker_hits(text: str) -> list:
    hits = []
    for pattern, regex in zip(_AI_MARKERS, _AI_MARKER_RE):
        matches = regex.findall(text)
        if matches:
            hits.append({"pattern": pattern, "count": len(matches)})
    return hits


def _ld_items(html: str) -> list:
    """All JSON-LD entities, @graph flattened (via parse_html)."""
    items = []
    for item in parse_html(html).get("schema", []):
        if not isinstance(item, dict):
            continue
        if isinstance(item.get("@graph"), list):
            items.extend(g for g in item["@graph"] if isinstance(g, dict))
        else:
            items.append(item)
    return items


class _BylineCollector(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.rel_author_texts = []
        self.class_texts = {}  # class-name -> [texts]
        self._capture = None
        self._buf = []

    def handle_starttag(self, tag, attrs):
        a = {k: (v or "") for k, v in attrs}
        if tag == "a" and "author" in a.get("rel", "").lower():
            self._capture = "rel_author"
            self._buf = []
        classes = a.get("class", "").split()
        for sel in ("byline", "author"):
            if sel in classes or a.get("itemprop") == "author":
                self._capture = "class"
                self._buf = []
                self._capture_class = sel
                break

    def handle_endtag(self, tag):
        if self._capture:
            text = " ".join("".join(self._buf).split())
            if text:
                if self._capture == "rel_author":
                    self.rel_author_texts.append(text)
                else:
                    self.class_texts.setdefault(self._capture_class, []).append(text)
            self._capture = None

    def handle_data(self, data):
        if self._capture:
            self._buf.append(data)


def _detect_byline(html: str):
    for item in _ld_items(html):
        a = item.get("author")
        if isinstance(a, list) and a:
            a = a[0]
        if isinstance(a, dict) and a.get("name"):
            return a["name"]
        if isinstance(a, str) and a.strip():
            return a.strip()
    c = _BylineCollector()
    c.feed(html)
    c.close()
    if c.rel_author_texts:
        return c.rel_author_texts[0]
    for sel in ("byline", "author"):
        if c.class_texts.get(sel):
            return c.class_texts[sel][0]
    return None


def _detect_dates(html: str) -> dict:
    out = {
        "published_meta": None,
        "modified_meta": None,
        "time_published": None,
        "schema_published": None,
        "schema_modified": None,
        "has_visible_date": bool(_VISIBLE_DATE_RE.search(
            re.sub(r"<[^>]+>", " ", html))),
    }
    m = re.search(r'<meta\s+property=["\']article:published_time["\'][^>]*content=["\']([^"\']+)', html, re.I)
    if m:
        out["published_meta"] = m.group(1)
    m = re.search(r'<meta\s+property=["\']article:modified_time["\'][^>]*content=["\']([^"\']+)', html, re.I)
    if m:
        out["modified_meta"] = m.group(1)
    m = re.search(r'<time[^>]+datetime=["\']([^"\']+)', html, re.I)
    if m:
        out["time_published"] = m.group(1)

    items = _ld_items(html)
    article_types = {"BlogPosting", "Article", "NewsArticle", "TechArticle"}
    for pass_items in ([i for i in items if i.get("@type") in article_types], items):
        for item in pass_items:
            if not out["schema_published"] and item.get("datePublished"):
                out["schema_published"] = item["datePublished"]
            if not out["schema_modified"] and item.get("dateModified"):
                out["schema_modified"] = item["dateModified"]
        if out["schema_published"] or out["schema_modified"]:
            break
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description="Content quality checker")
    ap.add_argument("url")
    ap.add_argument("--target-keyword", default=None)
    ap.add_argument("--page-type", choices=list(_PAGE_TYPE_MIN_WORDS), default="blog")
    ap.add_argument("--allow-private", action="store_true")
    args = ap.parse_args()

    url = args.url
    if not url.startswith(("http://", "https://")):
        url = "https://" + url

    try:
        r = fetch(url, timeout=15, allow_private=args.allow_private)
    except Exception as e:
        print(json.dumps(result_envelope(url, None, "content_quality.py",
                                         error=str(e), issues=[]), indent=2))
        return 1

    html = r.text
    byline = _detect_byline(html)
    dates = _detect_dates(html)

    text = " ".join(extract_paragraphs(html, skip_chrome=True))
    words = re.findall(r"\b\w+\b", text)
    sentences = _sentences(text)
    paragraphs = extract_paragraphs(html, skip_chrome=True)

    word_count = len(words)
    sent_count = len(sentences)
    paragraph_lens_sentences = [len(_sentences(p)) for p in paragraphs] if paragraphs else []
    avg_sent_len = round(word_count / max(1, sent_count), 1)
    avg_para_len = round(
        sum(paragraph_lens_sentences) / max(1, len(paragraph_lens_sentences)), 1
    ) if paragraph_lens_sentences else 0
    flesch = _flesch_reading_ease(words, sent_count)
    density = _keyword_density(words)
    passages = _extract_passages(html)
    ai_markers = _ai_marker_hits(text)

    target_kw_density = None
    if args.target_keyword:
        kw_lower = args.target_keyword.lower()
        kw_count = text.lower().count(kw_lower)
        target_kw_density = {
            "keyword": args.target_keyword,
            "count": kw_count,
            "density_pct": round(
                100 * kw_count * len(args.target_keyword.split()) / max(1, word_count), 2),
        }

    min_words = _PAGE_TYPE_MIN_WORDS[args.page_type]
    issues = []
    if word_count < min_words:
        issues.append(finding("P1",
            f"word count {word_count} below {args.page_type} baseline {min_words} — thin content"))
    if word_count > 0 and sent_count > 0 and avg_sent_len > 30:
        issues.append(finding("P2",
            f"avg sentence length {avg_sent_len} words — target 15-20"))
    if avg_para_len > 6:
        issues.append(finding("P2",
            f"avg paragraph {avg_para_len} sentences — target 2-4 for scannability"))
    if flesch and flesch < 30:
        issues.append(finding("P2",
            f"Flesch {flesch} — very hard to read; target 60-70 for general audience"))
    stuffed = [d for d in density if d["flag"] == "stuffing"]
    if stuffed:
        issues.append(finding("P1",
            f"{len(stuffed)} terms at >5% density — keyword stuffing risk",
            {"tokens": [d["token"] for d in stuffed]}))
    if len(ai_markers) >= 3:
        issues.append(finding("P2",
            f"{len(ai_markers)} AI-generation marker phrases detected — review for accuracy; "
            "never assert AI-generation as fact"))
    if not byline:
        issues.append(finding("P2", "no author/byline detected — E-E-A-T weak"))
    if not any(dates.values()):
        issues.append(finding("P2", "no publish/update date detected — freshness signal missing"))
    if word_count > 800 and not passages:
        issues.append(finding("P2",
            "no 134-200 word self-contained passages — poor AI citation fit"))

    out = result_envelope(
        url, r, "content_quality.py",
        page_type=args.page_type,
        word_count=word_count,
        min_word_target=min_words,
        sentence_count=sent_count,
        avg_sentence_len=avg_sent_len,
        avg_sentence_length_words=avg_sent_len,
        paragraph_count=len(paragraphs),
        avg_paragraph_length_sentences=avg_para_len,
        flesch=flesch,
        flesch_reading_ease=flesch,
        keyword_density=density,
        keyword_density_top10=density,
        target_keyword_density=target_kw_density,
        ai_markers=ai_markers,
        ai_generation_markers=ai_markers,
        byline=byline,
        author_byline=byline,
        dates=dates,
        passages=passages[:5],
        citable_passages=passages[:5],
        citable_passages_count=len(passages),
        issues=issues,
    )
    print(json.dumps(out, indent=2, ensure_ascii=False))
    return 2 if issues else 0


if __name__ == "__main__":
    sys.exit(main())

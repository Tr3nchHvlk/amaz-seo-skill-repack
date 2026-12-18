"""SEO-oriented HTML extraction. Python 3 stdlib only (html.parser)."""
from __future__ import annotations

import argparse
import json
import sys
from html.parser import HTMLParser
from typing import Optional
from urllib.parse import urljoin, urlparse

_SKIP_TAGS = {"script", "style", "noscript", "template"}
_CHROME_TAGS = {"nav", "header", "footer", "aside"}


class _Collector(HTMLParser):
    def __init__(self, base_url: Optional[str] = None):
        super().__init__(convert_charrefs=True)
        self.base_url = base_url
        self.title: Optional[str] = None
        self.meta_description: Optional[str] = None
        self.meta_robots: Optional[str] = None
        self.canonical: Optional[str] = None
        self.headings = {"h1": [], "h2": [], "h3": []}
        self.images: list = []
        self.links: list = []
        self.hreflang: list = []
        self.schema: list = []
        self.open_graph: dict = {}
        self.twitter_card: dict = {}
        self.word_parts: list = []
        self.paragraphs: list = []  # {"text", "chrome"}
        self._tag_stack: list = []
        self._buffers: list = []  # [kind, buf, chrome]

    def _chrome(self) -> bool:
        return any(t in _CHROME_TAGS for t in self._tag_stack)

    def _abs(self, href: str) -> str:
        if self.base_url and href:
            return urljoin(self.base_url, href)
        return href

    def handle_starttag(self, tag, attrs):
        a = {k: (v or "") for k, v in attrs}
        self._tag_stack.append(tag)
        if tag == "title":
            self._buffers.append(["title", [], self._chrome()])
        elif tag in ("h1", "h2", "h3"):
            self._buffers.append([tag, [], self._chrome()])
        elif tag == "p":
            self._buffers.append(["p", [], self._chrome()])
        elif tag == "script":
            if a.get("type", "").strip().lower() == "application/ld+json":
                self._buffers.append(["ld", [], self._chrome()])
        elif tag == "meta":
            name = a.get("name", "").lower()
            prop = a.get("property", "").lower()
            content = a.get("content", "")
            if name == "description":
                self.meta_description = content
            elif name == "robots":
                self.meta_robots = content
            elif prop.startswith("og:"):
                self.open_graph[prop[3:]] = content
            elif prop.startswith("twitter:"):
                self.twitter_card[prop[8:]] = content
        elif tag == "link":
            rel = a.get("rel", "").lower()
            href = a.get("href", "")
            if "canonical" in rel:
                self.canonical = self._abs(href)
            if "alternate" in rel and a.get("hreflang"):
                self.hreflang.append({"lang": a["hreflang"], "href": self._abs(href)})
        elif tag == "img":
            self.images.append({
                "src": self._abs(a.get("src", "")),
                "alt": a.get("alt", ""),
                "width": a.get("width", ""),
                "height": a.get("height", ""),
                "loading": a.get("loading", ""),
            })
        elif tag == "a" and a.get("href"):
            self.links.append(self._abs(a["href"]))

    def handle_endtag(self, tag):
        if tag in self._tag_stack:
            while self._tag_stack and self._tag_stack[-1] != tag:
                self._tag_stack.pop()
            if self._tag_stack:
                self._tag_stack.pop()
        for i in range(len(self._buffers) - 1, -1, -1):
            kind = self._buffers[i][0]
            if kind == tag or (kind == "ld" and tag == "script"):
                self._close_buffer(i)
                break

    def handle_data(self, data):
        if not any(t in _SKIP_TAGS for t in self._tag_stack):
            self.word_parts.append(data)
        if self._buffers:
            self._buffers[-1][1].append(data)

    def _close_buffer(self, i: int) -> None:
        kind, buf, chrome = self._buffers.pop(i)
        text = "".join(buf)
        if kind == "title":
            self.title = text.strip()
        elif kind in ("h1", "h2", "h3"):
            t = " ".join(text.split())
            if t:
                self.headings[kind].append(t)
        elif kind == "p":
            t = " ".join(text.split())
            if t:
                self.paragraphs.append({"text": t, "chrome": chrome})
        elif kind == "ld":
            raw = text.strip()
            if raw:
                try:
                    data = json.loads(raw)
                except json.JSONDecodeError:
                    return
                if isinstance(data, list):
                    self.schema.extend(data)
                else:
                    self.schema.append(data)


def parse_html(html: str, base_url: Optional[str] = None) -> dict:
    """Parse HTML and extract SEO-relevant elements."""
    c = _Collector(base_url=base_url)
    c.feed(html)
    c.close()

    base_host = urlparse(base_url).netloc if base_url else ""
    internal, external = [], []
    for link in c.links:
        host = urlparse(link).netloc
        if base_url and host and host != base_host:
            external.append(link)
        else:
            internal.append(link)

    return {
        "title": c.title,
        "meta_description": c.meta_description,
        "meta_robots": c.meta_robots,
        "canonical": c.canonical,
        "h1": c.headings["h1"],
        "h2": c.headings["h2"],
        "h3": c.headings["h3"],
        "images": c.images,
        "links": {"internal": internal, "external": external},
        "schema": c.schema,
        "open_graph": c.open_graph,
        "twitter_card": c.twitter_card,
        "word_count": len(" ".join(c.word_parts).split()),
        "hreflang": c.hreflang,
    }


def extract_paragraphs(html: str, skip_chrome: bool = False) -> list:
    """Visible paragraph texts; skip_chrome drops nav/header/footer/aside."""
    c = _Collector()
    c.feed(html)
    c.close()
    return [p["text"] for p in c.paragraphs if not (skip_chrome and p["chrome"])]


def main() -> int:
    ap = argparse.ArgumentParser(description="Extract SEO elements from HTML")
    ap.add_argument("file", nargs="?", help="saved HTML file")
    ap.add_argument("--url", help="fetch and parse this URL")
    ap.add_argument("--json", action="store_true", help="print JSON")
    args = ap.parse_args()

    if args.url:
        from _fetch import fetch
        resp = fetch(args.url)
        if resp.status_code >= 400:
            print(f"fetch failed: HTTP {resp.status_code}", file=sys.stderr)
            return 1
        result = parse_html(resp.text, base_url=resp.url)
    elif args.file:
        with open(args.file, encoding="utf-8") as fh:
            result = parse_html(fh.read())
    else:
        result = parse_html(sys.stdin.read())

    if args.json:
        print(json.dumps(result, indent=2))
    else:
        print(f"title: {result['title']}")
        print(f"canonical: {result['canonical']}")
        print(f"h1: {result['h1']}")
        print(f"word_count: {result['word_count']}")
        print(f"links: {len(result['links']['internal'])} internal, "
              f"{len(result['links']['external'])} external")
    return 0


if __name__ == "__main__":
    sys.exit(main())

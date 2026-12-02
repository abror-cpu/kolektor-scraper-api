"""
Readability-style article & full-content extractor.
Strips navigation, sidebars, ads, footers, scripts, and cookie banners,
then reconstructs clean plain text and Markdown while preserving paragraph structure.
"""

import html
import json
import re
import urllib.parse
from typing import Any, Dict, List, Optional, Tuple

from . import cleaner, dom_parser

NOISE_TAGS = {
    "script", "style", "noscript", "iframe", "svg", "canvas",
    "nav", "footer", "aside", "form", "button", "input", "select", "textarea",
}

NOISE_TOKEN_RE = re.compile(
    r"(^|[-_\s])(nav|navbar|menu|sidebar|footer| masthead|breadcrumb|comment|comments|"
    r"cookie|popup|modal|banner|advert|ads|share|social|related|recommend|widget|newsletter)($|[-_\s])",
    re.IGNORECASE,
)

POSITIVE_TOKEN_RE = re.compile(
    r"(article|content|post|entry|story|main|body|text|prose|read)",
    re.IGNORECASE,
)


def _is_noise_node(node: dom_parser.DOMNode) -> bool:
    if node.tag in NOISE_TAGS:
        return True
    role = (node.attrs.get("role") or "").lower()
    if role in ("navigation", "banner", "contentinfo", "complementary", "search", "dialog"):
        return True
    if node.attrs.get("aria-hidden") == "true" or "hidden" in node.attrs:
        return True
    ident = f"{node.attrs.get('id', '')} {node.attrs.get('class', '')}"
    if ident.strip() and NOISE_TOKEN_RE.search(ident):
        # Don't accidentally discard the main <article> or <main> if it has a noisy utility class
        if node.tag in ("article", "main", "body"):
            return False
        return True
    return False


def _extract_meta(root: dom_parser.DOMNode, url: str) -> Dict[str, str]:
    title = ""
    author = ""
    published_at = ""
    site_name = urllib.parse.urlparse(url).netloc

    # Check JSON-LD first if available
    for ld in dom_parser.select_all(root, 'script[type="application/ld+json"]'):
        raw = ld.get_text().strip()
        if not raw:
            continue
        try:
            parsed = json.loads(raw)
            candidates = parsed if isinstance(parsed, list) else [parsed]
            for obj in candidates:
                if not isinstance(obj, dict):
                    continue
                if not title and isinstance(obj.get("headline"), str):
                    title = obj["headline"]
                if not published_at and isinstance(obj.get("datePublished"), str):
                    published_at = obj["datePublished"]
                auth = obj.get("author")
                if not author:
                    if isinstance(auth, dict) and isinstance(auth.get("name"), str):
                        author = auth["name"]
                    elif isinstance(auth, list) and auth and isinstance(auth[0], dict):
                        author = auth[0].get("name", "")
                    elif isinstance(auth, str):
                        author = auth
        except Exception:
            pass

    for meta in dom_parser.select_all(root, "meta"):
        prop = (meta.attrs.get("property") or meta.attrs.get("name") or "").lower()
        content = (meta.attrs.get("content") or "").strip()
        if not content:
            continue
        if prop in ("og:title", "twitter:title") and not title:
            title = content
        elif prop in ("author", "article:author", "dc.creator") and not author:
            author = content
        elif prop in ("article:published_time", "pubdate", "date", "dc.date") and not published_at:
            published_at = content
        elif prop == "og:site_name":
            site_name = content

    h1 = dom_parser.select_one(root, "article h1, main h1, h1")
    if h1 and h1.get_text().strip():
        title = h1.get_text().strip()
    elif not title:
        t_el = dom_parser.select_one(root, "title")
        if t_el:
            title = t_el.get_text().strip()

    if not author:
        auth_el = dom_parser.select_one(root, '[rel="author"], .author, .byline, [itemprop="author"]')
        if auth_el:
            author = auth_el.get_text().strip()

    if not published_at:
        time_el = dom_parser.select_one(root, "time[datetime], time")
        if time_el:
            published_at = (time_el.attrs.get("datetime") or time_el.get_text()).strip()

    return {
        "title": cleaner.normalize_whitespace(html.unescape(title)),
        "author": cleaner.normalize_whitespace(html.unescape(author)),
        "published_at": cleaner.normalize_date_iso(published_at) if published_at else "",
        "site_name": cleaner.normalize_whitespace(site_name),
    }


def _clean_text_line(s: str) -> str:
    txt = html.unescape(s or "")
    txt = txt.replace("Â", " ")
    return cleaner.normalize_whitespace(txt)


def _score_candidate(node: dom_parser.DOMNode) -> float:
    if _is_noise_node(node):
        return -1000.0

    score = 0.0
    if node.tag == "article":
        score += 60.0
    elif node.tag == "main":
        score += 45.0
    elif node.tag == "section":
        score += 15.0

    ident = f"{node.attrs.get('id', '')} {node.attrs.get('class', '')}"
    if POSITIVE_TOKEN_RE.search(ident):
        score += 30.0
    if NOISE_TOKEN_RE.search(ident):
        score -= 50.0

    # Paragraph density & link density check
    p_nodes = [p for p in dom_parser.select_all(node, "p") if not _is_noise_node(p)]
    p_chars = 0
    for p in p_nodes:
        t = _clean_text_line(p.get_text())
        if len(t) >= 25:
            p_chars += len(t)
            score += 8.0 + min(len(t) / 60.0, 12.0)

    if p_chars == 0:
        total_txt = _clean_text_line(node.get_text())
        p_chars = len(total_txt)
        score += min(p_chars / 100.0, 20.0)

    link_chars = sum(len(_clean_text_line(a.get_text())) for a in dom_parser.select_all(node, "a"))
    if p_chars > 0:
        link_density = link_chars / max(1, p_chars)
        if link_density > 0.55:
            score *= 0.25

    return score


def _pick_best_content_node(root: dom_parser.DOMNode) -> dom_parser.DOMNode:
    candidates: List[Tuple[float, dom_parser.DOMNode]] = []
    for sel in ("article", "main", '[role="main"]', "div", "section"):
        for node in dom_parser.select_all(root, sel):
            sc = _score_candidate(node)
            if sc > 10.0:
                candidates.append((sc, node))

    if candidates:
        candidates.sort(key=lambda item: item[0], reverse=True)
        return candidates[0][1]

    body = dom_parser.select_one(root, "body")
    return body if body else root


def _collect_blocks(
    node: dom_parser.DOMNode,
    base_url: str,
    blocks: List[Tuple[str, str]],
    seen_texts: set,
) -> None:
    if _is_noise_node(node):
        return

    tag = node.tag
    if tag in ("h1", "h2", "h3", "h4"):
        txt = _clean_text_line(node.get_text())
        if txt and txt.lower() not in seen_texts:
            seen_texts.add(txt.lower())
            blocks.append((tag, txt))
        return

    if tag == "blockquote":
        txt = _clean_text_line(node.get_text())
        if len(txt) >= 10 and txt.lower() not in seen_texts:
            seen_texts.add(txt.lower())
            blocks.append(("quote", txt))
        return

    if tag == "pre":
        raw_code = node.get_text().strip("\r\n")
        if raw_code and raw_code not in seen_texts:
            seen_texts.add(raw_code)
            blocks.append(("code", raw_code))
        return

    if tag in ("p", "li"):
        # Avoid double-collecting nested <p> inside <li>
        if tag == "li" and dom_parser.select_one(node, "ul, ol"):
            for ch in node.children:
                if not ch.tag.startswith("#"):
                    _collect_blocks(ch, base_url, blocks, seen_texts)
            return

        txt = _clean_text_line(node.get_text())
        if len(txt) >= 3 and txt.lower() not in seen_texts:
            seen_texts.add(txt.lower())
            blocks.append((tag, txt))
        return

    # Container node: recurse into element children; if leaf div with substantial text, capture it
    elem_children = [c for c in node.children if not c.tag.startswith("#")]
    if not elem_children and tag in ("div", "section", "article"):
        txt = _clean_text_line(node.get_text())
        if len(txt) >= 30 and txt.lower() not in seen_texts:
            seen_texts.add(txt.lower())
            blocks.append(("p", txt))
        return

    for ch in elem_children:
        _collect_blocks(ch, base_url, blocks, seen_texts)


def extract_article_content(html_text: str, url: str = "") -> Dict[str, Any]:
    """
    Extract clean readable article/page content in both Plain Text and Markdown formats.
    """
    root = dom_parser.parse_html(html_text or "")
    meta = _extract_meta(root, url)
    best_node = _pick_best_content_node(root)

    blocks: List[Tuple[str, str]] = []
    seen = set()
    if meta["title"]:
        seen.add(meta["title"].lower())

    _collect_blocks(best_node, url, blocks, seen)

    # Fallback if best_node yielded very little content: scan whole body excluding noise
    if sum(len(b[1]) for b in blocks) < 80:
        body = dom_parser.select_one(root, "body") or root
        blocks = []
        seen = {meta["title"].lower()} if meta["title"] else set()
        _collect_blocks(body, url, blocks, seen)

    plain_parts: List[str] = []
    md_parts: List[str] = []

    if meta["title"]:
        plain_parts.append(meta["title"])
        md_parts.append(f"# {meta['title']}")

    byline_bits = []
    if meta["author"]:
        byline_bits.append(f"Penulis: {meta['author']}")
    if meta["published_at"]:
        byline_bits.append(f"Tanggal: {meta['published_at']}")
    if url:
        byline_bits.append(f"Sumber: {cleaner.clean_url(url)}")
    if byline_bits:
        md_parts.append(" · ".join(byline_bits))

    paragraphs_only: List[str] = []
    for btype, text in blocks:
        if btype == "h1":
            plain_parts.append(f"\n{text}")
            md_parts.append(f"## {text}")
        elif btype == "h2":
            plain_parts.append(f"\n{text}")
            md_parts.append(f"## {text}")
        elif btype in ("h3", "h4"):
            plain_parts.append(f"\n{text}")
            md_parts.append(f"### {text}")
        elif btype == "li":
            plain_parts.append(f"- {text}")
            md_parts.append(f"- {text}")
        elif btype == "quote":
            plain_parts.append(f'"{text}"')
            md_parts.append(f"> {text}")
        elif btype == "code":
            plain_parts.append(text)
            md_parts.append(f"```\n{text}\n```")
        else:
            plain_parts.append(text)
            md_parts.append(text)
            paragraphs_only.append(text)

    plain_text = "\n\n".join(p.strip() for p in plain_parts if p.strip())
    markdown_text = "\n\n".join(m.strip() for m in md_parts if m.strip())

    words = plain_text.split()
    word_count = len(words)
    reading_minutes = max(1, round(word_count / 200)) if word_count > 0 else 0

    return {
        "title": meta["title"] or url,
        "author": meta["author"],
        "published_at": meta["published_at"],
        "site_name": meta["site_name"],
        "url": cleaner.clean_url(url),
        "word_count": word_count,
        "reading_minutes": reading_minutes,
        "paragraph_count": len(paragraphs_only),
        "plain_text": plain_text,
        "markdown": markdown_text,
        "excerpt": (paragraphs_only[0][:240] + ("…" if len(paragraphs_only[0]) > 240 else "")) if paragraphs_only else "",
    }

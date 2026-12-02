import gzip
import json
import ssl
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
import zlib
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

from . import article_reader, cleaner, database, dom_parser, robots_guard, sandbox_target, security


def _ts() -> str:
    return datetime.now(timezone.utc).astimezone().strftime("%H:%M:%S")


def fetch_url_content(
    url: str,
    timeout: float = 12.0,
    local_port: int = 8080,
    preferred_type: str = "auto",
) -> Tuple[int, str, str]:
    """Return (status_code, content_type, decoded_body)."""
    local_hit = sandbox_target.resolve_local_demo_url(url, local_port=local_port)
    if local_hit is not None:
        code, text = local_hit
        ctype = "application/rss+xml" if url.endswith(".xml") else "text/html"
        return code, ctype, text

    is_safe, unsafe_reason = security.validate_safe_public_url(url)
    if not is_safe:
        raise ValueError(unsafe_reason)

    if preferred_type == "json":
        accept_hdr = "application/json, text/plain;q=0.9, */*;q=0.8"
    elif preferred_type == "rss":
        accept_hdr = "application/rss+xml, application/atom+xml, application/xml, text/xml;q=0.9, */*;q=0.7"
    else:
        accept_hdr = "text/html,application/xhtml+xml,application/xml;q=0.9,application/json;q=0.8,*/*;q=0.7"

    ctx = ssl.create_default_context()
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": robots_guard.USER_AGENT,
            "Accept": accept_hdr,
            "Accept-Encoding": "gzip, deflate, identity",
            "Accept-Language": "id-ID,id;q=0.9,en-US;q=0.8,en;q=0.7",
        },
    )
    with urllib.request.urlopen(req, timeout=timeout, context=ctx) as resp:
        code = resp.getcode() or 200
        content_type = (resp.headers.get("Content-Type") or "").lower()
        raw_bytes = resp.read(2 * 1024 * 1024)  # Cap at 2MB per page
        encoding_hdr = (resp.headers.get("Content-Encoding") or "").lower()
        if "gzip" in encoding_hdr and raw_bytes:
            try:
                raw_bytes = gzip.decompress(raw_bytes)
            except OSError:
                pass
        elif "deflate" in encoding_hdr and raw_bytes:
            try:
                raw_bytes = zlib.decompress(raw_bytes)
            except zlib.error:
                try:
                    raw_bytes = zlib.decompress(raw_bytes, -zlib.MAX_WBITS)
                except zlib.error:
                    pass
        charset = resp.headers.get_content_charset() or "utf-8"
        try:
            text = raw_bytes.decode(charset, errors="replace")
        except LookupError:
            text = raw_bytes.decode("utf-8", errors="replace")
        # Strip UTF-8 BOM if present
        text = text.lstrip("\ufeff")
        return code, content_type, text


def detect_document_format(body_text: str, content_type: str = "") -> str:
    sample = (body_text or "").lstrip()
    head_low = sample[:1000].lower()
    ct_low = (content_type or "").lower()

    if sample.startswith(("{", "[")):
        return "json"
    if "<rss" in head_low or "<feed" in head_low or "<rdf:rdf" in head_low:
        return "rss"
    if "json" in ct_low and not sample.startswith("<"):
        return "json"
    if ("rss" in ct_low or "atom" in ct_low or "xml" in ct_low) and not sample.startswith("<!doctype html") and "<html" not in head_low:
        if "<item" in head_low or "<entry" in head_low:
            return "rss"
    return "html"


def auto_extract_html(
    root: dom_parser.DOMNode,
    current_url: str = "",
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """
    Intelligent zero-config HTML extractor when no CSS item_selector is specified
    (or when auto-falling back from JSON/RSS onto an HTML webpage).
    """
    default_schema = [
        {"name": "title", "transforms": ["trim"], "required": True},
        {"name": "summary", "transforms": ["trim"], "required": False},
        {"name": "url", "transforms": ["url"], "required": False},
    ]

    # Strategy 1: Semantic <article> or repeated card blocks
    for candidate_sel in ("article", "main li", "table tbody tr"):
        nodes = dom_parser.select_all(root, candidate_sel)
        if len(nodes) >= 2:
            rows: List[Dict[str, Any]] = []
            for n in nodes[:100]:
                if n.tag == "tr":
                    cells = [c.get_text().strip() for c in dom_parser.select_all(n, "td, th") if c.get_text().strip()]
                    if not cells:
                        continue
                    link_node = dom_parser.select_one(n, "a[href]")
                    rows.append({
                        "title": cells[0],
                        "summary": " | ".join(cells[1:4]),
                        "url": link_node.attrs.get("href", "") if link_node else current_url,
                    })
                else:
                    h_node = dom_parser.select_one(n, "h1, h2, h3, h4, a[href]")
                    p_node = dom_parser.select_one(n, "p")
                    a_node = dom_parser.select_one(n, "a[href]")
                    title_txt = h_node.get_text().strip() if h_node else n.get_text().strip()[:120]
                    if not title_txt:
                        continue
                    rows.append({
                        "title": title_txt,
                        "summary": p_node.get_text().strip() if p_node else "",
                        "url": a_node.attrs.get("href", "") if a_node else current_url,
                    })
            if rows:
                return rows, default_schema

    # Strategy 2: Headings (h1, h2, h3) + adjacent/parent paragraph & link
    headings = dom_parser.select_all(root, "h1, h2, h3")
    records: List[Dict[str, Any]] = []
    for h in headings[:80]:
        title_txt = h.get_text().strip()
        if not title_txt:
            continue
        link_node = dom_parser.select_one(h, "a[href]")
        if not link_node and h.parent and h.parent.tag == "a":
            link_node = h.parent
        summary_txt = ""
        if h.parent:
            p_in_parent = dom_parser.select_one(h.parent, "p")
            if p_in_parent:
                summary_txt = p_in_parent.get_text().strip()
        records.append({
            "title": title_txt,
            "summary": summary_txt,
            "url": link_node.attrs.get("href", "") if link_node else current_url,
        })

    if records:
        return records, default_schema

    # Strategy 3: Fallback to meaningful links or page title + body paragraph
    links = dom_parser.select_all(root, "a[href]")
    for a in links[:80]:
        txt = a.get_text().strip()
        href = a.attrs.get("href", "").strip()
        if len(txt) >= 4 and href and not href.startswith(("#", "javascript:")):
            records.append({
                "title": txt,
                "summary": "",
                "url": href,
            })

    if records:
        return records, default_schema

    title_el = dom_parser.select_one(root, "title")
    p_el = dom_parser.select_one(root, "p")
    if title_el or p_el:
        records.append({
            "title": title_el.get_text().strip() if title_el else current_url,
            "summary": p_el.get_text().strip() if p_el else "",
            "url": current_url,
        })
    return records, default_schema


def extract_from_html(
    html_text: str,
    item_selector: str,
    fields: List[Dict[str, Any]],
    next_page_selector: str = "",
    current_url: str = "",
) -> Tuple[List[Dict[str, Any]], Optional[str], List[Dict[str, Any]]]:
    root = dom_parser.parse_html(html_text)

    next_url: Optional[str] = None
    if next_page_selector.strip():
        nxt = dom_parser.select_one(root, next_page_selector.strip())
        if nxt and nxt.attrs.get("href"):
            next_url = urllib.parse.urljoin(current_url, nxt.attrs["href"])

    # Use smart auto-extraction when item_selector is blank and fields have no custom selectors
    has_custom_field_selectors = any((f.get("selector") or "").strip() for f in fields)
    if not item_selector.strip() and not has_custom_field_selectors:
        auto_rows, auto_schema = auto_extract_html(root, current_url=current_url)
        return auto_rows, next_url, (fields if fields else auto_schema)

    containers = dom_parser.select_all(root, item_selector or "body")
    records: List[Dict[str, Any]] = []
    for node in containers:
        row: Dict[str, Any] = {}
        for f in fields:
            fname = (f.get("name") or "").strip()
            if not fname:
                continue
            sel = (f.get("selector") or "").strip()
            attr = (f.get("attr") or "text").strip()
            multiple = bool(f.get("multiple", False))

            if multiple:
                targets = dom_parser.select_all(node, sel) if sel else [node]
                row[fname] = [dom_parser.extract_node_value(t, attr) for t in targets]
            else:
                target = dom_parser.select_one(node, sel) if sel else node
                row[fname] = dom_parser.extract_node_value(target, attr) if target else ""
        records.append(row)

    # Helpful fallback if user left default single selector on an unfamiliar HTML page and got empty values
    non_empty = [r for r in records if any(v not in ("", None, []) for v in r.values())]
    if not non_empty and not item_selector.strip():
        auto_rows, auto_schema = auto_extract_html(root, current_url=current_url)
        if auto_rows:
            return auto_rows, next_url, auto_schema

    return records, next_url, fields


def _local_tag(tag: str) -> str:
    return tag.split("}", 1)[-1] if "}" in tag else tag


def extract_from_rss(xml_text: str) -> List[Dict[str, Any]]:
    cleaned_xml = (xml_text or "").lstrip("\ufeff").strip()
    if not cleaned_xml:
        raise ValueError("Respons umpan RSS/XML kosong (0 byte).")
    try:
        root = ET.fromstring(cleaned_xml)
    except ET.ParseError as exc:
        raise ValueError(f"Dokumen bukan format XML/RSS yang valid ({exc}). Gunakan mode Otomatis atau HTML.") from exc

    records: List[Dict[str, Any]] = []
    for elem in root.iter():
        t = _local_tag(elem.tag).lower()
        if t in ("item", "entry"):
            rec: Dict[str, Any] = {
                "title": "",
                "url": "",
                "published_at": "",
                "category": "",
                "summary": "",
            }
            for ch in elem:
                ct = _local_tag(ch.tag).lower()
                txt = "".join(ch.itertext())
                if ct == "title":
                    rec["title"] = txt
                elif ct == "link":
                    href = ch.attrib.get("href")
                    rec["url"] = href if href else txt
                elif ct in ("pubdate", "published", "updated"):
                    rec["published_at"] = txt
                elif ct == "category":
                    rec["category"] = ch.attrib.get("term") or txt
                elif ct in ("description", "summary", "content"):
                    if not rec["summary"]:
                        rec["summary"] = txt
            records.append(rec)
    return records


def extract_from_json(json_text: str, item_path: str, fields: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    cleaned_txt = (json_text or "").lstrip("\ufeff").strip()
    if not cleaned_txt:
        raise ValueError("Respons dari server kosong (0 byte), tidak ada data JSON untuk dibaca.")

    try:
        data = json.loads(cleaned_txt)
    except json.JSONDecodeError as exc:
        snippet = cleaned_txt[:60].replace("\n", " ")
        raise ValueError(
            f"Respons URL bukan JSON valid (diawali dengan: '{snippet}...'). "
            f"Pilih format 'Otomatis deteksi' atau 'HTML' untuk halaman website biasa."
        ) from exc

    if item_path.strip():
        for key in item_path.strip().split("."):
            if isinstance(data, dict):
                data = data.get(key, [])
            elif isinstance(data, list) and key.isdigit():
                idx = int(key)
                data = data[idx] if 0 <= idx < len(data) else []
    elif isinstance(data, dict):
        # Auto-unwrap common JSON API envelope keys when item_path is blank
        for common_key in ("data", "items", "results", "records", "posts", "products", "entries", "articles"):
            if isinstance(data.get(common_key), list):
                data = data[common_key]
                break
        else:
            for v in data.values():
                if isinstance(v, list) and v and isinstance(v[0], dict):
                    data = v
                    break

    items = data if isinstance(data, list) else [data]
    records: List[Dict[str, Any]] = []
    has_custom_selectors = any((f.get("selector") or "").strip() for f in fields)

    for obj in items:
        if not isinstance(obj, dict):
            continue
        if not fields or not has_custom_selectors:
            flat = {}
            for k, v in obj.items():
                if isinstance(v, (str, int, float, bool)) or v is None:
                    flat[k] = "" if v is None else v
            if flat:
                records.append(flat)
        else:
            row = {}
            for f in fields:
                fname = f.get("name", "").strip()
                if not fname:
                    continue
                sel = f.get("selector", "").strip() or fname
                val: Any = obj
                for part in sel.split("."):
                    val = val.get(part) if isinstance(val, dict) else None
                row[fname] = val if val is not None else ""
            records.append(row)
    return records


def extract_document_smart(
    body: str,
    content_type: str,
    requested_type: str,
    item_selector: str,
    fields: List[Dict[str, Any]],
    next_page_selector: str = "",
    current_url: str = "",
) -> Tuple[List[Dict[str, Any]], Optional[str], List[Dict[str, Any]], Optional[str]]:
    """
    Unified smart extractor supporting 'auto', 'html', 'rss', and 'json',
    with automatic graceful fallback when a user selects JSON/RSS on an HTML webpage.
    Returns (raw_records, next_url, effective_fields_schema, notice_message).
    """
    if not (body or "").strip():
        raise ValueError(
            "Halaman mengembalikan konten kosong (0 byte). Situs mungkin memblokir bot atau merender penuh lewat JavaScript."
        )

    detected = detect_document_format(body, content_type)
    req_type = (requested_type or "auto").strip().lower()
    effective_type = detected if req_type == "auto" else req_type
    notice: Optional[str] = None

    if req_type in ("json", "rss") and detected == "html":
        # Check if HTML embeds JSON-LD when user explicitly asked for JSON
        if req_type == "json":
            root_probe = dom_parser.parse_html(body)
            ld_nodes = dom_parser.select_all(root_probe, 'script[type="application/ld+json"]')
            for ld in ld_nodes:
                ld_txt = ld.get_text().strip()
                if ld_txt.startswith(("{", "[")):
                    try:
                        recs = extract_from_json(ld_txt, item_selector, [])
                        if recs:
                            notice = "Halaman berupa HTML; berhasil mengekstrak blok structured data JSON-LD di dalamnya."
                            return recs, None, [], notice
                    except Exception:
                        pass

        effective_type = "html"
        notice = (
            f"URL mengembalikan halaman web HTML (bukan {req_type.upper()} mentah); "
            f"sistem otomatis beralih ke ekstraksi HTML agar tidak gagal."
        )

    rss_default_fields = [
        {"name": "title", "required": True},
        {"name": "url", "transforms": ["url"], "required": True},
        {"name": "published_at", "transforms": ["date_iso"]},
        {"name": "category", "transforms": ["trim"]},
        {"name": "summary", "transforms": ["trim"]},
    ]

    if effective_type == "article":
        art = article_reader.extract_article_content(body, url=current_url)
        raw_records = [
            {
                "title": art["title"],
                "author": art["author"],
                "published_at": art["published_at"],
                "word_count": art["word_count"],
                "content": art["plain_text"],
                "markdown": art["markdown"],
                "url": art["url"],
            }
        ]
        article_fields = [
            {"name": "title", "required": True},
            {"name": "author"},
            {"name": "published_at"},
            {"name": "word_count"},
            {"name": "content", "required": True},
            {"name": "markdown"},
            {"name": "url", "transforms": ["url"]},
        ]
        return raw_records, None, article_fields, notice

    if effective_type == "rss":
        raw_records = extract_from_rss(body)
        return raw_records, None, (fields or rss_default_fields), notice

    if effective_type == "json":
        raw_records = extract_from_json(body, item_selector, fields)
        # If auto-flattened JSON keys were used, don't drop records due to unconfigured required HTML fields
        has_custom_sel = any((f.get("selector") or "").strip() for f in fields)
        eff_fields = fields if has_custom_sel else []
        return raw_records, None, eff_fields, notice

    # Effective HTML
    # If falling back from JSON/RSS, ignore JSON key path in item_selector if it's not valid/empty
    html_item_sel = "" if notice else item_selector
    html_fields = [] if notice else fields
    raw_records, next_url, eff_fields = extract_from_html(
        body,
        item_selector=html_item_sel,
        fields=html_fields,
        next_page_selector=next_page_selector,
        current_url=current_url,
    )
    return raw_records, next_url, eff_fields, notice


def extract_quick_article(
    target_url: str,
    save_to_db: bool = False,
    local_port: int = 8080,
    db_path: str = database.DB_PATH,
) -> Dict[str, Any]:
    """
    One-click Article / Full-Content Reader Mode:
    1) Verify robots.txt permission
    2) Extract clean readable article (Plain Text + Markdown)
    3) Optionally save into SQLite under the Reader Mode archive source
    """
    started = time.monotonic()
    url = (target_url or "").strip()
    robots_info = robots_guard.check_robots_permission(
        url,
        local_resolver=lambda u: sandbox_target.resolve_local_demo_url(u, local_port=local_port),
    )
    if not robots_info["allowed"]:
        return {
            "ok": False,
            "blocked_by_robots": True,
            "robots": robots_info,
            "error": f"Penyalinan konten ditolak oleh kebijakan situs ({robots_info['matched_rule']})",
        }

    status_code, _, body = fetch_url_content(url, local_port=local_port, preferred_type="html")
    if status_code >= 400:
        return {
            "ok": False,
            "blocked_by_robots": False,
            "robots": robots_info,
            "error": f"Server mengembalikan HTTP {status_code} saat membuka halaman",
        }

    article = article_reader.extract_article_content(body, url=url)
    saved_info = None

    if save_to_db:
        archive_name = "Arsip Salinan Artikel (Reader Mode)"
        existing_sources = database.list_sources(db_path=db_path)
        archive_src = next((s for s in existing_sources if s["name"] == archive_name), None)
        if not archive_src:
            archive_src = database.create_source(
                {
                    "name": archive_name,
                    "target_url": article["url"] or url,
                    "source_type": "article",
                    "max_pages": 1,
                    "robots_status": robots_info["status"],
                    "robots_crawl_delay": robots_info["crawl_delay"],
                    "robots_checked_at": robots_info["checked_at"],
                    "cleaning_config": {
                        "strip_html": False,
                        "normalize_whitespace": False,
                        "resolve_urls": True,
                        "drop_empty_required": True,
                        "deduplicate": True,
                        "dedupe_mode": "upsert",
                        "dedupe_key": "url",
                    },
                },
                db_path=db_path,
            )

        run_id = database.create_run(archive_src["id"], trigger_type="manual", db_path=db_path)
        rec_data = {
            "title": article["title"],
            "author": article["author"],
            "published_at": article["published_at"],
            "word_count": article["word_count"],
            "content": article["plain_text"],
            "markdown": article["markdown"],
            "url": article["url"] or url,
        }
        rec_hash = cleaner.compute_record_hash(rec_data, dedupe_key="url")
        inserted, updated, dupes = database.save_collected_items(
            source_id=archive_src["id"],
            run_id=run_id,
            items=[
                {
                    "record_hash": rec_hash,
                    "item_url": rec_data["url"],
                    "raw_data": {"raw_html_chars": len(body), "source_url": url},
                    "cleaned_data": rec_data,
                    "changes": [{"field": "content", "before": f"{len(body)} karakter HTML mentah", "after": f"{article['word_count']} kata teks bersih"}],
                }
            ],
            dedupe_mode="upsert",
            db_path=db_path,
        )
        elapsed = int((time.monotonic() - started) * 1000)
        database.finish_run(
            run_id,
            {
                "status": "completed",
                "robots_allowed": True,
                "pages_fetched": 1,
                "raw_count": 1,
                "cleaned_count": 1,
                "saved_count": inserted,
                "updated_count": updated,
                "duplicate_count": dupes,
                "transformed_fields_count": 1,
                "duration_ms": elapsed,
                "logs": [
                    f"[{_ts()}] Reader Mode menyalin '{article['title']}' ({article['word_count']} kata)",
                    f"[{_ts()}] Tersimpan ke SQLite: {inserted} baru, {updated} diperbarui, {dupes} sudah ada",
                ],
            },
            db_path=db_path,
        )
        saved_info = {"inserted": inserted, "updated": updated, "duplicate": dupes, "source_id": archive_src["id"]}

    return {
        "ok": True,
        "blocked_by_robots": False,
        "robots": robots_info,
        "article": article,
        "saved": saved_info,
    }


def preview_scrape(payload: Dict[str, Any], local_port: int = 8080) -> Dict[str, Any]:
    """
    Dry-run 1 page without saving to DB:
    1) Check robots.txt permission
    2) Extract raw records (with auto-detection & graceful fallback)
    3) Run cleaning pipeline & return side-by-side comparison
    """
    target_url = (payload.get("target_url") or "").strip()
    source_type = payload.get("source_type", "auto")
    item_selector = payload.get("item_selector", "")
    fields = payload.get("fields") or []
    cleaning_config = payload.get("cleaning_config") or {
        "strip_html": True,
        "normalize_whitespace": True,
        "resolve_urls": True,
        "drop_empty_required": True,
        "deduplicate": True,
    }

    robots_info = robots_guard.check_robots_permission(
        target_url,
        local_resolver=lambda u: sandbox_target.resolve_local_demo_url(u, local_port=local_port),
    )
    if not robots_info["allowed"]:
        return {
            "ok": False,
            "blocked_by_robots": True,
            "robots": robots_info,
            "error": f"Pengambilan data ditolak oleh kebijakan situs ({robots_info['matched_rule']})",
        }

    status_code, content_type, body = fetch_url_content(
        target_url,
        local_port=local_port,
        preferred_type=source_type,
    )
    if status_code >= 400:
        return {
            "ok": False,
            "blocked_by_robots": False,
            "robots": robots_info,
            "error": f"HTTP {status_code} saat mengambil halaman target",
        }

    raw_records, _, fields_for_clean, notice = extract_document_smart(
        body=body,
        content_type=content_type,
        requested_type=source_type,
        item_selector=item_selector,
        fields=fields,
        next_page_selector=payload.get("next_page_selector", ""),
        current_url=target_url,
    )

    cleaned_items, stats = cleaner.run_cleaning_pipeline(
        raw_records=raw_records,
        fields_schema=fields_for_clean,
        cleaning_config=cleaning_config,
        base_url=target_url,
    )

    return {
        "ok": True,
        "blocked_by_robots": False,
        "robots": robots_info,
        "notice": notice,
        "stats": stats,
        "sample_items": cleaned_items[:10],
    }


def execute_source_run(
    source_id: int,
    trigger_type: str = "manual",
    local_port: int = 8080,
    db_path: str = database.DB_PATH,
) -> Dict[str, Any]:
    """Full pipeline: verify robots.txt -> scrape pages -> clean -> persist to SQLite -> record metrics."""
    started = time.monotonic()
    logs: List[str] = []

    source = database.get_source(source_id, db_path=db_path)
    if not source:
        raise ValueError(f"Source #{source_id} tidak ditemukan")

    run_id = database.create_run(source_id, trigger_type=trigger_type, db_path=db_path)
    logs.append(f"[{_ts()}] Memulai job '{source['name']}' (trigger: {trigger_type})")

    try:
        # 1. Verify robots.txt permission
        robots_info = robots_guard.check_robots_permission(
            source["target_url"],
            local_resolver=lambda u: sandbox_target.resolve_local_demo_url(u, local_port=local_port),
        )
        database.update_source_robots(
            source_id,
            status=robots_info["status"],
            crawl_delay=robots_info["crawl_delay"],
            db_path=db_path,
        )

        if not robots_info["allowed"]:
            msg = f"Dihentikan: scraping tidak diizinkan oleh robots.txt ({robots_info['matched_rule']})"
            logs.append(f"[{_ts()}] {msg}")
            elapsed = int((time.monotonic() - started) * 1000)
            return database.finish_run(
                run_id,
                {
                    "status": "blocked_robots",
                    "robots_allowed": False,
                    "duration_ms": elapsed,
                    "error_message": msg,
                    "logs": logs,
                },
                db_path=db_path,
            )

        logs.append(f"[{_ts()}] Izin robots.txt terverifikasi: {robots_info['matched_rule']}")

        # Respect Crawl-delay if larger than configured rate_limit_ms
        delay_sec = max(
            source["rate_limit_ms"] / 1000.0,
            float(robots_info["crawl_delay"] or 0.0),
        )

        # 2. Fetch & extract across pages
        all_raw_records: List[Dict[str, Any]] = []
        effective_fields: List[Dict[str, Any]] = source["fields"]
        pages_fetched = 0
        current_url: Optional[str] = source["target_url"]
        max_pages = max(1, int(source.get("max_pages", 1)))
        visited_urls = set()

        while current_url and pages_fetched < max_pages and current_url not in visited_urls:
            if pages_fetched > 0:
                pg_robots = robots_guard.check_robots_permission(
                    current_url,
                    local_resolver=lambda u: sandbox_target.resolve_local_demo_url(u, local_port=local_port),
                )
                if not pg_robots["allowed"]:
                    logs.append(f"[{_ts()}] Paginasi dihentikan karena path {current_url} dilarang robots.txt")
                    break
                time.sleep(min(delay_sec, 3.0))

            visited_urls.add(current_url)
            status_code, content_type, body = fetch_url_content(
                current_url,
                local_port=local_port,
                preferred_type=source["source_type"],
            )
            pages_fetched += 1
            logs.append(f"[{_ts()}] Mengambil halaman #{pages_fetched}: {current_url} (HTTP {status_code})")

            if status_code >= 400:
                raise RuntimeError(f"Server mengembalikan HTTP {status_code} pada {current_url}")

            page_records, next_url, eff_fields, notice = extract_document_smart(
                body=body,
                content_type=content_type,
                requested_type=source["source_type"],
                item_selector=source["item_selector"],
                fields=source["fields"],
                next_page_selector=source.get("next_page_selector", ""),
                current_url=current_url,
            )
            if notice and pages_fetched == 1:
                logs.append(f"[{_ts()}] Catatan: {notice}")
            effective_fields = eff_fields

            logs.append(f"[{_ts()}] Berhasil mengekstrak {len(page_records)} baris mentah dari halaman #{pages_fetched}")
            all_raw_records.extend(page_records)
            current_url = next_url

        # 3. Clean data
        cleaned_items, clean_stats = cleaner.run_cleaning_pipeline(
            raw_records=all_raw_records,
            fields_schema=effective_fields,
            cleaning_config=source["cleaning_config"],
            base_url=source["target_url"],
        )
        logs.append(
            f"[{_ts()}] Pembersihan selesai: {clean_stats['cleaned_count']} valid, "
            f"{clean_stats['dropped_count']} baris kosong/rusak dibuang, "
            f"{clean_stats['batch_duplicate_count']} duplikat batch dilewati, "
            f"{clean_stats['transformed_fields_count']} field dinormalisasi"
        )

        # 4. Save to SQLite database
        dedupe_mode = source["cleaning_config"].get("dedupe_mode", "upsert")
        inserted, updated, db_dupes = database.save_collected_items(
            source_id=source_id,
            run_id=run_id,
            items=cleaned_items,
            dedupe_mode=dedupe_mode,
            db_path=db_path,
        )
        total_dupes = clean_stats["batch_duplicate_count"] + db_dupes
        logs.append(
            f"[{_ts()}] Disimpan ke SQLite: {inserted} baru, {updated} diperbarui, {db_dupes} sudah ada di DB"
        )

        elapsed = int((time.monotonic() - started) * 1000)
        return database.finish_run(
            run_id,
            {
                "status": "completed",
                "robots_allowed": True,
                "pages_fetched": pages_fetched,
                "raw_count": clean_stats["raw_count"],
                "cleaned_count": clean_stats["cleaned_count"],
                "saved_count": inserted,
                "updated_count": updated,
                "duplicate_count": total_dupes,
                "dropped_count": clean_stats["dropped_count"],
                "transformed_fields_count": clean_stats["transformed_fields_count"],
                "duration_ms": elapsed,
                "error_message": None,
                "logs": logs,
            },
            db_path=db_path,
        )

    except Exception as exc:
        elapsed = int((time.monotonic() - started) * 1000)
        logs.append(f"[{_ts()}] Gagal: {exc}")
        return database.finish_run(
            run_id,
            {
                "status": "failed",
                "robots_allowed": True,
                "duration_ms": elapsed,
                "error_message": str(exc),
                "logs": logs,
            },
            db_path=db_path,
        )

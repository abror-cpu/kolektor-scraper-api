from typing import Any, Dict, List

from . import database, scheduler, scraper_engine


def get_presets(local_port: int = 8080) -> List[Dict[str, Any]]:
    base = f"http://127.0.0.1:{local_port}"
    return [
        {
            "id": "demo_catalog",
            "label": "Katalog Pustaka Data (Sandbox Lokal, 2 Halaman)",
            "description": "Katalog buku lokal dengan spasi berantakan, harga Rupiah, parameter tracking URL, baris korup, dan duplikat lintas halaman.",
            "config": {
                "name": "Katalog Pustaka Data Terbuka",
                "target_url": f"{base}/demo-site/catalog?page=1",
                "source_type": "html",
                "item_selector": "article.book-card",
                "next_page_selector": "a.next-page",
                "max_pages": 2,
                "rate_limit_ms": 300,
                "fields": [
                    {"name": "title", "selector": "h3.book-title a", "attr": "text", "transforms": ["trim"], "required": True},
                    {"name": "category", "selector": "span.badge-cat", "attr": "text", "transforms": ["titlecase"], "required": False},
                    {"name": "price_idr", "selector": "p.price-raw", "attr": "text", "transforms": ["currency"], "required": True},
                    {"name": "stock", "selector": "p.stock-raw", "attr": "text", "transforms": ["stock_status"], "required": False},
                    {"name": "rating", "selector": "span.rating", "attr": "class", "transforms": ["rating"], "required": False},
                    {"name": "url", "selector": "h3.book-title a", "attr": "href", "transforms": ["url"], "required": True},
                ],
                "cleaning_config": {
                    "strip_html": True,
                    "normalize_whitespace": True,
                    "resolve_urls": True,
                    "drop_empty_required": True,
                    "deduplicate": True,
                    "dedupe_mode": "upsert",
                    "dedupe_key": "url",
                },
            },
        },
        {
            "id": "demo_rss",
            "label": "Buletin Data Terbuka (RSS XML Feed Lokal)",
            "description": "Umpan RSS 2.0 dengan tag HTML di dalam deskripsi dan tanggal RFC-2822 yang dinormalisasi ke ISO-8601.",
            "config": {
                "name": "Buletin Data Terbuka Nusantara (RSS)",
                "target_url": f"{base}/demo-site/news-feed.xml",
                "source_type": "rss",
                "item_selector": "item",
                "next_page_selector": "",
                "max_pages": 1,
                "rate_limit_ms": 300,
                "fields": [
                    {"name": "title", "selector": "title", "attr": "text", "transforms": ["trim"], "required": True},
                    {"name": "category", "selector": "category", "attr": "text", "transforms": ["trim"], "required": False},
                    {"name": "published_at", "selector": "pubDate", "attr": "text", "transforms": ["date_iso"], "required": False},
                    {"name": "summary", "selector": "description", "attr": "text", "transforms": ["trim"], "required": False},
                    {"name": "url", "selector": "link", "attr": "text", "transforms": ["url"], "required": True},
                ],
                "cleaning_config": {
                    "strip_html": True,
                    "normalize_whitespace": True,
                    "resolve_urls": True,
                    "drop_empty_required": True,
                    "deduplicate": True,
                    "dedupe_mode": "upsert",
                    "dedupe_key": "url",
                },
            },
        },
        {
            "id": "books_toscrape",
            "label": "Books to Scrape (books.toscrape.com)",
            "description": "Situs sandbox publik resmi untuk menguji ekstraksi katalog buku, harga GBP, stok, dan paginasi.",
            "config": {
                "name": "Books to Scrape Public Sandbox",
                "target_url": "https://books.toscrape.com/catalogue/page-1.html",
                "source_type": "html",
                "item_selector": "article.product_pod",
                "next_page_selector": "li.next a",
                "max_pages": 2,
                "rate_limit_ms": 1000,
                "fields": [
                    {"name": "title", "selector": "h3 a", "attr": "title", "transforms": ["trim"], "required": True},
                    {"name": "price_gbp", "selector": "p.price_color", "attr": "text", "transforms": ["currency"], "required": True},
                    {"name": "availability", "selector": "p.instock", "attr": "text", "transforms": ["stock_status"], "required": False},
                    {"name": "rating", "selector": "p.star-rating", "attr": "class", "transforms": ["rating"], "required": False},
                    {"name": "url", "selector": "h3 a", "attr": "href", "transforms": ["url"], "required": True},
                ],
                "cleaning_config": {
                    "strip_html": True,
                    "normalize_whitespace": True,
                    "resolve_urls": True,
                    "drop_empty_required": True,
                    "deduplicate": True,
                    "dedupe_mode": "upsert",
                    "dedupe_key": "url",
                },
            },
        },
        {
            "id": "quotes_toscrape",
            "label": "Quotes to Scrape (quotes.toscrape.com)",
            "description": "Situs publik terbuka berisi kutipan tokoh, penulis, dan daftar tag multi-elemen.",
            "config": {
                "name": "Quotes to Scrape Archive",
                "target_url": "https://quotes.toscrape.com/",
                "source_type": "html",
                "item_selector": "div.quote",
                "next_page_selector": "li.next a",
                "max_pages": 2,
                "rate_limit_ms": 1000,
                "fields": [
                    {"name": "quote", "selector": "span.text", "attr": "text", "transforms": ["trim"], "required": True},
                    {"name": "author", "selector": "small.author", "attr": "text", "transforms": ["trim"], "required": True},
                    {"name": "tags", "selector": "div.tags a.tag", "attr": "text", "multiple": True, "transforms": ["lowercase"], "required": False},
                ],
                "cleaning_config": {
                    "strip_html": True,
                    "normalize_whitespace": True,
                    "resolve_urls": True,
                    "drop_empty_required": True,
                    "deduplicate": True,
                    "dedupe_mode": "upsert",
                    "dedupe_key": "quote",
                },
            },
        },
        {
            "id": "demo_blocked",
            "label": "Uji Halaman Diblokir robots.txt (Demo Kepatuhan)",
            "description": "Contoh sumber pada path /demo-site/private-internal yang secara eksplisit dilarang pada robots.txt.",
            "config": {
                "name": "Internal Area (Uji Blokir robots.txt)",
                "target_url": f"{base}/demo-site/private-internal",
                "source_type": "html",
                "item_selector": "h1",
                "next_page_selector": "",
                "max_pages": 1,
                "rate_limit_ms": 500,
                "fields": [
                    {"name": "heading", "selector": "", "attr": "text", "transforms": ["trim"], "required": True},
                ],
                "cleaning_config": {
                    "strip_html": True,
                    "normalize_whitespace": True,
                    "resolve_urls": True,
                    "drop_empty_required": True,
                    "deduplicate": True,
                    "dedupe_mode": "upsert",
                    "dedupe_key": "",
                },
            },
        },
    ]


def seed_initial_data_if_empty(local_port: int = 8080, db_path: str = database.DB_PATH) -> None:
    existing = database.list_sources(db_path)
    if existing:
        return

    preset_list = get_presets(local_port=local_port)
    # 1. Seed Demo Catalog + active schedule + execute initial run
    s1 = database.create_source(preset_list[0]["config"], db_path=db_path)
    nxt1 = scheduler.compute_next_run("cron", cron_expr="0 */6 * * *")
    database.upsert_schedule(
        source_id=s1["id"],
        enabled=True,
        schedule_type="cron",
        cron_expr="0 */6 * * *",
        interval_minutes=360,
        next_run_at=nxt1,
        db_path=db_path,
    )
    scraper_engine.execute_source_run(s1["id"], trigger_type="scheduled", local_port=local_port, db_path=db_path)

    # 2. Seed Demo RSS + interval schedule + execute initial run
    s2 = database.create_source(preset_list[1]["config"], db_path=db_path)
    nxt2 = scheduler.compute_next_run("interval", interval_minutes=30)
    database.upsert_schedule(
        source_id=s2["id"],
        enabled=True,
        schedule_type="interval",
        cron_expr="*/30 * * * *",
        interval_minutes=30,
        next_run_at=nxt2,
        db_path=db_path,
    )
    scraper_engine.execute_source_run(s2["id"], trigger_type="manual", local_port=local_port, db_path=db_path)

    # 3. Seed Disallowed target & execute once to demonstrate robots.txt enforcement in history
    s3 = database.create_source(preset_list[4]["config"], db_path=db_path)
    scraper_engine.execute_source_run(s3["id"], trigger_type="manual", local_port=local_port, db_path=db_path)

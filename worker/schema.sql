CREATE TABLE IF NOT EXISTS sources (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    target_url TEXT NOT NULL,
    source_type TEXT NOT NULL DEFAULT 'auto',
    item_selector TEXT NOT NULL DEFAULT '',
    next_page_selector TEXT NOT NULL DEFAULT '',
    max_pages INTEGER NOT NULL DEFAULT 1,
    rate_limit_ms INTEGER NOT NULL DEFAULT 800,
    fields_json TEXT NOT NULL DEFAULT '[]',
    cleaning_config_json TEXT NOT NULL DEFAULT '{}',
    robots_status TEXT NOT NULL DEFAULT 'unchecked',
    robots_crawl_delay REAL DEFAULT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS schedules (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    source_id INTEGER NOT NULL UNIQUE,
    enabled INTEGER NOT NULL DEFAULT 1,
    schedule_type TEXT NOT NULL DEFAULT 'interval',
    cron_expr TEXT NOT NULL DEFAULT '0 */6 * * *',
    interval_minutes INTEGER NOT NULL DEFAULT 30,
    last_run_at TEXT DEFAULT NULL,
    next_run_at TEXT DEFAULT NULL
);

CREATE TABLE IF NOT EXISTS scrape_runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    source_id INTEGER NOT NULL,
    source_name TEXT NOT NULL,
    target_url TEXT NOT NULL,
    trigger_type TEXT NOT NULL DEFAULT 'manual',
    status TEXT NOT NULL DEFAULT 'completed',
    robots_allowed INTEGER NOT NULL DEFAULT 1,
    pages_fetched INTEGER NOT NULL DEFAULT 1,
    raw_count INTEGER NOT NULL DEFAULT 0,
    cleaned_count INTEGER NOT NULL DEFAULT 0,
    saved_count INTEGER NOT NULL DEFAULT 0,
    updated_count INTEGER NOT NULL DEFAULT 0,
    duplicate_count INTEGER NOT NULL DEFAULT 0,
    dropped_count INTEGER NOT NULL DEFAULT 0,
    transformed_fields_count INTEGER NOT NULL DEFAULT 0,
    duration_ms INTEGER NOT NULL DEFAULT 0,
    error_message TEXT DEFAULT NULL,
    logs_json TEXT NOT NULL DEFAULT '[]',
    started_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS collected_items (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    source_id INTEGER NOT NULL,
    source_name TEXT NOT NULL,
    record_hash TEXT NOT NULL,
    item_url TEXT NOT NULL DEFAULT '',
    raw_data_json TEXT NOT NULL,
    cleaned_data_json TEXT NOT NULL,
    changes_json TEXT NOT NULL DEFAULT '[]',
    collected_at TEXT NOT NULL,
    UNIQUE(source_id, record_hash)
);

CREATE INDEX IF NOT EXISTS idx_items_source ON collected_items(source_id, id DESC);
CREATE INDEX IF NOT EXISTS idx_runs_id ON scrape_runs(id DESC);

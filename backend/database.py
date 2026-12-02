import csv
import io
import json
import os
import sqlite3
import threading
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DB_PATH = os.environ.get("KOLEKTOR_DB_PATH") or (
    "/tmp/scraper_platform.db"
    if os.environ.get("VERCEL")
    else os.path.join(BASE_DIR, "storage", "scraper_platform.db")
)

_db_lock = threading.RLock()


def now_iso() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def get_connection(db_path: str = DB_PATH) -> sqlite3.Connection:
    os.makedirs(os.path.dirname(db_path), exist_ok=True)
    conn = sqlite3.connect(db_path, timeout=30.0, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA foreign_keys=ON;")
    conn.execute("PRAGMA synchronous=NORMAL;")
    return conn


def init_db(db_path: str = DB_PATH) -> None:
    with _db_lock:
        conn = get_connection(db_path)
        try:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS sources (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    name TEXT NOT NULL,
                    target_url TEXT NOT NULL,
                    source_type TEXT NOT NULL DEFAULT 'html',
                    item_selector TEXT NOT NULL DEFAULT '',
                    next_page_selector TEXT NOT NULL DEFAULT '',
                    max_pages INTEGER NOT NULL DEFAULT 1,
                    rate_limit_ms INTEGER NOT NULL DEFAULT 800,
                    fields_json TEXT NOT NULL DEFAULT '[]',
                    cleaning_config_json TEXT NOT NULL DEFAULT '{}',
                    robots_status TEXT NOT NULL DEFAULT 'unchecked',
                    robots_crawl_delay REAL DEFAULT NULL,
                    robots_checked_at TEXT DEFAULT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS schedules (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    source_id INTEGER NOT NULL UNIQUE REFERENCES sources(id) ON DELETE CASCADE,
                    enabled INTEGER NOT NULL DEFAULT 1,
                    schedule_type TEXT NOT NULL DEFAULT 'interval',
                    cron_expr TEXT NOT NULL DEFAULT '0 */6 * * *',
                    interval_minutes INTEGER NOT NULL DEFAULT 60,
                    last_run_at TEXT DEFAULT NULL,
                    next_run_at TEXT DEFAULT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS scrape_runs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    source_id INTEGER NOT NULL REFERENCES sources(id) ON DELETE CASCADE,
                    trigger_type TEXT NOT NULL DEFAULT 'manual',
                    status TEXT NOT NULL DEFAULT 'running',
                    robots_allowed INTEGER NOT NULL DEFAULT 1,
                    pages_fetched INTEGER NOT NULL DEFAULT 0,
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
                    started_at TEXT NOT NULL,
                    finished_at TEXT DEFAULT NULL
                );

                CREATE TABLE IF NOT EXISTS collected_items (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    source_id INTEGER NOT NULL REFERENCES sources(id) ON DELETE CASCADE,
                    run_id INTEGER REFERENCES scrape_runs(id) ON DELETE SET NULL,
                    record_hash TEXT NOT NULL,
                    item_url TEXT NOT NULL DEFAULT '',
                    raw_data_json TEXT NOT NULL,
                    cleaned_data_json TEXT NOT NULL,
                    changes_json TEXT NOT NULL DEFAULT '[]',
                    collected_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    UNIQUE(source_id, record_hash)
                );

                CREATE INDEX IF NOT EXISTS idx_runs_source ON scrape_runs(source_id, started_at DESC);
                CREATE INDEX IF NOT EXISTS idx_items_source ON collected_items(source_id, collected_at DESC);
                CREATE INDEX IF NOT EXISTS idx_items_collected ON collected_items(collected_at DESC);
                """
            )
            conn.commit()
        finally:
            conn.close()


def _hydrate_source(row: sqlite3.Row) -> Dict[str, Any]:
    d = dict(row)
    d["fields"] = json.loads(d.pop("fields_json", "[]") or "[]")
    d["cleaning_config"] = json.loads(d.pop("cleaning_config_json", "{}") or "{}")
    return d


def list_sources(db_path: str = DB_PATH) -> List[Dict[str, Any]]:
    conn = get_connection(db_path)
    try:
        rows = conn.execute(
            """
            SELECT s.*,
                   sch.id AS schedule_id,
                   sch.enabled AS schedule_enabled,
                   sch.schedule_type,
                   sch.cron_expr,
                   sch.interval_minutes,
                   sch.next_run_at,
                   sch.last_run_at,
                   (SELECT COUNT(*) FROM collected_items ci WHERE ci.source_id = s.id) AS total_items,
                   (SELECT status FROM scrape_runs sr WHERE sr.source_id = s.id ORDER BY sr.id DESC LIMIT 1) AS last_run_status
            FROM sources s
            LEFT JOIN schedules sch ON sch.source_id = s.id
            ORDER BY s.id DESC
            """
        ).fetchall()
        result = []
        for r in rows:
            d = _hydrate_source(r)
            d["schedule"] = (
                {
                    "id": d.pop("schedule_id"),
                    "enabled": bool(d.pop("schedule_enabled")),
                    "schedule_type": d.pop("schedule_type"),
                    "cron_expr": d.pop("cron_expr"),
                    "interval_minutes": d.pop("interval_minutes"),
                    "next_run_at": d.pop("next_run_at"),
                    "last_run_at": d.pop("last_run_at"),
                }
                if d.get("schedule_id") is not None
                else None
            )
            for k in [
                "schedule_id",
                "schedule_enabled",
                "schedule_type",
                "cron_expr",
                "interval_minutes",
                "next_run_at",
                "last_run_at",
            ]:
                d.pop(k, None)
            result.append(d)
        return result
    finally:
        conn.close()


def get_source(source_id: int, db_path: str = DB_PATH) -> Optional[Dict[str, Any]]:
    sources = list_sources(db_path)
    for s in sources:
        if s["id"] == source_id:
            return s
    return None


def create_source(payload: Dict[str, Any], db_path: str = DB_PATH) -> Dict[str, Any]:
    ts = now_iso()
    default_cleaning = {
        "strip_html": True,
        "normalize_whitespace": True,
        "resolve_urls": True,
        "drop_empty_required": True,
        "deduplicate": True,
        "dedupe_mode": "upsert",
        "dedupe_key": "",
    }
    cleaning = {**default_cleaning, **(payload.get("cleaning_config") or {})}
    fields = payload.get("fields") or []

    with _db_lock:
        conn = get_connection(db_path)
        try:
            cur = conn.execute(
                """
                INSERT INTO sources (
                    name, target_url, source_type, item_selector, next_page_selector,
                    max_pages, rate_limit_ms, fields_json, cleaning_config_json,
                    robots_status, robots_crawl_delay, robots_checked_at,
                    created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    payload["name"].strip(),
                    payload["target_url"].strip(),
                    payload.get("source_type", "html"),
                    payload.get("item_selector", "").strip(),
                    payload.get("next_page_selector", "").strip(),
                    max(1, min(int(payload.get("max_pages", 1)), 20)),
                    max(100, int(payload.get("rate_limit_ms", 800))),
                    json.dumps(fields, ensure_ascii=False),
                    json.dumps(cleaning, ensure_ascii=False),
                    payload.get("robots_status", "unchecked"),
                    payload.get("robots_crawl_delay"),
                    payload.get("robots_checked_at"),
                    ts,
                    ts,
                ),
            )
            source_id = cur.lastrowid
            conn.commit()
        finally:
            conn.close()
    return get_source(source_id, db_path)


def update_source(source_id: int, payload: Dict[str, Any], db_path: str = DB_PATH) -> Optional[Dict[str, Any]]:
    existing = get_source(source_id, db_path)
    if not existing:
        return None
    ts = now_iso()
    cleaning = {**existing["cleaning_config"], **(payload.get("cleaning_config") or {})}
    fields = payload.get("fields") if "fields" in payload else existing["fields"]

    with _db_lock:
        conn = get_connection(db_path)
        try:
            conn.execute(
                """
                UPDATE sources SET
                    name = ?,
                    target_url = ?,
                    source_type = ?,
                    item_selector = ?,
                    next_page_selector = ?,
                    max_pages = ?,
                    rate_limit_ms = ?,
                    fields_json = ?,
                    cleaning_config_json = ?,
                    robots_status = ?,
                    robots_crawl_delay = ?,
                    robots_checked_at = ?,
                    updated_at = ?
                WHERE id = ?
                """,
                (
                    payload.get("name", existing["name"]).strip(),
                    payload.get("target_url", existing["target_url"]).strip(),
                    payload.get("source_type", existing["source_type"]),
                    payload.get("item_selector", existing["item_selector"]).strip(),
                    payload.get("next_page_selector", existing["next_page_selector"]).strip(),
                    max(1, min(int(payload.get("max_pages", existing["max_pages"])), 20)),
                    max(100, int(payload.get("rate_limit_ms", existing["rate_limit_ms"])),),
                    json.dumps(fields, ensure_ascii=False),
                    json.dumps(cleaning, ensure_ascii=False),
                    payload.get("robots_status", existing["robots_status"]),
                    payload.get("robots_crawl_delay", existing["robots_crawl_delay"]),
                    payload.get("robots_checked_at", existing["robots_checked_at"]),
                    ts,
                    source_id,
                ),
            )
            conn.commit()
        finally:
            conn.close()
    return get_source(source_id, db_path)


def update_source_robots(
    source_id: int, status: str, crawl_delay: Optional[float], db_path: str = DB_PATH
) -> None:
    ts = now_iso()
    with _db_lock:
        conn = get_connection(db_path)
        try:
            conn.execute(
                """
                UPDATE sources
                SET robots_status = ?, robots_crawl_delay = ?, robots_checked_at = ?, updated_at = ?
                WHERE id = ?
                """,
                (status, crawl_delay, ts, ts, source_id),
            )
            conn.commit()
        finally:
            conn.close()


def delete_source(source_id: int, db_path: str = DB_PATH) -> bool:
    with _db_lock:
        conn = get_connection(db_path)
        try:
            cur = conn.execute("DELETE FROM sources WHERE id = ?", (source_id,))
            conn.commit()
            return cur.rowcount > 0
        finally:
            conn.close()


def upsert_schedule(
    source_id: int,
    enabled: bool,
    schedule_type: str,
    cron_expr: str,
    interval_minutes: int,
    next_run_at: Optional[str],
    db_path: str = DB_PATH,
) -> Dict[str, Any]:
    ts = now_iso()
    with _db_lock:
        conn = get_connection(db_path)
        try:
            existing = conn.execute(
                "SELECT id FROM schedules WHERE source_id = ?", (source_id,)
            ).fetchone()
            if existing:
                conn.execute(
                    """
                    UPDATE schedules
                    SET enabled = ?, schedule_type = ?, cron_expr = ?,
                        interval_minutes = ?, next_run_at = ?, updated_at = ?
                    WHERE source_id = ?
                    """,
                    (
                        1 if enabled else 0,
                        schedule_type,
                        cron_expr.strip(),
                        max(1, int(interval_minutes)),
                        next_run_at,
                        ts,
                        source_id,
                    ),
                )
            else:
                conn.execute(
                    """
                    INSERT INTO schedules (
                        source_id, enabled, schedule_type, cron_expr,
                        interval_minutes, next_run_at, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        source_id,
                        1 if enabled else 0,
                        schedule_type,
                        cron_expr.strip(),
                        max(1, int(interval_minutes)),
                        next_run_at,
                        ts,
                        ts,
                    ),
                )
            conn.commit()
            row = conn.execute(
                """
                SELECT sch.*, s.name AS source_name, s.target_url
                FROM schedules sch
                JOIN sources s ON s.id = sch.source_id
                WHERE sch.source_id = ?
                """,
                (source_id,),
            ).fetchone()
            d = dict(row)
            d["enabled"] = bool(d["enabled"])
            return d
        finally:
            conn.close()


def delete_schedule(schedule_id: int, db_path: str = DB_PATH) -> bool:
    with _db_lock:
        conn = get_connection(db_path)
        try:
            cur = conn.execute("DELETE FROM schedules WHERE id = ?", (schedule_id,))
            conn.commit()
            return cur.rowcount > 0
        finally:
            conn.close()


def list_schedules(db_path: str = DB_PATH) -> List[Dict[str, Any]]:
    conn = get_connection(db_path)
    try:
        rows = conn.execute(
            """
            SELECT sch.*, s.name AS source_name, s.target_url, s.robots_status
            FROM schedules sch
            JOIN sources s ON s.id = sch.source_id
            ORDER BY sch.enabled DESC, sch.next_run_at ASC
            """
        ).fetchall()
        result = []
        for r in rows:
            d = dict(r)
            d["enabled"] = bool(d["enabled"])
            result.append(d)
        return result
    finally:
        conn.close()


def mark_schedule_triggered(
    schedule_id: int, last_run_at: str, next_run_at: Optional[str], db_path: str = DB_PATH
) -> None:
    with _db_lock:
        conn = get_connection(db_path)
        try:
            conn.execute(
                """
                UPDATE schedules
                SET last_run_at = ?, next_run_at = ?, updated_at = ?
                WHERE id = ?
                """,
                (last_run_at, next_run_at, now_iso(), schedule_id),
            )
            conn.commit()
        finally:
            conn.close()


def create_run(source_id: int, trigger_type: str = "manual", db_path: str = DB_PATH) -> int:
    ts = now_iso()
    with _db_lock:
        conn = get_connection(db_path)
        try:
            cur = conn.execute(
                """
                INSERT INTO scrape_runs (source_id, trigger_type, status, started_at, logs_json)
                VALUES (?, ?, 'running', ?, '[]')
                """,
                (source_id, trigger_type, ts),
            )
            run_id = cur.lastrowid
            conn.commit()
            return run_id
        finally:
            conn.close()


def finish_run(run_id: int, updates: Dict[str, Any], db_path: str = DB_PATH) -> Dict[str, Any]:
    ts = now_iso()
    with _db_lock:
        conn = get_connection(db_path)
        try:
            conn.execute(
                """
                UPDATE scrape_runs SET
                    status = ?,
                    robots_allowed = ?,
                    pages_fetched = ?,
                    raw_count = ?,
                    cleaned_count = ?,
                    saved_count = ?,
                    updated_count = ?,
                    duplicate_count = ?,
                    dropped_count = ?,
                    transformed_fields_count = ?,
                    duration_ms = ?,
                    error_message = ?,
                    logs_json = ?,
                    finished_at = ?
                WHERE id = ?
                """,
                (
                    updates.get("status", "completed"),
                    1 if updates.get("robots_allowed", True) else 0,
                    int(updates.get("pages_fetched", 0)),
                    int(updates.get("raw_count", 0)),
                    int(updates.get("cleaned_count", 0)),
                    int(updates.get("saved_count", 0)),
                    int(updates.get("updated_count", 0)),
                    int(updates.get("duplicate_count", 0)),
                    int(updates.get("dropped_count", 0)),
                    int(updates.get("transformed_fields_count", 0)),
                    int(updates.get("duration_ms", 0)),
                    updates.get("error_message"),
                    json.dumps(updates.get("logs", []), ensure_ascii=False),
                    ts,
                    run_id,
                ),
            )
            conn.commit()
            row = conn.execute(
                """
                SELECT r.*, s.name AS source_name, s.target_url
                FROM scrape_runs r
                JOIN sources s ON s.id = r.source_id
                WHERE r.id = ?
                """,
                (run_id,),
            ).fetchone()
            d = dict(row)
            d["logs"] = json.loads(d.pop("logs_json", "[]") or "[]")
            d["robots_allowed"] = bool(d["robots_allowed"])
            return d
        finally:
            conn.close()


def save_collected_items(
    source_id: int,
    run_id: int,
    items: List[Dict[str, Any]],
    dedupe_mode: str = "upsert",
    db_path: str = DB_PATH,
) -> Tuple[int, int, int]:
    """
    Persist cleaned items into SQLite.
    Returns (inserted_count, updated_count, skipped_duplicate_count).
    """
    inserted = 0
    updated = 0
    duplicates = 0
    ts = now_iso()

    with _db_lock:
        conn = get_connection(db_path)
        try:
            for item in items:
                rec_hash = item["record_hash"]
                raw_json = json.dumps(item["raw_data"], ensure_ascii=False)
                clean_json = json.dumps(item["cleaned_data"], ensure_ascii=False)
                changes_json = json.dumps(item.get("changes", []), ensure_ascii=False)
                item_url = item.get("item_url", "") or ""

                existing = conn.execute(
                    "SELECT id, cleaned_data_json FROM collected_items WHERE source_id = ? AND record_hash = ?",
                    (source_id, rec_hash),
                ).fetchone()

                if existing is None:
                    conn.execute(
                        """
                        INSERT INTO collected_items (
                            source_id, run_id, record_hash, item_url,
                            raw_data_json, cleaned_data_json, changes_json,
                            collected_at, updated_at
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            source_id,
                            run_id,
                            rec_hash,
                            item_url,
                            raw_json,
                            clean_json,
                            changes_json,
                            ts,
                            ts,
                        ),
                    )
                    inserted += 1
                else:
                    if dedupe_mode == "upsert" and existing["cleaned_data_json"] != clean_json:
                        conn.execute(
                            """
                            UPDATE collected_items
                            SET run_id = ?, item_url = ?, raw_data_json = ?,
                                cleaned_data_json = ?, changes_json = ?, updated_at = ?
                            WHERE id = ?
                            """,
                            (
                                run_id,
                                item_url,
                                raw_json,
                                clean_json,
                                changes_json,
                                ts,
                                existing["id"],
                            ),
                        )
                        updated += 1
                    else:
                        duplicates += 1
            conn.commit()
        finally:
            conn.close()
    return inserted, updated, duplicates


def list_runs(limit: int = 30, source_id: Optional[int] = None, db_path: str = DB_PATH) -> List[Dict[str, Any]]:
    conn = get_connection(db_path)
    try:
        if source_id is not None:
            rows = conn.execute(
                """
                SELECT r.*, s.name AS source_name, s.target_url
                FROM scrape_runs r
                JOIN sources s ON s.id = r.source_id
                WHERE r.source_id = ?
                ORDER BY r.id DESC
                LIMIT ?
                """,
                (source_id, limit),
            ).fetchall()
        else:
            rows = conn.execute(
                """
                SELECT r.*, s.name AS source_name, s.target_url
                FROM scrape_runs r
                JOIN sources s ON s.id = r.source_id
                ORDER BY r.id DESC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()
        result = []
        for r in rows:
            d = dict(r)
            d["logs"] = json.loads(d.pop("logs_json", "[]") or "[]")
            d["robots_allowed"] = bool(d["robots_allowed"])
            result.append(d)
        return result
    finally:
        conn.close()


def query_items(
    source_id: Optional[int] = None,
    search: str = "",
    limit: int = 50,
    offset: int = 0,
    db_path: str = DB_PATH,
) -> Dict[str, Any]:
    conn = get_connection(db_path)
    try:
        clauses = []
        params: List[Any] = []
        if source_id is not None:
            clauses.append("ci.source_id = ?")
            params.append(source_id)
        if search.strip():
            clauses.append("(ci.cleaned_data_json LIKE ? OR ci.item_url LIKE ?)")
            q = f"%{search.strip()}%"
            params.extend([q, q])

        where_sql = ("WHERE " + " AND ".join(clauses)) if clauses else ""

        total = conn.execute(
            f"SELECT COUNT(*) AS cnt FROM collected_items ci {where_sql}",
            params,
        ).fetchone()["cnt"]

        rows = conn.execute(
            f"""
            SELECT ci.*, s.name AS source_name
            FROM collected_items ci
            JOIN sources s ON s.id = ci.source_id
            {where_sql}
            ORDER BY ci.id DESC
            LIMIT ? OFFSET ?
            """,
            [*params, limit, offset],
        ).fetchall()

        items = []
        for r in rows:
            d = dict(r)
            d["raw_data"] = json.loads(d.pop("raw_data_json", "{}") or "{}")
            d["cleaned_data"] = json.loads(d.pop("cleaned_data_json", "{}") or "{}")
            d["changes"] = json.loads(d.pop("changes_json", "[]") or "[]")
            items.append(d)

        return {
            "total": total,
            "limit": limit,
            "offset": offset,
            "items": items,
        }
    finally:
        conn.close()


def delete_item(item_id: int, db_path: str = DB_PATH) -> bool:
    with _db_lock:
        conn = get_connection(db_path)
        try:
            cur = conn.execute("DELETE FROM collected_items WHERE id = ?", (item_id,))
            conn.commit()
            return cur.rowcount > 0
        finally:
            conn.close()


def purge_source_items(source_id: int, db_path: str = DB_PATH) -> int:
    with _db_lock:
        conn = get_connection(db_path)
        try:
            cur = conn.execute("DELETE FROM collected_items WHERE source_id = ?", (source_id,))
            conn.commit()
            return cur.rowcount
        finally:
            conn.close()


def export_items(
    fmt: str = "csv",
    source_id: Optional[int] = None,
    search: str = "",
    db_path: str = DB_PATH,
) -> Tuple[str, str, str]:
    """Return (content_string, mime_type, filename)."""
    data = query_items(source_id=source_id, search=search, limit=10000, offset=0, db_path=db_path)
    items = data["items"]
    suffix = f"source_{source_id}" if source_id else "all"

    if fmt == "json":
        payload = [
            {
                "id": it["id"],
                "source": it["source_name"],
                "collected_at": it["collected_at"],
                "item_url": it["item_url"],
                **it["cleaned_data"],
            }
            for it in items
        ]
        return (
            json.dumps(payload, indent=2, ensure_ascii=False),
            "application/json; charset=utf-8",
            f"dataset_{suffix}.json",
        )

    if fmt == "jsonl":
        lines = [
            json.dumps(
                {
                    "id": it["id"],
                    "source": it["source_name"],
                    "collected_at": it["collected_at"],
                    "item_url": it["item_url"],
                    **it["cleaned_data"],
                },
                ensure_ascii=False,
            )
            for it in items
        ]
        return (
            "\n".join(lines) + ("\n" if lines else ""),
            "application/x-ndjson; charset=utf-8",
            f"dataset_{suffix}.jsonl",
        )

    # Default CSV
    fieldnames = ["id", "source", "collected_at", "item_url"]
    dynamic_keys: List[str] = []
    for it in items:
        for k in it["cleaned_data"].keys():
            if k not in dynamic_keys and k not in fieldnames:
                dynamic_keys.append(k)
    all_cols = fieldnames + dynamic_keys

    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=all_cols)
    writer.writeheader()
    for it in items:
        row = {
            "id": it["id"],
            "source": it["source_name"],
            "collected_at": it["collected_at"],
            "item_url": it["item_url"],
        }
        for k in dynamic_keys:
            val = it["cleaned_data"].get(k, "")
            if isinstance(val, (list, dict)):
                val = json.dumps(val, ensure_ascii=False)
            row[k] = val
        writer.writerow(row)

    return (
        buf.getvalue(),
        "text/csv; charset=utf-8",
        f"dataset_{suffix}.csv",
    )


def get_dashboard_stats(db_path: str = DB_PATH) -> Dict[str, Any]:
    conn = get_connection(db_path)
    try:
        total_sources = conn.execute("SELECT COUNT(*) FROM sources").fetchone()[0]
        allowed_sources = conn.execute(
            "SELECT COUNT(*) FROM sources WHERE robots_status IN ('allowed', 'no_robots_txt')"
        ).fetchone()[0]
        active_schedules = conn.execute(
            "SELECT COUNT(*) FROM schedules WHERE enabled = 1"
        ).fetchone()[0]
        total_items = conn.execute("SELECT COUNT(*) FROM collected_items").fetchone()[0]

        run_totals = conn.execute(
            """
            SELECT
                COUNT(*) AS total_runs,
                COALESCE(SUM(raw_count), 0) AS sum_raw,
                COALESCE(SUM(saved_count + updated_count), 0) AS sum_saved,
                COALESCE(SUM(duplicate_count), 0) AS sum_duplicates,
                COALESCE(SUM(dropped_count), 0) AS sum_dropped,
                COALESCE(SUM(transformed_fields_count), 0) AS sum_transformed,
                SUM(CASE WHEN status = 'blocked_robots' THEN 1 ELSE 0 END) AS blocked_runs
            FROM scrape_runs
            """
        ).fetchone()

        recent_series = conn.execute(
            """
            SELECT r.id, s.name AS source_name, r.started_at, r.status,
                   r.raw_count, r.saved_count, r.updated_count,
                   r.duplicate_count, r.dropped_count, r.duration_ms
            FROM scrape_runs r
            JOIN sources s ON s.id = r.source_id
            ORDER BY r.id DESC
            LIMIT 12
            """
        ).fetchall()

        per_source_counts = conn.execute(
            """
            SELECT s.id, s.name, s.robots_status, COUNT(ci.id) AS item_count
            FROM sources s
            LEFT JOIN collected_items ci ON ci.source_id = s.id
            GROUP BY s.id
            ORDER BY item_count DESC, s.id ASC
            """
        ).fetchall()

        db_size_bytes = os.path.getsize(db_path) if os.path.exists(db_path) else 0

        return {
            "total_sources": total_sources,
            "allowed_sources": allowed_sources,
            "active_schedules": active_schedules,
            "total_items": total_items,
            "total_runs": run_totals["total_runs"] or 0,
            "sum_raw": run_totals["sum_raw"] or 0,
            "sum_saved": run_totals["sum_saved"] or 0,
            "sum_duplicates": run_totals["sum_duplicates"] or 0,
            "sum_dropped": run_totals["sum_dropped"] or 0,
            "sum_transformed": run_totals["sum_transformed"] or 0,
            "blocked_runs": run_totals["blocked_runs"] or 0,
            "db_size_bytes": db_size_bytes,
            "db_path": db_path,
            "run_series": [dict(r) for r in reversed(recent_series)],
            "source_breakdown": [dict(r) for r in per_source_counts],
        }
    finally:
        conn.close()

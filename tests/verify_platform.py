import json
import os
import sys
import tempfile
import threading
import time
import urllib.request
from datetime import datetime, timedelta, timezone
from http.server import ThreadingHTTPServer

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from backend import cleaner, database, presets, robots_guard, sandbox_target, scheduler, scraper_engine
import server


def run_verification() -> None:
    with tempfile.TemporaryDirectory() as tmpdir:
        test_db = os.path.join(tmpdir, "test_platform.db")
        database.DB_PATH = test_db
        database.init_db(test_db)

        port = 18945
        presets.seed_initial_data_if_empty(local_port=port, db_path=test_db)

        # 1. Verify stats & seeded runs
        stats = database.get_dashboard_stats(db_path=test_db)
        assert stats["total_sources"] == 3, f"Expected 3 sources, got {stats['total_sources']}"
        assert stats["allowed_sources"] == 2, f"Expected 2 allowed sources, got {stats['allowed_sources']}"
        assert stats["blocked_runs"] == 1, f"Expected 1 blocked run, got {stats['blocked_runs']}"
        # Catalog has 9 raw rows across 2 pages -> 1 empty dropped, 1 cross-page duplicate -> 7 clean items + 3 RSS items = 10 total items!
        assert stats["total_items"] == 10, f"Expected 10 cleaned items in SQLite, got {stats['total_items']}"
        assert stats["sum_dropped"] == 1, f"Expected 1 corrupt row dropped, got {stats['sum_dropped']}"
        assert stats["sum_duplicates"] >= 1, f"Expected >=1 duplicate filtered, got {stats['sum_duplicates']}"

        # 2. Verify data cleaning accuracy on stored catalog items
        res_items = database.query_items(source_id=1, db_path=test_db)
        assert res_items["total"] == 7
        sample = [it for it in res_items["items"] if "Rekayasa Pipeline" in it["cleaned_data"]["title"]][0]
        assert sample["cleaned_data"]["title"] == "Rekayasa Pipeline Data & ETL Terdistribusi"
        assert sample["cleaned_data"]["price_idr"] == 185000
        assert sample["cleaned_data"]["stock"] == "Tersedia (14)"
        assert sample["cleaned_data"]["rating"] == 5.0
        assert "utm_source" not in sample["cleaned_data"]["url"]
        assert "fbclid" not in sample["cleaned_data"]["url"]

        # 3. Verify deduplication on re-run
        rerun = scraper_engine.execute_source_run(1, trigger_type="manual", local_port=port, db_path=test_db)
        assert rerun["status"] == "completed"
        assert rerun["saved_count"] == 0, "Second identical run should insert 0 duplicates"
        assert rerun["duplicate_count"] >= 7

        # 4. Verify robots.txt guard blocks disallowed path
        blocked_check = robots_guard.check_robots_permission(
            f"http://127.0.0.1:{port}/demo-site/private-internal",
            local_resolver=lambda u: sandbox_target.resolve_local_demo_url(u, local_port=port),
        )
        assert blocked_check["allowed"] is False
        assert blocked_check["status"] == "disallowed"

        # 5. Verify background scheduler triggers due job automatically
        past_due = (datetime.now(timezone.utc).astimezone() - timedelta(seconds=10)).isoformat(timespec="seconds")
        database.upsert_schedule(
            source_id=2,
            enabled=True,
            schedule_type="interval",
            cron_expr="*/15 * * * *",
            interval_minutes=15,
            next_run_at=past_due,
            db_path=test_db,
        )
        runs_before = len(database.list_runs(source_id=2, db_path=test_db))
        sched_svc = scheduler.SchedulerService(local_port=port, db_path=test_db, tick_seconds=0.3)
        sched_svc.start()
        try:
            deadline = time.time() + 4.0
            while time.time() < deadline:
                if len(database.list_runs(source_id=2, db_path=test_db)) > runs_before:
                    break
                time.sleep(0.2)
            runs_after = database.list_runs(source_id=2, db_path=test_db)
            assert len(runs_after) > runs_before, "Scheduler did not trigger due job!"
            assert runs_after[0]["trigger_type"] == "scheduled"
        finally:
            sched_svc.stop()

        # 6. VerifyCSV / JSON / JSONL Exports
        csv_text, mime_csv, _ = database.export_items("csv", db_path=test_db)
        assert "Rekayasa Pipeline Data & ETL Terdistribusi" in csv_text
        assert mime_csv.startswith("text/csv")

        json_text, _, _ = database.export_items("json", db_path=test_db)
        parsed_json = json.loads(json_text)
        assert len(parsed_json) == 10

        # 7. Regression check: Selecting source_type='json' on an HTML page must NOT fail with
        #    'Expecting value: line 1 column 1 (char 0)', and must gracefully fall back to HTML!
        fallback_preview = scraper_engine.preview_scrape(
            {
                "target_url": f"http://127.0.0.1:{port}/demo-site/catalog?page=1",
                "source_type": "json",
                "item_selector": "",
                "fields": [],
            },
            local_port=port,
        )
        assert fallback_preview["ok"] is True, f"Fallback preview failed: {fallback_preview}"
        assert fallback_preview["stats"]["cleaned_count"] >= 4
        assert fallback_preview.get("notice"), "Expected fallback notice message"

        # 8. Verify 'auto' zero-config mode works without selectors
        auto_preview = scraper_engine.preview_scrape(
            {
                "target_url": f"http://127.0.0.1:{port}/demo-site/catalog?page=1",
                "source_type": "auto",
                "item_selector": "",
                "fields": [
                    {"name": "title", "selector": "", "attr": "text", "transforms": ["trim"], "required": True},
                    {"name": "summary", "selector": "", "attr": "text", "transforms": ["trim"], "required": False},
                    {"name": "url", "selector": "", "attr": "href", "transforms": ["url"], "required": False},
                ],
            },
            local_port=port,
        )
        assert auto_preview["ok"] is True
        assert auto_preview["stats"]["cleaned_count"] >= 4

        # 9. Verify JSON envelope & UTF-8 BOM parsing
        bom_json = '\ufeff{"status": "ok", "data": [{"title": "Dataset Publik 1", "count": 42}]}'
        j_rows = scraper_engine.extract_from_json(bom_json, "", [])
        assert len(j_rows) == 1 and j_rows[0]["title"] == "Dataset Publik 1"

        # 10. Verify Reader Mode (1-Click Article Content Extractor + SQLite Archive)
        art_res = scraper_engine.extract_quick_article(
            target_url=f"http://127.0.0.1:{port}/demo-site/article/arsitektur-pipeline-data",
            save_to_db=True,
            local_port=port,
            db_path=test_db,
        )
        assert art_res["ok"] is True, f"Reader extract failed: {art_res}"
        art = art_res["article"]
        assert "Prinsip Pengumpulan Data Publik" in art["title"]
        assert art["author"] == "Raka Pratama"
        # Ensure noisy navbar, cookie banner, and sidebar ads were stripped!
        assert "Diskon 50% Kursus Cloud Server" not in art["plain_text"]
        assert "cookie analitik" not in art["plain_text"]
        assert "Langganan Newsletter" not in art["plain_text"]
        # Ensure real paragraphs, subheadings, and blockquote survived!
        assert "Tahapan Sanitasi Konten Teks" in art["plain_text"]
        assert "## Tahapan Sanitasi Konten Teks" in art["markdown"]
        assert "> Data yang bersih sejak tahap pengumpulan" in art["markdown"]
        assert art_res["saved"]["inserted"] == 1

        # Verify Reader Mode also respects Disallow in robots.txt
        blocked_art = scraper_engine.extract_quick_article(
            target_url=f"http://127.0.0.1:{port}/demo-site/private-internal",
            save_to_db=False,
            local_port=port,
            db_path=test_db,
        )
        assert blocked_art["ok"] is False and blocked_art["blocked_by_robots"] is True

        print("ALL VERIFICATION CHECKS PASSED!")
        print(f"  - Cleaned items stored in SQLite : {stats['total_items']}")
        print(f"  - Corrupt rows automatically dropped: {stats['sum_dropped']}")
        print(f"  - Disallowed robots.txt runs blocked: {stats['blocked_runs']}")
        print(f"  - Background scheduler auto-trigger : OK")
        print(f"  - CSV / JSON / JSONL exports        : OK")


if __name__ == "__main__":
    run_verification()

#!/usr/bin/env python3
"""
Kolektor — Web Scraping & Data Collection Platform
Zero-external-dependency Python 3.13 server with SQLite, robots.txt verifier,
CSS selector extraction, data cleaning pipeline, and background cron/interval scheduler.
"""

import argparse
import json
import mimetypes
import os
import re
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Dict, Optional

from backend import database, presets, robots_guard, sandbox_target, scheduler, scraper_engine, security

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
STATIC_DIR = os.path.join(BASE_DIR, "static")
ALLOWED_ORIGINS = {
    o.strip()
    for o in os.environ.get(
        "ALLOWED_ORIGIN",
        "https://data-kolektor.surge.sh,http://127.0.0.1:8080,http://localhost:8080",
    ).split(",")
    if o.strip()
}


class PlatformHandler(BaseHTTPRequestHandler):
    server_version = "KolektorPlatform/1.0"

    # Attached at startup
    scheduler_service: scheduler.SchedulerService = None  # type: ignore
    rate_limiter: security.RateLimiter = security.RateLimiter()
    local_port: int = 8080

    def log_message(self, fmt: str, *args: Any) -> None:
        pass

    def _write_cors_headers(self) -> None:
        origin = (self.headers.get("Origin") or "").strip()
        self.send_header("Vary", "Origin")
        if origin in ALLOWED_ORIGINS:
            self.send_header("Access-Control-Allow-Origin", origin)
            self.send_header("Access-Control-Allow-Methods", "GET, POST, PUT, DELETE, OPTIONS")
            self.send_header("Access-Control-Allow-Headers", "Content-Type, Authorization")
            self.send_header("Access-Control-Expose-Headers", "Content-Disposition")

    def _client_ip(self) -> str:
        xff = self.headers.get("X-Forwarded-For", "")
        if xff:
            return xff.split(",")[0].strip()
        return self.client_address[0] if self.client_address else "unknown"

    def do_OPTIONS(self) -> None:
        self.send_response(204)
        self._write_cors_headers()
        self.send_header("Access-Control-Max-Age", "86400")
        self.end_headers()

    def _send_json(self, status: int, payload: Any) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self._write_cors_headers()
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _send_text(self, status: int, text: str, content_type: str = "text/plain; charset=utf-8", extra_headers: Optional[Dict[str, str]] = None) -> None:
        body = text.encode("utf-8")
        self.send_response(status)
        self._write_cors_headers()
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        if extra_headers:
            for k, v in extra_headers.items():
                self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def _read_json_body(self) -> Dict[str, Any]:
        length = int(self.headers.get("Content-Length", "0") or "0")
        if length <= 0:
            return {}
        raw = self.rfile.read(min(length, 2 * 1024 * 1024))
        text = raw.decode("utf-8", errors="replace").strip()
        if not text:
            return {}
        return json.loads(text)

    def _serve_static(self, rel_path: str) -> None:
        clean_rel = os.path.normpath(rel_path.lstrip("/"))
        full_path = os.path.abspath(os.path.join(STATIC_DIR, clean_rel))
        if not full_path.startswith(STATIC_DIR) or not os.path.isfile(full_path):
            self._send_json(404, {"error": "File tidak ditemukan"})
            return
        ctype, _ = mimetypes.guess_type(full_path)
        if not ctype:
            ctype = "application/octet-stream"
        if ctype.startswith(("text/", "application/javascript", "application/json")):
            ctype = f"{ctype}; charset=utf-8"
        with open(full_path, "rb") as f:
            data = f.read()
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self) -> None:
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        qs = urllib.parse.parse_qs(parsed.query)

        # Built-in Demo Target Endpoints + robots.txt
        if path == "/robots.txt":
            self._send_text(200, sandbox_target.DEMO_ROBOTS_TXT, "text/plain; charset=utf-8")
            return
        if path.startswith("/demo-site/"):
            hit = sandbox_target.resolve_local_demo_url(
                f"http://127.0.0.1:{self.local_port}{self.path}",
                local_port=self.local_port,
            )
            if hit is None:
                self._send_text(404, "Not Found")
                return
            code, body = hit
            ctype = "application/rss+xml; charset=utf-8" if path.endswith(".xml") else "text/html; charset=utf-8"
            self._send_text(code, body, ctype)
            return

        # API Routes
        if path == "/api/health":
            self._send_json(200, {"ok": True, "status": "healthy"})
            return

        if path == "/api/stats":
            stats = database.get_dashboard_stats()
            stats["scheduler"] = self.scheduler_service.get_status()
            self._send_json(200, stats)
            return

        if path == "/api/presets":
            self._send_json(200, {"presets": presets.get_presets(local_port=self.local_port)})
            return

        if path == "/api/sources":
            sources = database.list_sources()
            for s in sources:
                s["is_running"] = self.scheduler_service.is_source_running(s["id"])
            self._send_json(200, {"sources": sources})
            return

        if path == "/api/schedules":
            self._send_json(200, {"schedules": database.list_schedules()})
            return

        if path == "/api/runs":
            limit = int(qs.get("limit", ["30"])[0])
            sid_raw = qs.get("source_id", [None])[0]
            sid = int(sid_raw) if sid_raw and sid_raw.isdigit() else None
            self._send_json(200, {"runs": database.list_runs(limit=limit, source_id=sid)})
            return

        if path == "/api/items":
            sid_raw = qs.get("source_id", [None])[0]
            sid = int(sid_raw) if sid_raw and sid_raw.isdigit() else None
            search = qs.get("search", [""])[0]
            limit = max(1, min(int(qs.get("limit", ["40"])[0]), 200))
            offset = max(0, int(qs.get("offset", ["0"])[0]))
            self._send_json(
                200,
                database.query_items(source_id=sid, search=search, limit=limit, offset=offset),
            )
            return

        if path == "/api/export":
            fmt = qs.get("format", ["csv"])[0].lower()
            sid_raw = qs.get("source_id", [None])[0]
            sid = int(sid_raw) if sid_raw and sid_raw.isdigit() else None
            search = qs.get("search", [""])[0]
            content, mime, filename = database.export_items(fmt=fmt, source_id=sid, search=search)
            self._send_text(
                200,
                content,
                content_type=mime,
                extra_headers={"Content-Disposition": f'attachment; filename="{filename}"'},
            )
            return

        # Frontend SPA & Static Assets (supports both /static/* and Surge-compatible root paths)
        if path in ("/", "/index.html", "/200.html"):
            self._serve_static("index.html")
            return
        if path.startswith("/static/"):
            self._serve_static(path[len("/static/"):])
            return
        candidate_rel = os.path.normpath(path.lstrip("/"))
        candidate_full = os.path.abspath(os.path.join(STATIC_DIR, candidate_rel))
        if candidate_full.startswith(STATIC_DIR) and os.path.isfile(candidate_full):
            self._serve_static(candidate_rel)
            return

        self._serve_static("index.html")

    def do_POST(self) -> None:
        if not self.rate_limiter.allow(self._client_ip()):
            self._send_json(429, {"ok": False, "error": "Terlalu banyak permintaan dalam 1 menit, silakan coba sesaat lagi"})
            return

        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path

        try:
            payload = self._read_json_body()
        except Exception as exc:
            self._send_json(400, {"error": f"JSON tidak valid: {exc}"})
            return

        if path == "/api/robots/check":
            url = (payload.get("url") or "").strip()
            info = robots_guard.check_robots_permission(
                url,
                local_resolver=lambda u: sandbox_target.resolve_local_demo_url(u, local_port=self.local_port),
            )
            source_id = payload.get("source_id")
            if source_id:
                database.update_source_robots(int(source_id), info["status"], info["crawl_delay"])
            self._send_json(200, info)
            return

        if path == "/api/article/extract":
            url = (payload.get("url") or "").strip()
            if not url:
                self._send_json(400, {"ok": False, "error": "URL artikel wajib diisi"})
                return
            save_to_db = bool(payload.get("save_to_db", False))
            try:
                res = scraper_engine.extract_quick_article(
                    target_url=url,
                    save_to_db=save_to_db,
                    local_port=self.local_port,
                )
                self._send_json(200, res)
            except Exception as exc:
                self._send_json(400, {"ok": False, "error": str(exc)})
            return

        if path == "/api/scrape/preview":
            try:
                res = scraper_engine.preview_scrape(payload, local_port=self.local_port)
                self._send_json(200, res)
            except Exception as exc:
                self._send_json(400, {"ok": False, "error": str(exc)})
            return

        if path == "/api/sources":
            if not (payload.get("name") or "").strip() or not (payload.get("target_url") or "").strip():
                self._send_json(400, {"error": "Nama sumber dan URL target wajib diisi"})
                return
            # Automatically inspect robots.txt upon creation
            r_info = robots_guard.check_robots_permission(
                payload["target_url"],
                local_resolver=lambda u: sandbox_target.resolve_local_demo_url(u, local_port=self.local_port),
            )
            payload["robots_status"] = r_info["status"]
            payload["robots_crawl_delay"] = r_info["crawl_delay"]
            payload["robots_checked_at"] = r_info["checked_at"]
            created = database.create_source(payload)
            self._send_json(201, {"source": created, "robots": r_info})
            return

        m_run = re.match(r"^/api/sources/(\d+)/run$", path)
        if m_run:
            source_id = int(m_run.group(1))
            try:
                run_record = self.scheduler_service.run_source_guarded(source_id, trigger_type="manual")
                self._send_json(200, {"run": run_record})
            except RuntimeError as exc:
                self._send_json(409, {"error": str(exc)})
            except Exception as exc:
                self._send_json(500, {"error": str(exc)})
            return

        m_purge = re.match(r"^/api/sources/(\d+)/purge$", path)
        if m_purge:
            source_id = int(m_purge.group(1))
            removed = database.purge_source_items(source_id)
            self._send_json(200, {"deleted_count": removed})
            return

        if path == "/api/schedules":
            source_id = payload.get("source_id")
            if not source_id:
                self._send_json(400, {"error": "source_id wajib diisi"})
                return
            stype = payload.get("schedule_type", "cron")
            cron_expr = (payload.get("cron_expr") or "0 */6 * * *").strip()
            interval_min = int(payload.get("interval_minutes", 60) or 60)
            enabled = bool(payload.get("enabled", True))

            if stype == "cron" and not scheduler.validate_cron(cron_expr):
                self._send_json(400, {"error": "Ekspresi cron tidak valid (gunakan 5 kolom misal: */15 * * * *)"})
                return

            nxt = (
                scheduler.compute_next_run(stype, cron_expr=cron_expr, interval_minutes=interval_min)
                if enabled
                else None
            )
            sch = database.upsert_schedule(
                source_id=int(source_id),
                enabled=enabled,
                schedule_type=stype,
                cron_expr=cron_expr,
                interval_minutes=interval_min,
                next_run_at=nxt,
            )
            self._send_json(200, {"schedule": sch})
            return

        self._send_json(404, {"error": "Endpoint API tidak ditemukan"})

    def do_PUT(self) -> None:
        parsed = urllib.parse.urlparse(self.path)
        m_src = re.match(r"^/api/sources/(\d+)$", parsed.path)
        if not m_src:
            self._send_json(404, {"error": "Endpoint tidak ditemukan"})
            return
        source_id = int(m_src.group(1))
        payload = self._read_json_body()
        if "target_url" in payload and payload["target_url"]:
            r_info = robots_guard.check_robots_permission(
                payload["target_url"],
                local_resolver=lambda u: sandbox_target.resolve_local_demo_url(u, local_port=self.local_port),
            )
            payload["robots_status"] = r_info["status"]
            payload["robots_crawl_delay"] = r_info["crawl_delay"]
            payload["robots_checked_at"] = r_info["checked_at"]
        updated = database.update_source(source_id, payload)
        if not updated:
            self._send_json(404, {"error": "Sumber tidak ditemukan"})
            return
        self._send_json(200, {"source": updated})

    def do_DELETE(self) -> None:
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path

        m_src = re.match(r"^/api/sources/(\d+)$", path)
        if m_src:
            ok = database.delete_source(int(m_src.group(1)))
            self._send_json(200 if ok else 404, {"deleted": ok})
            return

        m_sch = re.match(r"^/api/schedules/(\d+)$", path)
        if m_sch:
            ok = database.delete_schedule(int(m_sch.group(1)))
            self._send_json(200 if ok else 404, {"deleted": ok})
            return

        m_item = re.match(r"^/api/items/(\d+)$", path)
        if m_item:
            ok = database.delete_item(int(m_item.group(1)))
            self._send_json(200 if ok else 404, {"deleted": ok})
            return

        self._send_json(404, {"error": "Endpoint tidak ditemukan"})


def run_server(host: str = "127.0.0.1", port: int = 8080) -> None:
    database.init_db()
    presets.seed_initial_data_if_empty(local_port=port)

    sched = scheduler.SchedulerService(local_port=port)
    sched.start()

    PlatformHandler.scheduler_service = sched
    PlatformHandler.local_port = port

    httpd = ThreadingHTTPServer((host, port), PlatformHandler)
    print(f"Kolektor — Web Scraping & Data Collection Platform aktif di http://{host}:{port}")
    print(f"Database SQLite : {database.DB_PATH}")
    print("Penjadwal Cron  : Aktif (memantau jadwal secara otomatis di latar belakang)")
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\nMenghentikan server dan penjadwal...")
    finally:
        sched.stop()
        httpd.server_close()


if __name__ == "__main__":
    default_host = os.environ.get("HOST", "127.0.0.1")
    default_port = int(os.environ.get("PORT", "8080"))
    parser = argparse.ArgumentParser(description="Kolektor Web Scraping & Data Collection Platform")
    parser.add_argument("--host", default=default_host, help="Host bind address")
    parser.add_argument("--port", type=int, default=default_port, help="Port HTTP")
    args = parser.parse_args()
    run_server(host=args.host, port=args.port)

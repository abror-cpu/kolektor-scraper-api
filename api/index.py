import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

os.environ.setdefault("PUBLIC_MODE", "1")
os.environ.setdefault("KOLEKTOR_DB_PATH", "/tmp/scraper_platform.db")

from backend import database, presets, scheduler
from server import PlatformHandler

_initialized = False
_sched = scheduler.SchedulerService(local_port=8080, db_path=database.DB_PATH)


def _ensure_ready() -> None:
    global _initialized
    if not _initialized:
        database.init_db(database.DB_PATH)
        presets.seed_initial_data_if_empty(local_port=8080, db_path=database.DB_PATH)
        _sched.started_at = database.now_iso()
        PlatformHandler.scheduler_service = _sched
        PlatformHandler.local_port = 8080
        _initialized = True
    _sched.check_due_once(sync=False)


class handler(PlatformHandler):
    def do_OPTIONS(self) -> None:
        super().do_OPTIONS()

    def do_GET(self) -> None:
        _ensure_ready()
        super().do_GET()

    def do_POST(self) -> None:
        _ensure_ready()
        super().do_POST()

    def do_PUT(self) -> None:
        _ensure_ready()
        super().do_PUT()

    def do_DELETE(self) -> None:
        _ensure_ready()
        super().do_DELETE()

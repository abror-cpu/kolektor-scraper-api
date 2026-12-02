import threading
from datetime import datetime, timedelta, timezone
from typing import Dict, Optional, Set

from . import database, scraper_engine


def _parse_cron_field(expr: str, min_val: int, max_val: int) -> Set[int]:
    values: Set[int] = set()
    for part in expr.split(","):
        part = part.strip()
        if not part:
            continue
        step = 1
        if "/" in part:
            base, step_str = part.split("/", 1)
            step = max(1, int(step_str))
        else:
            base = part

        if base == "*":
            start, end = min_val, max_val
        elif "-" in base:
            s_str, e_str = base.split("-", 1)
            start, end = int(s_str), int(e_str)
        else:
            val = int(base)
            if min_val == 0 and max_val == 6 and val == 7:
                val = 0
            start, end = val, val

        for v in range(start, end + 1, step):
            if min_val == 0 and max_val == 6 and v == 7:
                v = 0
            if min_val <= v <= max_val:
                values.add(v)

    if not values:
        raise ValueError(f"Ekspresi cron tidak valid pada bagian '{expr}'")
    return values


def validate_cron(cron_expr: str) -> bool:
    parts = (cron_expr or "").strip().split()
    if len(parts) != 5:
        return False
    try:
        _parse_cron_field(parts[0], 0, 59)
        _parse_cron_field(parts[1], 0, 23)
        _parse_cron_field(parts[2], 1, 31)
        _parse_cron_field(parts[3], 1, 12)
        _parse_cron_field(parts[4], 0, 6)
        return True
    except Exception:
        return False


def compute_next_run(
    schedule_type: str,
    cron_expr: str = "0 */6 * * *",
    interval_minutes: int = 60,
    after_dt: Optional[datetime] = None,
) -> str:
    now_local = (after_dt or datetime.now(timezone.utc).astimezone()).replace(
        second=0, microsecond=0
    )

    if schedule_type == "interval":
        mins = max(1, int(interval_minutes or 60))
        base = after_dt or datetime.now(timezone.utc).astimezone()
        nxt = base + timedelta(minutes=mins)
        return nxt.isoformat(timespec="seconds")

    parts = (cron_expr or "").strip().split()
    if len(parts) != 5:
        raise ValueError("Format cron harus terdiri dari 5 kolom: menit jam tanggal bulan hari")

    minutes = _parse_cron_field(parts[0], 0, 59)
    hours = _parse_cron_field(parts[1], 0, 23)
    days = _parse_cron_field(parts[2], 1, 31)
    months = _parse_cron_field(parts[3], 1, 12)
    weekdays = _parse_cron_field(parts[4], 0, 6)  # 0 = Sunday in cron

    candidate = now_local + timedelta(minutes=1)
    # Search up to 366 days ahead
    for _ in range(527040):
        cron_dow = (candidate.weekday() + 1) % 7  # Python Mon=0..Sun=6 -> Cron Sun=0..Sat=6
        if (
            candidate.month in months
            and candidate.day in days
            and cron_dow in weekdays
            and candidate.hour in hours
            and candidate.minute in minutes
        ):
            return candidate.isoformat(timespec="seconds")
        candidate += timedelta(minutes=1)

    return (now_local + timedelta(hours=24)).isoformat(timespec="seconds")


class SchedulerService:
    def __init__(self, local_port: int = 8080, db_path: str = database.DB_PATH, tick_seconds: float = 5.0):
        self.local_port = local_port
        self.db_path = db_path
        self.tick_seconds = tick_seconds
        self._stop_event = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._lock = threading.Lock()
        self._running_sources: Set[int] = set()
        self.started_at: Optional[str] = None
        self.last_tick_at: Optional[str] = None

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop_event.clear()
        self.started_at = datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")
        self._refresh_missing_next_runs()
        self._thread = threading.Thread(target=self._loop, name="ScraperScheduler", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop_event.set()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=3.0)

    def is_source_running(self, source_id: int) -> bool:
        with self._lock:
            return source_id in self._running_sources

    def get_status(self) -> Dict:
        with self._lock:
            running_ids = sorted(list(self._running_sources))
        return {
            "running": bool(self._thread and self._thread.is_alive()),
            "started_at": self.started_at,
            "last_tick_at": self.last_tick_at,
            "active_source_ids": running_ids,
        }

    def run_source_guarded(self, source_id: int, trigger_type: str = "manual") -> Dict:
        with self._lock:
            if source_id in self._running_sources:
                raise RuntimeError("Source sedang berjalan, harap tunggu hingga selesai")
            self._running_sources.add(source_id)
        try:
            return scraper_engine.execute_source_run(
                source_id=source_id,
                trigger_type=trigger_type,
                local_port=self.local_port,
                db_path=self.db_path,
            )
        finally:
            with self._lock:
                self._running_sources.discard(source_id)

    def _refresh_missing_next_runs(self) -> None:
        schedules = database.list_schedules(self.db_path)
        for sch in schedules:
            if sch["enabled"] and not sch.get("next_run_at"):
                nxt = compute_next_run(
                    schedule_type=sch["schedule_type"],
                    cron_expr=sch["cron_expr"],
                    interval_minutes=sch["interval_minutes"],
                )
                database.upsert_schedule(
                    source_id=sch["source_id"],
                    enabled=True,
                    schedule_type=sch["schedule_type"],
                    cron_expr=sch["cron_expr"],
                    interval_minutes=sch["interval_minutes"],
                    next_run_at=nxt,
                    db_path=self.db_path,
                )

    def check_due_once(self, sync: bool = False) -> None:
        now_dt = datetime.now(timezone.utc).astimezone()
        self.last_tick_at = now_dt.isoformat(timespec="seconds")
        try:
            schedules = database.list_schedules(self.db_path)
            for sch in schedules:
                if not sch["enabled"] or not sch.get("next_run_at"):
                    continue
                try:
                    due_dt = datetime.fromisoformat(sch["next_run_at"])
                except ValueError:
                    continue
                if now_dt >= due_dt:
                    nxt = compute_next_run(
                        schedule_type=sch["schedule_type"],
                        cron_expr=sch["cron_expr"],
                        interval_minutes=sch["interval_minutes"],
                        after_dt=now_dt,
                    )
                    database.mark_schedule_triggered(
                        schedule_id=sch["id"],
                        last_run_at=now_dt.isoformat(timespec="seconds"),
                        next_run_at=nxt,
                        db_path=self.db_path,
                    )
                    if sync:
                        self._safe_scheduled_exec(sch["source_id"])
                    else:
                        threading.Thread(
                            target=self._safe_scheduled_exec,
                            args=(sch["source_id"],),
                            daemon=True,
                        ).start()
        except Exception:
            pass

    def _loop(self) -> None:
        while not self._stop_event.is_set():
            self.check_due_once(sync=False)
            self._stop_event.wait(self.tick_seconds)

    def _safe_scheduled_exec(self, source_id: int) -> None:
        try:
            self.run_source_guarded(source_id, trigger_type="scheduled")
        except Exception:
            pass

import ssl
import urllib.error
import urllib.parse
import urllib.request
import urllib.robotparser
from datetime import datetime, timezone
from typing import Any, Callable, Dict, List, Optional, Tuple

from . import security

BOT_NAME = "CollectorStudioBot"
USER_AGENT = f"{BOT_NAME}/1.0 (+polite-web-scraper; respects-robots-txt)"


def now_iso() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def _extract_sitemaps_and_rules(raw_text: str, path: str) -> Dict[str, Any]:
    sitemaps: List[str] = []
    disallow_rules: List[str] = []
    allow_rules: List[str] = []
    active_agent = ""
    applies = False

    for raw_line in raw_text.splitlines():
        line = raw_line.split("#", 1)[0].strip()
        if not line or ":" not in line:
            continue
        key, val = [p.strip() for p in line.split(":", 1)]
        k_lower = key.lower()
        if k_lower == "sitemap" and val:
            sitemaps.append(val)
        elif k_lower == "user-agent":
            active_agent = val.lower()
            applies = active_agent in ("*", BOT_NAME.lower())
        elif applies and k_lower == "disallow" and val:
            disallow_rules.append(val)
        elif applies and k_lower == "allow" and val:
            allow_rules.append(val)

    matched_rule = "Diizinkan (tidak ada aturan Disallow yang melarang path ini)"
    for rule in disallow_rules:
        if rule == "/" or path.startswith(rule.rstrip("*")):
            matched_rule = f"Disallow: {rule} (User-agent: *)"
    for rule in allow_rules:
        if path.startswith(rule.rstrip("*")):
            matched_rule = f"Allow: {rule}"

    return {
        "sitemaps": sitemaps[:10],
        "disallow_rules": disallow_rules[:20],
        "allow_rules": allow_rules[:20],
        "matched_rule": matched_rule,
    }


def check_robots_permission(
    target_url: str,
    timeout: float = 8.0,
    local_resolver: Optional[Callable[[str], Optional[Tuple[int, str]]]] = None,
) -> Dict[str, Any]:
    """
    Verify whether `target_url` allows polite scraping according to RFC 9309 robots.txt.
    `local_resolver` allows resolving built-in local sandbox endpoints directly without socket deadlock.
    """
    parsed = urllib.parse.urlparse(target_url.strip())
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        return {
            "allowed": False,
            "status": "invalid_url",
            "robots_url": "",
            "crawl_delay": None,
            "sitemaps": [],
            "matched_rule": "URL tidak valid (gunakan skema http:// atau https://)",
            "raw_preview": "",
            "checked_at": now_iso(),
        }

    robots_url = f"{parsed.scheme}://{parsed.netloc}/robots.txt"
    path = parsed.path or "/"
    if parsed.query:
        path = f"{path}?{parsed.query}"

    status_code = 200
    raw_text = ""

    try:
        local_hit = local_resolver(robots_url) if local_resolver else None
        target_is_builtin_demo = (local_resolver(target_url) is not None) if local_resolver else False
        if local_hit is not None and target_is_builtin_demo:
            status_code, raw_text = local_hit
        else:
            is_safe, unsafe_reason = security.validate_safe_public_url(target_url)
            if not is_safe:
                return {
                    "allowed": False,
                    "status": "disallowed",
                    "robots_url": "",
                    "crawl_delay": None,
                    "sitemaps": [],
                    "matched_rule": unsafe_reason,
                    "raw_preview": "",
                    "checked_at": now_iso(),
                }
            ctx = ssl.create_default_context()
            req = urllib.request.Request(
                robots_url,
                headers={
                    "User-Agent": USER_AGENT,
                    "Accept": "text/plain,*/*;q=0.8",
                },
            )
            with urllib.request.urlopen(req, timeout=timeout, context=ctx) as resp:
                status_code = resp.getcode() or 200
                raw_bytes = resp.read(131072)
                raw_text = raw_bytes.decode("utf-8", errors="replace")
    except urllib.error.HTTPError as e:
        if e.code in (404, 410):
            return {
                "allowed": True,
                "status": "no_robots_txt",
                "robots_url": robots_url,
                "crawl_delay": None,
                "sitemaps": [],
                "matched_rule": f"HTTP {e.code} (Tidak ada file robots.txt — diizinkan sesuai standar RFC 9309)",
                "raw_preview": "",
                "checked_at": now_iso(),
            }
        if e.code in (401, 403):
            return {
                "allowed": False,
                "status": "disallowed",
                "robots_url": robots_url,
                "crawl_delay": None,
                "sitemaps": [],
                "matched_rule": f"HTTP {e.code} pada robots.txt — akses dibatasi penuh oleh server",
                "raw_preview": "",
                "checked_at": now_iso(),
            }
        return {
            "allowed": False,
            "status": "unreachable",
            "robots_url": robots_url,
            "crawl_delay": None,
            "sitemaps": [],
            "matched_rule": f"Gagal memeriksa robots.txt (HTTP {e.code})",
            "raw_preview": "",
            "checked_at": now_iso(),
        }
    except Exception as exc:
        return {
            "allowed": False,
            "status": "unreachable",
            "robots_url": robots_url,
            "crawl_delay": None,
            "sitemaps": [],
            "matched_rule": f"Tidak dapat menghubungi server untuk memverifikasi robots.txt: {exc}",
            "raw_preview": "",
            "checked_at": now_iso(),
        }

    if status_code in (404, 410):
        return {
            "allowed": True,
            "status": "no_robots_txt",
            "robots_url": robots_url,
            "crawl_delay": None,
            "sitemaps": [],
            "matched_rule": "Tidak ada file robots.txt (diizinkan sesuai RFC 9309)",
            "raw_preview": "",
            "checked_at": now_iso(),
        }

    rp = urllib.robotparser.RobotFileParser()
    rp.set_url(robots_url)
    rp.parse(raw_text.splitlines())

    can_fetch = rp.can_fetch(BOT_NAME, target_url) and rp.can_fetch("*", target_url)
    delay = rp.crawl_delay(BOT_NAME)
    if delay is None:
        delay = rp.crawl_delay("*")
    crawl_delay = float(delay) if delay is not None else None

    meta = _extract_sitemaps_and_rules(raw_text, path)
    if can_fetch:
        matched = meta["matched_rule"]
        if matched.startswith("Disallow:"):
            matched = "Diizinkan oleh evaluasi aturan spesifik robots.txt"
    else:
        matched = meta["matched_rule"]
        if not matched.startswith("Disallow:"):
            matched = "Diblokir oleh aturan Disallow pada robots.txt"

    return {
        "allowed": bool(can_fetch),
        "status": "allowed" if can_fetch else "disallowed",
        "robots_url": robots_url,
        "crawl_delay": crawl_delay,
        "sitemaps": meta["sitemaps"],
        "matched_rule": matched,
        "raw_preview": raw_text[:2000],
        "checked_at": now_iso(),
    }


Tuple_Status_Body = Any

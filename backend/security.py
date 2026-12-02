"""
Public deployment security guards:
1. Anti-SSRF URL & DNS validation (blocks loopback, RFC1918 private networks, link-local cloud metadata 169.254.169.254).
2. Lightweight in-memory sliding-window per-IP rate limiter for public mutation/scrape endpoints.
"""

import ipaddress
import os
import socket
import threading
import time
import urllib.parse
from collections import deque
from typing import Deque, Dict, Tuple


def is_public_mode() -> bool:
    return os.environ.get("PUBLIC_MODE", "0").strip().lower() in ("1", "true", "yes", "on")


def validate_safe_public_url(url: str) -> Tuple[bool, str]:
    """
    Validate that `url` uses http/https and (when PUBLIC_MODE=1) does not resolve
    to loopback, private, link-local, multicast, or cloud metadata addresses.
    """
    parsed = urllib.parse.urlparse((url or "").strip())
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        return False, "URL tidak valid (gunakan http:// atau https://)"

    if not is_public_mode():
        return True, ""

    host = parsed.hostname.strip().lower()
    if host in ("localhost", "0.0.0.0", "metadata.google.internal", "metadata"):
        return False, "Akses ke alamat internal atau lokal diblokir pada server publik"

    try:
        infos = socket.getaddrinfo(host, parsed.port or (443 if parsed.scheme == "https" else 80), type=socket.SOCK_STREAM)
    except socket.gaierror:
        return False, f"Domain '{host}' tidak dapat ditemukan (DNS gagal)"

    for info in infos:
        ip_str = info[4][0]
        try:
            ip_obj = ipaddress.ip_address(ip_str)
        except ValueError:
            return False, "Alamat IP tujuan tidak valid"

        if (
            ip_obj.is_loopback
            or ip_obj.is_private
            or ip_obj.is_link_local
            or ip_obj.is_multicast
            or ip_obj.is_reserved
            or ip_obj.is_unspecified
        ):
            return False, "Pengambilan dari jaringan privat/internal tidak diizinkan pada server publik"

    return True, ""


class RateLimiter:
    def __init__(self, max_requests: int = 45, window_seconds: float = 60.0) -> None:
        self.max_requests = max_requests
        self.window_seconds = window_seconds
        self._lock = threading.Lock()
        self._hits: Dict[str, Deque[float]] = {}

    def allow(self, client_ip: str) -> bool:
        now = time.monotonic()
        cutoff = now - self.window_seconds
        key = client_ip or "unknown"
        with self._lock:
            q = self._hits.get(key)
            if q is None:
                q = deque()
                self._hits[key] = q
            while q and q[0] < cutoff:
                q.popleft()
            if len(q) >= self.max_requests:
                return False
            q.append(now)
            return True

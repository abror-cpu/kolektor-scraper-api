import hashlib
import html
import json
import re
import urllib.parse
from email.utils import parsedate_to_datetime
from typing import Any, Dict, List, Optional, Tuple

_TAG_RE = re.compile(r"<[^>]+>")
_SCRIPT_STYLE_RE = re.compile(r"<(script|style)[^>]*>.*?</\1>", re.IGNORECASE | re.DOTALL)
_WS_RE = re.compile(r"[\s\u00a0\u200b]+")
_TRACKING_PARAMS = {
    "utm_source", "utm_medium", "utm_campaign", "utm_term", "utm_content",
    "fbclid", "gclid", "ref_src",
}

WORD_NUMBERS = {
    "zero": 0, "nol": 0,
    "one": 1, "satu": 1,
    "two": 2, "dua": 2,
    "three": 3, "tiga": 3,
    "four": 4, "empat": 4,
    "five": 5, "lima": 5,
}


def strip_html_tags(value: str) -> str:
    if not value:
        return ""
    cleaned = _SCRIPT_STYLE_RE.sub(" ", value)
    cleaned = re.sub(r"<br\s*/?>", " ", cleaned, flags=re.IGNORECASE)
    cleaned = _TAG_RE.sub(" ", cleaned)
    cleaned = html.unescape(cleaned)
    # Fix common UTF-8/Latin-1 mojibake like Â£ -> £
    cleaned = cleaned.replace("Â£", "£").replace("Â", " ")
    return cleaned


def normalize_whitespace(value: str) -> str:
    if not value:
        return ""
    return _WS_RE.sub(" ", value).strip()


def clean_url(url_val: str, base_url: str = "") -> str:
    if not url_val:
        return ""
    u = url_val.strip()
    if base_url:
        u = urllib.parse.urljoin(base_url, u)
    parsed = urllib.parse.urlparse(u)
    if parsed.scheme not in ("http", "https"):
        return u
    if parsed.query:
        q = [
            (k, v)
            for k, v in urllib.parse.parse_qsl(parsed.query, keep_blank_values=True)
            if k.lower() not in _TRACKING_PARAMS
        ]
        new_query = urllib.parse.urlencode(q)
    else:
        new_query = ""
    return urllib.parse.urlunparse(
        (parsed.scheme, parsed.netloc, parsed.path, parsed.params, new_query, "")
    )


def parse_numeric(value: str, as_int: bool = False) -> Any:
    if value is None:
        return None
    s = str(value).strip()
    if not s:
        return None

    # Indonesian currency pattern e.g. Rp 1.250.000,- or 1.250.000,50
    id_match = re.search(r"-?\d{1,3}(?:\.\d{3})+(?:,\d+)?", s)
    if id_match and ("rp" in s.lower() or id_match.group(0).count(".") >= 1):
        token = id_match.group(0)
        # Distinguish 51.77 (decimal) from 185.000 (thousands)
        parts = token.split(",")[0].split(".")
        if len(parts) > 1 and all(len(p) == 3 for p in parts[1:]):
            num_str = token.replace(".", "").replace(",", ".")
            num = float(num_str)
            return int(round(num)) if as_int or num.is_integer() else round(num, 2)

    # Standard float/currency e.g. £51.77 or $1,240.50
    en_match = re.search(r"-?\d[\d,]*(?:\.\d+)?", s)
    if en_match:
        token = en_match.group(0).replace(",", "")
        try:
            num = float(token)
            if as_int:
                return int(round(num))
            return int(num) if num.is_integer() else round(num, 2)
        except ValueError:
            pass
    return None


def parse_rating(value: str) -> Optional[float]:
    if not value:
        return None
    low = value.lower()
    for word, rating_val in WORD_NUMBERS.items():
        if re.search(rf"\b{word}\b", low):
            return rating_val
    num = parse_numeric(value, as_int=False)
    return float(num) if num is not None else None


def normalize_date_iso(value: str) -> str:
    if not value:
        return ""
    s = normalize_whitespace(value)
    try:
        dt = parsedate_to_datetime(s)
        return dt.isoformat(timespec="seconds")
    except Exception:
        pass
    m = re.search(r"(\d{4})[-/](\d{1,2})[-/](\d{1,2})", s)
    if m:
        return f"{int(m.group(1)):04d}-{int(m.group(2)):02d}-{int(m.group(3)):02d}"
    return s


def apply_field_transforms(
    val: Any,
    transforms: List[str],
    base_url: str = "",
    global_cfg: Optional[Dict[str, Any]] = None,
) -> Any:
    cfg = global_cfg or {}
    if isinstance(val, list):
        cleaned_list = []
        seen = set()
        for item in val:
            c = apply_field_transforms(item, transforms, base_url=base_url, global_cfg=cfg)
            if c is not None and c != "":
                key = str(c).lower()
                if key not in seen:
                    seen.add(key)
                    cleaned_list.append(c)
        return cleaned_list

    s = "" if val is None else str(val)
    if cfg.get("strip_html", True):
        s = strip_html_tags(s)
    if cfg.get("normalize_whitespace", True):
        s = normalize_whitespace(s)

    result: Any = s
    for t in transforms:
        op = (t or "").strip().lower()
        if not op or op == "none":
            continue
        if op == "trim":
            result = normalize_whitespace(str(result))
        elif op in ("url", "resolve_url"):
            result = clean_url(str(result), base_url=base_url)
        elif op in ("number", "currency", "float"):
            parsed = parse_numeric(str(result), as_int=False)
            result = parsed if parsed is not None else result
        elif op in ("integer", "int"):
            parsed = parse_numeric(str(result), as_int=True)
            result = parsed if parsed is not None else result
        elif op == "rating":
            parsed = parse_rating(str(result))
            result = parsed if parsed is not None else result
        elif op == "lowercase":
            result = str(result).lower()
        elif op == "uppercase":
            result = str(result).upper()
        elif op == "titlecase":
            result = str(result).title()
        elif op == "stock_status":
            txt = normalize_whitespace(str(result))
            low = txt.lower()
            if "in stock" in low or "tersedia" in low:
                qty = parse_numeric(txt, as_int=True)
                result = f"Tersedia ({qty})" if qty is not None else "Tersedia"
            elif "out of stock" in low or "habis" in low:
                result = "Habis"
            else:
                result = txt
        elif op == "date_iso":
            result = normalize_date_iso(str(result))
        elif op == "split_comma":
            parts = [normalize_whitespace(p) for p in str(result).split(",")]
            result = [p for p in parts if p]

    if isinstance(result, str) and cfg.get("resolve_urls", True):
        if result.startswith(("http://", "https://")):
            result = clean_url(result, base_url=base_url)

    return result


def compute_record_hash(cleaned_data: Dict[str, Any], dedupe_key: str = "") -> str:
    if dedupe_key and dedupe_key in cleaned_data and cleaned_data[dedupe_key] not in ("", None, []):
        basis = f"{dedupe_key}:{cleaned_data[dedupe_key]}"
    else:
        basis = json.dumps(cleaned_data, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(basis.encode("utf-8")).hexdigest()[:24]


def run_cleaning_pipeline(
    raw_records: List[Dict[str, Any]],
    fields_schema: List[Dict[str, Any]],
    cleaning_config: Dict[str, Any],
    base_url: str = "",
) -> Tuple[List[Dict[str, Any]], Dict[str, int]]:
    """
    Clean raw extracted records according to field schemas and global cleaning settings.
    Returns (cleaned_items_payload, stats_dict).
    """
    field_map = {f["name"]: f for f in fields_schema if f.get("name")}
    drop_empty_req = bool(cleaning_config.get("drop_empty_required", True))
    deduplicate = bool(cleaning_config.get("deduplicate", True))
    dedupe_key = (cleaning_config.get("dedupe_key") or "").strip()

    cleaned_items: List[Dict[str, Any]] = []
    seen_hashes = set()

    dropped_count = 0
    batch_duplicates = 0
    transformed_fields_count = 0

    for raw in raw_records:
        cleaned: Dict[str, Any] = {}
        changes: List[Dict[str, Any]] = []
        missing_required = False

        for k, raw_val in raw.items():
            f_spec = field_map.get(k, {})
            transforms = f_spec.get("transforms") or []
            if isinstance(transforms, str):
                transforms = [t.strip() for t in transforms.split(",") if t.strip()]
            if f_spec.get("attr") in ("href", "src") and "url" not in transforms:
                transforms = ["url", *transforms]

            clean_val = apply_field_transforms(
                raw_val,
                transforms=transforms,
                base_url=base_url,
                global_cfg=cleaning_config,
            )
            cleaned[k] = clean_val

            if raw_val != clean_val:
                transformed_fields_count += 1
                changes.append(
                    {
                        "field": k,
                        "before": raw_val,
                        "after": clean_val,
                    }
                )

            if drop_empty_req and f_spec.get("required", False):
                if clean_val is None or clean_val == "" or clean_val == []:
                    missing_required = True

        # Drop completely empty records automatically
        non_empty_values = [v for v in cleaned.values() if v not in (None, "", [])]
        if not non_empty_values or missing_required:
            dropped_count += 1
            continue

        rec_hash = compute_record_hash(cleaned, dedupe_key=dedupe_key)
        if deduplicate and rec_hash in seen_hashes:
            batch_duplicates += 1
            continue
        seen_hashes.add(rec_hash)

        item_url = ""
        for candidate_key in ("url", "link", "item_url", "href"):
            val = cleaned.get(candidate_key)
            if isinstance(val, str) and val.startswith(("http://", "https://")):
                item_url = val
                break

        cleaned_items.append(
            {
                "record_hash": rec_hash,
                "item_url": item_url,
                "raw_data": raw,
                "cleaned_data": cleaned,
                "changes": changes,
            }
        )

    stats = {
        "raw_count": len(raw_records),
        "cleaned_count": len(cleaned_items),
        "dropped_count": dropped_count,
        "batch_duplicate_count": batch_duplicates,
        "transformed_fields_count": transformed_fields_count,
    }
    return cleaned_items, stats

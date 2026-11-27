"""Client and parser for the AIFC / AFSA public register (publicreg.myafsa.com).

Private Companies (ЧК) and other AIFC participants are registered via AFSA
rather than eGov. In gbd_ul they appear with BIN digits 5..7 == "409" and
almost never have phone numbers, while publicreg.myafsa.com publishes their
registered email address on /details/<BIN>/.
"""
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date, datetime, timedelta
import html
import json
import re
import threading
from typing import Dict, List, Optional, Tuple

import requests

from . import config, schema

AFSA_BASE = "https://publicreg.myafsa.com"
USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0 Safari/537.36"
)

_THREAD_LOCAL = threading.local()

_TAG_RE = re.compile(r"<[^>]+>")
_SPACE_RE = re.compile(r"\s+")
_TABLE_RE = re.compile(r'<table[^>]*class="[^"]*table-boarded[^"]*"[^>]*>(.*?)</table>', re.S | re.I)
_ROW_RE = re.compile(r"<tr[^>]*>(.*?)</tr>", re.S | re.I)
_CELL_RE = re.compile(r"<td[^>]*>(.*?)</td>", re.S | re.I)
_ROC_ROW_RE = re.compile(r'<tr\s+class="(?:even|odd)"[^>]*>(.*?)</tr>', re.S | re.I)

STATIC_MAPPING = {
    "bin": "bin",
    "name": "nameru",
    "reg_date": "datereg",
    "address": "addressru",
    "oked": "okedru",
    "director": "director",
    "status": "statusru",
    "name_kz": None,
    "record_id": None,
}


def _clean_html(raw):
    # type: (str) -> str
    text = _TAG_RE.sub(" ", raw or "")
    text = html.unescape(text)
    return _SPACE_RE.sub(" ", text).strip()


def _get_session():
    # type: () -> requests.Session
    session = getattr(_THREAD_LOCAL, "session", None)
    if session is None:
        session = requests.Session()
        session.headers["User-Agent"] = USER_AGENT
        _THREAD_LOCAL.session = session
    return session


def is_aifc(record, mapping):
    # type: (Dict, Dict) -> bool
    """Return True if the record is an AIFC / Private Company (ЧК) entity."""
    bin_num = schema.get(record, mapping, "bin")
    if len(bin_num) == 12 and bin_num.isdigit() and bin_num[4:7] == "409":
        return True
    name = schema.get(record, mapping, "name").lower()
    return "частная компания" in name or "private company" in name


def _load_cache():
    # type: () -> Dict[str, str]
    path = config.AFSA_CACHE_PATH
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            return {str(k): str(v) for k, v in data.items() if v}
    except (OSError, ValueError):
        pass
    return {}


def _save_cache(cache):
    # type: (Dict[str, str]) -> None
    config.ensure_dirs()
    path = config.AFSA_CACHE_PATH
    tmp = path.with_suffix(".tmp")
    try:
        tmp.write_text(json.dumps(cache, ensure_ascii=False, indent=2, sort_keys=True), encoding="utf-8")
        tmp.replace(path)
    finally:
        if tmp.exists():
            tmp.unlink()


def _parse_detail_html(html_text):
    # type: (str) -> Dict[str, str]
    """Extract general attributes (including registered email) from a /details/<BIN>/ page."""
    match = _TABLE_RE.search(html_text or "")
    if not match:
        return {}

    attrs = {}
    for row_html in _ROW_RE.findall(match.group(1)):
        cells = [_clean_html(c) for c in _CELL_RE.findall(row_html)]
        if len(cells) >= 2:
            key = cells[0].lower()
            val = cells[1]
            attrs[key] = val

    def _clean_val(val):
        if not val or val in ("—", "-", "None", "N/A"):
            return ""
        return val

    email = _clean_val(attrs.get("registered email address", ""))
    if "@" not in email:
        email = ""

    return {
        "bin": _clean_val(attrs.get("bin", "")),
        "name": _clean_val(attrs.get("company name", "")),
        "address": _clean_val(attrs.get("registered address", "")),
        "email": email,
        "form": _clean_val(attrs.get("organisational-legal form", "")),
        "status": _clean_val(attrs.get("registration status", "")),
        "reg_date": _clean_val(attrs.get("registration date", "")),
        "business_nature": _clean_val(attrs.get("business nature", "")),
    }


def fetch_details(bin_number, session=None, timeout=15):
    # type: (str, Optional[requests.Session], int) -> Dict[str, str]
    """Fetch company details from publicreg.myafsa.com/details/<BIN>/."""
    if not bin_number:
        return {}
    sess = session or _get_session()
    url = "%s/details/%s/" % (AFSA_BASE, bin_number)
    try:
        resp = sess.get(url, headers={"User-Agent": USER_AGENT}, timeout=timeout)
        if resp.status_code != 200:
            return {}
        return _parse_detail_html(resp.text)
    except requests.RequestException:
        return {}


def fetch_email(bin_number, session=None, timeout=15):
    # type: (str, Optional[requests.Session], int) -> str
    """Return the registered email for `bin_number`, or empty string."""
    return fetch_details(bin_number, session=session, timeout=timeout).get("email", "")


def enrich_emails(records, mapping, log=None, max_workers=6, use_cache=True):
    # type: (List[Dict], Dict, Optional[callable], int, bool) -> Dict[str, str]
    """Look up AFSA emails for all AIFC / ЧК records in `records`."""
    aifc_bins = []
    seen_bins = set()
    for record in records:
        if not is_aifc(record, mapping):
            continue
        bin_num = schema.get(record, mapping, "bin")
        if bin_num and bin_num not in seen_bins:
            seen_bins.add(bin_num)
            aifc_bins.append(bin_num)

    if not aifc_bins:
        return {}

    cache = _load_cache() if use_cache else {}
    result = {}
    to_fetch = []
    for bin_num in aifc_bins:
        cached_email = cache.get(bin_num, "")
        if cached_email:
            result[bin_num] = cached_email
        else:
            to_fetch.append(bin_num)

    if to_fetch:
        updated_cache = False
        workers = min(max_workers, len(to_fetch))
        with ThreadPoolExecutor(max_workers=workers) as pool:
            futures = {pool.submit(fetch_email, b): b for b in to_fetch}
            for future in as_completed(futures):
                bin_num = futures[future]
                try:
                    email = future.result()
                except Exception:
                    email = ""
                if email:
                    result[bin_num] = email
                    if use_cache:
                        cache[bin_num] = email
                        updated_cache = True
        if use_cache and updated_cache:
            _save_cache(cache)

    if log:
        log("МФЦА/ЧК: найдено email для %d из %d компаний." % (len(result), len(aifc_bins)))
    return result


def _parse_roc_date(text):
    # type: (str) -> Optional[date]
    if not text or text in ("—", "-"):
        return None
    for fmt in ("%d-%m-%Y", "%Y-%m-%d", "%d.%m.%Y"):
        try:
            return datetime.strptime(text.strip(), fmt).date()
        except ValueError:
            continue
    return None


def fetch_recent(days_back=7, target_day=None, only_private=True, log=None, max_pages=15, max_workers=6):
    # type: (int, Optional[date], bool, Optional[callable], int, int) -> Tuple[List[Dict], Dict[str, str]]
    """Fetch recent AIFC registrations from /roc/ and enrich them with details/emails.

    Returns (records, emails) where `records` follow the gbd_ul field names so
    `export.write(..., mapping=STATIC_MAPPING, emails=emails)` works directly.
    """
    sess = requests.Session()
    sess.headers["User-Agent"] = USER_AGENT

    cutoff = target_day if target_day is not None else (date.today() - timedelta(days=days_back))
    entries_by_bin = {}
    ordered_bins = []

    for page in range(1, max_pages + 1):
        params = {"page": page}
        if only_private:
            params["form"] = "Private\xa0Company"
        if log:
            log("Загружаю страницу %d реестра МФЦА (publicreg.myafsa.com)..." % page)
        resp = sess.get("%s/roc/" % AFSA_BASE, params=params, timeout=20)
        resp.raise_for_status()

        rows = _ROC_ROW_RE.findall(resp.text)
        if not rows:
            break

        page_dates = []
        for row_html in rows:
            cells = [_clean_html(c) for c in _CELL_RE.findall(row_html)]
            if len(cells) < 6:
                continue
            form, name, bin_num, address, reg_date_str, status = cells[:6]
            row_date = _parse_roc_date(reg_date_str)
            if row_date is None:
                continue
            page_dates.append(row_date)

            if target_day is not None:
                if row_date != target_day:
                    continue
            elif row_date < cutoff:
                continue

            if not bin_num or bin_num in entries_by_bin:
                continue
            entries_by_bin[bin_num] = {
                "bin": bin_num,
                "nameru": name,
                "datereg": row_date.isoformat(),
                "addressru": "" if address in ("—", "-") else address,
                "okedru": form,
                "director": "",
                "statusru": "" if status in ("—", "-") else status,
            }
            ordered_bins.append(bin_num)

        if not page_dates or min(page_dates) < cutoff:
            break

    if not ordered_bins:
        return [], {}

    if log:
        log("Найдено компаний в МФЦА: %d. Загружаю email и детали..." % len(ordered_bins))

    cache = _load_cache()
    updated_cache = False
    emails = {}

    workers = min(max_workers, len(ordered_bins))
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = {pool.submit(fetch_details, b): b for b in ordered_bins}
        for future in as_completed(futures):
            bin_num = futures[future]
            try:
                details = future.result()
            except Exception:
                details = {}
            if not details:
                continue
            record = entries_by_bin[bin_num]
            if details.get("business_nature"):
                record["okedru"] = details["business_nature"]
            if details.get("address") and not record["addressru"]:
                record["addressru"] = details["address"]
            if details.get("email"):
                emails[bin_num] = details["email"]
                if cache.get(bin_num) != details["email"]:
                    cache[bin_num] = details["email"]
                    updated_cache = True

    if updated_cache:
        _save_cache(cache)

    records = [entries_by_bin[b] for b in ordered_bins]
    records.sort(key=lambda r: (r["datereg"], r["nameru"]), reverse=True)
    return records, emails

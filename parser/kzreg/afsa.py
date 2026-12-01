"""Client and parser for the AIFC / AFSA public register (publicreg.myafsa.com).

Private Companies (ЧК) and other AIFC participants are registered via AFSA
rather than eGov. In gbd_ul they appear with BIN digits 5..7 == "409" and
almost never have phone numbers, while publicreg.myafsa.com publishes their
registered email address on /details/<BIN>/.
"""
from datetime import date, datetime, timedelta
import html
import json
import re
import time
from typing import Dict, List, Optional, Tuple

import requests

from . import config, schema

AFSA_BASE = "https://publicreg.myafsa.com"
USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0 Safari/537.36"
)

_RETRYABLE_STATUSES = (429, 500, 502, 503, 504)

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


def _make_session():
    # type: () -> requests.Session
    session = requests.Session()
    session.headers["User-Agent"] = USER_AGENT
    session.headers["Accept-Language"] = "en-US,en;q=0.9"
    return session


def is_aifc(record, mapping):
    # type: (Dict, Dict) -> bool
    """Return True if the record is an AIFC / Private Company (ЧК) entity."""
    bin_num = schema.get(record, mapping, "bin")
    if len(bin_num) == 12 and bin_num.isdigit() and bin_num[4:7] == "409":
        return True
    name = schema.get(record, mapping, "name").lower()
    return "частная компания" in name or "private company" in name


def load_cache():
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


_load_cache = load_cache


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
        for k, v in attrs.items():
            if any(token in k for token in ("email", "e-mail", "почт")):
                candidate = _clean_val(v)
                if "@" in candidate:
                    email = candidate
                    break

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


def _fetch_details_with_error(bin_number, session=None, timeout=20, retries=3, pause=0.6):
    # type: (str, Optional[requests.Session], int, int, float) -> Tuple[Dict[str, str], Optional[str]]
    """Fetch company details from /details/<BIN>/ with retries, returning (details, error)."""
    if not bin_number:
        return {}, None
    sess = session or _make_session()
    url = "%s/details/%s/" % (AFSA_BASE, bin_number)
    last_err = None

    for attempt in range(retries):
        try:
            resp = sess.get(url, timeout=timeout)
            if resp.status_code == 200:
                parsed = _parse_detail_html(resp.text)
                if parsed:
                    return parsed, None
                last_err = "unexpected HTML (table-boarded not found)"
                if attempt < 1:
                    time.sleep(pause)
                    continue
                return {}, last_err
            if resp.status_code == 404:
                return {}, "HTTP 404"
            last_err = "HTTP %s" % resp.status_code
            if resp.status_code not in _RETRYABLE_STATUSES:
                return {}, last_err
        except requests.RequestException as exc:
            last_err = str(exc)

        if attempt + 1 < retries:
            time.sleep(pause * (2 ** attempt))

    return {}, last_err


def fetch_details(bin_number, session=None, timeout=20, retries=3, pause=0.6):
    # type: (str, Optional[requests.Session], int, int, float) -> Dict[str, str]
    """Fetch company details from publicreg.myafsa.com/details/<BIN>/."""
    details, _err = _fetch_details_with_error(
        bin_number, session=session, timeout=timeout, retries=retries, pause=pause
    )
    return details


def fetch_email(bin_number, session=None, timeout=20, retries=3, pause=0.6):
    # type: (str, Optional[requests.Session], int, int, float) -> str
    """Return the registered email for `bin_number`, or empty string."""
    return fetch_details(
        bin_number, session=session, timeout=timeout, retries=retries, pause=pause
    ).get("email", "")


def enrich_emails(records, mapping, log=None, use_cache=True, pause=0.2):
    # type: (List[Dict], Dict, Optional[callable], bool, float) -> Dict[str, str]
    """Look up AFSA emails sequentially over a keep-alive session for all AIFC / ЧК records."""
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

    cache = load_cache() if use_cache else {}
    result = {}
    to_fetch = []
    for bin_num in aifc_bins:
        cached_email = cache.get(bin_num, "")
        if cached_email:
            result[bin_num] = cached_email
        else:
            to_fetch.append(bin_num)

    errors = []
    if to_fetch:
        updated_cache = False
        sess = _make_session()
        for idx, bin_num in enumerate(to_fetch):
            details, err = _fetch_details_with_error(bin_num, session=sess)
            email = details.get("email", "")
            if email:
                result[bin_num] = email
                if use_cache:
                    cache[bin_num] = email
                    updated_cache = True
            elif err and err != "HTTP 404":
                errors.append((bin_num, err))
            if pause > 0 and idx + 1 < len(to_fetch):
                time.sleep(pause)
        if use_cache and updated_cache:
            _save_cache(cache)

    if log:
        if errors:
            sample_bin, sample_err = errors[0]
            log("МФЦА/ЧК: ошибки при запросе к publicreg.myafsa.com (%d шт.), пример (%s): %s"
                % (len(errors), sample_bin, sample_err))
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


def fetch_recent(days_back=7, target_day=None, only_private=True, log=None, max_pages=15, pause=0.2):
    # type: (int, Optional[date], bool, Optional[callable], int, float) -> Tuple[List[Dict], Dict[str, str]]
    """Fetch recent AIFC registrations from /roc/ and enrich them with details/emails.

    Returns (records, emails) where `records` follow the gbd_ul field names so
    `export.write(..., mapping=STATIC_MAPPING, emails=emails)` works directly.
    """
    sess = _make_session()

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

    cache = load_cache()
    updated_cache = False
    emails = {}
    errors = []

    for idx, bin_num in enumerate(ordered_bins):
        details, err = _fetch_details_with_error(bin_num, session=sess)
        if not details:
            if err and err != "HTTP 404":
                errors.append((bin_num, err))
        else:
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
        if pause > 0 and idx + 1 < len(ordered_bins):
            time.sleep(pause)

    if updated_cache:
        _save_cache(cache)

    if log and errors:
        sample_bin, sample_err = errors[0]
        log("МФЦА/ЧК: ошибки при запросе к publicreg.myafsa.com (%d шт.), пример (%s): %s"
            % (len(errors), sample_bin, sample_err))

    records = [entries_by_bin[b] for b in ordered_bins]
    records.sort(key=lambda r: (r["datereg"], r["nameru"]), reverse=True)
    return records, emails

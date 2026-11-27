"""Client for the data.egov.kz v4 open-data API (dataset gbd_ul).

Verified behaviour of the endpoint (probed 2026-08-17):
  * `source.size` is capped at 100 - anything larger returns HTTP 400.
  * `source.from` works, including deep offsets (tested to 900 000).
  * Elasticsearch-style `query` is honoured. `match_phrase` gives exact matches;
    plain `match` tokenises the date and returns false positives; `range` returns
    nothing because `datereg` is indexed as text, not as a date.
"""
import json
import time
from typing import Dict, Iterator, List, Optional

import requests

from . import config

MAX_PAGE_SIZE = 100

# Weekends are not empty - they carry one or two stray records (a registration
# backdated by the registrar). Treating "at least one record" as "this day has
# data" made the tool stop on a Sunday and produce an empty report, so a day
# only counts as a working day once it clears this bar. Real weekdays hold
# 150-200 records nationwide, so the gap is wide and unambiguous.
MIN_WORKING_DAY = 10


class EgovError(RuntimeError):
    pass


def _unwrap(payload):
    if isinstance(payload, list):
        return payload
    if isinstance(payload, dict):
        if "error" in payload:
            raise EgovError("%s (status %s)" % (payload.get("error"), payload.get("status")))
        for key in ("elements", "data", "items", "content", "rows"):
            if isinstance(payload.get(key), list):
                return payload[key]
    raise EgovError("Unrecognised response shape: %s" % str(payload)[:300])


class EgovClient:
    def __init__(self, key=None, timeout=120, retries=4, pause=0.4):
        self.key = key or config.api_key()
        self.timeout = timeout
        self.retries = retries
        self.pause = pause
        self.session = requests.Session()
        # A default requests User-Agent gets a bare nginx 403 from the portal.
        self.session.headers["User-Agent"] = "kzreg/1.0 (+open-data client)"

    @property
    def url(self):
        return "%s/%s/%s" % (config.API_BASE, config.DATASET, config.DATASET_VERSION)

    def query(self, source):
        # type: (Dict) -> List[Dict]
        if source.get("size", 0) > MAX_PAGE_SIZE:
            raise EgovError("size must be <= %d" % MAX_PAGE_SIZE)
        params = {"apiKey": self.key,
                  "source": json.dumps(source, separators=(",", ":"), ensure_ascii=False)}
        last = None
        for attempt in range(self.retries):
            try:
                response = self.session.get(self.url, params=params, timeout=self.timeout)
                if response.status_code == 200:
                    return _unwrap(response.json())
                if response.status_code in (401, 403):
                    raise EgovError("HTTP %s - check DATA_EGOV_API_KEY (%s)"
                                    % (response.status_code, response.text[:150]))
                if response.status_code == 400:
                    raise EgovError("HTTP 400: %s" % response.text[:200])
                last = "HTTP %s: %s" % (response.status_code, response.text[:150])
            except (requests.RequestException, ValueError) as exc:
                last = str(exc)
            time.sleep(self.pause * (2 ** attempt))
        raise EgovError("Request failed after %d attempts: %s" % (self.retries, last))

    def iter_day(self, day, date_field="datereg", log=None, max_pages=200):
        # type: (str, str, callable, int) -> Iterator[Dict]
        """All records whose registration date is exactly `day` (YYYY-MM-DD)."""
        offset = 0
        seen = set()
        for page in range(max_pages):
            batch = self.query({"size": MAX_PAGE_SIZE, "from": offset,
                                "query": {"match_phrase": {date_field: day}}})
            if not batch:
                return
            exact = 0
            for record in batch:
                # match_phrase is exact in practice; re-check so a scoring change
                # upstream cannot silently poison the output.
                if not str(record.get(date_field, "")).startswith(day):
                    continue
                exact += 1
                key = record.get("id") or record.get("bin")
                if key in seen:
                    continue
                seen.add(key)
                yield record
            if log:
                log(len(seen))
            if exact < len(batch) or len(batch) < MAX_PAGE_SIZE:
                return
            offset += MAX_PAGE_SIZE
            time.sleep(self.pause)

    def count_day(self, day, date_field="datereg"):
        # type: (str, str) -> int
        batch = self.query({"size": MAX_PAGE_SIZE,
                            "query": {"match_phrase": {date_field: day}}})
        return len([r for r in batch if str(r.get(date_field, "")).startswith(day)])

    def is_working_day(self, day, date_field="datereg"):
        # type: (object, str) -> int
        """Records registered on `day`, or 0 if it is not a real working day."""
        found = self.count_day(day.isoformat(), date_field)
        return found if found >= MIN_WORKING_DAY else 0

    def latest_day(self, start, back=21, date_field="datereg", log=None):
        # type: (object, int, str, callable) -> Optional[object]
        """Walk back from `start` to the most recent real working day.

        Registration offices are closed at weekends and the register lags a few
        days, so 'yesterday' is frequently empty - or worse, holds a single
        backdated record that must not be mistaken for a working day.
        """
        from datetime import timedelta
        day = start
        for _ in range(back):
            found = self.count_day(day.isoformat(), date_field)
            if log:
                log(day, found)
            if found >= MIN_WORKING_DAY:
                return day
            day -= timedelta(days=1)
            time.sleep(self.pause)
        return None

    def working_days(self, start, back, date_field="datereg", log=None):
        # type: (object, int, str, callable) -> list
        """Every real working day in the window [start - back + 1 .. start]."""
        from datetime import timedelta
        days = []
        for offset in range(back):
            day = start - timedelta(days=offset)
            found = self.count_day(day.isoformat(), date_field)
            if log:
                log(day, found)
            if found >= MIN_WORKING_DAY:
                days.append(day)
            time.sleep(self.pause)
        return sorted(days)

    def fetch_day(self, day, date_field="datereg"):
        # type: (str, str) -> dict
        """All records for `day`, keyed by BIN."""
        return {r["bin"]: r for r in self.iter_day(day, date_field=date_field)}

"""Gzipped JSONL cache, one file per registration date."""
import gzip
import json
import re
from datetime import date
from typing import Dict, Iterator, List, Optional

from . import config

DAY_RE = re.compile(r"^day-(\d{4}-\d{2}-\d{2})\.jsonl\.gz$")


def path_for(day):
    # type: (date) -> object
    return config.RAW_DIR / ("day-%s.jsonl.gz" % day.isoformat())


def write(day, records):
    # type: (date, Iterator[Dict]) -> int
    config.ensure_dirs()
    target = path_for(day)
    tmp = target.with_suffix(".tmp")
    count = 0
    try:
        with gzip.open(tmp, "wt", encoding="utf-8") as handle:
            for record in records:
                handle.write(json.dumps(record, ensure_ascii=False) + "\n")
                count += 1
        tmp.replace(target)
    finally:
        if tmp.exists():
            tmp.unlink()
    return count


def read(day):
    # type: (date) -> Iterator[Dict]
    target = path_for(day)
    if not target.exists():
        return
    with gzip.open(target, "rt", encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if line:
                yield json.loads(line)


def available():
    # type: () -> List[date]
    if not config.RAW_DIR.exists():
        return []
    days = []
    for item in config.RAW_DIR.iterdir():
        match = DAY_RE.match(item.name)
        if match:
            days.append(date.fromisoformat(match.group(1)))
    return sorted(days)


# --------------------------------------------------------------------------- additions

ADDITIONS_PATH = config.DATA_DIR / "additions.jsonl"


def append_additions(entries):
    # type: (List[Dict]) -> None
    """Persist late-arriving companies as an append-only log.

    The daily xlsx is named by date, so two runs on the same day used to
    overwrite each other and lose the earlier findings - and because recheck
    merges its results into the cache, those findings never come back.
    """
    if not entries:
        return
    config.ensure_dirs()
    with ADDITIONS_PATH.open("a", encoding="utf-8") as handle:
        for entry in entries:
            handle.write(json.dumps(entry, ensure_ascii=False) + "\n")


def read_additions(found_on=None):
    # type: (Optional[str]) -> List[Dict]
    if not ADDITIONS_PATH.exists():
        return []
    out = []
    with ADDITIONS_PATH.open(encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if not line:
                continue
            entry = json.loads(line)
            if found_on is None or entry.get("found_on") == found_on:
                out.append(entry)
    return out


# --------------------------------------------------------------------- audit log

PHONE_LOG_PATH = config.DATA_DIR / "phone_checks.csv"
PHONE_LOG_HEADER = ("дата_проверки,окно_дней,дней_проверено,"
                    "компаний_без_телефона,найдено_телефонов\n")


def append_phone_check(window, days_checked, without_phone, found):
    # type: (int, int, int, int) -> None
    """Audit trail for the daily contact re-check.

    The check almost always finds nothing, so without a log there is no visible
    evidence it ran at all - which is the whole point of keeping it.
    """
    config.ensure_dirs()
    new = not PHONE_LOG_PATH.exists()
    with PHONE_LOG_PATH.open("a", encoding="utf-8-sig") as handle:
        if new:
            handle.write(PHONE_LOG_HEADER)
        handle.write("%s,%d,%d,%d,%d\n" % (
            date.today().isoformat(), window, days_checked, without_phone, found))

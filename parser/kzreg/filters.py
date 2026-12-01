"""City matching."""
import re
from typing import Dict

from . import parse, schema

# The city has been renamed twice; records carry all spellings.
ASTANA = re.compile(
    r"астана|астаны|нур[\s\-]?султан|нұр[\s\-]?сұлтан|astana|nur[\s\-]?sultan",
    re.IGNORECASE)

CITIES = {
    "astana": ASTANA,
    "almaty": re.compile(r"алмат|almaty", re.IGNORECASE),
    "karaganda": re.compile(
        r"(?:город|г\.?)\s*караганд|қарағанды\s*қаласы|\bкараганда\b|\bkaraganda\b",
        re.IGNORECASE),
    "shymkent": re.compile(r"шымкент|shymkent", re.IGNORECASE),
}


def in_city(record, mapping, city):
    # type: (Dict, Dict, str) -> bool
    pattern = CITIES.get(city)
    if pattern is None:
        raise SystemExit("Unknown city %r. Known: %s" % (city, ", ".join(sorted(CITIES))))
    address = schema.get(record, mapping, "address")
    # Remove leading postal code and examine top-level region/city components
    # so we don't match streets like "ул. Астана" or "ул. Карагандинская".
    parts = [p.strip() for p in (address or "").split(",")]
    parts = [p for p in parts if p and not parse.POSTAL.match(p + ",")]
    if city == "karaganda":
        # Regional cities appear as the 2nd component:
        # "100026, Карагандинская область, город Караганда, ..."
        head = parts[:2]
        if head:
            return any(bool(pattern.search(part)) for part in head)
        return bool(pattern.search(address))
    if parts:
        return bool(pattern.search(parts[0]))
    return bool(pattern.search(address))

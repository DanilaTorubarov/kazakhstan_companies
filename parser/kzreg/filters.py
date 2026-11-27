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
    "shymkent": re.compile(r"шымкент|shymkent", re.IGNORECASE),
}


def in_city(record, mapping, city):
    # type: (Dict, Dict, str) -> bool
    pattern = CITIES.get(city)
    if pattern is None:
        raise SystemExit("Unknown city %r. Known: %s" % (city, ", ".join(sorted(CITIES))))
    address = schema.get(record, mapping, "address")
    # The region is the component right after the postal code, e.g.
    # "010017, город Астана, район Есиль, ...". Matching it avoids picking up
    # companies merely mentioning the city elsewhere in the string.
    region = parse.region(address)
    if region:
        return bool(pattern.search(region))
    return bool(pattern.search(address))

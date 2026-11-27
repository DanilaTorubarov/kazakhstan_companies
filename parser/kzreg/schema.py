"""Field auto-detection.

gbd_ul column names are not documented and have changed over time, so we guess
them from a sample record and cache the result in data/field_map.json. Edit that
file by hand if a guess is wrong.

As of 2026-08-17 the live record looks like:
    bin, nameru, namekz, datereg, addressru, addresskz,
    okedru, okedkz, director, statusru, statuskz, id
"""
import json
import re
from typing import Dict, List, Optional

from . import config

# Ordered by preference; the first pattern that matches a key wins.
# Russian-language variants are preferred over the Kazakh ones.
PATTERNS = {
    "bin": [r"^bin$", r"^bin_?iin$", r"\bbin\b", r"бин"],
    "name": [r"^nameru$", r"^name_?ru$", r"^fullname_?ru$", r"^name$", r"name", r"наимен"],
    "reg_date": [r"^datereg$", r"^date_?reg\w*$", r"regist(er|ration)_?date", r"date", r"дата"],
    "address": [r"^addressru$", r"^address_?ru$", r"^full_?address_?ru$",
                r"address", r"adres", r"адрес"],
    "oked": [r"^okedru$", r"^oked_?ru$", r"oked", r"activity", r"okved", r"вид_?деят"],
    "director": [r"^director$", r"director", r"head", r"^ruk", r"chief", r"руковод"],
    "status": [r"^statusru$", r"^status_?ru$", r"status", r"статус"],
    "name_kz": [r"^namekz$", r"^name_?kz$"],
    "record_id": [r"^id$", r"_id$"],
}

REQUIRED = ("bin", "name", "reg_date", "address")
OPTIONAL = ("oked", "director", "status", "name_kz", "record_id")


def detect(sample):
    # type: (Dict) -> Dict[str, Optional[str]]
    keys = list(sample.keys())
    mapping = {}
    used = set()
    for field, patterns in PATTERNS.items():
        chosen = None
        for pattern in patterns:
            for key in keys:
                if key not in used and re.search(pattern, key, re.IGNORECASE):
                    chosen = key
                    break
            if chosen:
                break
        if chosen:
            used.add(chosen)
        mapping[field] = chosen
    return mapping


def load_or_detect(sample=None, force=False):
    # type: (Optional[Dict], bool) -> Dict[str, Optional[str]]
    if config.FIELD_MAP_PATH.exists() and not force:
        return json.loads(config.FIELD_MAP_PATH.read_text(encoding="utf-8"))
    if sample is None:
        raise SystemExit("No field map yet - run `probe` first.")
    mapping = detect(sample)
    save(mapping)
    return mapping


def save(mapping):
    config.ensure_dirs()
    config.FIELD_MAP_PATH.write_text(
        json.dumps(mapping, ensure_ascii=False, indent=2), encoding="utf-8")


def check(mapping):
    # type: (Dict) -> List[str]
    return [f for f in REQUIRED if not mapping.get(f)]


def get(record, mapping, field):
    key = mapping.get(field)
    if not key:
        return ""
    value = record.get(key)
    return "" if value is None else str(value).strip()

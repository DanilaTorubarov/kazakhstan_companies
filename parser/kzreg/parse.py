"""Pull structured values out of the free-text address field.

gbd_ul stores everything in one string, e.g.

    010017, город Астана, район Есиль, пр. Мәңгілік Ел, д. 51/3, кв. 51, тел. +7(701)507-02-29

so the postal code, region, district and (in ~2/3 of records) the phone number all
have to be recovered from it.
"""
import re
from typing import Dict, List, Tuple

PHONE_TAIL = re.compile(r",?\s*тел\.?\s*[^,]*(?:,\s*\+?[\d(][\d\s\-()]{5,})*\s*$", re.IGNORECASE)
PHONE_BLOCK = re.compile(r"тел\.?\s*(.+)$", re.IGNORECASE)
PHONE_TOKEN = re.compile(r"\+?\d[\d\s\-()]{4,}\d")
POSTAL = re.compile(r"^\s*([A-Z0-9]{6,8}|\d{6})\s*,")
DISTRICT = re.compile(r"район\s+([^,]+)", re.IGNORECASE)


def normalize_phone(raw):
    # type: (str) -> str
    """Return a Kazakh number as +7 (XXX) XXX-XX-XX, or the digits as-is."""
    digits = re.sub(r"\D", "", raw)
    if len(digits) == 11 and digits[0] in "78":
        digits = digits[1:]
    if len(digits) == 10:
        return "+7 (%s) %s-%s-%s" % (digits[:3], digits[3:6], digits[6:8], digits[8:])
    if 5 <= len(digits) <= 12:
        return digits
    return ""


def phones(address):
    # type: (str) -> List[str]
    match = PHONE_BLOCK.search(address or "")
    if not match:
        return []
    found = []
    for token in PHONE_TOKEN.findall(match.group(1)):
        number = normalize_phone(token)
        if number and number not in found:
            found.append(number)
    return found


def clean_address(address):
    # type: (str) -> str
    text = PHONE_TAIL.sub("", address or "")
    if "тел" in text.lower():
        text = PHONE_BLOCK.sub("", text)
    return text.strip().rstrip(",").strip()


def region(address):
    # type: (str) -> str
    parts = [p.strip() for p in (address or "").split(",")]
    parts = [p for p in parts if p and not POSTAL.match(p + ",")]
    return parts[0] if parts else ""


def district(address):
    # type: (str) -> str
    match = DISTRICT.search(address or "")
    return match.group(1).strip() if match else ""


def postal(address):
    # type: (str) -> str
    match = POSTAL.match(address or "")
    return match.group(1) if match else ""


def enrich(address):
    # type: (str) -> Dict[str, str]
    found = phones(address)
    return {
        "address_clean": clean_address(address),
        "postal": postal(address),
        "region": region(address),
        "district": district(address),
        "phone": found[0] if found else "",
        "phone_extra": ", ".join(found[1:]),
    }

"""Defense-in-depth for anything that leaves the document-intake tools.

Primary protection is structural: intake output is assembled ONLY from fixed box labels and parsed
numbers; names, addresses and ID numbers are never parsed, stored, or placed in any result. This module is
the backstop: a scrubber that blocks identifier-shaped strings if one ever slips into a result or an error.
"""

from __future__ import annotations

import re
from typing import Any

SSN_RE = re.compile(r"(?<!\d)\d{3}[-\s.]?\d{2}[-\s.]?\d{4}(?!\d)")
EIN_RE = re.compile(r"(?<!\d)\d{2}[-\s]?\d{7}(?!\d)")
LONG_DIGITS_RE = re.compile(r"\d{8,}")
EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")
PHONE_RE = re.compile(r"(?<!\d)\(?\d{3}\)?[-.\s]\d{3}[-.\s]\d{4}(?!\d)")
ZIP_ADDR_RE = re.compile(r"\b[A-Z]{2}\s+\d{5}(?:-\d{4})?\b")
PATTERNS = (SSN_RE, EIN_RE, LONG_DIGITS_RE, EMAIL_RE, PHONE_RE, ZIP_ADDR_RE)

# Street-address shape: a leading house number, then up to four words (street name, directionals such as N/S/E/W,
# numbered streets), then a street suffix as a word. E.g. "12 Main St", "1200 W South Jordan Pkwy", "77 N 300 E Blvd".
STREET_SUFFIXES = ("st|street|ave|avenue|rd|road|blvd|boulevard|dr|drive|ln|lane|ct|court|way|pkwy|parkway|hwy|"
                   "highway|pl|place|ter|terrace|cir|circle|trl|trail")
STREET_RE = re.compile(rf"^\s*\d+[a-z]?(?:\s+\S+){{0,4}}?\s+(?:{STREET_SUFFIXES})\b\.?", re.IGNORECASE)

REDACTED = "[redacted]"
SAFE_ERROR = ("Something went wrong reading this document on your computer. Nothing was saved. "
              "Please type the values from your copy of the form and I will enter them.")


def looks_sensitive(s: str) -> bool:
    return any(p.search(s) for p in PATTERNS)


def label_problem(s: str) -> bool:
    """True when a label the user typed (nickname, payer, property) looks like an ID number, contact detail or address."""
    return looks_sensitive(s) or bool(STREET_RE.search(s))


def scrub_text(s: str) -> str:
    for p in PATTERNS:
        s = p.sub(REDACTED, s)
    return s


def deep_scrub(obj: Any) -> Any:
    """Return a copy of ``obj`` with every identifier-shaped substring in every string (and dict key) redacted.
    Numbers are untouched: amounts are exactly what Claude is meant to see."""
    if isinstance(obj, str):
        return scrub_text(obj)
    if isinstance(obj, dict):
        return {scrub_text(str(k)): deep_scrub(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [deep_scrub(v) for v in obj]
    return obj


def contains_sensitive(obj: Any) -> bool:
    if isinstance(obj, str):
        return looks_sensitive(obj)
    if isinstance(obj, dict):
        return any(contains_sensitive(k) or contains_sensitive(v) for k, v in obj.items())
    if isinstance(obj, (list, tuple)):
        return any(contains_sensitive(v) for v in obj)
    return False

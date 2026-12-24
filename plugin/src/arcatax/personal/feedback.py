"""Draft a feedback message for the user to send themselves. Nothing here sends, saves or uploads anything.

Only the words passed in go into the draft. Nothing from a return is added, and identifier-shaped text, amounts,
file paths and the labels saved on returns are removed from those words first.
"""

from __future__ import annotations

import platform
import re
from typing import Any, Iterable
from urllib.parse import quote

from .. import SUPPORTED_TAX_YEAR, __version__
from ..business.schema import list_entity_ids, load_entity
from ..core.privacy import REDACTED, scrub_text
from .schema import load_state

FEEDBACK_EMAIL = "arcatax@accuarion.com"
KINDS = {"problem": "Problem", "idea": "Idea", "question": "Question"}
MAX_SUMMARY, MAX_DETAILS = 100, 1500
MAILTO_LIMIT = 1800     # longer mailto links are cut off or refused by some mail programs

_PATH_RE = re.compile(r"(?:~|[A-Za-z]:\\|/(?:Users|home)/)[^\s,;]*")
# A number is kept only when it is a form name or a year; anything else could be an amount or an ID.
_NUMBER_RE = re.compile(r"\$\s?\d[\d,]*(?:\.\d+)?(?:\s?[kKmM]\b)?|(?<![\d.,])\d[\d,]*(?:\.\d+)?(?:[kKmM]\b)?")
_FORM_NAMES = {"1040", "1065", "1095", "1098", "1099", "1116", "1120", "1125", "2441", "4562", "4797", "5329",
               "5498", "6198", "7203", "8582", "8812", "8863", "8880", "8889", "8949", "8959", "8960", "8962", "8995",
               "401", "403", "457"}
_LABEL_KEYS = {"name", "employer_name", "payer", "entity_nickname", "nickname", "property_description",
               "principal_activity", "description"}


def _labels(obj: Any) -> Iterable[str]:
    if isinstance(obj, dict):
        for k, v in obj.items():
            if k in _LABEL_KEYS and isinstance(v, str):
                yield v
            else:
                yield from _labels(v)
    elif isinstance(obj, list):
        for v in obj:
            yield from _labels(v)


def saved_labels(year: int = SUPPORTED_TAX_YEAR) -> set[str]:
    """Names and nicknames on the saved returns, so they can be kept out of a draft. A return that cannot be
    read is skipped: feedback about a broken file must still be possible."""
    found: set[str] = set()
    loaders = [lambda: load_state(year)] + [lambda i=i: load_entity(i, year) for i in list_entity_ids(year)]
    for load in loaders:
        try:
            found.update(_labels(load().model_dump(mode="json")))
        except Exception:
            continue
    # Default labels such as 'W-2' and '1099-R' are form names, not personal.
    return {s.strip() for s in found if len(s.strip()) >= 3 and not re.fullmatch(r"(W-2|1099(-\w+)?|SSA-1099)", s.strip())}


def _number(m: re.Match) -> str:
    s = m.group(0)
    year = s.isdigit() and 2000 <= int(s) <= 2099
    small = s.isdigit() and len(s) <= 2                 # form line numbers, 'W-2', 'Schedule 1'
    return s if s in _FORM_NAMES or year or small else REDACTED


def clean(text: str, labels: Iterable[str] = ()) -> str:
    text = _PATH_RE.sub(REDACTED, text)
    for label in sorted(labels, key=len, reverse=True):
        text = re.sub(rf"(?<!\w){re.escape(label)}(?!\w)", REDACTED, text, flags=re.IGNORECASE)
    return _NUMBER_RE.sub(_number, scrub_text(text)).strip()


def draft(kind: str, summary: str, details: str) -> dict[str, Any]:
    if kind not in KINDS:
        raise ValueError(f"kind must be one of: {', '.join(KINDS)}.")
    summary, details = " ".join(summary.split()), details.strip()
    if not summary or not details:
        raise ValueError("Give a one-line summary and a short description.")
    if len(summary) > MAX_SUMMARY or len(details) > MAX_DETAILS:
        raise ValueError(f"Keep the summary under {MAX_SUMMARY} characters and the description under {MAX_DETAILS}.")
    labels = saved_labels()
    subject = f"ArcaTax {KINDS[kind].lower()}: {clean(summary, labels)}"
    body = (f"{clean(details, labels)}\n\n--\nArcaTax {__version__}, tax year {SUPPORTED_TAX_YEAR}, "
            f"{platform.system() or 'unknown system'}")
    head = f"mailto:{FEEDBACK_EMAIL}?subject={quote(subject)}"
    mailto = f"{head}&body={quote(body)}"
    return {"to": FEEDBACK_EMAIL, "subject": subject, "body": body,
            "mailto_link": mailto if len(mailto) <= MAILTO_LIMIT else head,
            "removed_something": REDACTED in subject + body,
            "sent": False,
            "instructions": "Show the user the whole draft. Nothing has been sent. They send it from their own email "
                            "if they want to, after checking it holds nothing personal: names that ArcaTax does not "
                            "know about cannot be detected. Never send it for them."}

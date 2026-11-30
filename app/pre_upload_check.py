"""Pre-upload check: which images should be looked at before the dataset is shared.

Pure logic, no Qt. It only reads the content ratings the app already stores (see
``app/content_rating.py``): "safe" / "suggestive" / "explicit" from the WD14 tagger, or "unknown"
when an image has not been rated. It is the app's own check; Kaggle does not publish how it checks.
"""
from __future__ import annotations

PROBLEM, UNRATED, OK = "problem", "unrated", "ok"
_ORDER = {"explicit": 0, "suggestive": 1}


def status_for(rating, include_suggestive=True):
    """``problem`` for explicit (and suggestive when asked), ``unrated`` when there is no rating, else ``ok``."""
    if rating == "explicit" or (rating == "suggestive" and include_suggestive):
        return PROBLEM
    if rating not in ("safe", "suggestive"):
        return UNRATED
    return OK


def sort_key(row):
    """Rows are ``(pair_index, name, rating, confidence)``: explicit first, then suggestive, then unrated."""
    _, name, rating, confidence = row
    return (_ORDER.get(rating, 2), -float(confidence), name.lower())


def summarize(rows, include_suggestive=True):
    """Counts per rating plus the lists the dialog shows. ``ready`` only when nothing is flagged or unrated."""
    counts = {"safe": 0, "suggestive": 0, "explicit": 0, "unrated": 0}
    attention = []
    for row in rows:
        rating = row[2]
        counts[rating if rating in counts else "unrated"] += 1
        if status_for(rating, include_suggestive) != OK:
            attention.append(row)
    attention.sort(key=sort_key)
    problems = [row for row in attention if status_for(row[2], include_suggestive) == PROBLEM]
    return {"counts": counts, "attention": attention, "problems": problems,
            "unrated": [row for row in attention if row not in problems], "ready": not attention and bool(rows)}

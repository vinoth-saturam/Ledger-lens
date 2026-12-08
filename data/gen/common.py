"""Constants, month arithmetic and value formatters (data/SCHEMA.md sections 1 to 5)."""

from __future__ import annotations

import calendar
import datetime as dt
import json
import random
from pathlib import Path

TEMPLATES = Path(__file__).resolve().parent.parent / "templates"

AS_OF = dt.date(2026, 12, 15)
N_MONTHS = 12  # deduction periods: Dec 2025 .. Nov 2026 (index 0..11)
AUTO_FILE_LIMIT = 200000

RETAILERS = [
    ("R01", "Amberwell Stores"),
    ("R02", "Brightcart Hypermarkets"),
    ("R03", "Coralbay Grocers"),
    ("R04", "Dunewick Daily"),
    ("R05", "Emberleaf Mart"),
    ("R06", "Fernway Superstores"),
    ("R07", "Gullmoor Fresh"),
    ("R08", "Hazelpoint Retail"),
]
RETAILER_NAME = dict(RETAILERS)
REGIONS = {"north": "N", "south": "S", "east": "E", "west": "W", "central": "C"}
BRANDS = [
    "Sunvale",
    "Crestmoor",
    "Pebblewood",
    "Tamarind Lane",
    "Ravenfield",
    "Orchidmere",
]
CATEGORIES = [
    "biscuits",
    "snacks",
    "beverages",
    "dairy",
    "breakfast",
    "confectionery",
    "personal_care",
    "home_care",
]
CATEGORY_WORDS = {c: c.replace("_", " ") for c in CATEGORIES}
MECHANIC_WORDS = {
    "display": ["display", "end-cap display", "gondola end", "floor stand"],
    "shelf_placement": ["shelf placement", "shelf space", "planogram share"],
    "price_cut": ["price cut", "temporary price reduction", "TPR", "promotional price"],
}
MECHANICS = list(MECHANIC_WORDS)
MONTH_ABBR = [m.upper() for m in calendar.month_abbr[1:]]


def month_date(i: int, day: int = 1) -> dt.date:
    """First day of window month i (0 = Dec 2025, 11 = Nov 2026)."""
    return dt.date(2025 + (11 + i) // 12, (11 + i) % 12 + 1, day)


def month_end(i: int) -> dt.date:
    d = month_date(i)
    return month_date(i, calendar.monthrange(d.year, d.month)[1])


def month_index(d: dt.date) -> int:
    return (d.year - 2025) * 12 + d.month - 12


def month_label(i: int) -> str:
    return month_date(i).strftime("%Y-%m")


def window_start() -> dt.date:
    return month_date(0)


def mondays() -> list[dt.date]:
    d = window_start()
    while d.weekday() != 0:
        d += dt.timedelta(days=1)
    out = []
    while d <= AS_OF:
        out.append(d)
        d += dt.timedelta(days=7)
    return out


def load_templates(name: str) -> dict[str, object]:
    with (TEMPLATES / f"{name}.json").open(encoding="utf-8") as handle:
        data: dict[str, object] = json.load(handle)
    return data


def indian(n: int) -> str:
    s = str(n)
    if len(s) <= 3:
        return s
    head, tail = s[:-3], s[-3:]
    parts = []
    while len(head) > 2:
        parts.insert(0, head[-2:])
        head = head[:-2]
    if head:
        parts.insert(0, head)
    return ",".join(parts + [tail])


def fmt_fee(rng: random.Random, fee: int) -> str:
    forms = ["indian", "plain"]
    if fee % 5000 == 0:
        forms.append("lakh")
    form = rng.choice(forms)
    if form == "lakh":
        n = f"{fee / 100000:.2f}".rstrip("0").rstrip(".")
        return f"{n} lakh"
    digits = indian(fee) if form == "indian" else str(fee)
    symbol = rng.choice(["", "", "₹", "Rs.", "Rs", "INR"])
    if symbol in ("Rs.", "Rs", "INR"):
        return f"{symbol} {digits}"
    return f"{symbol}{digits}"


def fmt_pct(rng: random.Random, n: int) -> str:
    return rng.choice([f"{n}%", f"{n} percent", f"{n} per cent"])


def fmt_date(
    rng: random.Random, d: dt.date, start: bool, form: str | None = None
) -> str:
    form = form or rng.choice(["iso", "dmy", "month"])
    if form == "iso":
        return d.isoformat()
    if form == "dmy":
        return f"{d.day} {calendar.month_name[d.month]} {d.year}"
    return f"{calendar.month_name[d.month]} {d.year}"


def tmax(n: int) -> int:
    """Highest threshold that still leaves room for a margin (see SCHEMA section 9)."""
    best = 50
    for t in range(50, 90, 5):
        if (n - 2) * 100 >= t * (n - 1):
            best = t
    return best

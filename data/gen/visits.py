"""D5: visits with controlled compliance, margins, ties and contradicting notes.

A profile says how many of an agreement's stores are visited in a month, how many comply,
and which stores fail how. Every number respects the margins in data/SCHEMA.md section 9.
"""

from __future__ import annotations

import datetime as dt
import math
import random
from dataclasses import dataclass

from .agreements import Agreement, GenError
from .common import AS_OF, month_date, month_end


@dataclass
class Profile:
    kind: str  # pass | fail | insuff
    v: int
    c: int  # complying stores (after notes)
    flips: int = 0  # stores a note flips from complying to failing
    ties: int = 0  # failing stores with exactly half their visits showing
    over: int = 0  # complying stores that carry a contradicting note
    oos: int = 0  # failing stores that fail on out_of_stock
    exact: bool = False  # a visit with shelf share exactly at the agreed share


def vmin_for(n: int) -> int:
    """Smallest visited count whose loss of one store still leaves at least half."""
    return (n + 1) // 2 + 1


def insuff_vmax(n: int) -> int:
    v = -1
    while (v + 2) * 2 < n:
        v += 1
    return v


def pass_c_min(v: int, thr: int) -> int:
    return 1 + math.ceil(thr * v / 100)


def fail_c_max(v: int, thr: int) -> int:
    c = -1
    while (c + 2) * 100 < thr * v:
        c += 1
    return c


def choose_profile(
    rng: random.Random,
    ag: Agreement,
    kind: str,
    *,
    missing: bool = False,
    flips: bool = False,
    ties: bool = False,
    over: bool = False,
    exact: bool = False,
    oos: bool = False,
) -> Profile | None:
    n = len(ag.eff.stores)
    thr = ag.eff.thr
    if kind == "insuff":
        vmax = insuff_vmax(n)
        if vmax < 1:
            return None
        v = rng.randint(1, vmax)
        return Profile(
            "insuff",
            v,
            rng.randint(0, v),
            exact=exact and ag.mechanic == "shelf_placement",
        )
    lo = vmin_for(n)
    hi = int(0.75 * n) if missing else n
    if lo > hi:
        return None
    cands = list(range(lo, hi + 1))
    rng.shuffle(cands)
    if not missing:
        # Prefer most stores visited, as in real life.
        cands.sort(key=lambda x: -x + rng.random() * 2.5)
    for v in cands:
        if kind == "pass":
            cmin = pass_c_min(v, thr)
            if cmin > v:
                continue
            need_fail = 1 if (ties or oos) else 0
            cmax = v - need_fail
            if cmin > cmax:
                continue
            c = rng.randint(cmin, cmax)
            non = v - c
            t = min(non, rng.randint(1, 2)) if ties and non else 0
            o = min(non - t, 1) if oos and non - t > 0 else 0
            ov = (
                min(c, rng.randint(1, 2))
                if over and ag.mechanic != "shelf_placement"
                else 0
            )
            return Profile("pass", v, c, ties=t, over=ov, oos=o, exact=exact)
        cmax = fail_c_max(v, thr)
        if cmax < 0:
            continue
        if flips:
            lowest = math.ceil(thr * v / 100)  # complying by checkbox, notes ignored
            if lowest > v or lowest < 1:
                continue
            c0 = rng.randint(lowest, v)
            hi_c = min(cmax, c0 - 1)
            c = rng.randint(min(max(0, c0 - 4), hi_c), hi_c)
            if c0 <= c:
                continue
            return Profile(
                "fail", v, c, flips=c0 - c, ties=min(v - c0, 1) if ties else 0
            )
        c = rng.randint(max(0, cmax - 3), cmax)
        non = v - c
        t = min(non, rng.randint(1, 2)) if ties else 0
        o = min(non - t, rng.randint(1, 2)) if oos else 0
        return Profile("fail", v, c, ties=t, oos=o)
    return None


# ----------------------------------------------------------------- store shapes


def draw_k(rng: random.Random) -> int:
    return rng.choices([1, 2, 3, 4], [30, 35, 22, 13])[0]


@dataclass
class V:
    """One visit before values are written."""

    store: str
    month: int
    box: bool  # the mechanic checkbox (display_present / promo_price_seen / share >= agreed)
    override: bool = False  # a note denies a true checkbox
    oos: bool = False
    exact: bool = False
    note: str = ""  # note kind chosen at write time


def store_visits(
    rng: random.Random, kind: str, mech: str
) -> list[tuple[bool, bool, bool]]:
    """(box, override, oos) per visit for one store."""
    if kind == "comply":
        k = draw_k(rng)
        boxes = [True] * k
        if k >= 3 and rng.random() < 0.4:
            boxes[-1] = False
        oos = [False] * k
        if k >= 3 and rng.random() < 0.15:
            oos[0] = True
        return [(b, False, o) for b, o in zip(boxes, oos, strict=True)]
    if kind == "over":
        k = rng.choice([3, 4])
        rows = [(True, False, False)] * k
        rows[0] = (True, True, False)
        return rows
    if kind == "low":
        k = draw_k(rng)
        rows = [(False, False, False)] * k
        if k >= 3 and rng.random() < 0.3:
            rows[0] = (True, False, False)
        return rows
    if kind == "tie":
        k = rng.choice([2, 2, 4])
        return [(True, False, False)] * (k // 2) + [(False, False, False)] * (k // 2)
    if kind == "oos":
        k = draw_k(rng)
        need = k // 2 + 1
        return [(True, False, i < need) for i in range(k)]
    if kind == "flip":
        k = draw_k(rng)
        need = (k + 1) // 2
        return [(True, i < need, False) for i in range(k)]
    raise GenError(f"unknown shape {kind}")


def make_visits(
    rng: random.Random,
    ag: Agreement,
    month: int,
    prof: Profile,
) -> list[V]:
    stores = list(ag.eff.stores)
    rng.shuffle(stores)
    visited = stores[: prof.v]
    shapes: list[str] = []
    if prof.kind == "insuff":
        shapes = ["comply"] * prof.c + ["low"] * (prof.v - prof.c)
    else:
        over = min(prof.over, prof.c)
        shapes += ["over"] * over + ["comply"] * (prof.c - over)
        shapes += ["flip"] * prof.flips
        rest = prof.v - prof.c - prof.flips
        ties = min(prof.ties, rest)
        oos = min(prof.oos, rest - ties)
        shapes += ["tie"] * ties + ["oos"] * oos + ["low"] * (rest - ties - oos)
    if len(shapes) != len(visited):
        raise GenError("profile does not add up")
    rng.shuffle(shapes)
    out: list[V] = []
    for s, shape in zip(visited, shapes, strict=True):
        for box, override, oos in store_visits(rng, shape, ag.mechanic):
            out.append(
                V(s, month, box, override and ag.mechanic != "shelf_placement", oos)
            )
    if prof.exact and ag.mechanic == "shelf_placement":
        shows = [x for x in out if x.box and not x.oos]
        for x in rng.sample(shows, min(len(shows), rng.randint(1, 3))):
            x.exact = True
    return out


def visit_date(rng: random.Random, month: int) -> dt.date:
    first, last = month_date(month), min(month_end(month), AS_OF)
    return first + dt.timedelta(days=rng.randint(0, (last - first).days))


# ----------------------------------------------------------------- rows


@dataclass
class Row:
    store_id: str
    date: dt.date
    display_present: str
    shelf_share_pct: str
    promo_price_seen: str
    out_of_stock: str
    rep_notes: str


def note_for(
    rng: random.Random,
    pools: dict[str, list[str]],
    mech: str,
    v: V,
    shows: bool,
) -> tuple[str, bool]:
    """(note text, keep checkbox filled)."""
    if v.override:
        key = "override_display" if mech == "display" else "override_price"
        return rng.choice(pools[key]), True
    if rng.random() < 0.28:
        return "", False
    if v.oos and rng.random() < 0.35:
        return rng.choice(pools["oos_notes"]), False
    roll = rng.random()
    if shows:
        key = {
            "display": "pos_display",
            "price_cut": "pos_price",
            "shelf_placement": "pos_shelf",
        }[mech]
        if roll < 0.35:
            return rng.choice(pools[key]), False
        if roll < 0.85:
            return rng.choice(pools["neutral"]), False
        return rng.choice(
            pools["decoy_neg" if rng.random() < 0.6 else "decoy_shelf_low"]
        ), False
    if mech == "shelf_placement" and roll < 0.3:
        return rng.choice(pools["decoy_shelf_low"]), False
    if mech != "shelf_placement" and roll < 0.2:
        key = "override_display" if mech == "display" else "override_price"
        return rng.choice(
            pools[key]
        ), True  # consistent: the checkbox already says false
    if roll < 0.78:
        return rng.choice(pools["neutral"]), False
    return rng.choice(pools["decoy_neg"]), False


def fmt1(x: float) -> str:
    return f"{x:.1f}"


def render_row(
    rng: random.Random,
    pools: dict[str, list[str]],
    ag: Agreement,
    v: V,
) -> Row:
    mech = ag.mechanic
    shows = v.box and not v.override
    note, keep = note_for(rng, pools, mech, v, shows)
    display = (
        "true" if (v.box if mech == "display" else rng.random() < 0.3) else "false"
    )
    price = (
        "true" if (v.box if mech == "price_cut" else rng.random() < 0.3) else "false"
    )
    if mech == "shelf_placement":
        assert ag.share is not None
        if v.exact:
            share = float(ag.share)
        elif v.box:
            share = (
                ag.share
                + round(rng.uniform(0.0, 12.0), 1)
                + (0.1 if rng.random() < 0.6 else 0.0)
            )
        else:
            share = max(0.0, ag.share - round(rng.uniform(0.2, 14.0), 1))
        shelf = fmt1(min(100.0, share))
    else:
        shelf = fmt1(round(rng.uniform(5, 45), 1))
    oos = "true" if v.oos else "false"
    # Blank a few cells, never one that would change what the visit shows.
    if rng.random() < 0.03 and not v.box and not keep:
        if mech == "display":
            display = ""
        elif mech == "price_cut":
            price = ""
        elif ag.share is not None and float(shelf) < ag.share:
            shelf = ""
    if mech != "display" and rng.random() < 0.03:
        display = ""
    if mech != "price_cut" and rng.random() < 0.03:
        price = ""
    if mech == "shelf_placement":
        pass
    elif rng.random() < 0.03:
        shelf = ""
    if not v.oos and rng.random() < 0.03:
        oos = ""
    return Row(v.store, visit_date(rng, v.month), display, shelf, price, oos, note)


def noise_row(
    rng: random.Random, pools: dict[str, list[str]], store: str, month: int
) -> Row:
    display = rng.random() < 0.5
    price = rng.random() < 0.4
    oos = rng.random() < 0.15
    shelf = round(rng.uniform(5, 45), 1)
    roll = rng.random()
    note = ""
    if roll < 0.28:
        note = ""
    elif roll < 0.45 and display:
        note = rng.choice(pools["pos_display"])
    elif roll < 0.55 and price:
        note = rng.choice(pools["pos_price"])
    elif roll < 0.65 and oos:
        note = rng.choice(pools["oos_notes"])
    elif roll < 0.8:
        note = rng.choice(pools["neutral"])
    else:
        note = rng.choice(
            pools["decoy_neg" if rng.random() < 0.6 else "decoy_shelf_low"]
        )
    cells = [
        "true" if display else "false",
        fmt1(shelf),
        "true" if price else "false",
        "true" if oos else "false",
    ]
    for i in range(4):
        if rng.random() < 0.03 and not (i == 3 and oos):
            cells[i] = ""
    return Row(
        store, visit_date(rng, month), cells[0], cells[1], cells[2], cells[3], note
    )

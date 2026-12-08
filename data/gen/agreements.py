"""D2: agreement terms and amendments as structured records.

Effective terms (after every amendment) are placed first, so that no two agreements
cover the same store in the same month as amended. The original terms are then derived
from them, so that each planted amendment really changes something.
"""

from __future__ import annotations

import datetime as dt
import random
from dataclasses import dataclass, field

from .common import MECHANIC_WORDS, MECHANICS, MONTH_ABBR, RETAILERS, month_date, tmax
from .masters import Masters


class GenError(Exception):
    """A build attempt that cannot meet the schema; the caller retries with a new seed."""


@dataclass
class Terms:
    stores: tuple[str, ...]
    cluster: str | None
    start: int
    end: int
    fee: int
    thr: int

    def months(self) -> range:
        return range(self.start, self.end + 1)


@dataclass
class Agreement:
    aid: str
    retailer: str
    mechanic: str
    word: str
    share: int | None
    code: str
    signed: dt.date
    product_kind: str  # ids | brand | brandcat
    product_ids: tuple[str, ...]
    brand: str | None
    category: str | None
    orig: Terms
    eff: Terms
    amendments: list[dict[str, object]] = field(default_factory=list)
    kinds: set[str] = field(default_factory=set)

    @property
    def added(self) -> set[str]:
        return set(self.eff.stores) - set(self.orig.stores)

    @property
    def removed(self) -> set[str]:
        return set(self.orig.stores) - set(self.eff.stores)


AMEND_KINDS = {
    "dates_ext": 5,
    "dates_short": 7,
    "stores_add": 5,
    "stores_remove": 7,
    "fee_down": 9,
    "fee_up": 3,
    "thr": 4,
}
CHAINS = {"fee_down": 4, "thr": 2, "dates_ext": 1, "dates_short": 2, "fee_up": 1}
N_AGREEMENTS = 120
N_CLUSTER_ORIG = 38
MIN_MONTHS = 640
DURATIONS = [2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12]
DURATION_WEIGHTS = [6, 9, 12, 13, 14, 12, 10, 8, 6, 4, 6]


def round500(x: float) -> int:
    return int(round(x / 500.0)) * 500


def pick_code(rng: random.Random, used: set[str]) -> str:
    banned = {"INV", *MONTH_ABBR}
    while True:
        letters = "".join(rng.choice("ABCDEFGHJKLMNPQRSTUVWXYZ") for _ in range(3))
        if letters in banned:
            continue
        code = f"{letters}{rng.randint(1000, 9999)}"
        if code not in used:
            used.add(code)
            return code


def make_plan(rng: random.Random) -> list[dict[str, object]]:
    kinds: list[str | None] = []
    for kind, n in AMEND_KINDS.items():
        kinds += [kind] * n
    kinds += [None] * (N_AGREEMENTS - len(kinds))
    rng.shuffle(kinds)
    mechs = [m for m in MECHANICS for _ in range(N_AGREEMENTS // 3)]
    rng.shuffle(mechs)
    retailers = [
        rid for rid, _ in RETAILERS for _ in range(N_AGREEMENTS // len(RETAILERS))
    ]
    rng.shuffle(retailers)
    plan: list[dict[str, object]] = []
    for i in range(N_AGREEMENTS):
        plan.append(
            {
                "kind": kinds[i],
                "mechanic": mechs[i],
                "retailer": retailers[i],
                "chain": False,
            }
        )
    for kind, n in CHAINS.items():
        pool = [p for p in plan if p["kind"] == kind and not p["chain"]]
        for p in rng.sample(pool, n):
            p["chain"] = True
    free = [p for p in plan if p["kind"] not in ("stores_add", "stores_remove")]
    for p in rng.sample(free, N_CLUSTER_ORIG):
        p["cluster"] = True
    adds = [p for p in plan if p["kind"] == "stores_add"]
    for p in rng.sample(adds, 3):
        p["eff_cluster"] = True
    return plan


def month_pick(rng: random.Random, lo: int, hi: int, avoid: set[int]) -> int:
    choices = [m for m in range(lo, hi + 1) if m not in avoid]
    if not choices:
        raise GenError("no month to pick")
    return rng.choice(choices)


def chain_value(
    rng: random.Random, term: str, orig: int, eff: int, lo: int, hi: int
) -> int:
    step = 500 if term == "fee" else 5 if term == "thr" else 1
    choices = [v for v in range(lo, hi + 1, step) if v not in (orig, eff)]
    if not choices:
        raise GenError("no chain value")
    return rng.choice(choices)


def build_agreements(rng: random.Random, masters: Masters) -> list[Agreement]:
    plan = make_plan(rng)
    for p in plan:
        kind = p["kind"]
        if p.get("cluster") or p.get("eff_cluster"):
            d = rng.choices([2, 3, 4, 5, 6], [14, 22, 26, 22, 16])[0]
        else:
            d = rng.choices(DURATIONS, DURATION_WEIGHTS)[0]
        if kind == "dates_ext":
            d = max(d, 3)
        p["d"] = d
        if p.get("cluster"):
            p["size"] = 0
        elif kind == "stores_remove":
            p["size"] = rng.choice([4, 5, 6, 7, 8])
        elif kind == "stores_add":
            p["size"] = rng.choice([5, 6, 7, 8])
        else:
            p["size"] = rng.choices([4, 5, 6, 7, 8, 9], [24, 26, 20, 14, 8, 8])[0]
    # Place the biggest demands first so late, small agreements find room.
    order = sorted(
        range(N_AGREEMENTS),
        key=lambda i: (
            0 if plan[i].get("cluster") or plan[i].get("eff_cluster") else 1,
            -(int(plan[i]["d"]) * max(int(plan[i]["size"]), 8)),  # type: ignore[call-overload]
        ),
    )
    occ: dict[str, set[int]] = {s.store_id: set() for s in masters.stores}
    placed: dict[int, dict[str, object]] = {}
    for i in order:
        for _shrink in range(10):
            try:
                placed[i] = place(rng, masters, occ, plan[i])
                break
            except GenError:
                # Dense retailer: shorten, then shrink the store list, then give up.
                if int(plan[i]["d"]) > 3:  # type: ignore[call-overload]
                    plan[i]["d"] = int(plan[i]["d"]) - 1  # type: ignore[call-overload]
                elif int(plan[i]["size"]) > 4:  # type: ignore[call-overload]
                    plan[i]["size"] = int(plan[i]["size"]) - 1  # type: ignore[call-overload]
                else:
                    raise
        else:
            raise GenError("placement failed")
    if sum(int(p["d"]) for p in plan) < MIN_MONTHS:  # type: ignore[call-overload]
        raise GenError("too few agreement-months")
    used_codes: set[str] = set()
    agreements = []
    for i in range(N_AGREEMENTS):
        agreements.append(
            finish(rng, masters, plan[i], placed[i], f"A{i + 1:03d}", used_codes)
        )
    return agreements


def free_in(occ: dict[str, set[int]], sid: str, months: range) -> bool:
    return not any(m in occ[sid] for m in months)


def place(
    rng: random.Random,
    masters: Masters,
    occ: dict[str, set[int]],
    p: dict[str, object],
) -> dict[str, object]:
    kind = p["kind"]
    rid = str(p["retailer"])
    d = int(p["d"])  # type: ignore[call-overload]
    starts = list(range(0, 13 - d))
    rng.shuffle(starts)
    as_cluster = bool(p.get("cluster")) or (
        kind == "stores_add" and bool(p.get("eff_cluster"))
    )
    for start in starts:
        end = start + d - 1
        if kind == "dates_short" and start == 0 and end == 11:
            continue
        months = range(start, end + 1)
        stores: list[str]
        cluster: str | None = None
        orig_stores: list[str] | None = None
        if as_cluster:
            cands = [
                c
                for c, rr in masters.cluster_retailer.items()
                if rr == rid
                and all(free_in(occ, s, months) for s in masters.clusters[c])
            ]
            if kind == "stores_add":
                cands = [c for c in cands if len(masters.clusters[c]) >= 5]
            if not cands:
                continue
            cluster = rng.choice(cands)
            stores = list(masters.clusters[cluster])
            if kind == "stores_add":
                k = rng.randint(1, min(2, len(stores) - 4))
                orig_stores = sorted(rng.sample(stores, len(stores) - k))
        else:
            free = [s for s in masters.by_retailer[rid] if free_in(occ, s, months)]
            size = int(p["size"])  # type: ignore[call-overload]
            if len(free) < size:
                continue
            stores = rng.sample(free, size)
            if kind == "stores_add":
                k = rng.randint(1, min(2, size - 4))
                orig_stores = sorted(rng.sample(stores, size - k))
            elif kind == "stores_remove":
                others = [s for s in masters.by_retailer[rid] if s not in stores]
                orig_stores = sorted(stores + rng.sample(others, rng.randint(1, 3)))
        for s in stores:
            occ[s].update(months)
        return {
            "start": start,
            "end": end,
            "stores": sorted(stores),
            "cluster": cluster,
            "orig_stores": orig_stores,
            "orig_cluster": None,
        }
    raise GenError("placement failed")


def finish(
    rng: random.Random,
    masters: Masters,
    p: dict[str, object],
    pl: dict[str, object],
    aid: str,
    used_codes: set[str],
) -> Agreement:
    kind = p["kind"]
    rid = str(p["retailer"])
    mechanic = str(p["mechanic"])
    start, end = int(pl["start"]), int(pl["end"])  # type: ignore[call-overload]
    stores = tuple(pl["stores"])  # type: ignore[arg-type]
    cluster = pl["cluster"]
    n = len(stores)
    thr = rng.choice(list(range(50, tmax(n) + 1, 5)))
    share = rng.randint(15, 45) if mechanic == "shelf_placement" else None
    band = rng.random()
    if band < 0.4:
        fee = rng.randrange(20000, 80001, 500)
    elif band < 0.85:
        fee = rng.randrange(80000, 200001, 500)
    else:
        fee = rng.randrange(200000, 300001, 500)

    o_start, o_end, o_fee, o_thr = start, end, fee, thr
    o_stores = tuple(pl["orig_stores"]) if pl["orig_stores"] else stores  # type: ignore[arg-type]
    o_cluster = None if pl["orig_stores"] else cluster
    kinds: set[str] = set()
    if kind:
        kinds.add(str(kind))
    d = end - start + 1
    if kind == "dates_ext":
        k = rng.randint(1, min(3, d - 2))
        if rng.random() < 0.5:
            o_end = end - k
        else:
            o_start = start + k
    elif kind == "dates_short":
        room_end = 11 - end
        room_start = start
        side = (
            "end"
            if room_end >= 1 and (room_start < 1 or rng.random() < 0.5)
            else "start"
        )
        if side == "end":
            o_end = end + rng.randint(1, min(3, room_end))
        else:
            o_start = start - rng.randint(1, min(3, room_start))
        if o_end - o_start + 1 > 12:
            raise GenError("original too long")
    elif kind == "fee_down":
        fee = min(fee, 240000)
        o_fee = min(300000, round500(fee * rng.uniform(1.2, 1.7)))
        if o_fee < fee * 1.1:
            fee = round500(o_fee / 1.25)
    elif kind == "fee_up":
        fee = max(fee, 40000)
        o_fee = max(20000, round500(fee * rng.uniform(0.55, 0.8)))
    elif kind == "thr":
        choices = [t for t in range(50, 90, 5) if t != thr and abs(t - thr) >= 10]
        o_thr = rng.choice(choices)

    # Amendments, in order; the last value of each term is the effective one.
    chain = bool(p["chain"])
    amendments: list[dict[str, object]] = []
    changes: dict[str, tuple[object, object]] = {}
    if o_start != start:
        changes["start"] = (o_start, start)
    if o_end != end:
        changes["end"] = (o_end, end)
    if o_fee != fee:
        changes["fee"] = (o_fee, fee)
    if o_thr != thr:
        changes["thr"] = (o_thr, thr)
    if o_stores != stores or o_cluster != cluster:
        changes["stores"] = ((o_stores, o_cluster), (stores, cluster))
    chain_term = None
    if chain:
        chain_term = next(iter(changes))
        orig_v, eff_v = changes[chain_term]
        lo, hi = {"fee": (20000, 300000), "thr": (50, 85)}.get(chain_term, (0, 11))
        mid = chain_value(rng, chain_term, int(orig_v), int(eff_v), lo, hi)  # type: ignore[call-overload]
        amendments.append({chain_term: mid})
    terms = list(changes)
    rng.shuffle(terms)
    # Group the changed terms into one or two amendments.
    if len(terms) >= 2 and rng.random() < 0.5 and not chain:
        groups = [terms[:1], terms[1:]]
    else:
        groups = [terms]
    if terms:
        for group in groups:
            amendments.append({t: changes[t][1] for t in group})
    if len(amendments) > 3:
        raise GenError("too many amendments")
    if amendments:
        kinds.add("amended")
    if chain:
        kinds.add("chain")
    # products
    pk = rng.choices(["ids", "brandcat", "brand"], [45, 40, 15])[0]
    prods = masters.products
    brand = category = None
    if pk == "ids":
        ids = tuple(sorted(x.product_id for x in rng.sample(prods, rng.randint(3, 8))))
    elif pk == "brand":
        brand = rng.choice(sorted({x.brand for x in prods}))
        ids = tuple(sorted(x.product_id for x in prods if x.brand == brand))
    else:
        combos: dict[tuple[str, str], list[str]] = {}
        for x in prods:
            combos.setdefault((x.brand, x.category), []).append(x.product_id)
        keys = sorted(k for k, v in combos.items() if 2 <= len(v) <= 8)
        brand, category = rng.choice(keys)
        ids = tuple(sorted(combos[(brand, category)]))
    signed = month_date(min(o_start, start)) - dt.timedelta(days=rng.randint(10, 60))
    return Agreement(
        aid=aid,
        retailer=rid,
        mechanic=mechanic,
        word=rng.choice(MECHANIC_WORDS[mechanic]),
        share=share,
        code=pick_code(rng, used_codes),
        signed=signed,
        product_kind=pk,
        product_ids=ids,
        brand=brand,
        category=category,
        orig=Terms(tuple(o_stores), o_cluster, o_start, o_end, o_fee, o_thr),  # type: ignore[arg-type]
        eff=Terms(stores, cluster, start, end, fee, thr),  # type: ignore[arg-type]
        amendments=amendments,
        kinds=kinds,
    )

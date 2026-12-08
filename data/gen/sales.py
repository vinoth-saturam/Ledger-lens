"""D6: weekly sales for every store and product pair an agreement covers."""

from __future__ import annotations

import random
from pathlib import Path

from .agreements import Agreement
from .common import mondays, month_index
from .masters import Masters
from .oracle import World, store_complies


def build_sales(
    rng: random.Random,
    masters: Masters,
    agreements: list[Agreement],
    world: World,
    out: Path,
) -> int:
    weeks = mondays()
    covers: dict[tuple[str, str], list[Agreement]] = {}
    for a in agreements:
        for s in a.eff.stores:
            for p in a.product_ids:
                covers.setdefault((s, p), []).append(a)
    comply: dict[tuple[str, str, int], bool] = {}
    for a in agreements:
        oa = world.agreements[a.aid]
        for m in a.eff.months():
            for s in a.eff.stores:
                vs = world.visits.get((s, m))
                comply[(a.aid, s, m)] = bool(vs) and store_complies(world, oa, vs)
    rows = 0
    with (out / "sales_weekly.csv").open("w", encoding="utf-8", newline="") as handle:
        handle.write("week,store_id,product_id,units,price\n")
        for (s, p), ags in sorted(covers.items()):
            base = rng.uniform(3, 40)
            lp = masters.product_info[p].list_price
            for wk in weeks:
                mi = month_index(wk)
                lift = 1.0
                promo = False
                for a in ags:
                    if a.eff.start <= mi <= a.eff.end and comply[(a.aid, s, mi)]:
                        lift = max(lift, rng.uniform(1.15, 1.7))
                        if a.mechanic == "price_cut":
                            promo = True
                units = max(0, int(round(rng.gauss(base * lift, base * 0.3))))
                price = lp
                if promo:
                    price = round(lp * (1 - rng.uniform(0.06, 0.29)), 2)
                handle.write(f"{wk.isoformat()},{s},{p},{units},{price:.2f}\n")
                rows += 1
    return rows

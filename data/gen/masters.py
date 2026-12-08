"""D1: retailers, stores with clusters, products (data/SCHEMA.md sections 3 and 4)."""

from __future__ import annotations

import random
from dataclasses import dataclass

from .common import BRANDS, CATEGORIES, REGIONS, RETAILERS


@dataclass
class Store:
    store_id: str
    retailer_id: str
    region: str
    cluster: str


@dataclass
class Product:
    product_id: str
    brand: str
    category: str
    list_price: float


@dataclass
class Masters:
    stores: list[Store]
    products: list[Product]
    by_retailer: dict[str, list[str]]
    clusters: dict[str, list[str]]  # cluster id -> store ids
    cluster_retailer: dict[str, str]
    store_info: dict[str, Store]
    product_info: dict[str, Product]


def cluster_sizes(rng: random.Random, n: int) -> list[int]:
    ks = [k for k in range(4, 9) if 5 * k <= n <= 12 * k]
    k = rng.choice(ks)
    sizes = [5] * k
    for _ in range(n - 5 * k):
        open_ = [i for i, s in enumerate(sizes) if s < 12]
        sizes[rng.choice(open_)] += 1
    return sizes


def build_masters(rng: random.Random) -> Masters:
    counts = {rid: rng.randint(62, 70) for rid, _ in RETAILERS}
    ids = list(range(1, sum(counts.values()) + 1))
    rng.shuffle(ids)
    stores: list[Store] = []
    clusters: dict[str, list[str]] = {}
    cluster_retailer: dict[str, str] = {}
    pos = 0
    for rid, _name in RETAILERS:
        sizes = cluster_sizes(rng, counts[rid])
        region_count = dict.fromkeys(REGIONS, 0)
        for size in sizes:
            region = rng.choice(list(REGIONS))
            region_count[region] += 1
            cid = f"{rid}-{REGIONS[region]}{region_count[region]}"
            clusters[cid] = []
            cluster_retailer[cid] = rid
            for _ in range(size):
                sid = f"S{ids[pos]:03d}"
                pos += 1
                stores.append(Store(sid, rid, region, cid))
                clusters[cid].append(sid)
    stores.sort(key=lambda s: s.store_id)
    by_retailer: dict[str, list[str]] = {rid: [] for rid, _ in RETAILERS}
    for s in stores:
        by_retailer[s.retailer_id].append(s.store_id)

    products: list[Product] = []
    for i in range(1, 151):
        brand = BRANDS[(i - 1) % len(BRANDS)] if i <= 120 else rng.choice(BRANDS)
        category = rng.choice(CATEGORIES)
        price = round(10 + 940 * rng.random() ** 2.2, 2)
        products.append(
            Product(f"P{i:03d}", brand, category, min(950.0, max(10.0, price)))
        )
    rng.shuffle(products)
    for i, p in enumerate(products, start=1):
        p.product_id = f"P{i:03d}"
    return Masters(
        stores=stores,
        products=products,
        by_retailer=by_retailer,
        clusters=clusters,
        cluster_retailer=cluster_retailer,
        store_info={s.store_id: s for s in stores},
        product_info={p.product_id: p for p in products},
    )

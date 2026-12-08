"""D3: agreement and amendment text from the committed pool in data/templates/."""

from __future__ import annotations

import datetime as dt
import random

from .agreements import Agreement
from .common import (
    CATEGORY_WORDS,
    RETAILER_NAME,
    fmt_date,
    fmt_fee,
    fmt_pct,
    load_templates,
    month_date,
    month_end,
)


def blocks(rng: random.Random, sentences: list[str]) -> str:
    n = len(sentences)
    count = rng.randint(min(2, n), min(7, n))
    cuts = sorted(rng.sample(range(1, n), count - 1)) if count > 1 else []
    parts = [sentences[a:b] for a, b in zip([0, *cuts], [*cuts, n], strict=True)]
    paragraphs = [" ".join(p) for p in parts]
    if rng.random() < 0.4:
        return "\n".join(f"- {p}" for p in paragraphs)
    return "\n\n".join(paragraphs)


def pick(rng: random.Random, pool: object) -> str:
    assert isinstance(pool, list)
    return str(rng.choice(pool))


def stores_text(a_stores: tuple[str, ...], cluster: str | None) -> tuple[str, bool]:
    if cluster:
        return cluster, True
    return ", ".join(a_stores), False


def render_agreement(rng: random.Random, ag: Agreement) -> str:
    t = load_templates("agreements")
    o = ag.orig
    ref = rng.choice(["name", "id", "both"])
    name = RETAILER_NAME[ag.retailer]
    retailer = {"name": name, "id": ag.retailer, "both": f"{name} ({ag.retailer})"}[ref]
    s: list[str] = [pick(rng, t["retailer"]).format(retailer=retailer)]
    text, is_cluster = stores_text(o.stores, o.cluster)
    if is_cluster:
        s.append(pick(rng, t["stores_cluster"]).format(cluster=text))
    else:
        s.append(pick(rng, t["stores_list"]).format(stores=text))
    if ag.product_kind == "ids":
        s.append(
            pick(rng, t["products_ids"]).format(products=", ".join(ag.product_ids))
        )
    elif ag.product_kind == "brand":
        s.append(pick(rng, t["products_brand"]).format(brand=ag.brand))
    else:
        assert ag.category is not None
        s.append(
            pick(rng, t["products_brandcat"]).format(
                brand=ag.brand, category=CATEGORY_WORDS[ag.category]
            )
        )
    s.append(pick(rng, t["mechanic"]).format(mech=ag.word))
    form = rng.choice(["iso", "dmy", "month"])
    start = fmt_date(rng, month_date(o.start), True, form)
    end = fmt_date(rng, month_end(o.end), False, form)
    if rng.random() < 0.55:
        s.append(pick(rng, t["dates_together"]).format(start=start, end=end))
    else:
        pair = [
            pick(rng, t["dates_start"]).format(start=start),
            pick(rng, t["dates_end"]).format(end=end),
        ]
        s.extend(pair)
    s.append(pick(rng, t["fee"]).format(fee=fmt_fee(rng, o.fee)))
    s.append(pick(rng, t["threshold"]).format(thr=fmt_pct(rng, o.thr)))
    if ag.share is not None:
        s.append(pick(rng, t["share"]).format(share=fmt_pct(rng, ag.share)))
    s.append(pick(rng, t["code"]).format(code=ag.code))
    for _ in range(rng.randint(0, 3)):
        s.insert(rng.randint(0, len(s)), pick(rng, t["filler"]))
    # Keep the two date sentences, if split, in any order but keep each sentence whole.
    if rng.random() < 0.3:
        rng.shuffle(s)
    body = blocks(rng, s)
    out = f"# Promotion agreement {ag.aid}\n\n{body}\n"
    if rng.random() < 0.7:
        out += "\n" + str(t["signed"]).format(signed=ag.signed.isoformat()) + "\n"
    return out


def render_amendment(rng: random.Random, ag: Agreement, n: int) -> str:
    t = load_templates("agreements")
    change = ag.amendments[n - 1]
    s: list[str] = [pick(rng, t["amend_open"]).format(aid=ag.aid)]
    form = rng.choice(["iso", "dmy", "month"])
    terms = list(change)
    rng.shuffle(terms)
    for term in terms:
        v = change[term]
        if term == "start":
            s.append(
                pick(rng, t["amend_start"]).format(
                    start=fmt_date(rng, month_date(int(v)), True, form)
                )
            )  # type: ignore[call-overload]
        elif term == "end":
            s.append(
                pick(rng, t["amend_end"]).format(
                    end=fmt_date(rng, month_end(int(v)), False, form)
                )
            )  # type: ignore[call-overload]
        elif term == "fee":
            s.append(pick(rng, t["amend_fee"]).format(fee=fmt_fee(rng, int(v))))  # type: ignore[call-overload]
        elif term == "thr":
            s.append(pick(rng, t["amend_thr"]).format(thr=fmt_pct(rng, int(v))))  # type: ignore[call-overload]
        else:
            stores, cluster = v  # type: ignore[misc]
            text, is_cluster = stores_text(stores, cluster)
            key = "amend_stores_cluster" if is_cluster else "amend_stores_list"
            s.append(pick(rng, t[key]).format(cluster=text, stores=text))
    if rng.random() < 0.6:
        s.append(pick(rng, t["amend_filler"]))
    body = blocks(rng, s)
    out = f"# Amendment {n} to {ag.aid}\n\n{body}\n"
    if rng.random() < 0.7:
        signed = month_date(0) - dt.timedelta(days=rng.randint(-200, 20))
        out += "\n" + str(t["signed"]).format(signed=signed.isoformat()) + "\n"
    return out

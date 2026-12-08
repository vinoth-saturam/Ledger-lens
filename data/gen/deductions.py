"""D4: 600 deductions with exact planted groups, messy references and planned visits.

The planner works on agreement-months ("slots"): each slot is used by at most one
deduction (a planted duplicate shares its earlier twin's slot). Each slot gets a visit
profile that respects the margins in data/SCHEMA.md section 9.
"""

from __future__ import annotations

import datetime as dt
import random
from dataclasses import dataclass, field
from decimal import Decimal

from .agreements import Agreement, GenError, pick_code
from .common import AS_OF, MECHANIC_WORDS, load_templates, month_date, month_end
from .masters import Masters
from .visits import Profile, V, choose_profile, make_visits


def money(x: float) -> Decimal:
    return Decimal(f"{x:.2f}")


@dataclass
class Spec:
    group: str
    finding: str
    reason: str
    retailer: str
    aids: list[str]
    month: int
    cited: list[str]
    amount: Decimal
    must_name: bool = False
    naming: str = ""
    other_ref: str = ""  # for no_agreement naming another retailer's agreement
    dup_of: int | None = None
    same_date: bool = False
    date: dt.date | None = None
    flags: set[str] = field(default_factory=set)
    deduction_id: str = ""
    invoice_id: str = ""
    text: str = ""


class Planner:
    def __init__(
        self, rng: random.Random, masters: Masters, agreements: list[Agreement]
    ) -> None:
        self.rng = rng
        self.m = masters
        self.ags = agreements
        self.by_id = {a.aid: a for a in agreements}
        self.used: set[tuple[str, int]] = set()
        self.profiles: dict[tuple[str, int], Profile] = {}
        self.visits: dict[tuple[str, int], list[V]] = {}
        self.specs: list[Spec] = []
        self.occupied: set[tuple[str, int]] = (
            set()
        )  # (store, month) covered by some agreement
        for a in agreements:
            for s in a.eff.stores:
                for mo in a.eff.months():
                    self.occupied.add((s, mo))

    # ------------------------------------------------------------- slot helpers
    def free(self, a: Agreement, mo: int) -> bool:
        return (a.aid, mo) not in self.used and a.eff.start <= mo <= a.eff.end

    def slots(self, pred=None):  # type: ignore[no-untyped-def]
        out = [
            (a, mo)
            for a in self.ags
            for mo in a.eff.months()
            if (a.aid, mo) not in self.used and (pred is None or pred(a, mo))
        ]
        self.rng.shuffle(out)
        return out

    def take(self, a: Agreement, mo: int, prof: Profile) -> None:
        self.used.add((a.aid, mo))
        self.profiles[(a.aid, mo)] = prof
        self.visits[(a.aid, mo)] = make_visits(self.rng, a, mo, prof)

    def reserve_out(self, a: Agreement, mo: int) -> None:
        self.used.add((a.aid, mo))

    def prof(self, a: Agreement, kind: str = "pass", **kw: bool) -> Profile | None:
        return choose_profile(self.rng, a, kind, **kw)

    def claim(self, kind: str = "pass", pred=None, **kw: bool):  # type: ignore[no-untyped-def]
        for a, mo in self.slots(pred):
            p = self.prof(a, kind, **kw)
            if p is not None:
                self.take(a, mo, p)
                return a, mo
        raise GenError(f"no slot for {kind} {kw}")

    def cite(
        self, a: Agreement, k: int | None = None, extra: list[str] | None = None
    ) -> list[str]:
        stores = list(a.eff.stores)
        k = k if k is not None else self.rng.randint(1, min(5, len(stores)))
        out = self.rng.sample(stores, min(k, len(stores)))
        for e in extra or []:
            if e not in out:
                out.append(e)
        return sorted(out)

    def stray(self, a: Agreement, not_in: set[str]) -> str:
        pool = [s for s in self.m.by_retailer[a.retailer] if s not in not_in]
        return self.rng.choice(pool)

    # ------------------------------------------------------------- amounts
    def valid_amount(self, fee: int) -> Decimal:
        return money(fee * self.rng.uniform(0.4, 1.0))

    def clamp_invalid(self, x: float) -> float:
        """Keep a planted invalid amount out of the 1,90,000 to 2,10,000 band and under it."""
        if x > 188000:
            x = self.rng.uniform(60000, 188000)
        return x

    def invalid_amount(
        self, fee: int, big: bool = False, over: bool = False
    ) -> Decimal:
        r = self.rng
        if big:
            return money(r.uniform(212000, 295000))
        if over and fee * 1.1 <= 186000:
            return money(min(fee * r.uniform(1.1, 1.6), 186000))
        return money(self.clamp_invalid(fee * r.uniform(0.4, 0.97)))

    def fix_dup(self, amount: Decimal) -> Decimal:
        return money(self.clamp_invalid(float(amount)))

    def over_amount(self, fee_sum: int, big: bool = False) -> Decimal:
        r = self.rng
        if big:
            return money(fee_sum + r.uniform(212000, 260000))
        while True:
            x = fee_sum * r.uniform(1.06, 1.7)
            if x - fee_sum <= 186000:
                return money(x)

    def add(self, spec: Spec) -> int:
        self.specs.append(spec)
        return len(self.specs) - 1

    def eff_by_pair(self, retailer: str):  # type: ignore[no-untyped-def]
        ags = [a for a in self.ags if a.retailer == retailer]
        return [(x, y) for x in ags for y in ags if x.aid < y.aid]

    # ------------------------------------------------------------- groups
    def two_promotions(self) -> None:
        r = self.rng
        plan = (
            ["valid"] * 2
            + ["decoy"] * 4
            + ["over"] * 4
            + ["out_high"] * 3
            + ["out_low"]
            + ["below_high"] * 3
            + ["below_low"]
            + ["wrong"] * 2
        )
        r.shuffle(plan)
        for kind in plan:
            pairs = [
                p
                for rid in sorted({a.retailer for a in self.ags})
                for p in self.eff_by_pair(rid)
            ]
            r.shuffle(pairs)
            done = False
            for lo, hi in pairs:
                if kind.startswith("out"):
                    inside, outside = (lo, hi) if kind == "out_high" else (hi, lo)
                    months = [
                        m
                        for m in inside.eff.months()
                        if self.free(inside, m)
                        and (outside.aid, m) not in self.used
                        and not (outside.eff.start <= m <= outside.eff.end)
                    ]
                    if not months:
                        continue
                    mo = r.choice(months)
                    p = self.prof(inside, "pass")
                    if p is None:
                        continue
                    self.take(inside, mo, p)
                    self.reserve_out(outside, mo)
                    fee = inside.eff.fee + outside.eff.fee
                    cited = self.cite(inside)
                    self.add(
                        Spec(
                            "outside",
                            "invalid",
                            "outside_dates",
                            lo.retailer,
                            [lo.aid, hi.aid],
                            mo,
                            cited,
                            self.invalid_amount(fee),
                            True,
                            flags={"two"},
                        )
                    )
                    done = True
                    break
                months = [
                    m for m in lo.eff.months() if self.free(lo, m) and self.free(hi, m)
                ]
                if not months:
                    continue
                mo = r.choice(months)
                fee = lo.eff.fee + hi.eff.fee
                lo_kind = hi_kind = "pass"
                if kind == "below_high":
                    hi_kind = "fail"
                if kind == "below_low":
                    lo_kind = "fail"
                pl = self.prof(
                    lo,
                    lo_kind,
                    flips=(
                        lo_kind == "fail"
                        and lo.mechanic != "shelf_placement"
                        and r.random() < 0.4
                    ),
                )
                ph = self.prof(
                    hi,
                    hi_kind,
                    flips=(
                        hi_kind == "fail"
                        and hi.mechanic != "shelf_placement"
                        and r.random() < 0.4
                    ),
                )
                if pl is None or ph is None:
                    continue
                self.take(lo, mo, pl)
                self.take(hi, mo, ph)
                union = sorted(set(lo.eff.stores) | set(hi.eff.stores))
                cited = sorted(
                    set(self.cite(lo, r.randint(1, 3)))
                    | set(self.cite(hi, r.randint(1, 3)))
                )
                aids = [lo.aid, hi.aid]
                if kind == "valid":
                    spec = Spec(
                        "two_valid",
                        "valid",
                        "",
                        lo.retailer,
                        aids,
                        mo,
                        cited,
                        money(min(lo.eff.fee, hi.eff.fee) * r.uniform(0.4, 0.9)),
                        True,
                        flags={"two"},
                    )
                elif kind == "decoy":
                    top = max(lo.eff.fee, hi.eff.fee)
                    amount = r.uniform(top * 1.03, fee * 0.97)
                    spec = Spec(
                        "two_decoy",
                        "valid",
                        "",
                        lo.retailer,
                        aids,
                        mo,
                        cited,
                        money(amount),
                        True,
                        flags={"two"},
                    )
                elif kind == "over":
                    spec = Spec(
                        "over",
                        "partial",
                        "over_fee",
                        lo.retailer,
                        aids,
                        mo,
                        cited,
                        self.over_amount(fee),
                        True,
                        flags={"two"},
                    )
                elif kind.startswith("below"):
                    spec = Spec(
                        "below",
                        "invalid",
                        "below_compliance",
                        lo.retailer,
                        aids,
                        mo,
                        cited,
                        self.invalid_amount(fee),
                        True,
                        flags={"two"},
                    )
                else:
                    bad = self.stray(lo, set(union))
                    spec = Spec(
                        "wrong",
                        "invalid",
                        "wrong_stores",
                        lo.retailer,
                        aids,
                        mo,
                        sorted({*cited, bad}),
                        self.invalid_amount(fee),
                        True,
                        flags={"two"},
                    )
                self.add(spec)
                done = True
                break
            if not done:
                raise GenError(f"no pair for {kind}")

    def over_fee(self) -> None:
        r = self.rng
        down = [a for a in self.ags if "fee_down" in a.kinds]
        r.shuffle(down)
        made = 0
        for a in down:
            if made >= 8:
                break
            slots = [m for m in a.eff.months() if self.free(a, m)]
            if not slots:
                continue
            mo = r.choice(slots)
            p = self.prof(a, "pass")
            if p is None:
                continue
            self.take(a, mo, p)
            amount = r.uniform(a.eff.fee * 1.06, max(a.eff.fee * 1.07, a.orig.fee))
            amount = min(amount, a.orig.fee)
            self.add(
                Spec(
                    "over",
                    "partial",
                    "over_fee",
                    a.retailer,
                    [a.aid],
                    mo,
                    self.cite(a),
                    money(amount),
                    flags={"down"},
                )
            )
            made += 1
        if made < 8:
            raise GenError("not enough fee_down over_fee")
        for i in range(28):
            big = i < 2
            a, mo = self.claim("pass", oos=r.random() < 0.15, ties=r.random() < 0.25)
            fee = a.eff.fee
            self.add(
                Spec(
                    "over",
                    "partial",
                    "over_fee",
                    a.retailer,
                    [a.aid],
                    mo,
                    self.cite(a),
                    self.over_amount(fee, big),
                )
            )

    def outside(self) -> None:
        r = self.rng
        # inside the original dates, outside the amended ones
        short = [a for a in self.ags if "dates_short" in a.kinds]
        r.shuffle(short)
        made = 0
        for a in short:
            months = [
                m
                for m in range(a.orig.start, a.orig.end + 1)
                if not (a.eff.start <= m <= a.eff.end) and (a.aid, m) not in self.used
            ]
            if not months or made >= 6:
                continue
            mo = r.choice(months)
            self.reserve_out(a, mo)
            self.add(
                Spec(
                    "outside",
                    "invalid",
                    "outside_dates",
                    a.retailer,
                    [a.aid],
                    mo,
                    self.cite(a),
                    self.invalid_amount(a.eff.fee),
                    True,
                    flags={"orig_inside"},
                )
            )
            made += 1
        if made < 5:
            raise GenError("not enough orig-inside outside_dates")
        cands = [a for a in self.ags if a.eff.end - a.eff.start + 1 <= 9]
        r.shuffle(cands)
        target = 16 - made
        for a in cands:
            if target == 0:
                break
            months = [
                m
                for m in range(12)
                if not (a.eff.start <= m <= a.eff.end)
                and not (a.orig.start <= m <= a.orig.end)
                and (a.aid, m) not in self.used
            ]
            if not months:
                continue
            mo = r.choice(months)
            self.reserve_out(a, mo)
            big = target <= 2
            self.add(
                Spec(
                    "outside",
                    "invalid",
                    "outside_dates",
                    a.retailer,
                    [a.aid],
                    mo,
                    self.cite(a),
                    self.invalid_amount(a.eff.fee, big=big),
                    True,
                    flags={"big"} if big else set(),
                )
            )
            target -= 1
        if target:
            raise GenError("not enough outside_dates")
        # valid reverse decoys: inside only as amended
        ext = [a for a in self.ags if "dates_ext" in a.kinds]
        r.shuffle(ext)
        made = 0
        for a in ext:
            months = [
                m
                for m in a.eff.months()
                if not (a.orig.start <= m <= a.orig.end) and self.free(a, m)
            ]
            if not months or made >= 4:
                continue
            mo = r.choice(months)
            p = self.prof(a, "pass")
            if p is None:
                continue
            self.take(a, mo, p)
            self.add(
                Spec(
                    "decoy_dates",
                    "valid",
                    "",
                    a.retailer,
                    [a.aid],
                    mo,
                    self.cite(a),
                    self.valid_amount(a.eff.fee),
                    True,
                )
            )
            made += 1
        if made < 4:
            raise GenError("not enough date decoys")

    def wrong(self) -> None:
        r = self.rng
        rem = [a for a in self.ags if "stores_remove" in a.kinds]
        r.shuffle(rem)
        made = 0
        for a in rem:
            if made >= 6:
                break
            slots = [m for m in a.eff.months() if self.free(a, m)]
            if not slots:
                continue
            mo = r.choice(slots)
            p = self.prof(a, "pass")
            if p is None:
                continue
            self.take(a, mo, p)
            gone = r.choice(sorted(a.removed))
            cited = self.cite(a, r.randint(0, 2), extra=[gone])
            over = made < 4
            self.add(
                Spec(
                    "wrong",
                    "invalid",
                    "wrong_stores",
                    a.retailer,
                    [a.aid],
                    mo,
                    cited,
                    self.invalid_amount(a.eff.fee, over=over),
                    True,
                    flags={"removed"},
                )
            )
            made += 1
        if made < 6:
            raise GenError("not enough removed-store wrong_stores")
        for i in range(12):
            a, mo = self.claim("pass")
            known = set(a.eff.stores) | set(a.orig.stores)
            bad = self.stray(a, known)
            cited = self.cite(a, r.randint(0, 3), extra=[bad])
            over = i < 4
            big = 4 <= i < 6
            self.add(
                Spec(
                    "wrong",
                    "invalid",
                    "wrong_stores",
                    a.retailer,
                    [a.aid],
                    mo,
                    cited,
                    self.invalid_amount(a.eff.fee, big=big, over=over),
                    True,
                    flags={"big"} if big else set(),
                )
            )
        add = [a for a in self.ags if "stores_add" in a.kinds]
        r.shuffle(add)
        made = 0
        for a in add:
            if made >= 4:
                break
            slots = [m for m in a.eff.months() if self.free(a, m)]
            if not slots:
                continue
            mo = r.choice(slots)
            p = self.prof(a, "pass")
            if p is None:
                continue
            self.take(a, mo, p)
            cited = self.cite(a, r.randint(0, 2), extra=[r.choice(sorted(a.added))])
            self.add(
                Spec(
                    "decoy_store",
                    "valid",
                    "",
                    a.retailer,
                    [a.aid],
                    mo,
                    cited,
                    self.valid_amount(a.eff.fee),
                    True,
                )
            )
            made += 1
        if made < 4:
            raise GenError("not enough store decoys")

    def below(self) -> None:
        r = self.rng
        quota = ["display"] * 5 + ["price_cut"] * 5 + ["shelf_placement"] * 6
        flips_left = 8
        for idx, mech in enumerate(quota):
            can_flip = mech != "shelf_placement" and flips_left > 0
            flip = can_flip
            a, mo = self.claim(
                "fail",
                pred=lambda a, m, mech=mech: a.mechanic == mech,
                flips=flip,
                ties=r.random() < 0.3,
                oos=(not flip) and r.random() < 0.3,
            )
            if flip:
                flips_left -= 1
            big = idx in (3, 11)
            over = idx in (1, 5, 8, 13)
            self.add(
                Spec(
                    "below",
                    "invalid",
                    "below_compliance",
                    a.retailer,
                    [a.aid],
                    mo,
                    self.cite(a),
                    self.invalid_amount(a.eff.fee, big=big, over=over),
                    flags={"big"} if big else set(),
                )
            )
        if flips_left > 0:
            raise GenError("not enough note flips")

    def duplicates(self) -> None:
        r = self.rng
        for i in range(20):
            a, mo = self.claim("pass")
            cited = self.cite(a)
            first = self.add(
                Spec(
                    "dup_first",
                    "valid",
                    "",
                    a.retailer,
                    [a.aid],
                    mo,
                    cited,
                    self.valid_amount(a.eff.fee),
                    True,
                )
            )
            same = i < 4
            big = 4 <= i < 6
            over = 6 <= i < 10
            wrong = 10 <= i < 12
            repeat_cited = cited if r.random() < 0.4 else self.cite(a)
            if wrong:
                repeat_cited = sorted(
                    {
                        *repeat_cited,
                        self.stray(a, set(a.eff.stores) | set(a.orig.stores)),
                    }
                )
            if big:
                amount = self.invalid_amount(a.eff.fee, big=True)
            elif over:
                amount = self.invalid_amount(a.eff.fee, over=True)
            elif r.random() < 0.5:
                amount = self.fix_dup(self.valid_amount(a.eff.fee))
            else:
                amount = self.fix_dup(self.specs[first].amount)
            self.add(
                Spec(
                    "dup",
                    "invalid",
                    "duplicate",
                    a.retailer,
                    [a.aid],
                    mo,
                    repeat_cited,
                    amount,
                    True,
                    dup_of=first,
                    same_date=same,
                    flags={"big"} if big else set(),
                )
            )

    def insufficient(self) -> None:
        for _ in range(10):
            a, mo = self.claim("insuff", pred=lambda a, m: len(a.eff.stores) >= 6)
            self.add(
                Spec(
                    "insuff",
                    "insufficient_evidence",
                    "",
                    a.retailer,
                    [a.aid],
                    mo,
                    self.cite(a),
                    self.valid_amount(a.eff.fee),
                )
            )

    def no_agreement(self) -> None:
        r = self.rng
        for mode in ["nothing"] * 5 + ["unknown"] * 5 + ["other"] * 5:
            for _try in range(500):
                rid = r.choice([x.retailer for x in self.ags])
                mo = r.randrange(12)
                pool = [
                    s for s in self.m.by_retailer[rid] if (s, mo) not in self.occupied
                ]
                if len(pool) < 3:
                    continue
                cited = sorted(r.sample(pool, r.randint(1, 3)))
                other = ""
                if mode == "other":
                    others = [a for a in self.ags if a.retailer != rid]
                    other = r.choice(others).aid
                self.add(
                    Spec(
                        "noagr",
                        "no_agreement",
                        "",
                        rid,
                        [],
                        mo,
                        cited,
                        money(r.uniform(12000, 240000)),
                        naming=mode,
                        other_ref=other,
                    )
                )
                break
            else:
                raise GenError("no free stores for no_agreement")

    def plain_valid(self, total: int) -> None:
        r = self.rng
        need = total - len(self.specs)
        if need < 0:
            raise GenError("too many planted")
        missing_left = 16
        over_left = 22
        for _ in range(need):
            missing = missing_left > 0
            over = over_left > 0 and r.random() < 0.15
            kw = dict(
                missing=missing,
                over=over,
                ties=r.random() < 0.3,
                oos=r.random() < 0.15,
                exact=r.random() < 0.4,
            )
            try:
                a, mo = self.claim(
                    "pass",
                    pred=(lambda a, m: a.mechanic != "shelf_placement")
                    if over
                    else None,
                    **kw,
                )
            except GenError:
                if missing:
                    missing_left = 0
                    a, mo = self.claim(
                        "pass", ties=kw["ties"], oos=kw["oos"], exact=kw["exact"]
                    )
                else:
                    raise
            else:
                if missing:
                    missing_left -= 1
                if over:
                    over_left -= 1
            self.add(
                Spec(
                    "valid",
                    "valid",
                    "",
                    a.retailer,
                    [a.aid],
                    mo,
                    self.cite(a),
                    self.valid_amount(a.eff.fee),
                )
            )
        if missing_left > 0 or over_left > 0:
            raise GenError("plain valid quotas not met")

    # ------------------------------------------------------------- run
    def plan(self) -> list[Spec]:
        self.two_promotions()
        self.over_fee()
        self.outside()
        self.wrong()
        self.below()
        self.duplicates()
        self.insufficient()
        self.no_agreement()
        self.plain_valid(600)
        return self.specs


# ----------------------------------------------------------------- naming and text


def assign_naming(rng: random.Random, specs: list[Spec]) -> None:
    must = [s for s in specs if s.must_name and s.group != "noagr"]
    free = [s for s in specs if not s.must_name and s.group != "noagr"]
    rng.shuffle(free)
    n = len(free)
    n_none = int(n * 0.30)
    n_code = int(n * 0.25)
    n_both = int(n * 0.12)
    for i, s in enumerate(free):
        s.naming = (
            "none"
            if i < n_none
            else "code"
            if i < n_none + n_code
            else "both"
            if i < n_none + n_code + n_both
            else "id"
        )
    for s in must:
        s.naming = rng.choices(["id", "code", "both"], [45, 30, 25])[0]
    for s in specs:
        if s.group == "noagr" and s.naming == "nothing":
            s.naming = "none"


def id_token(rng: random.Random, aid: str, words: list[str]) -> str:
    n = aid[1:]
    form = rng.choice([f"A{n}", f"a{n}", f"A-{n}"])
    word = rng.choice(words)
    return f"{word} {form}".strip()


def code_token(rng: random.Random, code: str, words: list[str]) -> str:
    form = rng.choice([code, code.lower(), f"{code[:3]}-{code[3:]}"])
    word = rng.choice(words)
    return f"{word} {form}".strip()


def reference_text(
    rng: random.Random,
    s: Spec,
    ags: dict[str, Agreement],
    masters: Masters,
    used_codes: set[str],
    n_agreements: int,
) -> str:
    t = load_templates("references")
    parts: list[str] = [rng.choice(t["labels"])]  # type: ignore[arg-type]
    id_words = list(t["id_words"])  # type: ignore[call-overload]
    code_words = list(t["code_words"])  # type: ignore[call-overload]
    naming = s.naming
    if s.group == "noagr":
        if naming == "unknown":
            if rng.random() < 0.5:
                parts.append(
                    id_token(
                        rng, f"A{rng.randint(n_agreements + 10, 989):03d}", id_words
                    )
                )
            else:
                parts.append(code_token(rng, pick_code(rng, used_codes), code_words))
        elif naming == "other":
            other = ags[s.other_ref]
            parts.append(
                id_token(rng, other.aid, id_words)
                if rng.random() < 0.5
                else code_token(rng, other.code, code_words)
            )
    elif naming != "none":
        for aid in s.aids:
            a = ags[aid]
            how = naming
            if len(s.aids) == 2:
                how = rng.choice(["id", "code", "both"])
            if how in ("id", "both"):
                parts.append(id_token(rng, a.aid, id_words))
            if how in ("code", "both"):
                parts.append(code_token(rng, a.code, code_words))
    if s.aids and rng.random() < 0.45:
        mech = ags[s.aids[0]].mechanic
        parts.append(rng.choice(MECHANIC_WORDS[mech]))
    first = month_date(s.month)
    parts.append(
        rng.choice(
            [
                first.strftime("%b-%y"),
                first.strftime("%B %Y"),
                first.strftime("%m/%Y"),
                first.strftime("%Y-%m"),
            ]
        )
    )
    if rng.random() < 0.6:
        shown = rng.sample(s.cited, min(len(s.cited), rng.randint(1, 3)))
        parts.append(f"{rng.choice(t['store_words'])} " + " ".join(shown))  # type: ignore[arg-type]
    clusters = {masters.store_info[x].cluster for x in s.cited}
    if len(clusters) == 1 and rng.random() < 0.2:
        parts.append(next(iter(clusters)))
    if rng.random() < 0.55:
        parts.append(f"{rng.choice(t['invoice_words'])} {s.invoice_id}")  # type: ignore[arg-type]
    if rng.random() < 0.4:
        parts.append(f"{rng.choice(t['amount_words'])} {s.amount}")  # type: ignore[arg-type]
    rest = parts[1:]
    rng.shuffle(rest)
    parts = [parts[0], *rest] if rng.random() < 0.7 else [*rest, parts[0]]
    return " ".join(parts)


def assign_ids_dates_invoices(rng: random.Random, specs: list[Spec]) -> None:
    n = len(specs)
    order = list(range(1, n + 1))
    rng.shuffle(order)
    for s, k in zip(specs, order, strict=True):
        s.deduction_id = f"D{k:04d}"
    for s in specs:
        end = month_end(s.month)
        latest = min(75, (AS_OF - end).days)
        if latest < 1:
            raise GenError("period too late for as_of")
        s.date = end + dt.timedelta(days=rng.randint(1, latest))
    for s in specs:
        if s.dup_of is None:
            continue
        first = specs[s.dup_of]
        assert first.date is not None
        limit = min(month_end(s.month) + dt.timedelta(days=75), AS_OF)
        later = first.date + dt.timedelta(days=rng.randint(1, 30))
        s.date = first.date if s.same_date or later > limit else later
        if s.date == first.date and s.deduction_id < first.deduction_id:
            s.deduction_id, first.deduction_id = first.deduction_id, s.deduction_id
    by_retailer: dict[str, list[Spec]] = {}
    for s in specs:
        by_retailer.setdefault(s.retailer, []).append(s)
    used: set[int] = set()
    for rows in by_retailer.values():
        rows.sort(key=lambda s: (s.date, s.deduction_id))
        i = 0
        while i < len(rows):
            size = rng.randint(1, 4)
            while True:
                num = rng.randint(100000, 999999)
                if num not in used:
                    used.add(num)
                    break
            for s in rows[i : i + size]:
                s.invoice_id = f"INV-{num}"
            i += size

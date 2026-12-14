# Whole chain on noisy references, on a real model (azure:gpt-6.2-sol), 14 Dec 2026

`make eval DATA_DIR=data/out_noisy` on seed 7 with the references mistyped by `python -m research.experiments.noisy_data` (254 of 600 changed; answer key unchanged). The model steps (reference reading, agent) ran. One run per row, so the spread between runs is not measured; the price is $2 in / $10 out per million tokens.

| Run | Right agreement_ids | Planted right (of 120) | Filed automatically and right | Valid filed | Evidence supports filing | Model calls | Cost (USD) | Seconds |
|---|---|---|---|---|---|---|---|---|
| 1 Before any change | 95.5% (558/585) | 104 | 96 | 0 | 96/98 | 293 | 0.99 | 875 |
| 2 + second mistyped name beside a clean one is unclear (`match_deductions` 1.2.0) | 95.7% (560/585) | 105 | 97 | 0 | 98/99 | 296 | 1.01 | 788 |
| 3 + reading prompt: a one-slip name settles it, dates and stores never veto (`read_deduction_references` 1.1.0) | 98.1% (574/585) | 113 | 104 | **2** | 106/108 | 163 | 0.43 | 489 |
| 4 + hold a model or agent pick among several candidates for a person (`apply_finding_rules` 1.1.0) | 97.9% (573/585) | 113 | 102 | 0 | 103/104 | 163 | 0.43 | 496 |

What each change did:

- Run 1 to 2: a name mistyped beside a clean one (`A095` and `a1 02`) no longer matches half of a two-promotion deduction.
- Run 2 to 3: the model had refused 27 single-candidate cases because the candidate's dates or stores did not fit. Those are the outside-dates and wrong-stores deductions, which name their agreement and are judged later by the rules. Model replies rose from 104 to 131 right of 138, the agent saw 4 cases instead of 33, and the cost fell by 57%. The same prompt let the model pick one of several candidates without evidence: 3 wrong picks, 2 of them turned a valid deduction into an automatic filing (D0081, D0251).
- Run 3 to 4: a pick among several candidates is held (exception MATCH_UNCLEAR), as is a duplicate of one. Valid filed is 0 again, and it costs 2 correct filings.

Left over: D0529 lost its promo code to the noise, so it was fitted to the wrong agreement by store and month; the statement says planted wrong-stores deductions always name their agreement, so this is an artifact of the noise. D0155 is filed as a duplicate of D0529 for the same reason. All 15 planted no-agreement deductions stayed unmatched.

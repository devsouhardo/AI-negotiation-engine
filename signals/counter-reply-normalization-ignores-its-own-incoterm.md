---
kind: signal
category: observation
frequency: 1
sources: [issue-291, "#588"]
domain: [negotiation-copilot]
status: actioned
---

`apps/api/app/jobs/classify_reply.py`'s `normalize_reply_price` lands a
supplier reply's counter price using the negotiation's *reference* quote
line's own tax/freight/incoterm facts (`tax_included`, `tax_rate`,
`freight_amount`, `discount_amount`, `discount_pct`, `incoterm or
reference.incoterm`) -- it never looks at the incoterm the reply itself
states (`ReplyClassification.incoterm`, extracted by the model) except as a
fallback when the reference has none.

Concretely: the seed's Meridian reference quote for gloves is EXW at
0.550000, tax_included=true, tax_rate=0.20, freight_amount=30 (over a
1000-unit case), landing at 0.488333 (0.550000/1.20 + 30/1000). A supplier
reply quoting "0.468 per unit, DAP Newark" -- DAP means freight is already
in the quoted price -- still gets the reference's EXW freight added on top
of the same 20% tax-inclusive treatment: 0.468/1.20 + 30/1000 = 0.420000.
Whether reusing the reference's tax convention for an un-itemized reply is
the intended fallback, or the incoterm should suppress re-adding freight
when it changes to something that already includes delivery, is a real
question for whoever owns this rule -- I did not change it (issue #291's
worker owns e2e/, not app/rules or app/jobs/classify_reply.py).

Found building #291's e2e journey: the issue's own Do section illustrates
"0.52 - 0.468 on 120,000 = 6,240" for this exact walk, but the real,
deterministic seeded output is 200: the normalization behavior above produces
an agreed price of 0.420, while the current annual-volume query finds only
2,000 units in genuinely linked invoice observations, so `(0.52 - 0.420) *
2,000 = 200`. Issue #467 tracks the separate seed/data-contract gap needed to
restore the intended 120,000-unit volume. The journey asserts the verified
current result and documents both known gaps rather than asserting the mock's
illustrative arithmetic.

## Timeline
2026-09-22 | #291's journey e2e spec hit this while proving the supplier-counter-to-agreed-savings step; verified the exact arithmetic against quote_line's stored tax_rate/freight_amount, left the real number in the spec, filed this for the rule's owner to confirm intent.
2026-09-22 | Same bug blocked the final realized-savings step too: `app/services/realization.py`'s `apply()` requires an invoice's normalized price within 0.5% of the event's `agreed_price` (0.420, the landed figure classify_reply computed), so invoicing at the supplier's nominal 0.468 routed to review instead of realizing. Confirmed by reading `apply()`'s tolerance check and `app/rules/normalize.py`'s exclusive-tax/no-freight path for the invoice fixture (0.468 in, 0.468 out, no adjustment) -- not a second bug, the same one surfacing twice. Changed the invoice fixture to invoice at 0.420 to exercise the real match/apply path; did not touch realization.py or classify_reply.py (out of #291's ownership).
2026-09-22 | Re-ran the journey on a clean database and corrected the documented savings result from 12,000 to 200. The agreed price remains 0.420; the clean seeded event uses 2,000 genuinely linked units, while #467 tracks restoring the intended 120,000 source-backed volume.
2026-10-06 | dogfood loop: still live on main (2850040). The reply incoterm now wins over the reference, but `freight_amount`, `tax_included` and `tax_rate` are still the reference's and `_freight_per_unit` adds freight for any incoterm, so the DAP counter still lands at 0.420. Filed #588 (P1, false saving).
2026-10-07 | #588: normalize drops freight for C- and D-terms; a reply lands with its own tax treatment (new `ReplyClassification.tax_included`, unstated is `tax_unknown`), never the reference's tax or discount. Journey counter now says "plus tax", lands at 0.468, invoice at 0.468 realizes.

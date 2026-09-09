# Glossary

The meaning the code uses. When a word here and a variable name disagree, fix the code.

| Term | Meaning |
|---|---|
| Tenant | One customer. A Better Auth organization. Every scoped row carries `tenant_id`. |
| Buyer, Admin | The two roles. Buyers review, draft, send and approve medium risk; admins also edit policy and settings and approve high risk. |
| Supplier | A vendor row. `do_not_cite` (default true) excludes its prices from messages to other suppliers. |
| Canonical item | Our internal item, with a base unit. Every supplier line maps to one before any comparison. |
| Item pack | A named pack (box, case) with `units_per_pack`; usable only when `confirmed` by a human. |
| Catalog item | A supplier's SKU or description linked to a canonical item with a match confidence. |
| Price observation | Append-only record of a price seen in an invoice, PO, quote, catalog or CSV, with unit, pack, tax, currency, freight, incoterm, site and date. |
| Normalization | Pure function turning a quoted price into a landed unit price ex tax in the base currency, or `Unresolved(reasons)`. |
| Landed unit price | Ex-tax unit price plus allocated freight and discounts, in base currency. |
| Comparable, Blocked | Result of the blocking rules: unresolved pack, tax, FX, tier, material incoterm difference, site mismatch or a 10x unexplained ratio blocks. |
| Confidence | `verified` (may recommend), `probable` (review required), `unverified` (no savings shown). |
| Baseline | The price we currently pay, chosen by rules (latest normalized invoice at the same site, then PO, then catalog). |
| Opportunity | A detected saving with kind, confidence, evidence chain and, only when not unverified, an identified savings figure. |
| Evidence | A row pointing at exactly one source row (observation, quote line, invoice line, contract constraint, chunk) plus a quoted span. |
| Evidence firewall | Verifies every claim in a message against evidence rows, recalculates derived numbers, applies policy and confidentiality, blocks otherwise. |
| Claim | A statement in a draft with a referenced evidence id and the number it uses. |
| Policy | Tenant limits: max concession, minimum supplier score, spend threshold, terms cap, commitments. Applied by code, never seen by the model. |
| Risk tier | low, medium, high, critical; decides who approves. |
| Negotiation states | INITIATED, TARGET_SET, ASK_DRAFTED, WAITING_APPROVAL, SENT, SUPPLIER_RESPONSE, ACCEPT, COUNTER, REJECT, CLOSED. |
| Typed send tool | `app/tools/send.py`, the only code path that sends to a supplier. |
| Autonomy level | 0 copilot, 1 draft (human sends), 2 bounded execution, 3 bounded negotiation (gated), 4 selective (not in this release). |
| Savings stages | identified, asked, agreed, realized; separate amounts, never summed. Realized is written only by the realization matcher from a later invoice or PO. |
| Review item | Anything the system refused to guess about, with a typed kind and a typed resolution. |
| Agent run, agent action | One model call, and each tool it asked for with whether it was allowed. |
| Cassette | A recorded model response replayed in tests. |
| Gate | A production gate from plan section 16, proven by a marked test listed in `docs/GATES.md`. |

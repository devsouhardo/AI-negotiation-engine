---
kind: signal
category: friction
frequency: 4
sources: ["#270", "PR #507 (ReviewTable.tsx)", "PR #429 (ApprovalsTable.tsx)", "#589"]
domain: [issue-runner]
status: triaged
---

Three separate web components each duplicate their own `subject_type -> href` switch for
review/approval/activity rows (`ReviewTable.tsx`'s `sourceHref`, `ApprovalsTable.tsx`'s
`subjectHref`, and the new `overview/NeedsYou.tsx`/`RecentActivity.tsx`'s `reviewHref`/
`runHref`, found while reviewing #270). All three copy the same incomplete, partly wrong
mapping:

- `case "document": return /documents/${id}` is wrong for every caller: the real route is
  `/documents/${id}/map` (`documents.$id.map.tsx`); there is no bare `/documents/$id` route.
  Confirmed by reading the route file directly, not assumed.
- `case "negotiation_message"` (used by `ApprovalsTable.tsx`'s `subjectHref` and
  `RecentActivity.tsx`'s `runHref`) resolves to `/negotiations/${subject_id}`, but
  `subject_id` for this subject type is a `NegotiationMessage.id`
  (`app/services/approvals.py::request`: `subject_id=message.id`), not a `Negotiation.id` --
  and `/negotiations/$id` fetches by `negotiation_id`
  (`GET /negotiations/{negotiation_id}`). Every approval/activity row of this subject type
  links to a negotiation detail page keyed by the wrong id.
- `case "item_pack"` resolves to `/items/${id}` (the canonical-item detail route), but an
  `item_pack` review row's `subject_id` is an `ItemPack.id`, not a `CanonicalItem.id`
  (`app/jobs/normalize.py::_route_unresolved`, the `pack_unconfirmed` branch) -- wrong entity
  id passed to that route.
- Real `ReviewItem.subject_type` values actually produced anywhere in the backend
  (`grep -rn "route_to_review(" apps/api/app`) are: `document`, `negotiation_message`,
  `savings_event`, `contract_constraint`, `canonical_item`, `item_pack`, `quote_line`. Of
  these, `savings_event`, `contract_constraint` and `quote_line` have no case at all and fall
  through to the generic `default: /${subject_type}/${subject_id}`, which is not a real route
  for any of them. The switch statements instead handle `item`, `opportunity` and bare
  `negotiation` subject types, none of which `route_to_review` ever actually produces.

Every one of these was reused, not introduced, by #270's worker -- correctly, per this
repo's "reuse existing components/patterns" convention -- so #270 did not fix or expand
scope on it. Worth a dedicated follow-up issue against whichever epic owns
`ReviewTable.tsx`/`ApprovalsTable.tsx` (review queue / approvals screens): centralize the
three duplicated switches into one shared helper (`lib/subjectLinks.ts` or similar) fixed
against the *real* subject_type set above, rather than fixing the same bug three times in
three components as more screens copy the pattern forward.

## Timeline
2026-09-27 | Found and verified while independently reviewing #270's overview dashboard PR (coordinator review, issue-runner loop run dispatching #270/#508 via codex workers). Not fixed in #270's PR: out of its stated ownership (`apps/web/src/components/overview/**` only), and fixing only the new copy would make it inconsistent with the two already-merged, unchanged copies. Filed here instead per this loop's own "adjacent work becomes a new issue, not a bigger PR" rule.
2026-10-06 | dogfood loop, real browser as the buyer: every Overview "Needs you" review row and every Recent AI activity row opens "Page not found" (`/documents/<id>`), the approval row opens "Not found" (`/negotiations/<message id>`). Four copies of the switch now (NeedsYou has two). Filed #589.

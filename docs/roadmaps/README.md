# Execution roadmaps: jabir02 and Sou-hardo

Working docs for the two developers taking the dependency chain to #291 (issues #202 to #291, the
Opportunity Engine through Negotiation Copilot through Savings Ledger through e2e). Not part of
the issue spec itself (`plan/issues.yaml` and `plan/issues/` remain the source of record) — these
are per-developer execution order with the cross-person handoff points made explicit, so both
devs can work concurrently without either one idling on a closed door.

- [`jabir02.md`](jabir02.md) — 19 issues
- [`sou-hardo.md`](sou-hardo.md) — 19 issues

Each doc lists only that developer's own issues, grouped into layers (a layer is unlockable once
every issue in the layer above it is closed), with each issue's blockers marked as: already
closed (pre-existing prerequisite, nothing to wait for), yours (an earlier issue in your own
list), or the other developer's (you cannot start until they close it, in which is the number to
ping them about).

## Assignment logic

- Short, single-owner chains (AI provider #202→#203; comparison/normalization #229→#230→#231→#233)
  stay with one developer to avoid handoff overhead on tightly coupled work.
- The long negotiation and savings spine (epics E12/E13, #248 through #291) alternates owners at
  nearly every layer, so the two developers hand off to each other instead of one blocking on the
  other for ten-plus sequential issues.
- Web screens generally go to whoever did not just build the backend endpoint they render, so the
  backend developer can move to the next issue while the other builds UI concurrently.
- #291 (final e2e issue) is Sou-hardo's; the three already-closed prerequisites outside this chain
  (#197, #209, #286) are also Sou-hardo's prior work.

## Layer map

| Layer | jabir02 | Sou-hardo |
|---|---|---|
| 0 | #202, #229, #251 | #215, #217, #235, #248 |
| 1 | #203, #230 | #219, #249 |
| 2 | #231, #257 | #250 |
| 3 | #233 | #236, #255 |
| 4 | #238, #240, #262 | #234, #237 |
| 5 | #242 | #241 |
| 6 | #246, #252 | #243 |
| 7 | #258 | #253 |
| 8 | #259 | #254 |
| 9 | #264 | #256 |
| 10 | #265 | #261 |
| 11 | — | #266 |
| 12 | #269 | — |
| 13 | — | #291 |

## Sync points (where you're waiting on the other person)

Ping the other developer the moment you close one of these — it directly unblocks one of their
issues.

**jabir02 closes → unblocks Sou-hardo:**

| jabir02 closes | unblocks |
|---|---|
| #231 | #236 |
| #251 | #255 |
| #233 | #234 |
| #229, #230 | #237 |
| #238, #240 | #241 |
| #242 | #243, #254 |
| #203, #252 | #253 |
| #252, #258, #259 | #261 |
| #262, #269 | #291 |

**Sou-hardo closes → unblocks jabir02:**

| Sou-hardo closes | unblocks |
|---|---|
| #219 | #257 |
| #235 | #238, #242 |
| #236 | #240, #262 (via #255) |
| #241, #249 | #252 |
| #241 | #246 |
| #255 | #262 |
| #266 | #269 |
| #234, #246 | #291 |

Both `jabir02.md` and `sou-hardo.md` repeat the relevant half of this inline under the issue that
is waiting, so you don't need to cross-reference this table while working — only when you hit a
"waiting on the other dev" line and want to know why.

## Working an issue (unchanged from `CLAUDE.md`)

1. Read the issue, its epic, and every blocked-by issue on GitHub before starting.
2. Tests first: write the named tests from the issue body, watch them fail, then implement.
3. `make check` and the issue's Verify commands must pass; run `/verify` for anything with a screen.
4. One PR per issue, title equals the issue title, body has problem / fix / Verify output / `Closes #n`.
5. If you find adjacent work, file it as a new sub-issue of the same epic — don't fold it into this PR.

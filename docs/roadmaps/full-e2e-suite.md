# Roadmap: full e2e suite green

25 open issues stand between today's CI (only `flows/journey.spec.ts` required) and `e2e/README.md`'s
definition of done: "no fixme remains and every spec passes," wired into CI as a required check, with
`docs/GATES.md` closing the project. Not part of the issue spec itself (`plan/issues.yaml` and
`plan/issues/` remain the source of record) — this is execution order and a 3-way split so
Sou-hardo, EhsanulHaqueSiam and jabir02 can work concurrently without idling on a closed door.

## Dependency levels (the chained part)

A level is unlockable once every issue in the level above it is closed. Everything inside one level
is mutually independent and can run in parallel.

| Level | Issues | What unlocks it |
|---|---|---|
| 1 | #205, #207, #260, #268, #272, #276, #277, #279, #292, #476, #477 | nothing (start immediately) |
| 2 | #210 (needs #205+#207), #263 (needs #260), #271 (needs #268), #273 (needs #272), #275 (needs #272), #293 (needs #292) | level 1 |
| 3 | #225, #224, #244 (all need #210) | #210 |
| 4 | #274 (needs #225+#224), #247 (needs #244) | level 3 |
| 5 | #478 (needs #247, #263, #271, #273) | #247 (level 4) and three level-2 screens |
| 6 | #479 (needs #247, #263, #271, #273, #276, #293, #476, #477, #478) | almost everything above |
| 7 | #294 (needs #274, #275, #276, #277, #279, #292, #293, #260, #479) | #479 plus the security suite |

Seven levels is the floor: #205/#207 → #210 → #244 → #247 → #478 → #479 → #294 is a genuine seven-deep
serial chain. No amount of parallelism shortens it; only who is on it and whether they context-switch
does.

## Critical path (the part that decides total wall-clock time)

```
#205/#207 ─┬─→ #210 ─→ #244 ─→ #247 ─┐
           │                          ├─→ #478 ─→ #479 ─→ #294
#260 ─→ #263 ────────────────────────┤            ↑
#268 ─→ #271 ────────────────────────┤            │
#272 ─→ #273 ────────────────────────┘            │
#276, #277, #279, #260, #274, #275, #292, #293 ────┘
```

`#210` is the only true fan-out point: once it closes, `#224`, `#225` and `#244` become startable by
three different people at once instead of one person doing them back to back — that is the single
biggest available speedup, so it drives the assignment below (one dev keeps the #210→#244→#247 spine
with zero handoffs; the other two grab #224 and #225 the moment #210 lands).

## Assignment

25 issues, split 9 / 8 / 8, keeping short single-owner chains with one person (no handoff overhead)
and fanning independent level-1/level-3 work across all three.

| Developer | Issues | Count |
|---|---|---|
| **Sou-hardo** | #292, #205, #207, #210, #244, #247, #293, #479, #294 | 9 |
| **EhsanulHaqueSiam** | #260, #268, #272, #263, #271, #273, #275, #225 | 8 |
| **jabir02** | #276, #277, #279, #476, #477, #224, #274, #478 | 8 |

### Assignment logic

- The #205/#207 → #210 → #244 → #247 spine stays with **Sou-hardo** end to end: it is the deepest
  serial chain in the graph, and one person carrying it means no cross-dev wait between its steps.
- The moment Sou-hardo closes #210, **EhsanulHaqueSiam** and **jabir02** each pick up one of the two
  now-independent follow-ons (#225 and #224) in parallel instead of one person doing both serially —
  this is the one place splitting a fan-out saves real time.
- **EhsanulHaqueSiam** owns the three independent screen pairs (#260→#263, #268→#271, #272→#273) plus
  #272's other child #275; all self-contained, no cross-dev wait inside this block.
- **jabir02** owns the security/hardening leaves (#276, #277, #279) and the two untracked-gap cleanup
  issues with no blockers (#476, #477) as early, parallel filler while waiting on #210.
- **Sou-hardo** owns both closing/integration issues (#479, #294) since they aggregate output from
  all three tracks anyway and Sou-hardo is already the deepest into the pipeline side of the graph.

## Per-developer working order

### Sou-hardo (9)
1. `#292`, `#205`, `#207` — independent, any order, start now
2. `#210` — needs #205 + #207 (yours)
3. `#293` — needs #292 (yours); can run any time after step 1, independent of #210
4. `#244` — needs #210 (yours)
5. `#247` — needs #244 (yours)
6. `#479` — needs #247 (yours) + EhsanulHaqueSiam's #263/#271/#273 + jabir02's #276/#476/#477/#478
7. `#294` — needs #479 (yours) + EhsanulHaqueSiam's #260/#275 + jabir02's #274/#276/#277/#279

### EhsanulHaqueSiam (8)
1. `#260`, `#268`, `#272` — independent, any order, start now
2. `#263` — needs #260 (yours)
3. `#271` — needs #268 (yours)
4. `#273`, `#275` — need #272 (yours)
5. `#225` — needs Sou-hardo's `#210`. **Waiting-on-Sou-hardo point**: pick up nothing here idle, all
   of steps 1-4 are already available to fill the wait.

### jabir02 (8)
1. `#276`, `#277`, `#279`, `#476`, `#477` — independent, any order, start now
2. `#224` — needs Sou-hardo's `#210`. **Waiting-on-Sou-hardo point**: step 1's five issues cover the
   wait.
3. `#274` — needs your own `#224` + EhsanulHaqueSiam's `#225`
4. `#478` — needs Sou-hardo's `#247` + EhsanulHaqueSiam's `#263`/`#271`/`#273`

## Sync points (ping the moment you close one of these)

**Sou-hardo closes → unblocks:**

| Closes | Unblocks |
|---|---|
| #210 | EhsanulHaqueSiam's #225, jabir02's #224 |
| #247 | jabir02's #478 |

**EhsanulHaqueSiam closes → unblocks:**

| Closes | Unblocks |
|---|---|
| #260 | Sou-hardo's #294 |
| #263, #271, #273 | jabir02's #478; Sou-hardo's #479 |
| #275 | Sou-hardo's #294 |
| #225 | jabir02's #274 |

**jabir02 closes → unblocks:**

| Closes | Unblocks |
|---|---|
| #276, #277, #279 | Sou-hardo's #294 |
| #274 | Sou-hardo's #294 |
| #476, #477, #478 | Sou-hardo's #479 |

## Working an issue (unchanged from `CLAUDE.md`)

1. Read the issue, its epic, and every blocked-by issue on GitHub before starting.
2. Tests first: write the named tests from the issue body, watch them fail, then implement.
3. `make check` and the issue's Verify commands must pass; run `/verify` for anything with a screen.
4. One PR per issue, title equals the issue title, body has problem / fix / Verify output / `Closes #n`.
5. If you find adjacent work, file it as a new sub-issue of the same epic, don't fold it into this PR.
6. Never close an issue unless every requirement in its body is met and every one of its tests passes.

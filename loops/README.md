# loops

Each subfolder is one loop: a thread of work with a charter, a cadence, and optional metrics. A loop folder holds only its `README.md` (live state) and optional machinery (`metrics/*.jsonl`, collectors). It links to artifacts in `signals/` and `docs/`; it never contains them. To-dos live inline in `## Backlog` until they earn a `task` kind (see `ARCHITECTURE.md`).

Do not create loops by hand; run the `new-loop` skill. It scaffolds the README from the template below, test-runs the loop once, and records the run.

## Loop README template

```markdown
---
kind: domain
domain: <loop-name>
status: active | paused | archived
goal: <one line: the outcome this loop drives>
cadence: <manual | daily | weekly | cron expression>
---

# <loop-name>: <short tagline>

<2 to 4 lines: what this loop does, what it consumes, what it produces.>

## Current focus
<The single most important thing this loop is working on right now.>

## Backlog
- [ ] <work item; link [[signal-slug]] or [[doc-slug]] or #issue>
- [ ] <next thing>

## Evidence & analysis
[[doc-slug]] · [[doc-slug]]

## Metrics
`metrics/`: <which numbers and the deterministic collector that writes them (TBD is fine)>.

## Timeline
YYYY-MM-DD | <run or source>: <what happened this run>
```

A loop's `## Timeline` is its run log: one terse dated line per run. Rich detail lives in the artifacts it links.

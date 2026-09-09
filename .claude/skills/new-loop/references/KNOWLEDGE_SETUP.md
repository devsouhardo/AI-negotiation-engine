# Knowledge-base bootstrap for APRON (read only when the substrate is missing)

Step 1 of `new-loop` reads this only when the substrate is not set up. One-time and idempotent: create what is missing, never overwrite. The model is `ARCHITECTURE.md` beside this file (also installed at `loops/ARCHITECTURE.md`).

Paths differ from the generic plugin on purpose: this repo already uses `docs/` as its engineering system of record, so loops live in `loops/` (not `domains/`), evidence in `signals/`, and knowledge docs join `docs/` with `kind: doc` frontmatter and a row in `docs/index.md`.

## Procedure (repo root)

1. `loops/ARCHITECTURE.md`: if absent, copy `references/ARCHITECTURE.md` verbatim.
2. `LOG.md`: if absent, copy `references/LOG.md` verbatim.
3. `loops/README.md` and `signals/README.md`: if absent, write them from the blocks below (they are the schemas).
4. `CLAUDE.md`: if it has no "Knowledge base" section, append the block below. Do not touch the rest.
5. `docs/index.md`: if it has no row for knowledge docs, add `| \`kind: doc\` files | Analyses, decisions and learnings produced by loops, frontmatter per \`loops/ARCHITECTURE.md\` | loops |`.
6. Do not pre-create `tasks/` or any other kind; kinds are earned (see `ARCHITECTURE.md`).

## `signals/README.md`

````markdown
# signals: evidence

One file per signal: feedback, an idea, friction, or an observation worth remembering. Signals are deduped and frequency-counted: when the same thing shows up again, add a Timeline entry to the existing file and bump `frequency` instead of creating a new one.

This README is the schema. The model is `loops/ARCHITECTURE.md`.

## Frontmatter

```yaml
---
kind: signal
category: feedback | idea | friction | observation
frequency: 1
sources: []          # links, issue numbers, Sentry ids, review item ids
domain: []           # which loop(s) this feeds
status: open | triaged | actioned | closed
---
```

## Body

A short statement of the signal (what, and why it matters), then an append-only `## Timeline`:

```
## Timeline
2026-09-16 | review queue on staging: pack_unresolved for the third supplier this week
```

`frequency` equals the number of Timeline entries. Link related artifacts with `[[slug]]`.

## Naming

`<short-kebab-slug>.md`.
````

## `loops/README.md`

````markdown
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
````

## `CLAUDE.md`: Knowledge-base section (append if missing)

````markdown
## Knowledge base (model: `loops/ARCHITECTURE.md`)
Artifacts are global, foldered by kind: `signals/` (feedback, ideas, friction, observations; deduped, frequency-counted) and `docs/` (durable knowledge with `kind: doc` frontmatter beside the engineering docs). Committed work starts as a backlog line in the owning loop's README; promote to a `task` kind only once that outgrows the README. `domain:` is a frontmatter field (a list), never a folder. Loops (`loops/*/`) are agent workstreams whose README holds the loop's state: goal, current focus, backlog, a `## Timeline`, and links to its artifacts. Each folder's README is its schema.

Reuse before creating: start with `signal` and `doc`; add a kind only when it has its own status machine, queryable fields and body shape. Add a loop only for a separable workstream with its own cadence (run `/new-loop`); otherwise tag an existing one.

`LOG.md`: global feed; append one entry right before the commit or PR that ships a run (`## YYYY-MM-DD · title · #tags`, then `What:` and `Refs:`). Detail goes in each artifact's `## Timeline`.

Kinds (now): signal, doc. Loops (now): none yet; run `/new-loop` to create the first.
````

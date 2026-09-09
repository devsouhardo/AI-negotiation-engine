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

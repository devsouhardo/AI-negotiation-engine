---
name: new-loop
description: Spin up a new loop (a recurring workstream the agent owns) for APRON: bootstrap the knowledge-base substrate if missing, gather the loop's charter, scaffold loops/<name>/README.md, then do ONE real test run and record it in the loop's Timeline and LOG.md. Use when someone says "set up a new loop", "create a loop", "start a beat or workstream", or names a recurring job they want an agent to own (issue runner for an epic, doc gardening, pilot metrics, dependency audit).
user_invocable: true
---

# new-loop (APRON, project-level)

A **loop** is a recurring thread of work an agent owns: a charter, a cadence, and the artifacts it produces. This skill creates one, proves it works with a single real run, and leaves behind `loops/<name>/README.md` as the loop's live state. Project-level copy of the `new-loop` plugin skill, adapted to this repo's layout; `references/` holds the model it instantiates.

## Where things live in this repo

| Thing | Path | Note |
|---|---|---|
| Loops (domains) | `loops/<name>/README.md` | the loop's live state; `loops/README.md` is the schema |
| Signals (evidence) | `signals/<slug>.md` | feedback, ideas, friction, observations; deduped and frequency-counted |
| Durable knowledge | `docs/` | the existing engineering system of record; a knowledge doc gets `kind: doc` frontmatter and lives beside the engineering docs, listed in `docs/index.md` |
| Global feed | `LOG.md` | one entry per shipped run |
| The model | `loops/ARCHITECTURE.md` | read once |

## When to use
A new separable workstream with its own cadence: "an issue-runner loop for epic E10", "a weekly doc-gardening loop", "a pilot-metrics loop", "a dependency-audit loop". Not for a one-off task; that is a backlog line in an existing loop or a GitHub issue.

## Inputs to gather (ask only what is missing)
1. **name**: kebab-case folder under `loops/`.
2. **goal**: one line, the outcome the loop drives.
3. **cadence**: `manual`, `daily`, `weekly`, or a cron expression. Default `manual`.
4. **what it does**: what it consumes (GitHub issues with the `ready` label, `signals/`, staging metrics, the review queue, Sentry) and produces (PRs via `/verify`, signals, docs, a report).
5. **tools and data**: skills and credentials it needs (`dev-local`, `verify`, `e2e`, `gh`, Doppler config). Never inline secrets; point at `docs/integrations/doppler.md`.

If the request is specific, infer all five and confirm them in the summary.

## Procedure

### 1. Bootstrap the substrate (one time, idempotent)
Check for `loops/ARCHITECTURE.md`, `loops/README.md`, `signals/README.md`, `LOG.md`, and a "Knowledge base" section in `CLAUDE.md`. All present: go to step 2. Anything missing: follow `references/KNOWLEDGE_SETUP.md`, which creates only what is missing and never overwrites.

### 2. Scaffold the loop README
Create `loops/<name>/README.md` from the template in `loops/README.md`, filled with the inputs: frontmatter (`kind: domain`, `domain`, `status: active`, `goal`, `cadence`), a two to four line description, `## Current focus`, `## Backlog` (inline to-dos; they stay here until they earn a `task` kind), `## Evidence & analysis`, `## Metrics` when relevant, and an empty `## Timeline`. If `loops/<name>/` exists, stop and ask whether to update it.

### 3. Do ONE real test run
Run the loop once at small scale with real tools and data. Examples for this repo:
- An **issue-runner** loop: pick one `ready` issue in its epic, create a git worktree off `main`, work it tests-first per the issue body, run `/verify`, open the PR, remove the worktree. Do not touch `main` directly.
- A **doc-gardening** loop: diff `docs/` against the code it describes, open one fix-up PR.
- A **pilot-metrics** loop: read the four savings stages from staging, write one signal if something moved.
- A **triage** loop: read the open review queue on staging, file one signal per recurring cause.

If a credential is missing, do the furthest-reachable dry run and note the gap. Producing an artifact is optional; only create a signal or doc if the run genuinely produced one.

Two required outputs regardless:
- Append one dated line to the loop README's `## Timeline`: `YYYY-MM-DD | test run: <what you did and found, or "nothing actionable yet">`.
- Append one entry to `LOG.md`:
  ```
  ## YYYY-MM-DD · <loop-name> loop created + first run · #ops
  What: <one line: what the loop is and what the first run did or found>.
  Refs: loops/<name>/README.md (new)[, any artifact created].
  ```

### 4. Report back
The charter (five inputs), what the test run did or found, artifacts created or "none", missing tools or credentials, and how to run it again (cadence and entry point).

## Rules for loops that ship code in this repo
- One issue per run, in a git worktree (`git worktree add ../apron-<name>-<issue> -b <branch> main`); copy nothing secret (Doppler provides env); read `CLAUDE.md` and the issue's epic first.
- Tests first per the issue, `make check`, `/verify` before the PR, PR title equals the issue title, `Closes #n`, no attribution lines. Remove the worktree after the PR is pushed; `git worktree list` must show no strays at the end of a run.
- Knowledge-base updates (loop README, `LOG.md`, signals) are written by the orchestrator, not inside the worktree.
- Never run two loops that need the local stack at the same time on one machine; use `crabbox-setup` for isolated boxes when loops run in parallel.

## Notes
- Do not gold-plate the scaffold; the README accretes through its Timeline.
- One loop equals one separable workstream. If the request is part of an existing loop, add a backlog line there instead.

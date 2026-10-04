# APRON documentation index

The root `CLAUDE.md` is the map. These are the system of record, one topic per file. Keep them current in the same PR that changes the behaviour they describe.

| Document | What it holds | Owner issue |
|---|---|---|
| `ENGINEERING.md` | Stack, repository layout, conventions, env vars, TDD rule, definition of done | living |
| `ARCHITECTURE.md` | The four layers, request paths, where the model is and is not allowed | expanded by issue 142 |
| `e2e-flows.md` | Every user flow, its actor, steps, assertions and spec | living |
| `testing.md` | Test types and locations, fixtures, cassettes, golden sets, gate marker, how CI runs them | living |
| `glossary.md` | Domain vocabulary with the exact meaning the code uses | living |
| `solution-plan-v1.0.txt` | The product plan this repository implements (8 Sep 2026) | fixed |
| `solution-plan-overview.html` | Visual explainer of the plan, published at https://ss.iosrank.lol/procurement-negotiator-plan | living |
| `product-mock.html` | Clickable mock of every screen with the Harbor Fresh Foods dataset, published at https://ss.iosrank.lol/procurement-negotiator-app | reference |
| `runbooks/` | Operational procedures, each executed once by someone other than its author | issue 140 |
| `roadmaps/` | Per-developer execution order for the #202-#291 chain and the full e2e suite (`full-e2e-suite.md`), with cross-person sync points | living |
| `security/` | Subprocessor register, data flows, retention, DPA and NDA templates | issue 025 |
| `integrations/` | Better Auth, Nylas, Gmail, Doppler setup notes and verification status logs | issues 014, 026 |
| `onboarding/` | Customer intake checklist | issue 022 |
| `adr/` | Architecture decision records | issue 142 |
| `reports/` | Dated measurement reports (load tests: `load-<date>.md`, scripts in `infra/load/`) | issue 278 |
| `GATES.md` | Production gates mapped to proving tests | issue 146 |
| `kind: doc` files | Analyses, decisions and learnings produced by loops, frontmatter per `loops/ARCHITECTURE.md` | loops |
| `../plan/README.md` | How the issue spec and GitHub sync work | living |

## Doc hygiene

- A doc that describes code must change in the PR that changes the code. Reviewers check this.
- Prefer a table or a list over prose. No em dashes.
- When code exists, index it with `codebase-memory-mcp` so agents trace callers and data flow from a graph instead of grepping; add the setup note here when it is done.

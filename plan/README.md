# Issue plan

GitHub issues for `ledgercross-team/APRON` are generated from this directory. Edit here, then sync; never edit an issue's title or body by hand.

- `issues.yaml`: milestones P1 to P8, labels, 19 epics, 146 issues with lane, milestone, priority and hard blockers.
- `issues/<id>.md`: the body of each issue and epic, written as a complete prompt (goal, context, deliverables, do, don't, tests first, verify, done when). See `WRITING_GUIDE.md` for the template and the quality bar.
- `build_issues.py`: creates or patches everything on GitHub. Idempotent through `issue_map.json` (spec id to issue number). Sets the epic as parent (sub-issues) and every blocker as a "blocked by" dependency. GitHub has no API for "relates to"; those links are references in the body.

```
uv run --with pyyaml python plan/build_issues.py --dry-run     # show what would change
uv run --with pyyaml python plan/build_issues.py --only-pass2  # patch titles, bodies, parents, blockers for existing issues
uv run --with pyyaml python plan/build_issues.py               # also create anything new
```

Rules for changes:

- Add an issue by appending to `issues.yaml` with a new id and a body file, then run the script; numbers are assigned by GitHub and recorded in the map.
- Never renumber ids. Never delete an entry that has a number; close the issue on GitHub with a reason instead.
- Cross-reference other issues in bodies only as `{{#id}}`.
- No em dashes, no model ids, no secrets in bodies.

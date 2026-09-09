# Flow specs

One spec per user flow, named after the screen or capability it proves. Each spec is the contract for the issue that builds the screen; the issue removes the `test.fixme` when the screen exists and the spec passes on the seeded stack.

Rules for every flow spec:

- Loads a saved session (`buyer` or `admin` fixture); never signs in.
- Drives the real UI or real endpoints; never bypasses through the database.
- Asserts client, server and product: what the screen shows, what the API returns for the same record, and the business outcome (a state, a stage, a number from the mock).
- Uses `allow(status, path)` for deliberate negative cases only, with a comment saying why.
- Uses `unique()` for anything it creates so reruns do not collide.
- Selectors: roles, labels, text, or a `data-testid` the screen issue adds. No CSS paths.

The full catalog of flows, steps and assertions is in `docs/e2e-flows.md`.

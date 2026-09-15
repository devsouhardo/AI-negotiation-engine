#!/usr/bin/env python3
"""Set NAME=VALUE lines in a Dokploy compose environment without touching the rest.

Dokploy's compose.update replaces the whole env text, and that text is where the
Doppler vault references (${{vault.apron.NAME}}) live, so the deploy pipeline must
merge, never overwrite. Usage:

    dokploy_env.py <composeId> NAME=VALUE [NAME=VALUE ...]

Reads DOKPLOY_URL and DOKPLOY_TOKEN from the environment. Prints the previous
value of each name as `NAME previous=<value>` (empty when the line did not exist).
"""

# ruff: noqa: T201, S310, PLR2004 -- command-line tool: prints are its output, the URL is operator-set

from __future__ import annotations

import json
import os
import sys
import urllib.parse
import urllib.request


def merge(env: str, updates: dict[str, str]) -> tuple[str, dict[str, str]]:
    """Return env with each name replaced or appended, plus the previous values."""

    previous = {name: "" for name in updates}
    lines: list[str] = []
    seen: set[str] = set()
    for line in env.splitlines():
        name, sep, value = line.partition("=")
        if sep and name in updates and not line.startswith("#"):
            if name not in seen:
                previous[name] = value
                lines.append(f"{name}={updates[name]}")
                seen.add(name)
            continue
        lines.append(line)
    for name, value in updates.items():
        if name not in seen:
            lines.append(f"{name}={value}")
    return "\n".join(lines), previous


def _request(path: str, body: dict[str, str] | None = None) -> dict[str, object]:
    base = os.environ["DOKPLOY_URL"].rstrip("/")
    request = urllib.request.Request(
        f"{base}/api/{path}",
        data=json.dumps(body).encode() if body is not None else None,
        headers={"x-api-key": os.environ["DOKPLOY_TOKEN"], "content-type": "application/json"},
        method="POST" if body is not None else "GET",
    )
    with urllib.request.urlopen(request) as response:
        raw = response.read()
    return json.loads(raw) if raw else {}


def main(argv: list[str]) -> int:
    if len(argv) < 3 or any("=" not in pair for pair in argv[2:]):
        print(__doc__, file=sys.stderr)
        return 2
    compose_id = argv[1]
    updates = dict(pair.split("=", 1) for pair in argv[2:])
    query = urllib.parse.urlencode({"composeId": compose_id})
    current = str(_request(f"compose.one?{query}").get("env") or "")
    merged, previous = merge(current, updates)
    for name, value in previous.items():
        print(f"{name} previous={value}")
    _request("compose.update", {"composeId": compose_id, "env": merged})
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))

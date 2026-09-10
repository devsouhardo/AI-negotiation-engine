#!/usr/bin/env bash

set -euo pipefail

script_dir=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
web_root=$(cd -- "$script_dir/.." && pwd)
api_root=$(cd -- "$web_root/../api" && pwd)
output="$web_root/src/api/types.ts"

generate_types() {
  local destination=$1
  mkdir -p "$(dirname -- "$destination")"
  (
    cd "$api_root"
    uv run python scripts/export_openapi.py
  ) | (
    cd "$web_root"
    pnpm exec openapi-typescript --output "$destination"
  )

  local with_header
  with_header=$(mktemp)
  {
    printf '%s\n\n' '// generated, do not edit'
    cat "$destination"
  } >"$with_header"
  mv "$with_header" "$destination"
  pnpm exec prettier --write "$destination" >/dev/null
}

if [[ "${1:-}" == "--check" ]]; then
  temporary_output=$(mktemp "${TMPDIR:-/tmp}/apron-api-types.XXXXXX.ts")
  trap 'rm -f "$temporary_output"' EXIT
  generate_types "$temporary_output"
  if ! diff -q "$temporary_output" "$output" >/dev/null; then
    echo "API types are stale, run pnpm gen:api"
    exit 1
  fi
  exit 0
fi

if [[ $# -gt 0 ]]; then
  echo "Usage: $0 [--check]" >&2
  exit 2
fi

generate_types "$output"

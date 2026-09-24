"""Load a deterministic development dataset into one APRON tenant."""

import argparse
import asyncio
import sys
from pathlib import Path

api_root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(api_root))

from app.seed.harbor_fresh import SeedRefused, seed_tenant  # noqa: E402


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Seed the Harbor Fresh Foods dataset")
    parser.add_argument("--tenant", required=True, help="tenant slug to seed")
    parser.add_argument(
        "--reset",
        action="store_true",
        help="remove seeded rows, and the rows a run built on them, before loading",
    )
    parser.add_argument(
        "--empty",
        action="store_true",
        help="only provision the tenant for the auth organization with this slug",
    )
    return parser


def main() -> int:
    args = _parser().parse_args()
    try:
        result = asyncio.run(seed_tenant(args.tenant, reset=args.reset, empty=args.empty))
    except SeedRefused as exc:
        print(str(exc), file=sys.stderr)
        return 2
    if result.changed and args.empty:
        print(f"provisioned empty tenant {args.tenant}")
    elif result.changed:
        print(f"seeded Harbor Fresh Foods into tenant {args.tenant}")
    else:
        print("no changes")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

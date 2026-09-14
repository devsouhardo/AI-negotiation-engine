"""Check relative links in Markdown files."""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path
from urllib.parse import unquote, urlsplit

_INLINE_LINK = re.compile(r"(?<!!)(?:\[[^\]\n]*\])\(\s*(<[^>\n]*>|[^)\s]+)")
_REFERENCE_LINK = re.compile(r"(?m)^\s*\[[^\]\n]+\]:\s*(<[^>\n]*>|[^\s]+)")


def _markdown_files(inputs: list[str]) -> tuple[list[Path], list[str]]:
    """Expand input files and directories into a stable, de-duplicated list."""

    files: set[Path] = set()
    errors: list[str] = []
    for value in inputs:
        path = Path(value)
        if path.is_dir():
            files.update(item for item in path.rglob("*.md") if item.is_file())
        elif path.is_file() and path.suffix.lower() == ".md":
            files.add(path)
        elif not path.exists():
            errors.append(f"input does not exist: {path}")
        else:
            errors.append(f"input is not a Markdown file or directory: {path}")
    return sorted(files, key=str), errors


def _destination(raw: str) -> str | None:
    """Return a local path destination, ignoring external and anchor links."""

    destination = raw.strip()
    if destination.startswith("<") and destination.endswith(">"):
        destination = destination[1:-1]
    if not destination or destination.startswith("/"):
        return None
    parsed = urlsplit(destination)
    if parsed.scheme or parsed.netloc or not parsed.path:
        return None
    return unquote(parsed.path)


def _links(text: str) -> list[tuple[int, str]]:
    """Extract inline and reference-definition Markdown destinations."""

    found: list[tuple[int, str]] = []
    for pattern in (_INLINE_LINK, _REFERENCE_LINK):
        for match in pattern.finditer(text):
            found.append((text.count("\n", 0, match.start()) + 1, match.group(1)))
    return found


def check(inputs: list[str]) -> tuple[list[str], list[str]]:
    """Return broken-link messages and input errors."""

    files, input_errors = _markdown_files(inputs)
    broken = list(input_errors)
    for source in files:
        try:
            content = source.read_text(encoding="utf-8")
        except OSError as error:
            broken.append(f"{source}: could not read file: {error}")
            continue
        for line, raw in _links(content):
            target = _destination(raw)
            if target is None:
                continue
            resolved = (source.parent / target).resolve()
            if not resolved.exists():
                broken.append(f"{source}:{line}: {raw} -> {resolved}")
    return broken, [str(path) for path in files]


def main(argv: list[str] | None = None) -> int:
    """Run the Markdown link check and report every broken relative link."""

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("paths", nargs="+", help="Markdown files or directories to scan")
    args = parser.parse_args(argv)

    broken, _ = check(args.paths)
    if broken:
        print(f"{len(broken)} broken links", file=sys.stderr)
        for item in broken:
            print(item, file=sys.stderr)
        return 1
    print("0 broken links")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

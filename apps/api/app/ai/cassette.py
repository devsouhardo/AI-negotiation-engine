"""Deterministic record/replay storage for model calls."""

import hashlib
import json
from collections.abc import Mapping
from pathlib import Path

from app.ai.errors import CassetteMissing


def _json_value(value: object) -> object:
    if hasattr(value, "model_dump"):
        return value.model_dump(mode="json")
    if isinstance(value, Mapping):
        return {str(key): _json_value(nested) for key, nested in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_value(item) for item in value]
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    return str(value)


def request_key(request: Mapping[str, object]) -> str:
    """Hash a canonical rendered request for cassette identity."""

    rendered = json.dumps(_json_value(request), sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(rendered.encode("utf-8")).hexdigest()


class CassetteStore:
    """Read and write one cassette per prompt and case."""

    def __init__(self, root: Path, mode: str) -> None:
        if mode not in {"record", "replay", "off"}:
            raise ValueError(f"unsupported cassette mode: {mode}")
        self.root = root
        self.mode = mode

    def path_for(self, prompt_name: str, case: str) -> Path:
        safe_prompt = prompt_name.replace("/", "_").replace("\\", "_")
        safe_case = case.replace("/", "_").replace("\\", "_")
        return self.root / safe_prompt / f"{safe_case}.json"

    def load(
        self,
        prompt_name: str,
        case: str,
        request: Mapping[str, object],
    ) -> dict[str, object]:
        path = self.path_for(prompt_name, case)
        if not path.is_file():
            raise CassetteMissing(f"cassette not found: {path}")
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as error:
            raise CassetteMissing(f"cassette unreadable: {path}") from error
        if not isinstance(payload, dict) or payload.get("request_hash") != request_key(request):
            raise CassetteMissing(f"cassette does not match rendered request: {path}")
        return {str(key): value for key, value in payload.items()}

    def save(
        self,
        prompt_name: str,
        case: str,
        request: Mapping[str, object],
        response: Mapping[str, object],
    ) -> None:
        path = self.path_for(prompt_name, case)
        path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "model": "<redacted>",
            "request_hash": request_key(request),
            "request": _json_value(request),
            "response": _json_value(response),
        }
        path.write_text(
            json.dumps(payload, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )


__all__ = ["CassetteStore", "request_key"]

"""Deterministic record/replay storage for model calls."""

import hashlib
import json
import re
from collections.abc import Mapping
from copy import deepcopy
from pathlib import Path

from app.ai.errors import CassetteMissing

_EVIDENCE_UUID = re.compile(
    r"\bE-[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b",
    re.IGNORECASE,
)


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


def _canonicalize_evidence_ids(value: object) -> tuple[object, list[str]]:
    """Replace request-local evidence UUIDs with stable positional tokens."""

    evidence_ids: list[str] = []
    positions: dict[str, int] = {}

    def visit(nested: object) -> object:
        if isinstance(nested, Mapping):
            return {
                str(key): visit(item)
                for key, item in sorted(nested.items(), key=lambda pair: str(pair[0]))
            }
        if isinstance(nested, (list, tuple)):
            return [visit(item) for item in nested]
        if not isinstance(nested, str):
            return nested

        def replace(match: re.Match[str]) -> str:
            evidence_id = match.group(0)
            lookup = evidence_id.lower()
            position = positions.get(lookup)
            if position is None:
                position = len(evidence_ids)
                positions[lookup] = position
                evidence_ids.append(evidence_id)
            return f"E-<evidence-{position}>"

        return _EVIDENCE_UUID.sub(replace, nested)

    return visit(_json_value(value)), evidence_ids


def _remap_evidence_ids(value: object, replacements: Mapping[str, str]) -> object:
    if isinstance(value, Mapping):
        return {str(key): _remap_evidence_ids(item, replacements) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_remap_evidence_ids(item, replacements) for item in value]
    if not isinstance(value, str):
        return value
    return _EVIDENCE_UUID.sub(
        lambda match: replacements.get(match.group(0).lower(), match.group(0)),
        value,
    )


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
        hash_ = request_key(request)
        if path.is_file():
            payload = self._read(path)
            if payload is not None and payload.get("request_hash") == hash_:
                return payload
        # A caller (e.g. a fresh uuid7 per message) can key cassette lookup on
        # an id that never repeats between runs. Fall back to matching any
        # cassette in this prompt's directory by its recorded request hash,
        # so a cassette recorded once still replays for a differently-named
        # case whose rendered request is identical.
        fallback = self._find_by_hash(prompt_name, hash_)
        if fallback is not None:
            return fallback
        if prompt_name == "draft_ask":
            shaped = self._find_by_request_shape(prompt_name, request)
            if shaped is not None:
                return shaped
        raise CassetteMissing(f"cassette not found: {path}")

    def _read(self, path: Path) -> dict[str, object] | None:
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return None
        if not isinstance(payload, dict):
            return None
        return {str(key): value for key, value in payload.items()}

    def _find_by_hash(self, prompt_name: str, hash_: str) -> dict[str, object] | None:
        directory = self.root / prompt_name.replace("/", "_").replace("\\", "_")
        if not directory.is_dir():
            return None
        for candidate in sorted(directory.glob("*.json")):
            payload = self._read(candidate)
            if payload is not None and payload.get("request_hash") == hash_:
                return payload
        return None

    def _find_by_request_shape(
        self,
        prompt_name: str,
        request: Mapping[str, object],
    ) -> dict[str, object] | None:
        """Replay a request whose only differences are fresh evidence UUIDs.

        Seeded evidence rows use UUIDv7, so a clean database changes both the
        rendered prompt and the model's returned ``evidence_id`` even though
        every substantive input is identical. Shape matching stays confined
        to cassette replay and rewrites the recorded response to the current
        request ids before schema validation.
        """

        current_shape, current_ids = _canonicalize_evidence_ids(request)
        if not current_ids:
            return None
        directory = self.root / prompt_name.replace("/", "_").replace("\\", "_")
        if not directory.is_dir():
            return None
        for candidate in sorted(directory.glob("*.json")):
            payload = self._read(candidate)
            if payload is None:
                continue
            recorded_request = payload.get("request")
            if not isinstance(recorded_request, Mapping):
                continue
            recorded_shape, recorded_ids = _canonicalize_evidence_ids(recorded_request)
            if recorded_shape != current_shape or len(recorded_ids) != len(current_ids):
                continue
            replacements = {
                recorded.lower(): current
                for recorded, current in zip(recorded_ids, current_ids, strict=True)
            }
            adapted = deepcopy(payload)
            adapted["request_hash"] = request_key(request)
            adapted["request"] = _json_value(request)
            adapted["response"] = _remap_evidence_ids(adapted.get("response"), replacements)
            return adapted
        return None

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

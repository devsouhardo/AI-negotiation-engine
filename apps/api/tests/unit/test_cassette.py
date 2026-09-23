"""CassetteStore.load: exact-case hit, hash-fallback hit, and the still-missing case."""

from pathlib import Path
from uuid import uuid4

import pytest
from app.ai.cassette import CassetteStore
from app.ai.errors import CassetteMissing


def _store(tmp_path: Path) -> CassetteStore:
    return CassetteStore(tmp_path, "replay")


def test_load_by_exact_case(tmp_path: Path) -> None:
    store = _store(tmp_path)
    store.save("draft_ask", "known-case", {"a": 1}, {"body": "hi"})

    loaded = store.load("draft_ask", "known-case", {"a": 1})

    assert loaded["response"] == {"body": "hi"}


def test_load_falls_back_to_matching_request_hash(tmp_path: Path) -> None:
    """A caller keying lookup on a fresh id per call still replays a cassette

    recorded under a different, descriptive case name, as long as the
    rendered request is identical.
    """

    store = _store(tmp_path)
    store.save("draft_ask", "meridian_dap_newark_net45", {"a": 1}, {"body": "hi"})

    loaded = store.load("draft_ask", str(uuid4()), {"a": 1})

    assert loaded["response"] == {"body": "hi"}


def test_load_remaps_dynamic_evidence_ids_for_matching_request_shape(tmp_path: Path) -> None:
    """Fresh seed evidence UUIDs do not make an otherwise identical replay miss."""

    recorded_id = "01a0c86f-3ac3-7364-a28c-305d2af7c577"
    current_id = "01a0c8a8-6cdb-726e-a277-f0d5fe75bbe0"
    recorded_request = {
        "parts": [
            f"[E-{recorded_id}] supplier quoted unit price: 0.550000 USD per unit",
            f"[E-{recorded_id}] Nitrile gloves: 0.550000 USD per each",
        ]
    }
    current_request = {
        "parts": [
            f"[E-{current_id}] supplier quoted unit price: 0.550000 USD per unit",
            f"[E-{current_id}] Nitrile gloves: 0.550000 USD per each",
        ]
    }
    store = _store(tmp_path)
    store.save(
        "draft_ask",
        "recorded-case",
        recorded_request,
        {
            "parsed": {
                "claims": [
                    {
                        "evidence_id": f"E-{recorded_id}",
                        "text": "landed unit price",
                    }
                ]
            }
        },
    )

    loaded = store.load("draft_ask", str(uuid4()), current_request)

    assert loaded["request"] == current_request
    assert loaded["response"] == {
        "parsed": {
            "claims": [
                {
                    "evidence_id": f"E-{current_id}",
                    "text": "landed unit price",
                }
            ]
        }
    }
    with pytest.raises(CassetteMissing):
        store.load(
            "draft_ask",
            str(uuid4()),
            {
                "parts": [
                    f"[E-{current_id}] supplier quoted unit price: 0.560000 USD per unit",
                    f"[E-{current_id}] Nitrile gloves: 0.550000 USD per each",
                ]
            },
        )


def test_load_raises_when_neither_case_nor_hash_matches(tmp_path: Path) -> None:
    store = _store(tmp_path)
    store.save("draft_ask", "known-case", {"a": 1}, {"body": "hi"})

    with pytest.raises(CassetteMissing):
        store.load("draft_ask", "some-other-case", {"a": 2})

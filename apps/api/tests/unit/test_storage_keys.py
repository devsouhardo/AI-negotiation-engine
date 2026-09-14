from uuid import UUID

from app.integrations.storage import build_storage_key


def test_key_is_tenant_prefixed() -> None:
    tenant_id = UUID("00000000-0000-0000-0000-000000000001")

    key = build_storage_key(tenant_id, "quote.pdf")

    assert key.startswith(f"t/{tenant_id}/doc/")


def test_key_strips_path_and_control_chars() -> None:
    tenant_id = UUID("00000000-0000-0000-0000-000000000001")

    key = build_storage_key(tenant_id, "../../etc/passwd\x00.pdf")

    assert key.endswith("etc_passwd.pdf")
    prefix, filename = key.rsplit("/", 1)
    assert prefix.count("/") == 3
    assert "/" not in filename

"""Purchase-order payload hashing tests."""

from app.services.purchase_orders import po_hash


def test_hash_stable_across_key_order() -> None:
    first = {"po_number": "PO-1", "supplier_id": "supplier", "lines": []}
    second = {"lines": [], "supplier_id": "supplier", "po_number": "PO-1"}

    assert po_hash(first) == po_hash(second)


def test_hash_changes_on_price_change() -> None:
    first = {"po_number": "PO-1", "lines": [{"unit_price": "1.00"}]}
    second = {"po_number": "PO-1", "lines": [{"unit_price": "1.01"}]}

    assert po_hash(first) != po_hash(second)

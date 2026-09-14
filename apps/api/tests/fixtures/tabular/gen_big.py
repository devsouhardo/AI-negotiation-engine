"""Generate a large NetSuite-shaped CSV fixture for the streaming memory test."""

from pathlib import Path

HEADER = "PO Number,Date,Vendor,Item,Description,Qty,Rate,Amount,Currency,Tax"
DEFAULT_ROWS = 50_000


def generate(path: Path, row_count: int = DEFAULT_ROWS) -> None:
    """Write ``row_count`` data rows plus a header to ``path``."""

    with path.open("w", encoding="utf-8") as handle:
        handle.write(HEADER + "\n")
        for i in range(1, row_count + 1):
            day = (i % 28) + 1
            rate = 10 + (i % 90)
            qty = 1 + (i % 20)
            handle.write(
                f"PO-{i:06d},2026-08-{day:02d},Vendor {i % 500},Item {i % 200},"
                f"Bulk line item {i},{qty},{rate}.00,{rate * qty}.00,USD,0.00\n"
            )


if __name__ == "__main__":
    generate(Path(__file__).parent / "big_50k.csv")

"""Document tabular-column preview schemas."""

from pydantic import BaseModel, ConfigDict

from app.integrations.tabular import Row


class DocumentColumnsRead(BaseModel):
    """Detected tabular columns, a bounded preview of parsed rows, and the data row count."""

    model_config = ConfigDict(extra="forbid")

    columns: list[str]
    sample: list[Row]
    row_count: int


__all__ = ["DocumentColumnsRead"]

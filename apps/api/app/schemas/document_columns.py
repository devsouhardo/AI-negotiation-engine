"""Document tabular-column preview schemas."""

from pydantic import BaseModel, ConfigDict

from app.integrations.tabular import Row


class DocumentColumnsRead(BaseModel):
    """Detected tabular columns and a bounded preview of parsed rows."""

    model_config = ConfigDict(extra="forbid")

    columns: list[str]
    sample: list[Row]


__all__ = ["DocumentColumnsRead"]

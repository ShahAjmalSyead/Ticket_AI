from datetime import datetime
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, StringConstraints


class NoteCreate(BaseModel):
    text: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)]
    # Sent by the workflow. Sending the same key twice adds the note once.
    idempotency_key: Annotated[str | None, Field(default=None, max_length=100)] = None
    run_id: Annotated[str | None, Field(default=None, max_length=32)] = None


class NoteResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    ticket_id: int
    text: str
    run_id: str | None
    author_id: int | None
    created_at: datetime

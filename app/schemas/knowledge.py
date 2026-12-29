from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict

DocumentType = Literal["FAQ", "Troubleshooting", "Policy", "Product Doc", "Resolved Ticket"]
DocumentCategory = Literal["Technical", "Billing", "Account", "General"]


class KnowledgeDocumentResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    title: str
    filename: str
    document_type: DocumentType
    category: DocumentCategory
    chunk_count: int
    created_at: datetime
    updated_at: datetime | None = None

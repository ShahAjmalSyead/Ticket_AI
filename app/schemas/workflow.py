from typing import Literal

from pydantic import BaseModel


class WorkflowDecisionRequest(BaseModel):
    decision: Literal["approve", "reject"]

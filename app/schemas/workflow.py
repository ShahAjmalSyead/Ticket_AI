from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, StringConstraints, model_validator


class WorkflowDecisionRequest(BaseModel):
    decision: Literal["approve", "reject", "request_changes"]
    # Why. Needed when asking for changes, because the AI follows it.
    note: Annotated[str, StringConstraints(strip_whitespace=True, max_length=1000)] | None = None
    # The version of the plan the reviewer read. If a newer one exists, the decision is refused.
    plan_version: int | None = None

    @model_validator(mode="after")
    def changes_need_a_note(self):
        if self.decision == "request_changes" and not self.note:
            raise ValueError("Say what should change")
        return self


class MCPTool(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    name: str
    purpose: str
    role: str
    read_only: bool
    requires_approval: bool
    retryable: bool


class MCPHealth(BaseModel):
    status: Literal["ok", "problem"]
    connected: bool  # the MCP server answered and accepted our token
    support_system: bool  # the MCP server could read from the support system with its own account
    missing_tools: list[str]
    latency_ms: float
    error: str | None  # a code, for example "unavailable"

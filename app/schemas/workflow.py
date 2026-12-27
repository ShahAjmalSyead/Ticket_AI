from typing import Annotated, Literal

from pydantic import BaseModel, StringConstraints, model_validator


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

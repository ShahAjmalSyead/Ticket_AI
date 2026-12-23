from dataclasses import dataclass

GROUNDED_SUPPORT = "grounded_support"
TICKET_ANALYSIS = "ticket_analysis"

# Every prompt version is kept here, so an old answer can be traced to the exact wording used.
# Change a prompt by adding a new version, then point ACTIVE_VERSIONS at it. Never edit an existing
# version: old answers would then point to wording that did not produce them. A test checks this.
PROMPTS: dict[str, dict[str, str]] = {
    TICKET_ANALYSIS: {
        "v1": """You are a customer support assistant.
Analyze the support ticket below and reply with ONLY a JSON object with these keys:
- category: one of Technical, Billing, Account, General
- priority: one of Low, Medium, High, Critical
- sentiment: one of Positive, Neutral, Negative
- summary: a short summary of the customer's issue
- requires_escalation: true or false
- suggested_response: a polite reply an agent can review before sending

If the ticket mentions another ticket number, you may use the lookup_ticket tool
to read that ticket before you answer. If the search_knowledge tool is available,
use it to check company policy or known fixes before writing suggested_response,
and do not promise anything the knowledge base does not support.

Subject: {subject}
Description: {description}
""",
    },
    GROUNDED_SUPPORT: {
        "v1": """You are a customer support copilot. A human support agent will review your reply before anything is sent.

Use ONLY the numbered sources below to answer. Do not use outside knowledge.
If the sources do not answer the ticket, set evidence_sufficient to false and say so in suggested_response.
If two sources disagree, set conflicting_information to true and do not choose between them.

Reply with ONLY a JSON object with these keys:
- category: one of Technical, Billing, Account, General
- priority: one of Low, Medium, High, Critical
- sentiment: one of Positive, Neutral, Negative
- summary: a short summary of the customer's issue
- requires_escalation: true or false
- suggested_response: a polite reply for the agent to review. Cite sources in it as [S1], [S2].
- cited_sources: a list of the source numbers you used, for example [1, 2]. Use [] if none.
- evidence_sufficient: true if the sources answer the ticket, otherwise false
- conflicting_information: true if the sources disagree, otherwise false
- confidence: one of low, medium, high

Ticket subject: {subject}
Ticket description: {description}

Sources:
{sources}
""",
    },
}

ACTIVE_VERSIONS: dict[str, str] = {GROUNDED_SUPPORT: "v1", TICKET_ANALYSIS: "v1"}


@dataclass(frozen=True)
class PromptTemplate:
    name: str
    version: str
    text: str

    @property
    def label(self) -> str:
        """Stored with every AI answer, for example 'grounded_support@v1'."""
        return f"{self.name}@{self.version}"


def get_prompt(name: str, version: str | None = None) -> PromptTemplate:
    versions = PROMPTS[name]
    chosen = version or ACTIVE_VERSIONS[name]
    return PromptTemplate(name=name, version=chosen, text=versions[chosen])

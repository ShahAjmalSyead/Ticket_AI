import json
import logging

from google import genai
from pydantic import ValidationError

from app.core.exceptions import AIProviderError
from app.integrations.base import AIProvider, TicketAnalysis

logger = logging.getLogger(__name__)

PROMPT_TEMPLATE = """You are a customer support assistant.
Analyze the support ticket below and reply with ONLY a JSON object with these keys:
- category: one of Technical, Billing, Account, General
- priority: one of Low, Medium, High, Critical
- sentiment: one of Positive, Neutral, Negative
- summary: a short summary of the customer's issue
- requires_escalation: true or false
- suggested_response: a polite reply an agent can review before sending

Subject: {subject}
Description: {description}
"""


class GeminiProvider(AIProvider):
    def __init__(self, api_key: str, model: str):
        self.client = genai.Client(api_key=api_key)
        self.model = model

    def analyze_ticket(self, subject: str, description: str) -> TicketAnalysis:
        prompt = PROMPT_TEMPLATE.format(subject=subject, description=description)

        try:
            response = self.client.models.generate_content(
                model=self.model,
                contents=prompt,
                config={"response_mime_type": "application/json"},
            )
        except Exception as exc:
            # The real reason goes to the server terminal, so developers can see it.
            # The API user gets only the generic message, so nothing sensitive leaks.
            logger.error("Gemini request failed: %s: %s", type(exc).__name__, exc)
            raise AIProviderError("Gemini request failed") from exc

        try:
            data = json.loads(response.text or "")
            return TicketAnalysis.model_validate(data)
        except (json.JSONDecodeError, ValidationError, TypeError) as exc:
            raise AIProviderError("Gemini returned an invalid response") from exc

import json
import logging

import httpx

from app.core.exceptions import AIProviderError
from app.integrations.base import AIProvider, ChatMessage, ProviderTurn, ToolCall, ToolSpec

logger = logging.getLogger(__name__)

OPENAI_CHAT_URL = "https://api.openai.com/v1/chat/completions"


class OpenAIProvider(AIProvider):
    name = "openai"

    def __init__(
        self,
        api_key: str,
        model: str,
        http_client: httpx.Client | None = None,
        timeout_seconds: float = 30.0,
    ):
        self._api_key = api_key  # private, so it is never printed by mistake
        self.model = model
        self.http = http_client or httpx.Client(timeout=timeout_seconds)

    def chat(self, messages: list[ChatMessage], tools: list[ToolSpec]) -> ProviderTurn:
        payload: dict = {
            "model": self.model,
            "messages": [_to_message(message) for message in messages],
        }
        if tools:
            payload["tools"] = [
                {
                    "type": "function",
                    "function": {
                        "name": tool.name,
                        "description": tool.description,
                        "parameters": tool.parameters,
                    },
                }
                for tool in tools
            ]

        try:
            response = self.http.post(
                OPENAI_CHAT_URL,
                json=payload,
                headers={"Authorization": f"Bearer {self._api_key}"},
            )
            response.raise_for_status()
            data = response.json()
        except (httpx.HTTPError, ValueError) as exc:
            logger.error("OpenAI request failed: %s: %s", type(exc).__name__, exc)
            raise AIProviderError("OpenAI request failed") from exc

        return _to_turn(data)


def _to_message(message: ChatMessage) -> dict:
    if message.role == "user":
        return {"role": "user", "content": message.content}

    if message.role == "assistant":
        result: dict = {"role": "assistant", "content": message.content or None}
        if message.tool_calls:
            result["tool_calls"] = [
                {
                    "id": call.id,
                    "type": "function",
                    "function": {"name": call.name, "arguments": json.dumps(call.arguments)},
                }
                for call in message.tool_calls
            ]
        return result

    return {"role": "tool", "tool_call_id": message.tool_call_id, "content": message.content}


def _to_turn(data: dict) -> ProviderTurn:
    try:
        reply = data["choices"][0]["message"]
        tool_calls = [
            ToolCall(
                name=item["function"]["name"],
                arguments=json.loads(item["function"]["arguments"] or "{}"),
                id=item.get("id"),
            )
            for item in reply.get("tool_calls") or []
        ]
        usage = data.get("usage") or {}
        return ProviderTurn(
            text=reply.get("content"),
            tool_calls=tool_calls,
            input_tokens=usage.get("prompt_tokens"),
            output_tokens=usage.get("completion_tokens"),
        )
    except (KeyError, IndexError, TypeError, ValueError, AttributeError) as exc:
        raise AIProviderError("OpenAI returned an invalid response") from exc

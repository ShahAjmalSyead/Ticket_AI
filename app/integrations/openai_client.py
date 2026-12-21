import json
import logging
import re

import httpx

from app.core.exceptions import AIProviderError
from app.integrations.base import AIProvider, ChatMessage, ProviderTurn, ToolCall, ToolSpec
from app.integrations.errors import request_error

logger = logging.getLogger(__name__)

OPENAI_BASE_URL = "https://api.openai.com/v1"
# OpenAI lists its "pro" models here too, but they do not work with chat completions.
_RESPONSES_ONLY = re.compile(r"^(gpt|o)[\w.-]*-pro\b")


class OpenAIProvider(AIProvider):
    """OpenAI, and every service that offers the same chat completions API at another address."""

    name = "openai"
    label = "OpenAI"

    def __init__(
        self,
        api_key: str,
        model: str,
        http_client: httpx.Client | None = None,
        timeout_seconds: float = 30.0,
        base_url: str | None = None,
    ):
        self._api_key = api_key  # private, so it is never printed by mistake
        self.model = model
        self.base_url = base_url or OPENAI_BASE_URL
        self.url = f"{self.base_url}/chat/completions"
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
            response = self._send("POST", self.url, json=payload)
            if tools and response.status_code == 400 and "reasoning_effort" in response.text:
                # Some reasoning models only call functions on this API with reasoning turned off.
                response = self._send("POST", self.url, json={**payload, "reasoning_effort": "none"})
            response.raise_for_status()
            data = response.json()
        except (httpx.HTTPError, httpx.InvalidURL, ValueError) as exc:
            raise self._error(exc, self.model) from exc

        return _to_turn(data, self.label)

    def list_models(self) -> list[str]:
        try:
            response = self._send("GET", f"{self.base_url}/models")
            response.raise_for_status()
            models = sorted(response.json()["data"], key=lambda m: m.get("created") or 0, reverse=True)
            return [m["id"] for m in models if not _RESPONSES_ONLY.search(m["id"])]
        except (httpx.HTTPError, httpx.InvalidURL, ValueError, KeyError, TypeError, AttributeError) as exc:
            raise self._error(exc, "the model list") from exc

    def _send(self, method: str, url: str, **options) -> httpx.Response:
        # Local servers may need no key.
        headers = {"Authorization": f"Bearer {self._api_key}"} if self._api_key else {}
        return self.http.request(method, url, headers=headers, **options)

    def _error(self, exc: Exception, model: str) -> AIProviderError:
        # Log the error type and status only: the message could echo part of the key.
        failed = exc.response if isinstance(exc, httpx.HTTPStatusError) else None
        status = failed.status_code if failed is not None else None
        details = failed.text if failed is not None else ""
        logger.error("%s request failed: %s (status %s)", self.label, type(exc).__name__, status)
        return request_error(self.label, model, exc, status, details)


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


def _to_turn(data: dict, label: str) -> ProviderTurn:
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
        raise AIProviderError(f"{label} returned an invalid response") from exc

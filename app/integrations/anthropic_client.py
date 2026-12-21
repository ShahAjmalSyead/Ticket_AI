import logging
from typing import Any

import anthropic

from app.core.exceptions import AIProviderError
from app.integrations.base import AIProvider, ChatMessage, ProviderTurn, ToolCall, ToolSpec
from app.integrations.errors import request_error

logger = logging.getLogger(__name__)

# Enough room for a JSON analysis plus the model's own thinking.
MAX_OUTPUT_TOKENS = 16000
# If Claude declines a request for policy reasons, the API retries it on a suitable
# fallback model inside the same call.
FALLBACK_BETA = "server-side-fallback-2026-07-01"


class AnthropicProvider(AIProvider):
    """Claude through the official Anthropic SDK."""

    name = "anthropic"
    label = "Anthropic"

    def __init__(
        self,
        api_key: str,
        model: str,
        client: Any = None,
        timeout_seconds: float = 30.0,
        base_url: str | None = None,
    ):
        self.model = model
        self.official = base_url is None
        # max_retries=0: ResilientProvider already does retries and fallback, so the SDK
        # must not retry a second time underneath it.
        self.client = client or anthropic.Anthropic(
            api_key=api_key,
            base_url=base_url.removesuffix("/v1") if base_url else None,  # the SDK adds /v1 itself
            timeout=timeout_seconds,
            max_retries=0,
        )

    def chat(self, messages: list[ChatMessage], tools: list[ToolSpec]) -> ProviderTurn:
        request: dict = {
            "model": self.model,
            "max_tokens": MAX_OUTPUT_TOKENS,
            "messages": _to_messages(messages),
        }
        if self.official:  # other services that copy this API do not know the beta feature
            request |= {"betas": [FALLBACK_BETA], "fallbacks": "default"}
        if tools:
            request["tools"] = [
                {"name": tool.name, "description": tool.description, "input_schema": tool.parameters}
                for tool in tools
            ]

        try:
            api = self.client.beta.messages if self.official else self.client.messages
            response = api.create(**request)
        except anthropic.APIError as exc:
            raise self._error(exc, self.model) from exc

        return _to_turn(response, self.label)

    def list_models(self) -> list[str]:
        try:
            return [model.id for model in self.client.models.list(limit=100).data]
        except anthropic.APIError as exc:
            raise self._error(exc, "the model list") from exc

    def _error(self, exc: Exception, model: str) -> AIProviderError:
        # Log the error type and status only: the message could echo request content.
        status = getattr(exc, "status_code", None)
        logger.error("%s request failed: %s (status %s)", self.label, type(exc).__name__, status)
        return request_error(self.label, model, exc, status, str(exc))


def _to_messages(messages: list[ChatMessage]) -> list[dict]:
    """Translate our messages into Anthropic's format.

    Tool results go back as tool_result blocks inside a user message, and results for
    one assistant turn must all sit in the same user message.
    """
    result: list[dict] = []
    for message in messages:
        if message.role == "user":
            result.append({"role": "user", "content": message.content})

        elif message.role == "assistant":
            if message.provider_data is not None:
                # Send Claude's own reply back unchanged (it may hold thinking blocks
                # the API needs to see again).
                content = message.provider_data
            else:
                content = []
                if message.content:
                    content.append({"type": "text", "text": message.content})
                content.extend(
                    {"type": "tool_use", "id": call.id, "name": call.name, "input": call.arguments}
                    for call in message.tool_calls
                )
            result.append({"role": "assistant", "content": content})

        else:  # tool result
            block = {
                "type": "tool_result",
                "tool_use_id": message.tool_call_id,
                "content": message.content,
            }
            previous = result[-1] if result else None
            if (
                previous
                and previous["role"] == "user"
                and isinstance(previous["content"], list)
                and all(item.get("type") == "tool_result" for item in previous["content"])
            ):
                previous["content"].append(block)
            else:
                result.append({"role": "user", "content": [block]})
    return result


def _to_turn(response: Any, label: str) -> ProviderTurn:
    try:
        if response.stop_reason == "refusal":
            raise AIProviderError(f"{label} declined the request")

        texts: list[str] = []
        tool_calls: list[ToolCall] = []
        for block in response.content:
            if block.type == "text":
                texts.append(block.text)
            elif block.type == "tool_use":
                if not isinstance(block.input, dict):
                    raise AIProviderError(f"{label} returned an invalid response")
                tool_calls.append(ToolCall(name=block.name, arguments=block.input, id=block.id))
            # thinking and fallback blocks are kept in provider_data, not shown as text.

        usage = getattr(response, "usage", None)
        return ProviderTurn(
            text="".join(texts) or None,
            tool_calls=tool_calls,
            provider_data=response.content,
            input_tokens=getattr(usage, "input_tokens", None),
            output_tokens=getattr(usage, "output_tokens", None),
        )
    except (AttributeError, TypeError) as exc:
        raise AIProviderError(f"{label} returned an invalid response") from exc

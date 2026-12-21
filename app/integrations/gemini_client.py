import logging

from google import genai
from google.genai import errors, types

from app.core.exceptions import AIProviderError
from app.integrations.base import AIProvider, ChatMessage, ProviderTurn, ToolCall, ToolSpec
from app.integrations.errors import request_error

logger = logging.getLogger(__name__)


class GeminiProvider(AIProvider):
    name = "gemini"
    label = "Gemini"

    def __init__(
        self, api_key: str, model: str, timeout_seconds: float = 30.0, base_url: str | None = None
    ):
        # The SDK takes its timeout in milliseconds.
        self.client = genai.Client(
            api_key=api_key,
            http_options=types.HttpOptions(timeout=int(timeout_seconds * 1000), base_url=base_url),
        )
        self.model = model

    def chat(self, messages: list[ChatMessage], tools: list[ToolSpec]) -> ProviderTurn:
        contents = [_to_content(message) for message in messages]
        config = None
        if tools:
            declarations = [
                types.FunctionDeclaration(
                    name=tool.name,
                    description=tool.description,
                    parameters_json_schema=tool.parameters,
                )
                for tool in tools
            ]
            config = types.GenerateContentConfig(
                tools=[types.Tool(function_declarations=declarations)]
            )

        try:
            response = self.client.models.generate_content(
                model=self.model,
                contents=contents,
                config=config,
            )
        except Exception as exc:
            raise self._error(exc, self.model) from exc

        return _to_turn(response)

    def list_models(self) -> list[str]:
        try:
            return [
                model.name.removeprefix("models/")
                for model in self.client.models.list()
                if "generateContent" in (model.supported_actions or [])
            ]
        except Exception as exc:
            raise self._error(exc, "the model list") from exc

    def _error(self, exc: Exception, model: str) -> AIProviderError:
        # Log the error type and status only: the message could echo request content.
        status = exc.code if isinstance(exc, errors.APIError) else None
        logger.error("%s request failed: %s (status %s)", self.label, type(exc).__name__, status)
        return request_error(self.label, model, exc, status, str(exc))


def _to_content(message: ChatMessage) -> types.Content:
    if message.role == "user":
        return types.Content(role="user", parts=[types.Part(text=message.content)])

    if message.role == "assistant":
        # Send back Gemini's own reply, so it keeps any extra data it needs.
        if message.provider_data is not None:
            return message.provider_data
        parts = []
        if message.content:
            parts.append(types.Part(text=message.content))
        for call in message.tool_calls:
            parts.append(
                types.Part(function_call=types.FunctionCall(name=call.name, args=call.arguments))
            )
        return types.Content(role="model", parts=parts)

    # Tool result. Gemini expects a dict, so the JSON text is wrapped in one.
    return types.Content(
        role="user",
        parts=[
            types.Part.from_function_response(
                name=message.tool_name or "",
                response={"result": message.content},
            )
        ],
    )


def _to_turn(response) -> ProviderTurn:
    candidates = getattr(response, "candidates", None) or []
    content = candidates[0].content if candidates else None
    parts = (content.parts or []) if content is not None else []

    texts = [part.text for part in parts if getattr(part, "text", None)]
    tool_calls = [
        ToolCall(
            name=part.function_call.name,
            arguments=dict(part.function_call.args or {}),
            id=getattr(part.function_call, "id", None),
        )
        for part in parts
        if getattr(part, "function_call", None) is not None
    ]
    usage = getattr(response, "usage_metadata", None)
    return ProviderTurn(
        text="".join(texts) or None,
        tool_calls=tool_calls,
        provider_data=content,
        input_tokens=getattr(usage, "prompt_token_count", None),
        output_tokens=_output_tokens(usage),
    )


def _output_tokens(usage) -> int | None:
    """Gemini counts its thinking separately from the answer, but bills both as output."""
    counts = [getattr(usage, name, None) for name in ("candidates_token_count", "thoughts_token_count")]
    reported = [n for n in counts if n is not None]
    return sum(reported) if reported else None

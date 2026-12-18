import logging

from google import genai
from google.genai import types

from app.core.exceptions import AIProviderError
from app.integrations.base import AIProvider, ChatMessage, ProviderTurn, ToolCall, ToolSpec

logger = logging.getLogger(__name__)


class GeminiProvider(AIProvider):
    name = "gemini"

    def __init__(self, api_key: str, model: str):
        self.client = genai.Client(api_key=api_key)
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
            # The real reason goes to the server terminal, so developers can see it.
            # The API user gets only the generic message, so nothing sensitive leaks.
            logger.error("Gemini request failed: %s: %s", type(exc).__name__, exc)
            raise AIProviderError("Gemini request failed") from exc

        return _to_turn(response)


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
    return ProviderTurn(
        text="".join(texts) or None,
        tool_calls=tool_calls,
        provider_data=content,
    )

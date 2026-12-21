"""The models offered in the AI providers form.

STARTING_MODELS is shown before an API key is entered. It was checked against each provider's
documentation in December 2026. With a key, the page shows the provider's own current list instead,
so this one only has to be a reasonable start.
"""

import re

STARTING_MODELS = {
    "openai": ["gpt-6.2-sol", "gpt-6-luna", "gpt-6.1-terra", "gpt-6.3-astra"],
    "gemini": ["gemini-3.5-flash-lite", "gemini-4-neon", "gemini-4-carbon", "gemini-3.8-flash"],
    "groq": ["openai/gpt-oss-120b", "openai/gpt-oss-20b", "qwen/qwen3.8-27b"],
    "anthropic": ["claude-opus-5-5", "claude-sonnet-5-5", "claude-haiku-5-5", "claude-fable-5-2"],
}

# Providers list every model they have. These kinds cannot answer a support ticket.
_NOT_CHAT = re.compile(
    r"embed|whisper|tts|audio|realtime|-live|image|imagen|veo|lyria|dall-e|sora|moderation|transcribe|translate"
    r"|guard|orpheus|davinci|babbage|turbo-instruct|-search|computer-use|robotics|deep-research|codex|cyber|aqa"
    r"|banana"
)


def chat_models(ids: list[str]) -> list[str]:
    """The ids that look like text chat models, without repeats and in the same order."""
    return [model for model in dict.fromkeys(ids) if not _NOT_CHAT.search(model.lower())]


def starting_models(slug: str, configured: str | None) -> list[str]:
    """The models to offer without a key, including the one set for this provider in .env."""
    return list(dict.fromkeys([*STARTING_MODELS.get(slug, []), *([configured] if configured else [])]))

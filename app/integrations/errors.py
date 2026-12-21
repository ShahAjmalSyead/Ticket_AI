import re

from app.core.exceptions import AIProviderError

_NO_CREDIT = ("insufficient_quota", "insufficient balance", "credit balance")
_BAD_KEY = ("api_key_invalid", "api key not valid", "invalid_api_key")
_BAD_MODEL = re.compile(r"model_not_found|model\W.{0,120}(not exist|not found|not a valid|not supported)")


def request_error(
    label: str, model: str, exc: Exception, status: int | None = None, details: str = ""
) -> AIProviderError:
    """Explain a failed provider call in words the user can act on.

    `details` is the provider's own error text. It is only used to recognise the cause and is
    never shown or logged, because it can repeat part of the key or the request.
    """
    text = details.lower()
    kind = type(exc).__name__
    if "Timeout" in kind:
        return AIProviderError(f"{label} did not answer in time. Try again.")
    if "Connect" in kind:
        return AIProviderError(f"Could not connect to {label}. Check the base URL and your internet connection.")
    if status == 402 or any(sign in text for sign in _NO_CREDIT):
        return AIProviderError(f"Your {label} account has no credit left.", retryable=False)
    if status == 401 or any(sign in text for sign in _BAD_KEY):
        return AIProviderError(f"{label} rejected the API key. Check it under AI providers.", retryable=False)
    if status == 403:
        return AIProviderError(f"{label} does not allow this API key to use '{model}'.", retryable=False)
    if status == 404 or (status in (400, 422) and _BAD_MODEL.search(text)):
        return AIProviderError(
            f"{label} did not find the model '{model}'. Check the model ID and the base URL.", retryable=False
        )
    if status == 429:
        return AIProviderError(f"{label} is limiting requests right now. Try again in a moment.")
    if status in (400, 422):
        return AIProviderError(
            f"{label} did not accept the request. The model '{model}' may not support tool calling, "
            "which ticket analysis needs.",
            retryable=False,
        )
    return AIProviderError(f"{label} request failed")

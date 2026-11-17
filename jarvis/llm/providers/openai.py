"""OpenAI adapter: official SDK, official endpoint, current parameter names."""
from jarvis.llm.providers.openai_compat import OpenAICompatProvider


class OpenAIProvider(OpenAICompatProvider):
    PROVIDER_ID = 'openai'
    # max_tokens is deprecated in Chat Completions (rejects o-series);
    # max_completion_tokens is the current parameter (§1.4).
    CAP_PARAM = 'max_completion_tokens'
    # DEFAULT_ENDPOINT stays None: the official openai SDK default IS
    # https://api.openai.com/v1. base_url='' → SDK default, never a silent
    # substitution of a different endpoint.
    DEFAULT_ENDPOINT = None

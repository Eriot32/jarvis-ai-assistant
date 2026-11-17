"""Groq adapter: documented OpenAI-compatible endpoint.

No groq SDK dependency is added; the official Groq documentation specifies
this OpenAI-compatible base URL. Documented request limits are respected:
we never send logprobs/logit_bias/top_logprobs/messages[].name or N≠1.
"""
from jarvis.llm.providers.openai_compat import OpenAICompatProvider


class GroqProvider(OpenAICompatProvider):
    PROVIDER_ID = 'groq'
    CAP_PARAM = 'max_tokens'
    DEFAULT_ENDPOINT = 'https://api.groq.com/openai/v1'

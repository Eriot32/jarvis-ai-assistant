"""OpenRouter adapter: documented OpenAI-compatible endpoint.

Tool calling is MODEL-dependent on OpenRouter (documented): capability is
resolved through the public catalog endpoint
GET /api/v1/models/{author}/{slug}/endpoints ('supported_parameters'
contains 'tools'). Any discovery failure yields UNKNOWN — the request is
then attempted as before, and an unsupported-tools rejection surfaces as a
classified capability error. No hardcoded model lists.
"""
from jarvis.llm.capabilities import UNKNOWN, ProviderCapabilities
from jarvis.llm.providers.openai_compat import OpenAICompatProvider


class OpenRouterProvider(OpenAICompatProvider):
    PROVIDER_ID = 'openrouter'
    CAP_PARAM = 'max_tokens'
    DEFAULT_ENDPOINT = 'https://openrouter.ai/api/v1'

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._model_capability_cache = {}

    def _http_get_json(self, url):
        import httpx2
        headers = {}
        if self.api_key:
            headers['Authorization'] = f'Bearer {self.api_key}'
        response = httpx2.get(url, headers=headers, timeout=10.0)
        return response.json()

    def tool_calling_for_model(self, model):
        """True/False/UNKNOWN from the documented catalog; cached per model."""
        if not model:
            return UNKNOWN
        if model in self._model_capability_cache:
            return self._model_capability_cache[model]
        capability = self._discover_tool_support(model)
        self._model_capability_cache[model] = capability
        return capability

    def _discover_tool_support(self, model):
        base = self.base_url or self.DEFAULT_ENDPOINT
        url = f'{base}/models/{model}/endpoints'
        try:
            payload = self._http_get_json(url)
        except Exception:
            return UNKNOWN
        data = payload.get('data') if isinstance(payload, dict) else None
        endpoints = (data or {}).get('endpoints') if isinstance(data, dict) else None
        if not isinstance(endpoints, list) or not endpoints:
            return UNKNOWN
        supported = [
            endpoint.get('supported_parameters')
            for endpoint in endpoints
            if isinstance(endpoint, dict)
        ]
        if not all(isinstance(params, list) for params in supported):
            return UNKNOWN
        if not supported:
            return UNKNOWN
        if any('tools' in params for params in supported):
            return True
        return False

    def capabilities(self):
        return ProviderCapabilities(
            provider=self.PROVIDER_ID, tool_calling_default=True,
            supports_base_url_override=True,
        )

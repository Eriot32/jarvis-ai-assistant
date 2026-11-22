"""Provider factory: builds the selected adapter from live configuration.

J.A.R.V.I.S. has NO default provider, model, or key. A request may only be
built when the user explicitly configured all three; anything missing is an
explicit setup state (ProviderNotConfigured), never silently filled in.
"""

from jarvis.config import save_config
from jarvis.llm.credentials import CredentialStore, CredentialStoreError, SERVICE_NAME
from jarvis.llm.providers.gemini import GeminiProvider
from jarvis.llm.providers.groq import GroqProvider
from jarvis.llm.providers.openai import OpenAIProvider
from jarvis.llm.providers.openrouter import OpenRouterProvider

PROVIDER_REGISTRY = {
    'openai': OpenAIProvider,
    'gemini': GeminiProvider,
    'groq': GroqProvider,
    'openrouter': OpenRouterProvider,
}

PROVIDER_LABELS = {
    'openai': 'OpenAI',
    'gemini': 'Google Gemini',
    'groq': 'Groq',
    'openrouter': 'OpenRouter',
}


def apply_settings(config, credential_store, provider, model, base_url, api_key):
    """Validate and persist provider settings (settings modal Save, M2.1 §7).

    The API key is stored ONLY in secure credential storage (fail closed):
    on any storage failure nothing is written. On success config.json holds
    non-secret fields only (provider/model/base_url) and any legacy
    plaintext api_key entry is cleared. Returns (ok, user-facing message).
    """
    provider = (provider or '').strip().lower()
    if provider not in PROVIDER_REGISTRY:
        return False, 'Select a provider before saving.'
    model = (model or '').strip()
    if not model:
        return False, 'A model ID is required to save.'
    key = (api_key or '').strip()
    if not key:
        try:
            key = credential_store.get_key(provider) or ''
        except CredentialStoreError:
            return False, ('Secure credential storage is unavailable; '
                           'enter the API key and try again.')
        if not key:
            return False, 'An API key is required to save.'
    try:
        credential_store.set_key(provider, key)
    except CredentialStoreError as exc:
        return False, f'Could not store the API key securely: {exc}'
    config['provider'] = provider
    config['model'] = model
    config['base_url'] = (base_url or '').strip()
    config['api_key'] = ''
    save_config(config)
    return True, f'Saved. {provider} · {model}'


class ProviderNotConfigured(Exception):
    """Raised when provider, model, or stored API key is missing.

    This is a setup state, not an API failure: the message is shown to the
    user and must never contain credential material.
    """


def _clean(value):
    return (value or '').strip()


def create_provider(config, credential_store=None):
    """Build the configured provider adapter.

    config: the live configuration mapping with 'provider', 'model',
    'base_url'. The API key is looked up per provider in secure storage;
    it never travels through config.json.
    """
    provider_id = _clean(config.get('provider')).lower()
    model = _clean(config.get('model'))

    if not provider_id:
        raise ProviderNotConfigured(
            "No AI provider is configured yet. Open Settings and pick one of: "
            + ", ".join(sorted(PROVIDER_REGISTRY)) + "."
        )
    if provider_id not in PROVIDER_REGISTRY:
        # Stored configs may name a provider this build no longer supports;
        # say so instead of silently switching to a different one.
        raise ProviderNotConfigured(
            f"'{provider_id}' is not a supported AI provider. Open Settings "
            "and pick one of: " + ", ".join(sorted(PROVIDER_REGISTRY)) + "."
        )
    if not model:
        raise ProviderNotConfigured(
            "No AI model is configured yet. Open Settings and enter the "
            "model ID you want to use."
        )

    store = credential_store or CredentialStore(SERVICE_NAME)
    try:
        api_key = store.get_key(provider_id)
    except CredentialStoreError as exc:
        # Fail closed: without working secure storage the key cannot be
        # retrieved, so activation is blocked — never a plaintext fallback.
        raise ProviderNotConfigured(
            f"Secure credential storage is unavailable ({exc}). "
            f"Cannot load the API key for {provider_id}."
        ) from exc
    if not api_key:
        raise ProviderNotConfigured(
            f"No API key is stored for {provider_id}. Open Settings and save "
            "your key first."
        )

    base_url = _clean(config.get('base_url')) or None
    output_cap = config.get('max_output_tokens') or 8192
    extra_body = config.get('extra_body') or {}
    provider_cls = PROVIDER_REGISTRY[provider_id]
    return provider_cls(
        api_key=api_key, model=model, base_url=base_url,
        output_cap=output_cap, extra_body=extra_body,
    )


def is_configured(config, credential_store=None):
    """True only when provider, model, and stored key all exist."""
    provider_id = _clean(config.get('provider')).lower()
    model = _clean(config.get('model'))
    if not provider_id or provider_id not in PROVIDER_REGISTRY or not model:
        return False
    store = credential_store or CredentialStore(SERVICE_NAME)
    try:
        return bool(store.get_key(provider_id))
    except CredentialStoreError:
        return False

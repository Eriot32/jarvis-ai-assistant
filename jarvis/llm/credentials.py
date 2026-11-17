"""Secure API-key storage for J.A.R.V.I.S.

Keys live in the Windows Credential Manager (via keyring) under one service
name, one entry per provider. Storage is fail-closed: if a real, working
credential backend cannot be verified, requests to store or read keys raise
instead of falling back to plaintext. Existing plaintext keys in
data/config.json are migrated only with a verified read-back and are never
deleted unless the secure copy is confirmed.
"""
import threading

try:
    import keyring
except ImportError:  # fail closed below; never a plaintext fallback
    keyring = None

SERVICE_NAME = 'J.A.R.V.I.S.'
# Only these EXACT official endpoints qualify for automatic provider
# inference during plaintext migration. Custom or ambiguous endpoints must
# be confirmed by the user (M2.1 §7).
OFFICIAL_ENDPOINTS = {
    'openai': 'https://api.openai.com/v1',
    'gemini': 'https://generativelanguage.googleapis.com',
    'anthropic': 'https://api.anthropic.com',
    'groq': 'https://api.groq.com/openai/v1',
    'openrouter': 'https://openrouter.ai/api/v1',
}

_PROBE_NAME = '__jarvis_probe__'


class CredentialStoreError(Exception):
    """Secure credential storage is unavailable or refused an operation."""


class MigrationResult:
    """Outcome of a plaintext-key migration attempt (M2.1 §7).

    status: 'none' | 'migrated' | 'pending' | 'needs_confirmation'
    """

    __slots__ = ('status', 'provider', 'reason')

    def __init__(self, status, provider=None, reason=''):
        self.status = status
        self.provider = provider
        self.reason = reason

    def __repr__(self):
        return f'MigrationResult(status={self.status!r}, provider={self.provider!r})'


class CredentialStore:
    """Fail-closed wrapper around keyring for one service namespace."""

    def __init__(self, service=SERVICE_NAME):
        self.service = service
        self._probe_result = None
        self._probe_lock = threading.Lock()

    def is_secure_storage_available(self):
        """Verify a REAL working backend with a canary round-trip.

        Detects missing modules, degenerate backends (silent no-op writes,
        empty-value reads), and unusable environments. Cached after the
        first probe. Never falls back to plaintext.
        """
        with self._probe_lock:
            if self._probe_result is not None:
                return self._probe_result
            self._probe_result = self._run_probe()
            return self._probe_result

    def _run_probe(self):
        if keyring is None:
            return False
        try:
            keyring.set_password(self.service, _PROBE_NAME, 'probe-value')
            read_back = keyring.get_password(self.service, _PROBE_NAME)
            keyring.delete_password(self.service, _PROBE_NAME)
            after_delete = keyring.get_password(self.service, _PROBE_NAME)
        except Exception:
            return False
        if read_back != 'probe-value':
            return False
        # A degenerate backend returns '' (or a stale value) after delete.
        return after_delete is None

    def get_key(self, provider):
        if not self.is_secure_storage_available():
            raise CredentialStoreError(
                'Secure credential storage (Windows Credential Manager) is '
                'unavailable. J.A.R.V.I.S. does not fall back to plaintext.'
            )
        return keyring.get_password(self.service, provider)

    def set_key(self, provider, secret):
        if not secret or not secret.strip():
            raise CredentialStoreError('Refusing to store an empty API key.')
        if not self.is_secure_storage_available():
            raise CredentialStoreError(
                'Secure credential storage (Windows Credential Manager) is '
                'unavailable. J.A.R.V.I.S. does not fall back to plaintext.'
            )
        keyring.set_password(self.service, provider, secret)
        read_back = keyring.get_password(self.service, provider)
        if read_back != secret:
            try:
                keyring.delete_password(self.service, provider)
            except Exception:
                pass
            raise CredentialStoreError(
                'Credential storage verification failed after writing; '
                'the key was not stored.'
            )

    def delete_key(self, provider):
        """Remove one provider's key. Missing entries are tolerated."""
        if keyring is None:
            return
        try:
            keyring.delete_password(self.service, provider)
        except Exception:
            pass


def _infer_provider_from_base_url(base_url):
    """Return a provider id ONLY for an exact official endpoint match."""
    normalized = (base_url or '').strip().rstrip('/')
    for provider, official in OFFICIAL_ENDPOINTS.items():
        if normalized.lower() == official.rstrip('/').lower():
            return provider
    return None


def migrate_plaintext_key(config=None):
    """Migrate a legacy plaintext api_key into the credential store.

    Never loses the key: the plaintext entry is only removed after the
    secure copy has been written AND verified by read-back. Any failure at
    any step keeps the plaintext key exactly where it was and reports
    status='pending'.
    """
    from jarvis.config import load_config, save_config

    config = config if config is not None else load_config()
    api_key = (config.get('api_key') or '').strip()
    if not api_key:
        return MigrationResult('none')

    provider = _infer_provider_from_base_url(config.get('base_url', ''))
    if provider is None:
        # Custom/ambiguous endpoint: no silent inference. The key stays in
        # place; the UI asks the user to pick a provider and confirm.
        return MigrationResult('needs_confirmation')

    store = CredentialStore()
    if not store.is_secure_storage_available():
        return MigrationResult(
            'pending', provider=provider,
            reason='Secure credential storage is unavailable on this machine.',
        )
    try:
        store.set_key(provider, api_key)  # verifies by read-back
    except CredentialStoreError as exc:
        return MigrationResult('pending', provider=provider, reason=str(exc))

    updated = dict(config)
    updated['api_key'] = ''
    try:
        save_config(updated)
    except Exception:
        # Key is safe in the store AND still in config.json; nothing lost.
        return MigrationResult(
            'pending', provider=provider,
            reason='Stored securely, but the plaintext copy could not be removed.',
        )
    return MigrationResult('migrated', provider=provider)

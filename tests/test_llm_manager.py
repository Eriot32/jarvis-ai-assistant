"""Tests for the provider factory (jarvis.llm.manager).

The factory must create the right adapter from configuration and must
NEVER invent defaults: a missing provider, model, or stored key is an
explicit setup state, not something to silently fill in.
"""

import importlib.util
import unittest
from unittest import mock

from jarvis.llm import manager
from jarvis.llm.credentials import CredentialStore, CredentialStoreError
from jarvis.llm.providers.gemini import GeminiProvider
from jarvis.llm.providers.groq import GroqProvider
from jarvis.llm.providers.openai import OpenAIProvider
from jarvis.llm.providers.openrouter import OpenRouterProvider


class FakeStore:
    """Minimal in-memory credential store standing in for CredentialStore."""

    def __init__(self, keys=None, unavailable=False):
        self.keys = dict(keys or {})
        self.unavailable = unavailable

    def get_key(self, provider_id):
        if self.unavailable:
            raise CredentialStoreError("secure storage unavailable")
        return self.keys.get(provider_id)

    def set_key(self, provider_id, value):
        if self.unavailable:
            raise CredentialStoreError("secure storage unavailable")
        self.keys[provider_id] = value


def config(**overrides):
    base = {"provider": "openai", "model": "gpt-test-1", "base_url": ""}
    base.update(overrides)
    return base


class ProviderRegistryTest(unittest.TestCase):
    def test_registry_covers_exactly_the_four_supported_providers(self):
        self.assertEqual(
            set(manager.PROVIDER_REGISTRY),
            {"openai", "gemini", "groq", "openrouter"},
        )

    def test_anthropic_is_absent_and_cannot_be_constructed(self):
        self.assertNotIn("anthropic", manager.PROVIDER_REGISTRY)
        self.assertIsNone(
            importlib.util.find_spec("jarvis.llm.providers.anthropic"))

    def test_legacy_anthropic_config_fails_without_fallback(self):
        sentinel = mock.Mock(side_effect=AssertionError("adapter must not be built"))
        with mock.patch.dict(manager.PROVIDER_REGISTRY, {"openai": sentinel}):
            with self.assertRaises(manager.ProviderNotConfigured) as ctx:
                manager.create_provider(
                    config(provider="anthropic", model="claude-test"),
                    credential_store=FakeStore({"anthropic": "a-key"}),
                )
        message = str(ctx.exception)
        self.assertIn("anthropic", message)
        self.assertIn("openai", message)

    def test_create_openai_provider(self):
        store = FakeStore({"openai": "sk-test-key"})
        p = manager.create_provider(config(), credential_store=store)
        self.assertIsInstance(p, OpenAIProvider)
        self.assertEqual(p.api_key, "sk-test-key")
        self.assertEqual(p.model, "gpt-test-1")

    def test_create_gemini_provider(self):
        p = manager.create_provider(
            config(provider="gemini", model="gemini-test-model"),
            credential_store=FakeStore({"gemini": "g-key"}),
        )
        self.assertIsInstance(p, GeminiProvider)
        self.assertEqual(p.api_key, "g-key")
        self.assertEqual(p.model, "gemini-test-model")

    def test_create_groq_provider(self):
        p = manager.create_provider(
            config(provider="groq", model="groq-test"),
            credential_store=FakeStore({"groq": "gr-key"}),
        )
        self.assertIsInstance(p, GroqProvider)
        self.assertEqual(p.model, "groq-test")

    def test_create_openrouter_provider(self):
        p = manager.create_provider(
            config(provider="openrouter", model="vendor/model-test"),
            credential_store=FakeStore({"openrouter": "or-key"}),
        )
        self.assertIsInstance(p, OpenRouterProvider)
        self.assertEqual(p.model, "vendor/model-test")

    def test_base_url_override_is_passed_through(self):
        p = manager.create_provider(
            config(base_url="https://my-proxy.local/v1"),
            credential_store=FakeStore({"openai": "sk-test-key"}),
        )
        self.assertEqual(p.base_url, "https://my-proxy.local/v1")

    def test_empty_base_url_stays_none(self):
        """No override means the adapter's documented default applies."""
        p = manager.create_provider(
            config(), credential_store=FakeStore({"openai": "sk-test-key"})
        )
        self.assertIsNone(p.base_url)


class FactoryValidationTest(unittest.TestCase):
    """No defaults: each missing piece is an explicit setup state."""

    def setUp(self):
        self.store = FakeStore({"openai": "sk-test-key"})

    def test_missing_provider_raises(self):
        with self.assertRaises(manager.ProviderNotConfigured) as ctx:
            manager.create_provider(config(provider=""), credential_store=self.store)
        self.assertIn("provider", str(ctx.exception).lower())

    def test_unknown_provider_raises(self):
        with self.assertRaises(manager.ProviderNotConfigured):
            manager.create_provider(config(provider="hal-9000"), credential_store=self.store)

    def test_missing_model_raises(self):
        with self.assertRaises(manager.ProviderNotConfigured) as ctx:
            manager.create_provider(config(model="  "), credential_store=self.store)
        self.assertIn("model", str(ctx.exception).lower())

    def test_missing_stored_key_raises(self):
        with self.assertRaises(manager.ProviderNotConfigured) as ctx:
            manager.create_provider(
                config(), credential_store=FakeStore({})
            )
        self.assertIn("key", str(ctx.exception).lower())

    def test_no_provider_is_constructed_when_unconfigured(self):
        """Validation happens before any adapter (or request) exists."""
        sentinel = mock.Mock(side_effect=AssertionError("adapter must not be built"))
        with mock.patch.dict(manager.PROVIDER_REGISTRY, {"openai": sentinel}):
            with self.assertRaises(manager.ProviderNotConfigured):
                manager.create_provider(config(provider="openai", model=""), credential_store=self.store)

    def test_setup_error_never_contains_the_api_key(self):
        store = FakeStore({"openai": "sekret-do-not-leak"})
        with self.assertRaises(manager.ProviderNotConfigured) as ctx:
            manager.create_provider(config(model=""), credential_store=store)
        self.assertNotIn("sekret-do-not-leak", str(ctx.exception))

    def test_key_store_unavailable_blocks_activation(self):
        """Fail closed: no secure storage, no provider, no silent fallback."""
        with self.assertRaises(manager.ProviderNotConfigured):
            manager.create_provider(
                config(), credential_store=FakeStore(unavailable=True)
            )


class IsConfiguredTest(unittest.TestCase):
    def test_fully_configured_is_true(self):
        store = FakeStore({"openai": "sk-test-key"})
        self.assertTrue(manager.is_configured(config(), credential_store=store))

    def test_each_missing_piece_is_false(self):
        store = FakeStore({"openai": "sk-test-key"})
        self.assertFalse(manager.is_configured(config(provider=""), credential_store=store))
        self.assertFalse(manager.is_configured(config(model=""), credential_store=store))
        self.assertFalse(manager.is_configured(config(), credential_store=FakeStore({})))

    def test_unknown_provider_is_not_configured(self):
        store = FakeStore({"openai": "sk-test-key"})
        self.assertFalse(manager.is_configured(config(provider="hal-9000"), credential_store=store))


if __name__ == "__main__":
    unittest.main()

"""Unit tests for the fail-closed credential store and plaintext migration.

The keyring backend is monkeypatched — tests never touch the real
Windows Credential Manager.
"""
import json
import os
import tempfile
import types
import unittest

import jarvis.config as config_module
from jarvis.config import save_config
from jarvis.llm import credentials as creds
from jarvis.llm.credentials import (
    CredentialStore,
    CredentialStoreError,
    OFFICIAL_ENDPOINTS,
    migrate_plaintext_key,
)


class FakeKeyring:
    """In-memory stand-in with controllable failure modes."""

    def __init__(self, degenerate=False):
        self.store = {}
        self.degenerate = degenerate

    def set_password(self, service, username, password):
        if self.degenerate:
            return  # silently no-op, like a degenerate backend
        self.store[(service, username)] = password

    def get_password(self, service, username):
        if self.degenerate:
            return ''  # empty value, like a degenerate backend
        return self.store.get((service, username))

    def delete_password(self, service, username):
        self.store.pop((service, username), None)


class CredentialStoreTest(unittest.TestCase):
    def setUp(self):
        self._original_keyring = creds.keyring
        self.addCleanup(setattr, creds, 'keyring', self._original_keyring)
        self.fake = FakeKeyring()
        creds.keyring = types.SimpleNamespace(
            set_password=self.fake.set_password,
            get_password=self.fake.get_password,
            delete_password=self.fake.delete_password,
        )

    def test_probe_succeeds_on_working_backend(self):
        self.assertTrue(CredentialStore().is_secure_storage_available())

    def test_degenerate_backend_refused(self):
        self.fake = None
        degenerate = FakeKeyring(degenerate=True)
        creds.keyring = types.SimpleNamespace(
            set_password=degenerate.set_password,
            get_password=degenerate.get_password,
            delete_password=degenerate.delete_password,
        )
        self.assertFalse(CredentialStore().is_secure_storage_available())

    def test_get_missing_key_returns_none(self):
        self.assertIsNone(CredentialStore().get_key('openai'))

    def test_set_key_round_trips(self):
        store = CredentialStore()
        store.set_key('openai', 'sk-test-1')
        self.assertEqual(store.get_key('openai'), 'sk-test-1')

    def test_fail_closed_no_plaintext_fallback(self):
        degenerate = FakeKeyring(degenerate=True)
        creds.keyring = types.SimpleNamespace(
            set_password=degenerate.set_password,
            get_password=degenerate.get_password,
            delete_password=degenerate.delete_password,
        )
        store = CredentialStore()
        with self.assertRaises(CredentialStoreError):
            store.set_key('openai', 'sk-test-1')

    def test_delete_missing_key_is_tolerated(self):
        CredentialStore().delete_key('openai')  # must not raise


class MigrationTest(unittest.TestCase):
    def setUp(self):
        self._original_keyring = creds.keyring
        self.addCleanup(setattr, creds, 'keyring', self._original_keyring)
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        # save_config writes its temp file into CONFIG_DIR, so both globals
        # must point into the same temp dir (same drive).
        self._original_config_file = config_module.CONFIG_FILE
        self._original_config_dir = config_module.CONFIG_DIR
        self.addCleanup(setattr, config_module, 'CONFIG_FILE', self._original_config_file)
        self.addCleanup(setattr, config_module, 'CONFIG_DIR', self._original_config_dir)
        config_module.CONFIG_DIR = self._tmp.name
        config_module.CONFIG_FILE = os.path.join(self._tmp.name, 'config.json')
        self.fake = FakeKeyring()
        creds.keyring = types.SimpleNamespace(
            set_password=self.fake.set_password,
            get_password=self.fake.get_password,
            delete_password=self.fake.delete_password,
        )

    def _config(self, api_key, base_url):
        config = {'api_key': api_key, 'base_url': base_url}
        save_config(config)
        return config

    def _read_config(self):
        with open(config_module.CONFIG_FILE, encoding='utf-8') as f:
            return json.load(f)

    def test_official_endpoint_map_covers_four_providers(self):
        for provider in ('openai', 'gemini', 'groq', 'openrouter'):
            self.assertIn(provider, OFFICIAL_ENDPOINTS)
        self.assertNotIn('anthropic', OFFICIAL_ENDPOINTS)

    def test_no_key_means_no_migration(self):
        self._config('', 'https://api.openai.com/v1')
        self.assertEqual(migrate_plaintext_key().status, 'none')

    def test_exact_match_migrates_and_removes_plaintext(self):
        self._config('sk-live-1', 'https://api.openai.com/v1')
        result = migrate_plaintext_key()
        self.assertEqual(result.status, 'migrated')
        self.assertEqual(result.provider, 'openai')
        self.assertEqual(
            self.fake.store.get((creds.SERVICE_NAME, 'openai')), 'sk-live-1')
        self.assertEqual(self._read_config().get('api_key', ''), '')

    def test_custom_endpoint_needs_confirmation_keeps_plaintext(self):
        self._config('sk-live-2', 'http://127.0.0.1:1234/v1')
        result = migrate_plaintext_key()
        self.assertEqual(result.status, 'needs_confirmation')
        self.assertIsNone(self.fake.store.get((creds.SERVICE_NAME, 'openai')))
        self.assertEqual(self._read_config()['api_key'], 'sk-live-2')

    def test_read_back_mismatch_keeps_plaintext(self):
        class TamperingFake(FakeKeyring):
            def get_password(self, service, username):
                return 'tampered-value'

        tamper = TamperingFake()
        creds.keyring = types.SimpleNamespace(
            set_password=tamper.set_password,
            get_password=tamper.get_password,
            delete_password=tamper.delete_password,
        )
        self._config('sk-live-3', 'https://api.openai.com/v1')
        result = migrate_plaintext_key()
        self.assertEqual(result.status, 'pending')
        self.assertEqual(self._read_config()['api_key'], 'sk-live-3')

    def test_storage_failure_keeps_plaintext(self):
        def broken(*args):
            raise CredentialStoreError('storage unavailable')

        creds.keyring = types.SimpleNamespace(
            set_password=broken,
            get_password=self.fake.get_password,
            delete_password=self.fake.delete_password,
        )
        self._config('sk-live-4', 'https://api.openai.com/v1')
        result = migrate_plaintext_key()
        self.assertEqual(result.status, 'pending')
        self.assertEqual(self._read_config()['api_key'], 'sk-live-4')


if __name__ == '__main__':
    unittest.main()

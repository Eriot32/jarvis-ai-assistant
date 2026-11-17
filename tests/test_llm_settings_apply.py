"""Settings persistence: apply_settings + new config defaults (M2.1 §7/§8).

apply_settings is the single seam the settings modal uses to persist a
provider selection: the API key goes ONLY to secure credential storage
(fail closed); config.json receives non-secret fields and loses any legacy
plaintext api_key entry.
"""
import os
import tempfile
import unittest
from unittest import mock

from jarvis import config as config_module
from jarvis.llm.credentials import CredentialStoreError
from jarvis.llm.manager import apply_settings


class FakeStore:
    def __init__(self, keys=None, unavailable=False):
        self.keys = dict(keys or {})
        self.unavailable = unavailable

    def get_key(self, provider):
        if self.unavailable:
            raise CredentialStoreError('no secure storage')
        return self.keys.get(provider)

    def set_key(self, provider, key):
        if self.unavailable:
            raise CredentialStoreError('no secure storage')
        self.keys[provider] = key


def make_config():
    return {'provider': '', 'model': '', 'base_url': '',
            'api_key': 'legacy-plaintext'}


class ApplySettingsTest(unittest.TestCase):
    def test_missing_provider_rejected(self):
        ok, msg = apply_settings(make_config(), FakeStore(), '', 'm', '', 'k')
        self.assertFalse(ok)
        self.assertIn('provider', msg.lower())

    def test_unknown_provider_rejected(self):
        ok, msg = apply_settings(make_config(), FakeStore(), 'nope', 'm', '', 'k')
        self.assertFalse(ok)
        self.assertIn('provider', msg.lower())

    def test_missing_model_rejected(self):
        ok, msg = apply_settings(make_config(), FakeStore(), 'openai', '  ', '', 'k')
        self.assertFalse(ok)
        self.assertIn('model', msg.lower())

    def test_missing_key_rejected(self):
        ok, msg = apply_settings(make_config(), FakeStore(), 'openai', 'm', '', '')
        self.assertFalse(ok)
        self.assertIn('api key', msg.lower())

    @mock.patch('jarvis.llm.manager.save_config')
    def test_saves_key_to_store_and_config(self, save_mock):
        config = make_config()
        store = FakeStore()
        ok, msg = apply_settings(
            config, store, 'OpenAI', ' gpt-x ',
            ' https://api.openai.com/v1 ', ' sk-secret ')
        self.assertTrue(ok)
        self.assertEqual(store.keys['openai'], 'sk-secret')
        self.assertEqual(config['provider'], 'openai')
        self.assertEqual(config['model'], 'gpt-x')
        self.assertEqual(config['base_url'], 'https://api.openai.com/v1')
        self.assertEqual(config['api_key'], '')  # plaintext cleared
        save_mock.assert_called_once_with(config)

    @mock.patch('jarvis.llm.manager.save_config')
    def test_uses_stored_key_when_entry_blank(self, save_mock):
        config = make_config()
        store = FakeStore(keys={'openai': 'stored-key'})
        ok, _ = apply_settings(config, store, 'openai', 'm', '', '')
        self.assertTrue(ok)
        self.assertEqual(store.keys['openai'], 'stored-key')
        self.assertEqual(config['api_key'], '')
        save_mock.assert_called_once()

    def test_store_failure_blocks_save_and_keeps_config(self):
        config = make_config()
        store = FakeStore(unavailable=True)
        ok, msg = apply_settings(config, store, 'openai', 'm', '', 'k')
        self.assertFalse(ok)
        self.assertIn('secure', msg.lower())
        self.assertEqual(config['api_key'], 'legacy-plaintext')
        self.assertEqual(config['provider'], '')

    @mock.patch('jarvis.llm.manager.save_config')
    def test_base_url_optional(self, save_mock):
        config = make_config()
        ok, _ = apply_settings(config, FakeStore(), 'groq', 'm', '  ', 'k')
        self.assertTrue(ok)
        self.assertEqual(config['base_url'], '')


class ConfigDefaultsTest(unittest.TestCase):
    def test_provider_default_empty(self):
        self.assertEqual(config_module.DEFAULT_CONFIG['provider'], '')

    def test_tools_supported_default_none(self):
        self.assertIsNone(config_module.DEFAULT_CONFIG['tools_supported'])

    def test_load_merges_new_keys(self):
        with tempfile.TemporaryDirectory() as td:
            with mock.patch.object(config_module, 'CONFIG_DIR', td), \
                 mock.patch.object(config_module, 'CONFIG_FILE',
                                   os.path.join(td, 'config.json')):
                cfg = config_module.load_config()
        self.assertIn('provider', cfg)
        self.assertIn('tools_supported', cfg)


if __name__ == '__main__':
    unittest.main()

"""Search-provider key storage, load order, and the keyless fallback notice.

The keyring backend is monkeypatched and no network call is made, so these
tests never touch the real Windows Credential Manager or Tavily/Serper.
"""
import json
import io
import logging
import os
import types
import unittest
from unittest import mock

import jarvis.config as config_module
from jarvis.llm import credentials as creds
from jarvis.llm.credentials import (
    SEARCH_PROVIDERS,
    clear_search_key,
    get_search_key,
    search_key_status,
    set_search_key,
)
from jarvis.tools import search_backends as backends

SECRET = 'tvly-SECRET-do-not-leak'
SERPER_SECRET = 'serper-SECRET-do-not-leak'


class FakeKeyring:
    """In-memory stand-in with a controllable availability flag."""

    def __init__(self, available=True):
        self.store = {}
        self.available = available

    def set_password(self, service, username, password):
        if self.available:
            self.store[(service, username)] = password

    def get_password(self, service, username):
        if not self.available:
            return ''
        return self.store.get((service, username))

    def delete_password(self, service, username):
        self.store.pop((service, username), None)


class SearchKeyTest(unittest.TestCase):
    def setUp(self):
        self.config = {}
        self.fake = FakeKeyring()

        self._keyring = creds.keyring
        self.addCleanup(setattr, creds, 'keyring', self._keyring)
        self._use_keyring(self.fake)

        for name in ('TAVILY_API_KEY', 'SERPER_API_KEY'):
            patcher = mock.patch.dict(os.environ, {}, clear=False)
            patcher.start()
            self.addCleanup(patcher.stop)
            os.environ.pop(name, None)

        for target, replacement in (
            ('load_config', lambda: dict(self.config)),
            ('save_config', self._save_config),
        ):
            patcher = mock.patch.object(config_module, target, side_effect=replacement)
            patcher.start()
            self.addCleanup(patcher.stop)

        backends.clear_cache()
        backends.take_keyless_notice()

    def _save_config(self, updated):
        self.config = dict(updated)

    def _use_keyring(self, fake):
        creds.keyring = types.SimpleNamespace(
            set_password=fake.set_password,
            get_password=fake.get_password,
            delete_password=fake.delete_password,
        )

    # -- load order ----------------------------------------------------

    def test_env_wins_over_keyring_and_config(self):
        self.fake.store[(creds.SERVICE_NAME, 'tavily')] = 'from-keyring'
        self.config['tavily_api_key'] = 'from-config'
        os.environ['TAVILY_API_KEY'] = 'from-env'

        self.assertEqual(get_search_key('tavily'), 'from-env')
        self.assertEqual(search_key_status('tavily'), {'set': True, 'source': 'env'})

    def test_keyring_wins_over_config(self):
        self.fake.store[(creds.SERVICE_NAME, 'tavily')] = 'from-keyring'
        self.config['tavily_api_key'] = 'from-config'

        self.assertEqual(get_search_key('tavily'), 'from-keyring')
        self.assertEqual(search_key_status('tavily'), {'set': True, 'source': 'keyring'})

    def test_config_is_the_last_resort(self):
        self.config['serper_api_key'] = 'from-config'

        self.assertEqual(get_search_key('serper'), 'from-config')
        self.assertEqual(search_key_status('serper'), {'set': True, 'source': 'config'})

    def test_missing_key_is_reported_as_not_set(self):
        self.assertEqual(get_search_key('tavily'), '')
        self.assertEqual(search_key_status('tavily'), {'set': False, 'source': ''})

    def test_unavailable_keyring_still_reads_config(self):
        self._use_keyring(FakeKeyring(available=False))
        self.config['tavily_api_key'] = 'from-config'

        self.assertEqual(get_search_key('tavily'), 'from-config')
        self.assertEqual(search_key_status('tavily')['source'], 'config')

    # -- writes --------------------------------------------------------

    def test_set_key_uses_keyring_and_drops_plaintext_copy(self):
        self.config['tavily_api_key'] = 'stale-plaintext'

        where = set_search_key('tavily', SECRET)

        self.assertEqual(where, 'keyring')
        self.assertEqual(self.fake.store[(creds.SERVICE_NAME, 'tavily')], SECRET)
        self.assertEqual(self.config['tavily_api_key'], '')
        self.assertEqual(search_key_status('tavily')['source'], 'keyring')

    def test_set_key_falls_back_to_config_without_secure_storage(self):
        self._use_keyring(FakeKeyring(available=False))

        where = set_search_key('serper', SERPER_SECRET)

        self.assertEqual(where, 'config')
        self.assertEqual(self.config['serper_api_key'], SERPER_SECRET)

    def test_set_key_refuses_empty_value(self):
        with self.assertRaises(creds.CredentialStoreError):
            set_search_key('tavily', '   ')

    def test_clear_key_removes_keyring_and_config_copies(self):
        self.fake.store[(creds.SERVICE_NAME, 'tavily')] = SECRET
        self.config['tavily_api_key'] = 'plaintext-copy'

        self.assertTrue(clear_search_key('tavily'))
        self.assertNotIn((creds.SERVICE_NAME, 'tavily'), self.fake.store)
        self.assertEqual(self.config['tavily_api_key'], '')
        self.assertEqual(search_key_status('tavily'), {'set': False, 'source': ''})

    def test_clear_missing_key_is_tolerated(self):
        self.assertFalse(clear_search_key('serper'))

    # -- never leaked --------------------------------------------------

    def test_status_and_messages_never_contain_the_secret(self):
        set_search_key('tavily', SECRET)
        payload = json.dumps(search_key_status('tavily'))
        self.assertNotIn(SECRET, payload)

        with self.assertRaises(creds.CredentialStoreError) as caught:
            set_search_key('tavily', '')
        self.assertNotIn(SECRET, str(caught.exception))

    def test_backend_logs_and_reasons_never_contain_the_secret(self):
        os.environ['TAVILY_API_KEY'] = SECRET
        captured = io.StringIO()
        stream = logging.StreamHandler(captured)
        logger = logging.getLogger('jarvis.tools.search')
        logger.addHandler(stream)
        self.addCleanup(logger.removeHandler, stream)

        with mock.patch.object(
            backends, '_post_json', side_effect=backends._StatusError(401, 'api.tavily.com'),
        ):
            results, backend, reason = backends.search_api('jakarta weather')

        self.assertEqual(results, [])
        self.assertIsNone(backend)
        self.assertNotIn(SECRET, str(reason))
        self.assertNotIn(SECRET, captured.getvalue())

    # -- keyless fallback ---------------------------------------------

    def test_no_keys_uses_the_keyless_path_and_flags_one_notice(self):
        results, backend, reason = backends.search_api('jakarta weather')

        self.assertEqual(results, [])
        self.assertIsNone(backend)
        self.assertEqual(reason, '')
        self.assertTrue(backends.take_keyless_notice())
        self.assertFalse(backends.take_keyless_notice())


class TestKeyStateTest(unittest.TestCase):
    def setUp(self):
        for name in ('TAVILY_API_KEY', 'SERPER_API_KEY'):
            os.environ.pop(name, None)
        patcher = mock.patch.object(config_module, 'load_config', return_value={})
        patcher.start()
        self.addCleanup(patcher.stop)
        original = creds.keyring
        self.addCleanup(setattr, creds, 'keyring', original)
        fake = FakeKeyring()
        creds.keyring = types.SimpleNamespace(
            set_password=fake.set_password,
            get_password=fake.get_password,
            delete_password=fake.delete_password,
        )

    def _run(self, **kwargs):
        with mock.patch.object(backends, '_post_json', **kwargs):
            return backends.test_key('tavily', key=SECRET)

    def test_valid_key(self):
        state, message = self._run(return_value={})
        self.assertEqual(state, 'valid')
        self.assertNotIn(SECRET, message)

    def test_rejected_key_is_invalid(self):
        state, _ = self._run(side_effect=backends._StatusError(403, 'api.tavily.com'))
        self.assertEqual(state, 'invalid')

    def test_rate_limit_is_reported_as_quota(self):
        state, message = self._run(side_effect=backends._StatusError(429, 'api.tavily.com'))
        self.assertEqual(state, 'quota')
        self.assertIn('quota', message.lower())

    def test_other_http_status_is_network(self):
        state, _ = self._run(side_effect=backends._StatusError(502, 'api.tavily.com'))
        self.assertEqual(state, 'network')

    def test_transport_failure_is_network(self):
        state, _ = self._run(side_effect=backends._WebError('TLS certificate rejected'))
        self.assertEqual(state, 'network')

    def test_missing_key_short_circuits(self):
        state, message = backends.test_key('serper', key='')
        self.assertEqual(state, 'invalid')
        self.assertIn('No serper key is set yet.', message)

    def test_unknown_provider_is_rejected(self):
        state, _ = backends.test_key('bing', key=SECRET)
        self.assertEqual(state, 'invalid')

    def test_every_provider_has_an_env_name_and_config_field(self):
        self.assertEqual(set(SEARCH_PROVIDERS), {'tavily', 'serper'})
        for env_name, field in SEARCH_PROVIDERS.values():
            self.assertEqual(env_name, env_name.upper())
            self.assertTrue(field.endswith('_api_key'))


if __name__ == '__main__':
    unittest.main()

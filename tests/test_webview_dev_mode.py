"""Tests for the JARVIS_DEV_URL dev-server mode in `run_webview_app`.

PyWebView, the app object, and the reachability probe are mocked, so no window
is opened and no network connection is made.
"""

import os
import sys
import tempfile
import unittest
import urllib.error
from unittest.mock import MagicMock, patch

from jarvis.ui import webview_app

DEV_URL = 'http://localhost:5173'


class DevModeTests(unittest.TestCase):
    def setUp(self):
        env = patch.dict(os.environ, {}, clear=False)
        env.start()
        self.addCleanup(env.stop)
        os.environ.pop('JARVIS_DEV_URL', None)

        tmpdir = tempfile.TemporaryDirectory()
        self.addCleanup(tmpdir.cleanup)
        self.tmp = tmpdir.name

        dist = patch.object(webview_app, 'resolve_frontend_dist', return_value=self.tmp)
        self.dist = dist.start()
        self.addCleanup(dist.stop)

        app = patch.object(webview_app, 'JarvisWebviewApp')
        app.start()
        self.addCleanup(app.stop)

        self.webview = MagicMock()
        self.webview.create_window.return_value = MagicMock()
        modules = patch.dict(sys.modules, {'webview': self.webview})
        modules.start()
        self.addCleanup(modules.stop)

    def _write_index(self):
        path = os.path.join(self.tmp, 'index.html')
        with open(path, 'w', encoding='utf-8') as handle:
            handle.write('<!doctype html>')
        return path

    def _urlopen(self):
        probe = patch('urllib.request.urlopen')
        mock = probe.start()
        self.addCleanup(probe.stop)
        return mock

    def test_missing_dist_without_env_raises_file_not_found(self):
        with self.assertRaises(FileNotFoundError):
            webview_app.run_webview_app(start_voice=False)

        self.webview.create_window.assert_not_called()

    def test_dist_is_loaded_when_env_unset(self):
        index_html = self._write_index()
        self._urlopen()

        webview_app.run_webview_app(start_voice=False)

        page = self.webview.create_window.call_args.args[1]
        self.assertEqual(page, index_html)
        self.assertFalse(self.webview.start.call_args.kwargs.get('debug', False))

    def test_reachable_dev_server_skips_dist_check(self):
        os.environ['JARVIS_DEV_URL'] = DEV_URL
        probe = self._urlopen()

        webview_app.run_webview_app(start_voice=False)

        probe.assert_called_once()
        self.dist.assert_not_called()
        page = self.webview.create_window.call_args.args[1]
        self.assertEqual(page, DEV_URL)
        self.assertTrue(self.webview.start.call_args.kwargs.get('debug'))

    def test_unreachable_dev_server_raises_clear_error(self):
        os.environ['JARVIS_DEV_URL'] = DEV_URL
        self._urlopen().side_effect = urllib.error.URLError('connection refused')

        with self.assertRaises(RuntimeError) as caught:
            webview_app.run_webview_app(start_voice=False)

        message = str(caught.exception)
        self.assertIn(f'Dev server not reachable at {DEV_URL}', message)
        self.assertIn('npm run dev', message)
        self.webview.create_window.assert_not_called()

    def test_non_http_scheme_is_rejected(self):
        os.environ['JARVIS_DEV_URL'] = 'file:///c:/windows/win.ini'
        probe = self._urlopen()

        with self.assertRaises(ValueError):
            webview_app.run_webview_app(start_voice=False)

        probe.assert_not_called()
        self.webview.create_window.assert_not_called()

    def test_frozen_build_ignores_env(self):
        os.environ['JARVIS_DEV_URL'] = DEV_URL
        index_html = self._write_index()
        probe = self._urlopen()

        with patch.object(sys, 'frozen', True, create=True):
            webview_app.run_webview_app(start_voice=False)

        probe.assert_not_called()
        page = self.webview.create_window.call_args.args[1]
        self.assertEqual(page, index_html)
        self.assertFalse(self.webview.start.call_args.kwargs.get('debug', False))


if __name__ == '__main__':
    unittest.main()

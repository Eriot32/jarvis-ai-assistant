"""Live search checks against the real backends.

Opt-in on purpose: the API backends cost credits and need the network. They
exist because mocked HTTP cannot prove Tavily or Serper actually answer, nor
that the official school page lands in the top three.

    PowerShell:  $env:JARVIS_LIVE_TESTS = '1'
    python -m unittest tests.test_live_search -v

Keys come from ``TAVILY_API_KEY`` / ``SERPER_API_KEY`` or Windows Credential
Manager, never from the repo. Without a key the API tests skip; the
``fetch_page`` check only needs the network.
"""
import os
import unittest

from jarvis.tools import search_backends, web

SCHOOL_QUERY = 'SMK Negeri 1 Surabaya'


def live_enabled():
    if os.environ.get('JARVIS_LIVE_TESTS') != '1':
        raise unittest.SkipTest('set JARVIS_LIVE_TESTS=1 to run live search tests')


def api_enabled():
    """Skip unless a real search key is configured; returns its backend name."""
    live_enabled()
    tavily = search_backends.TavilyBackend()
    if tavily.available:
        return 'tavily'
    if search_backends.SerperBackend().available:
        return 'serper'
    raise unittest.SkipTest('no TAVILY_API_KEY or SERPER_API_KEY configured')


class LiveFetchPageTests(unittest.TestCase):
    # example.com is TLS-intercepted on some filtered networks, so the live
    # target is a page the plain reader can actually reach.
    PAGE = 'https://id.wikipedia.org/wiki/SMK_Negeri_5_Surabaya'

    def test_a_real_page_comes_back_as_readable_text(self):
        live_enabled()

        out = web._fetch_page(self.PAGE, max_chars=600)

        self.assertIn('Sekolah Menengah Kejuruan', out)
        self.assertNotIn('<html', out)
        self.assertNotIn('Error reading', out)


class LiveApiBackendTests(unittest.TestCase):
    def setUp(self):
        super().setUp()
        search_backends.clear_cache()
        self.addCleanup(search_backends.clear_cache)

    def test_the_configured_backend_answers_a_school_query(self):
        expected = api_enabled()

        results, backend, reason = search_backends.search_api(
            SCHOOL_QUERY, use_cache=False
        )

        self.assertEqual(backend, expected, reason)
        self.assertTrue(results)
        self.assertTrue(results[0]['url'].startswith(('http://', 'https://')))

    def test_a_school_query_puts_an_official_site_in_the_top_three(self):
        api_enabled()

        out = web._search_web(SCHOOL_QUERY)

        urls = [
            line[len('URL: '):].strip()
            for line in out.splitlines()
            if line.startswith('URL: ')
        ]
        self.assertGreaterEqual(len(urls), 1, out)
        self.assertTrue(
            any(url.endswith('.sch.id') or '.sch.id/' in url
                for url in urls[:3]),
            f'no official school site in the top three:\n{out[:1200]}',
        )
        self.assertIn('Extract:', out)

    def test_recent_news_results_carry_dates(self):
        api_enabled()

        results, _backend, reason = search_backends.search_api(
            'Gemini 3 rilis', recent=True, use_cache=False
        )

        self.assertTrue(results, reason)
        self.assertTrue(any(item.get('published') for item in results))


if __name__ == '__main__':
    unittest.main()

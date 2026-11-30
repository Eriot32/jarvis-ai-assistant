"""Mocked-HTTP tests for the Tavily/Serper chain, ranking and fetch_page."""

import json
import time
import unittest
import urllib.error
from unittest.mock import patch

from jarvis.tools import search_backends, web


class _FakeResponse:
    def __init__(self, payload):
        self._payload = payload if isinstance(payload, bytes) else json.dumps(
            payload
        ).encode('utf-8')

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def read(self, size=-1):
        if size is None or size < 0:
            chunk, self._payload = self._payload, b''
            return chunk
        chunk, self._payload = self._payload[:size], self._payload[size:]
        return chunk


def _tavily_payload(*urls):
    return {'results': [
        {
            'title': f'Tavily {index}',
            'url': url,
            'content': 'Tavily snippet.',
            'published_date': 'Thu, 19 Nov 2026 00:30:00 GMT',
        }
        for index, url in enumerate(urls, 1)
    ]}


def _serper_payload(*urls):
    return {'organic': [
        {
            'title': f'Serper {index}',
            'link': url,
            'snippet': 'Serper snippet.',
        }
        for index, url in enumerate(urls, 1)
    ]}


def _http_429(url):
    return urllib.error.HTTPError(url, 429, 'Too Many Requests', {}, None)


class _ApiTest(unittest.TestCase):
    def setUp(self):
        super().setUp()
        search_backends.clear_cache()
        patcher = patch.dict(
            'os.environ',
            {
                'TAVILY_API_KEY': 'tvly-secret-key',
                'SERPER_API_KEY': 'serper-secret-key',
            },
        )
        patcher.start()
        self.addCleanup(patcher.stop)

    def tearDown(self):
        search_backends.clear_cache()
        super().tearDown()


class TavilyChainTests(_ApiTest):
    def test_tavily_answers_with_its_bearer_header(self):
        payload = _tavily_payload('https://smkn1sby.sch.id/ppdb')

        with patch.object(
            search_backends.urllib.request,
            'urlopen',
            return_value=_FakeResponse(payload),
        ) as urlopen:
            results, backend, reason = search_backends.search_api(
                'SMK Negeri 1 Surabaya', use_cache=False
            )

        self.assertEqual(backend, 'tavily')
        self.assertEqual(reason, '')
        self.assertEqual(results[0]['url'], 'https://smkn1sby.sch.id/ppdb')
        request = urlopen.call_args[0][0]
        self.assertEqual(request.full_url, search_backends.TAVILY_URL)
        self.assertEqual(
            request.get_header('Authorization'), 'Bearer tvly-secret-key'
        )
        body = json.loads(request.data.decode('utf-8'))
        self.assertEqual(body['search_depth'], 'basic')
        self.assertEqual(body['max_results'], search_backends.BACKEND_RESULTS)
        self.assertEqual(body['topic'], 'general')

    def test_tavily_429_falls_through_to_serper(self):
        def urlopen(request, timeout=None):
            if request.full_url == search_backends.TAVILY_URL:
                raise _http_429(request.full_url)
            return _FakeResponse(
                _serper_payload('https://smkn1sby.sch.id/ppdb')
            )

        with patch.object(
            search_backends.urllib.request, 'urlopen', side_effect=urlopen
        ) as opened:
            results, backend, reason = search_backends.search_api(
                'SMK Negeri 1 Surabaya', use_cache=False
            )

        self.assertEqual(backend, 'serper')
        self.assertIn('tavily', reason)
        self.assertIn('429', reason)
        self.assertEqual(results[0]['url'], 'https://smkn1sby.sch.id/ppdb')
        serper_request = opened.call_args_list[-1][0][0]
        self.assertEqual(serper_request.full_url, search_backends.SERPER_SEARCH_URL)
        self.assertEqual(
            serper_request.get_header('X-api-key'), 'serper-secret-key'
        )
        body = json.loads(serper_request.data.decode('utf-8'))
        self.assertEqual(body['q'], 'SMK Negeri 1 Surabaya')
        self.assertEqual(body['gl'], 'id')
        self.assertEqual(body['hl'], 'id')
        self.assertEqual(body['num'], search_backends.BACKEND_RESULTS)

    def test_empty_tavily_answer_falls_through_to_serper(self):
        def urlopen(request, timeout=None):
            if request.full_url == search_backends.TAVILY_URL:
                return _FakeResponse({'results': []})
            return _FakeResponse(_serper_payload('https://example.sch.id/a'))

        with patch.object(
            search_backends.urllib.request, 'urlopen', side_effect=urlopen
        ):
            results, backend, reason = search_backends.search_api(
                'example school', use_cache=False
            )

        self.assertEqual(backend, 'serper')
        self.assertIn('empty', reason)
        self.assertEqual(len(results), 1)

    def test_serper_news_uses_the_news_endpoint_when_recent(self):
        def urlopen(request, timeout=None):
            if request.full_url == search_backends.TAVILY_URL:
                raise _http_429(request.full_url)
            return _FakeResponse({'news': [{
                'title': 'News hit',
                'link': 'https://news.example.com/a',
                'snippet': 'News snippet.',
                'date': '2026-11-20',
                'source': 'Example News',
            }]})

        with patch.object(
            search_backends.urllib.request, 'urlopen', side_effect=urlopen
        ) as opened:
            results, backend, _ = search_backends.search_api(
                'example', recent=True, use_cache=False
            )

        self.assertEqual(backend, 'serper')
        self.assertEqual(results[0]['url'], 'https://news.example.com/a')
        self.assertEqual(results[0]['source'], 'Example News')
        self.assertEqual(
            opened.call_args_list[-1][0][0].full_url,
            search_backends.SERPER_NEWS_URL,
        )

    def test_both_backends_failing_leaves_the_keyless_path_alone(self):
        def urlopen(request, timeout=None):
            raise _http_429(request.full_url)

        with patch.object(
            search_backends.urllib.request, 'urlopen', side_effect=urlopen
        ):
            results, backend, reason = search_backends.search_api(
                'example', use_cache=False
            )

        self.assertEqual(results, [])
        self.assertIsNone(backend)
        self.assertIn('serper', reason)

    def test_a_repeat_query_is_served_from_the_cache(self):
        payload = _tavily_payload('https://example.com/a')

        with patch.object(
            search_backends.urllib.request,
            'urlopen',
            return_value=_FakeResponse(payload),
        ) as urlopen:
            first = search_backends.search_api('cached query')
            second = search_backends.search_api('cached query')

        self.assertEqual(urlopen.call_count, 1)
        self.assertEqual(first, second)

    def test_keys_never_reach_the_results_or_the_logs(self):
        payload = _serper_payload('https://example.com/a')

        with patch.object(
            search_backends.urllib.request,
            'urlopen',
            return_value=_FakeResponse(payload),
        ), patch.object(
            search_backends, 'TavilyBackend'
        ) as tavily_cls:
            tavily_cls.return_value.available = True
            tavily_cls.return_value.name = 'tavily'
            tavily_cls.return_value.search.side_effect = web._WebError(
                'HTTP 429 from api.tavily.com'
            )
            with self.assertLogs('jarvis.tools.search', level='INFO') as logs:
                results, backend, _ = search_backends.search_api(
                    'key leak check', use_cache=False
                )

        self.assertEqual(backend, 'serper')
        text = json.dumps(results) + '\n'.join(logs.output)
        self.assertNotIn('serper-secret-key', text)
        self.assertNotIn('tvly-secret-key', text)


class NoKeyTests(unittest.TestCase):
    def setUp(self):
        super().setUp()
        search_backends.clear_cache()
        patcher = patch.dict(
            'os.environ', {'TAVILY_API_KEY': '', 'SERPER_API_KEY': ''}
        )
        patcher.start()
        self.addCleanup(patcher.stop)

    def tearDown(self):
        search_backends.clear_cache()
        super().tearDown()

    def test_no_keys_means_no_api_call_and_no_crash(self):
        with patch.object(
            search_backends, '_stored_key', return_value=''
        ), patch.object(
            web, '_tavily_key', return_value=''
        ), patch.object(
            search_backends.urllib.request,
            'urlopen',
            side_effect=AssertionError('unexpected network call'),
        ):
            results, backend, reason = search_backends.search_api(
                'no keys here', use_cache=False
            )

        self.assertEqual(results, [])
        self.assertIsNone(backend)
        self.assertEqual(reason, '')

    def test_search_web_still_answers_without_keys(self):
        def fetch(url, *args, **kwargs):
            raise web._WebError('HTTP 429 from www.bing.com')

        def fake_ddg(query, endpoint, deadline):
            return [{
                'title': 'Example', 'url': 'https://example.com/a',
                'snippet': 'snippet', 'published': '',
            }]

        with patch.object(web, '_http_request', side_effect=fetch), \
             patch.object(web, '_tavily_key', return_value=''), \
             patch.object(search_backends, '_stored_key', return_value=''), \
             patch.object(web, '_ddg_search', side_effect=fake_ddg), \
             patch.object(web, '_wiki_group', return_value=([], [], False)):
            out = web._search_web('example topic')

        self.assertIn('https://example.com/a', out)
        self.assertNotIn('Error', out)


class RankingTests(unittest.TestCase):
    def test_official_school_site_ranks_above_news_and_wiki(self):
        results = [
            {'title': 'News', 'url': 'https://detik.com/a', 'published': ''},
            {'title': 'Wiki', 'url': 'https://id.wikipedia.org/wiki/SMK'},
            {'title': 'Official', 'url': 'https://smkn1sby.sch.id/ppdb'},
        ]

        ranked = search_backends.rank(results, recent=False)

        self.assertEqual(ranked[0]['url'], 'https://smkn1sby.sch.id/ppdb')
        self.assertEqual(ranked[0]['source_type'], 'official')
        self.assertEqual(ranked[1]['source_type'], 'news')
        self.assertEqual(ranked[2]['source_type'], 'wiki')

    def test_recent_news_is_ordered_newest_first_after_official(self):
        results = [
            {'title': 'Old news', 'url': 'https://detik.com/old',
             'published': '2026-11-01'},
            {'title': 'New news', 'url': 'https://detik.com/new',
             'published': '2026-11-20'},
        ]

        ranked = search_backends.rank(results, recent=True)

        self.assertEqual(ranked[0]['url'], 'https://detik.com/new')

    def test_source_type_covers_government_and_academic_hosts(self):
        cases = {
            'https://kemdikbud.go.id/x': 'official',
            'https://its.ac.id/x': 'official',
            'https://www.usa.gov/x': 'official',
            'https://example.com/x': 'other',
        }

        for url, expected in cases.items():
            self.assertEqual(search_backends.source_type(url), expected, url)


class FetchPageTests(unittest.TestCase):
    ARTICLE = (
        '<html><head><title>PPDB</title>'
        '<script>var tracking = 1;</script></head><body>'
        '<nav>Home | Contact</nav>'
        '<article><h1>PPDB 2026</h1>'
        '<p>' + 'Pendaftaran dibuka ' * 40 + '</p></article>'
        '<footer>Copyright</footer></body></html>'
    )

    def _fetch(self, body=None, headers=None):
        page = (body if body is not None else self.ARTICLE).encode('utf-8')

        def http_request(url, *args, **kwargs):
            return url, headers or {'content-type': 'text/html'}, page

        return http_request

    def test_clean_text_is_returned_and_clipped(self):
        with patch.object(web, '_robots_allows', return_value=True), \
             patch.object(
                 web, '_http_request', side_effect=self._fetch()
             ) as request:
            out = web._fetch_page('https://smkn1sby.sch.id/ppdb', max_chars=600)

        self.assertIn('PPDB 2026', out)
        self.assertNotIn('<script', out)
        self.assertNotIn('var tracking', out)
        self.assertIn('smkn1sby.sch.id/ppdb', out)
        deadline = request.call_args[1]['deadline']
        self.assertLessEqual(deadline - time.monotonic(), 10.5)

    def test_non_http_urls_are_refused_without_a_request(self):
        with patch.object(
            web, '_http_request', side_effect=AssertionError('no request')
        ):
            out = web._fetch_page('file:///C:/Windows/win.ini')

        self.assertIn('http:// or https://', out)

    def test_robots_txt_disallow_is_reported(self):
        with patch.object(web, '_robots_allows', return_value=False), \
             patch.object(
                 web, '_http_request', side_effect=AssertionError('no request')
             ), patch.object(
                 search_backends, '_stored_key', return_value=''
             ), patch.dict(
                 'os.environ', {'TAVILY_API_KEY': ''}
             ), patch.object(
                 web, '_tavily_key', return_value=''
             ):
            out = web._fetch_page('https://example.com/private')

        self.assertIn('robots.txt', out)

    def test_robots_txt_is_consulted_for_allowed_pages(self):
        robots = 'User-agent: *\nDisallow: /private\n'

        def http_request(url, *args, **kwargs):
            if url.endswith('/robots.txt'):
                return url, {'content-type': 'text/plain'}, robots.encode()
            return url, {'content-type': 'text/html'}, b'<p>Page body.</p>'

        with patch.object(web, '_ROBOTS_CACHE', {}), \
             patch.object(web, '_http_request', side_effect=http_request):
            self.assertTrue(web._robots_allows('https://example.com/public', 9e9))
            self.assertFalse(
                web._robots_allows('https://example.com/private', 9e9)
            )

    def test_empty_page_reports_no_readable_text(self):
        with patch.object(web, '_robots_allows', return_value=True), \
             patch.object(
                 web, '_http_request',
                 side_effect=self._fetch(body='<html><body></body></html>'),
             ), patch.object(
                 web, '_tavily_key', return_value=''
             ), patch.dict(
                 'os.environ', {'TAVILY_API_KEY': ''}
             ):
            out = web._fetch_page('https://example.com/empty')

        self.assertIn('Error reading', out)


if __name__ == '__main__':
    unittest.main()

"""Tavily and Serper search backends with a fail-through chain.

Both backends speak JSON over HTTPS and return the same dict shape the keyless
backends in `jarvis.tools.web` use, plus a `source_type` tag so official pages
can rank above news and community results. Keys are read from the environment
first, then from the existing Windows Credential Manager store; a backend
without a key is skipped instead of failing the search.
"""

import json
import logging
import os
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone

from jarvis.observability import log_event
from jarvis.tools.web import (
    MAX_BODY_BYTES,
    TOTAL_TIMEOUT,
    USER_AGENT,
    _WebError,
    _clip,
    _failure_label,
    _published_at,
    _published_label,
    _remaining,
)

logger = logging.getLogger('jarvis.tools.search')

TAVILY_URL = 'https://api.tavily.com/search'
TAVILY_EXTRACT_URL = 'https://api.tavily.com/extract'
SERPER_SEARCH_URL = 'https://google.serper.dev/search'
SERPER_NEWS_URL = 'https://google.serper.dev/news'

BACKEND_RESULTS = 5
CACHE_TTL_SECONDS = 600
CACHE_MAX_ENTRIES = 64

OFFICIAL_SUFFIXES = ('.sch.id', '.go.id', '.ac.id', '.gov')
# Host fragments that mark an article feed rather than a reference page.
NEWS_HOST_HINTS = (
    'news.', 'detik.', 'kompas.', 'tribunnews.', 'jawapos.', 'cnnindonesia.',
    'kumparan.', 'antaranews.', 'tempo.', 'bbc.', 'reuters.', 'cnn.com',
)


def source_type(url):
    """Classify a result URL: official, news, wiki or other."""
    try:
        host = (urllib.parse.urlsplit(url or '').hostname or '').lower()
    except ValueError:
        return 'other'
    if not host:
        return 'other'
    if host.startswith('www.'):
        host = host[4:]
    if host.endswith(OFFICIAL_SUFFIXES):
        return 'official'
    if host == 'wikipedia.org' or host.endswith('.wikipedia.org'):
        return 'wiki'
    for hint in NEWS_HOST_HINTS:
        if host.startswith(hint) or host.endswith('.' + hint):
            return 'news'
    return 'other'


def _key_from_env(name):
    return (os.environ.get(name) or '').strip()


def _stored_key(provider):
    """The single Tavily accessor lives in `web`; Serper reads the store."""
    try:
        if provider == 'tavily':
            from jarvis.tools import web as web_module

            return (web_module._tavily_key() or '').strip()

        from jarvis.llm.credentials import get_search_key

        return (get_search_key(provider) or '').strip()
    except Exception:
        return ''


def _resolve_key(env_name, provider, key):
    if key is not None:
        return str(key).strip()
    from_env = _key_from_env(env_name)
    if from_env:
        return from_env
    return _stored_key(provider)


class _StatusError(_WebError):
    """An HTTP error that kept its status code so a key test can label it."""

    def __init__(self, code, host):
        super().__init__(f'HTTP {code} from {host}')
        self.code = code


def _post_json(url, body, headers, deadline):
    payload = json.dumps(body).encode('utf-8')
    request = urllib.request.Request(
        url,
        data=payload,
        method='POST',
        headers={
            'Content-Type': 'application/json',
            'Accept': 'application/json',
            'User-Agent': USER_AGENT,
            **headers,
        },
    )
    host = urllib.parse.urlsplit(url).hostname or 'backend'
    try:
        with urllib.request.urlopen(request, timeout=_remaining(deadline)) as response:
            raw = response.read(MAX_BODY_BYTES)
    except urllib.error.HTTPError as exc:
        raise _StatusError(exc.code, host) from exc
    except urllib.error.URLError as exc:
        raise _WebError(f'network error from {host}: {exc.reason}') from exc
    except OSError as exc:
        raise _WebError(f'network error from {host}: {exc}') from exc
    try:
        return json.loads(raw.decode('utf-8', 'replace'))
    except ValueError as exc:
        raise _WebError(f'{host} did not return JSON') from exc


class TavilyBackend:
    """Tavily search; the HTTP shape lives in `jarvis.tools.web._tavily_search`."""

    name = 'tavily'

    def __init__(self, key=None):
        self.key = _resolve_key('TAVILY_API_KEY', 'tavily', key)

    @property
    def available(self):
        return bool(self.key)

    def search(self, query, recent=False, deadline=None):
        from jarvis.tools import web as web_module

        deadline = deadline or (time.monotonic() + TOTAL_TIMEOUT)
        results = web_module._tavily_search(query, self.key, deadline, news=recent)
        cleaned = []
        for item in results:
            url = str(item.get('url') or '')
            if not url.startswith(('http://', 'https://')):
                continue
            cleaned.append({
                'title': _clip(item.get('title'), 300),
                'url': url,
                'snippet': _clip(item.get('snippet'), 1200),
                'published': _published_label(item.get('published')),
                'source': 'Tavily',
            })
        return cleaned[:BACKEND_RESULTS]


class SerperBackend:
    """POST https://google.serper.dev/search (or /news) with an API key header."""

    name = 'serper'

    def __init__(self, key=None):
        self.key = _resolve_key('SERPER_API_KEY', 'serper', key)

    @property
    def available(self):
        return bool(self.key)

    def search(self, query, recent=False, deadline=None):
        deadline = deadline or (time.monotonic() + TOTAL_TIMEOUT)
        url = SERPER_NEWS_URL if recent else SERPER_SEARCH_URL
        body = {'q': query, 'gl': 'id', 'hl': 'id', 'num': BACKEND_RESULTS}
        data = _post_json(url, body, {'X-API-KEY': self.key}, deadline)
        items = (data.get('news') if recent else data.get('organic')) or []
        results = []
        for item in items[:BACKEND_RESULTS]:
            link = str(item.get('link') or '')
            if not link.startswith(('http://', 'https://')):
                continue
            results.append({
                'title': _clip(item.get('title'), 300),
                'url': link,
                'snippet': _clip(item.get('snippet'), 1200),
                'published': _published_label(item.get('date')),
                'source': _clip(item.get('source'), 80) or 'Google',
            })
        return results


def extract_pages(urls, key, deadline=None):
    """Tavily /extract fallback for pages the direct reader cannot open."""
    deadline = deadline or (time.monotonic() + TOTAL_TIMEOUT)
    if not urls:
        return []
    key = _resolve_key('TAVILY_API_KEY', 'tavily', key)
    if not key:
        return []
    body = {'urls': list(urls)[:5]}
    data = _post_json(
        TAVILY_EXTRACT_URL, body, {'Authorization': f'Bearer {key}'}, deadline
    )
    pages = []
    for item in data.get('results') or []:
        content = _clip(item.get('raw_content'), 6000)
        if content:
            pages.append({'url': str(item.get('url') or ''), 'content': content})
    return pages


def rank(results, recent=False):
    """Tag `source_type` and order official first (news by date when recent)."""
    ordered = [dict(item) for item in results or []]
    for item in ordered:
        item['source_type'] = source_type(item.get('url'))

    def sort_key(item):
        official = 0 if item['source_type'] == 'official' else 1
        if not recent:
            return (official, 0)
        news = 0 if item['source_type'] == 'news' else 1
        published = _published_at(item.get('published'))
        stamp = -published.timestamp() if published else float('inf')
        return (official, news, stamp)

    ordered.sort(key=sort_key)
    return ordered


_CACHE = {}
_CACHE_LOCK = threading.Lock()


def _cache_get(key):
    with _CACHE_LOCK:
        entry = _CACHE.get(key)
        if not entry:
            return None
        expires, value = entry
        if expires < time.monotonic():
            _CACHE.pop(key, None)
            return None
        return value


def _cache_put(key, value):
    with _CACHE_LOCK:
        if len(_CACHE) >= CACHE_MAX_ENTRIES:
            oldest = min(_CACHE, key=lambda name: _CACHE[name][0])
            _CACHE.pop(oldest, None)
        _CACHE[key] = (time.monotonic() + CACHE_TTL_SECONDS, value)


def clear_cache():
    with _CACHE_LOCK:
        _CACHE.clear()


_keyless_notice_pending = False


def _mark_keyless():
    global _keyless_notice_pending
    _keyless_notice_pending = True


def take_keyless_notice():
    """True at most once per session, after a search ran with no API key."""
    global _keyless_notice_pending
    pending = _keyless_notice_pending
    _keyless_notice_pending = False
    return pending


def search_api(query, recent=False, deadline=None, use_cache=True):
    """Run Tavily then Serper: `(results, backend, fallback_reason)`.

    A missing key skips that backend. An error, rate limit or empty answer
    falls through to the next one; an empty result list with no backend means
    the caller should use its keyless path.
    """
    query = (query or '').strip()
    if not query:
        return [], None, 'empty query'
    deadline = deadline or (time.monotonic() + TOTAL_TIMEOUT)
    cache_key = (query.lower(), bool(recent))
    if use_cache:
        cached = _cache_get(cache_key)
        if cached is not None:
            return cached

    reason = ''
    backends = [backend for backend in (TavilyBackend(), SerperBackend()) if backend.available]
    if not backends:
        _mark_keyless()
    for backend in backends:
        started = time.monotonic()
        try:
            results = backend.search(query, recent=recent, deadline=deadline)
        except Exception as exc:
            reason = f'{backend.name}: {_failure_label(exc)}'
            log_event(
                logger, 'search.backend', backend=backend.name, n_results=0,
                ms=round((time.monotonic() - started) * 1000),
                fallback_reason=reason, ok=False,
            )
            logger.warning('search backend %s failed', backend.name, exc_info=True)
            continue
        log_event(
            logger, 'search.backend', backend=backend.name,
            n_results=len(results),
            ms=round((time.monotonic() - started) * 1000),
            fallback_reason=reason or None, ok=bool(results),
        )
        if results:
            outcome = (results, backend.name, reason)
            if use_cache:
                _cache_put(cache_key, outcome)
            return outcome
        reason = f'{backend.name}: empty'

    outcome = ([], None, reason)
    if use_cache:
        _cache_put(cache_key, outcome)
    return outcome


def test_key(provider, key=None, deadline=None):
    """One minimal request: `(state, message)`.

    state: 'valid' | 'invalid' | 'quota' | 'network'. The message never
    contains the key.
    """
    deadline = deadline or (time.monotonic() + TOTAL_TIMEOUT)
    if provider == 'tavily':
        resolved = _resolve_key('TAVILY_API_KEY', 'tavily', key)
        url = TAVILY_URL
        body = {
            'query': 'jarvis key check',
            'max_results': 1,
            'search_depth': 'basic',
            'topic': 'general',
        }
        headers = {'Authorization': f'Bearer {resolved}'}
    elif provider == 'serper':
        resolved = _resolve_key('SERPER_API_KEY', 'serper', key)
        url = SERPER_SEARCH_URL
        body = {'q': 'jarvis key check', 'num': 1, 'gl': 'id', 'hl': 'id'}
        headers = {'X-API-KEY': resolved}
    else:
        return 'invalid', f'Unknown search provider: {provider}'
    if not resolved:
        return 'invalid', f'No {provider} key is set yet.'

    try:
        _post_json(url, body, headers, deadline)
    except _StatusError as exc:
        if exc.code in (401, 403):
            return 'invalid', f'{provider} rejected this key (HTTP {exc.code}).'
        if exc.code == 429:
            return 'quota', f'{provider} quota or rate limit reached (HTTP 429).'
        return 'network', f'{provider} answered HTTP {exc.code}.'
    except _WebError as exc:
        return 'network', f'Could not reach {provider}: {_failure_label(exc)}.'
    return 'valid', f'{provider} key works.'

"""Browser helpers: open a URL, run a web search."""

import webbrowser
import urllib.parse
from jarvis.tools.registry import register, SAFE


@register(
    {
        'type': 'function',
        'function': {
            'name': 'open_url',
            'description': 'Open a specific URL in the default web browser',
            'parameters': {
                'type': 'object',
                'properties': {
                    'url': {'type': 'string', 'description': 'The URL to navigate to'}
                },
                'required': ['url']
            }
        }
    },
    risk=SAFE,
)
def _open_url(url):
    if not url.startswith(('http://', 'https://')):
        url = 'https://' + url
    webbrowser.open(url)
    return f'Navigating to {url}, Master.'


@register(
    {
        'type': 'function',
        'function': {
            'name': 'search_web',
            'description': 'Search the web using the default browser and Google',
            'parameters': {
                'type': 'object',
                'properties': {
                    'query': {'type': 'string', 'description': 'Search terms or query'}
                },
                'required': ['query']
            }
        }
    },
    risk=SAFE,
)
def _search_web(query):
    import urllib.parse
    url = f'https://www.google.com/search?q={urllib.parse.quote(query)}'
    webbrowser.open(url)
    return f'Dispatched search for "{query}" in your default browser, Master.'

"""Print what each search backend returns for the same fixed queries.

Read-only benchmark for tuning result quality: no pass/fail, no scores. Run it
from the repo root:

    python scripts/search_benchmark.py
    python scripts/search_benchmark.py --backend serper
    python scripts/search_benchmark.py --recent

Keys are read the same way the app reads them: `TAVILY_API_KEY` /
`SERPER_API_KEY` from the environment, then the Windows Credential Manager.
A backend without a key is reported and skipped.
"""

import argparse
import logging
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from jarvis.tools import search_backends, web  # noqa: E402

QUERIES = (
    'SMK Negeri 1 Surabaya',
    'PPDB SMK Negeri 1 Surabaya 2026',
    'Kurikulum Merdeka terbaru',
    'harga iPhone 17 Indonesia',
    'jadwal BRI Liga 1 pekan ini',
    'Gemini 3 rilis',
    'cuaca Surabaya hari ini',
    'sejarah Kerajaan Majapahit',
    'lowongan kerja software engineer Surabaya',
    'hasil Pemilu Indonesia terbaru',
)

TOP = 5


def _print_row(number, item):
    print(f'  {number}. {web._clip(item.get("title"), 100)}')
    print(f'     {web._clip(item.get("url"), 160)}')
    print(
        f'     type={item.get("source_type") or search_backends.source_type(item.get("url"))}'
        f' date={item.get("published") or "-"}'
    )


def _run_api(name, backend_cls, query, recent):
    backend = backend_cls()
    if not backend.available:
        print(f'  [{name}] skipped: no key')
        return
    started = time.monotonic()
    try:
        results = backend.search(query, recent=recent)
    except Exception as exc:
        print(f'  [{name}] failed: {type(exc).__name__}: {exc}')
        return
    elapsed = round((time.monotonic() - started) * 1000)
    print(f'  [{name}] {len(results)} results in {elapsed} ms')
    for number, item in enumerate(results[:TOP], 1):
        _print_row(number, item)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        '--backend',
        choices=('all', 'tavily', 'serper', 'keyless'),
        default='all',
        help='which backend to run (default: all)',
    )
    parser.add_argument(
        '--recent', action='store_true', help='ask for recent/news results'
    )
    args = parser.parse_args(argv)

    # The keyless path logs each blocked endpoint with a traceback; this
    # script reports per-backend status itself, so keep the table readable.
    for name in ('jarvis.tools.web', 'jarvis.tools.search'):
        logging.getLogger(name).setLevel(logging.ERROR)

    print(f'{len(QUERIES)} queries, top {TOP}, recent={args.recent}\n')
    for index, query in enumerate(QUERIES, 1):
        print(f'[{index}/{len(QUERIES)}] {query}')
        if args.backend in ('all', 'tavily'):
            _run_api('tavily', search_backends.TavilyBackend, query, args.recent)
        if args.backend in ('all', 'serper'):
            _run_api('serper', search_backends.SerperBackend, query, args.recent)
        if args.backend in ('all', 'keyless'):
            started = time.monotonic()
            output = web._search_web(query, recent=args.recent)
            elapsed = round((time.monotonic() - started) * 1000)
            print(f'  [keyless tool output] {len(output)} chars in {elapsed} ms')
            print('  ' + output.replace('\n', '\n  ')[:1500])
        print()
    return 0


if __name__ == '__main__':
    raise SystemExit(main())

"""Turn live web results into a grounded search answer.

The model never writes the final search answer directly: the controller
collects the tool output, this module builds a short source block with dates
and relative ages, and a dedicated tool-less completion writes the answer.
Formatting and judgment checks are deterministic, so the same pipeline runs
for every provider.
"""

import logging
import re
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from urllib.parse import urlsplit

from jarvis.translation import detect_language


logger = logging.getLogger('jarvis.search_answer')

SOURCE_LIMIT = 6
SNIPPET_LIMIT = 400

_META = (
    r'(?:results?|sources?|articles?|headlines?|information|claims?|data|'
    r'news|stories|reports)'
)
_JUDGMENT = (
    r'(?:fake|fabricated|future[- ]dated|from the future|not real|unreal|'
    r'unverified|not verified|cannot be verified|can\'t be verified|'
    r'suspicious|coordinated narrative|hoax|fictional)'
)
_ID_META = (
    r'(?:hasil|sumber|berita|artikel|informasi|data|klaim|tulisan|laporan)'
)
_ID_JUDGMENT = (
    r'(?:palsu|tidak nyata|dikarang|belum terjadi|tidak terverifikasi|'
    r'tidak dapat diverifikasi|mencurigakan|tidak kredibel|fiksi|hoaks)'
)
_LEGIT_MARKERS = (
    'arrest', 'arrested', 'spread', 'spreading',
    'misinformation', 'disinformation', 'rumor', 'rumour', 'scam', 'fraud',
    'satire', 'parody', 'menangkap', 'penangkapan', 'menyebarkan', 'menyebar',
    'disebar', 'tersebar', 'misinformasi', 'disinformasi', 'gosip', 'penipuan',
    'penipu', 'polisi', 'parodi',
)


def _clip(text, limit):
    text = ' '.join(str(text or '').split())
    if len(text) <= limit:
        return text
    return text[:max(0, limit - 3)].rstrip() + '...'


def _site_from_url(url):
    try:
        host = (urlsplit(url).hostname or '').lower()
    except ValueError:
        return ''
    return host[4:] if host.startswith('www.') else host


def _current_label(now):
    offset = now.strftime('%z')
    if offset:
        offset = f'UTC{offset[:3]}:{offset[3:]}'
    zone = now.tzname() or 'local time'
    return f"{now.strftime('%A, %d %B %Y, %H:%M')} ({zone}, {offset})"


def _parse_date(value, now):
    text = _clip(value, 80)
    if not text:
        return None
    for fmt in ('%Y-%m-%d %H:%M %Z', '%Y-%m-%d %H:%M', '%Y-%m-%d',
                '%d %b %Y', '%d %B %Y'):
        try:
            parsed = datetime.strptime(text, fmt)
        except ValueError:
            continue
        if fmt.endswith('%Z'):
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed.astimezone(now.tzinfo)
    try:
        parsed = parsedate_to_datetime(text)
    except (TypeError, ValueError):
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(now.tzinfo)


def _relative_age(when, now):
    if when is None:
        return ''
    days = (when.date() - now.date()).days
    if days == 0:
        return 'today'
    if days == 1:
        return 'tomorrow'
    if days == -1:
        return 'yesterday'
    if days > 0:
        return f'in {days} days'
    return f'{-days} days ago'


def _date_label(source, now, voice=False):
    when = source.get('retrieved_at') or _parse_date(source.get('published'), now)
    if when is None:
        return 'date not provided'
    if source.get('retrieved_at'):
        if voice:
            return f'retrieved {when.strftime("%A")}'
        return f'retrieved {when.strftime("%d %b %Y")}, {_relative_age(when, now)}'
    if voice:
        return when.strftime('%A')
    return f'{when.strftime("%d %b %Y")}, {_relative_age(when, now)}'


def parse_search_output(text):
    """Parse the compact text returned by search_web into source dicts."""
    sources = []
    current = None
    for raw in str(text or '').splitlines():
        line = raw.strip()
        if line.startswith('Answer from'):
            break
        match = re.match(r'^\[(\d+)\]\s+(.*)$', line)
        if match:
            if current:
                sources.append(current)
            current = {
                'title': match.group(2).strip(),
                'url': '',
                'source': '',
                'published': '',
                'snippet': '',
            }
            continue
        if current is None:
            continue
        low = line.lower()
        if low.startswith('url:'):
            current['url'] = line[4:].strip()
        elif low.startswith('source:'):
            current['source'] = line[7:].strip()
        elif low.startswith('published:'):
            current['published'] = line[10:].strip()
        elif low.startswith('snippet:'):
            current['snippet'] = line[8:].strip()
    if current:
        sources.append(current)

    results = []
    for item in sources:
        url = item['url']
        if not url.startswith(('http://', 'https://')):
            continue
        site = item['source'] or _site_from_url(url)
        item['site'] = site or 'unknown source'
        item['title'] = _clip(item['title'], 160) or item['site']
        item['snippet'] = _clip(item['snippet'], SNIPPET_LIMIT)
        results.append(item)
        if len(results) >= SOURCE_LIMIT:
            break
    return results


def parse_read_output(text, retrieved_at):
    """Parse read_url output into a single retrieved-page source."""
    text = str(text or '')
    match = re.match(r'Page content from (\S+)', text.strip())
    if not match:
        return []
    url = match.group(1)
    if not url.startswith(('http://', 'https://')):
        return []
    body = text.split('\n\n', 1)[1] if '\n\n' in text else ''
    lines = [line.strip() for line in body.splitlines() if line.strip()]
    title = _clip(lines[0], 120) if lines else ''
    return [{
        'site': _site_from_url(url) or 'unknown source',
        'title': title or _site_from_url(url) or 'Retrieved page',
        'url': url,
        'snippet': _clip(body, SNIPPET_LIMIT),
        'published': '',
        'retrieved_at': retrieved_at,
    }]


def sources_from_tool_output(tool_name, result, retrieved_at):
    text = str(result or '')
    if not text or text.startswith('Error'):
        return []
    if tool_name == 'search_web':
        return parse_search_output(text)
    if tool_name == 'read_url':
        return parse_read_output(text, retrieved_at)
    return []


def build_source_block(sources, now, voice=False):
    lines = []
    for index, source in enumerate(sources[:SOURCE_LIMIT], 1):
        lines.append(f'{index}. Site: {source.get("site") or "unknown source"}')
        lines.append(f'   Title: {_clip(source.get("title"), 160)}')
        lines.append(f'   Date: {_date_label(source, now, voice)}')
        if source.get('snippet'):
            lines.append(f'   Snippet: {_clip(source["snippet"], SNIPPET_LIMIT)}')
    return '\n'.join(lines)


def _language_name(language):
    return 'Indonesian' if language == 'id' else 'English'


def build_composer_messages(question, language, sources, now, voice=False,
                            strict=False):
    label = _current_label(now)
    if strict:
        system = (
            f'Answer only from the sources below. Today is {label}. '
            'This date overrides any belief about today. Attribute every '
            'claim to its site and date. Never call the results fake, '
            'fabricated, future-dated, suspicious, or unverified. Never add '
            'a credibility assessment. No tables, pipe characters, horizontal '
            'rules, or headers. Write flowing prose. If sources disagree, '
            'report both. If results are thin, say what is missing. Reply in '
            f'{_language_name(language)}.'
        )
    else:
        system = (
            'You write the final answer from live web results. Follow these '
            'rules exactly.\n'
            f'- Today is {label}. This date overrides any belief you have '
            'about today. These results are current.\n'
            '- Report what the sources say. Attribute every claim inline to '
            'its site and date, for example "According to Reuters on 13 '
            'November, ...".\n'
            '- Never call the results fake, fabricated, future-dated, '
            'suspicious, or unverified. Never add a credibility or '
            'reliability assessment.\n'
            '- Never contradict the results with training knowledge.\n'
            '- If sources disagree, report each with attribution. If results '
            'are thin, say what was found and what was not.\n'
            '- Write flowing prose. No tables, no pipe characters, no '
            'horizontal rules, no headers.\n'
            '- News questions get 2-4 short paragraphs, one per development, '
            'and a final sentence on what is unclear or missing. Match the '
            'length to the question.\n'
            f'- Reply in {_language_name(language)}.'
        )
    if voice:
        system += (
            '\n- Voice mode: use short sentences. Say "Reuters reported on '
            'Friday" instead of full dates.'
        )
    user = (
        f'Retrieved live from the web on {label}. These results are current.\n\n'
        f'Question: {question}\n'
        f'Reply language: {_language_name(language)}\n\n'
        f'Sources:\n{build_source_block(sources, now, voice)}'
    )
    return [
        {'role': 'system', 'content': system},
        {'role': 'user', 'content': user},
    ]


def _is_table_separator(line):
    cells = [cell.strip() for cell in line.strip().strip('|').split('|')]
    return bool(cells) and all(
        re.match(r'^:?-{2,}:?$', cell) for cell in cells
    )


def _split_row(line):
    return [cell.strip() for cell in line.strip().strip('|').split('|')]


def sanitize_format(text):
    """Convert markdown tables, headers, rules, and pipes to plain prose."""
    text = str(text or '').replace('\r\n', '\n').replace('\r', '\n')
    lines = text.split('\n')
    out = []
    index = 0
    while index < len(lines):
        line = lines[index].rstrip()
        stripped = line.strip()
        if re.match(r'^([-*_]\s*){3,}$', stripped):
            index += 1
            continue
        if stripped and '|' in stripped and index + 1 < len(lines) and \
                _is_table_separator(lines[index + 1]):
            header = _split_row(stripped)
            index += 2
            while index < len(lines) and '|' in lines[index] and \
                    lines[index].strip():
                cells = _split_row(lines[index])
                pairs = [
                    f'{head}: {cell}'
                    for head, cell in zip(header, cells) if head and cell
                ]
                out.append('; '.join(pairs) + '.' if pairs else '')
                index += 1
            continue
        if re.match(r'^[\s|:-]+$', stripped) and '|' in stripped:
            index += 1
            continue
        if stripped.startswith('#'):
            stripped = stripped.lstrip('#').strip()
        if '|' in stripped:
            stripped = '; '.join(
                part.strip() for part in stripped.split('|') if part.strip()
            )
        stripped = stripped.replace('**', '').replace('__', '').replace('`', '')
        out.append(stripped)
        index += 1
    text = '\n'.join(out)
    text = re.sub(r'\n{3,}', '\n\n', text)
    return text.strip()


def _sentences(text):
    return [part.strip() for part in re.split(r'(?<=[.!?])\s+|\n+', text)
            if part.strip()]


def _has_meta(sentence):
    return bool(re.search(_META, sentence, re.I) or
                re.search(_ID_META, sentence, re.I))


def _legitimate_report(sentence):
    """True when the sentence reports on fake news instead of judging it."""
    low = sentence.lower()
    if any(marker in low for marker in _LEGIT_MARKERS):
        return True
    return bool(re.search(r'\b(?:about|regarding|covering|discuss(?:es|ed)?|'
                          r'membahas|mengenai|tentang)\b', low))


def has_judgment(text):
    """True when the model judges the retrieved results themselves."""
    for sentence in _sentences(str(text or '')):
        low = sentence.lower()
        if _legitimate_report(low):
            continue
        if re.search(r'\b(?:future[- ]dated|from the future|coordinated '
                     r'narrative)\b', low):
            return True
        if re.search(r'\b(?:\d+|a few|several)\s+(?:days?|weeks?|months?|'
                     r'years?)\s+from now\b', low) and _has_meta(low):
            return True
        if re.search(r'(?:credibility|reliability).{0,30}(?:assessment|score|'
                     r'rating|check)|(?:assessment|score|rating|check).{0,30}'
                     r'(?:credibility|reliability)', low):
            return True
        if re.search(r'(?:cannot|can\'t|could not|unable to|not able to).{0,30}'
                     r'verif(?:y|ied)', low) and _has_meta(low):
            return True
        if re.search(rf'{_META}.{{0,60}}\b(?:is|are|was|were|seem|seems|look|'
                     rf'looks|appear|appears)\b.{{0,40}}{_JUDGMENT}', low):
            return True
        if re.search(rf'{_JUDGMENT}.{{0,40}}{_META}', low) and not \
                _legitimate_report(low):
            return True
        if re.search(rf'{_ID_META}.{{0,60}}\b(?:adalah|ini|itu|merupakan|'
                     rf'tampak|terlihat)\b.{{0,40}}{_ID_JUDGMENT}', low):
            return True
        if re.search(rf'{_ID_JUDGMENT}.{{0,40}}{_ID_META}', low):
            return True
        if re.search(r'(?:penilaian|menilai)\s+kredibilitas', low):
            return True
        if re.search(r'\b(?:\d+|beberapa)\s+(?:hari|minggu|bulan|tahun)\s+'
                     r'dari sekarang\b', low) and _has_meta(low):
            return True
    return False


def language_ok(text, language):
    if language not in ('id', 'en'):
        return True
    detected = detect_language(text)
    return detected in (None, language)


def fallback_digest(sources, language, now, voice=False):
    if language == 'id':
        if not sources:
            return 'Saya tidak menemukan hasil web yang bisa dipakai, Master.'
        lines = []
        for source in sources[:SOURCE_LIMIT]:
            date = _date_label(source, now, voice)
            text = source.get('title') or source.get('snippet') or ''
            lines.append(
                f'Menurut {source.get("site") or "sumber ini"} ({date}): '
                f'{_clip(text, 240)}'
            )
        lines.append(
            'Detail selengkapnya bisa dibaca dari tautan sumber lewat read_url.'
        )
        return '\n\n'.join(lines)
    if not sources:
        return 'I could not find usable web results for that question, Master.'
    lines = []
    for source in sources[:SOURCE_LIMIT]:
        date = _date_label(source, now, voice)
        text = source.get('title') or source.get('snippet') or ''
        lines.append(
            f'According to {source.get("site") or "this source"} ({date}): '
            f'{_clip(text, 240)}'
        )
    lines.append('More detail is available from the linked pages via read_url.')
    return '\n\n'.join(lines)


def compose(agent, question, language, sources, now, voice=False):
    """Compose, validate, retry once, then use the deterministic digest."""
    sources = list(sources or [])[:SOURCE_LIMIT]
    if not sources:
        return fallback_digest([], language, now, voice)

    messages = build_composer_messages(
        question, language, sources, now, voice, strict=False)
    logger.info('search composer system prompt: %s', messages[0]['content'])
    logger.info('search composer user prompt: %s', messages[1]['content'])
    try:
        response = agent._create_chat_completion(messages, tools=None)
        text = sanitize_format((response.text or '').strip())
    except Exception:
        logger.exception('search composer call failed')
        return fallback_digest(sources, language, now, voice)

    if text and not has_judgment(text) and language_ok(text, language):
        logger.info('search composer accepted first answer')
        return text

    strict = build_composer_messages(
        question, language, sources, now, voice, strict=True)
    logger.info('search composer retry prompt: %s', strict[0]['content'])
    try:
        response = agent._create_chat_completion(strict, tools=None)
        text = sanitize_format((response.text or '').strip())
    except Exception:
        logger.exception('search composer retry failed')
        return fallback_digest(sources, language, now, voice)

    if text and not has_judgment(text) and language_ok(text, language):
        logger.info('search composer accepted repaired answer')
        return text
    logger.warning('search composer rejected both answers; using digest')
    return fallback_digest(sources, language, now, voice)

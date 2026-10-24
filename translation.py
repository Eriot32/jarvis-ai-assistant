"""Small, dedicated translation boundary for voice interactions.

This module intentionally runs outside the AI prompt.  It detects Indonesian
speech text and translates it before the agent receives it, then translates the
agent's final reply back to Indonesian.
"""

import json
import urllib.parse
import urllib.request


class TranslationEngine:
    ENDPOINT = 'https://translate.googleapis.com/translate_a/single'

    def _translate(self, text, source, target):
        if not text or not text.strip():
            return text, source
        params = urllib.parse.urlencode({
            'client': 'gtx', 'sl': source, 'tl': target, 'dt': 't', 'q': text,
        })
        request = urllib.request.Request(
            f'{self.ENDPOINT}?{params}',
            headers={'User-Agent': 'JarvisDesktop/1.0'},
        )
        with urllib.request.urlopen(request, timeout=5) as response:
            payload = json.loads(response.read().decode('utf-8'))
        translated = ''.join(part[0] for part in payload[0] if part and part[0])
        detected_language = payload[2] if len(payload) > 2 and payload[2] else source
        return translated or text, detected_language

    def prepare_voice_input(self, text):
        """Return English text for the AI plus the user's original language."""
        try:
            translated, detected_language = self._translate(text, 'auto', 'en')
            if detected_language.lower().startswith('id'):
                return translated, 'id'
        except Exception:
            # A translation outage must never prevent a voice command from working.
            pass
        return text, 'en'

    def localize_reply(self, text, language):
        if language != 'id':
            return text
        try:
            translated, _ = self._translate(text, 'en', 'id')
            return translated
        except Exception:
            return text

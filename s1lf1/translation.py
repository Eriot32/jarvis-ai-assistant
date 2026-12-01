"""Language policy: reply language, and installed-voice matching for TTS.

There is no machine translation here any more. The previous version sent every
Indonesian voice command through Google Translate to English and then
translated the reply back, which cost a network round-trip per turn and
mangled app names, contact names, and tool arguments. Both models answer
Indonesian natively, so this module only decides which language the reply must
be written in (``auto`` follows the user's message, ``id``/``en`` force it)
and which installed speech voice can read that reply aloud.
"""

import re

LANGUAGE_LABELS = {
    'auto': 'Auto (follow my message)',
    'id': 'Indonesian',
    'en': 'English',
}

# Words that only appear in one of the two languages. App names, URLs, and
# technical identifiers are deliberately absent: they are not language
# evidence ("buka chrome terus search github" is Indonesian even though
# "search" came along for the ride).
INDONESIAN_WORDS = frozenset('''
    ada adalah aku anda apa apakah aja aplikasi banget belum bisa buat buatkan
    buka bukan dong dari dia di gimana hari ini ingin jam jangan kalau kalo
    kami kamu kan karena kapan ke kerjakan kita lagi lalu lanjut mana mau
    mereka minta nanti nggak gak enggak ini itu juga pada pakai permisi punya
    saja saya sebentar sekarang sedikit sudah tak tidak tolong terus tutup
    untuk ya yang
'''.split())

ENGLISH_WORDS = frozenset('''
    a about all an and are at be been but by can could do does did for from
    get give had has have he her here him his how i if in is it its just
    know like make me more my no not now of on one open or our please search
    she should show so some tell than that the their them then there these
    they this those time to today tomorrow up us was we were what when where
    which who why will with would you your
'''.split())

_TOKEN = re.compile(r'[a-z]+')

# SAPI reports the Indonesian LCID (0x0421) as a bare hex string.
INDONESIAN_LCIDS = frozenset({'421', '0421', '0x421', '0x0421'})
INDONESIAN_VOICE_MARKERS = ('indonesian', 'bahasa', 'id-id', 'andika', 'gadis')

VOICE_FALLBACK_NOTICE = (
    "By the way, Master: no Indonesian voice is installed, so I'll read "
    "Indonesian replies with my default voice. Add one in Windows speech "
    "settings if you'd like me to sound native."
)


def detect_language(text):
    """Return 'id', 'en', or None when the message carries no language signal.

    Counting marker words is enough for chat-sized input and needs no network
    call, so a typed or spoken request never waits on a translation service.
    """
    tokens = _TOKEN.findall((text or '').lower())
    if not tokens:
        return None
    indonesian = sum(1 for token in tokens if token in INDONESIAN_WORDS)
    english = sum(1 for token in tokens if token in ENGLISH_WORDS)
    if indonesian > english:
        return 'id'
    if english > indonesian:
        return 'en'
    return None


def resolve_language(preference, text, previous=None):
    """Apply the configured policy: 'auto' follows the message, 'id'/'en' force.

    ``previous`` is the last language used in this conversation, kept as the
    tie-breaker for messages with no language evidence ("ok", "3 + 4").
    """
    preference = (preference or 'auto').strip().lower()
    if preference in ('id', 'en'):
        return preference
    return detect_language(text) or previous or 'en'


def reply_directive(language):
    """The system-prompt line that pins the reply language for this turn."""
    if language == 'id':
        return (
            "Reply language: Indonesian (Bahasa Indonesia). Write the whole "
            "reply in natural Indonesian, even though this instruction is in "
            "English. Keep tool names, file paths, URLs, and code identifiers "
            "exactly as they are; do not translate them."
        )
    return (
        "Reply language: English. Write the whole reply in English; keep tool "
        "names, file paths, URLs, and code identifiers exactly as they are."
    )


def _voice_description(voice):
    try:
        return (voice.GetDescription() or '')
    except Exception:
        return ''


def pick_voice(voices, language):
    """Return the installed speech voice for ``language``, or None.

    None means "no matching voice": the caller keeps its default voice rather
    than failing the utterance.
    """
    if (language or '').strip().lower() != 'id':
        return None
    for voice in voices or ():
        description = _voice_description(voice).lower()
        try:
            lcid = (voice.GetAttribute('Language') or '').strip().lower()
        except Exception:
            lcid = ''
        if lcid in INDONESIAN_LCIDS or any(
                marker in description for marker in INDONESIAN_VOICE_MARKERS):
            return voice
    return None

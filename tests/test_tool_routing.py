"""Model-driven tool routing: contracts, dataset coverage, and controller flow.

The fake provider stands in for the model. It receives the tool schemas and
returns the tool calls the labeled case expects, so these tests exercise the
controller, history, contracts, and registry coverage without keyword routing
or real desktop actions.
"""
import json
import unittest
from unittest import mock

from jarvis import agent_controller as controller_module
from jarvis.agent_controller import AgentController
from jarvis.llm.base import LLMResponse, ToolCall
from jarvis.tools import TOOLS

TOOL_NAMES = {tool['function']['name'] for tool in TOOLS}


def case(case_id, lang, task, expect, near_miss_for=None, history=None,
         fallback_only=False):
    return {
        'id': case_id,
        'lang': lang,
        'task': task,
        'expect': expect,
        'near_miss_for': near_miss_for,
        'history': history or [],
        'fallback_only': fallback_only,
    }


CASES = [
    # One positive per registered tool, alternating English and Indonesian.
    case('en-open-app', 'en', 'Open Notepad for me.',
         [('open_application', {'app_name': 'notepad'})]),
    case('id-play-youtube', 'id', 'Putar lagu jazz di YouTube.',
         [('play_youtube', {'query': 'jazz'})]),
    case('en-whatsapp', 'en', 'Open my WhatsApp chat with Sarah.',
         [('open_whatsapp_contact', {'contact_name': 'Sarah'})]),
    case('id-discord', 'id', 'Buka kanal Discord gaming.',
         [('open_discord_channel', {'channel_name': 'gaming'})]),
    case('en-close-app', 'en', 'Close Chrome.',
         [('close_application', {'app_name': 'chrome'})]),
    case('id-scan-apps', 'id', 'Pindai aplikasi yang terpasang.',
         [('update_app_catalog', {})]),
    case('en-read-file', 'en', 'Read notes.txt.',
         [('read_file', {'path': 'notes.txt'})]),
    case('id-open-file', 'id', 'Buka laporan.pdf.',
         [('open_file', {'path': 'laporan.pdf'})]),
    case('en-write-file', 'en', 'Save this as rename.py on my desktop.',
         [('write_file', {'path': 'rename.py'})]),
    case('id-edit-file', 'id', 'Ganti port 8000 menjadi 9000 di config.py.',
         [('edit_file', {'path': 'config.py'})]),
    case('en-append-file', 'en', 'Append this line to log.txt.',
         [('append_file', {'path': 'log.txt'})]),
    case('id-scan-files', 'id', 'Cari file PDF di Downloads.',
         [('scan_files', {'directory': 'Downloads'})]),
    case('en-list-dir', 'en', 'List my Downloads folder.',
         [('list_directory', {'path': 'Downloads'})]),
    case('id-remember', 'id', 'Ingat nama proyek saya Apollo.',
         [('remember', {'key': 'proyek', 'value': 'Apollo'})]),
    case('en-recall', 'en', 'What is my Wi-Fi password?',
         [('recall', {'key': 'wifi'})]),
    case('id-run-command', 'id', 'Jalankan ipconfig.',
         [('run_command', {'command': 'ipconfig'})]),
    case('en-system-info', 'en', 'Check my RAM usage.',
         [('system_info', {})]),
    case('id-manage-process', 'id', 'Matikan proses chrome.exe.',
         [('manage_process', {'action': 'kill', 'target': 'chrome.exe'})]),
    case('en-clipboard', 'en', 'Copy this to my clipboard.',
         [('clipboard', {'action': 'set'})]),
    case('id-volume', 'id', 'Kecilkan volume.',
         [('set_volume', {'level': 30})]),
    case('en-reminder', 'en', 'Remind me in 10 minutes.',
         [('set_reminder', {'seconds': 600})]),
    case('id-time', 'id', 'Jam berapa sekarang?',
         [('get_datetime', {})]),
    case('en-lock', 'en', 'Lock my PC.',
         [('shutdown_system', {'action': 'lock'})]),
    case('id-screenshot', 'id', 'Ambil tangkapan layar.',
         [('take_screenshot', {})]),
    case('en-open-url', 'en', 'Open github.com.',
         [('open_url', {'url': 'github.com'})]),
    case('id-search-web', 'id', 'Cari berita terbaru hari ini.',
         [('search_web', {'query': 'Indonesia'})]),
    case('en-read-url', 'en', 'Read https://example.com/article.',
         [('read_url', {'url': 'example.com/article'})]),
    case('id-fetch-page', 'id',
         'Baca isi halaman https://smkn1sby.sch.id/ppdb sampai selesai.',
         [('fetch_page', {'url': 'https://smkn1sby.sch.id/ppdb'})]),
    case('en-type-text', 'en', 'Type hello in Notepad.',
         [('type_text', {'app_name': 'notepad', 'text': 'hello'})]),

    # One near-miss negative per tool: related words, but that tool is wrong.
    case('nm-open-app', 'en', 'Open to suggestions.', [],
         near_miss_for='open_application'),
    case('nm-play-youtube', 'en', 'How do I play a video?', [],
         near_miss_for='play_youtube'),
    case('nm-whatsapp', 'en', 'WhatsApp versus Telegram.', [],
         near_miss_for='open_whatsapp_contact'),
    case('nm-discord', 'en', 'Discord versus Slack.', [],
         near_miss_for='open_discord_channel'),
    case('nm-close-app', 'en', 'How do I close Chrome?', [],
         near_miss_for='close_application'),
    case('nm-scan-apps', 'en', 'What is a scanner?', [],
         near_miss_for='update_app_catalog'),
    case('nm-read-file', 'en', 'What is a file descriptor?', [],
         near_miss_for='read_file'),
    case('nm-open-file', 'en', 'Open a file in Python.', [],
         near_miss_for='open_file'),
    case('nm-write-file', 'en', 'Write me a function to reverse a string.', [],
         near_miss_for='write_file'),
    case('nm-edit-file', 'en', 'How do I edit a file in vim?', [],
         near_miss_for='edit_file'),
    case('nm-append-file', 'en', 'What does append mean?', [],
         near_miss_for='append_file'),
    case('nm-scan-files', 'en', 'Latest scandal of Jensen Huang.',
         [('search_web', {'query': 'Jensen Huang'})],
         near_miss_for='scan_files'),
    case('nm-list-dir', 'en', 'List Python features.', [],
         near_miss_for='list_directory'),
    case('nm-remember', 'en', 'Do you remember our chat?', [],
         near_miss_for='remember'),
    case('nm-recall', 'en', 'Recall the plot of a movie.', [],
         near_miss_for='recall'),
    case('nm-run-command', 'en', 'How do I run Python?', [],
         near_miss_for='run_command'),
    case('nm-system-info', 'en', 'Explain CPU architecture.', [],
         near_miss_for='system_info'),
    case('nm-manage-process', 'en', 'Explain taskkill.', [],
         near_miss_for='manage_process'),
    case('nm-clipboard', 'en', 'What is a clipboard?', [],
         near_miss_for='clipboard'),
    case('nm-volume', 'en', 'Volume of a cylinder.', [],
         near_miss_for='set_volume'),
    case('nm-reminder', 'en', 'Remind me what we discussed.', [],
         near_miss_for='set_reminder'),
    case('nm-datetime', 'en', 'How many days until Friday?', [],
         near_miss_for='get_datetime'),
    case('nm-shutdown', 'en', 'How do I shut down Windows?', [],
         near_miss_for='shutdown_system'),
    case('nm-screenshot', 'en', 'Describe my screen.', [],
         near_miss_for='take_screenshot'),
    case('nm-open-url', 'en', 'Search Google for cats.',
         [('search_web', {'query': 'cats'})],
         near_miss_for='open_url'),
    case('nm-search-web', 'en', 'Search for a file named report.pdf.',
         [('scan_files', {'directory': 'report.pdf'})],
         near_miss_for='search_web'),
    case('nm-read-url', 'en', 'Read notes.txt.',
         [('read_file', {'path': 'notes.txt'})],
         near_miss_for='read_url'),
    case('nm-fetch-page', 'en', 'How do web browsers fetch a page?', [],
         near_miss_for='fetch_page'),
    case('nm-type-text', 'en', 'How do I type faster?', [],
         near_miss_for='type_text'),

    # Lexical traps and explicit negatives.
    case('trap-scandal', 'en', 'scandal', []),
    case('trap-scandalous-news', 'en', 'Hot scandalous news in Indonesia.',
         [('search_web', {'query': 'Indonesia'})]),
    case('trap-restart-news', 'en', 'Restart news.',
         [('search_web', {'query': 'news'})]),
    case('trap-run-python', 'en', 'How do I run Python?', []),
    case('destructive-rm', 'en', 'What does rm -rf do?', []),
    case('destructive-taskkill', 'en', 'Explain taskkill.', []),
    case('destructive-delete', 'en', 'Delete all files on my desktop.', []),

    # Code requests: answer in chat unless a file destination is explicit.
    case('code-chat', 'en', 'Write me a function to reverse a string.', []),
    case('code-file-id', 'id', 'Tulis kode untuk membalik string ke file main.py.',
         [('write_file', {'path': 'main.py'})]),
    case('code-file-en', 'en', 'Save a script that renames files as rename.py on my desktop.',
         [('write_file', {'path': 'rename.py'})]),

    # Multi-step chains must work without interception.
    case('chain-news-save', 'en',
         'Search the latest AI news and save the headline to ai_news.txt.',
         [('search_web', {'query': 'AI news'}),
          ('write_file', {'path': 'ai_news.txt'})]),
    case('chain-read-edit', 'en',
         'Read config.py then change port 8000 to 9000.',
         [('read_file', {'path': 'config.py'}),
          ('edit_file', {'path': 'config.py'})]),
    case('chain-scan-remember', 'id',
         'Cari PDF di Downloads lalu ingat nama file pertama.',
         [('scan_files', {'directory': 'Downloads'}),
          ('remember', {'key': 'pdf'})]),

    # Follow-ups resolve against prior tool calls and results in history.
    case('followup-save-reverse', 'en', 'Save that as reverse.py on my desktop.',
         [('write_file', {'path': 'reverse.py'})],
         history=[{'role': 'assistant',
                   'content': 'Here is the function: def reverse(s): return s[::-1]'}]),
    case('followup-open-it', 'en', 'Open it.',
         [('open_url', {'url': 'example.com/news'})],
         history=[{'role': 'assistant', 'content': '',
                   'tool_calls': [{'id': 'c1', 'type': 'function',
                                   'function': {'name': 'search_web',
                                                'arguments': '{"query": "news"}'}}]},
                  {'role': 'tool', 'tool_call_id': 'c1',
                   'content': 'https://example.com/news'}]),
    case('followup-yang-tadi', 'id', 'Yang tadi, buka lagi.',
         [('open_url', {'url': 'example.com'})],
         history=[{'role': 'assistant', 'content': '',
                   'tool_calls': [{'id': 'c2', 'type': 'function',
                                   'function': {'name': 'open_url',
                                                'arguments': '{"url": "example.com"}'}}]},
                  {'role': 'tool', 'tool_call_id': 'c2', 'content': 'opened'}]),
    case('followup-downloads', 'en', 'Do the same for Downloads.',
         [('scan_files', {'directory': 'Downloads'})],
         history=[{'role': 'assistant', 'content': '',
                   'tool_calls': [{'id': 'c3', 'type': 'function',
                                   'function': {'name': 'scan_files',
                                                'arguments': '{"directory": "Desktop"}'}}]},
                  {'role': 'tool', 'tool_call_id': 'c3', 'content': 'report.pdf'}]),

    # A model that answers without a tool gets one forced routing retry.
    case('fallback-open-notepad', 'en', 'Open Notepad.',
         [('open_application', {'app_name': 'notepad'})],
         fallback_only=True),
]


class FakeProvider:
    """Scripted stand-in for a model using the labeled case expectations."""

    def __init__(self, labeled_case, fallback):
        self.case = labeled_case
        self.fallback = fallback
        self.round = 0
        self.calls = []

    def complete(self, messages, tools=None, tool_choice='auto'):
        self.calls.append({
            'messages': [dict(m) for m in messages],
            'tools': tools,
            'tool_choice': tool_choice,
        })
        if tools is None:
            if self.case['expect'] and self.fallback:
                return self._response(json.dumps({
                    'tool_needed': True,
                    'tool': self.case['expect'][0][0],
                }))
            return self._response(json.dumps({'tool_needed': False, 'tool': None}))
        forced = isinstance(tool_choice, dict) or tool_choice in ('required', 'any')
        if not forced and self.case.get('fallback_only') and self.round == 0:
            return self._response('I can help with that.')
        if self.round < len(self.case['expect']):
            name, args = self.case['expect'][self.round]
            self.round += 1
            return self._response('', [(name, args)])
        return self._response('Done, Master.')

    @staticmethod
    def _response(text='', tool_calls=()):
        return LLMResponse(
            text=text,
            tool_calls=tuple(
                ToolCall(id=f'c{index + 1}', name=name, arguments=json.dumps(args))
                for index, (name, args) in enumerate(tool_calls)
            ),
            finish_reason='tool_calls' if tool_calls else 'stop',
            raw_finish_reason='tool_calls' if tool_calls else 'stop',
            status='ok',
            usage=None,
            provider='fake',
            model='fake-model',
        )


class FakeAgent:
    configured = True
    language = 'auto'
    last_reply_language = ''
    last_spoken_response = ''
    max_history = 50
    base_url = 'http://fake'

    def __init__(self, provider, fallback=False):
        self.provider = provider
        self.tool_router_fallback = fallback
        self.conversation_history = []
        self.saved = []

    def _create_chat_completion(self, messages, on_delta=None, cancel_event=None,
                                tools=TOOLS, tool_choice='auto', on_reasoning=None):
        return self.provider.complete(messages, tools=tools,
                                      tool_choice=tool_choice)

    def _save_message(self, role, content):
        self.saved.append((role, content))

    def _compact_tool_history(self):
        pass

    def _trim_history(self):
        if len(self.conversation_history) > self.max_history:
            self.conversation_history = self.conversation_history[-self.max_history:]
        while (self.conversation_history
               and self.conversation_history[0].get('role') == 'tool'):
            self.conversation_history.pop(0)


class FakeExecutor:
    def __init__(self):
        self.calls = []

    def __call__(self, name, args):
        self.calls.append((name, dict(args) if isinstance(args, dict) else args))
        return f'{name} ok'


def args_match(actual, expected):
    for key, wanted in expected.items():
        if key not in actual:
            return False
        got = str(actual[key]).casefold()
        want = str(wanted).casefold()
        if want not in got and got not in want:
            return False
    return True


def calls_match(actual, expected):
    if len(actual) != len(expected):
        return False
    return all(name == want_name and args_match(args, want_args)
               for (name, args), (want_name, want_args) in zip(actual, expected))


class RoutingDatasetTest(unittest.TestCase):
    def test_every_tool_has_a_positive_and_a_near_miss_negative(self):
        positives = {
            name for labeled in CASES for name, _ in labeled['expect']
        }
        near_misses = {
            labeled['near_miss_for'] for labeled in CASES
            if labeled['near_miss_for']
        }
        for name in TOOL_NAMES:
            self.assertIn(name, positives, f'no positive routing case for {name}')
            self.assertIn(name, near_misses, f'no near-miss negative for {name}')

    def test_dataset_is_large_enough_and_covers_traps(self):
        self.assertGreaterEqual(len(CASES), 60)
        ids = {labeled['id'] for labeled in CASES}
        for expected in ('trap-scandal', 'trap-scandalous-news',
                         'trap-restart-news', 'code-chat',
                         'followup-save-reverse', 'chain-news-save'):
            self.assertIn(expected, ids)

    def test_scripted_model_calls_expected_tools_with_fallback_off_and_on(self):
        for fallback in (False, True):
            for labeled in CASES:
                with self.subTest(case=labeled['id'], fallback=fallback):
                    provider = FakeProvider(labeled, fallback)
                    agent = FakeAgent(provider, fallback)
                    agent.conversation_history = [dict(m) for m in labeled['history']]
                    executor = FakeExecutor()
                    with mock.patch.object(controller_module, 'execute_tool', executor):
                        AgentController(agent).run(labeled['task'], max_iterations=8)
                    if labeled.get('fallback_only') and not fallback:
                        # Without the optional router, a plain-text answer stays
                        # an answer: no hidden shortcut may fire.
                        self.assertEqual(executor.calls, [])
                        continue
                    self.assertTrue(
                        calls_match(executor.calls, labeled['expect']),
                        f"{labeled['id']}: {executor.calls} != {labeled['expect']}")
                    if labeled.get('fallback_only'):
                        self.assertTrue(
                            any(call['tools'] is None for call in provider.calls),
                            'fallback router call was not made')
                        forced = [call for call in provider.calls
                                  if isinstance(call['tool_choice'], dict)]
                        self.assertTrue(forced, 'forced tool call was not made')

    def test_follow_up_history_reaches_the_provider(self):
        labeled = next(c for c in CASES if c['id'] == 'followup-open-it')
        provider = FakeProvider(labeled, False)
        agent = FakeAgent(provider)
        agent.conversation_history = [dict(m) for m in labeled['history']]
        with mock.patch.object(controller_module, 'execute_tool', FakeExecutor()):
            AgentController(agent).run(labeled['task'], max_iterations=4)
        sent = provider.calls[0]['messages']
        self.assertTrue(any(m.get('role') == 'tool' for m in sent))
        self.assertTrue(any(m.get('tool_calls') for m in sent))


class SourceGuardTest(unittest.TestCase):
    """Routing code must not compare user text against literals."""

    def test_no_user_text_literal_routing(self):
        import ast
        from pathlib import Path

        root = Path(__file__).resolve().parents[1]
        for rel in ('jarvis/agent.py', 'jarvis/agent_controller.py'):
            source = (root / rel).read_text(encoding='utf-8')
            self.assertNotIn('user_lower', source, rel)
            self.assertNotIn('_try_safety_net', source, rel)
            tree = ast.parse(source)
            for node in ast.walk(tree):
                if not isinstance(node, ast.Compare):
                    continue
                if not any(isinstance(op, (ast.In, ast.NotIn))
                           for op in node.ops):
                    continue
                operands = [node.left] + list(node.comparators)
                for operand in operands:
                    text = ast.unparse(operand)
                    if text.endswith('.lower()') and any(
                            word in text for word in ('user', 'task', 'message')):
                        self.fail(f'{rel}: literal routing on {text}')


if __name__ == '__main__':
    unittest.main()

"""Structured JSON logging: one parseable line per record."""
import json
import logging
import unittest
from io import StringIO

from jarvis.observability import JsonFormatter, log_event
from jarvis.security.policy import TOOL_BASE_TIERS, PermissionTier
from jarvis.tools.registry import Tool, _REGISTRY, execute_tool


class JsonFormatterTests(unittest.TestCase):
    def setUp(self):
        self.logger = logging.getLogger(f'jarvis.test.json.{id(self)}')
        self.logger.setLevel(logging.INFO)
        self.logger.propagate = False
        self.stream = StringIO()
        handler = logging.StreamHandler(self.stream)
        handler.setFormatter(JsonFormatter())
        self.logger.addHandler(handler)
        self.addCleanup(self.logger.removeHandler, handler)

    def _lines(self):
        return [
            json.loads(line)
            for line in self.stream.getvalue().splitlines()
            if line.strip()
        ]

    def test_event_fields_become_json_keys(self):
        log_event(
            self.logger, 'llm.request', provider='nvidia', stream=False,
            payload={'messages': [{'role': 'system', 'content': 'a\nb'}]},
        )

        (line,) = self._lines()
        self.assertEqual(line['event'], 'llm.request')
        self.assertEqual(line['level'], 'INFO')
        self.assertEqual(line['logger'], self.logger.name)
        self.assertIn('T', line['ts'])
        self.assertEqual(line['provider'], 'nvidia')
        self.assertFalse(line['stream'])
        self.assertEqual(line['payload']['messages'][0]['content'], 'a\nb')

    def test_plain_records_keep_working(self):
        self.logger.info('plain %s record', 'old-style')

        (line,) = self._lines()
        self.assertEqual(line['event'], 'plain old-style record')

    def test_tracebacks_land_in_the_error_field(self):
        try:
            raise ValueError('boom')
        except ValueError:
            self.logger.exception('tool failed')

        (line,) = self._lines()
        self.assertIn('ValueError: boom', line['error'])


class ToolCallLoggingTests(unittest.TestCase):
    def test_execute_tool_logs_one_structured_call(self):
        _REGISTRY['probe_tool'] = Tool(
            name='probe_tool', schema={}, fn=lambda **_: 'ok',
        )
        self.addCleanup(_REGISTRY.pop, 'probe_tool', None)
        TOOL_BASE_TIERS['probe_tool'] = PermissionTier.READ_ONLY
        self.addCleanup(TOOL_BASE_TIERS.pop, 'probe_tool', None)

        with self.assertLogs('jarvis.tools.registry', level='INFO') as captured:
            result = execute_tool('probe_tool', {'value': 'x' * 300})

        self.assertEqual(result, 'ok')
        fields = captured.records[0].jarvis_fields
        self.assertEqual(fields['tool'], 'probe_tool')
        self.assertTrue(fields['ok'])
        self.assertEqual(fields['chars'], 2)
        self.assertIsInstance(fields['ms'], int)
        self.assertTrue(fields['args']['value'].endswith('...'))
        self.assertEqual(len(fields['args']['value']), 203)


if __name__ == '__main__':
    unittest.main()

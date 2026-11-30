"""Regression tests for Phase 2 / Task 2: Persistent Memory & Conversation Isolation."""

import os
import tempfile
import unittest
from unittest.mock import patch

import jarvis.memory as mem_mod
from jarvis.memory import Memory, build_memory_context
from jarvis.tools.notes import _recall, _remember, set_memory


class PersistentMemoryTests(unittest.TestCase):
    """Tests for case-insensitive, keyword, partial, and lifecycle-safe memory."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self._db_path = os.path.join(self._tmp.name, 'test_memory.db')
        self._patch = patch.object(mem_mod, 'DB_PATH', self._db_path)
        self._patch.start()

    def tearDown(self):
        self._patch.stop()
        self._tmp.cleanup()

    def test_exact_case_insensitive_and_keyword_recall(self):
        with Memory() as m:
            m.save_note('WiFi Password', 'Secret123')
            m.save_note('Project Alpha', 'Python desktop assistant')
            m.save_note('Grocery List', 'Milk and coffee')

            self.assertEqual(m.get_note('WiFi Password'), 'Secret123')
            self.assertEqual(m.get_note('wifi password'), 'Secret123')
            self.assertIsNone(m.get_note('nonexistent_key'))

            matches = m.search_notes('alpha', limit=5)
            self.assertEqual(matches[0][0], 'Project Alpha')

            set_memory(m)
            try:
                self.assertIn('Secret123', _recall('wifi password'))
                self.assertIn('Project Alpha', _recall('alpha'))
                self.assertIn('No record found', _recall('zzznomatch'))
            finally:
                set_memory(None)

    def test_memory_context_injection_limits_and_labeling(self):
        with Memory() as m:
            for i in range(10):
                m.save_note(f'project_note_{i}', 'x' * 120)
            ctx = build_memory_context(m, 'project_note', max_entries=5, max_chars=600)
            self.assertIn('[Stored Reference Notes', ctx)
            self.assertLessEqual(len(ctx), 600)
            self.assertEqual(build_memory_context(m, 'unrelated_xyz'), '')

    def test_persistence_across_reopen(self):
        with Memory() as m1:
            m1.save_note('Server IP', '192.168.1.50')
        with Memory() as m2:
            self.assertEqual(m2.get_note('server ip'), '192.168.1.50')

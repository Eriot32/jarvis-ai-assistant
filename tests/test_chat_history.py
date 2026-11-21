import os
import tempfile
import unittest

from jarvis.history.store import ChatHistoryStore, DEFAULT_TITLE, derive_title


class ChatHistoryStoreTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.db_path = os.path.join(self._tmp.name, 'chat_history.sqlite3')
        self.store = ChatHistoryStore(db_path=self.db_path)

    def tearDown(self):
        self._tmp.cleanup()

    def test_derive_title_trims_and_truncates_cleanly(self):
        self.assertEqual(derive_title('   \n\t  '), DEFAULT_TITLE)
        self.assertEqual(derive_title('  Hello   world \n test '), 'Hello world test')
        long_text = 'Explain how SQLite WAL mode works with concurrent readers and writers in Python desktop apps'
        title = derive_title(long_text, max_len=45)
        self.assertLessEqual(len(title), 45)
        self.assertTrue(title.endswith('…'))

    def test_create_append_auto_title_and_persist_across_reopen(self):
        conv = self.store.create_conversation(provider='openrouter', model='test-model')
        self.assertEqual(conv['title'], DEFAULT_TITLE)

        m1 = self.store.append_message(conv['id'], 'master', 'Build a Python backup script')
        m2 = self.store.append_message(conv['id'], 'jarvis', 'Sure, Master.', status='complete')
        self.assertEqual(m1['sequence'], 1)
        self.assertEqual(m2['sequence'], 2)

        # Reopen fresh store instance from disk (simulates app restart)
        reopened = ChatHistoryStore(db_path=self.db_path)
        loaded = reopened.get_conversation(conv['id'])
        self.assertIsNotNone(loaded)
        self.assertEqual(loaded['title'], 'Build a Python backup script')
        self.assertEqual([m['text'] for m in loaded['messages']], ['Build a Python backup script', 'Sure, Master.'])
        self.assertEqual([m['role'] for m in loaded['messages']], ['master', 'jarvis'])

    def test_rename_pin_search_and_delete_cascade(self):
        c1 = self.store.create_conversation()
        c2 = self.store.create_conversation()
        self.store.append_message(c1['id'], 'master', 'First topic about Docker containers')
        self.store.append_message(c2['id'], 'master', 'Second topic about React hooks')

        # Rename & Pin c1 -> c1 must sort before newer c2
        renamed = self.store.rename_conversation(c1['id'], 'Docker Notes')
        self.assertEqual(renamed['title'], 'Docker Notes')
        self.store.pin_conversation(c1['id'], True)

        listed = self.store.list_conversations()
        self.assertEqual(listed[0]['id'], c1['id'])
        self.assertTrue(listed[0]['isPinned'])

        # Search by title and message content
        by_title = self.store.search_conversations('Docker')
        self.assertEqual([c['id'] for c in by_title], [c1['id']])
        by_body = self.store.search_conversations('React hooks')
        self.assertEqual([c['id'] for c in by_body], [c2['id']])
        self.assertIn('React hooks', by_body[0].get('matchExcerpt', ''))

        # Delete cascades messages
        self.assertTrue(self.store.delete_conversation(c1['id']))
        self.assertIsNone(self.store.get_conversation(c1['id']))
        self.assertEqual([c['id'] for c in self.store.list_conversations()], [c2['id']])

    def test_streaming_update_and_crash_recovery(self):
        conv = self.store.create_conversation()
        self.store.append_message(conv['id'], 'master', 'Write a poem')
        pending = self.store.append_message(conv['id'], 'jarvis', 'Roses are...', status='streaming')
        self.assertTrue(pending['pending'])

        # Simulate restart while message was still streaming -> must recover as interrupted
        reopened = ChatHistoryStore(db_path=self.db_path)
        loaded = reopened.get_conversation(conv['id'])
        self.assertEqual(loaded['messages'][1]['status'], 'interrupted')
        self.assertFalse(loaded['messages'][1]['pending'])
        self.assertEqual(loaded['messages'][1]['text'], 'Roses are...')

        # Normal update to complete
        updated = reopened.update_message(pending['id'], 'Roses are red.', status='complete')
        self.assertEqual(updated['status'], 'complete')
        self.assertEqual(updated['text'], 'Roses are red.')


if __name__ == '__main__':
    unittest.main()

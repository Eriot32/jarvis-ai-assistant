"""SQLite-backed local conversation and message history repository.

All data stays local inside ``data/chat_history.sqlite3`` (never uploaded,
never storing API keys, credentials, or raw audio). Uses WAL journal mode,
foreign keys with cascade delete, parameterized queries, and a repository-level
RLock with per-operation connections for thread safety across UI and worker threads.
"""

from contextlib import contextmanager
from datetime import datetime, timezone
import json
import os
import re
import sqlite3
import threading
import uuid

from jarvis.config import DATA_DIR

DEFAULT_TITLE = 'New conversation'
SCHEMA_VERSION = 1
VALID_STATUSES = ('complete', 'streaming', 'interrupted', 'failed')
VALID_ROLES = ('master', 'jarvis', 'system', 'user', 'assistant', 'tool')


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec='milliseconds')


def derive_title(text: str, max_len: int = 52) -> str:
    """Create a deterministic, readable title from the first user message."""
    clean = re.sub(r'\s+', ' ', str(text or '')).strip()
    if not clean:
        return DEFAULT_TITLE
    if len(clean) <= max_len:
        return clean
    clipped = clean[: max_len - 1].rstrip()
    # Avoid cutting mid-word when a reasonable space exists
    space_idx = clipped.rfind(' ')
    if space_idx >= max_len // 2:
        clipped = clipped[:space_idx].rstrip(' ,;:-')
    return f'{clipped}…'


def _normalize_role(role: str) -> str:
    r = str(role or 'master').strip().lower()
    if r == 'user':
        return 'master'
    if r == 'assistant':
        return 'jarvis'
    if r in VALID_ROLES:
        return r
    return 'master'


def _normalize_status(status: str) -> str:
    s = str(status or 'complete').strip().lower()
    return s if s in VALID_STATUSES else 'complete'


class ChatHistoryStore:
    """Thread-safe SQLite repository for J.A.R.V.I.S. chat history."""

    def __init__(self, db_path: str | None = None):
        self.db_path = db_path or os.path.join(DATA_DIR, 'chat_history.sqlite3')
        self._lock = threading.RLock()
        parent = os.path.dirname(os.path.abspath(self.db_path))
        if parent:
            os.makedirs(parent, exist_ok=True)
        self._init_schema()
        self.recover_stale_streaming()

    @contextmanager
    def _connect(self):
        with self._lock:
            conn = sqlite3.connect(self.db_path, timeout=15.0)
            conn.row_factory = sqlite3.Row
            try:
                conn.execute('PRAGMA foreign_keys = ON')
                conn.execute('PRAGMA journal_mode = WAL')
                conn.execute('PRAGMA synchronous = NORMAL')
                yield conn
                conn.commit()
            except Exception:
                conn.rollback()
                raise
            finally:
                conn.close()

    def _init_schema(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                '''
                CREATE TABLE IF NOT EXISTS schema_meta (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS conversations (
                    id TEXT PRIMARY KEY,
                    title TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    last_message_at TEXT,
                    is_pinned INTEGER NOT NULL DEFAULT 0,
                    is_archived INTEGER NOT NULL DEFAULT 0,
                    mode TEXT DEFAULT 'Chat',
                    provider TEXT,
                    model TEXT
                );

                CREATE TABLE IF NOT EXISTS messages (
                    id TEXT PRIMARY KEY,
                    conversation_id TEXT NOT NULL
                        REFERENCES conversations(id) ON DELETE CASCADE,
                    sequence INTEGER NOT NULL,
                    role TEXT NOT NULL,
                    content TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'complete',
                    metadata_json TEXT,
                    UNIQUE(conversation_id, sequence)
                );

                CREATE INDEX IF NOT EXISTS idx_conversations_order
                    ON conversations(is_archived, is_pinned DESC, updated_at DESC);
                CREATE INDEX IF NOT EXISTS idx_conversations_title
                    ON conversations(title);
                CREATE INDEX IF NOT EXISTS idx_messages_conv_seq
                    ON messages(conversation_id, sequence ASC);
                '''
            )
            conn.execute(
                'INSERT OR REPLACE INTO schema_meta(key, value) VALUES (?, ?)',
                ('schema_version', str(SCHEMA_VERSION)),
            )

    def recover_stale_streaming(self) -> int:
        """Mark leftover streaming messages from a prior crash/exit as interrupted."""
        with self._connect() as conn:
            cur = conn.execute(
                "UPDATE messages SET status = 'interrupted' WHERE status = 'streaming'"
            )
            return int(cur.rowcount or 0)

    def _row_to_summary(self, row: sqlite3.Row, match_excerpt: str | None = None) -> dict:
        item = {
            'id': row['id'],
            'title': row['title'],
            'createdAt': row['created_at'],
            'updatedAt': row['updated_at'],
            'lastMessageAt': row['last_message_at'],
            'isPinned': bool(row['is_pinned']),
            'isArchived': bool(row['is_archived']),
            'mode': row['mode'] or 'Chat',
            'provider': row['provider'],
            'model': row['model'],
            'messageCount': int(row['message_count']) if 'message_count' in row.keys() else 0,
            'preview': (row['preview'] or '') if 'preview' in row.keys() else '',
        }
        if match_excerpt is not None:
            item['matchExcerpt'] = match_excerpt
        return item

    def _row_to_message(self, row: sqlite3.Row) -> dict:
        meta = None
        if row['metadata_json']:
            try:
                meta = json.loads(row['metadata_json'])
            except Exception:
                meta = None
        return {
            'id': row['id'],
            'conversationId': row['conversation_id'],
            'sequence': int(row['sequence']),
            'role': row['role'],
            'text': row['content'],
            'createdAt': row['created_at'],
            'status': row['status'],
            'pending': row['status'] == 'streaming',
            **({'metadata': meta} if meta is not None else {}),
        }

    def create_conversation(
        self,
        title: str | None = None,
        mode: str = 'Chat',
        provider: str | None = None,
        model: str | None = None,
    ) -> dict:
        conv_id = str(uuid.uuid4())
        now = _utc_now()
        clean_title = derive_title(title) if title else DEFAULT_TITLE
        with self._connect() as conn:
            conn.execute(
                '''
                INSERT INTO conversations
                    (id, title, created_at, updated_at, last_message_at,
                     is_pinned, is_archived, mode, provider, model)
                VALUES (?, ?, ?, ?, NULL, 0, 0, ?, ?, ?)
                ''',
                (conv_id, clean_title, now, now, mode or 'Chat', provider or None, model or None),
            )
            row = conn.execute(
                '''
                SELECT c.*, 0 AS message_count, '' AS preview
                FROM conversations c
                WHERE c.id = ?
                ''',
                (conv_id,),
            ).fetchone()
            return self._row_to_summary(row)

    def list_conversations(self, query: str | None = None, include_archived: bool = False) -> list[dict]:
        clean_q = str(query or '').strip()
        if clean_q:
            return self.search_conversations(clean_q, include_archived=include_archived)
        with self._connect() as conn:
            where = '' if include_archived else 'WHERE c.is_archived = 0'
            rows = conn.execute(
                f'''
                SELECT
                    c.*,
                    (SELECT COUNT(*) FROM messages m WHERE m.conversation_id = c.id) AS message_count,
                    (SELECT m.content FROM messages m
                     WHERE m.conversation_id = c.id
                     ORDER BY m.sequence DESC LIMIT 1) AS preview
                FROM conversations c
                {where}
                ORDER BY c.is_pinned DESC, COALESCE(c.last_message_at, c.updated_at) DESC, c.created_at DESC
                '''
            ).fetchall()
            return [self._row_to_summary(r) for r in rows]

    def search_conversations(self, query: str, include_archived: bool = False) -> list[dict]:
        clean_q = str(query or '').strip()
        if not clean_q:
            return self.list_conversations(include_archived=include_archived)
        like = f'%{clean_q}%'
        with self._connect() as conn:
            arch_clause = '' if include_archived else 'AND c.is_archived = 0'
            rows = conn.execute(
                f'''
                SELECT
                    c.*,
                    (SELECT COUNT(*) FROM messages m WHERE m.conversation_id = c.id) AS message_count,
                    (SELECT m.content FROM messages m
                     WHERE m.conversation_id = c.id
                     ORDER BY m.sequence DESC LIMIT 1) AS preview,
                    (SELECT m.content FROM messages m
                     WHERE m.conversation_id = c.id AND m.content LIKE ?
                     ORDER BY m.sequence DESC LIMIT 1) AS matched_content
                FROM conversations c
                WHERE (
                    c.title LIKE ?
                    OR EXISTS (
                        SELECT 1 FROM messages m
                        WHERE m.conversation_id = c.id AND m.content LIKE ?
                    )
                )
                {arch_clause}
                ORDER BY c.is_pinned DESC, COALESCE(c.last_message_at, c.updated_at) DESC
                ''',
                (like, like, like),
            ).fetchall()
            results = []
            for r in rows:
                excerpt = None
                mc = r['matched_content']
                if mc:
                    idx = mc.lower().find(clean_q.lower())
                    start = max(0, idx - 24) if idx >= 0 else 0
                    snippet = re.sub(r'\s+', ' ', mc[start : start + 90]).strip()
                    excerpt = ('…' if start > 0 else '') + snippet + ('…' if start + 90 < len(mc) else '')
                results.append(self._row_to_summary(r, match_excerpt=excerpt))
            return results

    def get_conversation(self, conversation_id: str) -> dict | None:
        if not conversation_id:
            return None
        with self._connect() as conn:
            row = conn.execute(
                '''
                SELECT
                    c.*,
                    (SELECT COUNT(*) FROM messages m WHERE m.conversation_id = c.id) AS message_count,
                    (SELECT m.content FROM messages m
                     WHERE m.conversation_id = c.id
                     ORDER BY m.sequence DESC LIMIT 1) AS preview
                FROM conversations c
                WHERE c.id = ?
                ''',
                (conversation_id,),
            ).fetchone()
            if row is None:
                return None
            msg_rows = conn.execute(
                '''
                SELECT * FROM messages
                WHERE conversation_id = ?
                ORDER BY sequence ASC
                ''',
                (conversation_id,),
            ).fetchall()
            conv = self._row_to_summary(row)
            conv['messages'] = [self._row_to_message(m) for m in msg_rows]
            return conv

    def rename_conversation(self, conversation_id: str, title: str) -> dict | None:
        clean_title = derive_title(title, max_len=80)
        now = _utc_now()
        with self._connect() as conn:
            cur = conn.execute(
                'UPDATE conversations SET title = ?, updated_at = ? WHERE id = ?',
                (clean_title, now, conversation_id),
            )
            if cur.rowcount == 0:
                return None
            row = conn.execute(
                '''
                SELECT
                    c.*,
                    (SELECT COUNT(*) FROM messages m WHERE m.conversation_id = c.id) AS message_count,
                    (SELECT m.content FROM messages m
                     WHERE m.conversation_id = c.id
                     ORDER BY m.sequence DESC LIMIT 1) AS preview
                FROM conversations c
                WHERE c.id = ?
                ''',
                (conversation_id,),
            ).fetchone()
            return self._row_to_summary(row)

    def pin_conversation(self, conversation_id: str, is_pinned: bool) -> dict | None:
        now = _utc_now()
        with self._connect() as conn:
            cur = conn.execute(
                'UPDATE conversations SET is_pinned = ?, updated_at = ? WHERE id = ?',
                (1 if is_pinned else 0, now, conversation_id),
            )
            if cur.rowcount == 0:
                return None
            row = conn.execute(
                '''
                SELECT
                    c.*,
                    (SELECT COUNT(*) FROM messages m WHERE m.conversation_id = c.id) AS message_count,
                    (SELECT m.content FROM messages m
                     WHERE m.conversation_id = c.id
                     ORDER BY m.sequence DESC LIMIT 1) AS preview
                FROM conversations c
                WHERE c.id = ?
                ''',
                (conversation_id,),
            ).fetchone()
            return self._row_to_summary(row)

    def archive_conversation(self, conversation_id: str, is_archived: bool) -> dict | None:
        now = _utc_now()
        with self._connect() as conn:
            cur = conn.execute(
                'UPDATE conversations SET is_archived = ?, updated_at = ? WHERE id = ?',
                (1 if is_archived else 0, now, conversation_id),
            )
            if cur.rowcount == 0:
                return None
            row = conn.execute(
                '''
                SELECT
                    c.*,
                    (SELECT COUNT(*) FROM messages m WHERE m.conversation_id = c.id) AS message_count,
                    (SELECT m.content FROM messages m
                     WHERE m.conversation_id = c.id
                     ORDER BY m.sequence DESC LIMIT 1) AS preview
                FROM conversations c
                WHERE c.id = ?
                ''',
                (conversation_id,),
            ).fetchone()
            return self._row_to_summary(row)

    def delete_conversation(self, conversation_id: str) -> bool:
        with self._connect() as conn:
            cur = conn.execute('DELETE FROM conversations WHERE id = ?', (conversation_id,))
            return bool(cur.rowcount)

    def append_message(
        self,
        conversation_id: str,
        role: str,
        content: str,
        status: str = 'complete',
        metadata: dict | None = None,
        message_id: str | None = None,
    ) -> dict:
        msg_id = message_id or str(uuid.uuid4())
        norm_role = _normalize_role(role)
        norm_status = _normalize_status(status)
        now = _utc_now()
        meta_json = json.dumps(metadata, ensure_ascii=False) if metadata is not None else None

        with self._connect() as conn:
            conv = conn.execute(
                'SELECT id, title FROM conversations WHERE id = ?',
                (conversation_id,),
            ).fetchone()
            if conv is None:
                raise KeyError(f'Unknown conversation: {conversation_id}')

            seq_row = conn.execute(
                'SELECT COALESCE(MAX(sequence), 0) AS max_seq FROM messages WHERE conversation_id = ?',
                (conversation_id,),
            ).fetchone()
            next_seq = int(seq_row['max_seq']) + 1

            conn.execute(
                '''
                INSERT INTO messages
                    (id, conversation_id, sequence, role, content, created_at, status, metadata_json)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ''',
                (msg_id, conversation_id, next_seq, norm_role, str(content or ''), now, norm_status, meta_json),
            )

            # Auto-title from first user message if title is still the default
            new_title = conv['title']
            if norm_role == 'master' and (not new_title or new_title == DEFAULT_TITLE):
                new_title = derive_title(content)

            conn.execute(
                '''
                UPDATE conversations
                SET title = ?, updated_at = ?, last_message_at = ?
                WHERE id = ?
                ''',
                (new_title, now, now, conversation_id),
            )
            row = conn.execute('SELECT * FROM messages WHERE id = ?', (msg_id,)).fetchone()
            return self._row_to_message(row)

    def update_message(
        self,
        message_id: str,
        content: str,
        status: str = 'complete',
        metadata: dict | None = None,
    ) -> dict | None:
        norm_status = _normalize_status(status)
        now = _utc_now()
        with self._connect() as conn:
            existing = conn.execute(
                'SELECT id, conversation_id, metadata_json FROM messages WHERE id = ?',
                (message_id,),
            ).fetchone()
            if existing is None:
                return None
            meta_json = (
                json.dumps(metadata, ensure_ascii=False)
                if metadata is not None
                else existing['metadata_json']
            )
            conn.execute(
                'UPDATE messages SET content = ?, status = ?, metadata_json = ? WHERE id = ?',
                (str(content or ''), norm_status, meta_json, message_id),
            )
            conn.execute(
                'UPDATE conversations SET updated_at = ?, last_message_at = ? WHERE id = ?',
                (now, now, existing['conversation_id']),
            )
            row = conn.execute('SELECT * FROM messages WHERE id = ?', (message_id,)).fetchone()
            return self._row_to_message(row)

    def delete_message(self, message_id: str) -> bool:
        with self._connect() as conn:
            cur = conn.execute('DELETE FROM messages WHERE id = ?', (message_id,))
            return bool(cur.rowcount)

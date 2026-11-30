# Phase 2 / Task 2 — Persistent Memory & Conversation Isolation

## 1. Existing Architecture & Verified Problems
- `jarvis/memory.py` (`Memory.get_note`) previously used exact, case-sensitive `WHERE key = ?`, failing on `"wifi password"` when stored as `"WiFi Password"`, and had no keyword/partial search.
- `Memory` did not enable `PRAGMA journal_mode=WAL` or `PRAGMA busy_timeout=5000`, and lacked `__enter__`/`__exit__`/`__del__` deterministic cleanup.
- Conversation isolation in `jarvis/ui/webview_app.py` (`_sync_agent_history_from_messages`) already rebuilds `agent.conversation_history` strictly from the active conversation's messages.

## 2. Improvements Implemented
- **`jarvis/memory.py`:**
  - Enabled `PRAGMA journal_mode=WAL` and `PRAGMA busy_timeout=5000`.
  - Added `__enter__`, `__exit__`, and `__del__` deterministic connection closing.
  - Updated `get_note(key)` to fall back to case-insensitive `LOWER(TRIM(key))` matching.
  - Added `search_notes(query, limit=5)` with keyword scoring across keys and values.
  - Added `build_memory_context(memory, query, max_entries=5, max_chars=600)` labeling retrieved notes as reference-only data.
- **`jarvis/tools/notes.py`:** Updated `recall` to fall back to `search_notes(key, limit=5)` when exact/case-insensitive lookup misses.
- **`tests/test_memory_isolation.py`:** Added deterministic tests for exact/case-insensitive/keyword recall, context injection limits, and persistence across reopen.

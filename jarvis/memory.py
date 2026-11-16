import os
import json
import sqlite3
import threading
import time
from jarvis.config import DATA_DIR

DB_PATH = os.path.join(DATA_DIR, 'jarvis_memory.db')

class Memory:
    def __init__(self):
        os.makedirs(DATA_DIR, exist_ok=True)
        self._lock = threading.Lock()
        self.conn = sqlite3.connect(DB_PATH, timeout=10.0, check_same_thread=False)
        self._init_db()
    
    def _init_db(self):
        with self._lock:
            c = self.conn.cursor()
            c.execute('''CREATE TABLE IF NOT EXISTS conversations (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                role TEXT NOT NULL,
                content TEXT NOT NULL,
                timestamp REAL NOT NULL
            )''')
            c.execute('''CREATE TABLE IF NOT EXISTS notes (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                key TEXT UNIQUE NOT NULL,
                value TEXT NOT NULL,
                timestamp REAL NOT NULL
            )''')
            self.conn.commit()
    
    def add_message(self, role, content):
        with self._lock:
            c = self.conn.cursor()
            c.execute('INSERT INTO conversations (role, content, timestamp) VALUES (?, ?, ?)',
                      (role, content, time.time()))
            self.conn.commit()
    
    def get_history(self, limit=50):
        with self._lock:
            c = self.conn.cursor()
            c.execute('SELECT role, content FROM conversations ORDER BY id DESC LIMIT ?', (limit,))
            rows = c.fetchall()
            rows.reverse()
            return [{'role': r[0], 'content': r[1]} for r in rows]
    
    def clear_history(self):
        with self._lock:
            c = self.conn.cursor()
            c.execute('DELETE FROM conversations')
            self.conn.commit()
    
    def save_note(self, key, value):
        with self._lock:
            c = self.conn.cursor()
            c.execute('INSERT OR REPLACE INTO notes (key, value, timestamp) VALUES (?, ?, ?)',
                      (key, value, time.time()))
            self.conn.commit()
    
    def get_note(self, key):
        with self._lock:
            c = self.conn.cursor()
            c.execute('SELECT value FROM notes WHERE key = ?', (key,))
            row = c.fetchone()
            return row[0] if row else None
    
    def get_all_notes(self):
        with self._lock:
            c = self.conn.cursor()
            c.execute('SELECT key, value FROM notes ORDER BY key')
            return {r[0]: r[1] for r in c.fetchall()}
    
    def close(self):
        with self._lock:
            try:
                self.conn.close()
            except Exception:
                pass

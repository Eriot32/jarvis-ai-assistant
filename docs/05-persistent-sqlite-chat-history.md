# 05 â€” Persistent Local SQLite Chat History & Sidebar History UI

**Status:** Selesai di branch `feat/flip-transition-glass-appearance`

---

## 1. Ringkasan Fitur & Tujuan

Menambahkan sistem **Chat History lokal persisten berbasis SQLite** lengkap dengan UI History di sidebar kiri, isolasi konteks penuh antar percakapan, serta pemulihan aman setelah restart atau interrupt.

Fitur utama:
- **Penyimpanan Lokal SQLite (`data/chat_history.sqlite3`):** Memakai `sqlite3` bawaan Python (tanpa dependency tambahan), `PRAGMA journal_mode = WAL`, `PRAGMA foreign_keys = ON`, `schema_meta` untuk versioning/migrasi, dan query terparameterisasi. Tidak menyimpan API key, kredensial, atau raw audio.
- **Auto-Save & Crash Recovery:** Pesan user dan balasan asisten langsung tersimpan dengan status (`complete`, `streaming`, `interrupted`, `failed`). Jika aplikasi tertutup saat streaming, saat startup berikutnya pesan `streaming` yang tertinggal otomatis dipulihkan menjadi `interrupted`.
- **Auto-Title Deterministik:** Judul percakapan otomatis dibentuk dari pesan user pertama (dirapikan spasi/newline, dipotong rapi di batas kata â‰¤ 52 karakter), tanpa memanggil LLM tambahan.
- **Isolasi Konteks Ketat:**
  - Setiap percakapan punya UUID sendiri dan konteks sendiri.
  - Membuka percakapan lama membangun ulang `agent.conversation_history` **khusus** dari pesan percakapan tersebut (tanpa menjalankan ulang tool).
  - Berpindah percakapan atau menekan **New Chat** saat generasi sedang berlangsung akan membatalkan generasi lama secara aman sehingga balasan lama tidak pernah mencemari percakapan yang baru dipilih.
- **Sidebar History UI:**
  - Tombol **`+ New Chat`** (juga via `Ctrl + K`).
  - Input **Search chatsâ€¦** (mencari judul & isi pesan, menampilkan potongan kecocokan).
  - Pengelompokan otomatis: **Pinned**, **Today**, **Yesterday**, **Previous 7 days**, **Earlier**.
  - Menu aksi **`...`** per baris: **Rename** (inline input di baris), **Pin / Unpin**, dan **Delete** (konfirmasi 2 langkah di dalam menu, tanpa `window.confirm`).
  - Empty state rapi saat belum ada percakapan tersimpan.

---

## 2. File yang Dibuat / Diubah

- `s1lf1/history/__init__.py` & `s1lf1/history/store.py` *(baru)* â€” `ChatHistoryStore`, `derive_title()`, skema `conversations` + `messages` + `schema_meta`, CRUD lengkap, search, dan `recover_stale_streaming()`.
- `s1lf1/ui/webview_app.py` â€” Integrasi `ChatHistoryStore` ke `S1LF1WebviewApp`, metode bridge (`create_conversation`, `list_conversations`, `get_conversation`, `rename_conversation`, `pin_conversation`, `delete_conversation`, `search_conversations`), `_sync_agent_context()`, `_cancel_inflight_for_switch()`, serta event `conversations` & `conversation_loaded`.
- `frontend/src/components/sidebar.ts` â€” Menambahkan `+ New Chat`, `Search chatsâ€¦`, daftar History terkelompok per tanggal, inline Rename, Pin/Unpin, Delete 2-step, dan empty state sambil mempertahankan section **Controls** di bagian bawah.
- `frontend/src/styles.css` â€” Styling `.rail-new-chat`, `.rail-history`, `.history-search`, `.history-row`, `.history-menu`, `.history-rename-input`, serta responsive collapse di `800Ã—600`.
- `frontend/src/dom.ts`, `types.ts`, `state/store.ts`, `state/bind-backend.ts`, `services/pywebview-backend.ts`, `services/mock-backend.ts`, `main.ts` â€” Icon baru (`plus`, `search`, `pin`, `trash`, `edit`, `moreHorizontal`), tipe & event History, dan persistensi `localStorage` di `MockBackend` untuk QA browser.
- `tests/test_chat_history.py` *(baru)* â€” 4 unit test SQLite repository (auto-title, reopen persistence, rename/pin/search/delete cascade, streaming crash recovery).
- `tests/test_webview_bridge.py` â€” Menambahkan `test_chat_history_crud_and_conversation_isolation` dan isolasi DB sementara di `setUp()`.

---

## 3. Skema Database (`data/chat_history.sqlite3`)

- **`schema_meta`:** `key TEXT PRIMARY KEY`, `value TEXT NOT NULL` (`schema_version = 1`).
- **`conversations`:** `id`, `title`, `created_at`, `updated_at`, `last_message_at`, `is_pinned`, `is_archived`, `mode`, `provider`, `model`.
- **`messages`:** `id`, `conversation_id` (`REFERENCES conversations(id) ON DELETE CASCADE`), `sequence`, `role`, `content`, `created_at`, `status`, `metadata_json`, dengan `UNIQUE(conversation_id, sequence)`.

---

## 4. Hasil Tes & Verifikasi

- `python -m unittest tests.test_chat_history tests.test_webview_bridge -v`: **13/13 PASS**.
- Full Python regression suite (`python -m unittest discover -s tests`): **493/493 PASS**.
- `npm run build` (`tsc --noEmit && vite build`): lulus dalam 159ms.
- QA browser (`1280Ã—800` & `800Ã—600`): **12/12 PASS** (empty state, kirim 2 chat terpisah, New Chat, pindah chat & verifikasi isolasi, Pin ke grup `Pinned`, inline Rename, Search & clear, persistensi setelah reload, Delete 2-step, dan collapsed sidebar 64px di `800Ã—600`) dengan 0 console error.
- `python -m PyInstaller --noconfirm s1lf1.spec` & smoke test `dist/s1lf1/s1lf1.exe --no-voice`: build sukses dan berjalan stabil (`alive after 4s: True`).

---

## 5. Catatan / Limitasi

- Pada layar sangat sempit (`â‰¤ 960px`, misalnya `800Ã—600`), sidebar menyusut ke mode icon rail 64px (tombol `+ New Chat`, `Home`, dan `Controls` tetap bisa dipakai, sedangkan daftar teks History disembunyikan agar area chat tetap lega).
- Riwayat disimpan 100% lokal di `data/chat_history.sqlite3` dan tidak disinkronkan ke cloud.



# S1LF1 â€” Master Project Context

Dokumen ini adalah ringkasan teknis lengkap proyek **S1LF1** (Windows Desktop AI Assistant). Kamu bisa langsung melampirkan atau menyalin file ini saat melanjutkan coding atau memberi prompt ke AI lain agar konteksnya langsung akurat tanpa perlu scan ulang dari nol.

---

## 1. Stack & Arsitektur Inti

- **Platform:** Windows Desktop (Windows 10/11, Python 3.14).
- **Desktop Shell:** `pywebview` (EdgeChromium / WebView2 runtime + WinForms native window).
- **Frontend:** Vanilla TypeScript + Vite 8 + Tailwind CSS v4 (`frontend/`), di-bundle ke `frontend/dist/` dan di-load langsung oleh PyWebView.
- **Packaging:** PyInstaller (`s1lf1.spec`) â†’ menghasilkan `dist/s1lf1/s1lf1.exe`.
- **Voice & Audio:** Pipeline lokal di `s1lf1/voice.py` (`ButlerSpeaker`, `MicrophoneManager`, `S1LF1VoiceDaemon`, Edge TTS / pyttsx3, WinMM) + real-time 32-band FFT visualizer (`s1lf1/audio_visualizer.py`).
- **AI Agent & Tools:** `s1lf1/agent.py` (`S1LF1Agent`), `s1lf1/agent_controller.py`, tool registry di `s1lf1/tools/*` (dieksekusi melalui `execute_tool()`).
- **Secrets & Config:**
  - API key **hanya** disimpan di Windows Credential Manager via `s1lf1/llm/credentials.py` (tidak pernah ditulis ke `config.json`, log, atau SQLite).
  - Pengaturan aplikasi & appearance disimpan di `data/config.json` via `s1lf1/config.py`.
  - Riwayat chat disimpan lokal di `data/chat_history.sqlite3` via `s1lf1/history/store.py`.

---

## 2. Struktur Folder Penting

```text
s1lf1-ai-assistant-develop/
â”œâ”€â”€ main.py                              # Entry point aplikasi
â”œâ”€â”€ s1lf1.spec                          # Konfigurasi PyInstaller
â”œâ”€â”€ data/                                # Seluruh mutable state lokal (portable)
â”‚   â”œâ”€â”€ config.json                      # Konfigurasi user + appearance
â”‚   â”œâ”€â”€ chat_history.sqlite3             # SQLite riwayat percakapan (WAL mode)
â”‚   â””â”€â”€ S1LF1_memory.db                 # Memori & catatan agent
â”œâ”€â”€ vtuber-assets/                       # Aset video avatar
â”‚   â”œâ”€â”€ while-silent.webm                # VP9 + alpha (idle / listening)
â”‚   â”œâ”€â”€ while-talking-or-answering.webm  # VP9 + alpha (speaking)
â”‚   â””â”€â”€ *.mp4                            # Backup/fallback
â”œâ”€â”€ s1lf1/
â”‚   â”œâ”€â”€ config.py                        # DEFAULT_CONFIG, DEFAULT_APPEARANCE, load/save atomic
â”‚   â”œâ”€â”€ agent.py                         # S1LF1Agent + conversation_history
â”‚   â”œâ”€â”€ audio_visualizer.py              # 32-band FFT tap (mic & TTS PCM)
â”‚   â”œâ”€â”€ history/
â”‚   â”‚   â””â”€â”€ store.py                     # ChatHistoryStore (SQLite CRUD, search, crash recovery)
â”‚   â”œâ”€â”€ llm/
â”‚   â”‚   â”œâ”€â”€ credentials.py               # Windows Credential Manager (win32cred)
â”‚   â”‚   â””â”€â”€ manager.py                   # PROVIDER_REGISTRY, PROVIDER_LABELS, apply_settings
â”‚   â””â”€â”€ ui/
â”‚       â””â”€â”€ webview_app.py               # S1LF1BridgeAPI, S1LF1WebviewApp, native DWM helpers
â”œâ”€â”€ frontend/
â”‚   â”œâ”€â”€ index.html                       # Main Floating Island dashboard
â”‚   â”œâ”€â”€ floating.html                    # Transparent Floating Elf Companion
â”‚   â””â”€â”€ src/
â”‚       â”œâ”€â”€ main.ts                      # Boot main window + shortcut Ctrl+K / Ctrl+,
â”‚       â”œâ”€â”€ floating.ts                  # Floating companion + hidden 3-icon dock + chat popover
â”‚       â”œâ”€â”€ styles.css                   # Design tokens, dynamic glass CSS vars, layout & responsive
â”‚       â”œâ”€â”€ dom.ts                       # Helper DOM aman (tanpa innerHTML dinamis) + SVG icon set
â”‚       â”œâ”€â”€ types.ts                     # Kontrak TypeScript bersama (Backend, State, Events)
â”‚       â”œâ”€â”€ state/
â”‚       â”‚   â”œâ”€â”€ store.ts                 # Minimal observable Store
â”‚       â”‚   â”œâ”€â”€ bind-backend.ts          # Handler event dari Python ke Store
â”‚       â”‚   â”œâ”€â”€ appearance.ts            # Preset glass, normalizeAppearance, applyAppearanceToDom
â”‚       â”‚   â””â”€â”€ view-transition.ts       # Composite Home <-> Conversation transition controller
â”‚       â”œâ”€â”€ services/
â”‚       â”‚   â”œâ”€â”€ backend.ts               # Auto-detect PyWebView vs MockBackend
â”‚       â”‚   â”œâ”€â”€ pywebview-backend.ts     # Adapter ke window.pywebview.api
â”‚       â”‚   â”œâ”€â”€ mock-backend.ts          # Mock browser dev + localStorage persistence (?demo=1)
â”‚       â”‚   â””â”€â”€ audio-feed.ts            # Stream FFT frame ke RadialVisualizer
â”‚       â””â”€â”€ components/
â”‚           â”œâ”€â”€ sidebar.ts               # + New Chat, Home, History (search/group/pin/rename/delete), Controls
â”‚           â”œâ”€â”€ header.ts                # Top view pill & connection status
â”‚           â”œâ”€â”€ avatar-stage.ts          # Status pill + 1:1 circular portrait + radial FFT ring
â”‚           â”œâ”€â”€ radial-visualizer.ts     # Canvas 32-band radial spectrum
â”‚           â”œâ”€â”€ chat-view.ts             # Timeline chat, in-place streaming, safe code blocks
â”‚           â”œâ”€â”€ composer.ts              # Auto-grow textarea, Speak (PTT), Send/Stop
â”‚           â”œâ”€â”€ quick-cards.ts           # 3 kartu aksi cepat di Home
â”‚           â”œâ”€â”€ settings-drawer.ts       # Drawer Settings: Appearance, AI Provider + Language, Apps
â”‚           â””â”€â”€ toast.ts                 # Notifikasi toast
â”œâ”€â”€ tests/
â”‚   â”œâ”€â”€ test_webview_bridge.py           # Unit test bridge, appearance, isolasi chat history
â”‚   â””â”€â”€ test_chat_history.py             # Unit test SQLite ChatHistoryStore
â””â”€â”€ docs/                                # Dokumentasi laporan fitur & konteks ini
```

---

## 3. Kontrak JS â†” Python Bridge (`S1LF1BridgeAPI`)

Frontend berkomunikasi dengan Python melalui `window.pywebview.api.<method>()`, dan Python mengirim event async ke frontend lewat `window.__S1LF1Dispatch(event)` (serta audio FFT via `window.__S1LF1Audio(frame)`).

**Method Bridge yang Tersedia:**
- **Core Chat & Voice:** `get_initial_state()`, `send_message(text)`, `stop_generation()`, `push_to_talk()`, `set_mic_muted(muted)`, `test_microphone()`, `set_speaker(name)`, `test_voice()`
- **Window & Companion:** `set_placement(placement)`, `activate_dashboard()`
- **Settings & Apps:** `get_service_settings()`, `save_service_settings(settings)`, `test_connection(settings)`, `scan_apps()`
- **Dynamic Glass Appearance:** `get_appearance()`, `preview_appearance(settings)`, `save_appearance(settings)`, `reset_appearance()`
- **Persistent Chat History:** `create_conversation()`, `list_conversations(query?)`, `get_conversation(id)`, `rename_conversation(id, title)`, `pin_conversation(id, pinned)`, `delete_conversation(id)`, `search_conversations(query)`

**Event yang Dikirim Python â†’ Frontend:**
`status`, `generating`, `message`, `message_delta`, `message_done`, `mic_muted`, `placement`, `navigate`, `conversations`, `conversation_loaded`, `toast`.

---

## 4. Aturan Arsitektur Penting (Jangan Dilanggar Saat Prompt ke AI Lain)

1. **Jangan ganti arsitektur PyWebView** dan jangan kembalikan CustomTkinter (sudah dihapus di `0c1117a`).
2. **Jangan duplikasi backend AI / pipeline voice** â€” main dashboard dan floating companion berbagi 1 instance `S1LF1WebviewApp` & `S1LF1Agent`.
3. **Transparansi Windows:**
   - **Floating Companion** memakai `DwmExtendFrameIntoClientArea(-1, -1, -1, -1)` + `Form.BackColor = Color.Black` + `DWMSBT_NONE` + `DWMWCP_DONOTROUND` + `DWMWA_COLOR_NONE` (JANGAN pakai `Form.TransparencyKey` karena membuat WebView2 menjadi click-through / tidak bisa diklik atau di-drag).
   - **Main Window** memakai `DWMWA_SYSTEMBACKDROP_TYPE` (`DWMSBT_NONE` / `DWMSBT_TRANSIENTWINDOW` Acrylic) + CSS translucent layer terpisah dari teks/kontrol foreground.
4. **Isolasi Konteks Chat:** Setiap pergantian chat atau `New Chat` membatalkan generasi yang sedang berjalan dan membangun ulang `agent.conversation_history` khusus dari pesan milik percakapan aktif (tanpa menjalankan ulang tool).
5. **Keamanan:** Konten web/file/chat tidak pernah dirender lewat `innerHTML` dinamis; API key tidak pernah masuk `config.json` atau `chat_history.sqlite3`.

---

## 5. Perintah Build & Test Standar

```powershell
# 1. Typecheck & build frontend (Vite + TypeScript)
cd frontend; npm run build

# 2. Preview UI di browser (MockBackend dengan ?demo=1)
cd frontend; npx vite preview --host 127.0.0.1 --port 4173

# 3. Compile check & full Python unit tests
python -m compileall -q s1lf1 tests
python -m unittest discover -s tests

# 4. Build Windows executable (.exe)
python -m PyInstaller --noconfirm s1lf1.spec
.\dist\s1lf1\s1lf1.exe --no-voice
```




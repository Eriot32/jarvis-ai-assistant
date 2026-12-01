# S1LF1 " Master Project Context

Dokumen ini adalah ringkasan teknis lengkap proyek **S1LF1** (Windows Desktop AI Assistant). Kamu bisa langsung melampirkan atau menyalin file ini saat melanjutkan coding atau memberi prompt ke AI lain agar konteksnya langsung akurat tanpa perlu scan ulang dari nol.

---

## 1. Stack & Arsitektur Inti

- **Platform:** Windows Desktop (Windows 10/11, Python 3.14).
- **Desktop Shell:** `pywebview` (EdgeChromium / WebView2 runtime + WinForms native window).
- **Frontend:** Vanilla TypeScript + Vite 8 + Tailwind CSS v4 (`frontend/`), di-bundle ke `frontend/dist/` dan di-load langsung oleh PyWebView.
- **Packaging:** PyInstaller (`s1lf1.spec`) → menghasilkan `dist/s1lf1/s1lf1.exe`.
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
”œ”€”€ main.py                              # Entry point aplikasi
”œ”€”€ s1lf1.spec                          # Konfigurasi PyInstaller
”œ”€”€ data/                                # Seluruh mutable state lokal (portable)
”‚   ”œ”€”€ config.json                      # Konfigurasi user + appearance
”‚   ”œ”€”€ chat_history.sqlite3             # SQLite riwayat percakapan (WAL mode)
”‚   ”””€”€ S1LF1_memory.db                 # Memori & catatan agent
”œ”€”€ vtuber-assets/                       # Aset video avatar
”‚   ”œ”€”€ while-silent.webm                # VP9 + alpha (idle / listening)
”‚   ”œ”€”€ while-talking-or-answering.webm  # VP9 + alpha (speaking)
”‚   ”””€”€ *.mp4                            # Backup/fallback
”œ”€”€ s1lf1/
”‚   ”œ”€”€ config.py                        # DEFAULT_CONFIG, DEFAULT_APPEARANCE, load/save atomic
”‚   ”œ”€”€ agent.py                         # S1LF1Agent + conversation_history
”‚   ”œ”€”€ audio_visualizer.py              # 32-band FFT tap (mic & TTS PCM)
”‚   ”œ”€”€ history/
”‚   ”‚   ”””€”€ store.py                     # ChatHistoryStore (SQLite CRUD, search, crash recovery)
”‚   ”œ”€”€ llm/
”‚   ”‚   ”œ”€”€ credentials.py               # Windows Credential Manager (win32cred)
”‚   ”‚   ”””€”€ manager.py                   # PROVIDER_REGISTRY, PROVIDER_LABELS, apply_settings
”‚   ”””€”€ ui/
”‚       ”””€”€ webview_app.py               # S1LF1BridgeAPI, S1LF1WebviewApp, native DWM helpers
”œ”€”€ frontend/
”‚   ”œ”€”€ index.html                       # Main Floating Island dashboard
”‚   ”œ”€”€ floating.html                    # Transparent Floating Elf Companion
”‚   ”””€”€ src/
”‚       ”œ”€”€ main.ts                      # Boot main window + shortcut Ctrl+K / Ctrl+,
”‚       ”œ”€”€ floating.ts                  # Floating companion + hidden 3-icon dock + chat popover
”‚       ”œ”€”€ styles.css                   # Design tokens, dynamic glass CSS vars, layout & responsive
”‚       ”œ”€”€ dom.ts                       # Helper DOM aman (tanpa innerHTML dinamis) + SVG icon set
”‚       ”œ”€”€ types.ts                     # Kontrak TypeScript bersama (Backend, State, Events)
”‚       ”œ”€”€ state/
”‚       ”‚   ”œ”€”€ store.ts                 # Minimal observable Store
”‚       ”‚   ”œ”€”€ bind-backend.ts          # Handler event dari Python ke Store
”‚       ”‚   ”œ”€”€ appearance.ts            # Preset glass, normalizeAppearance, applyAppearanceToDom
”‚       ”‚   ”””€”€ view-transition.ts       # Composite Home <-> Conversation transition controller
”‚       ”œ”€”€ services/
”‚       ”‚   ”œ”€”€ backend.ts               # Auto-detect PyWebView vs MockBackend
”‚       ”‚   ”œ”€”€ pywebview-backend.ts     # Adapter ke window.pywebview.api
”‚       ”‚   ”œ”€”€ mock-backend.ts          # Mock browser dev + localStorage persistence (?demo=1)
”‚       ”‚   ”””€”€ audio-feed.ts            # Stream FFT frame ke RadialVisualizer
”‚       ”””€”€ components/
”‚           ”œ”€”€ sidebar.ts               # + New Chat, Home, History (search/group/pin/rename/delete), Controls
”‚           ”œ”€”€ header.ts                # Top view pill & connection status
”‚           ”œ”€”€ avatar-stage.ts          # Status pill + 1:1 circular portrait + radial FFT ring
”‚           ”œ”€”€ radial-visualizer.ts     # Canvas 32-band radial spectrum
”‚           ”œ”€”€ chat-view.ts             # Timeline chat, in-place streaming, safe code blocks
”‚           ”œ”€”€ composer.ts              # Auto-grow textarea, Speak (PTT), Send/Stop
”‚           ”œ”€”€ quick-cards.ts           # 3 kartu aksi cepat di Home
”‚           ”œ”€”€ settings-drawer.ts       # Drawer Settings: Appearance, AI Provider + Language, Apps
”‚           ”””€”€ toast.ts                 # Notifikasi toast
”œ”€”€ tests/
”‚   ”œ”€”€ test_webview_bridge.py           # Unit test bridge, appearance, isolasi chat history
”‚   ”””€”€ test_chat_history.py             # Unit test SQLite ChatHistoryStore
”””€”€ docs/                                # Dokumentasi laporan fitur & konteks ini
```

---

## 3. Kontrak JS †” Python Bridge (`S1LF1BridgeAPI`)

Frontend berkomunikasi dengan Python melalui `window.pywebview.api.<method>()`, dan Python mengirim event async ke frontend lewat `window.__S1LF1Dispatch(event)` (serta audio FFT via `window.__S1LF1Audio(frame)`).

**Method Bridge yang Tersedia:**
- **Core Chat & Voice:** `get_initial_state()`, `send_message(text)`, `stop_generation()`, `push_to_talk()`, `set_mic_muted(muted)`, `test_microphone()`, `set_speaker(name)`, `test_voice()`
- **Window & Companion:** `set_placement(placement)`, `activate_dashboard()`
- **Settings & Apps:** `get_service_settings()`, `save_service_settings(settings)`, `test_connection(settings)`, `scan_apps()`
- **Dynamic Glass Appearance:** `get_appearance()`, `preview_appearance(settings)`, `save_appearance(settings)`, `reset_appearance()`
- **Persistent Chat History:** `create_conversation()`, `list_conversations(query?)`, `get_conversation(id)`, `rename_conversation(id, title)`, `pin_conversation(id, pinned)`, `delete_conversation(id)`, `search_conversations(query)`

**Event yang Dikirim Python → Frontend:**
`status`, `generating`, `message`, `message_delta`, `message_done`, `mic_muted`, `placement`, `navigate`, `conversations`, `conversation_loaded`, `toast`.

---

## 4. Aturan Arsitektur Penting (Jangan Dilanggar Saat Prompt ke AI Lain)

1. **Jangan ganti arsitektur PyWebView** dan jangan kembalikan CustomTkinter (sudah dihapus di `0c1117a`).
2. **Jangan duplikasi backend AI / pipeline voice** " main dashboard dan floating companion berbagi 1 instance `S1LF1WebviewApp` & `S1LF1Agent`.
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




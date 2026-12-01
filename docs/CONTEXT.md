# S1LF1 — Master Project Context

Ringkasan teknis proyek **S1LF1** (Windows desktop AI assistant). Pakai dokumen ini untuk onboarding cepat atau sebagai konteks saat memberi prompt ke AI lain. Untuk panduan produk, lihat [`../README.md`](../README.md); untuk peta dokumentasi, lihat [`README.md`](./README.md).

Dokumen ini menjelaskan kondisi kode per **2026-12-01**. Kalau berbeda dengan kode, kode dan test yang benar.

---

## 1. Stack & Arsitektur Inti

- **Platform:** Windows 10/11, Python 3.14.
- **Desktop shell:** `pywebview` (EdgeChromium/WebView2 + WinForms native window).
- **Frontend:** Vanilla TypeScript + Vite 8 + Tailwind CSS v4 di `frontend/`, di-bundle ke `frontend/dist/` lalu dimuat PyWebView. Dua window: dashboard utama (`index.html`) dan floating companion (`floating.html`).
- **Packaging:** PyInstaller (`S1LF1.spec`) → `dist/s1lf1/s1lf1.exe` (one-folder). Rilis: `build_release.ps1` → zip portabel + installer Inno Setup opsional.
- **Voice & audio:** `s1lf1/voice.py` (`ButlerSpeaker`, `MicrophoneManager`, `S1LF1VoiceDaemon`, edge-tts/pyttsx3, WinMM) + visualizer 32-band FFT di `s1lf1/audio_visualizer.py`.
- **Agent:** `s1lf1/agent.py` (`S1LF1Agent`), `s1lf1/agent_controller.py` (satu jalur eksekusi: loop tool, batas iterasi, stop, status), tool registry di `s1lf1/tools/*` yang dijalankan lewat `execute_tool()`.
- **LLM:** adapter multi-provider di `s1lf1/llm/` (OpenAI, Gemini, Groq, OpenRouter + endpoint OpenAI-compatible).
- **Secrets:** API key hanya di Windows Credential Manager via `s1lf1/llm/credentials.py`. Kunci pencarian opsional Tavily/Serper juga di Credential Manager.
- **Penyimpanan lokal:** `data/config.json` (pengaturan + appearance), `data/s1lf1_memory.db` (memori/catatan + reminder), `data/chat_history.sqlite3` (riwayat chat).
- **Keamanan file:** `s1lf1/security/paths.py` membatasi akses file tool ke workspace yang disetujui dan memblokir path sensitif (config, database, log).

---

## 2. Struktur Folder

```text
s1lf1-ai-assistant/
├── main.py                              # Entry point (GUI / --cli / --no-voice)
├── version.py                           # Sumber versi tunggal
├── S1LF1.spec                           # Konfigurasi PyInstaller
├── installer.iss                        # Script Inno Setup 6
├── build_release.ps1                    # Pipeline rilis (zip + installer opsional)
├── requirements.txt                     # Pin dependensi runtime
├── requirements-build.txt               # Tooling build
├── data/                                # Mutable state saat runtime (tidak di-commit)
│   ├── config.json                      # Pengaturan user + appearance
│   ├── s1lf1_memory.db                  # Memori, catatan, dan reminder (SQLite)
│   ├── chat_history.sqlite3             # Riwayat percakapan (SQLite, WAL)
│   ├── logs/s1lf1.log                   # Log error rotasi
│   ├── app_catalog.json                 # Katalog app hasil scan
│   ├── full_disk_apps.json              # Index app deep scan (opsional)
│   ├── system_apps.json                 # Override app bawaan Windows
│   └── README-CONFIG.txt                # Penjelasan isi folder data
├── s1lf1/
│   ├── config.py                        # DEFAULT_CONFIG, DEFAULT_APPEARANCE, load/save atomic
│   ├── agent.py                         # S1LF1Agent + conversation_history
│   ├── agent_controller.py              # Loop tool, limit iterasi, cancel, status
│   ├── memory.py                        # SQLite memori + catatan
│   ├── reminders.py                     # ReminderStore (SQLite, thread-safe)
│   ├── history/
│   │   └── store.py                     # ChatHistoryStore (CRUD, search, crash recovery)
│   ├── llm/
│   │   ├── base.py                      # LLMResponse/ToolCall/Usage + ProviderError
│   │   ├── manager.py                   # Provider factory + persistensi settings
│   │   ├── credentials.py               # Windows Credential Manager + migrasi
│   │   ├── capabilities.py              # Metadata capability per provider/model
│   │   └── providers/                   # openai, openai_compat, gemini, groq, openrouter
│   ├── security/
│   │   └── paths.py                     # Policy path, workspace, proteksi file sensitif
│   ├── tools/
│   │   ├── registry.py                  # @register, execute_tool(), budget, policy, approval
│   │   ├── apps.py                      # App catalog + 6-tier resolver
│   │   ├── audio.py                     # Volume, mute, output device
│   │   ├── browser.py                   # Playwright automation
│   │   ├── files.py                     # Baca/tulis/edit/scan file
│   │   ├── input_text.py                # Ketik teks ke aplikasi fokus
│   │   ├── notes.py                     # remember/recall
│   │   ├── reminders.py                 # CRUD reminder
│   │   ├── search_backends.py           # Tavily + Serper, fail-through
│   │   ├── system.py                    # Proses, power, clipboard, screenshot, info
│   │   ├── ui_automation.py             # Windows UI Automation
│   │   ├── web.py                       # Buka URL, baca halaman, search_web
│   │   └── workflow.py                  # Workflow lintas aplikasi (bounded)
│   ├── ui/
│   │   └── webview_app.py               # S1LF1BridgeAPI, S1LF1WebviewApp, helper DWM
│   ├── audio_visualizer.py              # Tap FFT 32 band (mic & TTS)
│   ├── observability.py                 # Logging/telemetry lokal
│   ├── search_answer.py                 # Sintesis jawaban dari hasil pencarian
│   ├── translation.py                   # Deteksi bahasa + kebijakan bahasa balasan
│   ├── tts.py                           # edge-tts, pembersihan teks, playback MCI
│   ├── voice.py                         # Mic, STT, output suara, voice daemon
│   └── workflow.py                      # Model workflow lintas aplikasi
├── frontend/
│   ├── index.html                       # Dashboard Floating Island
│   ├── floating.html                    # Floating companion transparan
│   └── src/
│       ├── main.ts                      # Boot dashboard + shortcut Ctrl+K / Ctrl+,
│       ├── floating.ts                  # Companion + dock + chat popover
│       ├── dom.ts                       # Helper DOM aman + ikon SVG
│       ├── markdown.ts                  # Render markdown/KaTeX yang di-sanitize
│       ├── status.ts                    # Label status eksekusi
│       ├── styles.css                   # Design token, glass CSS, layout responsif
│       ├── types.ts                     # Kontrak TypeScript bersama
│       ├── state/                       # store, bind-backend, appearance, view-transition
│       ├── services/                    # backend, pywebview-backend, mock-backend, audio-feed
│       └── components/                  # sidebar, header, avatar-stage, radial-visualizer,
│                                        # chat-view, composer, quick-cards, settings-drawer,
│                                        # approval-modal, demo-panel, toast
├── tests/                               # unittest suite (38 file); boundary Windows di-mock
├── scripts/                             # Helper eval/benchmark
├── vtuber-assets/                       # Loop video avatar (webm alpha + mp4 fallback)
└── docs/                                # Peta dokumentasi, CONTEXT, laporan fitur, arsip QA
```

---

## 3. Storage & Konfigurasi

| File | Isi | Catatan |
|---|---|---|
| `data/config.json` | Semua pengaturan non-rahasia + appearance | Ditulis atomic (`temp` + `os.replace`); `localhost` di `base_url` dinormalisasi ke `127.0.0.1` |
| `data/s1lf1_memory.db` | Memori key-value, catatan, dan reminder | Dipakai `memory.py` dan `reminders.py`; dilindungi dari file tool |
| `data/chat_history.sqlite3` | Percakapan, pesan, pin, judul | WAL mode, crash recovery, hanya lokal; dilindungi dari file tool |
| `data/app_catalog.json` | Nama app → path exe/lnk | Hasil "Scan my apps", boleh diedit manual |
| `data/full_disk_apps.json` | Index executable hasil deep scan | Opsional |
| `data/system_apps.json` | Override app/protocol bawaan | Boleh diedit manual |
| `data/logs/s1lf1.log` | Log error rotasi | File triage untuk bug report |

**Kunci `config.json` yang penting:**

| Key | Default | Fungsi |
|---|---|---|
| `provider`, `model`, `base_url`, `tools_supported` | kosong / `null` | Konfigurasi LLM; kosong = belum terhubung |
| `agent_name` | `"S1LF1"` | Nama agent di prompt/UI |
| `wake_words` | `["s1lf1","hey s1lf1","hi s1lf1"]` | Wake word voice daemon |
| `voice_enabled`, `voice_rate`, `voice_volume` | `true`, `-2`, `100` | Output suara dan SAPI |
| `mic_muted`, `mic_device_index` | `false`, `null` | Input mic |
| `stt_languages` | `["id-ID","en-US"]` | Urutan bahasa STT |
| `language` | `"auto"` | Bahasa balasan: `auto`, `id`, atau `en` |
| `tts_engine` | `"edge"` | `edge` (online) atau `pyttsx3` (offline) |
| `tts_voice_id`, `tts_voice_en` | `id-ID-GadisNeural`, `en-US-JennyNeural` | Voice edge-tts |
| `max_output_tokens` | `8192` | Batas output LLM |
| `max_history` | `50` | Pesan yang dipertahankan |
| `agent_max_iterations` | `10` | Maksimum ronde LLM per request |
| `extra_body` | `{}` | Field tambahan untuk request LLM |
| `tool_router_fallback` | `false` | Fallback router tool lokal saat model tidak mendukung tool |
| `approval_mode` | `"ask"` | Tool tier-2: `ask`, `allow`, atau `deny` |
| `approved_workspaces` | `[]` | Workspace tambahan yang diizinkan untuk file tool |
| `browser_allowed_dev_hosts` | `[]` | Host/port lokal tambahan yang boleh dibuka browser automation |
| `appearance` | `DEFAULT_APPEARANCE` | Preset/mode/opacity/blur/gradient |
| `whatsapp_contacts`, `discord_channels` | `{}` | Map nama → nomor/URL kanal |

API key LLM dan kunci pencarian Tavily/Serper **tidak pernah** ditulis ke `config.json`, log, atau SQLite. Semuanya di Windows Credential Manager (service `S1LF1`, satu entri per provider).

---

## 4. Kontrak JS ↔ Python Bridge

Frontend memanggil Python lewat `window.pywebview.api.<method>()`.

Python mengirim event lewat `window.__s1lf1Dispatch(event)` dan frame audio lewat `window.__s1lf1Audio(frame)`.

> **Known issue (2026-12-01):** frontend mendaftarkan `window.__S1LF1Dispatch` / `window.__S1LF1Audio` (huruf besar), sedangkan Python memanggil versi huruf kecil. Nama properti JavaScript case-sensitive, jadi event real-time (streaming, status, approval, audio) tidak sampai ke UI sampai casing di kedua sisi disamakan. Dokumen ini mencatat kondisi apa adanya; jangan mengubah satu sisi saja.

**Method bridge:**

- **Chat & voice:** `get_initial_state()`, `send_message(text, via_voice=False)`, `stop_generation()`, `push_to_talk()`, `speak_text(text, message_id=None)`, `stop_speech()`, `set_voice_enabled(enabled)`, `set_mic_muted(muted)`, `test_microphone()`, `set_speaker(name)`, `test_voice()`
- **Window & companion:** `set_placement(placement)`, `activate_dashboard()`, `open_external_url(url)`, `window_minimize()`, `window_toggle_maximize()`, `window_close()`, `window_set_max_button_rect(rect)`
- **Settings & apps:** `get_service_settings()`, `save_service_settings(settings)`, `set_approval_mode(mode)`, `save_language(language)`, `save_search_keys(keys)`, `test_search_key(provider)`, `test_connection(settings)`, `scan_apps()`
- **Appearance:** `get_appearance()`, `preview_appearance(settings)`, `save_appearance(settings)`, `reset_appearance()`
- **Riwayat chat:** `create_conversation()`, `list_conversations(query=None)`, `get_conversation(conversation_id)`, `rename_conversation(conversation_id, title)`, `pin_conversation(conversation_id, pinned)`, `delete_conversation(conversation_id)`, `search_conversations(query)`
- **Approval:** `resolve_tool_approval(request_id, approved)`, `qa_inject_approval(tool_name="run_command", arguments=None)` (khusus QA)

**Event Python → frontend:**

| Event | Payload penting |
|---|---|
| `status` | `status` |
| `generating` | `active` |
| `message` | `message` |
| `message_thinking` | `id`, `text`, `done`, `tokens` |
| `message_delta` | `id`, `text` |
| `message_done` | `id` |
| `speech` | `id`, `active` |
| `conversations` | `conversations`, `activeConversationId` |
| `conversation_loaded` | `conversationId`, `messages`, `view` |
| `window_state` | `maximized?`, `maxHover?` |
| `approval_request` | `request` |
| `approval_resolved` | `requestId` |

Event lain: `toast`, `voice_enabled`, `mic_muted`, `placement`, `navigate`, `appearance`, `audio_frame` (audio lewat kanal terpisah).

---

## 5. Aturan Arsitektur

1. **Jangan ganti PyWebView** dan jangan kembalikan CustomTkinter (dihapus di `0c1117a`).
2. **Satu backend:** dashboard dan floating companion berbagi satu `S1LF1WebviewApp` dan satu `S1LF1Agent`. Jangan duplikasi pipeline AI/voice.
3. **Transparansi Windows:**
   - Floating companion: `DwmExtendFrameIntoClientArea(-1,-1,-1,-1)` + `Form.BackColor = Black` + `DWMSBT_NONE` + `DWMWCP_DONOTROUND` + `DWMWA_COLOR_NONE`. Jangan pakai `Form.TransparencyKey` (membuat WebView2 click-through).
   - Main window: `DWMWA_SYSTEMBACKDROP_TYPE` (`DWMSBT_NONE`/Acrylic) + layer CSS transparan terpisah dari teks/kontrol.
4. **Isolasi konteks chat:** pindah chat atau New Chat membatalkan generasi berjalan dan membangun ulang `agent.conversation_history` dari pesan percakapan aktif saja, tanpa menjalankan ulang tool.
5. **Keamanan render:** konten web/file/chat tidak pernah dirender lewat `innerHTML` dinamis. Sanitasi lewat helper di `dom.ts` / `markdown.ts`.
6. **Rahasia:** API key tidak pernah masuk `config.json`, log, atau `chat_history.sqlite3`.
7. **Satu jalur eksekusi:** semua tool lewat `execute_tool()`; jangan panggil fungsi tool langsung dari UI.
8. **Dokumentasi:** peta ada di `docs/README.md`; arsip QA historis ada di `docs/archive/` dan bukan sumber kebenaran.

---

## 6. Perintah Build & Test

```powershell
# Frontend
cd frontend
npm run typecheck        # tsc --noEmit
npm run build            # typecheck + vite build ke frontend/dist
npx vite preview --host 127.0.0.1 --port 4173   # demo UI dengan ?demo=1

# Python
python -m compileall -q s1lf1 tests
python -m unittest discover -s tests            # 38 file test, boundary Windows di-mock
python main.py                                  # GUI
python main.py --cli                            # console
python main.py --no-voice                       # GUI tanpa mic loop

# Build executable
python -m PyInstaller --noconfirm S1LF1.spec
.\dist\s1lf1\s1lf1.exe --no-voice
```

Test memakai mock untuk registry, COM, pywin32, audio, dan network. Test hijau **bukan** bukti perilaku desktop; verifikasi manual tetap diperlukan untuk window/WebView2, mic, speech, tray, dan dialog approval tier-2.

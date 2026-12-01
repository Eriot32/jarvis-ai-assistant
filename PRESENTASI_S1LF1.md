# S1LF1 â€” Presentasi Deck

**Just A Rather Very Intelligent System**: Asisten AI Pribadi berbasis suara untuk Windows  
Versi: 1.1.0 | Bahasa: Indonesia (istilah teknis dalam bahasa aslinya)

---

## 1. Apa Itu S1LF1?

**S1LF1** singkatan dari *Just A Rather Very Intelligent System* adalah asisten AI pribadi berbasis suara untuk Windows (Windows 10 / 11, 64-bit).

Aplikasi ini mampu:
- Membuka dan menutup aplikasi
- Memindai dan meng-index setiap aplikasi terinstal
- Mengelola berkas dan folder
- Mengontrol volume sistem
- Mengatur pengingat (reminder)
- Mengambil screenshot
- Menjalankan perintah PowerShell
- Menjawab pertanyaan

Semua dapat dilakukan melalui perintah suara atau antarmuka desktop.

**Teknologi inti:**
- Backend: Python 3.14 + PyWebView (WebView2 / EdgeChromium)
- Frontend: Vite + TypeScript
- LLM: OpenAI-compatible endpoint (OpenAI, Gemini, Groq, OpenRouter)
- Distribusi: Portable zip atau installer (Inno Setup 6), tanpa perlu Python terinstall

---

## 2. Tujuan Aplikasi

Tujuan utama S1LF1 adalah menjadi asisten desktop pribadi yang memungkinkan pengguna mengontrol komputer Windows melalui perintah bahasa alami (suara atau ketik), tanpa perlu mencari menu atau mengetik perintah kompleks secara manual.

Dengan 55 *tool* terintegrasi, pengguna dapat mengotomatiskan tugas sehari-hari seperti meluncurkan aplikasi, mengelola berkas, mengatur pengingat, mencari web, dan mengontrol sistem â€” sekaligus menjaga keamanan dengan menyimpan *API key* di **Windows Credential Manager**, tidak pernah disimpan sebagai teks biasa (*plaintext*) atau di-*hardcode* dalam kode.

---

## 3. Fitur S1LF1

Aplikasi ini dilengkapi dengan 55 *tool* yang terkelompok dalam beberapa kategori:

| Kategori | Fitur Utama |
|----------|-------------|
| **Aplikasi** | *open_application* (buka app via 6-tier resolver), *close_application* (hentikan proses), *update_app_catalog* (scan aplikasi terinstal) |
| **Web & Browser** | *search_web*, *read_url*, *fetch_page*, *play_youtube*, *open_url*, otomatisasi browser (*browser_start, navigate, click, fill, screenshot,* dll.) |
| **File & Sistem** | *read_file, write_file, edit_file, append_file, scan_files, list_directory, system_info, manage_process, clipboard, take_screenshot, get_datetime, shutdown_system, get_volume, set_volume* |
| **Peringatan & Catatan** | *create_reminder, list_reminders, edit_reminder, cancel_reminder,* dan *remember / recall* (catatan persisten di SQLite) |
| **Otomatisasi Desktop** | *type_text, get_active_window, inspect_window, click_ui_element, set_ui_text,* dan serangkaian *UI Automation* untuk mengontrol jendela desktop |
| **Workflow** | *run_cross_app_workflow* (alur multi-langkah lintas browser, aplikasi desktop, dan berkas) |
| **Suara** | *Wake word detection* ("s1lf1", "hey s1lf1", "hi s1lf1"), *Speech-to-Text* via Google Web Speech, *Text-to-Speech* via edge-tts (neural) dengan fallback Windows SAPI5 |
| **Keamanan** | *Policy Engine* dengan mode persetujuan (*approval_mode*: ask / allow / deny) untuk *tool* tier-2 (berbahaya atau merusak) |

---

## 4. Alur Kerja Teknis

### Tech Stack

**Backend (Python 3.14):**
- `pywebview` â€” shell desktop UI (WebView2 / EdgeChromium)
- `openai`, `google-genai`, `groq`, `openrouter` â€” adapter LLM multi-provider
- `edge-tts`, `pyttsx3` â€” Text-to-Speech (neural + offline SAPI5 fallback)
- `SpeechRecognition` â€” Speech-to-Text (menggunakan Google Web Speech endpoint langsung)
- `pywin32`, `psutil`, `pyperclip` â€” Windows API, proses, dan clipboard
- `playwright` â€” otomatisasi browser
- `trafilatura` â€” ekstraksi teks halaman web
- `Pillow`, `sounddevice`, `numpy`, `imageio-ffmpeg` â€” gambar, audio, dan media

**Frontend (TypeScript + Vite):**
- `Vite` â€” build tool
- `TypeScript` â€” bahasa pemrograman
- `Tailwind CSS` â€” styling
- `marked`, `highlight.js`, `KaTeX` â€” rendering markdown, kode, dan LaTeX
- `dompurify` â€” sanitasi HTML

**Build & Distribusi:**
- `PyInstaller` â€” bundling executable
- `Inno Setup 6` â€” installer Windows

### Alur dari User Prompt sampai Response

1. **Input** â€” User mengetik atau mengucapkan perintah di antarmuka desktop (WebView2). Suara ditangkap melalui mikrofon dengan deteksi *wake word*, lalu ditranskripsi via *Speech-to-Text* (Google Web Speech, bahasa Indonesia prioritas).
2. **Bridge** â€” Pesan dikirim dari frontend ke Python melalui *PyWebView JavaScript bridge* (`S1LF1BridgeAPI`).
3. **AgentController** â€” Menerima task dan menjalankan loop terbatas: **Plan â†’ Execute â†’ Observe â†’ Evaluate â†’ Continue**, dengan batas maksimal 10 iterasi (konfigurable).
4. **System Prompt** â€” `S1LF1Agent` membangun *system prompt* yang berisi persona, waktu lokal saat ini, bahasa balasan, dan status gate keamanan (live).
5. **LLM Call** â€” Controller memanggil *LLM provider* (OpenAI-compatible endpoint) dengan 55 definisi fungsi (*tools*). Model memutuskan apakah perlu memanggil *tool* atau menjawab langsung.
6. **Tool Execution** â€” Jika model memanggil *tool*, eksekusi melewati `execute_tool()` di registry yang menindaklanjuti *Policy Engine*. *Tool* tier-2 mengikuti pengaturan persetujuan (*ask* = dialog konfirmasi, *allow* = jalankan langsung, *deny* = blokir).
7. **Hasil Tool** â€” Hasil eksekusi dikembalikan ke model sebagai *tool result*, dan loop berlanjut sampai task selesai atau mencapai batas iterasi.
8. **Respons Akhir** â€” Teks respons dikirim kembali ke frontend via bridge. Jika diaktifkan, dibaca nyaring melalui **TTS** (edge-tts neural voice: `id-ID-GadisNeural` untuk Indonesia, `en-US-JennyNeural` untuk Inggris, dengan fallback SAPI5 offline). Mikrofon dijeda selama bicara agar asisten tidak mendengar dirinya sendiri.
9. **Penyimpanan** â€” Percakapan dan catatan disimpan di database SQLite (`S1LF1_memory.db`) dalam folder `data/`.

---

## 5. Keunggulan

- **55 *tool* terintegrasi** untuk otomatisasi desktop Windows yang luas (aplikasi, berkas, sistem, browser, UI automation, reminder, dll.)
- **6-tier app resolver** untuk meluncurkan aplikasi secara pintar (katalog, disk index, Start Menu, registry, sistem bawaan, shell fallback)
- **Sistem persetujuan tier-2** (*ask / allow / deny*) melindungi *tool* berbahaya dari eksekusi tidak disengaja
- **Keamanan kredensial** â€” *API key* disimpan di **Windows Credential Manager**, tidak pernah di-*hardcode* atau disimpan sebagai teks biasa
- **Dukungan multi-provider LLM** â€” OpenAI, Gemini, Groq, OpenRouter, dan endpoint OpenAI-compatible lainnya
- **Prioritas bahasa Indonesia** â€” STT mencoba `id-ID` terlebih dahulu, TTS menggunakan suara neural Indonesia (`id-ID-GadisNeural`)
- **Voice-first** dengan *wake word detection* dan mode push-to-talk
- **Antarmuka modern** â€” transparent/frosted glass UI, avatar, *radial audio visualizer*, dan *status badge* real-time (Thinking, Waiting for model, Executing, Task completed/failed)
- **Tombol Stop** untuk membatalkan eksekusi yang sedang berlangsung
- **Bekerja offline** untuk *tool* non-jaringan (SAPI5 TTS sebagai fallback ketika edge-tts tidak tersedia)
- **Portable** â€” distribusi sebagai zip atau installer, tidak perlu Python terinstall, semua state ada di folder `data/`
- **Riwayat percakapan persisten** di SQLite, tersimpan antar sesi

---

*Dokumen ini disusun untuk keperluan presentasi deck. Istilah teknis sengaja ditulis dalam bahasa aslinya untuk memudahkan referensi teknis.*



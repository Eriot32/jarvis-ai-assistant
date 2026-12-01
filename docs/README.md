# S1LF1 â€” Dokumentasi Update UI/UX & Fitur

Folder ini menyimpan seluruh laporan perubahan UI/UX dan fitur S1LF1 secara terpisah per fase/prompt, plus satu file konteks utama untuk mempermudah pengembangan lanjutan atau prompting ke AI lain.

## Dokumen Utama

| File | Kegunaan |
|---|---|
| [`CONTEXT.md`](./CONTEXT.md) | **Master Context Project** â€” ringkasan arsitektur, struktur folder, kontrak JSâ†”Python bridge, storage, aturan kerja, dan perintah build/test. Siap dipakai untuk onboarding cepat atau ditempel ke prompt AI lain. |

## Daftar Laporan Fitur (Kronologis)

| No | File | Ringkasan | Status |
|---|---|---|---|
| 01 | [`01-floating-island-ui-and-avatar.md`](./01-floating-island-ui-and-avatar.md) | Rework UI macOS-inspired Floating Island Dark Glassmorphism, penggantian avatar elf baru, deduplikasi Controls ke sidebar, dan penghapusan legacy CustomTkinter UI. | Merged di `develop` (`0c1117a`) |
| 02 | [`02-transparent-floating-companion.md`](./02-transparent-floating-companion.md) | Transparent Floating Elf Companion (VP9 alpha `.webm`, Windows DWM per-pixel transparency yang clickable & draggable, hidden 3-icon dock, compact chat popover). | Merged di `develop` (`0c1117a`) |
| 03 | [`03-dynamic-glass-appearance.md`](./03-dynamic-glass-appearance.md) | Dynamic Glass Appearance System (3 preset, mode Solid/Frosted/Transparent, slider Opacity/Blur/Gradient, persistensi `data/config.json`, live Windows 11 DWM Acrylic). | Branch `feat/flip-transition-glass-appearance` |
| 04 | [`04-home-conversation-transition-ux.md`](./04-home-conversation-transition-ux.md) | Composite Home â†” Conversation Transition (Shared Element 1:1 avatar, Container Transform composer, Fade-Through 2 arah), code block formatting, in-place streaming, dan shortcut `Ctrl+K` / `Ctrl+,`. | Branch `feat/flip-transition-glass-appearance` |
| 05 | [`05-persistent-sqlite-chat-history.md`](./05-persistent-sqlite-chat-history.md) | Persistent Local SQLite Chat History (`data/chat_history.sqlite3`, WAL mode, crash recovery, isolasi konteks `agent.conversation_history`, Sidebar History + New Chat + Search/Pin/Rename/Delete). | Branch `feat/flip-transition-glass-appearance` |

## Konvensi Penambahan Laporan Baru

Setiap kali ada prompt fitur atau perbaikan baru:
1. Buat file baru dengan nomor urut berikutnya, misalnya `06-<nama-fitur>.md`.
2. Gunakan struktur standar: **Ringkasan â†’ File yang Diubah â†’ Arsitektur & Alur â†’ Hasil Tes & Verifikasi â†’ Catatan / Limitasi**.
3. Tambahkan 1 baris di tabel di atas dan perbarui bagian terkait di `CONTEXT.md` jika ada perubahan arsitektur atau bridge.


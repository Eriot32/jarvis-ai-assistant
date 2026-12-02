# S1LF1 — Dokumentasi

Dokumentasi proyek S1LF1. Halaman ini adalah **peta**: mulai dari sini, lalu ikuti tautan ke dokumen yang kamu butuhkan. Satu fakta punya satu pemilik — dokumen lain menautkan, bukan menyalin.

## Mulai di sini

| Dokumen | Isi | Bahasa |
|---|---|---|
| [`../README.md`](../README.md) | Panduan produk: instalasi, menjalankan dari source, arsitektur singkat, katalog 55 tool, konfigurasi, rilis, troubleshooting. | Inggris |
| [`CONTEXT.md`](./CONTEXT.md) | **Master project context**: stack, struktur folder, kontrak JS↔Python, storage, aturan arsitektur, perintah build/test. Cocok untuk onboarding atau dilampirkan ke prompt AI lain. | Indonesia |
| [`archive/README.md`](./archive/README.md) | Indeks laporan QA historis (Phase 0–5 dan diagnostik satu-off). **Bukan** dokumentasi fitur aktif. | Indonesia |

## Laporan fitur

Laporan produk yang masih relevan dengan kode saat ini. Semua sudah masuk ke branch `develop`.

| No | File | Ringkasan | Status |
|---|---|---|---|
| 01 | [`01-floating-island-ui-and-avatar.md`](./01-floating-island-ui-and-avatar.md) | Rework UI Floating Island dark glassmorphism, avatar elf baru, deduplikasi Controls ke sidebar, dan penghapusan legacy CustomTkinter. | Selesai — `develop` |
| 02 | [`02-transparent-floating-companion.md`](./02-transparent-floating-companion.md) | Floating Elf Companion transparan (VP9 alpha `.webm`, DWM per-pixel transparency, clickable & draggable, dock 3 ikon, chat popover). | Selesai — `develop` |
| 03 | [`03-dynamic-glass-appearance.md`](./03-dynamic-glass-appearance.md) | Dynamic Glass Appearance: preset Solid/Frosted/Transparent, slider Opacity/Blur/Gradient, persistensi `data/config.json`, DWM Acrylic. | Selesai — `develop` |
| 04 | [`04-home-conversation-transition-ux.md`](./04-home-conversation-transition-ux.md) | Transisi Home ↔ Conversation (shared element avatar, container transform composer, fade-through), code block, streaming, shortcut `Ctrl+K` / `Ctrl+,`. | Selesai — `develop` |
| 05 | [`05-persistent-sqlite-chat-history.md`](./05-persistent-sqlite-chat-history.md) | Riwayat chat lokal `data/chat_history.sqlite3` (WAL, crash recovery), isolasi konteks agent, sidebar History + New Chat + Search/Pin/Rename/Delete. | Selesai — `develop` |

## Arsip QA

[`archive/`](./archive/) menyimpan 19 laporan Phase 0–5 dan 3 laporan diagnostik satu-off dari November 2026. File-file itu adalah bukti pengujian pada masanya, bukan kondisi kode sekarang. Beberapa menyebut fitur yang sudah dihapus (selector Chat/Agent mode, application automation Task 4). Baca sebagai sejarah, dan verifikasi klaim apa pun ke kode serta test saat ini.

## Konvensi laporan baru

1. Laporan fitur produk memakai nomor urut berikutnya: `06-<nama-fitur>.md`, lalu tambahkan satu baris di tabel **Laporan fitur**.
2. Struktur standar: **Ringkasan → File yang Diubah → Arsitektur & Alur → Hasil Tes & Verifikasi → Catatan / Limitasi**.
3. Diagnostik satu-off, audit regresi, atau catatan QA sementara **tidak** masuk penomoran fitur. Simpan di `archive/reports/` dengan nama deskriptif dan tanggal di header.
4. Kalau perubahan menyentuh arsitektur, bridge, storage, atau perintah build, perbarui [`CONTEXT.md`](./CONTEXT.md) pada perubahan yang sama.

Dokumen adalah petunjuk, bukan kebenaran yang dapat dieksekusi. Saat dokumen dan kode berbeda, kode dan test yang menang — catat perbedaannya, jangan diam-diam memilih salah satu.

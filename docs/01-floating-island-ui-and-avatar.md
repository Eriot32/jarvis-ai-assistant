# 01 — Floating Island Dark Glass UI, Avatar Elf Baru & Pembersihan Controls

**Status:** Selesai & sudah ter-merge di `develop` (baseline `0c1117a`)

---

## 1. Ringkasan Fitur & Tujuan

Fase ini merombak tampilan utama J.A.R.V.I.S. ke arah desain **macOS-inspired Floating Island + Dark Glassmorphism** menggunakan PyWebView + Vite + TypeScript + Tailwind CSS v4, sekaligus mengganti karakter avatar menjadi model elf baru, menghilangkan duplikasi tombol kontrol, dan menghapus UI lama berbasis CustomTkinter.

Perubahan utama:
- **Shell Floating Island:** Window desktop dengan sudut membulat (`--radius-shell`), palet dark purple / deep indigo dengan ambient glow halus, dan kartu glassmorphism.
- **Avatar Elf Baru:** Mengganti aset video idle dan speaking ke model elf baru sambil mempertahankan circular portrait crop dan real-time 32-band radial FFT spectrum (ungu saat listening, hijau saat speaking).
- **Deduplikasi Controls:** Menghapus tombol kontrol yang duplikat di header, composer, dan menu Conversation lama; seluruh kontrol perangkat/tampilan (`Mic on/off`, pemilihan speaker, `Center panel / Floating window`, `Settings`) dipusatkan secara rapi di bagian bawah sidebar kiri (**Controls**).
- **Penghapusan Legacy UI:** Menghapus seluruh sisa modul CustomTkinter sehingga `jarvis/ui/` kini bersih dan hanya berisi `webview_app.py`.
- **Unified Backend & Language Setting:** Menyatukan alur pengiriman pesan (`sendMessage(text)`) dan menambahkan pilihan bahasa balasan (`Language`: Auto / Indonesian / English) di Settings drawer.

---

## 2. File Utama yang Terlibat

- `jarvis/ui/webview_app.py` — PyWebView shell, `JarvisBridgeAPI`, dan wiring ke `JarvisAgent` + `ButlerSpeaker` + `JarvisVoiceDaemon` + `AudioVisualizerTap`.
- `frontend/src/main.ts` — Layout utama `app-shell` → `app-island` → `sidebar` + `workspace` (`header`, `stage-col`, `chat-col`, `composer`, `quick-cards`).
- `frontend/src/components/sidebar.ts` — Rail navigasi kiri dan satu-satunya rumah untuk section **Controls**.
- `frontend/src/components/avatar-stage.ts` & `radial-visualizer.ts` — Circular avatar portrait + 32-band FFT spectrum real-time.
- `frontend/src/components/quick-cards.ts`, `composer.ts`, `settings-drawer.ts`, `header.ts`.
- `frontend/src/styles.css` — Design tokens dark glassmorphism dan responsive breakpoint (`1280×800` & `800×600`).
- `vtuber-assets/while-silent.mp4` & `while-talking-or-answering.mp4` (lalu di-upgrade ke `.webm` VP9 alpha di Fase 02).

---

## 3. Arsitektur & Alur Kerja Singkat

1. `main.py` menjalankan `run_webview_app()` yang membuka `frontend/dist/index.html` di PyWebView (`edgechromium`).
2. Saat boot, frontend memanggil `getInitialState()` untuk mengambil status mic, daftar speaker, placement avatar, status konfigurasi API key, dan pesan awal.
3. Frame audio FFT dari mikrofon & TTS dikirim dari Python (`AudioVisualizerTap`) ke `window.__jarvisAudio(frame)` dan digambar secara live di `<canvas class="stage-canvas">`.
4. Penyimpanan API key ditangani oleh `jarvis/llm/credentials.py` langsung ke **Windows Credential Manager** (`win32cred`), tidak pernah ditulis ke `config.json`.

---

## 4. Hasil Tes & Verifikasi

- Build frontend (`tsc --noEmit && vite build`) sukses tanpa error.
- Pengujian visual di `1280×800` dan `800×600` (collapsed 64px icon rail) terverifikasi rapi tanpa tombol duplikat.
- Unit test bridge (`tests/test_webview_bridge.py`) dan seluruh test suite Python lulus.
- Packaged executable `dist/Jarvis/Jarvis.exe` berhasil dibuild lewat `Jarvis.spec`.

---

## 5. Catatan / Limitasi

- Pada titik ini perpindahan antara layar Home dan Conversation masih berupa perpindahan `dataset.view` langsung (`display: none`), yang kemudian diperbaiki menjadi transisi komposit mulus di [`04-home-conversation-transition-ux.md`](./04-home-conversation-transition-ux.md).

# 02 â€” Transparent Floating Elf Companion & Hidden Interactive Dock

**Status:** Selesai & sudah ter-merge di `develop` (baseline `0c1117a`)

---

## 1. Ringkasan Fitur & Tujuan

Meng-upgrade mode **Floating Window** menjadi **Transparent Desktop Companion** bergaya desktop pet / macOS floating widget: hanya karakter elf yang melayang langsung di atas desktop Windows tanpa kotak abu-abu, tanpa bingkai window, dan tetap bisa diklik serta digeser (drag).

Fitur utama:
- **Real Video Alpha Transparency:** Kedua video avatar (idle & talking) diproses background removal dan di-encode ke format **WebM VP9 dengan alpha channel (`yuva420p`, `alpha_mode=1`)** agar rambut, telinga, dan pakaian tetap tajam tanpa chroma-key kasar.
- **Native Windows Per-Pixel Transparency (Clickable & Draggable):** Mengatasi bug PyWebView 6.x WinForms yang sebelumnya menampilkan kotak abu-abu `#F0F0F0` dan mengatasi bug `TransparencyKey` yang membuat karakter tidak bisa diklik/digeser.
- **Hidden 3-Icon Control Dock:** Awalnya hanya karakter elf yang tampil. Saat karakter diklik, muncul dock horizontal kompak (`140Ã—48px`, 3 tombol bulat `40Ã—40px`):
  1. **Chat (`message-circle`):** Membuka compact chat popover yang terhubung langsung ke backend `S1LF1Agent` yang sama.
  2. **Mic On/Off (`mic` / `mic-off` + status dot):** Mengontrol mute/unmute mikrofon nyata di `S1LF1VoiceDaemon`.
  3. **Dashboard (`layout-dashboard`):** Membawa main dashboard S1LF1 kembali ke depan pada view Home tanpa menutup proses Python.
- **Drag-to-Move:** Karakter memakai `.pywebview-drag-region` dengan deteksi jarak pointer (`> 8px`) agar menggeser karakter tidak tidak sengaja membuka/menutup dock.

---

## 2. File Utama yang Terlibat

- `vtuber-assets/while-silent.webm` & `vtuber-assets/while-talking-or-answering.webm` â€” Aset video VP9 alpha.
- `s1lf1/ui/webview_app.py` â€” `_open_floating_window()` dan `_apply_transparent_window_style(win)` yang dijalankan pada `win.events.loaded`.
- `frontend/floating.html` & `frontend/src/floating.ts` â€” Stage karakter transparan, hidden 3-icon dock, dan compact chat popover.
- `frontend/src/styles.css` â€” Styling `.companion-stage`, `.companion-video`, `.companion-dock`, `.companion-chat-popover` (tanpa wide `drop-shadow` yang bisa menimbulkan halo).
- `s1lf1.spec` â€” Memastikan aset `.webm` ikut terpaket di PyInstaller.

---

## 3. Arsitektur & Solusi Native Windows Transparency

Pada `pywebview 6.2.1` (WinForms + EdgeChromium):
1. **Masalah awal:** `transparent=True` mengatur `WebView2.DefaultBackgroundColor = Color.Transparent`, tetapi membiarkan `Form.BackColor = SystemColors.Control` (`#F0F0F0`) dan DWM Mica backdrop aktif, sehingga muncul kotak abu-abu.
2. **Masalah kedua (`TransparencyKey`):** Mengatur `Form.TransparencyKey = #010203` menghilangkan kotak abu-abu, tetapi hit-tester Windows `LWA_COLORKEY` membaca permukaan GDI WinForms (yang seluruhnya `#010203`), bukan permukaan DirectComposition WebView2 â€” akibatnya `WindowFromPoint` mengembalikan `0` dan karakter tidak bisa diklik/digeser.
3. **Solusi final (`_apply_transparent_window_style`):**
   - `form.TransparencyKey = Color.Empty` dan `form.BackColor = Color.Black`
   - `wv.DefaultBackgroundColor = Color.Transparent`
   - `DwmSetWindowAttribute(hwnd, 38, 1)` (`DWMSBT_NONE`)
   - `DwmSetWindowAttribute(hwnd, 33, 1)` (`DWMWCP_DONOTROUND`)
   - `DwmSetWindowAttribute(hwnd, 34, 0xFFFFFFFE)` (`DWMWA_COLOR_NONE`)
   - `DwmExtendFrameIntoClientArea(hwnd, MARGINS(-1, -1, -1, -1))`
   - Dijalankan pada event `loaded` (bukan `shown`) agar tidak memutus inisialisasi `CreateCoreWebView2ControllerAsync`.

---

## 4. Hasil Tes & Verifikasi

- Probe live WinForms + `WindowFromPoint`: `clickable=True` (sebelumnya `False` dengan `TransparencyKey`), klik karakter membuka `.companion-dock.is-open`, dan `win.move()` memindahkan posisi window dengan mulus.
- QA visual browser mengonfirmasi kondisi awal hanya karakter, klik memunculkan 3-icon dock, Chat popover terhubung ke bridge, Mic toggle mengubah state asli, dan Dashboard mengaktifkan main window.
- Packaged `dist/s1lf1/s1lf1.exe` lulus build & smoke test.

---

## 5. Catatan / Limitasi

- Membutuhkan WebView2 Runtime (bawaan Windows 11 / Edge) yang mendukung decoding VP9 dengan alpha channel.
- Efek transparansi native desktop tetap perlu diverifikasi langsung di desktop Windows karena headless test tidak membaca framebuffer desktop.



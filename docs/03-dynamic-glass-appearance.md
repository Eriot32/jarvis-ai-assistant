# 03 â€” Dynamic Glass Appearance System & Native Windows 11 DWM Acrylic

**Status:** Selesai di branch `feat/flip-transition-glass-appearance`

---

## 1. Ringkasan Fitur & Tujuan

Menambahkan sistem pengaturan tampilan background kaca dinamis terinspirasi macOS Sonoma/Sequoia langsung di dalam **Settings Drawer (`Appearance Â· Window Background`)** dengan live preview instan tanpa restart dan tanpa me-recreate window.

Fitur utama:
- **3 Preset Siap Pakai (bisa dikustomisasi lagi):**
  - **Obsidian:** Solid Â· Opacity `100%` Â· Blur `0 px`
  - **Frosted Aurora:** Frosted Glass Â· Opacity `82%` Â· Blur `18 px` Â· Purple glow
  - **Midnight Glass:** Transparent Â· Opacity `68%` Â· Blur `26 px` Â· Deep indigo ambient
- **Kontrol Lengkap:**
  - Mode background: `Solid` | `Frosted Glass` | `Transparent`
  - Slider **Background opacity** (`50%â€“100%`) dengan angka persentase live
  - Slider **Glass blur** (`0â€“30 px`) dengan angka `px` live
  - Slider **Ambient gradient intensity** (`0%â€“100%`)
  - Toggle **Purple ambient glow** (ON/OFF) dan **Subtle glass border** (ON/OFF)
  - Pilihan **Motion & transitions** (`Full` | `Reduced` | `Minimal`) yang sinkron dengan OS `prefers-reduced-motion`
  - Tombol **Restore default appearance**
- **Pemisahan Layer Background vs Foreground:** Tidak menggunakan CSS `opacity` pada root aplikasi. Seluruh transparansi diterapkan khusus pada layer background via CSS custom properties (`--bg-backdrop-alpha`, `--bg-shell-alpha`, `--bg-workspace-alpha`, `--bg-sidebar-alpha`, `--bg-card-alpha`, `--glass-blur`) sehingga teks, tombol, avatar, dan bubble chat tetap 100% tajam dan mudah dibaca.
- **Native Windows 11 Desktop Acrylic:** Mengintegrasikan DWM API (`DWMWA_SYSTEMBACKDROP_TYPE = DWMSBT_TRANSIENTWINDOW` / Acrylic & `DwmExtendFrameIntoClientArea`) secara live pada main window tanpa membuat ulang window.
- **Persistensi:** Otomatis tersimpan di `data/config.json` dan dipulihkan saat startup (termasuk DWM backdrop saat `win.events.loaded`).

---

## 2. File yang Dibuat / Diubah

- `s1lf1/config.py` â€” Menambahkan `DEFAULT_APPEARANCE`, fungsi sanitasi/clamping `normalize_appearance()`, dan deep-merge `appearance` pada `load_config()`.
- `s1lf1/ui/webview_app.py` â€” Menambahkan `_apply_main_window_appearance(win, appearance)`, helper konversi camelCase/snake_case, dan bridge methods (`get_appearance`, `preview_appearance`, `save_appearance`, `reset_appearance`) + pemulihan DWM saat `loaded`.
- `frontend/src/state/appearance.ts` *(baru)* â€” Definisi `DEFAULT_APPEARANCE`, `APPEARANCE_PRESETS`, `normalizeAppearance()`, `resolveEffectiveMotion()`, dan `applyAppearanceToDom()`.
- `frontend/src/components/settings-drawer.ts` â€” Menambahkan kartu `Appearance Â· Window Background` di atas kartu `AI provider` (tetap mempertahankan setting `Language` dan `Apps`).
- `frontend/src/styles.css` â€” Menghubungkan background shell, sidebar, workspace, chat panel, dan border ke CSS variables dinamis + styling preset cards, slider, toggle switch, dan mode motion.
- `frontend/src/types.ts`, `store.ts`, `pywebview-backend.ts`, `mock-backend.ts` â€” Kontrak tipe, state store, adapter PyWebView, dan persistensi `localStorage` untuk dev browser.
- `tests/test_webview_bridge.py` â€” Menambahkan `test_appearance_preview_save_clamp_and_reset`.

---

## 3. Arsitektur & Alur Kerja Singkat

1. Saat slider digeser (`input`), frontend langsung memanggil `applyAppearanceToDom()` + `backend.previewAppearance()` (update CSS + Windows DWM instan tanpa menulis disk).
2. Saat slider dilepas (`change`) atau preset/toggle diklik, `backend.saveAppearance()` memvalidasi nilai (`normalize_appearance`), menyimpan ke `data/config.json` secara atomic, dan menerapkan DWM backdrop native.
3. Pada Windows 11:
   - `solid` â†’ `DWMSBT_NONE (1)`, `MARGINS(0, 0, 0, 0)`, `BackColor = #0b0912`.
   - `frosted` (atau `blur > 0`) â†’ `DWMSBT_TRANSIENTWINDOW (3)` (Desktop Acrylic), `MARGINS(-1, -1, -1, -1)`, `BackColor = Color.Black`, `WebView2.DefaultBackgroundColor = Color.Transparent`.
   - `transparent` dengan `blur == 0` â†’ `DWMSBT_NONE (1)`, `MARGINS(-1, -1, -1, -1)` (clear glass sheet).

---

## 4. Hasil Tes & Verifikasi

- Unit test `test_appearance_preview_save_clamp_and_reset` di `tests/test_webview_bridge.py`: **PASS** (memverifikasi default, clamping range 50â€“100 / 0â€“30, preview tanpa tulis config, save ke config, dan reset).
- Probe native Windows 11 DWM (`test_main_dwm.py`): semua panggilan `DwmSetWindowAttribute` & `DwmExtendFrameIntoClientArea` mengembalikan `0x0` (`S_OK`) saat berpindah Acrylic â†” Solid tanpa recreate window.
- QA browser pada `1280Ã—800` & `800Ã—600`: semua 3 preset, live preview, persistensi setelah reload (`transparent` / `26px`), dan Reset to Default lulus dengan 0 console error.

---

## 5. Catatan / Limitasi

- Efek blur desktop native **Acrylic (`DWMSBT_TRANSIENTWINDOW`)** membutuhkan **Windows 11 22H2+**. Pada Windows versi lebih lama atau lingkungan tanpa DWM backdrop, aplikasi tetap aman dan otomatis jatuh ke CSS glassmorphism (`backdrop-filter`) tanpa error.
- Floating desktop companion mempertahankan transparansi independennya sendiri dan tidak terpengaruh oleh preset main window.


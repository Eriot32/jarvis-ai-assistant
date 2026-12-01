# 04 â€” Composite Home â†” Conversation Transition & UX Polish

**Status:** Selesai di branch `feat/flip-transition-glass-appearance`

---

## 1. Ringkasan Fitur & Tujuan

Mengganti perpindahan Home â†” Conversation yang sebelumnya patah (`display: none`) menjadi **Composite Transition** dua arah yang halus, kontinyu, dan bebas distorsi, sekaligus meningkatkan pengalaman chat dan kontrol keyboard.

Masalah pada percobaan FLIP awal yang diperbaiki:
1. **Distorsi `.status-pill` & rasio aspek avatar:** Sebelumnya animasi menskalakan seluruh `.avatar-stage` (termasuk teks status pill), membuat font pill membesar buram lalu menyusut patah. Kini `.stage` (kotak 1:1 tepat untuk portrait + canvas FFT) dianimasikan dengan uniform `scale` + `translate3d`, sedangkan `.status-pill` hanya ditranslasi tanpa distorsi skala.
2. **Distorsi tombol composer (`scaleX`):** Sebelumnya `scaleX` melebarkan/menyempitkan teks dan sudut membulat composer. Kini composer memakai **Container Transform** (`translate3d` + interpolasi radius/scale halus `0.992 â†’ 1` pada `.composer-card`).
3. **Hilang mendadak saat kembali ke Home:** Kini arah balik (`chat â†’ home`) juga memakai exit ghost **Fade Through** untuk `chat-col` sebelum avatar & composer meluncur balik ke Home dan greeting + quick cards masuk bertahap.

Peningkatan UX & Keyboard tambahan:
- **Preserve teks composer:** Teks tidak dihapus sebelum `backend.sendMessage()` mengembalikan `ok: true`, plus guard anti double-submit.
- **In-place streaming & safe code blocks:** Update token streaming memodifikasi node `<article>` secara in-place (tidak me-replace elemen sehingga animasi masuk tidak berulang tiap token) dan merender fenced code block (```` ``` ````) serta inline code (`` ` ``) lewat DOM nodes aman tanpa `innerHTML`.
- **Keyboard shortcuts:** `Ctrl + K` (New Chat + fokus composer), `Ctrl + ,` (buka/tutup Settings), `Escape` (tutup drawer / stop generasi), `Enter` (kirim), `Shift + Enter` (baris baru).

---

## 2. File yang Dibuat / Diubah

- `frontend/src/state/view-transition.ts` *(baru)* â€” `createViewTransitionController()`: mengatur Shared Element (`.stage` + `.status-pill`), Container Transform (`.composer` + `.composer-card`), Fade-Through exit/enter ghosts (`heroGreeting`, staggered `.quick-card`, `chatCol`), interrupt-safety, dan dukungan `Full` / `Reduced` / `Minimal` + `prefers-reduced-motion`.
- `frontend/src/main.ts` â€” Wiring `viewTransition` pada perubahan `store.view`, shortcut `Ctrl+K` dan `Ctrl+,`, serta listener perubahan `prefers-reduced-motion`.
- `frontend/src/components/composer.ts` â€” Guard anti-duplikat `submitting` dan mempertahankan teks hingga backend menerima.
- `frontend/src/components/chat-view.ts` â€” `renderFormattedText()` aman (fenced & inline code), update DOM in-place selama streaming, dan smooth auto-scroll.
- `frontend/src/styles.css` â€” `.transition-exit-layer`, `will-change` saat `.workspace.is-transitioning`, styling `.msg-code` / `.msg-inline-code`, serta aturan CSS `:root[data-motion="reduced"|"minimal"]`.

---

## 3. Arsitektur & Urutan Transisi (`480ms`, `cubic-bezier(0.22, 1, 0.36, 1)`)

1. **FIRST:** Ukur `DOMRect` dari `.stage`, `.status-pill`, dan `.composer` sebelum layout berubah.
2. **Exit Ghosts (Fade Through):** Kloning non-interaktif (`pointer-events: none`, `aria-hidden="true"`) untuk greeting & 3 quick cards (stagger `42ms`, `160â€“200ms`) saat `home â†’ chat`, atau kloning `chatCol` (`200ms`) saat `chat â†’ home`.
3. **Commit Layout & LAST:** Ubah `workspace.dataset.view` â†’ ukur `DOMRect` akhir.
4. **PLAY (WAAPI):**
   - `.stage`: `translate3d(dx, dy, 0) scale(first.w / last.w)` â†’ `scale(1)` (`480ms`) â€” video elf & canvas FFT tetap hidup tanpa restart.
   - `.status-pill`: `translate3d(pdx, pdy, 0)` â†’ `0` (`480ms`).
   - `.composer`: `translate3d(cdx, cdy, 0)` â†’ `0` (`480ms`) + morph subtle `.composer-card`.
   - Panel tujuan (`chatCol` atau `heroGreeting` + staggered `.quick-card`): Fade Through masuk (`delay 95â€“120ms`).
5. **Cleanup:** Setelah `Promise.allSettled(finished)` atau jika diinterupsi transisi baru, exit layer dibersihkan dan class `is-transitioning` dilepas secara deterministik.

---

## 4. Hasil Tes & Verifikasi

- `npm run build` (`tsc --noEmit && vite build`) lulus bersih.
- QA browser pada `1280Ã—800` dan `800Ã—600`:
  - `.sidebar-rail` dan `.app-header` terbukti 100% diam (koordinat bounding rect identik sebelum & sesudah transisi).
  - Elemen video avatar tetap terpasang (`count = 1`, tidak di-mount ulang).
  - Transisi dua arah (Home â†’ Chat â†’ Home), render `<pre class="msg-code">`, dan ketiadaan pesan duplikat terverifikasi lulus dengan 0 console error.

---

## 5. Catatan / Limitasi

- Pilihan motion (`Full` / `Reduced` / `Minimal`) dan pengaturan OS `prefers-reduced-motion` otomatis menonaktifkan gerakan spasial untuk kenyamanan aksesibilitas.
- Kehalusan frame-rate animasi pada GPU lokal tetap disarankan dicek langsung saat menjalankan `dist/s1lf1/s1lf1.exe`.


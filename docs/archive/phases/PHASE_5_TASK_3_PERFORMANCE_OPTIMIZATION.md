# Phase 5 / Task 3 — Performance Optimization

**Date:** 2026-11-30  
**Branch:** `feat/ui-update`

---

## 1. Baseline & Working-Tree State
- **Git branch:** `feat/ui-update` (all existing uncommitted changes preserved).
- **Frontend baseline (`npm --prefix frontend run build`):**
  - `demo-panel-Y5A9VHHb.js`: **1,297.91 kB** (gzip: **423.85 kB**)
  - `demo-panel-Bbu9ApZA.css`: **92.70 kB** (gzip: **21.59 kB**)
  - `main-DDp3GwvV.js`: **49.76 kB** (gzip: **15.29 kB**)
  - `floating-CTRLeCm4.js`: **5.43 kB** (gzip: **2.20 kB**)
  - Build time: `505ms`

---

## 2. Bottlenecks Identified
1. **Eagerly Bundled Vendor Libraries in `demo-panel` (`frontend/src/markdown.ts`):**
   - **Evidence:** `markdown.ts` imports `highlight.js` (~920 kB, all languages), `katex` (~260 kB), `marked`, `marked-highlight`, `marked-katex-extension`, and `dompurify`. With no `manualChunks` in `frontend/vite.config.ts`, Vite bundled all of them into `demo-panel`.
   - **Fix:** Added `rollupOptions.output.manualChunks` in `frontend/vite.config.ts` to split `vendor-highlight`, `vendor-katex`, and `vendor-markdown` into independent cacheable chunks.
   - **Risk:** Low — no runtime behavior or feature changes; all markdown/math/code highlighting remains intact.

---

## 3. Files Changed
- `frontend/vite.config.ts` — Added `manualChunks` for `vendor-highlight`, `vendor-katex`, and `vendor-markdown`.
- `docs/PHASE_5_TASK_3_PERFORMANCE_OPTIMIZATION.md` — This report.

---

## 4. Before-and-After Measurements

| Asset | Before | After | Change |
|---|---|---|---|
| `demo-panel-*.js` | 1,297.91 kB (gzip 423.85 kB) | **35.44 kB** (gzip 11.78 kB) | **-97.3%** |
| `demo-panel-*.css` | 92.70 kB (gzip 21.59 kB) | **62.18 kB** (gzip 12.89 kB) | **-32.9%** |
| `vendor-markdown-*.js` | (in `demo-panel`) | **80.46 kB** (gzip 26.96 kB) | Split |
| `vendor-katex-*.js` | (in `demo-panel`) | **259.72 kB** (gzip 78.07 kB) | Split |
| `vendor-highlight-*.js` | (in `demo-panel`) | **920.69 kB** (gzip 307.40 kB) | Split |
| Build time | 505 ms | **327 ms** | **-35.2%** |

---

## 5. Tests & Build Executed
- `npm --prefix frontend run build`: **Passed** (`tsc --noEmit && vite build`, 232 modules transformed in 327ms).
- `python3 -m unittest discover -s tests`: **615/615 OK**.

---

## 6. Findings Deliberately Left Unchanged
- `highlight.js` language set: Left full language support intact so no code block highlighting regresses.
- Python `ReminderScheduler` & `voice_daemon`: Already use `Condition.wait()` / `--no-voice` gating with clean shutdown in `webview_app.py`.

---

## 7. Limitations & Not Verified
- Real Windows WebView2 cold-start timing, idle RAM/CPU, and live markdown/KaTeX/code-block rendering were not measured in a live desktop session.

---

## 8. Manual Windows Verification Checklist
1. Launch `python3 main.py --no-voice`.
2. Send a message containing markdown, a code block, and a LaTeX formula (`$E = mc^2$`) and confirm all render cleanly.
3. Verify Chat/Agent mode selector, reminders, and browser tools work normally.

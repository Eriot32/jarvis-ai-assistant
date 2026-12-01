# Arsip Laporan QA

Folder ini menyimpan laporan QA dan diagnostik **historis** dari pengembangan S1LF1. Isinya sengaja dipertahankan apa adanya sebagai bukti apa yang diuji dan diperbaiki pada saat itu — bukan dokumentasi fitur yang sedang aktif.

> **Jangan jadikan file di sini sebagai sumber kebenaran.** Beberapa laporan menyebut fitur yang sudah dihapus atau diubah (misalnya selector Chat/Agent mode dan Windows application automation Task 4). Untuk kondisi kode saat ini, pakai [`../CONTEXT.md`](../CONTEXT.md) dan verifikasi langsung ke kode, test, serta `git log`.

## Struktur

| Folder | Isi | Rentang waktu |
|---|---|---|
| [`phases/`](./phases/) | Laporan audit dan implementasi per fase (Phase 0–5), termasuk regresi dan diagnostik | 25–30 November 2026 |
| [`reports/`](./reports/) | Laporan satu-off di luar penomoran fase | Tanpa tanggal di header |

## Phase 0 — verifikasi keamanan

- [`phases/PHASE_0_LIVE_SECURITY_VERIFICATION.md`](./phases/PHASE_0_LIVE_SECURITY_VERIFICATION.md) — verifikasi keamanan live di Windows (2026-11-25).

## Phase 1 — reliabilitas tool inti

- [`phases/PHASE_1_TASK_1_WINDOWS_VOLUME_CONTROL.md`](./phases/PHASE_1_TASK_1_WINDOWS_VOLUME_CONTROL.md) — kontrol volume master Windows.
- [`phases/PHASE_1_TASK_2_PROCESS_MANAGEMENT.md`](./phases/PHASE_1_TASK_2_PROCESS_MANAGEMENT.md) — manajemen proses.
- [`phases/PHASE_1_TASK_3_WINDOWS_POWER_MANAGEMENT.md`](./phases/PHASE_1_TASK_3_WINDOWS_POWER_MANAGEMENT.md) — shutdown, restart, sleep, lock.
- [`phases/PHASE_1_TASK_4_TRUTHFUL_TOOL_EXECUTION.md`](./phases/PHASE_1_TASK_4_TRUTHFUL_TOOL_EXECUTION.md) — audit 29 tool dan hasil eksekusi yang jujur.

## Phase 2 — filesystem dan memori

- [`phases/PHASE_2_TASK_1_FILESYSTEM_RELIABILITY.md`](./phases/PHASE_2_TASK_1_FILESYSTEM_RELIABILITY.md) — reliabilitas filesystem dan file manager.
- [`phases/PHASE_2_TASK_2_PERSISTENT_MEMORY_AND_CONVERSATION_ISOLATION.md`](./phases/PHASE_2_TASK_2_PERSISTENT_MEMORY_AND_CONVERSATION_ISOLATION.md) — memori persisten dan isolasi percakapan.

## Phase 3 — mode eksekusi

- [`phases/PHASE_3_TASK_1_CHAT_AGENT_MODE_ENFORCEMENT.md`](./phases/PHASE_3_TASK_1_CHAT_AGENT_MODE_ENFORCEMENT.md) — penegakan Chat/Agent mode end-to-end. Selector ini sudah tidak dipakai lagi.

## Phase 4 — otomasi

- [`phases/PHASE_4_TASK_1_WINDOWS_UI_AUTOMATION.md`](./phases/PHASE_4_TASK_1_WINDOWS_UI_AUTOMATION.md) — UI Automation untuk aplikasi desktop.
- [`phases/PHASE_4_TASK_2_BROWSER_AUTOMATION.md`](./phases/PHASE_4_TASK_2_BROWSER_AUTOMATION.md) — browser automation berbasis Playwright.
- [`phases/PHASE_4_TASK_3_ADVANCED_REMINDERS.md`](./phases/PHASE_4_TASK_3_ADVANCED_REMINDERS.md) — reminder, scheduling, dan notifikasi.
- [`phases/PHASE_4_TASK_5_CROSS_APPLICATION_AUTOMATION.md`](./phases/PHASE_4_TASK_5_CROSS_APPLICATION_AUTOMATION.md) — workflow lintas aplikasi.
- [`phases/PHASE_4_APPLICATION_AUTOMATION_REMOVAL.md`](./phases/PHASE_4_APPLICATION_AUTOMATION_REMOVAL.md) — alasan Task 4 (application automation) dihapus sebelum Phase 5.

## Phase 5 — audit dan regresi

- [`phases/PHASE_5_TASK_1_RELIABILITY_AUDIT.md`](./phases/PHASE_5_TASK_1_RELIABILITY_AUDIT.md) — audit reliabilitas menyeluruh (2026-11-29).
- [`phases/PHASE_5_TASK_2_REMINDER_UNIFICATION_AND_WORKFLOW_CLEANUP.md`](./phases/PHASE_5_TASK_2_REMINDER_UNIFICATION_AND_WORKFLOW_CLEANUP.md) — unifikasi reminder dan pembersihan workflow (2026-11-30).
- [`phases/PHASE_5_TASK_3_PERFORMANCE_OPTIMIZATION.md`](./phases/PHASE_5_TASK_3_PERFORMANCE_OPTIMIZATION.md) — optimasi performa (2026-11-30).
- [`phases/PHASE_5_TASK_4_FALSE_SUCCESS_DIAGNOSTIC.md`](./phases/PHASE_5_TASK_4_FALSE_SUCCESS_DIAGNOSTIC.md) — diagnostik false-success (2026-11-30).
- [`phases/PHASE_5_TASK_4_FULL_REGRESSION_AND_MANUAL_QA.md`](./phases/PHASE_5_TASK_4_FULL_REGRESSION_AND_MANUAL_QA.md) — regresi penuh dan manual QA (2026-11-30).
- [`phases/PHASE_5_TASK_4_SEARCH_TLS_DIAGNOSTIC.md`](./phases/PHASE_5_TASK_4_SEARCH_TLS_DIAGNOSTIC.md) — diagnostik TLS pada web search (2026-11-30).

## Laporan satu-off

- [`reports/CHAT_AGENT_MODE_SELECTOR_UX_FIX.md`](./reports/CHAT_AGENT_MODE_SELECTOR_UX_FIX.md) — perbaikan UX selector Chat/Agent mode (fitur ini sudah dihapus).
- [`reports/REMINDER_SYSTEM_DIAGNOSTIC_REPORT.md`](./reports/REMINDER_SYSTEM_DIAGNOSTIC_REPORT.md) — diagnostik sistem reminder.
- [`reports/RESPONSIVE_CHAT_AND_WINDOW_CONTROLS_FIX.md`](./reports/RESPONSIVE_CHAT_AND_WINDOW_CONTROLS_FIX.md) — layout chat responsif dan window controls native.

## Aturan arsip

1. Jangan mengedit isi laporan arsip. Kalau ada koreksi, tambahkan catatan bertanggal di laporan baru.
2. Jangan menghapus laporan arsip hanya karena fiturnya sudah berubah; justru itu alasan keberadaannya.
3. Laporan fitur **baru** tidak masuk ke sini — ikuti konvensi di [`../README.md`](../README.md).

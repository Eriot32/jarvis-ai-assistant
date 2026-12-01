# Phase 2 / Task 1 â€” Filesystem Reliability & Intelligent File Management

## 1. Original Confirmed Defects
- `read_file` and `edit_file` hardcoded `encoding='utf-8', errors='replace'`, silently corrupting UTF-16 / Windows-1252 files and treating binary files as text.
- `edit_file` used unrestricted `content.replace()`, replacing every occurrence unexpectedly without `expected_original` conflict protection or atomic writes.
- `scan_files` did not exclude `.pytest_cache`, `.mypy_cache`, `.ruff_cache`, `.vite`, `dist`, or `build`.

## 2. New Implementation (`s1lf1/tools/files.py`)
- **`_read_text_with_encoding`:** Detects UTF-16 BOM, UTF-8-SIG BOM, UTF-8, and Windows-1252 (`cp1252`), and rejects binary files containing null bytes.
- **`_atomic_write_text`:** Writes to a temporary file in the target directory, flushes + `os.fsync()`, and atomically swaps via `os.replace()`.
- **`edit_file`:** Defaults to replacing only the first occurrence (`replace_all=False`), supports `expected_original` conflict detection, preserves detected encoding, and reports exact replacement count.
- **`scan_files`:** Excludes `.git`, `.venv`, `venv`, `node_modules`, `__pycache__`, `.pytest_cache`, `.mypy_cache`, `.ruff_cache`, `.vite`, `dist`, `build`, and sensitive directories.

## 3. Modified Files
- `s1lf1/tools/files.py`
- `tests/test_files.py`
- `docs/PHASE_2_TASK_1_FILESYSTEM_RELIABILITY.md` (new)


# Phase 5 / Task 4 — Search Web TLS Diagnostic

**Date:** 2026-11-30  
**Branch:** `feat/ui-update`

---

## 1. Confirmed Root Cause
- **HTTP Client:** `jarvis/tools/web.py` uses `http.client.HTTPSConnection` (via `_PinnedHTTPSConnection`) and `urllib.request.urlopen` (for Tavily), both with Python's `ssl.create_default_context()` (Windows Certificate Store; `certifi` is not used, `SSL_CERT_FILE`/`HTTP_PROXY`/`HTTPS_PROXY` are unset).
- **Evidence (`data/logs/jarvis.log` + live TLS check):**
  - `html.duckduckgo.com` failed with `ssl.SSLCertVerificationError: certificate verify failed: self-signed certificate` (and subsequently `TimeoutError`).
  - `lite.duckduckgo.com` failed with `could not connect: timed out` (and `SSLEOFError: UNEXPECTED_EOF_WHILE_READING`).
  - `docs.python.org` succeeded cleanly (`TLSv1.3`, `151.101.0.223`).
- **Conclusion:** Both DuckDuckGo endpoints are intercepted/blocked by the local ISP/network filter, which presents an untrusted self-signed certificate or drops the TLS handshake. Python's strict TLS verification rightly rejected it.

---

## 2. Changes Made (Zero TLS Weakening)
- **`jarvis/tools/web.py`:**
  - Added `_build_ssl_context()` which always enforces `ssl.CERT_REQUIRED` and `check_hostname = True`, while optionally honoring an explicit `ca_bundle` file path in `data/config.json` (for authorized corporate/inspection root CAs) in addition to `SSL_CERT_FILE`/`SSL_CERT_DIR` and the Windows Certificate Store.
  - Wired `_build_ssl_context()` into both `_PinnedHTTPSConnection` and `_tavily_search`.
- **`tests/test_web.py`:**
  - Added `TLSSecurityAndNetworkTests` covering strict TLS enforcement (`CERT_REQUIRED` + `check_hostname`), `SSLCertVerificationError`, proxy/connection `OSError`, DNS `gaierror`, and `CrossAppWorkflow` stopping dependent steps after `search_web` failure.

---

## 3. Authorized CA / Alternative Provider Configuration
- **Option A (Explicit Search API):** Configure a Tavily API key in Settings -> Web Search (stored in Windows Credential Manager). `search_web` will use `api.tavily.com` with strict TLS.
- **Option B (Authorized Inspection CA):** Export the authorized root CA PEM and set `SSL_CERT_FILE` or `"ca_bundle": "C:\\path\\to\\ca.pem"` in `data/config.json`. Never disable TLS verification.

---

## 4. Verification
- `python3 -m compileall -q jarvis tests`: clean (`0` errors).
- `python3 -m unittest tests.test_tool_routing tests.test_web tests.test_cross_app_workflow -v`: **Passed**.
- `python3 -m unittest discover -s tests`: **622/622 OK** (run after final edit).

---

## 5. Manual Verification Checklist (For User)
Launch `python3 main.py --no-voice`:
- **TEST A — Search:** Ask J.A.R.V.I.S. to search for official Python asyncio documentation. Confirm whether `search_web` succeeds (if DuckDuckGo remains ISP-blocked without Tavily, it must fail truthfully without claiming task completion).
- **TEST B — Direct Official Documentation:** Ask J.A.R.V.I.S. to navigate directly to `https://docs.python.org/3/library/asyncio.html`, inspect the page, summarize it, save to `C:\Users\surya\OneDrive\Documents\JarvisWorkspace\Phase5_Regression_Report.txt`, verify it exists, and read it back.

# Project Log (`LOG.md`)

> Chronological log of analysis, architectural decisions, discoveries, and implementation progress. All entries in English per `RULES.md`.

---

## 2026-12-31 — Session 1: Initial Analysis & Architecture Setup

- **Active Model:** Gemini Neon (Medium) *(Planner / Architect / Reviewer)*
- **Workspace Initialized:** `/home/hazi/.gemini/antigravity/scratch/lotto-sheet-ocr`
- **Governance Files Created:**
  - `MAIN.md` — Project architecture, hardware allocation, OCR strategy, and roadmap.
  - `RULES.md` — Mandatory model delegation rules (`Neon Medium` for planning/review, `Helium High` for execution), documentation language rules, accuracy/checksum invariants, and hardware constraints.
  - `LOG.md` — This chronological engineering log.

### Key Findings from Sample Sheet Inspection
- Inspected user-uploaded handwritten lottery sheet (`แอน`, draw date `1/4`, grand total `14,560`).
- Confirmed 9 printed column pairs (`[Number | Price]`), each with a bottom subtotal (`รวม`):
  - Col 1 (`ท้ายที่ 1`): `1,700`
  - Col 2 (`ท้าย+โต๊ดท้าย`): `2,800`
  - Col 3 (`โต๊ดท้าย` → **mid-column switch** → `ท้าย+โต๊ดท้าย`): `1,550`
  - Col 4 (`ท้าย+โต๊ดท้าย`): `2,100`
  - Col 5 (`ท้ายที่ 1`): `1,440`
  - Col 6 (`ท้าย+โต๊ดท้าย`): `1,620`
  - Col 7 (`บน` → **mid-column switch** → `ล่าง`): `1,320`
  - Col 8 (`ท้าย+โต๊ดท้าย`): `1,920`
  - Col 9 (`ท้ายที่ 1`): `110`
- Verified Grand Total checksum: `1700 + 2800 + 1550 + 2100 + 1440 + 1620 + 1320 + 1920 + 110 = 14,560` (100% match with top-right box).
- **Critical Edge Case Captured:** Mid-column category headers (underlined in red) appear in Col 3 and Col 7. Added as a mandatory invariant in `RULES.md`.

### Architectural Decisions
1. **Local LAN Client-Server Web App:** Run backend/OpenCV/DB/Hot-Folder on Desktop PC (i5-9th, GTX 1650 4 GB, 16 GB RAM); access via lightweight browser UI on Notebook (no GPU, 4 GB RAM).
2. **Column-Pair Slicing before OCR:** Use OpenCV to deskew and slice the scanned 300 DPI grid into 9 column-pair strips before OCR to maximize accuracy.
3. **Pluggable OCR Engine:** Support both Cloud Vision LLM (highest accuracy on Thai handwriting) and Local Offline OCR (GTX 1650 4 GB VRAM) behind a unified interface.
4. **Review-by-Exception UI:** Use automatic 2-level checksums + digit-length checks to flag only uncertain/mismatched columns for rapid keyboard verification.

### Next Steps
- Present detailed analysis and architecture to the user.
- Clarify exact lottery calculation rules (category definitions, `ท้าย+โต๊ดท้าย` split behavior, discount/commission %, payout multipliers, restricted numbers `เลขอั้น`) and OCR mode preference (Cloud API vs. 100% Local Offline).
- Upon confirmation, delegate Phase 2 implementation to `Gemini Helium (High)`.

---

## 2026-12-31 — Session 1 (Update): User Requirements Confirmed & Interactive Zone-Mapping Adopted

- **Active Model:** Gemini Neon (Medium) *(Planner / Architect / Reviewer)*
- **Confirmed Constraints:**
  1. **Calculation:** Standard Thai lottery rules (`ท้ายที่ 1`, `โต๊ดท้าย`, `ท้าย+โต๊ดท้าย` 50/50 split, `บน`, `ล่าง`, plus configurable rates, discounts, and `เลขอั้น` half-pay).
  2. **OCR Mode:** **Option B (100% Local Offline)** on Desktop PC (GTX 1650 4 GB VRAM). Selected two-tier local stack: `RapidOCR` (ONNX, instant setup) + optional `Ollama / qwen2.5vl:3b` (~2.4 GB VRAM) for messy handwriting.
  3. **OS & Network:** Both Desktop PC and Notebook run **Windows** on the same Wi-Fi/LAN.
  4. **Interactive Zone-Mapping (User Insight):** Adopted human-driven drag-to-assign zones on the scanned sheet canvas (both Grid-Snap and Freehand Box modes). This simultaneously solves split columns / non-standard layouts AND removes the need for local OCR to read cursive Thai headers, letting the local model focus 100% on digits (`0–9`).
- **Updated:** `MAIN.md` and `RULES.md`.
- **Next Step:** Present the Interactive Zone-Mapping workflow to the user and obtain go-ahead to delegate Phase 2 implementation to `Gemini Helium (High)`.

---

## 2026-12-31 — Session 1 (Phase 2 Kickoff): Wake-on-LAN Added & Delegated Backend to Gemini Helium (High)

- **Active Model:** Gemini Neon (Medium) *(Planner / Architect / Reviewer)*
- **Added Requirement:** Wake-on-LAN (`wake_desktop.bat` + PowerShell magic packet sender + Desktop `install_autostart.bat` + English `WAKE_ON_LAN.md` setup guide) so the user can power on the Desktop PC directly from the Windows Notebook over LAN and auto-launch the server.
- **Delegation:** Invoked `Gemini Helium (High)` subagent to implement Phase 2 (Backend FastAPI server, SQLite database & immutable audit schema, OpenCV deskew/grid/zone slicer, pluggable local OCR engines `RapidOCR` + `Ollama qwen2.5vl:3b`, Standard Thai Lottery Calculation Engine, Windows `.bat` / WoL scripts, and `pytest` unit test suite).

---

## 2026-12-31 — Session 1 (Phase 2 Complete): Backend, OCR, Calculator, WoL Scripts & Tests

- **Active Model:** Gemini Helium (High) *(Implementer / Executor)*
- **Implemented Modules:**
  - `requirements.txt`, `pyproject.toml`, `frontend/index.html` (minimal Phase 2 placeholder)
  - `backend/config.py` — runtime paths (env-overridable), LAN IP detection, preview/OCR/watcher config
  - `backend/database.py` — SQLite WAL schema with 7 tables (`draw_periods`, `rule_sets`, `restricted_numbers`, `sheets`, `sheet_zones`, `sheet_entries`, `calculation_records`), seeded Standard Thai Lottery default rule set, and `BEFORE UPDATE`/`BEFORE DELETE` immutability triggers on `calculation_records`
  - `backend/image_ops.py` — Unicode-safe OpenCV image loader/writer, auto-deskew & lightweight JPEG preview generator, grid/column-pair detector (normalized `0.0..1.0`), and zone row slicer with ink-density blank-row skipping
  - `backend/ocr_engine.py` — abstract `OCREngine` base class + `RapidOCREngine` (graceful unavailable fallback), `OllamaVLMEngine` (`qwen2.5vl:3b`), `MockOCREngine`, and digit cleaner preserving Thai-to-Arabic mapping
  - `backend/calculator.py` — exact `int`/`Decimal` Thai lottery engine (rejects raw floats), supporting `ท้ายที่ 1`, `โต๊ดท้าย`, `ท้าย+โต๊ดท้าย` (configurable `DECIMAL`/`FLOOR`/`CEIL` odd-split modes), `บน`, `ล่าง`, discounts, `เลขอั้น`, extensible match modes, immutable `CalculationRecord`, and 3-level checksum validator
  - `backend/inbox_watcher.py` — polling background thread importing stable scans from `data/inbox/` into `data/sheets/`
  - `backend/app.py` — complete FastAPI REST API + static mounts (`/previews`, `/crops`, `/static`) + UTF-8 BOM CSV and XLSX export
  - `scripts/`: `start_server.bat`, `setup_firewall.bat`, `install_autostart.bat`, `wake_desktop.ps1`, `wake_desktop.bat`
  - `WAKE_ON_LAN.md` — concise English one-time BIOS/Device Manager WoL setup guide
  - `tests/test_calculator.py` & `tests/test_api_and_image.py`
- **Bug Fixed During Verification:** `cv2.HoughLinesP` returned shape `(N, 4)` in OpenCV 5.1 instead of `(N, 1, 4)`; changed unpacking to `np.asarray(lines).reshape(-1, 4)` for OpenCV 4.x/5.x compatibility.
- **Test Result:** `.venv/bin/pytest -v` — **12 passed, 0 failed** (1 deprecation warning from Starlette/FastAPI `TestClient` regarding `httpx` vs `httpx2`).
- **Next Step:** Ready for `Gemini Neon (Medium)` Phase 2 review before starting Phase 3 (lightweight Notebook UI).

---

## 2026-12-31 — Session 1 (Phase 2 Review & Phase 3 Kickoff)

- **Active Model:** Gemini Neon (Medium) *(Reviewer / Architect)*
- **Phase 2 Review Findings:**
  - Audited `backend/calculator.py`, `backend/app.py`, `scripts/wake_desktop.ps1`, and `scripts/start_server.bat`.
  - Confirmed strict `Decimal`/`int` enforcement (raw `float` rejected), immutable SQLite triggers on `calculation_records`, UTF-8 BOM CSV export for Windows Excel, and clean WoL Magic Packet + health poller script.
  - Ran full `pytest` suite (`12 passed, 0 failed` in `0.94s`).
  - **Real-World Smoke Test:** Ran `backend.image_ops.detect_grid()` against the user's actual uploaded handwritten lottery sheet photo — detected **19 vertical lines, 23 horizontal lines, 9 column pairs, and 396 cells** accurately on the first run.
- **Decision:** Phase 2 **APPROVED**. Delegating Phase 3 (ultra-lightweight Vanilla HTML/CSS/JS Notebook Web UI with Interactive Canvas Zone-Mapper, Side-by-Side Verification, and Calculation/Audit/Export views) to `Gemini Helium (High)`.

---

## 2026-12-31 — Session 1 (Phase 3 Complete): Ultra-Lightweight Notebook Web UI

- **Active Model:** Gemini Helium (High) *(Implementer / Executor)*
- **Implemented Modules (`frontend/` — pure HTML5 + CSS3 + Vanilla JS, zero frameworks/bundlers/CDNs, ~148 KB total uncompressed):**
  - `frontend/index.html` — Thai-friendly 4-tab layout with top LAN URL & live OCR engine status bar, upload dropzone, Canvas Zone-Mapper workspace, side-by-side verification & calculation/audit views, draws/`เลขอั้น`/rules management, and force-verify override modal.
  - `frontend/styles.css` — Offline system Thai font stack, high-contrast semantic colors (Green = match/valid, Red = mismatch/error, Amber = warning/unset, Gold+Green = winning match), GPU-friendly flat styles suited for 4 GB RAM notebooks, sticky verify action bar, and responsive layout.
  - `frontend/canvas_zones.js` — `ZoneMapperCanvas` class with DPR-capped (max 2x) responsive scaling, zoom selector, normalized `(0.0..1.0)` coordinates, **Freehand Box** and **Grid-Snap** modes (cyan grid overlay + column-pair/row snapping for effortless mid-column splits), draggable vertical `[Number | Price]` divider handle (`split_ratio`), edge resize handles on selected zone, `requestAnimationFrame`-throttled rendering, and `Delete`/`Backspace` removal.
  - `frontend/app.js` — Stateful REST controller wired to all `backend/app.py` endpoints with HTML escaping (`esc()`), exact `BigInt` cent-scaled arithmetic (zero floating-point math in live sums & KPI reconstruction), keyboard shortcuts (`1–5` category brushes, `Enter` next input, `F8` jump to next error), auto-save before Verify/Calculate, layout copy-from-sheet, 409 override-note modal, winner-only audit filter, and UTF-8 BOM CSV / XLSX downloads.
- **Test Update:** Added `test_frontend_static_assets_served` in `tests/test_api_and_image.py` verifying `GET /`, `/static/styles.css`, `/static/canvas_zones.js`, and `/static/app.js`.
- **Verification:**
  - `node --check frontend/canvas_zones.js && node --check frontend/app.js` — **JS syntax OK**.
  - `.venv/bin/pytest -v` — **13 passed, 0 failed** (`0.96s`, 1 existing Starlette `httpx` deprecation warning).
- **Next Step:** Ready for `Gemini Neon (Medium)` Phase 3 review and Phase 4 end-to-end sample-sheet testing & memory profiling.

---

## 2026-12-31 — Session 1 (Final Review & v1.0 Sign-Off)

- **Active Model:** Gemini Neon (Medium) *(Reviewer / Architect)*
- **Phase 3 Review & End-to-End Verification:**
  - Verified pure Vanilla HTML/CSS/JS frontend (`~152 KB` uncompressed total, zero external CDNs, zero frameworks, `BigInt` exact cent-scaled live totals).
  - Ran `node --check` on `frontend/canvas_zones.js` and `frontend/app.js` — syntax clean.
  - Ran `.venv/bin/pytest -v` — **13 passed, 0 failed** (`0.98s`).
  - Executed full live end-to-end smoke test against the user's real uploaded handwritten sheet (`แอน`, `14,560`): upload -> 9-column-pair grid detection -> mid-column split zone saving -> OpenCV row/cell crop generation (`26` entries cropped) -> static crop serving (`200 OK`).
  - Added `README.md` (English Windows Quick Start guide) and cleaned temporary smoke-test files from `data/`.
- **Status:** **v1.0 Complete and Ready for Windows Deployment.**

---

## 2026-12-31 — Session 1 (GitHub Repository Published)

- Added `.gitignore` (excluding `.venv/`, `__pycache__/`, `.pytest_cache/`, and local `data/` scans/SQLite database).
- Initialized Git repository on branch `main`, committed v1.0 codebase, and pushed to private GitHub repository `Famgithub-server/lotto-sheet-ocr`.

---

## 2026-12-31 — Session 1 (UI Layout Polish from Live Browser Inspection)

- **Active Model:** Gemini Helium (High) *(Implementer / Executor)*
- **Fixed in `frontend/styles.css`:**
  1. **Top tab bar (`.tabbar` / `.tab-btn`):** Eliminated the unintended vertical scrollbar at `1280x800` by adding `overflow-y: hidden;` (preserving `overflow-x: auto;` for narrow screens), replacing `margin-bottom: -2px` with a flush `box-shadow: inset 0 -2px 0 var(--border)` baseline on `.tabbar` (and `.tab-btn:hover`), and aligning tab buttons cleanly (`display: inline-flex; align-items: center; gap: 5px; flex-shrink: 0; line-height: 1.4;`).
  2. **Tab 4 `เลขอั้น / จ่ายครึ่ง` card (`.restricted-form` / `.form-row-4`):** Changed `.form-row-4` to a clean 2-row responsive grid (`repeat(2, minmax(0, 1fr))`, collapsing to `1fr` at `<=640px`), added `min-width: 0` on `.field` and `.settings-col`, constrained `.field > input/select/textarea` to `width: 100%; min-width: 0; max-width: 100%;`, and added `margin-bottom: 12px` on `.restricted-form` so all inputs and the `ประเภท` select stay neatly inside the card boundary at both `1280x800` and `1024px`.
- **Verification:** `.venv/bin/pytest -v` — **13 passed, 0 failed** (`1.10s`, 1 existing Starlette `httpx` deprecation warning).

---

## 2026-12-31 — Session 1 (GRID_SNAP Multi-Row Drag Fix & Cache-Busting)

- **Active Model:** Gemini Helium (High) *(Implementer / Executor)*
- **Changes:**
  1. **`frontend/canvas_zones.js` (`_snapToGrid`, `_handlePointerMove`, `_handlePointerUp`, `_drawZone`):** Fixed multi-row `GRID_SNAP` dragging by snapping horizontally to the `column_pairs` entry containing `startX` (falling back to nearest center to `startX`), snapping vertically from the last `y_lines` entry `<= min(startY, curY)` to the first `y_lines` entry `>= max(startY, curY)`, preserving and auto-populating `row_count_hint = endRowIdx - startRowIdx` on the created zone (previously hardcoded to `null`), and displaying the spanned row count on the live drag badge.
  2. **`frontend/index.html`:** Added `?v=2` cache-busting query strings to `/static/styles.css?v=2`, `/static/canvas_zones.js?v=2`, and `/static/app.js?v=2`.
  3. **`frontend/styles.css`:** Added `scrollbar-width: none` and `::-webkit-scrollbar { display: none; }` on `.tabbar` (keeping `overflow-y: hidden`), explicit `box-sizing: border-box; min-width: 0; width: 100%; max-width: 100%;` on `.restricted-form input/select`, and `min-width: 0` on `.settings-col .card` to guarantee clean fit at `1280x800`.

---

## 2026-12-31 — Session 1 (Turnkey Windows Auto-Bootstrap & Offline-Safe Auto-Updater)

- **Active Model:** Gemini Helium (High) *(Implementer / Executor)*
- **Delivered:**
  1. **`scripts/update_and_start.ps1` (PowerShell 5.1+ compatible):** Added turnkey launcher supporting `-SkipUpdate`, `-CheckOnly`, and `-InstallOllama` switches:
     - **Phase A (Prerequisites):** Detects Git (`PATH` + standard install paths) and Python (`3.12`/`3.11` preferred via `py` / `PATH` / standard install paths, fallback `3.10+`); auto-installs missing `Git.Git` and `Python.Python.3.12` via `winget` and refreshes `$env:Path` from Registry (`Machine` + `User`).
     - **Phase B (Offline-Safe Auto-Update):** Tests TCP reachability to `github.com:443` with a 2-second timeout before running `git fetch origin main --quiet` (with `GIT_TERMINAL_PROMPT=0` and low-speed timeouts). Fast-forward pulls only when behind `origin/main` with a clean working tree; warns and skips if local uncommitted edits exist or GitHub is unreachable.
     - **Phase C (`.venv` & Dependency Sync):** Creates `.venv` if missing, checks SHA256 of `requirements.txt` against `.venv\.requirements.sha256`, and runs an import probe for `fastapi`, `uvicorn`, `cv2`, `openpyxl`, and `rapidocr_onnxruntime`. Upgrades `pip`, installs `-r requirements.txt`, and updates the hash file only when needed.
     - **Phase D (Optional Ollama GPU Setup):** With `-InstallOllama`, installs `Ollama.Ollama` via `winget` if missing, ensures the local Ollama service responds on port `11434`, and pulls `qwen2.5vl:3b` (for GTX 1650 4 GB VRAM).
     - **Phase E (Server Launch):** Prints Local URL, Notebook LAN URL (`get_local_lan_ip()`), API Docs URL, and Inbox path, then runs `.venv\Scripts\python.exe -m uvicorn backend.app:app --host 0.0.0.0 --port 8000` (unless `-CheckOnly`).
  2. **`scripts/start_server.bat`:** Simplified to a 1-click wrapper calling `update_and_start.ps1 %*` with error pause.
  3. **`scripts/install_ollama_gpu.bat`:** Added 1-click optional helper invoking `update_and_start.ps1 -InstallOllama -SkipUpdate -CheckOnly`.
  4. **`README.md`:** Updated Windows Desktop Quick Start to document the 1-click turnkey bootstrap/auto-update flow, offline-safe behavior, launcher switches, and optional Ollama helper.
- **Verification:** Checked PowerShell 5.1 syntax/compatibility rules (no PS 7+ operators, no `Join-Path` 3-arg calls, safe native stderr handling, ASCII-only output) and ran `.venv/bin/pytest -v`.

---

## 2026-12-31 — Session 1 (Bug Fixes: Post-Calculation FK Crash & `.venv` Lock Collision)

- **Active Model:** Gemini Helium (High) *(Implementer / Executor)*
- **Fixed Two Live Windows Testing Bugs:**
  1. **`backend/database.py` — Removed `FOREIGN KEY (entry_id) REFERENCES sheet_entries(id) ON DELETE RESTRICT`:**
     - Dropped the `entry_id` FK from `calculation_records` in `SCHEMA_SQL` while keeping `entry_id INTEGER` as an informational audit column, keeping the `sheet_id`/`draw_period_id`/`rule_set_id` FKs, and keeping both immutability triggers (`trg_calc_records_no_update`, `trg_calc_records_no_delete`). Re-saving zones or re-running OCR after calculation no longer fails with `sqlite3.IntegrityError: FOREIGN KEY constraint failed`.
     - Added idempotent `_migrate_calculation_records_fk()` invoked from `Database.init_db()`: inspects `PRAGMA foreign_key_list(calculation_records)` outside an active transaction (`isolation_level=None`), and if a legacy FK targets `sheet_entries`, rebuilds `calculation_records` with `PRAGMA foreign_keys = OFF`, copying all existing rows via explicit columns and recreating `idx_calc_sheet_batch`, `trg_calc_records_no_update`, and `trg_calc_records_no_delete` with zero data loss.
     - Extracted shared `CALCULATION_RECORDS_COLUMNS`, `CALCULATION_RECORDS_TABLE_BODY`, and `CALCULATION_RECORDS_INDEX_AND_TRIGGERS_SQL` constants to keep schema and migration in sync.
  2. **`scripts/update_and_start.ps1` & `scripts/install_ollama_gpu.bat` — Prevented `.venv` Lock Collision:**
     - Added `[switch]$SkipPython` to `scripts/update_and_start.ps1`; automatically skips Python check and Phase C (`.venv` sync) when `-SkipPython` is passed, or when both `-InstallOllama` and `-CheckOnly` are passed (unless explicitly overridden with `-SkipPython:$false`). Added a guard in Phase E if started without `-CheckOnly` when `.venv\Scripts\python.exe` does not exist.
     - Updated `scripts/install_ollama_gpu.bat` to pass `-InstallOllama -SkipUpdate -SkipPython -CheckOnly` so it only installs Ollama and pulls `qwen2.5vl:3b` without touching `.venv`.
  3. **Tests (`tests/test_api_and_image.py`):**
     - Added `test_resave_zones_reocr_and_recalculate_preserves_audit_log` covering upload -> zones -> OCR -> calculate -> re-save zones -> re-run OCR -> re-calculate, verifying both audit batches persist and immutability triggers still block `UPDATE`/`DELETE`.
     - Added `test_init_db_migrates_legacy_calculation_records_fk` verifying a pre-fix SQLite DB fails `replace_zones()` before `init_db()`, migrates idempotently with zero data loss, allows `replace_zones()`, and preserves index + both immutability triggers.
- **Verification:** `.venv/bin/pytest -v` — **15 passed, 0 failed** (`1.27s`, 1 existing Starlette `httpx` deprecation warning). `pwsh` is not installed in this Linux container, so PowerShell parsing was verified manually for PS 5.1 compatibility.

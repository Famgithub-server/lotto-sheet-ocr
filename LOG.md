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

---

## 2026-12-31 — Session 1 (Edit/Delete + Immutable Audit Log Feature Kickoff)

- **Active Model:** Gemini Neon (Medium) *(Planner / Architect)*
- **User Request:** Allow editing and deleting sheets, entries, and draw periods freely while keeping a complete audit log.
- **Design:**
  - Add append-only immutable `audit_logs` table (protected by `BEFORE UPDATE`/`BEFORE DELETE` triggers) recording `CREATE`/`UPDATE`/`DELETE`/`RESTORE`/`VERIFY`/`CALCULATE` with `before_json` and `after_json`.
  - Add soft-delete (`deleted_at`) with automatic SQLite migration on `sheets` (plus restore endpoint) and clean delete endpoints for `sheet_entries` and `draw_periods`.
  - Add Delete/Restore buttons and an Audit Log viewer in the lightweight Notebook UI (`?v=3` cache-bust).
- **Delegated to:** `Gemini Helium (High)`.

---

## 2026-12-31 — Session 1 (Edit/Delete + Immutable Audit Log Implemented)

- **Active Model:** Gemini Helium (High) *(Implementer / Executor)*
- **Implemented Changes:**
  1. **`backend/database.py`:**
     - Added append-only `audit_logs` table, `idx_audit_logs_created` index, and immutability triggers (`trg_audit_logs_no_update`, `trg_audit_logs_no_delete`) to `SCHEMA_SQL`.
     - Added `deleted_at TEXT` column to `sheets` in `SCHEMA_SQL` plus idempotent `_migrate_sheets_deleted_at()` in `init_db()` so legacy Windows `db.sqlite` databases upgrade seamlessly with zero data loss.
     - Added `add_audit_log()`, `list_audit_logs(limit, entity_type)`, `soft_delete_sheet(sheet_id, reason)`, `restore_sheet(sheet_id)`, `delete_entry(sheet_id, entry_id)`, and `delete_draw(draw_id)` (all deletes/restores write their `audit_logs` snapshot atomically inside the same SQLite transaction).
     - Updated `list_sheets(status, include_deleted=False)` to exclude soft-deleted sheets by default unless `include_deleted=True`.
     - Compacted sheet snapshots in `audit_logs` by replacing raw OCR payload blobs with a boolean `has_raw_ocr` flag.
     - **Bug caught by test & fixed:** Removed `ON DELETE SET NULL` FKs on `calculation_records.draw_period_id` and `calculation_records.rule_set_id` (and expanded `_migrate_calculation_records_fk()` idempotently to drop `sheet_entries`, `draw_periods`, and `rule_sets` FKs while keeping `sheet_id -> sheets(id) ON DELETE RESTRICT`). Deleting a calculated draw period previously failed with `IntegrityError: calculation_records is immutable and cannot be updated` when SQLite fired `ON DELETE SET NULL` against `trg_calc_records_no_update`. Historical `draw_period_id`/`rule_set_id` values now remain untouched on immutable calculation rows while active `sheets.draw_period_id` cleanly unlinks to `NULL`.
  2. **`backend/app.py`:**
     - Updated `GET /api/sheets` with `include_deleted: bool = Query(default=False)`.
     - Added `DELETE /api/sheets/{sheet_id}`, `POST /api/sheets/{sheet_id}/restore`, `DELETE /api/sheets/{sheet_id}/entries/{entry_id}`, `DELETE /api/draws/{draw_id}`, and `GET /api/audit-logs` (`limit`, `entity_type`).
     - Added immutable audit logging on `PATCH /api/sheets/{id}`, `PUT /api/sheets/{id}/entries` (diffing updated/added entries), `POST /api/sheets/{id}/verify`, `POST /api/sheets/{id}/calculate`, `PUT /api/draws/{id}/winning`, and `PUT /api/rules/{id}`.
  3. **`frontend/` (Cache-Busted to `?v=3`):**
     - `frontend/index.html`: Bumped asset URLs to `?v=3`, added `ประวัติ Log` button in top bar, added `แสดงรายการที่ลบแล้ว` toggle in Tab 1, added `ลบงวดนี้` button in Tab 4, and added the Audit Log modal (`#audit-log-modal`).
     - `frontend/styles.css`: Added styles for top bar log button, deleted rows/`ถูกลบ` badge, colored action badges (`UPDATE`/`DELETE`/`RESTORE`/`VERIFY`/`CALCULATE`/`CREATE`), compact entry delete button, and wide scrollable audit-log modal with expandable JSON before/after diff panels.
     - `frontend/app.js`: Wired sheet soft-delete/restore (clearing active workspace if deleting currently opened sheet, filtering deleted sheets out of copy-zone dropdown), entry row deletion (calling API for saved rows and removing unsaved manual rows locally with instant checksum refresh), draw deletion, and the interactive audit log viewer modal with entity-type filter and expandable before/after JSON preview.
  4. **`tests/test_api_and_image.py`:**
     - Updated `test_frontend_static_assets_served` to assert `?v=3` cache-busting links.
     - Added `test_soft_delete_restore_entry_draw_delete_and_audit_logs` covering full soft-delete/restore, individual entry and draw deletion (keeping `calculation_records` intact and nulling `draw_period_id`), all mutation log records, entity filtering, and `audit_logs` immutability triggers.
     - Added `test_init_db_migrates_legacy_sheets_missing_deleted_at` verifying seamless idempotent upgrade on legacy SQLite DBs.
- **Verification:** `node --check frontend/app.js && node --check frontend/canvas_zones.js` passed and `.venv/bin/pytest -v` passed (all **17 tests**).
- **Next Step:** Ready for `Gemini Neon (Medium)` review and GitHub push.

---

## 2026-12-31 — Session 1 (Lightweight UI Animations & Smart 3-Case Wake-on-LAN)

- **Active Model:** Gemini Helium (High) *(Implementer / Executor)*
- **Implemented Changes:**
  1. **Lightweight Calculation & OCR Animations + Friendly Offline Notice (`frontend/` — Cache-Busted to `?v=4`):**
     - `frontend/index.html`: Bumped static asset URLs from `?v=3` to `?v=4` and added `#calc-loading-card` (spinner ring, Thai status copy, shimmer progress bar) right above `#calc-results-section`.
     - `frontend/styles.css`: Added pure CSS `transform`/`opacity` animations (`.btn-spinner`, `.calc-spinner-ring`, `.calc-progress-bar` shimmer, `@keyframes fadeSlideUp` on `.calc-results-section.calc-reveal`, `@keyframes winnerPulse` / `@keyframes winnerRowFlash` on winning KPI & winner rows) plus `prefers-reduced-motion` handling for 4 GB RAM notebook friendliness.
     - `frontend/app.js`: Added inline CSS spinners on `#btn-save-and-ocr` and `#btn-calculate-sheet`; guarded `#calc-results-section` during calculation with `state.isCalculating` and a ~360ms minimum transition so the loading card is smoothly visible even on fast local calculations; triggered one-shot `calc-reveal` and `winner-pulse` animations on completion; wrapped `fetch()` in `apiFetch()` with a throttled Thai offline toast when the Desktop server is unreachable.
     - `tests/test_api_and_image.py`: Updated `test_frontend_static_assets_served` to verify `?v=4` URLs and `#calc-loading-card`.
  2. **Smart 3-Case Wake-on-LAN & Remote Server Launcher (`scripts/`, `WAKE_ON_LAN.md`):**
     - `scripts/wake_desktop.ps1` (saved as **UTF-8 with BOM**, PowerShell 5.1+ compatible): Implemented 3-case state machine — (1) `/api/health` 200 OK -> open browser immediately (`exit 0`); (2) Desktop ping succeeds but server down -> remote `schtasks /run /S <DesktopIp> /TN "LottoOCRServer"`, poll 25s, else Thai `MessageBox` warning (`exit 3`); (3) Desktop offline -> send WoL Magic Packets (UDP 9 & 7), poll up to 90s tracking ping state (with one-time remote `schtasks /run` fallback 20s after ping appears), and show distinct Thai `MessageBox` alerts on timeout (`exit 2` never woke up vs. `exit 3` woke up but server unavailable).
     - `scripts/wake_desktop.bat`: Lowered default `TIMEOUT_SECONDS` to `90` and preserved exact error exit codes on pause.
     - `scripts/install_autostart.bat`: Keeps creating `LottoSheetOCR.lnk` Startup shortcut and also registers the `LottoOCRServer` Windows Scheduled Task (`/sc onlogon /f`) for remote `schtasks /run` startup.
     - `WAKE_ON_LAN.md`: Documented the 3-case state machine, exit codes, `LottoOCRServer` task registration, and remote start troubleshooting.
- **Verification:** `node --check frontend/app.js && node --check frontend/canvas_zones.js` passed; `scripts/wake_desktop.ps1` static check passed (UTF-8 BOM, CRLF, balanced delimiters, PS 5.1+ syntax, Thai alerts); `.venv/bin/pytest -v` passed (**17 passed, 0 failed**, `1.56s`, 1 existing Starlette `httpx` deprecation warning).
- **Next Step:** Ready for `Gemini Neon (Medium)` review and GitHub push.

---

## 2026-12-31 — Session 1 (Performance & Practical UX Upgrade Kickoff)

- **Active Model:** Gemini Neon (Medium) *(Architect / Performance Auditor)*
- **Root Cause of Slow Ollama OCR:** `backend/app.py` called `OllamaVLMEngine.recognize_zone_pair()` once per row (~130+ sequential VLM HTTP calls per sheet = ~4–5 minutes on GTX 1650), without using `recognize_zone_strip()`, `"keep_alive": "15m"`, or progress/ETA reporting.
- **Upgrade Plan (Delegated to `Gemini Helium (High)`):**
  1. **10x–15x Faster Ollama + Hybrid Engine:** Use single-strip `recognize_zone_strip()` per zone (9 calls instead of 130+ = ~15–25s/sheet), resize strips to max 480px width, add `"keep_alive": "15m"` & `num_predict: 512`, and add `hybrid` local engine (RapidOCR first in <2s, Ollama fallback only on empty/low-confidence/invalid-length rows).
  2. **Live OCR Progress & ETA:** Background OCR job endpoints (`POST /api/sheets/{id}/ocr/start`, `GET /api/sheets/{id}/ocr/status`) with real-time zone progress %, elapsed time, and ETA in the UI, plus single-zone Re-OCR (`POST /api/sheets/{id}/zones/{zone_id}/ocr`).
  3. **Practical Daily Data-Entry UX (`?v=5`):** Inline editable `รวมทั้งแผ่น` and per-zone `รวมท้ายคอลัมน์` directly on Tab 3, crop zoom preview, bulk comma/space `เลขอั้น` entry, auto-select latest draw period on Tab 1, and per-draw summary endpoint (`GET /api/draws/{id}/summary`) + summary card in UI.

---

## 2026-12-31 — Session 1 (Performance & Practical UX Upgrade Complete)

- **Active Model:** Gemini Helium (High) *(Implementer / Executor)*
- **Implemented Changes:**
  1. **10x–15x Faster Ollama & Hybrid Local Engine (`backend/image_ops.py`, `backend/ocr_engine.py`):**
     - Added `save_zone_strip(image_path, zone, output_path, max_width=480)` with LAB CLAHE mild contrast boost (preserving pen ink color), aspect-preserving resize to `max_width=480`, and a crisp thin vertical guide line at `split_ratio`.
     - Updated `OllamaVLMEngine._call_generate()` to send `"keep_alive": "15m"` and `"options": {"temperature": 0, "num_predict": 512}`.
     - Enhanced `OllamaVLMEngine.recognize_zone_strip(..., expected_rows=..., expected_digits=...)` to prompt for compact JSON `[{"r":0,"n":"318","p":"200"}]` while accepting both compact (`r`/`n`/`p`) and full (`row`/`number`/`price`) keys.
     - Added `HybridLocalOCREngine` (`name = "hybrid"`) running `RapidOCREngine` first and falling back to `OllamaVLMEngine.recognize_zone_pair()` only when text is empty, wrong digit length, invalid/non-positive price, or confidence `< 0.75`. Registered `"hybrid"` in `get_ocr_engine()` and `list_ocr_engines()`.
  2. **Background OCR Progress/ETA, Single-Zone Re-OCR, Zone Patch & Draw Summary (`backend/database.py`, `backend/app.py`):**
     - Added `get_zone()`, `update_zone()`, `replace_zone_entries()` (shared `_insert_entries_rows()`), and exact `Decimal` `get_draw_summary(draw_id)` (excluding soft-deleted sheets) in `backend/database.py`.
     - Extracted shared `_execute_sheet_ocr()` helper in `backend/app.py`: uses single-strip `recognize_zone_strip()` **once per zone** for `ollama` (while still slicing cell crop thumbnails for Tab 3), passes `expected_digits` for `hybrid`, and reports live zone/row progress via `progress_cb`.
     - Preserved synchronous `POST /api/sheets/{sheet_id}/ocr` and added:
       - `POST /api/sheets/{sheet_id}/ocr/start` + `GET /api/sheets/{sheet_id}/ocr/status` (background thread + live `percent`, `done_zones`, `total_zones`, `current_zone_label`, `elapsed_seconds`, `eta_seconds`).
       - `POST /api/sheets/{sheet_id}/zones/{zone_id}/ocr` (single-zone re-OCR preserving all other zones).
       - `PATCH /api/sheets/{sheet_id}/zones/{zone_id}` (inline update for `expected_subtotal`/`category`/`label` with audit logging and refreshed checksums).
       - `GET /api/draws/{draw_id}/summary` (exact `Decimal` per-draw aggregation and `by_sheet` breakdown).
  3. **Practical Daily Data-Entry UX (`frontend/` — Cache-Busted to `?v=5`):**
     - `frontend/index.html`, `frontend/styles.css`, `frontend/app.js`:
       - Bumped asset URLs to `?v=5`.
       - **Tab 1:** Auto-selects newest draw period in `#upload-draw-id` and retains selection across uploads.
       - **Tab 2:** Live OCR progress card (`#ocr-progress-card`) polling `/ocr/status` every 700ms (with an early 250ms initial tick) showing progress bar, `%`, zone counter, elapsed time, and ETA, auto-transitioning to Tab 3 on completion; Thai speed/accuracy hints in the OCR engine selector.
       - **Tab 3:** Inline editable `รวมทั้งแผ่น` (`#metric-grand-target-input`) in checksum banner, inline editable `รวมท้ายคอลัมน์` (`data-zsubtotal-input`) in each zone header, single-zone Re-OCR button (`อ่านโซนนี้ใหม่`), click-to-zoom crop preview modal (`#crop-zoom-modal`), and pressing `Enter` on the last row's Price input in a zone auto-appends a new row and focuses its Number input.
       - **Tab 4:** Bulk `เลขอั้น` entry (comma/space separated numbers) and full-width `สรุปยอดรวมทั้งงวด` summary card (`#draw-summary-card`) with KPI totals and per-customer breakdown table.
  4. **Tests (`tests/test_api_and_image.py`):**
     - Updated `test_frontend_static_assets_served` to assert `?v=5` and new UI elements.
     - Fixed misplaced tail assertions in `test_init_db_migrates_legacy_sheets_missing_deleted_at`.
     - Added `test_async_ocr_job_zone_patch_single_zone_reocr_and_draw_summary`, `test_ollama_zone_strip_compact_json_and_hybrid_fallback`, and `test_execute_sheet_ocr_uses_single_strip_for_ollama`.
- **Verification:** `node --check frontend/app.js && node --check frontend/canvas_zones.js` passed; `.venv/bin/pytest -v` passed (**20 passed, 0 failed**, `2.40s`, 1 existing Starlette `httpx` deprecation warning).
- **Next Step:** Ready for `Gemini Neon (Medium)` review and GitHub push.

---

## 2026-12-31 — Session 1 (Confusable-Digit & Permutation-Aware OCR Upgrade Kickoff)

- **Active Model:** Gemini Neon (Medium) *(Architect)*
- **User Insight:** Digits-only focus with explicit disambiguation for confusable handwritten digits (`1/7`, `6/8`, `4/9`, `3/8`, `5/6`, `0/6`) and awareness of adjacent Thai lottery number reversals/permutations (e.g., `65`↔`56`, `316`↔`361`).
- **Safe Design (Zero Silent Overwrites per `RULES.md` §3.3):**
  1. **Border-Trimmed Cell Preprocessing & Strict Digit Cleanup:** Remove printed grid lines from cell crops before `RapidOCR` so borders aren't misread as `1`, expand lookalike letter-to-digit mapping, and trigger `hybrid` Ollama fallback on suspicious non-multiple-of-5 prices or low confidence.
  2. **Confusable-Digit & Permutation-Context Ollama Prompts:** Explicitly guide `qwen2.5vl:3b` on `1/7`, `6/8`, `4/9`, `3/8`, `5/6`, `0/6` visual strokes, round price priors, and adjacent-row reversal/permutation context (strictly faithful to ink).
  3. **Non-Destructive Smart Suggestion Pills in Tab 3 (`?v=6`):** Compute 1-click amber suggestions when an unverified entry is 1 confusable-digit edit away from a permutation of an adjacent row (e.g. `💡 อาจเป็น 56? (กลับจาก 65)`) or duplicates an adjacent entry (`⚠️ เลขซ้ำในโซน`) — human confirms with 1 click, never silently overwritten.
- **Delegated to:** `Gemini Helium (High)`.

---

## 2026-12-31 — Session 1 (Confusable-Digit & Permutation-Aware OCR Upgrade Complete)

- **Active Model:** Gemini Helium (High) *(Implementer / Executor)*
- **Implemented Changes:**
  1. **Border-Trimmed Cell Preprocessing, Strict Digit Cleanup & Upgraded OCR Prompts (`backend/ocr_engine.py`):**
     - Expanded `_LOOKALIKE_DIGITS` in `clean_digits()` to map `I/l/|/! -> 1`, `O/o/D/Q -> 0`, `B -> 8`, `S/s -> 5`, `Z/z -> 2`, `G/b -> 6`, `g/q -> 9`, `T -> 7`, and `A -> 4` alongside Thai digits (`๐-๙ -> 0-9`), then strip non-digits while keeping `raw_text` intact.
     - Added `_suppress_edge_grid_lines()` and upgraded `_prepare_cell_for_rapidocr()` to trim the outer 6% edges, erase residual near-full-span vertical/horizontal printed grid borders in outer 6% edge bands (preventing border lines from being read as leading/trailing `1`s), apply gentle LAB CLAHE contrast boost (`clipLimit=1.8`), upscale small crops (`< 64px` height, `INTER_CUBIC`), and pad cleanly with a `14px` white border.
     - Upgraded `OllamaVLMEngine` prompts (`recognize_digits`, `recognize_zone_pair`, `recognize_zone_strip`) to mandate digits `0-9` only, disambiguate `1/7`, `6/8`, `4/9`, `3/8`, `5/6`, and `0/6`, state the round-price prior (multiples of 5 or 10), and provide adjacent-row reversal/permutation context in `recognize_zone_strip` without contradicting actual handwriting.
     - Updated `HybridLocalOCREngine.needs_vlm_fallback()` to also fall back to Ollama when a detected price is not a multiple of 5 (e.g., `106` from `0/6` confusion).
  2. **Non-Destructive Confusable-Digit & Permutation Hint Engine (`backend/calculator.py`, `backend/app.py`):**
     - Added symmetric `CONFUSABLE_DIGIT_PAIRS` (`1<->7`, `6<->8`, `4<->9`, `3<->8`, `5<->6`, `0<->6`, `0<->8`, `2<->7`, `1<->4`) and pure helper `analyze_zone_entry_hints(entries)` (never mutates inputs, per `RULES.md` §3.3).
     - Emits `DUPLICATE_IN_ZONE`, `PERMUTATION_SUGGESTION` (1 confusable-digit edit matching a permutation/reversal of a neighbor within `±2` rows of the same digit length, 2 or 3 digits), and `UNUSUAL_PRICE` (positive price not divisible by 5) for non-blank, unverified entries while using all non-blank zone entries as context.
     - Added `_decorate_entries_with_hints()` in `backend/app.py` and attached `entry["hints"]` across `GET /api/sheets/{id}`, `GET /api/sheets/{id}/entries`, `PUT /api/sheets/{id}/entries`, `DELETE /api/sheets/{id}/entries/{entry_id}`, and `_execute_sheet_ocr()` (both single-zone and full-sheet responses).
  3. **Tab 3 1-Click Suggestion Pills (`frontend/` — Cache-Busted to `?v=6`):**
     - Bumped asset URLs in `frontend/index.html` to `?v=6`.
     - Added sleek amber pill/badge styles (`.hint-list`, `.hint-pill-btn`, `.hint-warn-badge`) in `frontend/styles.css`.
     - Rendered `PERMUTATION_SUGGESTION` in Tab 3's `หมายเหตุ` column as clickable amber buttons (`💡 อาจเป็น 56? (กลับจาก 65)`) that fill `verified_number`, mark the row dirty, update live checksums, and clear the suggestion pill on click without auto-saving or silently overwriting. Rendered `DUPLICATE_IN_ZONE` and `UNUSUAL_PRICE` as subtle amber warning badges.
  4. **Tests (`tests/test_calculator.py`, `tests/test_api_and_image.py`):**
     - Added `test_clean_digits_thai_and_ocr_lookalikes`, `test_confusable_digit_pairs_are_symmetric`, and `test_analyze_zone_entry_hints_permutations_duplicates_and_prices` in `tests/test_calculator.py`.
     - Updated `test_frontend_static_assets_served` to `?v=6` (and verified `.hint-pill-btn` / `data-apply-hint-number`), expanded `test_ollama_zone_strip_compact_json_and_hybrid_fallback` for non-multiple-of-5 fallback and prompt checks, and added `test_prepare_cell_suppresses_border_lines_and_api_returns_hints`.
- **Verification:** `node --check frontend/app.js && node --check frontend/canvas_zones.js` passed; `.venv/bin/pytest -v` passed (**24 passed, 0 failed**, `2.34s`, 1 existing Starlette `httpx` deprecation warning).
- **Next Step:** Ready for `Gemini Neon (Medium)` review and GitHub push.

---

## 2026-12-31 — Session 1 (Empathetic 4-Step Calculation Animation & Verdict Banner)

- **Active Model:** Gemini Helium (High) *(Implementer / Executor)*
- **Implemented Changes (`frontend/` — Cache-Busted to `?v=7`, pure CSS + lightweight Vanilla JS):**
  1. **4-Step Live Calculation Progress Card (`frontend/index.html`, `frontend/styles.css`):**
     - Upgraded `#calc-loading-card` with `#calc-stage-icon` (spinner ring morphing into green `✓` on completion), `#calc-stage-title`, `#calc-stage-meta` (entry count & draw label), live `#calc-stage-timer` (`0.0 วิ`), determinate `#calc-progress-fill` / `#calc-progress-pct` (`0%` → `25%` → `55%` → `85%` → `100%`), and 4 checklist items (`#calc-step-1`..`#calc-step-4`) transitioning `pending` → `active` (pulsing blue dot) → `done` (green `✓`).
     - Added lightweight CSS `transform`/`opacity`/`width`/`background-color` transitions and full `@media (prefers-reduced-motion: reduce)` handling.
  2. **Parallel API Progression, Exact KPI Count-Up & Verdict Banner (`frontend/app.js`):**
     - Fires `POST /api/sheets/{id}/calculate` immediately in parallel with smooth ~220ms stage transitions (holding Stage 3 with live elapsed timer on slower requests, aborting immediately on error), ticking Stage 4 to `100%` + green `✓ เสร็จสมบูรณ์!` (~220ms pause) before revealing `#calc-results-section` (~0.9–1.1s total on fast local calls).
     - Added exact `BigInt` basis-point ease-out cubic `requestAnimationFrame` count-up (`~460ms`) on `total_gross`, `total_discount`, `total_net_cost`, `total_payout`, and `agent_net_result` when `state.justCalculated` is true, always writing the exact formatted final string on the final frame (zero float rounding).
     - Added `#calc-verdict-banner` at the top of `#calc-results-section` with celebratory gold/green winning summary + `"ดูเฉพาะรายการที่ถูก"` toggle-and-scroll button (`#btn-verdict-winners`), calm blue no-winner banner when draw results are set, and neutral pending-results banner with shortcut to Tab 4 when winning numbers are unset.
     - Updated `state.draws` inline after saving winning numbers in Tab 4 so Tab 3 verdict state stays immediately accurate, and skipped artificial delays/count-ups when `prefers-reduced-motion: reduce` is enabled.
  3. **Cache-Busting & Tests (`frontend/index.html`, `tests/test_api_and_image.py`):**
     - Bumped static asset URLs to `?v=7` and updated `test_frontend_static_assets_served` to assert `?v=7`, `calc-step-1`, `calc-step-4`, and `calc-verdict-banner`.
- **Verification:** `node --check frontend/app.js && node --check frontend/canvas_zones.js` passed; `.venv/bin/pytest -v` passed (**24 passed, 0 failed**, `2.53s`, 1 existing Starlette `httpx` deprecation warning).
- **Next Step:** Ready for `Gemini Neon (Medium)` review and GitHub push.

---

## 2026-12-31 — Session 1 (Critical GTX 1650 GPU Offload & Hybrid Row-Loop Fix)

- **Active Model:** Gemini Neon (Medium) *(Performance Diagnostics)*
- **Root Cause Observed on User's GTX 1650 4 GB Windows PC:**
  1. `qwen2.5vl:3b` with default Ollama `num_ctx` (32K) overflows 4 GB VRAM (especially with Windows desktop VRAM overhead), causing Ollama to fall back to CPU (~30s/call, 0% GPU utilization).
  2. `HybridLocalOCREngine` was calling `Ollama.recognize_zone_pair()` **row-by-row** (18+ sequential calls on Zone 1 = 140s+ elapsed, ~812s ETA!), and falling back to 2 extra calls on JSON error.
- **Fix Delegated to `Gemini Helium (High)`:**
  1. Force `num_ctx: 2048`, `num_gpu: 99`, `num_predict: 384`, `temperature: 0` in `OllamaVLMEngine._call_generate()` so `qwen2.5vl:3b` fits 100% inside GTX 1650 4 GB VRAM (~2.4 GB total).
  2. Refactor `hybrid` mode in `_execute_sheet_ocr()` to make **at most 1 `recognize_zone_strip()` call per zone** (never row-by-row!), filling only uncertain/low-confidence RapidOCR rows from that single strip response.
  3. Add Cancel OCR endpoint (`POST /api/sheets/{id}/ocr/cancel`) + UI Cancel button + live GPU/VRAM status check via Ollama `/api/ps`.

---

## 2026-12-31 — Session 1 (GTX 1650 GPU Offload, Single-Strip Hybrid & Cancel OCR Complete)

- **Active Model:** Gemini Helium (High) *(Implementer / Executor)*
- **Implemented Changes:**
  1. **Forced GTX 1650 4 GB VRAM Offload & Runtime Telemetry (`backend/ocr_engine.py`, `backend/app.py`):**
     - Updated `OllamaVLMEngine._call_generate()` `"options"` to `{"temperature": 0, "num_predict": 384, "num_ctx": 2048, "num_gpu": 99}` (keeping `"keep_alive": "15m"`) so `qwen2.5vl:3b` fits inside 4 GB VRAM instead of overflowing KV cache to CPU.
     - Removed the slow double-fallback (`recognize_digits(num)` + `recognize_digits(price)`) on JSON parse errors in `OllamaVLMEngine.recognize_zone_pair()`, replacing it with regex digit extraction / empty fallback so a single row never triggers 3 sequential VLM calls.
     - Added `get_ollama_runtime_status(base_url)` querying `GET {base_url}/api/ps` (1.5s timeout) returning `{"loaded", "model", "vram_mb", "ram_mb", "on_gpu"}` (gracefully defaulting to unloaded on errors/timeouts), exposed as `"ollama_runtime"` in `GET /api/system/info`.
  2. **Eliminated Row-by-Row Ollama Calls in `hybrid` Mode (`backend/app.py`):**
     - Refactored `hybrid` execution in `_execute_sheet_ocr()` to: (1) run `RapidOCREngine` across all `sliced_rows` in the zone first, (2) find uncertain row indices via `HybridLocalOCREngine.needs_vlm_fallback()`, and (3) if any rows fail, make **at most 1** `save_zone_strip()` + `engine.ollama.recognize_zone_strip(..., expected_rows=len(sliced_rows), expected_digits=expected_digits)` call for the entire zone, replacing only uncertain rows while keeping confident RapidOCR results. When all rows pass RapidOCR, 0 VLM calls are made. Never calls `engine.ollama.recognize_zone_pair()` in a loop.
  3. **Cancel OCR Support & Live GPU Badge (`backend/app.py`, `frontend/` — Cache-Busted to `?v=8`):**
     - Added `_OCRCancelledError`, `cancel_check` parameter in `_execute_sheet_ocr()` (checked between zones and right before `hybrid` VLM strip calls), `cancel_requested` tracking on `app.state.ocr_jobs[sheet_id]`, and `POST /api/sheets/{sheet_id}/ocr/cancel`. Background jobs exit cleanly with `status = "cancelled"` and `eta_seconds = None`.
     - `frontend/index.html`: Bumped static asset URLs to `?v=8`, added `#pill-ollama-gpu` badge in top status bar, and added compact red `#btn-cancel-ocr` button inside `#ocr-progress-card`.
     - `frontend/app.js` & `frontend/styles.css`: Wired `#btn-cancel-ocr` to `POST /api/sheets/{id}/ocr/cancel`, handled `cancel_requested` and `cancelled` states in progress UI/polling, styled `.ocr-progress-actions`, and added `updateOllamaGpuBadge()` / `refreshOllamaGpuBadge()` showing 100% GPU (green), partial GPU/RAM (amber), or CPU-only (red) states with lightweight checks when loading system info and during/after `ollama`/`hybrid` OCR jobs.
  4. **Tests (`tests/test_api_and_image.py`):**
     - Updated `test_frontend_static_assets_served` for `?v=8`, `btn-cancel-ocr`, and `pill-ollama-gpu`.
     - Updated `test_ollama_zone_strip_compact_json_and_hybrid_fallback` to verify `num_predict: 384`, `num_ctx: 2048`, and `num_gpu: 99`.
     - Added `test_ollama_pair_no_double_fallback_and_runtime_status` and `test_hybrid_mode_uses_at_most_one_strip_per_zone_and_cancel_ocr` (verifying 1 strip call when multiple rows fail, selective row replacement, 0 strip calls when all pass, 0 `ollama.recognize_zone_pair()` calls, `/api/system/info` `"ollama_runtime"`, and clean `POST /api/sheets/{id}/ocr/cancel`).
- **Verification:** `node --check frontend/app.js && node --check frontend/canvas_zones.js` passed; `.venv/bin/pytest -v` passed (**26 passed, 0 failed**, `2.65s`, 1 existing Starlette `httpx` deprecation warning).
- **Next Step:** Ready for `Gemini Neon (Medium)` review and GitHub push.

---

## 2026-12-31 — Session 1 (GTX 1650 VRAM Footprint Reduction & GPU Diagnostic Script)

- **Active Model:** Gemini Helium (High) *(Implementer / Executor)*
- **Root Cause:** On the user's GTX 1650 (4 GB VRAM) Windows Desktop PC, `#pill-ollama-gpu` still reported **CPU 100%** with `qwen2.5vl:3b`, likely due to tight free VRAM (~3.0 GB), forced `"num_gpu": 99`, oversized `num_ctx: 2048` / `480px` strip vision tokens, or missing low-VRAM Ollama env vars / outdated NVIDIA driver.
- **Implemented Changes:**
  1. **Lowered VRAM Footprint (`backend/ocr_engine.py`, `backend/image_ops.py`, `backend/app.py`):**
     - `OllamaVLMEngine._call_generate()`: reduced `"num_ctx"` from `2048` to `1024` (halving KV cache) and removed `"num_gpu": 99` so Ollama's automatic VRAM allocator offloads as many layers as fit in available VRAM instead of risking a full CPU fallback on 4 GB cards.
     - `save_zone_strip()`: lowered default `max_width` from `480` to `360` to shrink vision image patch/token count while preserving digit clarity.
     - `backend/app.py`: removed explicit `max_width=480` overrides at both `save_zone_strip()` call sites (Ollama and Hybrid strip paths) so they inherit the new `360` default.
  2. **1-Click Windows GPU Diagnostic & Optimizer (`scripts/fix_ollama_gpu.bat`):**
     - Queries `nvidia-smi` for GPU name, driver version, total VRAM, and free VRAM; warns clearly if `nvidia-smi` is missing or driver major version `< 531` (via dedicated `:check_driver` subroutine to avoid `cmd.exe` block-parsing issues).
     - Persists (`setx`) and exports low-VRAM Ollama env vars: `OLLAMA_FLASH_ATTENTION=1`, `OLLAMA_KV_CACHE_TYPE=q8_0`, `OLLAMA_MAX_LOADED_MODELS=1`, `OLLAMA_NUM_PARALLEL=1`.
     - Cleanly stops `ollama.exe` / `"ollama app.exe"`, restarts `ollama serve` minimized, waits 3s, runs a tiny `qwen2.5vl:3b` warm-up request (`num_ctx: 1024`, `num_predict: 1`), and prints `ollama ps`.
  3. **Tests (`tests/test_api_and_image.py`):**
     - Updated `test_ollama_zone_strip_compact_json_and_hybrid_fallback` to assert `save_zone_strip` default width `360`, `"num_ctx": 1024`, and absence of `"num_gpu"`.
- **Verification:** `.venv/bin/pytest -v` passed (**26 passed, 0 failed**, `2.63s`, 1 existing Starlette `httpx` deprecation warning).
- **Next Step:** Ready for `Gemini Neon (Medium)` review and GitHub push.

---

## 2026-12-31 — Session 1 (PowerShell `Invoke-NativePassthrough` Pipeline Pollution Fix)

- **Active Model:** Gemini Helium (High) *(Implementer / Executor)*
- **Bug Found & Fixed (`scripts/update_and_start.ps1`):**
  - Inside `Invoke-NativePassthrough`, `& $Exe @Arguments` emitted stdout lines into the function's output stream, causing callers (`$pullCode`, `$venvCode`, `$pipUpgradeCode`, `$pipInstallCode`, `$serverCode`) to receive an array `@("line1", ..., $LASTEXITCODE)` instead of `[int]$LASTEXITCODE`. That made `if ($pullCode -eq 0)` evaluate `FALSE` and `if ($pipInstallCode -ne 0)` evaluate `TRUE` even on successful `git pull` / `pip install` runs.
  - Piped stdout to `Out-Host` (`& $Exe @Arguments | Out-Host`) and returned `[int]$LASTEXITCODE`.
- **Audit of Other Helpers:** Reviewed all remaining functions in `scripts/update_and_start.ps1` (`Write-Status`, `Refresh-EnvironmentPath`, `Invoke-NativeQuiet`, `Test-WingetAvailable`, `Test-TcpConnectivity`, `Find-GitExe`, `Test-PythonCandidate`, `Find-PythonInvocation`, `Find-OllamaExe`) and `scripts/wake_desktop.ps1` (`Show-ThaiAlert`, `Test-ServerHealth`, `Test-DesktopPing`, `Start-RemoteServerTask`) — no other pipeline-pollution issues found.
- **Verification:** `.venv/bin/pytest -v` passed (**26 passed, 0 failed**, `2.53s`, 1 existing Starlette `httpx` deprecation warning).
- **Next Step:** Ready for `Gemini Neon (Medium)` to review and push to GitHub.

---

## 2026-12-31 — Session 1 (Real-Sheet RapidOCR Rescue, Resilient Hybrid & Clean Header Upgrade)

- **Active Model:** Gemini Neon (Medium) *(Real-World Error Analysis)*
- **Findings from User's Real RapidOCR Screenshot (`GPU 1525 / RAM 1499 MB`):**
  1. RapidOCR already gets ~85% of handwritten cells exact in ~2s; the remaining misses (`23`/`32` empty, `427->24`, `287->7`, `100->M00->0`) are classic DBNet (`use_det=True`) clipping on tiny single-word cells.
  2. Tab 3 hints were too noisy on valid repeating 2-digit entries (`24/42/23/32`) and high-confidence 3-digit entries (`610`, `530`, `853`).
  3. In `hybrid` mode, an Ollama timeout/error aborted the entire job instead of gracefully keeping RapidOCR results.
  4. User requested removing the 3 technical status pills (`LAN`, `GPU`, `OCR พร้อมใช้`) from the top header bar.
- **Delegated to `Gemini Helium (High)` (`?v=9`).**

---

## 2026-12-31 — Session 1 (Real-Sheet RapidOCR Rescue, Resilient Hybrid & Clean Header Complete)

- **Active Model:** Gemini Helium (High) *(Implementer / Executor)*
- **Implemented Changes:**
  1. **Clean Up Top Navigation Bar (`frontend/index.html`, `frontend/app.js`, `tests/test_api_and_image.py` — Cache-Busted to `?v=9`):**
     - Removed `#pill-lan-url`, `#pill-ollama-gpu`, and `#pill-ocr-status` from `.topbar-status`, keeping only `#btn-open-audit-logs` (`ประวัติ Log`).
     - Guarded all DOM references to the removed pills in `frontend/app.js` (`refreshOllamaGpuBadge()` early-returns if `#pill-ollama-gpu` is absent; `loadSystemInfo()` guards `lanPill` and `ocrPill` in both success and error paths).
     - Bumped static asset query strings (`styles.css`, `canvas_zones.js`, `app.js`) to `?v=9`.
  2. **Rescue Missed Handwritten Digits in `RapidOCR` (`backend/ocr_engine.py`):**
     - Updated `clean_digits(raw_text)` to normalize cursive-`1` before double-zero misreads matching `^[MNWHmnwh]0[oO0]$` (e.g., `M00`, `M0o`) to `"100"`.
     - Added `_prepare_tight_ink_for_rec(image_path, target_height=48)` (grid-border suppression via `_suppress_edge_grid_lines`, dark-ink bounding-box crop, small proportional white margin, resize to PP-OCRv4 `48px` height), `_parse_rapidocr_result()` (supports both det+rec `[box, text, score]` and rec-only `[text, score]` outputs), and `_pick_better_ocr_result()` (prefers non-empty, `expected_digits` match, non-zero price when `expected_digits is None`, digit-length closeness, and confidence).
     - Updated `RapidOCREngine.recognize_digits(image_path, expected_digits=None)` to run standard `engine(img)` first and fall back to `engine(tight_img, use_det=False, use_cls=False, use_rec=True)` (wrapped in `try/except`) whenever the primary read is empty, `"0"`/`"00"`, or does not match `expected_digits`.
     - Propagated `expected_digits` through `OCREngine.recognize_zone_pair`, `RapidOCREngine.recognize_zone_pair`, `OllamaVLMEngine.recognize_zone_pair`, `HybridLocalOCREngine.recognize_zone_pair`, and `_execute_sheet_ocr` in `backend/app.py`.
  3. **Resilient `Hybrid` Mode & Persistent Error Display (`backend/config.py`, `backend/app.py`, `frontend/app.js`, `frontend/styles.css`):**
     - Increased default `OLLAMA_TIMEOUT_SECONDS` from `60` to `120`.
     - Wrapped `engine.ollama.recognize_zone_strip(...)` in `_execute_sheet_ocr()` (`hybrid` branch) with `try/except Exception as exc`: on timeout/error, keeps `rapid_pairs` results instead of aborting the job and records `"ollama_fallback_error": str(exc)` on that zone's `zone_logs` entry.
     - Updated `updateOcrProgressUI()` and OCR error paths in `frontend/app.js` (plus `.ocr-progress-error` styling in `frontend/styles.css`) so `/ocr/status` errors remain visibly rendered inside `#ocr-progress-card` instead of disappearing behind a toast.
  4. **De-Noise Tab 3 Hints (`backend/calculator.py`):**
     - Restricted `DUPLICATE_IN_ZONE` to consecutive non-blank rows with the exact same `verified_number` (`row[i] == row[i-1]`).
     - Added `_is_low_confidence_or_flagged(entry)` so `PERMUTATION_SUGGESTION` is only emitted when `ocr_confidence` is missing/`None`, below `0.85`, or `flags` is non-empty.
  5. **Tests (`tests/test_calculator.py`, `tests/test_api_and_image.py`):**
     - Added assertions for `clean_digits("M00")`/`"M0o"`/`"m0O"`/`"N00"`/`"W0o"`/`"H00"` -> `"100"`.
     - Added `test_hints_consecutive_duplicates_and_confidence_gate`.
     - Updated `test_frontend_static_assets_served` for `?v=9` and removal of the 3 topbar status pills (keeping `#btn-open-audit-logs`).
     - Added `test_rapidocr_tight_ink_fallback_and_resilient_hybrid` verifying `OLLAMA_TIMEOUT_SECONDS >= 120`, `48px` tight-ink `use_det=False, use_cls=False, use_rec=True` fallback on clipped/empty/zero reads, and resilient `hybrid` fallback keeping RapidOCR values + recording `ollama_fallback_error`.
- **Verification:** `node --check frontend/app.js && node --check frontend/canvas_zones.js` passed; `.venv/bin/pytest -v` passed (**28 passed, 0 failed**, `2.97s`, 1 existing Starlette `httpx` deprecation warning).
- **Next Step:** Ready for `Gemini Neon (Medium)` to review and push to GitHub.

---

## 2026-12-31 — Session 1 (Rec-Only-First RapidOCR 10x–15x Speedup & Distinct 2D/3D Hint Windows)

- **Active Model:** Gemini Helium (High) *(Implementer / Executor)*
- **Implemented Changes:**
  1. **Rec-Only-First `RapidOCR` Fast Path (`backend/ocr_engine.py`):**
     - Updated `RapidOCREngine._ensure_loaded()` to instantiate `RapidOCR(use_cls=False)` (with safe `except (TypeError, ValueError)` fallback to `RapidOCR()`).
     - Inverted `RapidOCREngine.recognize_digits(image_path, expected_digits=None)` to run tight-ink `48px` **rec-only** FIRST (`engine(tight_img, use_det=False, use_cls=False, use_rec=True)`), skipping DBNet detection (`det`) and angle classification (`cls`) on clean reads (~8–12ms/cell vs ~180ms/cell).
     - Falls back to `det+rec` (`use_det=True, use_cls=False, use_rec=True`, with `TypeError` fallback to `engine(img)` for custom/mock callables without kwargs) ONLY if the fast `rec-only` path raises an exception, yields empty text, yields `"0"`/`"00"`, has confidence `< 0.70`, or fails `expected_digits` length check. Uses `_pick_better_ocr_result()` to select the stronger candidate.
  2. **Distinct Permutation Neighbor Windows (`backend/calculator.py`):**
     - Updated `analyze_zone_entry_hints()` to search **`(-1, 1)` (±1 row only)** for 2-digit numbers (`บน`/`ล่าง` reversals occur in adjacent pairs) and keep **`(-1, 1, -2, 2)` (±2 rows)** for 3-digit numbers (3–6 permutations in a block).
  3. **Tests (`tests/test_calculator.py`, `tests/test_api_and_image.py`):**
     - Added `test_hints_distinct_neighbor_windows_for_2_vs_3_digit` verifying distance-2 suppression for 2-digit numbers (`56`, `23`, `85`), distance-1 matching for 2-digit numbers (`56`, `85` -> `65`), and distance-2 matching for 3-digit numbers (`316`, `613`, `381` -> `361` and isolated `316`, `999`, `381` -> `361` from `316`). Note: used `85` instead of `68` because `CONFUSABLE_DIGIT_PAIRS` maps `8 <-> 6` (not `8 <-> 5`).
     - Updated `test_rapidocr_tight_ink_fallback_and_resilient_hybrid` to verify the rec-only-first single-call fast path (`48px`, `use_det=False, use_cls=False, use_rec=True`), plus `det+rec` (`use_cls=False`) fallback on wrong digit length, exception, low confidence (`< 0.70`), empty read, `"0"` price (`M0o -> 100`), and no-kwargs callable compatibility.
- **Verification:** `.venv/bin/pytest -v` passed (**29 passed, 0 failed**, 1 existing Starlette `httpx` deprecation warning).
- **Next Step:** Ready for `Gemini Neon (Medium)` to review and push to GitHub.

---

## 2026-12-31 — Session 1 (Multi-Core RapidOCR Speedup & Realistic 4GB VRAM Architecture)

- **Active Model:** Gemini Neon (Medium) *(Performance Audit)*
- **Root Cause from User's Task Manager (`CPU 28%`, `GPU 0%`, `299.7s` elapsed):**
  - On Windows with a 4 GB GTX 1650 (~3 GB free VRAM), `qwen2.5vl:3b` splits ~50/50 across GPU (`1525 MB`) and RAM (`1499 MB`), causing severe PCIe/CPU vision-encoding stalls (~120–150s per zone — slower than typing by hand).
- **Solution Delegated to `Gemini Helium (High)`:**
  1. Make `rapidocr` the default fast engine and run cell recognition across multiple CPU threads (`ThreadPoolExecutor`) so all 6 cores of the i5-9th Gen finish a full 9-column sheet in **~2–5 seconds** (10x–15x faster than manual entry).
  2. Cap `OLLAMA_TIMEOUT_SECONDS` at `45s` (never hang for 5–10 minutes!) and clearly label `ollama`/`hybrid` in the UI dropdown as slower on 4 GB VRAM GPUs (best used only via single-zone Re-OCR if needed).

---

## 2026-12-31 — Session 1 (Parallel RapidOCR, 45s Ollama Timeout & Honest UI Defaults Complete)

- **Active Model:** Gemini Helium (High) *(Implementer / Executor)*
- **Implemented Changes:**
  1. **Multi-Core Parallel `RapidOCR` & Zone Timing Logs (`backend/ocr_engine.py`, `backend/app.py`):**
     - Added `self._lock = threading.Lock()` with double-checked locking inside `RapidOCREngine._ensure_loaded()` so concurrent worker threads initialize `RapidOCR(use_cls=False)` safely and exactly once.
     - Added `_run_rapid_rows_parallel()` in `backend/app.py` using `concurrent.futures.ThreadPoolExecutor(max_workers=min(4, os.cpu_count() or 2))` with `executor.map()` (preserving exact row order and supporting `cancel_check` / `on_row_done`), wired into both the `rapidocr` branch and the RapidOCR stage of `hybrid` inside `_execute_sheet_ocr()`.
     - Added per-zone elapsed-time console logging in `_execute_sheet_ocr()`: `[OCR] Sheet #<id> Zone <n> (<rows> rows) via <engine>: <elapsed:.2f}s`.
  2. **45s Ollama Timeout Cap (`backend/config.py`):**
     - Reduced default `OLLAMA_TIMEOUT_SECONDS` from `120` to `45` so `hybrid` falls back cleanly to `RapidOCR` results within 45s instead of hanging on 4 GB VRAM CPU/RAM splits.
  3. **Default `rapidocr` & Honest 4GB GPU Labels (`frontend/index.html`, `frontend/app.js` — Cache-Busted to `?v=10`):**
     - Updated `OCR_ENGINE_LABELS` in `frontend/app.js` with honest GTX 1650 4 GB speed labels (`RapidOCR (แนะนำ — เร็วสุด ~2–5 วิ/แผ่น)`, `Hybrid: RapidOCR + Ollama (ช้าบนการ์ดจอ 4GB)`, `Ollama qwen2.5vl:3b (ช้าบนการ์ดจอ 4GB — แนะนำใช้เฉพาะอ่านซ้ำ 1 โซน)`, `mock (โหมดทดสอบ)`).
     - Defaulted `#mapper-ocr-engine` selection to `rapidocr` whenever `rapidocr` is available.
     - Bumped asset cache-busting query strings (`styles.css`, `canvas_zones.js`, `app.js`) in `frontend/index.html` to `?v=10`.
  4. **Tests (`tests/test_api_and_image.py`):**
     - Updated `test_frontend_static_assets_served` for `?v=10`, honest labels, and `rapidocr`-first default selection.
     - Updated `test_rapidocr_tight_ink_fallback_and_resilient_hybrid` for the `45s` timeout default and deterministic crop-path-keyed `fake_rapid_pair` mocking (eliminating thread-ordering flakiness).
     - Added `test_rapidocr_thread_safe_load_and_parallel_row_order` verifying single-init locking under 6-thread contention, exact row-order preservation when row 0 finishes slower than rows 1–3, and `[OCR] Sheet #... Zone 1 (4 rows) via rapidocr:` console output.
- **Verification:** `node --check frontend/app.js && node --check frontend/canvas_zones.js` passed; `.venv/bin/pytest -v` passed (**30 passed, 0 failed**, `3.09s`, 1 existing Starlette `httpx` deprecation warning).
- **Next Step:** Ready for `Gemini Neon (Medium)` to review and push to GitHub.

---

## 2026-12-31 — Session 1 (Yellow Low-Confidence / Double-Check Highlights in Tab 3)

- **Active Model:** Gemini Helium (High) *(Implementer / Executor)*
- **Implemented Changes (Cache-Busted to `?v=11`):**
  1. **3-Tier Row Visual Highlighting (`frontend/app.js`, `frontend/styles.css`):**
     - Preserved red hard-error highlighting (`row-error entry-row-error` + `3px` left `#ef4444` bar and `.input-error` / `data-has-error="1"`).
     - Added yellow uncertain/double-check highlighting (`row-warn entry-row-warn`) on non-blank, non-error, unverified rows (and sheets not yet `VERIFIED`/`CALCULATED`) when either `0 < ocr_confidence < 0.88` (`LOW_CONF_THRESHOLD = 0.88`, showing `.low-conf-badge` `🔍 ไม่ค่อยมั่นใจ (XX%) — ลองเช็กซ้ำ`) or `entry.hints` is non-empty.
     - Styled `.entry-row-warn` with a readable soft-amber row tint (`#fffbeb`, `#fef3c7` hover), a `3px solid #f59e0b` left bar (`border-left` + `td:first-child` inset `box-shadow` for reliable rendering under `border-collapse`), amber-tinted input borders (`.input-warn`), and amber focus ring (`.input-focus-warn`).
     - Editing a row's number/price or clicking a 1-click hint suggestion marks `entry.is_verified = true` and immediately clears the yellow tint, `.input-warn`, `data-has-warn`, and `.low-conf-badge` on that row (and verifying/calculating the sheet clears all yellow highlights on re-render). Toggling `is_blank` also toggles the row's warning state consistently.
  2. **Checksum Banner Pill & Upgraded `F8` Navigation (`frontend/index.html`, `frontend/app.js`):**
     - Added `#metric-review-count` (`ควรเช็กซ้ำ N`) amber pill alongside `#metric-error-count` (`ผิด M`) and `#metric-warn-count` (`เตือน K`); updates live as rows are edited and turns green (`pill-count ok`) at `0`.
     - Upgraded `jumpToNextError()` (`F8`) to cycle through all red error inputs (`data-has-error="1"`) first, followed by all yellow uncertain inputs (`data-has-warn="1"`), applying `.input-focus-err` or `.input-focus-warn` accordingly.
     - Updated `#btn-next-error` label/tooltip and action-bar shortcut text to `จุดผิด/เช็กซ้ำ`.
  3. **Cache-Busting & Tests (`frontend/index.html`, `tests/test_api_and_image.py`):**
     - Bumped asset URLs (`styles.css`, `canvas_zones.js`, `app.js`) to `?v=11`.
     - Updated `test_frontend_static_assets_served` to assert `?v=11`, `metric-review-count`, `ควรเช็กซ้ำ`, `entry-row-warn`, `data-has-warn`, `LOW_CONF_THRESHOLD = 0.88`, `ไม่ค่อยมั่นใจ`, `.input-warn`, and `.low-conf-badge`.
- **Verification:** `node --check frontend/app.js && node --check frontend/canvas_zones.js` passed; `.venv/bin/pytest -v` passed (**30 passed, 0 failed**, `2.62s`, 1 existing Starlette `httpx` deprecation warning).
- **Next Step:** Ready for `Gemini Neon (Medium)` to review and push to GitHub.

---

## 2026-12-31 — Session 1 (Mini-Strip Hybrid Ollama Speedup + Per-Customer/Per-Sheet Winners Settlement)

- **Active Model:** Gemini Neon (Medium) *(Architect)*
- **User Request:**
  1. Separate/report clearly **which sheet & which customer won how much** across a draw period.
  2. Keep **Ollama's high accuracy** without the 2–5 minute latency on a 4 GB GTX 1650 (`GPU 1525 / RAM 1499 MB`).
- **Architectural Breakthrough:**
  - Instead of sending an entire 18-row tall column strip (~1,200 vision tokens) to Ollama in `hybrid` mode, stitch **ONLY the 2–6 failed/uncertain rows** into a tiny compact mini-strip (`max_width=280`, max 6 rows/chunk, `num_predict=160`). That cuts vision tokens and output tokens by ~10x–15x, bringing Ollama hybrid fallback down to seconds even with 50/50 GPU/RAM split!
  - Upgrade `GET /api/draws/{draw_id}/summary` with `by_customer`, per-sheet `winners` detail, and `all_winners`, add `GET /api/draws/{draw_id}/export/xlsx` (3-sheet Excel settlement workbook), and add Per-Customer/Per-Sheet Winners UI + Copy-for-LINE summary in Tab 4 (`?v=12`).
- **Delegated to:** `Gemini Helium (High)`.

---

## 2026-12-31 — Session 1 (Mini-Strip Hybrid Ollama & Per-Customer/Per-Sheet Settlement Complete)

- **Active Model:** Gemini Helium (High) *(Implementer / Executor)*
- **Implemented Changes (Cache-Busted to `?v=12`):**
  1. **Ultra-Fast Mini-Strip `Hybrid` Ollama Fallback (`backend/image_ops.py`, `backend/ocr_engine.py`, `backend/app.py`, `frontend/app.js`):**
     - Added `save_uncertain_mini_strip(row_crop_pairs, output_path, max_width=280, row_height=44)` in `backend/image_ops.py` with CLAHE ink enhancement, 24px crisp index gutter (`0`, `1`, ...), 1px vertical number/price divider, 1px horizontal row separators, and exact `<= 280px` width.
     - Added optional `num_predict: int | None = None` to `OCREngine.recognize_zone_strip()`, `OllamaVLMEngine._call_generate()` (default `384`), and `OllamaVLMEngine.recognize_zone_strip()`.
     - Refactored `hybrid` execution in `_execute_sheet_ocr()` (`backend/app.py`) to run multi-core `RapidOCR` first, gather sorted `uncertain_indices`, chunk them into batches of at most `HYBRID_MINI_STRIP_MAX_ROWS = 6`, stitch only those chunk rows via `save_uncertain_mini_strip()`, invoke `recognize_zone_strip(..., expected_rows=len(chunk), expected_digits=expected_digits, num_predict=min(220, max(96, len(chunk) * 32)))` inside `try/except` (preserving RapidOCR fallback and recording per-chunk errors), and map chunk results back by valid `sr.row_index` (else positional) to the exact original row indices.
     - Updated `OCR_ENGINE_LABELS.hybrid` in `frontend/app.js` to `"Hybrid: RapidOCR + Ollama เฉพาะช่องไม่ชัวร์ (แนะนำ — แม่น+ไว)"`.
  2. **Per-Customer & Per-Sheet Winners Settlement Report + Excel Export + Copy-for-LINE (`backend/database.py`, `backend/app.py`, `frontend/`):**
     - Upgraded `Database.get_draw_summary(draw_id)` to keep all existing fields while enriching `by_sheet` with `winners` (`category`, `number`, `calculation_type`, `base_amount`, `formula_text`, `payout_amount`) and `winning_records`, adding `by_customer` (blank customer names normalized to `"ไม่ระบุชื่อ"`, sorted by `total_payout` desc then `total_gross` desc, exact `Decimal` strings), and adding flat `all_winners`.
     - Added `GET /api/draws/{draw_id}/export/xlsx` exporting a 3-sheet `openpyxl` workbook (`สรุปตามลูกค้า`, `สรุปแยกตามใบ`, `รายการถูกรางวัล`).
     - Upgraded Tab 4 `#draw-summary-card` (`frontend/index.html`, `frontend/styles.css`, `frontend/app.js` — `?v=12`): added **"ดาวน์โหลด Excel ทั้งงวด (.xlsx)"** and **"คัดลอกสรุปส่ง LINE"** buttons (Clipboard API + HTTP LAN `execCommand("copy")` fallback), plus 3 tables (per-customer rollup, per-sheet breakdown with winning-number chips and 1-click **"เปิดใบนี้"** jumping to Tab 3, and all-winners breakdown shown when `all_winners.length > 0`) with warm gold/green winner row highlighting (`.row-winner`, `.win-chip`).
  3. **Tests (`tests/test_api_and_image.py`):**
     - Updated `test_frontend_static_assets_served` for `?v=12`, new hybrid label, and settlement UI elements.
     - Updated `test_hybrid_mode_uses_at_most_one_strip_per_zone_and_cancel_ocr` Case B for mini-strip `expected_rows=1` and `num_predict=96`.
     - Added `test_mini_strip_dimensions_and_hybrid_chunking` (verifying `width <= 280`, chunking 8 uncertain rows into `6` + `2`, `num_predict=192` / `96`, out-of-order `row_index` mapping, and untouched confident RapidOCR rows).
     - Added `test_draw_summary_by_customer_winners_and_xlsx_export` (multi-sheet / multi-customer including blank-name normalization, `by_customer`, per-sheet `winners`, `all_winners`, and 3-sheet `.xlsx` export).
- **Verification:** `node --check frontend/app.js && node --check frontend/canvas_zones.js` passed; `.venv/bin/pytest -v` passed (**32 passed, 0 failed**, `3.55s`, 1 existing Starlette `httpx` deprecation warning).
- **Next Step:** Ready for `Gemini Neon (Medium)` to review and push to GitHub.

---

## 2026-12-31 — Session 1 (Ollama Model Selection: `granite3.2-vision:2b` vs `qwen2.5vl:3b`)

- **Active Model:** Gemini Helium (High) *(Implementer / Executor)*
- **Implemented Changes (Cache-Busted to `?v=13`):**
  1. **Backend (`backend/ocr_engine.py`, `backend/app.py`):**
     - Added `RECOMMENDED_OLLAMA_MODELS = ("granite3.2-vision:2b", "qwen2.5vl:3b")`, `list_installed_ollama_models(base_url=OLLAMA_BASE_URL)` (queries `GET /api/tags` with 2.0s timeout, returns `[]` on error), and `_ollama_model_installed()` helper for exact tag matching.
     - Updated `OllamaVLMEngine.__init__()` to track `_explicit_model` and accept `model: str | None = None`.
     - Updated `OllamaVLMEngine.is_available()`: when `model` is NOT explicitly overridden and the default model is missing, checks `RECOMMENDED_OLLAMA_MODELS` (e.g., `granite3.2-vision:2b` installed while `qwen2.5vl:3b` is not), updates `self.model`, and reports accurately; when `ollama_model` IS explicitly passed, checks that exact model strictly.
     - Updated `get_ocr_engine(name, ollama_model=None, **kwargs)` to construct `OllamaVLMEngine(model=...)` and `HybridLocalOCREngine(ollama=OllamaVLMEngine(model=...))` when `ollama_model` is provided.
     - Exposed `"ollama_models"` and `"recommended_ollama_models"` in `GET /api/system/info`.
     - Added `ollama_model: str | None = None` to `OCRRunRequest` and threaded it through `_execute_sheet_ocr(...)`, `POST /api/sheets/{id}/ocr`, `POST /api/sheets/{id}/ocr/start`, and `POST /api/sheets/{id}/zones/{zone_id}/ocr`.
  2. **Frontend (`frontend/index.html`, `frontend/app.js` — `?v=13`):**
     - Added `#mapper-ollama-model-wrap` + `<select id="mapper-ollama-model">` right below `#mapper-ocr-engine` in Tab 2, visible only when `#mapper-ocr-engine` is `hybrid` or `ollama`.
     - Populated `#mapper-ollama-model` from `/api/system/info` (`ollama_models` + `recommended_ollama_models`) with Thai GPU/RAM labels, `[ติดตั้งแล้ว]` / `[ยังไม่ได้โหลด]` status tags, additional installed models, and auto-selection preferring `granite3.2-vision:2b` if installed, else `qwen2.5vl:3b` if installed, else `granite3.2-vision:2b`.
     - Sent `ollama_model` in `POST /api/sheets/{id}/ocr/start` and single-zone `POST /api/sheets/{id}/zones/{zone_id}/ocr` when engine is `hybrid` or `ollama`.
     - Bumped static asset URLs (`styles.css`, `canvas_zones.js`, `app.js`) to `?v=13`.
  3. **1-Click Windows Script (`scripts/install_ollama_2b_gpu.bat`):**
     - Added pure-ASCII `cmd.exe`-safe installer checking `ollama` on `PATH` or `%LOCALAPPDATA%\Programs\Ollama\ollama.exe`, warning to run `scripts\install_ollama_gpu.bat` first if missing, setting `OLLAMA_FLASH_ATTENTION=1`, `OLLAMA_KV_CACHE_TYPE=q8_0`, `OLLAMA_MAX_LOADED_MODELS=1`, `OLLAMA_NUM_PARALLEL=1`, starting Ollama if not running, running `ollama pull granite3.2-vision:2b`, sending a tiny warm-up request (`num_ctx: 1024`, `num_predict: 1`), and printing `ollama ps`.
  4. **Tests (`tests/test_api_and_image.py`):**
     - Updated `test_frontend_static_assets_served` for `?v=13`, `mapper-ollama-model-wrap`, `mapper-ollama-model`, and model labels.
     - Added `test_ollama_model_selection_and_system_info` covering `list_installed_ollama_models()`, `get_ocr_engine()` pass-through for `ollama` and `hybrid`, explicit vs default `is_available()`, `GET /api/system/info`, `POST /api/sheets/{id}/ocr`, and `POST /api/sheets/{id}/zones/{zone_id}/ocr`.
- **Verification:** `scripts/install_ollama_2b_gpu.bat` confirmed pure ASCII (2,500 bytes); `node --check frontend/app.js && node --check frontend/canvas_zones.js` passed; `.venv/bin/pytest -v` passed (**33 passed, 0 failed**, `3.72s`, 1 existing Starlette `httpx` deprecation warning).
- **Next Step:** Ready for `Gemini Neon (Medium)` to review and push to GitHub.

---

## 2026-12-31 — Session 1 (Prompt Hallucination Fix, `Lo0->100`, Smart Hybrid Merge & 0.85 Yellow Threshold)

- **Active Model:** Gemini Neon (Medium) *(Screenshot Error Forensics)*
- **Critical Finding from Real `granite3.2-vision:2b` Hybrid Screenshots:**
  1. `granite3.2-vision:2b` literally echoed `"318"` and `"200"` from our own prompt example `[{"r":0,"n":"318","p":"200"}]` on 4 separate rows across all 3 zones!
  2. `Lo0` (cursive `100` in Zone 2 Row 8) became `0` because the regex `^[MNWHmnwh]0[oO0]$` missed leading `L/l` + lowercase `o`.
  3. `Hybrid` overwrote valid RapidOCR numbers with wrong-digit-length VLM outputs (e.g. replacing a 2-digit column with 3-digit `318`) and replaced both number & price even when only one failed.
  4. Yellow highlight (`< 0.88`) caught every subtle misread (`074->044`, `836->636`, `60->10`, `23->13`), while `86–87%` rows were all accurate — lowering threshold to `0.85` cuts noise without missing errors.
- **Delegated to `Gemini Helium (High)` (`?v=14`).**

---

## 2026-12-31 — Session 1 (Prompt Hallucination Fix, `Lo0->100`, Smart Hybrid Merge & 0.85 Threshold Complete)

- **Active Model:** Gemini Helium (High) *(Implementer / Executor)*
- **Implemented Changes (Cache-Busted to `?v=14`):**
  1. **Removed Concrete Example Numbers from Ollama Prompts (`backend/ocr_engine.py`):**
     - `recognize_zone_strip()`: replaced `[{"r":0,"n":"318","p":"200"}]` with abstract placeholders `[{"r":0,"n":"<digits>","p":"<digits>"}]`, removed concrete example price/permutation numbers (`10, 20, ..., 500`, `65/56`, `316/361/613`), and added `"Read ONLY the actual handwritten ink in the image. Never invent or copy placeholder values."`.
     - `recognize_zone_pair()`: removed concrete example price numbers (`10, 20, ..., 500`) and added `"Read ONLY the actual handwritten ink in the images. Never invent or copy placeholder values."`.
     - Confirmed `recognize_digits()` contains zero concrete example numbers.
  2. **Expanded `100` Lookalike Regex in `clean_digits()` (`backend/ocr_engine.py`):**
     - Expanded `r"[MNWHmnwh]0[oO0]"` to `r"[MNWHLIl|mnwhl][0oO][0oO]"` so cursive `100` misreads like `"Lo0"` normalize to `"100"`.
  3. **Field-Level & Digit-Length-Guarded `Hybrid` Merge (`backend/app.py`):**
     - Replaced whole-row VLM overwrite in `_execute_sheet_ocr()` (`hybrid` branch) with independent per-field merging:
       - **Number:** replaces `orig_num_res` only when it needed fallback (empty, non-digit, wrong `expected_digits`, or `confidence < engine.conf_threshold`) AND `sr.number` is non-empty digits AND (when `orig_num_res` is non-empty and `expected_digits` is set, `len(sr.number) == expected_digits`).
       - **Price:** replaces `orig_price_res` only when it needed fallback (empty, non-digit, `<= 0`, `% 5 != 0`, or `confidence < engine.conf_threshold`) AND `sr.price` is a valid positive digit string.
  4. **Low-Confidence Yellow Threshold & Cache-Busting (`frontend/app.js`, `frontend/index.html`):**
     - Lowered `LOW_CONF_THRESHOLD` from `0.88` to `0.85`.
     - Bumped static asset URLs (`styles.css`, `canvas_zones.js`, `app.js`) to `?v=14`.
  5. **Tests (`tests/test_calculator.py`, `tests/test_api_and_image.py`):**
     - Added `"Lo0"`, `"lo0"`, `"L00"`, `"I0O"`, and `"|oo"` assertions in `test_clean_digits_thai_and_ocr_lookalikes`.
     - Updated `test_frontend_static_assets_served` for `?v=14` and `LOW_CONF_THRESHOLD = 0.85`.
     - Updated `test_ollama_zone_strip_compact_json_and_hybrid_fallback` to verify zero concrete example numbers (`"318"`, `"200"`, etc.) across all 3 Ollama prompts.
     - Updated existing hybrid tests where confident valid RapidOCR prices (`"100"`, `"10"`) are now preserved instead of overwritten.
     - Added `test_hybrid_field_level_merge_and_digit_length_guard` covering all field-level preservation and digit-length guard cases.
- **Verification:** `node --check frontend/app.js && node --check frontend/canvas_zones.js` passed; `.venv/bin/pytest -v` passed (**34 passed, 0 failed**, `3.90s`, 1 existing Starlette `httpx` deprecation warning).
- **Next Step:** Ready for `Gemini Neon (Medium)` to review and push to GitHub.

---

## 2026-12-31 — Session 1 (Remove Yellow Low-Confidence Row Highlight & Badge — `?v=15`)

- **Active Model:** Gemini Helium (High) *(Implementer / Executor)*
- **Reason:** User requested removing the yellow "not confident" row tint and badge (`"เอาไม่มันใจออกดีกว่ายังไงก็ต้องดูทั้งหมดอยู่ดี"`) so Tab 3 stays clean with only red hard errors highlighted, since the operator reviews all rows anyway.
- **Implemented Changes (Cache-Busted to `?v=15`):**
  1. **Removed Low-Confidence Yellow Row Logic (`frontend/app.js`):**
     - Removed `LOW_CONF_THRESHOLD`, `getEntryConfidence()`, `isSheetVerifiedOrCalculated()`, `getEntryWarnInfo()`, and `countReviewWarnRows()`.
     - Removed `metric-review-count` updates from `updateLiveChecksumsBanner()` (kept `#metric-error-count` and `#metric-warn-count`).
     - Removed `row-warn`/`entry-row-warn`, `input-warn`, `data-has-warn`, and `low-conf-badge` (`"ไม่ค่อยมั่นใจ (XX%) — ลองเช็กซ้ำ"`) from `renderVerifyTab()` and the `input`, `is_blank` `change`, and hint-pill `click` handlers in `initVerifyEvents()`.
     - Kept red hard error highlighting (`row-error entry-row-error`, `input-error`, `data-has-error="1"`) and kept the compact `หมายเหตุ` column for error tags and 1-click hint pills (without tinting rows yellow).
     - Restored `jumpToNextError()` (`F8`) to cycle only through red error inputs (`data-has-error="1"`, falling back to `.zone-mismatch` inputs) with `.input-focus-err` and restored the empty-state toast to `"ไม่พบจุดผิดพลาด! ยอดและตัวเลขดูเรียบร้อยดี"`.
  2. **Cleaned Tab 3 Banner & Bumped Cache Strings (`frontend/index.html`):**
     - Removed `#metric-review-count` (`ควรเช็กซ้ำ 0`) from the Checksum banner.
     - Restored `#btn-next-error` label/tooltip and actionbar shortcut text to `จุดผิดถัดไป`.
     - Bumped asset query strings (`styles.css`, `canvas_zones.js`, `app.js`) to `?v=15`.
  3. **Removed Unused CSS (`frontend/styles.css`):**
     - Removed `.entry-row.row-warn`, `.entry-row.entry-row-warn`, `.verify-input.input-warn`, `.verify-input.input-focus-warn`, and `.low-conf-badge` rules while preserving `.hint-list`, `.hint-pill-btn`, `.hint-warn-badge`, and red error styles.
  4. **Tests (`tests/test_api_and_image.py`):**
     - Updated `test_frontend_static_assets_served` to expect `?v=15`, `"จุดผิดถัดไป"`, and assert removal of `metric-review-count`, `ควรเช็กซ้ำ`, `entry-row-warn`, `data-has-warn`, `LOW_CONF_THRESHOLD`, `ไม่ค่อยมั่นใจ`, `.entry-row-warn`, `.input-warn`, `.input-focus-warn`, and `.low-conf-badge` (while retaining `data-apply-hint-number` and `.hint-pill-btn`).
- **Verification:** `node --check frontend/app.js && node --check frontend/canvas_zones.js` passed; `.venv/bin/pytest -v` passed (**34 passed, 0 failed**, `4.16s`, 1 existing Starlette `httpx` deprecation warning).
- **Next Step:** Ready for `Gemini Neon (Medium)` to review and push to GitHub.

---

## 2026-12-31 — Session 1 (P0 Workflow Speed Suite + 1-Click WIA Printer/Scanner Integration Kickoff)

- **Active Model:** Gemini Neon (Medium) *(Architect)*
- **User Request:** Implement all P0 workflow improvements PLUS a 1-click button to scan documents directly from the Desktop's connected printer/scanner.
- **Plan (`?v=16`, delegated to `Gemini Helium (High)`):**
  1. **Direct Windows WIA Scanner Integration (`backend/scanner.py`, `scripts/scan_wia.ps1`, `GET /api/scanner/devices`, `POST /api/scanner/scan`):** Trigger Desktop's connected scanner at 300 DPI Grayscale/Color over LAN from the Notebook browser, auto-import into `sheets`, and jump straight to Tab 2.
  2. **P0-1 — 1-Click Auto-Map All Columns (`สร้างกรอบทุกคอลัมน์อัตโนมัติ`)** in Tab 2 using `detect_grid()`.
  3. **P0-2 — 1-Click Batch Calculate All Sheets in Draw (`POST /api/draws/{draw_id}/calculate-all`)** in Tab 4.
  4. **P0-3 — Rapid Tab 3 Keyboard Flow:** `Ctrl+D` to copy price from the row above + **"แผ่นถัดไปที่ยังไม่ตรวจ →"** button.

---

## 2026-12-31 — Session 1 (Workflow Upgrades Complete — `?v=16`)

- **Active Model:** Gemini Helium (High) *(Implementer / Executor)*
- **Implemented Upgrades (Cache-Busted to `?v=16`):**
  1. **Direct Windows WIA Scanner Integration (`scripts/scan_wia.ps1`, `backend/scanner.py`, `backend/app.py`):**
     - Created PowerShell 5.1+ ASCII-safe `scripts/scan_wia.ps1` supporting `-ListDevices` (JSON array of `Device.Type -eq 1` WIA scanners) and `-OutputPath -Dpi -ColorMode -DeviceId` with per-property `try/catch` (`6146` Intent, `6147`/`6148` DPI), JPEG transfer (`{B96B3CAE-0728-11D3-9D7B-0000F81EF32E}`), and `WIA.ImageProcess` Convert filter fallback.
     - Created `backend/scanner.py` with `ScannerUnavailableError`, `is_wia_supported()`, `list_wia_scanners()` (returns `[]` gracefully on non-Windows), and `scan_from_wia()`.
     - Added FastAPI endpoints `GET /api/scanner/devices` and `POST /api/scanner/scan` (scans to temp file, imports via `import_image_file()`, applies optional `grand_total`, logs `CREATE` in `audit_logs`, returns decorated sheet `201`, maps `ScannerUnavailableError` to HTTP `503`).
  2. **P0-2 — 1-Click Batch Calculate All Sheets in Draw (`backend/app.py`):**
     - Added `POST /api/draws/{draw_id}/calculate-all` (`404` if draw missing). Processes all non-deleted sheets assigned to the draw, runs `calculate_sheet()` with winning numbers, `เลขอั้น`, and each sheet's rule set, appends immutable `calculation_records`, sets status `CALCULATED`, skips sheets with no non-blank entries (`skipped_count`), isolates per-sheet validation errors in `errors` without aborting the batch, logs `BATCH_CALCULATE` in `audit_logs`, and returns counts + `errors` + updated `db.get_draw_summary(draw_id)`.
  3. **P0-1, P0-3 & Scanner UI (`frontend/index.html`, `frontend/styles.css`, `frontend/app.js`):**
     - Bumped static asset URLs (`styles.css`, `canvas_zones.js`, `app.js`) to `?v=16`.
     - **Tab 1:** Added primary button `#btn-scan-hardware` (**"สแกนจากเครื่องปริ้น (300 DPI)"**) next to **"สแกนโฟลเดอร์ Inbox"** with loading spinner, passing current `customer_name`/`draw_period_id`/`grand_total` to `POST /api/scanner/scan`, refreshing queue, and opening the scanned sheet straight in Tab 2.
     - **Tab 2:** Added `#btn-auto-map-all` (**"สร้างกรอบทุกคอลัมน์ (1 คลิก)"**) next to Auto-Grid — auto-detects grid if needed, creates `GRID_SNAP` zones `C1..Cn` spanning `y_lines[1]..y_lines[-2]` (or `y_lines[0]..y_lines[-1]` when `< 4` lines) with exact `split_ratio`, `row_count_hint`, and active brush category.
     - **Tab 3:** Added **`Ctrl+D`** shortcut on `verified_price` inputs (prevents bookmark dialog, copies previous non-blank row's price in the same zone, marks dirty, updates live checksums, advances focus to next row's price input) and **`#btn-next-unverified-sheet`** (**"แผ่นถัดไปที่ยังไม่ตรวจ →"**) prioritizing `OCR_DONE` → `VERIFIED` → `ZONED` → `NEW` (opening Tab 3 for `OCR_DONE`/`VERIFIED`, Tab 2 otherwise).
     - **Tab 4:** Added `#btn-batch-calculate-draw` (next to **"บันทึกผลรางวัล"**) and `#btn-batch-calculate-summary` (inside `#draw-summary-card`) calling `POST /api/draws/{id}/calculate-all` with spinner, summary toast, and live refresh of summary card + sheets list.
     - **CSS:** Added `.header-actions-wrap` and `.action-BATCH_CALCULATE` badge styling.
  4. **Tests (`tests/test_api_and_image.py`):**
     - Updated `test_frontend_static_assets_served` for `?v=16` and new button IDs (`btn-scan-hardware`, `btn-auto-map-all`, `btn-next-unverified-sheet`, `btn-batch-calculate-draw`).
     - Added `test_scanner_endpoints_mocked_and_unavailable` (`GET /api/scanner/devices` + `POST /api/scanner/scan` `201` with `CREATE` audit log + `503` on `ScannerUnavailableError`).
     - Added `test_batch_calculate_draw_all_sheets_and_audit_log` (404 check, calculates valid sheets, skips empty sheet, isolates bad-price sheet error, verifies summary & `BATCH_CALCULATE` audit log).
- **Verification:** `scan_wia.ps1` ASCII-only check passed; `node --check frontend/app.js && node --check frontend/canvas_zones.js` passed; `.venv/bin/pytest -v` passed (**36 passed, 0 failed**, `4.64s`, 1 existing Starlette `httpx` deprecation warning).
- **Next Step:** Ready for `Gemini Neon (Medium)` to review and push to GitHub.

---

## 2026-12-31 — Session 1 (OCR Core Speedup: ONNX Thread Pinning, In-Memory JPEG Crops, Global Hybrid Batching & Move-to-C-SSD)

- **Active Model:** Gemini Neon (Medium) *(Performance Architect)*
- **User Request:** Fix all OCR bottlenecks ("ช้าตอนกด อ่านเลข OCR แก้ทั้งหมด") and provide a safe way to move the project from `D:` (HDD) to `C:` (SSD).
- **Plan (Delegated to `Gemini Helium (High)`):**
  1. Pin ONNXRuntime `intra_op_num_threads=1, inter_op_num_threads=1` in `RapidOCREngine` + scale `ThreadPoolExecutor` cleanly to `min(6, os.cpu_count() or 4)` to eliminate 24-thread CPU contention.
  2. Save cell thumbnails as fast JPEG (`quality=80`) and pass in-memory `np.ndarray` crops directly from `slice_zone_rows()` into `RapidOCR` (zero redundant HDD reads) + tighten slow `det` fallback confidence threshold to `< 0.55`.
  3. Pool uncertain rows globally across all zones (grouped by `expected_digits`) in `hybrid` mode into `<= 6`-row mini-strips (1–2 Ollama calls per sheet instead of 9!).
  4. Add 1-click `scripts/move_to_c_ssd.bat` using `robocopy` (excluding `.venv`, preserving `data/` & `.git/`, launching `C:\lotto-sheet-ocr\scripts\start_server.bat`).

---

## 2026-12-31 — Session 1 (OCR Core Speedup & SSD Migration Complete)

- **Active Model:** Gemini Helium (High) *(Implementer / Executor)*
- **Implemented Upgrades:**
  1. **Zero-Disk-Read JPEG Crops & ONNXRuntime Thread Pinning (`backend/image_ops.py`, `backend/ocr_engine.py`):**
     - `slice_zone_rows()` now writes compact JPEG cell crops (`zone_{zone_id}_r{idx:03d}_num.jpg` / `_price.jpg`, quality `80`) and includes in-memory `"number_img"` / `"price_img"` `np.ndarray` references (never serialized to JSON/DB).
     - `save_uncertain_mini_strip()` also accepts in-memory `np.ndarray` pairs alongside file paths for zero redundant disk reads in Hybrid Stage 2.
     - `_prepare_cell_for_rapidocr()`, `_prepare_tight_ink_for_rec()`, `RapidOCREngine.recognize_digits()`, and `RapidOCREngine.recognize_zone_pair()` now accept `str | Path | np.ndarray` directly in memory.
     - `RapidOCREngine._ensure_loaded()` pins `RapidOCR(use_cls=False, intra_op_num_threads=1, inter_op_num_threads=1)` with clean fallback to `RapidOCR(use_cls=False)` -> `RapidOCR()` to prevent ONNXRuntime thread contention.
     - Lowered `RapidOCREngine.recognize_digits()` DBNet `det` fallback confidence threshold from `< 0.70` to `< 0.55` (preserving fallbacks on empty, `"0"`/`"00"`, and wrong `expected_digits`).
     - Updated `MockOCREngine.recognize_digits()` to recognize both `.jpg` and `.png` crop suffixes.
  2. **Multi-Core Scaling & Global Sheet-Wide Mini-Strip Batching (`backend/app.py`):**
     - `_run_rapid_rows_parallel()` passes in-memory `number_img`/`price_img` arrays directly and scales thread pool to `min(6, os.cpu_count() or 4)`.
     - Refactored `hybrid` mode in `_execute_sheet_ocr()` into 2 global stages: **Stage 1** runs parallel in-memory RapidOCR across ALL zones (progress `0% -> 60%`); **Stage 2** pools ALL uncertain rows sheet-wide, groups them by `expected_digits`, chunks each group into `<= 6`-row mini-strips (`global_mini_d{digits}_{chunk_idx}.jpg`), invokes Ollama once per global chunk with `try/except` resilience (recording fallback errors per contributing zone), merges back using field-level digit-length-guarded rules, and advances progress `60% -> 100%`.
     - Added sheet-level timing summary print: `[OCR] Sheet #<id> complete via <engine>: <total_rows> rows in <elapsed:.2f}s`.
     - Fixed a small variable typo (`cz` -> `cz_idx`) caught immediately by `test_rapidocr_tight_ink_fallback_and_resilient_hybrid`.
  3. **1-Click Safe SSD Migration Script (`scripts/move_to_c_ssd.bat`):**
     - Created pure-ASCII `cmd.exe`-safe script checking if already on `C:\lotto-sheet-ocr`, prompting `[Y/N]`, copying via `robocopy "%SRC%" "C:\lotto-sheet-ocr" /E /XD .venv venv __pycache__ .pytest_cache /R:2 /W:1` (handling exit codes `0..7` as success and `>= 8` as error), keeping the original `D:` folder as backup, confirming `data\db.sqlite`, `data\sheets\`, `data\previews\`, `data\crops\`, and `.git\` were copied, reminding to re-run `C:\lotto-sheet-ocr\scripts\install_autostart.bat`, and offering to launch `C:\lotto-sheet-ocr\scripts\start_server.bat`.
  4. **Tests (`tests/test_api_and_image.py`):**
     - Updated crop assertions for `.jpg` thumbnails + in-memory `np.ndarray` presence, updated RapidOCR fallback confidence test for `< 0.55`, and updated 4 mocked `recognize_zone_pair` helpers to track exact `id(number_img)` -> `row_index` (verifying zero-copy in-memory handoff under parallelism).
     - Added `test_rapidocr_in_memory_onnx_threads_and_global_hybrid_batching` covering `intra_op_num_threads=1`/`inter_op_num_threads=1`, zero-disk-read `np.ndarray` input (asserting `read_image` is never called), `0.62` staying on fast rec-only path, and 2 same-digit zones (2 uncertain rows each) batching into **only 1 Ollama mini-strip call**.
- **Verification:** `.venv/bin/pytest -v` — **37 passed, 0 failed** (`4.66s`, 1 existing Starlette `httpx` deprecation warning); `scripts/move_to_c_ssd.bat` ASCII check passed (`2685` bytes).
- **Next Step:** Ready for `Gemini Neon (Medium)` to review and push to GitHub.

---

## 2026-12-31 — Session 1 (Full-System Hardening & Lottery Risk Dashboard Kickoff — Items 1–8)

- **Active Model:** Gemini Neon (Medium/High) *(Architect)*
- **Scope (`?v=17`, delegated to `Gemini Helium (High)`):**
  1. **90° Image Rotation (`POST /api/sheets/{id}/rotate`):** Rotate stored scan & regenerate preview (`90`/`180`/`270` CW) + `หมุนซ้าย 90°` / `หมุนขวา 90°` buttons in Tab 2.
  2. **Automatic Online SQLite Backup + 1-Click Download (`data/backups/`, `GET /api/system/backup`):** Rolling 14-day backup on server startup using `sqlite3.Connection.backup()` + Download Backup button in Tab 4.
  3. **`.tif`/`.tiff`/`.webp` Support:** Add to `SUPPORTED_IMAGE_EXTENSIONS` in `backend/config.py` so frontend, upload, and `InboxWatcher` match.
  4. **Orphan Crop Cleanup:** Automatically remove stale crop files inside `data/crops/sheet_{id}/` on full-sheet OCR runs + safe maintenance endpoint (`POST /api/system/cleanup-crops`).
  5. **Inbox Auto-Assign Latest Draw:** `InboxWatcher` automatically links imported scans to the latest draw period if one exists.
  6. **Number Exposure / Top Risk Numbers Dashboard (`GET /api/draws/{id}/exposure`):** Aggregate all non-deleted sheets' bets by `(category, number)` (splitting `ท้าย+โต๊ดท้าย` 50/50 into `ท้ายที่ 1` & `โต๊ดท้าย`), compute exact `Decimal` total bet & potential payout, display in Tab 4 with category filter & search, and include as Sheet 4 (`ยอดรวมแยกตามเลข`) in `GET /api/draws/{id}/export/xlsx`.
  7. **Tab 1 Search & Draw Filter:** Add draw-period filter dropdown + customer/filename live search box in Tab 1.
  8. **Improved `Auto-Grid` Vertical Line Sensitivity:** Lower vertical `min_coverage` from `0.20` to `0.17` in `backend/image_ops.py` for more reliable 9-column-pair detection on faint scan edges.

---

## 2026-12-31 — Session 1 (Full-System Hardening & Lottery Risk Dashboard Complete — `?v=17`)

- **Active Model:** Gemini Helium (High) *(Implementer / Executor)*
- **Implemented Upgrades:**
  1. **90° Sheet Image Rotation (`backend/image_ops.py`, `backend/app.py`, `frontend/`):**
     - Added `rotate_sheet_90()` supporting clockwise `90`/`180`/`270` degrees (`cv2.rotate`), in-place image save (`quality=95`), and preview regeneration.
     - Added `POST /api/sheets/{sheet_id}/rotate` returning decorated sheet with cache-busting `?t=<ms>` preview URL, updating `image_width`/`image_height`/`preview_path`, and appending an `UPDATE` record to `audit_logs`.
     - Added **หมุนซ้าย 90°** (`angle=270`) and **หมุนขวา 90°** (`angle=90`) buttons in Tab 2 toolbar; clears stale grid overlay and reloads canvas preview with cache-busting `?t=<Date.now()>`.
  2. **Automatic Rolling SQLite Backup + 1-Click Download (`backend/config.py`, `backend/database.py`, `backend/app.py`, `frontend/`):**
     - Added `BACKUPS_DIR = _env_path("LOTTO_BACKUPS_DIR", DATA_DIR / "backups")` to `backend/config.py` and `ensure_directories()`.
     - Added `Database.has_tables()`, `Database.create_backup(backup_dir, keep_last=14, unique=False)` (WAL-safe `sqlite3.Connection.backup()` with atomic temp-replace and chronological pruning), and `Database.export_online_backup_to()`.
     - Wired startup auto-backup inside FastAPI `lifespan` wrapped in `try/except`, safely resolving isolated test DB backups to `<db_dir>/backups` so automated tests never overwrite production backups.
     - Added `GET /api/system/backup` returning a downloadable attachment `lotto_backup_YYYYMMDD_HHMMSS.sqlite` with automatic temp-file cleanup via `BackgroundTask`.
     - Added compact **สำรองข้อมูล & ดูแลระบบ** card in Tab 4 with **สำรองฐานข้อมูล (.sqlite)** download link and **ล้างไฟล์ครอปเก่า** button.
  3. **`.tif` / `.tiff` / `.webp` Support (`backend/config.py`, `backend/inbox_watcher.py`):**
     - Expanded `SUPPORTED_IMAGE_EXTENSIONS` to `{".jpg", ".jpeg", ".png", ".bmp", ".tif", ".tiff", ".webp"}` so upload API and `InboxWatcher` match `frontend/index.html`.
  4. **Automatic Orphan Crop Cleanup (`backend/app.py`):**
     - Updated `_execute_sheet_ocr()` (when `only_zone_id is None`) to remove stale files inside `CROPS_DIR / f"sheet_{sheet_id}"` before slicing fresh crops.
     - Added `POST /api/system/cleanup-crops` removing unreferenced crop files and empty `sheet_*` directories while preserving all active entry crops (including soft-deleted sheets so restore stays intact), returning `{"removed_files", "freed_bytes"}`.
  5. **`InboxWatcher` Auto-Assign Latest Draw Period (`backend/inbox_watcher.py`):**
     - `InboxWatcher.scan_inbox_once()` now fetches `draws = self.db.list_draws()` and passes `draw_period_id = draws[0]["id"] if draws else None` to `import_image_file()`.
  6. **Number Exposure / Top Risk Numbers Dashboard (`backend/database.py`, `backend/app.py`, `frontend/`):**
     - Added `Database.get_draw_exposure(draw_id)` using exact `Decimal` math: aggregates non-blank entries across non-deleted sheets assigned to `draw_id`, splits `ท้าย+โต๊ดท้าย` 50/50 using each sheet's rule set `odd_split_mode` into `ท้ายที่ 1` and `โต๊ดท้าย`, applies draw `เลขอั้น` effective rates (matching `calculator.py`), and sorts by `potential_payout` desc then `total_bet` desc.
     - Added `GET /api/draws/{draw_id}/exposure` (404 when missing).
     - Added 4th worksheet `"ยอดรวมแยกตามเลข"` to `GET /api/draws/{draw_id}/export/xlsx` with exact exposure columns.
     - Added `#draw-exposure-card` in Tab 4 with category filter (`ทุกประเภท`, `ท้ายที่ 1`, `โต๊ดท้าย`, `บน`, `ล่าง`), quick number search input, top-3 high-risk row highlighting, and `เลขอั้น` badges.
  7. **Tab 1 Search & Draw Period Filter (`frontend/index.html`, `frontend/app.js`, `frontend/styles.css`):**
     - Added `#inbox-draw-filter` (populated dynamically by `refreshDraws()`) and `#inbox-search-input` filtering `state.sheets` live in memory by customer name, sheet ID, or original filename.
  8. **Improved `Auto-Grid` Vertical Line Sensitivity (`backend/image_ops.py`):**
     - Lowered vertical line `min_coverage` in `detect_grid()` from `0.20` to `0.17`.
- **Static Asset Bump:** Updated `frontend/index.html` static asset URLs to `?v=17` and updated `test_frontend_static_assets_served` + `test_draw_summary_by_customer_winners_and_xlsx_export` (4-sheet workbook assertion).
- **New Tests (`tests/test_api_and_image.py`):**
  - `test_rotate_sheet_endpoint_and_audit`
  - `test_system_backup_download_and_pruning`
  - `test_tif_webp_upload_and_inbox_auto_draw`
  - `test_orphan_crop_cleanup_full_ocr_and_endpoint`
  - `test_draw_exposure_exact_split_restricted_and_xlsx`
- **Verification:** `node --check frontend/app.js && node --check frontend/canvas_zones.js` passed; `.venv/bin/pytest -v` re-run pending below.

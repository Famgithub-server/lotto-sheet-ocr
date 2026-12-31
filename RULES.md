# Project Rules & Engineering Constraints (`RULES.md`)

> **Purpose:** Permanent operational rules and engineering guardrails to prevent drift, regressions, or forgotten requirements across sessions.

---

## 1. Model Delegation & Workflow Rules (MANDATORY)

1. **Planner / Architect / Reviewer — `Gemini Neon (Medium)`:**
   - Responsible for requirement analysis, system architecture, data modeling, task breakdown, code review, verification, and updating governance decisions.
   - Must think carefully and validate edge cases before approving implementation.
2. **Implementer / Executor — `Gemini Helium (High)`:**
   - Responsible for hands-on coding, scaffolding, refactoring, writing tests, and executing implementation tasks.
   - When delegating implementation via `invoke_subagent`, ALWAYS specify `Model: "Gemini Helium (High)"`.
3. **Review Gate:**
   - Every major implementation milestone produced by `Gemini Helium (High)` must be reviewed and audited by `Gemini Neon (Medium)` against `MAIN.md` and `RULES.md`.

---

## 2. Documentation Rules (MANDATORY)

1. **Language:** All `.md` project documentation files (`MAIN.md`, `RULES.md`, `LOG.md`, `README.md`, etc.) MUST be written in **English**.
2. **Living Documents:**
   - Update `LOG.md` chronologically after every major decision, architectural change, bug discovery, or completed milestone.
   - Update `MAIN.md` whenever requirements, schemas, or architecture evolve.
   - Update `RULES.md` whenever the user introduces a new constraint or business rule.

---

## 3. Domain & Accuracy Rules (Lottery Sheet Processing)

1. **Column-Pair Invariant:**
   - Columns on a sheet may change order or repeat categories, **but a pair of 2 adjacent columns is always `[Number | Price]`** (left = number, right = price) governed by the category header above them.
2. **Interactive Zone-Mapping & Mid-Column Splits:**
   - The UI MUST allow the human to drag/define zones directly on the sheet image and assign a calculation category to each zone (supporting both **Grid-Snap** for speed and **Freehand Box** for split columns or non-standard layouts).
   - Never assume a column has only one category from top to bottom. Zones explicitly define which rows belong to which category, eliminating cursive Thai header OCR errors.
3. **Zero Silent Errors (Mandatory Checksums):**
   - Always validate `SUM(column prices) == column subtotal` and `SUM(column subtotals) == sheet grand total`.
   - Always validate number digit-length against the active category (e.g., 2 digits for `บน`/`ล่าง`, 3 digits for `ท้ายที่ 1`/`โต๊ดท้าย`/`ท้าย+โต๊ดท้าย`).
   - Any mismatch MUST be visually highlighted for human verification; never silently auto-correct numbers without human confirmation.
4. **Editable/Deletable Workflow with Immutable Audit Log:**
   - Users MUST be able to edit or delete sheets, entries, and draw periods freely without FK errors.
   - All deletes of sheets use **soft-delete** (`deleted_at`) with restore support, and every `UPDATE`, `DELETE`, `RESTORE`, `VERIFY`, and `CALCULATE` action MUST be recorded in an append-only immutable `audit_logs` table (storing `before_json` and `after_json` snapshots).
   - Updating future payout/commission rates MUST NEVER retroactively alter historical calculation records.
   - Always preserve both `raw_ocr_value` and `verified_value` for auditability.
5. **No Floating-Point Money Errors:**
   - Store and calculate all monetary values using **exact integers** (or `Decimal` with fixed precision) — never raw binary floats (`float`).

---

## 4. Hardware & Performance Rules

1. **Notebook Compatibility (4 GB RAM, No GPU):**
   - The client UI MUST run in a standard web browser with minimal memory footprint (`<150 MB` RAM).
   - **No Electron**, no heavy client-side ML/WASM models, no massive frontend bundles.
   - Serve resized/compressed image previews and small cropped cell images to the Notebook rather than sending uncompressed 300 DPI raw scans over Wi-Fi on every render.
2. **Desktop PC Offloading (i5 9th Gen, GTX 1650 4 GB VRAM, 16 GB RAM):**
   - All image preprocessing (OpenCV), local OCR inference (if enabled), database storage, and scanner hot-folder monitoring MUST run on the Desktop PC backend.
   - Any local GPU model MUST fit comfortably within **4 GB VRAM** (target `<3 GB` peak VRAM to avoid OOM crashes).
3. **100% Local Offline First (Option B — Windows):**
   - No cloud API calls or external internet dependency required. All OCR runs locally on the Windows Desktop PC (`RapidOCR` ONNX as zero-daemon default, plus optional `Ollama` + `qwen2.5vl:3b` for GTX 1650 4 GB VRAM).
   - Provide simple Windows launch scripts (`start_server.bat`) and LAN binding (`0.0.0.0:8000`) so the Windows Notebook connects over Wi-Fi without technical friction.
   - Keep OCR behind a clean abstract interface (`OCREngine`) so local engines can be swapped cleanly.

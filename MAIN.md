# Lotto Sheet OCR & Calculation System (`MAIN.md`)

> **Status:** v1.0 Complete (Reviewed & Verified by `Gemini Neon (Medium)`)
> **Workspace Path:** `/home/hazi/.gemini/antigravity/scratch/lotto-sheet-ocr`
> **Target Environment:** Desktop PC (Windows, i5 9th Gen, GTX 1650 4 GB VRAM, 16 GB RAM) + Notebook (Windows, No GPU, 4 GB RAM) on same LAN/Wi-Fi
> **Last Updated:** 2026-12-31

---

## 1. Project Overview

A high-accuracy, labor-saving web application designed to digitize handwritten Thai lottery sheets (scanned via a multifunction printer/scanner), verify extracted entries with built-in mathematical checksums, calculate bets/commissions/payouts according to configurable lottery rules, and persist a complete audit trail of every calculation.

### Core Objectives
1. **Minimize Manual Data Entry:** Automatically extract customer name, draw date, column categories, numbers, prices, column subtotals, and grand totals from scanned A4 paper sheets.
2. **Guarantee 100% Accuracy:** Never blindly trust OCR. Combine geometric grid detection, multi-level checksum validation (row sums vs. column subtotal vs. sheet grand total), digit-length validation, and a fast keyboard-driven human verification UI.
3. **Flexible Layout Support:** Handle sheets where column categories can be reordered across column pairs, and even **change mid-column** (e.g., switching from `โต๊ดท้าย` to `ท้าย+โต๊ดท้าย` or `บน` to `ล่าง` partway down a column).
4. **Full Calculation & Auditability:** Compute totals, commissions/discounts, and winning payouts using configurable rules, recording *how* every single amount was calculated (rule version, formula, multiplier, and result).
5. **Hardware-Aware Architecture:** Deliver a smooth, responsive experience on a low-spec **Notebook (no GPU, 4 GB RAM)** by offloading heavy processing to the available **Desktop PC (i5 9th Gen, GTX 1650 4 GB VRAM, 16 GB RAM)** and/or lightweight Cloud Vision APIs.

---

## 2. Source Document Analysis (From Reference Sheet)

Analysis of the provided sample sheet (`แอน`, date `1/4`) revealed critical structural invariants and real-world edge cases:

### Structural Invariants
- **Header Area:** Customer name (`ชื่อ`), Draw date (`วันที่`), and boxed Grand Total (`รวม`, e.g., `14,560`).
- **Column-Pair Grid:** Printed table grid consisting of paired columns (`[Number | Price]`), always adjacent:
  - Left sub-column = Lottery Number (`2` or `3` digits).
  - Right sub-column = Bet Price (integer amount).
  - Top cell of each pair = Bet Category Header (e.g., `ท้ายที่ 1`, `ท้าย+โต๊ดท้าย`, `โต๊ดท้าย`, `บน`, `ล่าง`).
- **Footer Row:** Each column pair ends with a handwritten subtotal (`รวม`, e.g., `1,700`, `2,800`, `1,550`, ..., `110`).

### Critical Real-World Edge Cases Discovered
1. **Mid-Column Category Switching:**
   - In Column Pair 3, the header starts as `โต๊ดท้าย`, then after a blank row, a new red-underlined header `ท้าย+โต๊ดท้าย` appears mid-column.
   - In Column Pair 7, the header starts as `บน` (2-digit), then switches mid-column to `ล่าง` (red-underlined).
   - *Design Impact:* The parser must classify **every row** as either `HEADER`, `ENTRY`, `BLANK`, or `SUBTOTAL`, maintaining a running `active_category` state down each column pair.
2. **Duplicate Categories Across Columns:** The same category (e.g., `ท้าย+โต๊ดท้าย` or `ท้ายที่ 1`) appears in multiple non-adjacent column pairs on the same sheet.
3. **Handwritten Corrections / Overwriting:** Some digits are overwritten (e.g., `133` in Col 5).
4. **Built-in Double-Entry Checksums:**
   - Level 1 Checksum: `SUM(entry prices in column i) == OCR(column i bottom subtotal)`
   - Level 2 Checksum: `SUM(all column subtotals) == OCR(sheet top-right grand total)`
   - Verified on sample sheet: `1700 + 2800 + 1550 + 2100 + 1440 + 1620 + 1320 + 1920 + 110 = 14,560` (exact match).

---

## 3. System Architecture (Hardware-Optimized)

### Hardware Constraints
| Machine | Specs | Role in System |
| :--- | :--- | :--- |
| **Desktop PC** | Intel i5 9th Gen, GTX 1650 (4 GB VRAM), 16 GB RAM | **Local Server & Processing Host** (FastAPI backend, OpenCV preprocessing, OCR worker, SQLite database, Scanner Hot-Folder watcher) |
| **Notebook** | No dedicated GPU, 4 GB RAM | **Thin Client** (Lightweight Web Browser UI only — `<150 MB` RAM footprint, zero Electron/heavy desktop app overhead) |
| **Printer/Scanner** | A4 Flatbed / ADF Scanner | **Input Device** (Scan at 300 DPI directly into Desktop's `inbox/` hot folder or upload via browser) |

### Architecture Diagram
```
[A4 Scanner (300 DPI) on Windows]
         │ (Scan to Hot Folder `data/inbox/` or Web Upload)
         ▼
┌───────────────────────────────────────────────────────────┐
│          Desktop PC (Windows LAN Server :8000)            │
│  ┌─────────────────────┐    ┌──────────────────────────┐  │
│  │ OpenCV Preprocessor │───▶│ Local Offline OCR Engine │  │
│  │ - Deskew & Denoise  │    │ 1) RapidOCR (ONNX fast)  │  │
│  │ - Grid Cell Detect  │    │ 2) Ollama qwen2.5vl:3b   │  │
│  │ - Zone Slicing      │    │    (GTX 1650 4GB VRAM)   │  │
│  └─────────────────────┘    └─────────────┬────────────┘  │
│                                           ▼               │
│  ┌─────────────────────┐    ┌──────────────────────────┐  │
│  │ Calculation & Audit │◀───│ Checksum Validator       │  │
│  │ Engine (Rules DB)   │    │ - Col Sum == Col Total   │  │
│  └──────────┬──────────┘    │ - All Cols == Grand Total│  │
│             ▼               │ - Digit Length vs Type   │  │
│  ┌─────────────────────┐    └──────────────────────────┘  │
│  │ SQLite Database +   │                                  │
│  │ Cropped Cell Cache  │                                  │
│  └──────────┬──────────┘                                  │
└─────────────┼─────────────────────────────────────────────┘
              │ Local Wi-Fi / LAN (HTTP)
              ▼
┌───────────────────────────────────────────────────────────┐
│     Notebook (Windows, 4 GB RAM, No GPU) — Browser UI     │
│  1. Sheet Queue (auto-populated from scanner inbox)       │
│  2. Interactive Zone Mapper (Canvas):                     │
│     - Drag/paint zones on the sheet to assign categories  │
│     - Supports Grid-Snap (fast) & Freehand Box (custom)   │
│     - Supports split columns & non-standard layouts       │
│  3. Side-by-Side Verification Table:                      │
│     - Cropped cell image next to editable Number | Price  │
│     - Red highlight on checksum / digit-length mismatch   │
│     - Keyboard-only rapid review (Tab / Enter / F8)       │
│  4. Lottery Calculation, Winning Check & Excel/CSV Export │
└───────────────────────────────────────────────────────────┘
```

### Interactive Zone-Mapping + 100% Local Offline OCR Strategy (Option B — Confirmed)
Combining **human-drawn category zones** with **100% local OCR** is a major architectural advantage:
1. **Eliminates Cursive Thai Header OCR Errors:** Because the human drags/paints zones directly on the sheet image (takes ~5–10 seconds using category hotkeys `1–5`), the local OCR engine **only needs to read handwritten digits (`0–9`)** — not messy Thai handwriting or hand-drawn red underlines.
2. **Handles Arbitrary Layouts & Split Columns:** Whether a column pair is split in half mid-column, written outside the printed grid, or uses a different paper format, the user simply drags a box over the `[Number | Price]` region and tags its bet type.
3. **Two Zone-Drawing Modes on Canvas:**
   - **Grid-Snap Mode (Fast):** OpenCV detects printed grid cells; user clicks & drags over a range of rows to paint them with a category color.
   - **Freehand Box Mode (Flexible):** User draws any custom rectangle `(x, y, w, h)` with a vertical divider between `Number` and `Price`, and assigns a category.
   - **Layout Reuse:** One-click "Copy zones from previous sheet" when processing stacks of identical forms.
4. **Two-Tier Local Offline OCR Backend (Windows, GTX 1650 4 GB VRAM):**
   - **Tier 1 — `RapidOCR` (ONNXRuntime):** Zero external daemon, installs cleanly via `pip`, runs fast on CPU/GPU for cell-level digit crops.
   - **Tier 2 — Local VLM via `Ollama` (`qwen2.5vl:3b` Q4_K_M, ~2.4 GB VRAM):** Optional pluggable backend running on the GTX 1650 for higher accuracy on heavily cursive or overwritten handwritten digits (`133`, `823`, etc.).

---

## 4. Standard Thai Lottery Calculation Rules (Confirmed — Configurable Defaults)

All rates are editable per draw period (and optionally per customer) and versioned in `rule_sets`:

| Category (`ประเภท`) | Digits | Rule / Interpretation | Default Payout (Editable) | Default Discount % (Editable) |
| :--- | :---: | :--- | :---: | :---: |
| `ท้ายที่ 1` (3 ตัวบน) | 3 | Exact match with last 3 digits of 1st prize | `x500` | `0%` (editable, e.g. 25–33%) |
| `โต๊ดท้าย` (3 ตัวโต๊ด) | 3 | Any permutation of last 3 digits of 1st prize | `x100` | `0%` (editable) |
| `ท้าย+โต๊ดท้าย` | 3 | Written price `P` splits **50/50**: `P/2` straight + `P/2` rumble | `x500` / `x100` | `0%` (editable) |
| `บน` (2 ตัวบน) | 2 | Exact match with last 2 digits of 1st prize | `x70` | `0%` (editable) |
| `ล่าง` (2 ตัวล่าง) | 2 | Exact match with 2-digit bottom prize | `x70` | `0%` (editable) |
| *Extensible* (`3 ตัวล่าง`, `วิ่งบน`, `วิ่งล่าง`, etc.) | 1–3 | Configurable custom types | Configurable | Configurable |

- **Restricted / Half-Pay Numbers (`เลขอั้น`):** Per draw period, user can register restricted numbers with custom payout multipliers (e.g., 50% payout / `จ่ายครึ่ง`).
- **Audit Record:** Every entry saves exact inputs, split breakdown (if `ท้าย+โต๊ดท้าย`), gross bet, discount, net cost, winning match status, formula string (e.g. `"200 x 500 = 100,000"`), and payout.

---

## 4. Verification & Accuracy Pipeline (Zero-Error Design)

1. **Automatic Checksums:**
   - Green badge: `SUM(column rows) == column subtotal` AND all digit lengths match the active category.
   - Red badge: Any mismatch (even 10 baht) or unrecognized category/digit length.
2. **Review-by-Exception UI:**
   - Users do not need to re-type the sheet. They quickly scan green columns and jump directly (`F8` / Next Error) to red-flagged columns/cells.
   - Every cell in the verification table displays its **exact cropped handwriting image** right beside or above the input box.
3. **Lock & Audit:**
   - Once verified (all checksums reconciled or explicitly overridden with a note), the sheet is marked `VERIFIED` and locked for calculation.

---

## 5. Lottery Calculation & Audit Schema (Planned)

- **`draw_periods`**: Draw date (e.g., `2026-04-01`), winning numbers (when announced), status.
- **`rule_sets`**: Versioned lottery calculation rules (bet type aliases, split logic for combined types like `ท้าย+โต๊ดท้าย`, commission/discount %, payout multipliers, half-pay/restricted numbers `เลขอั้น`).
- **`sheets`**: Customer name, draw period, original scan path, OCR engine used, raw OCR JSON, verification status, grand total.
- **`sheet_entries`**: Sheet ID, column index, row index, active category, raw OCR number/price, verified number/price, cell crop coordinates.
- **`calculation_records`**: Immutable audit log storing `entry_id`, `rule_set_id`, `calculation_type`, `base_amount`, `discount_amount`, `net_cost`, `is_winner`, `payout_formula` (human-readable string, e.g., `"200 x 500 = 100,000"`), `payout_amount`, `calculated_at`.

---

## 6. Implementation Roadmap

- [x] **Phase 0:** Requirement analysis, sample sheet inspection, architecture design, and governance docs (`MAIN.md`, `RULES.md`, `LOG.md`). *(Neon Medium)*
- [x] **Phase 1:** Confirm lottery calculation rules (standard Thai rules + editable defaults), 100% Local Offline OCR (Option B), Windows LAN setup, and Interactive Zone-Mapping UX. *(Neon Medium)*
- [x] **Phase 2:** Scaffold Windows-ready backend (FastAPI + SQLite + OpenCV deskew/grid/zone slicer + Local OCR engines `RapidOCR` & `Ollama qwen2.5vl:3b` + Scanner Hot-Folder watcher + Standard Thai Lottery Calculation Engine + `start_server.bat` + Wake-on-LAN `wake_desktop.bat` / `install_autostart.bat`). *(Helium High — Reviewed & Approved by Neon Medium)*
- [x] **Phase 3:** Build lightweight Vanilla HTML/JS Notebook UI (Inbox queue + Interactive Canvas Zone-Mapper with Grid-Snap & Freehand Box + Side-by-Side Verification table with checksums & keyboard shortcuts + Calculation/Winning Checker & CSV/Excel export). *(Helium High — Reviewed & Approved by Neon Medium)*
- [x] **Phase 4:** End-to-end testing with sample sheet, code review, and memory profiling for 4 GB RAM Notebook. *(Neon Medium — 13/13 pytest + real-sheet E2E verified)*

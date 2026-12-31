# Lotto Sheet OCR & Calculation System

100% Local Offline Windows LAN application for scanning handwritten Thai lottery sheets, interactively mapping bet-type zones (including mid-column splits and non-standard layouts), running local OCR on a Desktop PC (GTX 1650 4 GB VRAM), verifying entries with 3-level checksums on a lightweight 4 GB RAM Notebook browser, and recording immutable calculation audit logs.

---

## Quick Start (Windows Desktop PC — Server Host)

1. Double-click **`scripts\start_server.bat`**. On first launch (and every startup), it automatically runs `scripts\update_and_start.ps1` to:
   - Check and auto-install missing **Git** and **Python 3.12** (prefers `3.11`/`3.12`) via Windows `winget`.
   - Safely check GitHub (`origin/main`) for updates using a quick 2-second connectivity check — **100% offline-safe** (if there is no internet or GitHub is unreachable, it skips immediately and starts locally; if you have uncommitted local changes, it warns and never overwrites them).
   - Create `.venv`, verify core packages (`fastapi`, `uvicorn`, `cv2`, `openpyxl`, `rapidocr_onnxruntime`), and install/sync `requirements.txt` whenever the file's SHA256 hash changes or any core module is missing.
   - Launch the FastAPI server and print the **Local URL**, **Notebook URL** (e.g., `http://192.168.1.50:8000`), **API Docs URL**, and **Inbox Folder** (`data\inbox\`).
2. *(One-time, as Administrator)* Allow LAN traffic through Windows Firewall:
   ```cmd
   scripts\setup_firewall.bat
   ```
3. *(Optional, for messy handwriting on GTX 1650 4 GB VRAM)* Double-click **`scripts\install_ollama_gpu.bat`** to auto-install [Ollama for Windows](https://ollama.com/) via `winget` and pull `qwen2.5vl:3b` (~2.4 GB VRAM).
4. *(Optional)* Configure your printer/scanner software to save scanned sheets (300 DPI JPG/PNG) directly into `data\inbox\` for automatic import.

### Launcher Options (`scripts\start_server.bat` / `scripts\update_and_start.ps1`)
- `-SkipUpdate` — skip checking GitHub (`origin/main`) for updates.
- `-CheckOnly` — run prerequisite, update, and `.venv` dependency checks without starting the server.
- `-InstallOllama` — install Ollama via `winget` (if missing) and pull `qwen2.5vl:3b`.

---

## Quick Start (Windows Notebook — 4 GB RAM Client)

1. Open Chrome or Edge and visit the Desktop PC's LAN URL (e.g., `http://192.168.1.50:8000`).
2. *(Optional Wake-on-LAN)* Copy `scripts\wake_desktop.bat` and `scripts\wake_desktop.ps1` to your Notebook, edit your Desktop PC's MAC address and LAN IP in `wake_desktop.bat`, and see `WAKE_ON_LAN.md` for one-time BIOS + Device Manager setup. Run `scripts\install_autostart.bat` on the Desktop so the server launches automatically when woken.

---

## Project Documentation (English)

- `MAIN.md` — System architecture, hardware allocation, and roadmap.
- `RULES.md` — Engineering constraints, accuracy invariants, and model delegation rules.
- `LOG.md` — Chronological development and audit log.
- `WAKE_ON_LAN.md` — Step-by-step Wake-on-LAN setup guide for Windows.

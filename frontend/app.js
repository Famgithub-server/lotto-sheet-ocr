/**
 * Lotto Sheet OCR & Calculation System — Lightweight Notebook Web UI
 * Pure Vanilla JavaScript (zero bundler, zero framework, <150 MB RAM footprint).
 */
(function () {
  "use strict";

  const CATEGORY_ORDER = [
    "ท้ายที่ 1",
    "โต๊ดท้าย",
    "ท้าย+โต๊ดท้าย",
    "บน",
    "ล่าง",
  ];

  const CATEGORY_HOTKEYS = {
    "1": "ท้ายที่ 1",
    "2": "โต๊ดท้าย",
    "3": "ท้าย+โต๊ดท้าย",
    "4": "บน",
    "5": "ล่าง",
  };

  const ISSUE_LABELS = {
    MISSING_NUMBER: "ไม่พบเลข",
    MISSING_PRICE: "ไม่พบราคา",
    MISSING_OR_INVALID_PRICE: "ราคาไม่ถูกต้อง",
    NON_POSITIVE_PRICE: "ราคาต้อง > 0",
    INVALID_PRICE: "ราคาผิดรูปแบบ",
    NON_DIGIT_NUMBER: "มีตัวอักษรปน",
    UNKNOWN_CATEGORY: "ไม่รู้จักประเภท",
  };

  // Application State
  const state = {
    activeTab: "inbox",
    systemInfo: null,
    draws: [],
    ruleSets: [],
    sheets: [],
    activeSheetId: null,
    activeSheet: null,
    activeZones: [],
    activeEntries: [],
    activeChecksums: null,
    activeRuleSet: null,
    activeCalculations: [],
    activeCalcSummary: null,
    entriesDirty: false,
    dirtyEntryKeys: new Set(),
    lastErrorCursor: -1,
    selectedDrawId: null,
    selectedDrawDetail: null,
    selectedDrawSummary: null,
    selectedDrawExposure: null,
    selectedRuleId: null,
    mapper: null,
    selectedZoneIndex: -1,
    uploadFile: null,
    justCalculated: false,
    isCalculating: false,
    lastOfflineToastAt: 0,
    ocrPollTimer: null,
    ocrGpuCheckTimer: null,
    activeOcrSheetId: null,
    kpiAnimRafId: null,
  };

  const OCR_ENGINE_LABELS = {
    rapidocr: "RapidOCR (แนะนำ — เร็วสุด ~2–5 วิ/แผ่น)",
    hybrid: "Hybrid: RapidOCR + Ollama เฉพาะช่องไม่ชัวร์ (แนะนำ — แม่น+ไว)",
    ollama: "Ollama qwen2.5vl:3b (ช้าบนการ์ดจอ 4GB — แนะนำใช้เฉพาะอ่านซ้ำ 1 โซน)",
    mock: "mock (โหมดทดสอบ)",
  };

  const OLLAMA_MODEL_LABELS = {
    "granite3.2-vision:2b": "granite3.2-vision:2b (2.4GB — แนะนำ 100% GPU GTX 1650)",
    "qwen2.5vl:3b": "qwen2.5vl:3b (3.2GB — แม่นสูง แต่อาจแชร์ RAM)",
  };

  function isOllamaEngine(engineName) {
    return engineName === "hybrid" || engineName === "ollama";
  }

  function updateOllamaModelVisibility() {
    const wrap = $("mapper-ollama-model-wrap");
    const sel = $("mapper-ocr-engine");
    if (!wrap || !sel) return;
    wrap.classList.toggle("hidden", !isOllamaEngine(sel.value));
  }

  function getSelectedOllamaModel(engineName) {
    if (!isOllamaEngine(engineName)) return null;
    const modelSel = $("mapper-ollama-model");
    if (!modelSel || !modelSel.value) return null;
    return modelSel.value.trim() || null;
  }

  function populateOllamaModelSelect(installedModels, recommendedModels) {
    const modelSel = $("mapper-ollama-model");
    if (!modelSel) return;
    const installed = Array.isArray(installedModels) ? installedModels.filter(Boolean) : [];
    const recommended = Array.isArray(recommendedModels) && recommendedModels.length
      ? recommendedModels
      : ["granite3.2-vision:2b", "qwen2.5vl:3b"];

    const installedSet = new Set(installed);
    const seen = new Set();
    const orderedModels = [];
    for (const m of recommended) {
      if (!seen.has(m)) {
        seen.add(m);
        orderedModels.push(m);
      }
    }
    for (const m of installed) {
      if (!seen.has(m)) {
        seen.add(m);
        orderedModels.push(m);
      }
    }

    const isInstalled = (name) =>
      installedSet.has(name) ||
      (name.includes(":") ? false : installed.some((m) => m.startsWith(`${name}:`)));

    let preferred = "granite3.2-vision:2b";
    if (isInstalled("granite3.2-vision:2b")) {
      preferred = "granite3.2-vision:2b";
    } else if (isInstalled("qwen2.5vl:3b")) {
      preferred = "qwen2.5vl:3b";
    } else if (!orderedModels.includes(preferred) && orderedModels.length) {
      preferred = orderedModels[0];
    }

    modelSel.innerHTML = orderedModels
      .map((name) => {
        const label = OLLAMA_MODEL_LABELS[name] || name;
        const statusTag = isInstalled(name) ? "[ติดตั้งแล้ว]" : "[ยังไม่ได้โหลด]";
        const selectedAttr = name === preferred ? "selected" : "";
        return `<option value="${esc(name)}" ${selectedAttr}>${esc(label)} ${statusTag}</option>`;
      })
      .join("");
  }

  // -------------------------------------------------------------------------
  // Helpers: DOM, Escaping, Formatting, Toast, API
  // -------------------------------------------------------------------------
  const $ = (id) => document.getElementById(id);

  function esc(val) {
    if (val === null || val === undefined) return "";
    return String(val)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function catColor(category) {
    return (window.getCategoryColor && window.getCategoryColor(category)) || "#475569";
  }

  function formatIssue(issue) {
    if (!issue) return "";
    if (issue.startsWith("DIGIT_LENGTH_MISMATCH:")) {
      const m = issue.match(/expected_(\d+)_got_(\d+)/);
      if (m) return `ต้องมี ${m[1]} หลัก (ได้ ${m[2]})`;
    }
    const base = issue.split(":")[0];
    return ISSUE_LABELS[base] || issue;
  }

  // Exact decimal-safe formatting using string manipulation (no binary float math)
  function fmtNumberStr(val) {
    if (val === null || val === undefined || val === "") return "-";
    const s = String(val).replace(/,/g, "").trim();
    if (!s || !/^-?\d+(\.\d+)?$/.test(s)) return s;
    const neg = s.startsWith("-");
    const unsigned = neg ? s.slice(1) : s;
    const parts = unsigned.split(".");
    const intPart = parts[0].replace(/^0+(?=\d)/, "").replace(/\B(?=(\d{3})+(?!\d))/g, ",");
    const fracPart = parts[1] ? parts[1].replace(/0+$/, "") : "";
    return (neg ? "-" : "") + intPart + (fracPart ? "." + fracPart : "");
  }

  // Exact integer cents helper (scaled by 100) using BigInt to avoid float errors
  function toCents(val) {
    if (val === null || val === undefined || val === "") return 0n;
    const s = String(val).replace(/,/g, "").trim();
    if (!/^-?\d+(\.\d+)?$/.test(s)) return 0n;
    const neg = s.startsWith("-");
    const unsigned = neg ? s.slice(1) : s;
    const [intS, fracRaw = ""] = unsigned.split(".");
    const fracS = (fracRaw + "00").slice(0, 2);
    const cents = BigInt(intS || "0") * 100n + BigInt(fracS);
    return neg ? -cents : cents;
  }

  function centsToStr(cents) {
    const neg = cents < 0n;
    const abs = neg ? -cents : cents;
    const intP = (abs / 100n).toString();
    const fracP = (abs % 100n).toString().padStart(2, "0");
    return (neg ? "-" : "") + intP + (fracP === "00" ? "" : "." + fracP.replace(/0+$/, ""));
  }

  function fmtDateTime(iso) {
    if (!iso) return "-";
    try {
      const d = new Date(iso);
      if (isNaN(d.getTime())) return iso;
      return d.toLocaleString("th-TH", {
        day: "2-digit",
        month: "2-digit",
        year: "2-digit",
        hour: "2-digit",
        minute: "2-digit",
      });
    } catch (_e) {
      return iso;
    }
  }

  function showToast(message, type = "info", duration = 3800) {
    const box = $("toast-container");
    const el = document.createElement("div");
    el.className = `toast toast-${type}`;
    el.textContent = message;
    box.appendChild(el);
    setTimeout(() => {
      el.remove();
    }, duration);
  }

  const OFFLINE_MSG =
    "เชื่อมต่อเครื่อง Desktop ไม่ได้ — กรุณาเปิดคอม/เซิร์ฟเวอร์ หรือดับเบิลคลิก wake_desktop.bat บน Notebook";

  function notifyDesktopOffline() {
    const now = Date.now();
    if (now - state.lastOfflineToastAt > 5000) {
      state.lastOfflineToastAt = now;
      showToast(OFFLINE_MSG, "err", 7000);
    }
  }

  async function apiFetch(url, options = {}) {
    const headers = Object.assign({}, options.headers || {});
    if (options.body && !(options.body instanceof FormData) && !headers["Content-Type"]) {
      headers["Content-Type"] = "application/json";
    }
    let resp;
    try {
      resp = await fetch(url, Object.assign({}, options, { headers }));
    } catch (_networkErr) {
      notifyDesktopOffline();
      const err = new Error(OFFLINE_MSG);
      err.isNetworkError = true;
      throw err;
    }
    let data = null;
    const ct = resp.headers.get("content-type") || "";
    if (ct.includes("application/json")) {
      data = await resp.json();
    } else {
      data = await resp.text();
    }
    if (!resp.ok) {
      const err = new Error(
        (data && data.detail && (typeof data.detail === "string" ? data.detail : data.detail.message)) ||
          `HTTP ${resp.status}`
      );
      err.status = resp.status;
      err.data = data;
      throw err;
    }
    return data;
  }

  function categoryOptionsHtml(selected) {
    const list = state.activeRuleSet && state.activeRuleSet.rules
      ? Object.keys(state.activeRuleSet.rules)
      : CATEGORY_ORDER;
    return list
      .map((cat) => `<option value="${esc(cat)}" ${cat === selected ? "selected" : ""}>${esc(cat)}</option>`)
      .join("");
  }

  function drawOptionsHtml(selectedId, placeholder = "-- ยังไม่ระบุงวด --") {
    let html = `<option value="">${esc(placeholder)}</option>`;
    for (const d of state.draws) {
      const label = d.label ? `${d.draw_date} (${d.label})` : d.draw_date;
      const sel = String(d.id) === String(selectedId ?? "") ? "selected" : "";
      html += `<option value="${d.id}" ${sel}>${esc(label)}</option>`;
    }
    return html;
  }

  // -------------------------------------------------------------------------
  // Navigation & System Info
  // -------------------------------------------------------------------------
  function switchTab(tabName) {
    state.activeTab = tabName;
    document.querySelectorAll(".tab-btn").forEach((btn) => {
      const isActive = btn.dataset.tab === tabName;
      btn.classList.toggle("active", isActive);
      btn.setAttribute("aria-selected", String(isActive));
    });
    document.querySelectorAll(".tab-panel").forEach((panel) => {
      panel.classList.toggle("active", panel.id === `tab-${tabName}`);
    });

    if (tabName === "mapper") {
      renderMapperVisibility();
      if (state.mapper && state.activeSheet) {
        setTimeout(() => state.mapper.fitToContainer(), 30);
      }
    } else if (tabName === "verify") {
      renderVerifyVisibility();
    } else if (tabName === "settings") {
      refreshDraws().then(() => renderSettingsTab());
      refreshRuleSets().then(() => renderRuleSetEditor());
    } else if (tabName === "inbox") {
      refreshSheets();
    }
  }

  function updateOllamaGpuBadge(rt) {
    const gpuPill = $("pill-ollama-gpu");
    if (!gpuPill) return;
    if (!rt || !rt.loaded) {
      gpuPill.classList.add("hidden");
      gpuPill.textContent = "GPU: -";
      gpuPill.className = "status-pill status-neutral hidden";
      gpuPill.title = "ยังไม่มีโมเดล Ollama โหลดอยู่ในหน่วยความจำ";
      return;
    }
    const model = rt.model || "ollama";
    const vramMb = Number(rt.vram_mb || 0);
    const ramMb = Number(rt.ram_mb || 0);
    if (rt.on_gpu && ramMb === 0) {
      gpuPill.textContent = `GPU 100%: ${vramMb} MB`;
      gpuPill.className = "status-pill status-ok";
    } else if (rt.on_gpu) {
      gpuPill.textContent = `GPU ${vramMb} / RAM ${ramMb} MB`;
      gpuPill.className = "status-pill status-warn";
    } else {
      gpuPill.textContent = `CPU only: ${ramMb} MB`;
      gpuPill.className = "status-pill status-err";
    }
    gpuPill.title = `โมเดลที่โหลดอยู่: ${model}\nVRAM: ${vramMb} MB | RAM: ${ramMb} MB`;
  }

  async function refreshOllamaGpuBadge() {
    if (!$("pill-ollama-gpu")) return;
    try {
      const info = await apiFetch("/api/system/info");
      if (info && info.ollama_runtime) {
        updateOllamaGpuBadge(info.ollama_runtime);
      }
    } catch (_err) {
      // Silently skip background badge refresh errors
    }
  }

  async function loadSystemInfo() {
    try {
      const info = await apiFetch("/api/system/info");
      state.systemInfo = info;

      const lanPill = $("pill-lan-url");
      if (lanPill) {
        lanPill.textContent = `LAN: ${info.lan_url}`;
        lanPill.className = "status-pill status-ok";
      }

      updateOllamaGpuBadge(info.ollama_runtime);

      const engines = info.ocr_engines || [];
      const avail = engines.filter((e) => e.available && e.name !== "mock");
      const ocrPill = $("pill-ocr-status");
      if (ocrPill) {
        if (avail.length > 0) {
          ocrPill.textContent = `OCR พร้อมใช้: ${avail.map((e) => e.name).join(", ")}`;
          ocrPill.className = "status-pill status-ok";
        } else {
          ocrPill.textContent = "OCR: เฉพาะโหมดทดสอบ (mock)";
          ocrPill.className = "status-pill status-warn";
        }
        ocrPill.title = engines.map((e) => `${e.name}: ${e.available ? "OK" : "OFF"} - ${e.message}`).join("\n");
      }

      // Populate OCR engine dropdown in Tab 2 with clear Thai speed/accuracy hints
      const sel = $("mapper-ocr-engine");
      const rapidObj = engines.find((e) => e.name === "rapidocr" && e.available);
      const preferred = rapidObj ? "rapidocr" : (info.default_ocr_engine || "rapidocr");
      sel.innerHTML = engines
        .map((e) => {
          const baseLabel = OCR_ENGINE_LABELS[e.name] || e.name;
          const statusTag = e.available ? "" : " — ไม่พร้อมใช้";
          const isSel = e.name === preferred ? "selected" : "";
          return `<option value="${esc(e.name)}" ${isSel}>${esc(baseLabel)}${statusTag}</option>`;
        })
        .join("");
      // Prefer first available engine if default is unavailable
      const defObj = engines.find((e) => e.name === preferred);
      if (defObj && !defObj.available) {
        const firstOk = engines.find((e) => e.available);
        if (firstOk) sel.value = firstOk.name;
      }
      populateOllamaModelSelect(info.ollama_models, info.recommended_ollama_models);
      updateOllamaModelVisibility();
    } catch (err) {
      const lanPill = $("pill-lan-url");
      if (lanPill) {
        lanPill.textContent = "LAN: ติดต่อเซิร์ฟเวอร์ไม่ได้";
        lanPill.className = "status-pill status-err";
      }
      const ocrPill = $("pill-ocr-status");
      if (ocrPill) {
        ocrPill.textContent = "OCR: ไม่ทราบสถานะ";
        ocrPill.className = "status-pill status-err";
      }
      if (!err.isNetworkError) {
        showToast(`ไม่สามารถโหลดข้อมูลระบบ: ${err.message}`, "err");
      }
    }
  }

  // -------------------------------------------------------------------------
  // Data Fetching
  // -------------------------------------------------------------------------
  async function refreshDraws() {
    try {
      state.draws = await apiFetch("/api/draws");
      const uploadSel = $("upload-draw-id");
      let uploadVal = uploadSel.value;
      // Auto-select the newest draw period in Tab 1 so users don't forget it on upload
      if (!uploadVal && state.draws.length) {
        uploadVal = String(state.draws[0].id);
      }
      uploadSel.innerHTML = drawOptionsHtml(uploadVal);
      $("mapper-draw-id").innerHTML = drawOptionsHtml(state.activeSheet?.draw_period_id, "-- ไม่ระบุ --");
      const inboxDrawSel = $("inbox-draw-filter");
      if (inboxDrawSel) {
        const prevInboxDraw = inboxDrawSel.value;
        inboxDrawSel.innerHTML = drawOptionsHtml(prevInboxDraw, "ทุกงวด");
        if (prevInboxDraw && !Array.from(inboxDrawSel.options).some((o) => o.value === prevInboxDraw)) {
          inboxDrawSel.value = "";
        }
      }
    } catch (err) {
      showToast(`โหลดรายชื่องวดไม่สำเร็จ: ${err.message}`, "err");
    }
  }

  async function refreshRuleSets() {
    try {
      state.ruleSets = await apiFetch("/api/rules");
      if (!state.selectedRuleId && state.ruleSets.length) {
        const def = state.ruleSets.find((r) => r.is_default) || state.ruleSets[0];
        state.selectedRuleId = def.id;
      }
    } catch (err) {
      showToast(`โหลดชุดกติกาไม่สำเร็จ: ${err.message}`, "err");
    }
  }

  async function refreshSheets() {
    try {
      const params = new URLSearchParams();
      const status = $("inbox-status-filter").value;
      if (status) params.set("status", status);
      const includeDeleted = Boolean($("inbox-include-deleted") && $("inbox-include-deleted").checked);
      if (includeDeleted) params.set("include_deleted", "true");
      const qs = params.toString() ? `?${params.toString()}` : "";
      state.sheets = await apiFetch(`/api/sheets${qs}`);
      renderSheetsTable();
      renderCopySourceDropdown();
    } catch (err) {
      showToast(`โหลดรายการแผ่นหวยไม่สำเร็จ: ${err.message}`, "err");
    }
  }

  async function openSheet(sheetId, targetTab = "mapper") {
    try {
      const detail = await apiFetch(`/api/sheets/${sheetId}`);
      state.activeSheetId = detail.sheet.id;
      state.activeSheet = detail.sheet;
      state.activeZones = detail.zones || [];
      state.activeEntries = detail.entries || [];
      state.activeChecksums = detail.checksums || null;
      state.activeRuleSet = detail.rule_set || null;
      state.activeCalculations = detail.latest_calculations || [];
      state.activeCalcSummary = null;
      state.entriesDirty = false;
      state.dirtyEntryKeys.clear();
      state.lastErrorCursor = -1;
      state.selectedZoneIndex = state.activeZones.length ? 0 : -1;

      await populateMapperSheet();
      renderVerifyTab();
      renderCopySourceDropdown();
      switchTab(targetTab);
    } catch (err) {
      showToast(`เปิดแผ่นหวย #${sheetId} ไม่สำเร็จ: ${err.message}`, "err");
    }
  }

  // -------------------------------------------------------------------------
  // TAB 1: INBOX & UPLOAD
  // -------------------------------------------------------------------------
  function renderSheetsTable() {
    const tbody = $("sheets-tbody");
    const drawFilterEl = $("inbox-draw-filter");
    const searchEl = $("inbox-search-input");
    const drawFilter = drawFilterEl ? drawFilterEl.value : "";
    const query = searchEl ? searchEl.value.trim().toLowerCase() : "";

    const filtered = state.sheets.filter((s) => {
      if (drawFilter && String(s.draw_period_id ?? "") !== drawFilter) {
        return false;
      }
      if (query) {
        const idStr = `#${s.id}`;
        const custStr = String(s.customer_name || "").toLowerCase();
        const fileStr = String(s.original_filename || "").toLowerCase();
        if (
          !idStr.includes(query) &&
          !String(s.id).includes(query) &&
          !custStr.includes(query) &&
          !fileStr.includes(query)
        ) {
          return false;
        }
      }
      return true;
    });

    const isFiltered = Boolean(drawFilter || query);
    $("sheets-count").textContent = isFiltered
      ? `${filtered.length}/${state.sheets.length}`
      : String(state.sheets.length);

    if (!state.sheets.length) {
      tbody.innerHTML = '<tr><td colspan="8" class="empty-cell">ยังไม่มีแผ่นหวยในระบบ &mdash; อัปโหลดรูปหรือกดสแกนโฟลเดอร์ Inbox</td></tr>';
      return;
    }

    if (!filtered.length) {
      tbody.innerHTML = '<tr><td colspan="8" class="empty-cell">ไม่พบแผ่นหวยที่ตรงกับเงื่อนไขการค้นหา</td></tr>';
      return;
    }

    tbody.innerHTML = filtered
      .map((s) => {
        const isDeleted = Boolean(s.deleted_at);
        const cust = s.customer_name ? esc(s.customer_name) : '<span class="muted-text">(ยังไม่ระบุ)</span>';
        const gt = s.grand_total !== null && s.grand_total !== undefined ? fmtNumberStr(s.grand_total) : "-";
        const deletedBadge = isDeleted ? ' <span class="status-badge status-DELETED">ถูกลบ</span>' : "";
        const actionBtns = isDeleted
          ? `<button type="button" class="btn btn-success btn-xs" data-restore-sheet="${s.id}">กู้คืน</button>`
          : `<button type="button" class="btn btn-secondary btn-xs" data-open-sheet="${s.id}" data-open-tab="mapper">เปิดลากโซน</button>
             <button type="button" class="btn btn-primary btn-xs" data-open-sheet="${s.id}" data-open-tab="verify">เปิดตรวจทาน</button>
             <button type="button" class="btn btn-danger-outline btn-xs" data-delete-sheet="${s.id}">ลบ</button>`;
        return `
          <tr class="${isDeleted ? "row-deleted" : ""}">
            <td><span class="sheet-id-tag">#${s.id}</span></td>
            <td><strong>${cust}</strong></td>
            <td class="muted-text">${esc(s.original_filename)}</td>
            <td><span class="status-badge status-${esc(s.status)}">${esc(s.status)}</span>${deletedBadge}</td>
            <td class="num"><strong>${gt}</strong></td>
            <td class="muted-text">${esc(s.ocr_engine || "-")}</td>
            <td class="muted-text">${esc(fmtDateTime(s.created_at))}</td>
            <td class="actions-col">${actionBtns}</td>
          </tr>
        `;
      })
      .join("");
  }

  function initInboxEvents() {
    const dropzone = $("upload-dropzone");
    const fileInput = $("upload-file-input");
    const label = $("dropzone-label");

    function setSelectedFile(file) {
      state.uploadFile = file || null;
      if (file) {
        label.innerHTML = `เลือกไฟล์แล้ว: <strong>${esc(file.name)}</strong> (${Math.round(file.size / 1024)} KB)`;
      } else {
        label.innerHTML = "<strong>คลิกเลือกไฟล์รูป</strong> หรือลากรูปแผ่นหวยมาวางที่นี่";
      }
    }

    fileInput.addEventListener("change", () => {
      setSelectedFile(fileInput.files && fileInput.files[0]);
    });

    ["dragenter", "dragover"].forEach((ev) => {
      dropzone.addEventListener(ev, (e) => {
        e.preventDefault();
        dropzone.classList.add("dragover");
      });
    });
    ["dragleave", "drop"].forEach((ev) => {
      dropzone.addEventListener(ev, (e) => {
        e.preventDefault();
        dropzone.classList.remove("dragover");
      });
    });
    dropzone.addEventListener("drop", (e) => {
      const f = e.dataTransfer && e.dataTransfer.files && e.dataTransfer.files[0];
      if (f) {
        fileInput.value = "";
        setSelectedFile(f);
      }
    });

    $("upload-form").addEventListener("submit", async (e) => {
      e.preventDefault();
      const file = state.uploadFile || (fileInput.files && fileInput.files[0]);
      if (!file) {
        showToast("กรุณาเลือกไฟล์รูปแผ่นหวยก่อนอัปโหลด", "warn");
        return;
      }

      const fd = new FormData();
      fd.append("file", file);
      const cust = $("upload-customer").value.trim();
      if (cust) fd.append("customer_name", cust);
      const drawId = $("upload-draw-id").value;
      if (drawId) fd.append("draw_period_id", drawId);
      const gt = $("upload-grand-total").value.trim();
      if (gt !== "") fd.append("grand_total", gt);

      const btn = $("btn-upload-submit");
      btn.disabled = true;
      btn.textContent = "กำลังอัปโหลด...";
      try {
        const created = await apiFetch("/api/sheets/upload", { method: "POST", body: fd });
        showToast(`อัปโหลดแผ่นหวย #${created.id} สำเร็จ`, "ok");
        const prevDrawId = $("upload-draw-id").value;
        $("upload-form").reset();
        if (prevDrawId) {
          $("upload-draw-id").value = prevDrawId;
        } else if (state.draws.length) {
          $("upload-draw-id").value = String(state.draws[0].id);
        }
        setSelectedFile(null);
        await refreshSheets();
        await openSheet(created.id, "mapper");
      } catch (err) {
        showToast(`อัปโหลดไม่สำเร็จ: ${err.message}`, "err");
      } finally {
        btn.disabled = false;
        btn.textContent = "อัปโหลดแผ่นหวย";
      }
    });

    const scanHwBtn = $("btn-scan-hardware");
    if (scanHwBtn) {
      scanHwBtn.addEventListener("click", async () => {
        const origHtml = scanHwBtn.innerHTML;
        scanHwBtn.disabled = true;
        scanHwBtn.innerHTML = '<span class="btn-spinner" aria-hidden="true"></span><span>กำลังสแกนจากเครื่องปริ้น...</span>';

        const cust = $("upload-customer").value.trim();
        const drawIdRaw = $("upload-draw-id").value;
        const gtRaw = $("upload-grand-total").value.trim();
        const payload = {
          customer_name: cust,
          draw_period_id: drawIdRaw ? Number(drawIdRaw) : null,
          grand_total: gtRaw !== "" ? parseInt(gtRaw, 10) : null,
          dpi: 300,
          color_mode: "Grayscale",
        };
        if (gtRaw !== "" && (Number.isNaN(payload.grand_total) || payload.grand_total < 0)) {
          payload.grand_total = null;
        }

        try {
          const created = await apiFetch("/api/scanner/scan", {
            method: "POST",
            body: JSON.stringify(payload),
          });
          showToast(`สแกนแผ่นหวย #${created.id} สำเร็จ — กำลังเปิดหน้าลากโซน`, "ok", 4000);
          $("upload-customer").value = "";
          $("upload-grand-total").value = "";
          await refreshSheets();
          await openSheet(created.id, "mapper");
        } catch (err) {
          if (!err.isNetworkError) {
            showToast(`สแกนจากเครื่องปริ้นไม่สำเร็จ: ${err.message}`, "err", 6500);
          }
        } finally {
          scanHwBtn.disabled = false;
          scanHwBtn.innerHTML = origHtml;
        }
      });
    }

    $("btn-scan-inbox").addEventListener("click", async () => {
      const btn = $("btn-scan-inbox");
      btn.disabled = true;
      btn.textContent = "กำลังสแกน...";
      try {
        const res = await apiFetch("/api/inbox/scan", { method: "POST" });
        if (res.imported_count > 0) {
          showToast(`นำเข้าแผ่นหวยใหม่จาก Inbox จำนวน ${res.imported_count} แผ่น`, "ok");
        } else {
          showToast("ไม่พบไฟล์รูปใหม่ในโฟลเดอร์ data/inbox/", "info");
        }
        await refreshSheets();
      } catch (err) {
        showToast(`สแกน Inbox ไม่สำเร็จ: ${err.message}`, "err");
      } finally {
        btn.disabled = false;
        btn.textContent = "สแกนโฟลเดอร์ Inbox";
      }
    });

    $("inbox-status-filter").addEventListener("change", refreshSheets);
    $("inbox-include-deleted").addEventListener("change", refreshSheets);
    const inboxDrawFilter = $("inbox-draw-filter");
    if (inboxDrawFilter) {
      inboxDrawFilter.addEventListener("change", renderSheetsTable);
    }
    const inboxSearchInput = $("inbox-search-input");
    if (inboxSearchInput) {
      inboxSearchInput.addEventListener("input", renderSheetsTable);
    }
    $("btn-refresh-sheets").addEventListener("click", refreshSheets);

    $("sheets-tbody").addEventListener("click", async (e) => {
      const delBtn = e.target.closest("[data-delete-sheet]");
      if (delBtn) {
        const sid = Number(delBtn.dataset.deleteSheet);
        const sObj = state.sheets.find((s) => s.id === sid);
        const label = sObj ? `#${sid} (${sObj.customer_name || sObj.original_filename})` : `#${sid}`;
        if (!confirm(`ต้องการลบแผ่นหวย ${label} หรือไม่?\n(ข้อมูลจะถูกซ่อนและบันทึกไว้ในประวัติ Log สามารถกู้คืนได้)`)) return;
        try {
          await apiFetch(`/api/sheets/${sid}`, { method: "DELETE" });
          if (state.activeSheetId === sid) {
            state.activeSheetId = null;
            state.activeSheet = null;
            state.activeZones = [];
            state.activeEntries = [];
            state.activeChecksums = null;
            state.activeCalculations = [];
            state.activeCalcSummary = null;
            state.entriesDirty = false;
            state.dirtyEntryKeys.clear();
            renderMapperVisibility();
            renderVerifyVisibility();
          }
          await refreshSheets();
          showToast(`ลบแผ่นหวย ${label} แล้ว (สามารถกู้คืนได้)`, "ok");
        } catch (err) {
          showToast(`ลบแผ่นหวยไม่สำเร็จ: ${err.message}`, "err");
        }
        return;
      }

      const restoreBtn = e.target.closest("[data-restore-sheet]");
      if (restoreBtn) {
        const sid = Number(restoreBtn.dataset.restoreSheet);
        try {
          await apiFetch(`/api/sheets/${sid}/restore`, { method: "POST" });
          await refreshSheets();
          showToast(`กู้คืนแผ่นหวย #${sid} เรียบร้อยแล้ว`, "ok");
        } catch (err) {
          showToast(`กู้คืนแผ่นหวยไม่สำเร็จ: ${err.message}`, "err");
        }
        return;
      }

      const btn = e.target.closest("[data-open-sheet]");
      if (!btn) return;
      openSheet(Number(btn.dataset.openSheet), btn.dataset.openTab || "mapper");
    });
  }

  // -------------------------------------------------------------------------
  // TAB 2: INTERACTIVE CANVAS ZONE-MAPPER
  // -------------------------------------------------------------------------
  function renderMapperVisibility() {
    const hasSheet = Boolean(state.activeSheet);
    $("mapper-empty-state").classList.toggle("hidden", hasSheet);
    $("mapper-workspace").classList.toggle("hidden", !hasSheet);
  }

  async function populateMapperSheet() {
    renderMapperVisibility();
    if (!state.activeSheet) return;

    const s = state.activeSheet;
    $("mapper-sheet-badge").textContent = `#${s.id}`;
    $("mapper-sheet-filename").textContent = s.original_filename || "";
    $("mapper-customer").value = s.customer_name || "";
    $("mapper-draw-id").innerHTML = drawOptionsHtml(s.draw_period_id, "-- ไม่ระบุ --");
    $("mapper-grand-total").value = s.grand_total !== null && s.grand_total !== undefined ? s.grand_total : "";
    $("grid-status-text").textContent = "";

    if (!state.mapper) {
      state.mapper = new window.ZoneMapperCanvas($("zone-canvas"), {
        onChange: (zones, selIdx) => {
          state.activeZones = zones;
          state.selectedZoneIndex = selIdx;
          renderZonesList();
        },
        onSelect: (selIdx) => {
          state.selectedZoneIndex = selIdx;
          renderZonesList();
        },
      });
    }

    state.mapper.setGridData(null);
    state.mapper.setZones(state.activeZones, state.selectedZoneIndex);
    renderZonesList();

    if (s.preview_url) {
      try {
        await state.mapper.loadImage(s.preview_url);
      } catch (err) {
        showToast(`โหลดภาพตัวอย่างไม่สำเร็จ: ${err.message}`, "err");
      }
    }
  }

  function renderCopySourceDropdown() {
    const sel = $("copy-source-sheet");
    const others = state.sheets.filter((s) => s.id !== state.activeSheetId && !s.deleted_at);
    sel.innerHTML =
      '<option value="">-- เลือกแผ่นต้นแบบ --</option>' +
      others
        .map((s) => `<option value="${s.id}">#${s.id} ${esc(s.customer_name || s.original_filename)}</option>`)
        .join("");
  }

  function renderZonesList() {
    const container = $("zones-list");
    const zones = state.activeZones || [];
    $("zones-count").textContent = String(zones.length);

    if (!zones.length) {
      container.innerHTML = '<div class="empty-cell">ยังไม่มีโซน &mdash; ลากกรอบบนรูปด้านซ้าย</div>';
      return;
    }

    container.innerHTML = zones
      .map((z, idx) => {
        const color = catColor(z.category);
        const selClass = idx === state.selectedZoneIndex ? "selected" : "";
        const subVal = z.expected_subtotal !== null && z.expected_subtotal !== undefined ? z.expected_subtotal : "";
        const hintVal = z.row_count_hint !== null && z.row_count_hint !== undefined ? z.row_count_hint : "";
        return `
          <div class="zone-item ${selClass}" data-zone-idx="${idx}" style="--zone-color:${color}">
            <div class="zone-item-top">
              <span class="zone-item-idx">#${idx + 1} ${esc(z.mode === "GRID_SNAP" ? "[Grid]" : "[Box]")}</span>
              <button type="button" class="btn btn-danger-outline btn-xs" data-delete-zone="${idx}">ลบ</button>
            </div>
            <div class="zone-item-grid">
              <label>
                ประเภท
                <select data-zfield="category" data-zidx="${idx}">
                  ${categoryOptionsHtml(z.category)}
                </select>
              </label>
              <label>
                ชื่อโซน
                <input type="text" data-zfield="label" data-zidx="${idx}" value="${esc(z.label || `โซน ${idx + 1}`)}">
              </label>
              <label>
                รวมท้ายคอลัมน์
                <input type="number" min="0" step="1" data-zfield="expected_subtotal" data-zidx="${idx}" value="${esc(subVal)}" placeholder="เช่น 1700">
              </label>
              <label>
                จำนวนแถว (ถ้าทราบ)
                <input type="number" min="1" step="1" data-zfield="row_count_hint" data-zidx="${idx}" value="${esc(hintVal)}" placeholder="อัตโนมัติ">
              </label>
            </div>
          </div>
        `;
      })
      .join("");
  }

  function setBrushCategory(category) {
    document.querySelectorAll(".brush-btn").forEach((b) => {
      b.classList.toggle("active", b.dataset.category === category);
    });
    if (state.mapper) {
      state.mapper.setActiveCategory(category);
    }
  }

  function setDrawMode(mode) {
    document.querySelectorAll("[data-draw-mode]").forEach((b) => {
      b.classList.toggle("active", b.dataset.drawMode === mode);
    });
    if (state.mapper) {
      state.mapper.setDrawMode(mode);
    }
    $("mapper-mode-hint").textContent =
      mode === "GRID_SNAP"
        ? "โหมดจับเส้นตาราง: ลากคลุมคู่คอลัมน์และช่วงแถวที่ต้องการ (แบ่งครึ่งบน/ล่างได้) ระบบจะดูดเข้าเส้นตารางให้เอง"
        : "โหมดลากกรอบอิสระ: ลากเมาส์ครอบคู่ [เลข | ราคา] • ลากเส้นแบ่งกลางเพื่อปรับสัดส่วน • กด Delete ลบกรอบที่เลือก";
  }

  function buildZonesPayload() {
    return (state.activeZones || []).map((z, idx) => ({
      zone_order: idx,
      label: (z.label || `โซน ${idx + 1}`).trim(),
      category: z.category,
      x: Number(z.x),
      y: Number(z.y),
      w: Number(z.w),
      h: Number(z.h),
      split_ratio: Number(z.split_ratio || 0.55),
      expected_subtotal:
        z.expected_subtotal !== null && z.expected_subtotal !== undefined && z.expected_subtotal !== ""
          ? parseInt(String(z.expected_subtotal), 10)
          : null,
      row_count_hint:
        z.row_count_hint !== null && z.row_count_hint !== undefined && z.row_count_hint !== ""
          ? parseInt(String(z.row_count_hint), 10)
          : null,
      mode: z.mode || "FREEHAND",
    }));
  }

  async function saveSheetMetadataFromMapper() {
    if (!state.activeSheetId) return;
    const gtRaw = $("mapper-grand-total").value.trim();
    const drawRaw = $("mapper-draw-id").value;
    const payload = {
      customer_name: $("mapper-customer").value.trim(),
      draw_period_id: drawRaw ? Number(drawRaw) : null,
      grand_total: gtRaw !== "" ? parseInt(gtRaw, 10) : null,
    };
    const updated = await apiFetch(`/api/sheets/${state.activeSheetId}`, {
      method: "PATCH",
      body: JSON.stringify(payload),
    });
    state.activeSheet = updated;
    await refreshSheets();
    return updated;
  }

  async function saveZonesToBackend() {
    if (!state.activeSheetId) return null;
    await saveSheetMetadataFromMapper();
    const res = await apiFetch(`/api/sheets/${state.activeSheetId}/zones`, {
      method: "POST",
      body: JSON.stringify({ zones: buildZonesPayload() }),
    });
    state.activeZones = res.zones || [];
    if (state.mapper) state.mapper.setZones(state.activeZones, state.selectedZoneIndex);
    renderZonesList();
    return res;
  }

  function initMapperEvents() {
    // Category Brush Palette
    $("brush-palette").addEventListener("click", (e) => {
      const btn = e.target.closest(".brush-btn");
      if (btn) setBrushCategory(btn.dataset.category);
    });

    // Draw Mode toggle
    $("btn-mode-freehand").addEventListener("click", () => setDrawMode("FREEHAND"));
    $("btn-mode-grid").addEventListener("click", async () => {
      setDrawMode("GRID_SNAP");
      if (state.activeSheetId && state.mapper && !state.mapper.gridData) {
        await detectAndApplyGrid();
      }
    });

    // Auto-Grid button
    $("btn-detect-grid").addEventListener("click", detectAndApplyGrid);

    // P0-1: 1-Click Auto-Map All Columns
    const autoMapBtn = $("btn-auto-map-all");
    if (autoMapBtn) {
      autoMapBtn.addEventListener("click", autoMapAllColumns);
    }

    // Zoom control
    $("mapper-zoom").addEventListener("change", (e) => {
      if (state.mapper) state.mapper.setZoom(e.target.value);
    });

    // 90° sheet rotation controls
    async function rotateActiveSheet(angle) {
      if (!state.activeSheetId) {
        showToast("กรุณาเลือกแผ่นหวยก่อนหมุนภาพ", "warn");
        return;
      }
      const rotLeftBtn = $("btn-rotate-left");
      const rotRightBtn = $("btn-rotate-right");
      if (rotLeftBtn) rotLeftBtn.disabled = true;
      if (rotRightBtn) rotRightBtn.disabled = true;
      try {
        const updated = await apiFetch(`/api/sheets/${state.activeSheetId}/rotate`, {
          method: "POST",
          body: JSON.stringify({ angle }),
        });
        state.activeSheet = updated;
        if (state.mapper) {
          state.mapper.setGridData(null);
        }
        $("grid-status-text").textContent = "";
        if (updated.preview_url && state.mapper) {
          const basePreviewUrl = String(updated.preview_url).split("?")[0];
          await state.mapper.loadImage(`${basePreviewUrl}?t=${Date.now()}`);
        }
        showToast(
          angle === 270
            ? "หมุนภาพซ้าย 90° เรียบร้อยแล้ว (กรุณาตรวจจับตารางใหม่)"
            : "หมุนภาพขวา 90° เรียบร้อยแล้ว (กรุณาตรวจจับตารางใหม่)",
          "ok"
        );
        refreshSheets();
      } catch (err) {
        showToast(`หมุนภาพไม่สำเร็จ: ${err.message}`, "err");
      } finally {
        if (rotLeftBtn) rotLeftBtn.disabled = false;
        if (rotRightBtn) rotRightBtn.disabled = false;
      }
    }
    const rotLeftBtn = $("btn-rotate-left");
    if (rotLeftBtn) {
      rotLeftBtn.addEventListener("click", () => rotateActiveSheet(270));
    }
    const rotRightBtn = $("btn-rotate-right");
    if (rotRightBtn) {
      rotRightBtn.addEventListener("click", () => rotateActiveSheet(90));
    }

    // Save Metadata
    $("btn-mapper-save-meta").addEventListener("click", async () => {
      try {
        await saveSheetMetadataFromMapper();
        showToast("บันทึกข้อมูลหัวใบเรียบร้อยแล้ว", "ok");
      } catch (err) {
        showToast(`บันทึกหัวใบไม่สำเร็จ: ${err.message}`, "err");
      }
    });

    // Zones side list editing
    $("zones-list").addEventListener("click", (e) => {
      const delBtn = e.target.closest("[data-delete-zone]");
      if (delBtn) {
        e.stopPropagation();
        const idx = Number(delBtn.dataset.deleteZone);
        state.activeZones.splice(idx, 1);
        state.activeZones.forEach((z, i) => (z.zone_order = i));
        state.selectedZoneIndex = Math.min(idx, state.activeZones.length - 1);
        if (state.mapper) state.mapper.setZones(state.activeZones, state.selectedZoneIndex);
        renderZonesList();
        return;
      }
      const card = e.target.closest("[data-zone-idx]");
      if (card) {
        const idx = Number(card.dataset.zoneIdx);
        state.selectedZoneIndex = idx;
        if (state.mapper) state.mapper.setSelectedIndex(idx);
        document.querySelectorAll(".zone-item").forEach((el) => {
          el.classList.toggle("selected", Number(el.dataset.zoneIdx) === idx);
        });
      }
    });

    $("zones-list").addEventListener("input", (e) => {
      const field = e.target.dataset.zfield;
      if (!field) return;
      const idx = Number(e.target.dataset.zidx);
      const z = state.activeZones[idx];
      if (!z) return;
      if (field === "expected_subtotal" || field === "row_count_hint") {
        z[field] = e.target.value.trim() === "" ? null : parseInt(e.target.value, 10);
      } else {
        z[field] = e.target.value;
      }
      if (field === "category" && state.mapper) {
        state.mapper.setZones(state.activeZones, state.selectedZoneIndex);
        renderZonesList();
      }
    });

    $("zones-list").addEventListener("change", (e) => {
      if (e.target.dataset.zfield === "category" && state.mapper) {
        const idx = Number(e.target.dataset.zidx);
        if (state.activeZones[idx]) {
          state.activeZones[idx].category = e.target.value;
          state.mapper.setZones(state.activeZones, state.selectedZoneIndex);
          renderZonesList();
        }
      }
    });

    $("btn-clear-zones").addEventListener("click", () => {
      if (!state.activeZones.length) return;
      if (!confirm("ต้องการล้างกรอบโซนทั้งหมดบนแผ่นนี้หรือไม่?")) return;
      state.activeZones = [];
      state.selectedZoneIndex = -1;
      if (state.mapper) state.mapper.setZones([], -1);
      renderZonesList();
    });

    // Copy zones from another sheet
    $("btn-copy-zones").addEventListener("click", async () => {
      const srcId = $("copy-source-sheet").value;
      if (!srcId) {
        showToast("กรุณาเลือกแผ่นต้นแบบก่อนคัดลอก", "warn");
        return;
      }
      try {
        const res = await apiFetch(`/api/sheets/${state.activeSheetId}/zones/copy-from/${srcId}`, {
          method: "POST",
        });
        state.activeZones = res.zones || [];
        state.selectedZoneIndex = state.activeZones.length ? 0 : -1;
        if (state.mapper) state.mapper.setZones(state.activeZones, state.selectedZoneIndex);
        renderZonesList();
        showToast(`คัดลอก ${state.activeZones.length} โซนจากแผ่น #${srcId} สำเร็จ (กรุณากรอกยอดรวมท้ายคอลัมน์ใหม่)`, "ok");
      } catch (err) {
        showToast(`คัดลอกโซนไม่สำเร็จ: ${err.message}`, "err");
      }
    });

    // Save Zones
    $("btn-save-zones").addEventListener("click", async () => {
      const btn = $("btn-save-zones");
      btn.disabled = true;
      try {
        const res = await saveZonesToBackend();
        showToast(`บันทึกกรอบโซน ${res.zones.length} โซนเรียบร้อยแล้ว`, "ok");
      } catch (err) {
        showToast(`บันทึกกรอบไม่สำเร็จ: ${err.message}`, "err");
      } finally {
        btn.disabled = false;
      }
    });

    function stopOcrPolling() {
      if (state.ocrPollTimer) {
        clearInterval(state.ocrPollTimer);
        state.ocrPollTimer = null;
      }
      if (state.ocrGpuCheckTimer) {
        clearTimeout(state.ocrGpuCheckTimer);
        state.ocrGpuCheckTimer = null;
      }
    }

    function updateOcrProgressUI(status) {
      const card = $("ocr-progress-card");
      const zoneEl = $("ocr-progress-zone");
      const pctEl = $("ocr-progress-pct");
      const fillEl = $("ocr-progress-fill");
      const elapsedEl = $("ocr-progress-elapsed");
      const etaEl = $("ocr-progress-eta");
      const cancelBtn = $("btn-cancel-ocr");
      const isError = status.status === "error";
      card.classList.remove("hidden");
      card.classList.toggle("ocr-progress-error", isError);

      const doneZ = Number(status.done_zones || 0);
      const totalZ = Number(status.total_zones || 0);
      const curZ = Math.min(totalZ, doneZ + (status.status === "running" ? 1 : 0));
      const pct = Math.max(0, Math.min(100, Number(status.percent || 0)));
      const label = status.current_zone_label ? ` (${status.current_zone_label})` : "";

      if (isError) {
        zoneEl.textContent = "เกิดข้อผิดพลาดในการอ่านเลข";
      } else if (status.status === "done") {
        zoneEl.textContent = `อ่านครบ ${totalZ}/${totalZ} โซนเรียบร้อยแล้ว!`;
      } else if (status.status === "cancelled") {
        zoneEl.textContent = "ยกเลิกการอ่านเลขแล้ว";
      } else if (status.cancel_requested) {
        zoneEl.textContent = "กำลังยกเลิกหลังจบโซนปัจจุบัน...";
      } else if (totalZ > 0) {
        zoneEl.textContent = `กำลังอ่านโซน ${curZ}/${totalZ}${label}`;
      } else {
        zoneEl.textContent = "กำลังเริ่มอ่านเลข...";
      }

      pctEl.textContent = isError ? "ผิดพลาด" : `${pct}%`;
      fillEl.style.width = isError ? "100%" : `${pct}%`;

      const elapsed = Number(status.elapsed_seconds || 0);
      elapsedEl.textContent = `ผ่านไป ${elapsed.toFixed(1)} วิ`;

      if (isError) {
        etaEl.textContent = status.error || "Unknown error";
      } else if (status.status === "done") {
        etaEl.textContent = "เสร็จสิ้น";
      } else if (status.status === "cancelled") {
        etaEl.textContent = "ยกเลิกแล้ว";
      } else if (status.cancel_requested) {
        etaEl.textContent = "กำลังหยุดงาน...";
      } else if (status.eta_seconds !== null && status.eta_seconds !== undefined && Number.isFinite(Number(status.eta_seconds))) {
        const etaRounded = Math.max(1, Math.round(Number(status.eta_seconds)));
        etaEl.textContent = `เหลืออีกประมาณ ~${etaRounded} วินาที`;
      } else {
        etaEl.textContent = "กำลังประเมินเวลา...";
      }

      if (cancelBtn) {
        const canCancel = status.status === "running" && !status.cancel_requested;
        cancelBtn.disabled = !canCancel;
        cancelBtn.textContent = status.cancel_requested ? "กำลังยกเลิก..." : "ยกเลิก (Cancel)";
        cancelBtn.classList.toggle("hidden", status.status !== "running");
      }
    }

    const cancelOcrBtn = $("btn-cancel-ocr");
    if (cancelOcrBtn) {
      cancelOcrBtn.addEventListener("click", async () => {
        const sid = state.activeOcrSheetId || state.activeSheetId;
        if (!sid) return;
        cancelOcrBtn.disabled = true;
        cancelOcrBtn.textContent = "กำลังยกเลิก...";
        try {
          await apiFetch(`/api/sheets/${sid}/ocr/cancel`, { method: "POST" });
          showToast("ส่งคำสั่งยกเลิกแล้ว — กำลังหยุดหลังจบโซนปัจจุบัน", "info");
        } catch (err) {
          cancelOcrBtn.disabled = false;
          cancelOcrBtn.textContent = "ยกเลิก (Cancel)";
          showToast(`ยกเลิกไม่สำเร็จ: ${err.message}`, "err");
        }
      });
    }

    $("mapper-ocr-engine").addEventListener("change", updateOllamaModelVisibility);

    // Save Zones & Run OCR (Async Background Job with Live Progress & ETA)
    $("btn-save-and-ocr").addEventListener("click", async () => {
      if (!state.activeZones.length) {
        showToast("กรุณาลากอย่างน้อย 1 โซนก่อนสั่งอ่านเลข (Run OCR)", "warn");
        return;
      }
      const btn = $("btn-save-and-ocr");
      const progressCard = $("ocr-progress-card");
      const origHtml = btn.innerHTML;
      const targetSheetId = state.activeSheetId;
      state.activeOcrSheetId = targetSheetId;
      btn.disabled = true;
      btn.innerHTML = '<span class="btn-spinner" aria-hidden="true"></span><span>กำลังบันทึก &amp; อ่านเลข...</span>';
      stopOcrPolling();

      const resetBtn = () => {
        stopOcrPolling();
        state.activeOcrSheetId = null;
        btn.disabled = false;
        btn.innerHTML = origHtml;
        if (cancelOcrBtn) {
          cancelOcrBtn.disabled = false;
          cancelOcrBtn.textContent = "ยกเลิก (Cancel)";
        }
      };

      try {
        await saveZonesToBackend();
        const engine = $("mapper-ocr-engine").value || "rapidocr";
        const skipBlank = $("mapper-skip-blank").checked;
        const ollamaModel = getSelectedOllamaModel(engine);
        const ocrPayload = { engine, skip_blank: skipBlank };
        if (ollamaModel) ocrPayload.ollama_model = ollamaModel;
        const startRes = await apiFetch(`/api/sheets/${targetSheetId}/ocr/start`, {
          method: "POST",
          body: JSON.stringify(ocrPayload),
        });

        updateOcrProgressUI({
          status: "running",
          cancel_requested: false,
          done_zones: 0,
          total_zones: startRes.total_zones || state.activeZones.length,
          current_zone_label: "",
          percent: 0,
          elapsed_seconds: 0,
          eta_seconds: null,
        });

        if (engine === "ollama" || engine === "hybrid") {
          state.ocrGpuCheckTimer = setTimeout(refreshOllamaGpuBadge, 2500);
        }

        const pollOnce = async () => {
          try {
            const st = await apiFetch(`/api/sheets/${targetSheetId}/ocr/status`);
            updateOcrProgressUI(st);

            if (st.status === "done" && st.result) {
              const ocrRes = st.result;
              resetBtn();
              state.activeSheet = ocrRes.sheet;
              state.activeEntries = ocrRes.entries || [];
              state.activeChecksums = ocrRes.checksums || null;
              state.activeCalculations = [];
              state.activeCalcSummary = null;
              state.entriesDirty = false;
              state.dirtyEntryKeys.clear();
              state.lastErrorCursor = -1;

              showToast(`อ่านเลขเสร็จสิ้น (${ocrRes.engine}): พบ ${ocrRes.entry_count} แถว`, "ok");
              setTimeout(() => progressCard.classList.add("hidden"), 400);
              renderVerifyTab();
              switchTab("verify");
              refreshSheets();
              if (engine === "ollama" || engine === "hybrid") refreshOllamaGpuBadge();
            } else if (st.status === "cancelled") {
              resetBtn();
              setTimeout(() => progressCard.classList.add("hidden"), 600);
              showToast("ยกเลิกการอ่านเลขเรียบร้อยแล้ว", "warn", 4000);
              if (engine === "ollama" || engine === "hybrid") refreshOllamaGpuBadge();
            } else if (st.status === "error") {
              resetBtn();
              updateOcrProgressUI(st);
              showToast(`รัน OCR ไม่สำเร็จ: ${st.error || "Unknown error"}`, "err", 6000);
              if (engine === "ollama" || engine === "hybrid") refreshOllamaGpuBadge();
            }
          } catch (pollErr) {
            resetBtn();
            if (!pollErr.isNetworkError) {
              updateOcrProgressUI({ status: "error", error: pollErr.message, elapsed_seconds: 0 });
              showToast(`ติดตามสถานะ OCR ไม่สำเร็จ: ${pollErr.message}`, "err", 6000);
            } else {
              updateOcrProgressUI({ status: "error", error: pollErr.message, elapsed_seconds: 0 });
            }
          }
        };

        state.ocrPollTimer = setInterval(pollOnce, 700);
        // Fire an early status check soon so fast engines (mock/rapidocr) feel instant
        setTimeout(pollOnce, 250);
      } catch (err) {
        resetBtn();
        updateOcrProgressUI({ status: "error", error: err.message, elapsed_seconds: 0 });
        if (!err.isNetworkError) {
          showToast(`รัน OCR ไม่สำเร็จ: ${err.message}`, "err", 6000);
        }
      }
    });
  }

  async function detectAndApplyGrid() {
    if (!state.activeSheetId) return null;
    const btn = $("btn-detect-grid");
    btn.disabled = true;
    btn.textContent = "กำลังตรวจจับ...";
    try {
      const grid = await apiFetch(`/api/sheets/${state.activeSheetId}/grid`);
      if (state.mapper) state.mapper.setGridData(grid);
      const pairCount = (grid.column_pairs || []).length;
      $("grid-status-text").textContent = `พบตาราง: ${pairCount} คู่คอลัมน์ • ${grid.row_count || 0} แถว`;
      setDrawMode("GRID_SNAP");
      showToast(`ตรวจจับเส้นตารางสำเร็จ (${pairCount} คู่คอลัมน์)`, "ok");
      return grid;
    } catch (err) {
      showToast(`ตรวจจับเส้นตารางไม่สำเร็จ: ${err.message}`, "err");
      return null;
    } finally {
      btn.disabled = false;
      btn.textContent = "ตรวจจับเส้นตาราง (Auto-Grid)";
    }
  }

  async function autoMapAllColumns() {
    if (!state.activeSheetId) {
      showToast("กรุณาเลือกแผ่นหวยก่อนสร้างกรอบคอลัมน์", "warn");
      return;
    }
    const btn = $("btn-auto-map-all");
    const origHtml = btn ? btn.innerHTML : "";
    if (btn) {
      btn.disabled = true;
      btn.innerHTML = '<span class="btn-spinner" aria-hidden="true"></span><span>กำลังสร้างกรอบ...</span>';
    }
    try {
      let grid = state.mapper && state.mapper.gridData;
      if (!grid || !Array.isArray(grid.column_pairs) || !grid.column_pairs.length) {
        grid = await detectAndApplyGrid();
      }
      const pairs = (grid && Array.isArray(grid.column_pairs)) ? grid.column_pairs : [];
      if (!pairs.length) {
        showToast("ไม่พบคู่คอลัมน์ในภาพตาราง กรุณาลากกรอบเองหรือตรวจภาพต้นฉบับ", "warn", 4800);
        return;
      }

      if (state.activeZones.length > 0) {
        const ok = confirm(`มีกรอบโซนอยู่แล้ว ${state.activeZones.length} โซน — ต้องการแทนที่ด้วยกรอบทุกคอลัมน์ (${pairs.length} คอลัมน์) หรือไม่?`);
        if (!ok) return;
      }

      const yLines = Array.isArray(grid.y_lines)
        ? grid.y_lines.map(Number).filter((v) => Number.isFinite(v)).sort((a, b) => a - b)
        : [];
      let topY = null;
      let bottomY = null;
      let rowCountHint = null;
      if (yLines.length >= 4) {
        topY = yLines[1];
        bottomY = yLines[yLines.length - 2];
        rowCountHint = Math.max(1, yLines.length - 3);
      } else if (yLines.length >= 2) {
        topY = yLines[0];
        bottomY = yLines[yLines.length - 1];
        rowCountHint = Math.max(1, yLines.length - 1);
      }

      const activeCategory = (state.mapper && state.mapper.activeCategory) || CATEGORY_ORDER[0];
      const newZones = pairs.map((p, idx) => {
        const zY = topY !== null ? topY : Number(p.y);
        const zBottom = bottomY !== null ? bottomY : Number(p.y) + Number(p.h);
        const zH = Math.max(0.01, Math.min(1 - zY, zBottom - zY));
        const rawSplit = Number(p.split_ratio);
        const splitRatio = Number.isFinite(rawSplit) && rawSplit > 0.05 && rawSplit < 0.95 ? rawSplit : 0.55;
        return {
          zone_order: idx,
          label: `C${idx + 1}`,
          category: activeCategory,
          x: Number(Number(p.x).toFixed(5)),
          y: Number(zY.toFixed(5)),
          w: Number(Number(p.w).toFixed(5)),
          h: Number(zH.toFixed(5)),
          split_ratio: Number(splitRatio.toFixed(4)),
          expected_subtotal: null,
          row_count_hint: rowCountHint,
          mode: "GRID_SNAP",
        };
      });

      state.activeZones = newZones;
      state.selectedZoneIndex = newZones.length ? 0 : -1;
      setDrawMode("GRID_SNAP");
      if (state.mapper) {
        state.mapper.setZones(state.activeZones, state.selectedZoneIndex);
      }
      renderZonesList();
      showToast(
        `สร้างกรอบครบ ${newZones.length} คอลัมน์แล้ว — กดปรับประเภทหรือแบ่งครึ่งคอลัมน์ได้ทันที`,
        "ok",
        4800
      );
    } finally {
      if (btn) {
        btn.disabled = false;
        btn.innerHTML = origHtml;
      }
    }
  }

  // -------------------------------------------------------------------------
  // TAB 3: SIDE-BY-SIDE VERIFICATION & CALCULATION
  // -------------------------------------------------------------------------
  function renderVerifyVisibility() {
    const hasSheet = Boolean(state.activeSheet);
    $("verify-empty-state").classList.toggle("hidden", hasSheet);
    $("verify-workspace").classList.toggle("hidden", !hasSheet);
  }

  function getEntryClientKey(entry, fallbackIdx) {
    if (entry.id !== null && entry.id !== undefined) return `id:${entry.id}`;
    if (!entry._tempKey) entry._tempKey = `tmp:${Date.now()}:${fallbackIdx}`;
    return entry._tempKey;
  }

  function getEntryIssuesMap() {
    const map = new Map();
    const l3 = (state.activeChecksums && state.activeChecksums.level3_entries) || [];
    for (const item of l3) {
      if (item.entry_id !== null && item.entry_id !== undefined) {
        map.set(`id:${item.entry_id}`, item.issues || []);
      }
    }
    return map;
  }

  // Compute live zone sum in exact integer cents for immediate feedback as user types
  function computeLiveZoneSumCents(zoneId) {
    let total = 0n;
    for (const e of state.activeEntries) {
      if (e.zone_id !== zoneId || e.is_blank) continue;
      if (e.verified_price === null || e.verified_price === undefined || e.verified_price === "") continue;
      total += toCents(e.verified_price);
    }
    return total;
  }

  function updateLiveChecksumsBanner() {
    if (!state.activeSheet) return;
    let grandActualCents = 0n;
    for (const z of state.activeZones) {
      grandActualCents += computeLiveZoneSumCents(z.id);
    }
    const targetRaw = state.activeSheet.grand_total;
    const banner = $("checksum-health-banner");
    const targetInput = $("metric-grand-target-input");
    const actualEl = $("metric-grand-actual");
    const diffEl = $("metric-grand-diff");
    const errEl = $("metric-error-count");
    const warnEl = $("metric-warn-count");

    actualEl.textContent = fmtNumberStr(centsToStr(grandActualCents));

    if (targetInput && document.activeElement !== targetInput) {
      targetInput.value = targetRaw !== null && targetRaw !== undefined && targetRaw !== "" ? String(targetRaw) : "";
    }

    const cs = state.activeChecksums;
    const errCount = cs ? cs.error_count : 0;
    const warnCount = cs ? cs.warning_count : 0;
    errEl.textContent = `ผิด ${errCount}`;
    errEl.className = errCount > 0 ? "pill-count err" : "pill-count ok";
    warnEl.textContent = `เตือน ${warnCount}`;

    if (targetRaw === null || targetRaw === undefined || targetRaw === "") {
      diffEl.textContent = "-";
      banner.className = `card compact-card verify-banner ${errCount > 0 ? "health-err" : "health-warn"}`;
    } else {
      const targetCents = toCents(targetRaw);
      const diffCents = grandActualCents - targetCents;
      if (diffCents === 0n) {
        diffEl.textContent = "0 (ตรงกัน)";
        banner.className = `card compact-card verify-banner ${errCount > 0 ? "health-err" : "health-ok"}`;
      } else {
        const sign = diffCents > 0n ? "+" : "";
        diffEl.textContent = `${sign}${fmtNumberStr(centsToStr(diffCents))}`;
        banner.className = "card compact-card verify-banner health-err";
      }
    }

    $("verify-dirty-indicator").classList.toggle("hidden", !state.entriesDirty);
  }

  function renderVerifyTab() {
    renderVerifyVisibility();
    if (!state.activeSheet) return;

    const s = state.activeSheet;
    $("verify-sheet-badge").textContent = `#${s.id}`;
    $("verify-customer-name").textContent = s.customer_name || s.original_filename || "ไม่ระบุชื่อ";
    const stBadge = $("verify-status-badge");
    stBadge.textContent = s.status;
    stBadge.className = `status-badge status-${s.status}`;

    updateLiveChecksumsBanner();

    const container = $("verify-zones-container");
    if (!state.activeZones.length) {
      container.innerHTML = `
        <div class="card empty-banner">
          <p>แผ่นนี้ยังไม่มีกรอบโซน กรุณาลากโซนและรัน OCR ก่อน</p>
          <button type="button" class="btn btn-primary" data-goto-tab="mapper">ไปหน้าลากโซน</button>
        </div>`;
      renderCalculationSection();
      return;
    }

    const issueMap = getEntryIssuesMap();
    const l1Map = new Map();
    for (const zc of (state.activeChecksums && state.activeChecksums.level1_zones) || []) {
      l1Map.set(zc.zone_id, zc);
    }

    container.innerHTML = state.activeZones
      .map((z, zIdx) => {
        const color = catColor(z.category);
        const zEntries = state.activeEntries.filter((e) => e.zone_id === z.id);
        const zc = l1Map.get(z.id);
        const liveSumStr = centsToStr(computeLiveZoneSumCents(z.id));
        const expSub = z.expected_subtotal;
        let status = zc ? zc.status : "UNSET";
        let diffText = "";
        if (expSub !== null && expSub !== undefined && expSub !== "") {
          const diffCents = computeLiveZoneSumCents(z.id) - toCents(expSub);
          status = diffCents === 0n ? "MATCH" : "MISMATCH";
          if (diffCents !== 0n) {
            diffText = ` (ต่าง ${diffCents > 0n ? "+" : ""}${fmtNumberStr(centsToStr(diffCents))})`;
          }
        } else {
          status = "UNSET";
        }
        const cardCls =
          status === "MATCH" ? "zone-match" : status === "MISMATCH" ? "zone-mismatch" : "zone-unset";
        const badgeText =
          status === "MATCH" ? "MATCH" : status === "MISMATCH" ? `MISMATCH${diffText}` : "ยังไม่ระบุยอดรวม";

        const rowsHtml = zEntries.length
          ? zEntries
              .map((entry, eIdx) => {
                const eKey = getEntryClientKey(entry, eIdx);
                const issues = issueMap.get(eKey) || [];
                const isBlank = Boolean(entry.is_blank);
                const hasNumErr = !isBlank && issues.some((i) => i.includes("NUMBER") || i.includes("DIGIT") || i.includes("CATEGORY"));
                const hasPriceErr = !isBlank && issues.some((i) => i.includes("PRICE"));
                const rowErr = !isBlank && issues.length > 0;
                const rowCls = [
                  "entry-row",
                  rowErr ? "row-error entry-row-error" : "",
                  isBlank ? "row-blank" : "",
                ]
                  .filter(Boolean)
                  .join(" ");
                const numCrop = entry.number_crop_url
                  ? `<img src="${esc(entry.number_crop_url)}" alt="เลข" class="crop-thumb" loading="lazy">`
                  : '<span class="no-crop">เพิ่มเอง</span>';
                const priceCrop = entry.price_crop_url
                  ? `<img src="${esc(entry.price_crop_url)}" alt="ราคา" class="crop-thumb" loading="lazy">`
                  : '<span class="no-crop">เพิ่มเอง</span>';
                const issueBadges = !isBlank
                  ? issues.map((is) => `<span class="issue-tag">${esc(formatIssue(is))}</span>`).join("")
                  : "";
                const hints = !isBlank && Array.isArray(entry.hints) ? entry.hints : [];
                const hintBadges = hints.length
                  ? `<div class="hint-list">${hints
                      .map((h) => {
                        if (h.type === "PERMUTATION_SUGGESTION" && h.suggested_number) {
                          return `<button type="button" class="hint-pill-btn" data-apply-hint-ekey="${esc(eKey)}" data-apply-hint-number="${esc(h.suggested_number)}" title="คลิกเพื่อเปลี่ยนตัวเลขเป็น ${esc(h.suggested_number)}">💡 ${esc(h.message)}</button>`;
                        }
                        return `<span class="hint-warn-badge">⚠️ ${esc(h.message)}</span>`;
                      })
                      .join("")}</div>`
                  : "";
                const rawNumHint =
                  entry.raw_ocr_number && entry.raw_ocr_number !== entry.verified_number
                    ? `<span class="raw-hint">OCR: ${esc(entry.raw_ocr_number)}</span>`
                    : "";
                const rawPriceHint =
                  entry.raw_ocr_price && String(entry.raw_ocr_price) !== String(entry.verified_price ?? "")
                    ? `<span class="raw-hint">OCR: ${esc(entry.raw_ocr_price)}</span>`
                    : "";
                const numInpCls = hasNumErr ? "input-error" : "";
                const priceInpCls = hasPriceErr ? "input-error" : "";

                return `
                  <tr class="${rowCls}" data-entry-key="${esc(eKey)}" data-zone-id="${z.id}">
                    <td class="muted-text">${entry.row_index !== undefined && entry.row_index !== null ? entry.row_index + 1 : eIdx + 1}</td>
                    <td>
                      <div class="cell-pair">
                        ${numCrop}
                        <div>
                          <input type="text" inputmode="numeric" class="verify-input ${numInpCls}"
                            data-efield="verified_number" data-ekey="${esc(eKey)}"
                            value="${esc(entry.verified_number ?? "")}"
                            ${isBlank ? "disabled" : ""}
                            ${hasNumErr ? 'data-has-error="1"' : ""}>
                          ${rawNumHint}
                        </div>
                      </div>
                    </td>
                    <td>
                      <div class="cell-pair">
                        ${priceCrop}
                        <div>
                          <input type="text" inputmode="numeric" class="verify-input ${priceInpCls}"
                            data-efield="verified_price" data-ekey="${esc(eKey)}"
                            value="${esc(entry.verified_price ?? "")}"
                            ${isBlank ? "disabled" : ""}
                            ${hasPriceErr ? 'data-has-error="1"' : ""}>
                          ${rawPriceHint}
                        </div>
                      </div>
                    </td>
                    <td>${issueBadges}${hintBadges}</td>
                    <td style="text-align:center">
                      <input type="checkbox" title="ข้ามแถวนี้" data-efield="is_blank" data-ekey="${esc(eKey)}" ${isBlank ? "checked" : ""}>
                    </td>
                    <td style="text-align:center">
                      <button type="button" class="btn btn-danger-outline btn-xs btn-entry-del" title="ลบแถวนี้ (บันทึก Log)" data-delete-entry="${esc(eKey)}" data-entry-id="${entry.id !== null && entry.id !== undefined ? entry.id : ""}">&times;</button>
                    </td>
                  </tr>
                `;
              })
              .join("")
          : '<tr><td colspan="6" class="empty-cell">ยังไม่มีแถวในโซนนี้</td></tr>';

        return `
          <div class="zone-verify-card ${cardCls}" data-verify-zone-id="${z.id}">
            <div class="zone-verify-head">
              <div class="zone-verify-title">
                <span class="cat-pill" style="background:${color}">${esc(z.category)}</span>
                <span>#${zIdx + 1} ${esc(z.label || `โซน ${zIdx + 1}`)}</span>
              </div>
              <div class="zone-verify-controls">
                <span class="muted-text">รวม: <strong id="zsum-${z.id}">${fmtNumberStr(liveSumStr)}</strong> /</span>
                <input type="number" min="0" step="1" class="inline-num-input zone-sub-input"
                  data-zsubtotal-input="${z.id}"
                  value="${expSub !== null && expSub !== undefined ? esc(expSub) : ""}"
                  placeholder="ท้ายคอลัมน์"
                  title="แก้ไขยอดรวมท้ายคอลัมน์ (บันทึกทันทีเมื่อกด Enter หรือคลิกออก)">
                <span class="checksum-badge checksum-${status}" id="zbadge-${z.id}">${esc(badgeText)}</span>
                <button type="button" class="btn btn-secondary btn-xs" data-reocr-zone="${z.id}" title="สั่ง OCR อ่านเฉพาะโซนนี้ใหม่">
                  อ่านโซนนี้ใหม่
                </button>
              </div>
            </div>
            <div class="table-wrap">
              <table class="entry-table">
                <thead>
                  <tr>
                    <th style="width:28px">#</th>
                    <th>รูป &amp; ตัวเลข</th>
                    <th>รูป &amp; ราคา</th>
                    <th>หมายเหตุ</th>
                    <th style="width:46px;text-align:center">ข้าม</th>
                    <th style="width:38px;text-align:center">ลบ</th>
                  </tr>
                </thead>
                <tbody>${rowsHtml}</tbody>
              </table>
            </div>
            <div class="zone-verify-foot">
              <span class="muted-text">${zEntries.filter((e) => !e.is_blank).length} รายการ</span>
              <button type="button" class="btn btn-secondary btn-xs" data-add-row-zone="${z.id}">เพิ่มแถวเอง (+)</button>
            </div>
          </div>
        `;
      })
      .join("");

    renderCalculationSection();
  }

  function updateZoneHeaderLive(zoneId) {
    const z = state.activeZones.find((item) => item.id === zoneId);
    if (!z) return;
    const sumCents = computeLiveZoneSumCents(zoneId);
    const sumEl = $(`zsum-${zoneId}`);
    const badgeEl = $(`zbadge-${zoneId}`);
    const cardEl = document.querySelector(`[data-verify-zone-id="${zoneId}"]`);
    if (sumEl) sumEl.textContent = fmtNumberStr(centsToStr(sumCents));
    if (z.expected_subtotal !== null && z.expected_subtotal !== undefined && z.expected_subtotal !== "") {
      const diff = sumCents - toCents(z.expected_subtotal);
      const status = diff === 0n ? "MATCH" : "MISMATCH";
      const diffTxt = diff === 0n ? "" : ` (ต่าง ${diff > 0n ? "+" : ""}${fmtNumberStr(centsToStr(diff))})`;
      if (badgeEl) {
        badgeEl.className = `checksum-badge checksum-${status}`;
        badgeEl.textContent = `${status}${diffTxt}`;
      }
      if (cardEl) {
        cardEl.classList.remove("zone-match", "zone-mismatch", "zone-unset");
        cardEl.classList.add(status === "MATCH" ? "zone-match" : "zone-mismatch");
      }
    }
    updateLiveChecksumsBanner();
  }

  function findEntryByKey(eKey) {
    for (let i = 0; i < state.activeEntries.length; i += 1) {
      if (getEntryClientKey(state.activeEntries[i], i) === eKey) {
        return state.activeEntries[i];
      }
    }
    return null;
  }

  async function saveDirtyEntries() {
    if (!state.activeSheetId) return null;
    const toSend = [];
    state.activeEntries.forEach((e, idx) => {
      const key = getEntryClientKey(e, idx);
      if (!state.dirtyEntryKeys.has(key) && e.id !== null && e.id !== undefined) return;
      const item = {
        verified_number: e.verified_number !== undefined && e.verified_number !== null ? String(e.verified_number).trim() : "",
        verified_price: e.verified_price !== undefined && e.verified_price !== null && String(e.verified_price).trim() !== ""
          ? String(e.verified_price).replace(/,/g, "").trim()
          : null,
        is_blank: Boolean(e.is_blank),
        is_verified: !e.is_blank,
      };
      if (e.id !== null && e.id !== undefined) {
        item.id = e.id;
      } else {
        item.zone_id = e.zone_id;
        item.row_index = e.row_index || 0;
        item.category = e.category;
      }
      toSend.push(item);
    });

    const res = await apiFetch(`/api/sheets/${state.activeSheetId}/entries`, {
      method: "PUT",
      body: JSON.stringify({ entries: toSend }),
    });
    state.activeEntries = res.entries || [];
    state.activeChecksums = res.checksums || null;
    state.entriesDirty = false;
    state.dirtyEntryKeys.clear();
    renderVerifyTab();
    return res;
  }

  function jumpToNextError() {
    let targetList = Array.from(
      document.querySelectorAll('#verify-zones-container input.verify-input[data-has-error="1"]:not(:disabled)')
    );
    if (!targetList.length) {
      // Fallback: jump to first input of a MISMATCH zone
      targetList = Array.from(
        document.querySelectorAll("#verify-zones-container .zone-mismatch input.verify-input:not(:disabled)")
      );
    }
    if (!targetList.length) {
      showToast("ไม่พบจุดผิดพลาด! ยอดและตัวเลขดูเรียบร้อยดี", "ok");
      return;
    }

    document.querySelectorAll(".input-focus-err").forEach((el) => {
      el.classList.remove("input-focus-err");
    });
    state.lastErrorCursor = (state.lastErrorCursor + 1) % targetList.length;
    const target = targetList[state.lastErrorCursor];
    target.scrollIntoView({ behavior: "smooth", block: "center" });
    target.focus();
    target.select();
    target.classList.add("input-focus-err");
    setTimeout(() => target.classList.remove("input-focus-err"), 1800);
  }

  async function verifyCurrentSheet(force = false, overrideNote = "") {
    if (!state.activeSheetId) return;
    if (state.entriesDirty) {
      await saveDirtyEntries();
    }
    try {
      const res = await apiFetch(`/api/sheets/${state.activeSheetId}/verify`, {
        method: "POST",
        body: JSON.stringify({ force, override_note: overrideNote }),
      });
      state.activeSheet = res.sheet;
      state.activeChecksums = res.checksums || state.activeChecksums;
      renderVerifyTab();
      refreshSheets();
      showToast("ยืนยันความถูกต้องของแผ่นหวยเรียบร้อยแล้ว (VERIFIED)", "ok");
      $("override-modal").classList.add("hidden");
    } catch (err) {
      if (err.status === 409) {
        const cs = err.data && err.data.detail && err.data.detail.checksums;
        if (cs) state.activeChecksums = cs;
        renderVerifyTab();
        $("override-modal-summary").textContent =
          `พบจุดผิดพลาด ${cs ? cs.error_count : "?"} จุด — แนะนำให้แก้ไขให้ยอดตรงก่อน หรือระบุหมายเหตุเพื่อบังคับยืนยัน`;
        $("override-note-input").value = "";
        $("override-modal").classList.remove("hidden");
        return;
      }
      showToast(`ยืนยันไม่สำเร็จ: ${err.message}`, "err");
    }
  }

  // Exact summary derivation from immutable calculation records (for page reloads)
  function buildSummaryFromRecords(records) {
    let gross = 0n;
    let discount = 0n;
    let netCost = 0n;
    let payout = 0n;
    let winners = 0;
    const byCat = {};

    for (const r of records) {
      const g = toCents(r.base_amount);
      const d = toCents(r.discount_amount);
      const n = toCents(r.net_cost);
      const p = toCents(r.payout_amount);
      gross += g;
      discount += d;
      netCost += n;
      payout += p;
      if (r.is_winner) winners += 1;

      if (!byCat[r.category]) {
        byCat[r.category] = { records: 0, winners: 0, gross: 0n, discount: 0n, net: 0n, payout: 0n };
      }
      byCat[r.category].records += 1;
      if (r.is_winner) byCat[r.category].winners += 1;
      byCat[r.category].gross += g;
      byCat[r.category].discount += d;
      byCat[r.category].net += n;
      byCat[r.category].payout += p;
    }

    const byCatFormatted = {};
    for (const [cat, b] of Object.entries(byCat)) {
      byCatFormatted[cat] = {
        records: String(b.records),
        winners: String(b.winners),
        gross: centsToStr(b.gross),
        discount: centsToStr(b.discount),
        net_cost: centsToStr(b.net),
        payout: centsToStr(b.payout),
      };
    }

    return {
      total_records: records.length,
      winning_records: winners,
      total_gross: centsToStr(gross),
      total_discount: centsToStr(discount),
      total_net_cost: centsToStr(netCost),
      total_payout: centsToStr(payout),
      customer_net_result: centsToStr(payout - netCost),
      agent_net_result: centsToStr(netCost - payout),
      by_category: byCatFormatted,
      records,
    };
  }

  function prefersReducedMotion() {
    return Boolean(window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches);
  }

  function cancelKpiAnimation() {
    if (state.kpiAnimRafId !== null) {
      cancelAnimationFrame(state.kpiAnimRafId);
      state.kpiAnimRafId = null;
    }
  }

  // Exact BigInt-based ease-out cubic count-up so money values never lose precision
  function animateKpiCounters(targets) {
    cancelKpiAnimation();
    if (!targets.length) return;
    if (prefersReducedMotion()) {
      for (const item of targets) {
        item.el.textContent = item.finalText;
      }
      return;
    }
    const durationMs = 460;
    const startTs = performance.now();
    const tick = (now) => {
      const elapsed = now - startTs;
      const t = Math.min(1, Math.max(0, elapsed / durationMs));
      if (t >= 1) {
        for (const item of targets) {
          item.el.textContent = item.finalText;
        }
        state.kpiAnimRafId = null;
        return;
      }
      const eased = 1 - Math.pow(1 - t, 3);
      const bps = BigInt(Math.round(eased * 10000));
      for (const item of targets) {
        const curCents = (item.targetCents * bps) / 10000n;
        const prefix = item.showPlus && curCents > 0n ? "+" : "";
        item.el.textContent = `${prefix}${fmtNumberStr(centsToStr(curCents))}`;
      }
      state.kpiAnimRafId = requestAnimationFrame(tick);
    };
    state.kpiAnimRafId = requestAnimationFrame(tick);
  }

  function getActiveDrawInfo() {
    const drawId =
      (state.activeSheet && state.activeSheet.draw_period_id) ||
      (state.activeCalculations && state.activeCalculations[0] && state.activeCalculations[0].draw_period_id) ||
      null;
    if (!drawId) return null;
    if (state.selectedDrawDetail && Number(state.selectedDrawDetail.id) === Number(drawId)) {
      return state.selectedDrawDetail;
    }
    return state.draws.find((d) => Number(d.id) === Number(drawId)) || null;
  }

  function drawHasWinningNumbers(draw) {
    if (!draw) return false;
    return Boolean(draw.prize_1st_last3 || draw.prize_1st_last2 || draw.prize_bottom_2);
  }

  function setCalcProgressState({ stepIndex = 1, percent = 0, title = "", meta = "", complete = false }) {
    const card = $("calc-loading-card");
    const titleEl = $("calc-stage-title");
    const metaEl = $("calc-stage-meta");
    const pctEl = $("calc-progress-pct");
    const fillEl = $("calc-progress-fill");
    if (!card) return;
    card.classList.toggle("is-complete", Boolean(complete));
    if (titleEl && title) titleEl.textContent = title;
    if (metaEl && meta !== undefined && meta !== "") metaEl.textContent = meta;
    const clampedPct = Math.max(0, Math.min(100, Math.round(percent)));
    if (pctEl) pctEl.textContent = `${clampedPct}%`;
    if (fillEl) fillEl.style.width = `${clampedPct}%`;

    for (let i = 1; i <= 4; i += 1) {
      const li = $(`calc-step-${i}`);
      if (!li) continue;
      li.classList.remove("pending", "active", "done");
      if (complete || i < stepIndex) {
        li.classList.add("done");
      } else if (i === stepIndex) {
        li.classList.add("active");
      } else {
        li.classList.add("pending");
      }
    }
  }

  function renderCalculationSection() {
    const sec = $("calc-results-section");
    const records = state.activeCalculations || [];
    if (state.isCalculating || (!records.length && !state.activeCalcSummary)) {
      cancelKpiAnimation();
      sec.classList.add("hidden");
      sec.classList.remove("calc-reveal");
      return;
    }
    const animateNow = Boolean(state.justCalculated);
    state.justCalculated = false;
    sec.classList.remove("hidden");
    sec.classList.remove("calc-reveal");
    if (animateNow && !prefersReducedMotion()) {
      // Force reflow so the fadeSlideUp keyframe replays cleanly on every calculation
      void sec.offsetWidth;
      sec.classList.add("calc-reveal");
    }
    const sum = state.activeCalcSummary || buildSummaryFromRecords(records);
    const activeRecords = sum.records || records;
    const totalCount = Number(sum.total_records !== undefined ? sum.total_records : activeRecords.length);
    const winCount = Number(sum.winning_records || 0);
    const winnersOnly = $("filter-winners-only").checked;

    // Instant Human-Readable Verdict Banner
    const verdictBanner = $("calc-verdict-banner");
    const verdictText = $("calc-verdict-text");
    const verdictWinBtn = $("btn-verdict-winners");
    const verdictSetBtn = $("btn-verdict-settings");
    if (verdictBanner && verdictText) {
      verdictBanner.classList.remove("hidden", "verdict-win", "verdict-nowin", "verdict-pending");
      verdictWinBtn.classList.add("hidden");
      verdictSetBtn.classList.add("hidden");
      const activeDraw = getActiveDrawInfo();
      if (winCount > 0) {
        verdictBanner.classList.add("verdict-win");
        verdictText.textContent = `🎉 ถูกรางวัล ${fmtNumberStr(winCount)} รายการ — รวมยอดจ่าย ${fmtNumberStr(sum.total_payout)} บาท!`;
        verdictWinBtn.textContent = winnersOnly ? "แสดงทุกรายการ" : "ดูเฉพาะรายการที่ถูก";
        verdictWinBtn.classList.remove("hidden");
      } else if (drawHasWinningNumbers(activeDraw)) {
        verdictBanner.classList.add("verdict-nowin");
        verdictText.textContent = `✓ ตรวจรางวัลครบแล้ว (${fmtNumberStr(totalCount)} รายการ) — ไม่มีรายการถูกรางวัลในแผ่นนี้`;
      } else {
        verdictBanner.classList.add("verdict-pending");
        verdictText.textContent = `✓ สรุปยอดซื้อเรียบร้อย (${fmtNumberStr(totalCount)} รายการ) — รอใส่ผลรางวัลในแท็บ 4 เพื่อตรวจรางวัล`;
        verdictSetBtn.classList.remove("hidden");
      }
    }

    $("btn-export-csv").href = `/api/sheets/${state.activeSheetId}/export/csv`;
    $("btn-export-xlsx").href = `/api/sheets/${state.activeSheetId}/export/xlsx`;

    const grossEl = $("kpi-gross");
    const discountEl = $("kpi-discount");
    const netCostEl = $("kpi-net-cost");
    const payoutEl = $("kpi-payout");
    const profitEl = $("kpi-profit");

    const agentCents = toCents(sum.agent_net_result);
    const custCents = toCents(sum.customer_net_result);
    const finalGross = fmtNumberStr(sum.total_gross);
    const finalDiscount = fmtNumberStr(sum.total_discount);
    const finalNetCost = fmtNumberStr(sum.total_net_cost);
    const finalPayout = fmtNumberStr(sum.total_payout);
    const finalProfit = `${agentCents > 0n ? "+" : ""}${fmtNumberStr(sum.agent_net_result)}`;

    if (animateNow && !prefersReducedMotion()) {
      animateKpiCounters([
        { el: grossEl, targetCents: toCents(sum.total_gross), finalText: finalGross, showPlus: false },
        { el: discountEl, targetCents: toCents(sum.total_discount), finalText: finalDiscount, showPlus: false },
        { el: netCostEl, targetCents: toCents(sum.total_net_cost), finalText: finalNetCost, showPlus: false },
        { el: payoutEl, targetCents: toCents(sum.total_payout), finalText: finalPayout, showPlus: false },
        { el: profitEl, targetCents: agentCents, finalText: finalProfit, showPlus: true },
      ]);
    } else {
      cancelKpiAnimation();
      grossEl.textContent = finalGross;
      discountEl.textContent = finalDiscount;
      netCostEl.textContent = finalNetCost;
      payoutEl.textContent = finalPayout;
      profitEl.textContent = finalProfit;
    }

    const payoutCard = payoutEl.closest(".kpi-card");
    if (payoutCard) {
      payoutCard.classList.remove("winner-pulse");
      if (animateNow && !prefersReducedMotion() && winCount > 0) {
        void payoutCard.offsetWidth;
        payoutCard.classList.add("winner-pulse");
      }
    }

    const profitCard = $("kpi-profit-card");
    profitCard.classList.remove("kpi-ok", "kpi-err");
    profitCard.classList.add(agentCents >= 0n ? "kpi-ok" : "kpi-err");
    $("kpi-profit-label").textContent = agentCents >= 0n ? "กำไรเจ้ามือ (สุทธิ)" : "เจ้ามือต้องจ่ายเพิ่ม (สุทธิ)";
    $("kpi-profit-sub").textContent = `ฝั่งลูกค้า: ${custCents > 0n ? "+" : ""}${fmtNumberStr(sum.customer_net_result)} • ถูกรางวัล ${sum.winning_records} ขา`;

    // Category breakdown
    const catBody = $("calc-by-category-tbody");
    const catEntries = Object.entries(sum.by_category || {});
    catBody.innerHTML = catEntries.length
      ? catEntries
          .map(
            ([cat, b]) => `
            <tr>
              <td><span class="cat-pill" style="background:${catColor(cat)}">${esc(cat)}</span></td>
              <td class="num">${esc(b.records)}</td>
              <td class="num"><strong>${esc(b.winners)}</strong></td>
              <td class="num">${fmtNumberStr(b.gross)}</td>
              <td class="num">${fmtNumberStr(b.discount)}</td>
              <td class="num">${fmtNumberStr(b.net_cost)}</td>
              <td class="num"><strong>${fmtNumberStr(b.payout)}</strong></td>
            </tr>`
          )
          .join("")
      : '<tr><td colspan="7" class="empty-cell">ไม่มีข้อมูลแยกประเภท</td></tr>';

    // Audit records
    const filtered = winnersOnly ? activeRecords.filter((r) => r.is_winner) : activeRecords;
    const auditBody = $("calc-audit-tbody");
    auditBody.innerHTML = filtered.length
      ? filtered
          .map(
            (r) => `
            <tr class="${r.is_winner ? `audit-winner-row${animateNow && !prefersReducedMotion() ? " winner-pulse" : ""}` : ""}">
              <td class="mono-input"><strong>${esc(r.number)}</strong></td>
              <td>${esc(r.category)}</td>
              <td class="muted-text">${esc(r.calculation_type)}</td>
              <td class="num">${fmtNumberStr(r.base_amount)}</td>
              <td class="num">${fmtNumberStr(r.discount_amount)}</td>
              <td class="num">${fmtNumberStr(r.net_cost)}</td>
              <td>
                ${r.is_winner ? '<span class="badge-winner">ถูกรางวัล</span>' : '<span class="muted-text">-</span>'}
                ${r.is_restricted ? `<span class="badge-restricted">อั้น x${esc(r.restricted_factor)}</span>` : ""}
              </td>
              <td class="mono-input" style="font-size:12px">${esc(r.formula_text)}</td>
              <td class="num"><strong>${fmtNumberStr(r.payout_amount)}</strong></td>
            </tr>`
          )
          .join("")
      : '<tr><td colspan="9" class="empty-cell">ไม่มีรายการตามเงื่อนไขที่กรอง</td></tr>';
  }

  function appendManualRowToZone(zoneId) {
    const zone = state.activeZones.find((z) => z.id === zoneId);
    if (!zone) return;
    const existing = state.activeEntries.filter((x) => x.zone_id === zoneId);
    const maxRow = existing.reduce((m, r) => Math.max(m, r.row_index || 0), -1);
    const newEntry = {
      id: null,
      zone_id: zoneId,
      row_index: maxRow + 1,
      category: zone.category,
      verified_number: "",
      verified_price: "",
      is_blank: false,
      is_verified: true,
      number_crop_url: null,
      price_crop_url: null,
    };
    const key = getEntryClientKey(newEntry, state.activeEntries.length);
    state.activeEntries.push(newEntry);
    state.entriesDirty = true;
    state.dirtyEntryKeys.add(key);
    renderVerifyTab();
    const focusInp = document.querySelector(`input[data-ekey="${CSS.escape(key)}"][data-efield="verified_number"]`);
    if (focusInp) {
      focusInp.focus();
      focusInp.scrollIntoView({ behavior: "smooth", block: "nearest" });
    }
  }

  function initVerifyEvents() {
    $("btn-verify-reload").addEventListener("click", () => {
      if (state.activeSheetId) openSheet(state.activeSheetId, "verify");
    });

    $("btn-next-error").addEventListener("click", jumpToNextError);

    // Inline editable grand_total in Checksum banner
    async function saveInlineGrandTotal() {
      if (!state.activeSheetId) return;
      const raw = $("metric-grand-target-input").value.trim();
      const nextVal = raw === "" ? null : parseInt(raw, 10);
      if (raw !== "" && (Number.isNaN(nextVal) || nextVal < 0)) {
        showToast("ยอดรวมทั้งแผ่นต้องเป็นตัวเลขจำนวนเต็ม >= 0", "warn");
        return;
      }
      if (state.activeSheet.grand_total === nextVal) return;
      try {
        const updated = await apiFetch(`/api/sheets/${state.activeSheetId}`, {
          method: "PATCH",
          body: JSON.stringify({ grand_total: nextVal }),
        });
        state.activeSheet = updated;
        $("mapper-grand-total").value = updated.grand_total !== null && updated.grand_total !== undefined ? updated.grand_total : "";
        // Also refresh server checksums cleanly
        const entriesRes = await apiFetch(`/api/sheets/${state.activeSheetId}/entries`);
        state.activeChecksums = entriesRes.checksums || state.activeChecksums;
        updateLiveChecksumsBanner();
        refreshSheets();
        showToast("บันทึกยอดรวมทั้งแผ่นแล้ว", "ok", 2200);
      } catch (err) {
        showToast(`บันทึกยอดรวมไม่สำเร็จ: ${err.message}`, "err");
      }
    }
    $("metric-grand-target-input").addEventListener("change", saveInlineGrandTotal);
    $("metric-grand-target-input").addEventListener("keydown", (e) => {
      if (e.key === "Enter") {
        e.preventDefault();
        e.target.blur();
      }
    });

    $("verify-zones-container").addEventListener("input", (e) => {
      const field = e.target.dataset.efield;
      const eKey = e.target.dataset.ekey;
      if (!field || !eKey || field === "is_blank") return;
      const entry = findEntryByKey(eKey);
      if (!entry) return;
      entry[field] = e.target.value;
      entry.is_verified = true;
      state.entriesDirty = true;
      state.dirtyEntryKeys.add(eKey);
      updateZoneHeaderLive(entry.zone_id);
    });

    $("verify-zones-container").addEventListener("change", async (e) => {
      // Inline editable expected_subtotal per zone card header
      if (e.target.dataset.zsubtotalInput) {
        const zoneId = Number(e.target.dataset.zsubtotalInput);
        const raw = e.target.value.trim();
        const nextVal = raw === "" ? null : parseInt(raw, 10);
        if (raw !== "" && (Number.isNaN(nextVal) || nextVal < 0)) {
          showToast("ยอดรวมท้ายคอลัมน์ต้องเป็นตัวเลข >= 0", "warn");
          return;
        }
        try {
          const res = await apiFetch(`/api/sheets/${state.activeSheetId}/zones/${zoneId}`, {
            method: "PATCH",
            body: JSON.stringify({ expected_subtotal: nextVal }),
          });
          const zObj = state.activeZones.find((z) => z.id === zoneId);
          if (zObj && res.zone) {
            zObj.expected_subtotal = res.zone.expected_subtotal;
          }
          state.activeChecksums = res.checksums || state.activeChecksums;
          updateZoneHeaderLive(zoneId);
          // Handle UNSET badge when clearing subtotal
          const badgeEl = $(`zbadge-${zoneId}`);
          const cardEl = document.querySelector(`[data-verify-zone-id="${zoneId}"]`);
          if (nextVal === null) {
            if (badgeEl) {
              badgeEl.className = "checksum-badge checksum-UNSET";
              badgeEl.textContent = "ยังไม่ระบุยอดรวม";
            }
            if (cardEl) {
              cardEl.classList.remove("zone-match", "zone-mismatch");
              cardEl.classList.add("zone-unset");
            }
          }
          showToast("บันทึกยอดรวมท้ายคอลัมน์แล้ว", "ok", 2200);
        } catch (err) {
          showToast(`บันทึกยอดรวมโซนไม่สำเร็จ: ${err.message}`, "err");
        }
        return;
      }

      const field = e.target.dataset.efield;
      const eKey = e.target.dataset.ekey;
      if (field !== "is_blank" || !eKey) return;
      const entry = findEntryByKey(eKey);
      if (!entry) return;
      entry.is_blank = e.target.checked;
      state.entriesDirty = true;
      state.dirtyEntryKeys.add(eKey);
      const tr = e.target.closest("tr");
      if (tr) {
        tr.classList.toggle("row-blank", entry.is_blank);
        tr.querySelectorAll("input.verify-input").forEach((inp) => {
          inp.disabled = entry.is_blank;
        });
      }
      updateZoneHeaderLive(entry.zone_id);
    });

    // Enter moves focus to next input cell (or auto-adds a row when on the last price input of a zone!)
    // Ctrl+D on a price input copies the previous non-blank row's price in the same zone and advances.
    $("verify-zones-container").addEventListener("keydown", (e) => {
      if ((e.ctrlKey || e.metaKey) && (e.key === "d" || e.key === "D") && e.target.dataset.efield === "verified_price") {
        e.preventDefault();
        const tr = e.target.closest("tr");
        const zoneId = tr ? Number(tr.dataset.zoneId) : null;
        if (zoneId === null) return;
        const zonePriceInputs = Array.from(
          document.querySelectorAll(
            `#verify-zones-container tr[data-zone-id="${zoneId}"]:not(.row-blank) input.verify-input[data-efield="verified_price"]:not(:disabled)`
          )
        );
        const curIdx = zonePriceInputs.indexOf(e.target);
        if (curIdx <= 0) {
          showToast("ไม่มีราคาแถวก่อนหน้าในโซนนี้ให้คัดลอก", "info", 2200);
          return;
        }
        let prevVal = "";
        for (let i = curIdx - 1; i >= 0; i -= 1) {
          const val = String(zonePriceInputs[i].value || "").trim();
          if (val !== "") {
            prevVal = val;
            break;
          }
        }
        if (prevVal === "") {
          showToast("ไม่พบราคาแถวก่อนหน้าในโซนนี้ให้คัดลอก", "info", 2200);
          return;
        }
        const eKey = e.target.dataset.ekey;
        const entry = findEntryByKey(eKey);
        if (entry) {
          e.target.value = prevVal;
          entry.verified_price = prevVal;
          entry.is_verified = true;
          state.entriesDirty = true;
          state.dirtyEntryKeys.add(eKey);
          updateZoneHeaderLive(zoneId);
        }
        if (curIdx + 1 < zonePriceInputs.length) {
          zonePriceInputs[curIdx + 1].focus();
          zonePriceInputs[curIdx + 1].select();
        } else {
          const allPrices = Array.from(
            document.querySelectorAll(
              '#verify-zones-container input.verify-input[data-efield="verified_price"]:not(:disabled)'
            )
          );
          const allIdx = allPrices.indexOf(e.target);
          if (allIdx >= 0 && allIdx + 1 < allPrices.length) {
            allPrices[allIdx + 1].focus();
            allPrices[allIdx + 1].select();
          }
        }
        return;
      }

      if (e.key === "Enter" && e.target.dataset.zsubtotalInput) {
        e.preventDefault();
        e.target.blur();
        return;
      }
      if (e.key === "Enter" && e.target.classList.contains("verify-input")) {
        e.preventDefault();
        const tr = e.target.closest("tr");
        const zoneId = tr ? Number(tr.dataset.zoneId) : null;
        if (e.target.dataset.efield === "verified_price" && zoneId !== null) {
          const zonePriceInputs = Array.from(
            document.querySelectorAll(
              `#verify-zones-container tr[data-zone-id="${zoneId}"] input.verify-input[data-efield="verified_price"]:not(:disabled)`
            )
          );
          if (zonePriceInputs.length && zonePriceInputs[zonePriceInputs.length - 1] === e.target) {
            appendManualRowToZone(zoneId);
            return;
          }
        }
        const inputs = Array.from(
          document.querySelectorAll("#verify-zones-container input.verify-input:not(:disabled)")
        );
        const curIdx = inputs.indexOf(e.target);
        if (curIdx >= 0 && curIdx + 1 < inputs.length) {
          inputs[curIdx + 1].focus();
          inputs[curIdx + 1].select();
        }
      }
    });

    // Crop Zoom, 1-Click Hint Suggestion Pill, Single-Zone Re-OCR, Delete entry row & Add manual row buttons
    $("verify-zones-container").addEventListener("click", async (e) => {
      const hintBtn = e.target.closest(".hint-pill-btn[data-apply-hint-number]");
      if (hintBtn) {
        const eKey = hintBtn.dataset.applyHintEkey;
        const suggested = hintBtn.dataset.applyHintNumber;
        const entry = findEntryByKey(eKey);
        if (!entry || !suggested) return;
        entry.verified_number = suggested;
        entry.hints = (Array.isArray(entry.hints) ? entry.hints : []).filter(
          (h) => h.type !== "PERMUTATION_SUGGESTION"
        );
        state.entriesDirty = true;
        state.dirtyEntryKeys.add(eKey);
        const tr = hintBtn.closest("tr");
        if (tr) {
          const numInput = tr.querySelector('input.verify-input[data-efield="verified_number"]');
          if (numInput) numInput.value = suggested;
          tr.querySelectorAll(".hint-pill-btn").forEach((el) => el.remove());
          const hintList = tr.querySelector(".hint-list");
          if (hintList && !hintList.children.length) hintList.remove();
          entry.is_verified = true;
        }
        updateZoneHeaderLive(entry.zone_id);
        showToast(`เปลี่ยนตัวเลขเป็น ${suggested} แล้ว (กด "บันทึกตัวเลข" เพื่อยืนยัน)`, "info", 2600);
        return;
      }

      const thumb = e.target.closest(".crop-thumb");
      if (thumb) {
        const modal = $("crop-zoom-modal");
        const img = $("crop-zoom-img");
        const title = $("crop-zoom-title");
        img.src = thumb.src;
        title.textContent = `ขยายดูภาพลายมือ (${thumb.alt || "ช่อง"})`;
        modal.classList.remove("hidden");
        return;
      }

      const reocrBtn = e.target.closest("[data-reocr-zone]");
      if (reocrBtn) {
        const zoneId = Number(reocrBtn.dataset.reocrZone);
        const origHtml = reocrBtn.innerHTML;
        const engineSel = $("mapper-ocr-engine");
        const engine =
          (engineSel && engineSel.value) ||
          (state.activeSheet && state.activeSheet.ocr_engine) ||
          "rapidocr";
        const skipBlank = $("mapper-skip-blank") ? $("mapper-skip-blank").checked : true;
        const ollamaModel = getSelectedOllamaModel(engine);
        const ocrPayload = { engine, skip_blank: skipBlank };
        if (ollamaModel) ocrPayload.ollama_model = ollamaModel;
        reocrBtn.disabled = true;
        reocrBtn.innerHTML = '<span class="btn-spinner" aria-hidden="true"></span><span>กำลังอ่าน...</span>';
        try {
          const res = await apiFetch(`/api/sheets/${state.activeSheetId}/zones/${zoneId}/ocr`, {
            method: "POST",
            body: JSON.stringify(ocrPayload),
          });
          state.activeSheet = res.sheet || state.activeSheet;
          state.activeEntries = res.entries || [];
          state.activeChecksums = res.checksums || state.activeChecksums;
          // Clear dirty flags for rows in the re-OCR'd zone
          state.entriesDirty = false;
          state.dirtyEntryKeys.clear();
          renderVerifyTab();
          showToast(`อ่านโซนนี้ใหม่สำเร็จ (${res.engine}): ${res.entry_count} แถว`, "ok");
        } catch (err) {
          reocrBtn.disabled = false;
          reocrBtn.innerHTML = origHtml;
          showToast(`อ่านโซนนี้ใหม่ไม่สำเร็จ: ${err.message}`, "err", 5500);
        }
        return;
      }

      const delBtn = e.target.closest("[data-delete-entry]");
      if (delBtn) {
        const eKey = delBtn.dataset.deleteEntry;
        const rawEntryId = delBtn.dataset.entryId;
        const entry = findEntryByKey(eKey);
        if (!entry) return;
        const label = `${entry.verified_number || "-"} / ${entry.verified_price ?? "-"}`;
        if (rawEntryId) {
          if (!confirm(`ต้องการลบแถวนี้ (${label}) หรือไม่?\n(ระบบจะบันทึกข้อมูลเดิมไว้ในประวัติ Log)`)) return;
          delBtn.disabled = true;
          try {
            const eid = Number(rawEntryId);
            const res = await apiFetch(`/api/sheets/${state.activeSheetId}/entries/${eid}`, {
              method: "DELETE",
            });
            state.activeEntries = state.activeEntries.filter((x) => x.id !== eid);
            state.dirtyEntryKeys.delete(eKey);
            state.entriesDirty = state.dirtyEntryKeys.size > 0;
            state.activeChecksums = res.checksums || state.activeChecksums;
            renderVerifyTab();
            showToast(`ลบรายการ #${eid} (${label}) และบันทึก Log แล้ว`, "ok");
          } catch (err) {
            delBtn.disabled = false;
            showToast(`ลบรายการไม่สำเร็จ: ${err.message}`, "err");
          }
        } else {
          state.activeEntries = state.activeEntries.filter((x) => x !== entry);
          state.dirtyEntryKeys.delete(eKey);
          state.entriesDirty = state.dirtyEntryKeys.size > 0;
          renderVerifyTab();
          showToast("ลบแถวที่ยังไม่ได้บันทึกออกแล้ว", "info");
        }
        return;
      }

      const btn = e.target.closest("[data-add-row-zone]");
      if (!btn) return;
      appendManualRowToZone(Number(btn.dataset.addRowZone));
    });

    $("btn-save-entries").addEventListener("click", async () => {
      const btn = $("btn-save-entries");
      btn.disabled = true;
      try {
        await saveDirtyEntries();
        showToast("บันทึกตัวเลขและตรวจยอดรวมใหม่เรียบร้อยแล้ว", "ok");
      } catch (err) {
        showToast(`บันทึกตัวเลขไม่สำเร็จ: ${err.message}`, "err");
      } finally {
        btn.disabled = false;
      }
    });

    $("btn-verify-sheet").addEventListener("click", async () => {
      const btn = $("btn-verify-sheet");
      btn.disabled = true;
      try {
        await verifyCurrentSheet(false, "");
      } finally {
        btn.disabled = false;
      }
    });

    $("btn-override-cancel").addEventListener("click", () => {
      $("override-modal").classList.add("hidden");
    });

    $("btn-override-confirm").addEventListener("click", async () => {
      const note = $("override-note-input").value.trim();
      if (!note) {
        showToast("กรุณาระบุเหตุผลในการบังคับยืนยัน", "warn");
        return;
      }
      await verifyCurrentSheet(true, note);
    });

    $("btn-calculate-sheet").addEventListener("click", async () => {
      const btn = $("btn-calculate-sheet");
      const loadingCard = $("calc-loading-card");
      const resultsSec = $("calc-results-section");
      const timerEl = $("calc-stage-timer");
      const origHtml = btn.innerHTML;
      const reduced = prefersReducedMotion();
      const nonBlankCount = state.activeEntries.filter((e) => !e.is_blank).length;
      const activeDraw = getActiveDrawInfo();
      const drawLabel = activeDraw
        ? activeDraw.label || activeDraw.draw_date
        : "ยังไม่ระบุงวด";
      const metaText = `กำลังประมวลผล ${fmtNumberStr(nonBlankCount)} รายการ • งวด ${drawLabel}`;

      btn.disabled = true;
      btn.innerHTML = '<span class="btn-spinner" aria-hidden="true"></span><span>กำลังคำนวณ...</span>';
      state.isCalculating = true;
      cancelKpiAnimation();
      resultsSec.classList.add("hidden");
      resultsSec.classList.remove("calc-reveal");
      loadingCard.classList.remove("hidden", "is-complete");
      setCalcProgressState({
        stepIndex: 1,
        percent: 25,
        title: "กำลังคำนวณยอด & ตรวจรางวัล...",
        meta: metaText,
        complete: false,
      });
      if (timerEl) timerEl.textContent = "0.0 วิ";
      loadingCard.scrollIntoView({ behavior: reduced ? "auto" : "smooth", block: "nearest" });

      const startedAt = performance.now();
      const elapsedTimer = setInterval(() => {
        if (timerEl) {
          timerEl.textContent = `${((performance.now() - startedAt) / 1000).toFixed(1)} วิ`;
        }
      }, 100);

      let apiDone = false;
      let apiError = null;
      const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

      try {
        if (state.entriesDirty) {
          setCalcProgressState({
            stepIndex: 1,
            percent: 20,
            title: "กำลังบันทึกตัวเลข & ตรวจสอบรายการ...",
            meta: metaText,
            complete: false,
          });
          await saveDirtyEntries();
        }

        // Fire the real calculation API immediately in parallel with visual stage progression
        const calcPromise = apiFetch(`/api/sheets/${state.activeSheetId}/calculate`, {
          method: "POST",
          body: JSON.stringify({}),
        }).then(
          (data) => {
            apiDone = true;
            return data;
          },
          (err) => {
            apiDone = true;
            apiError = err;
            throw err;
          }
        );

        let res;
        if (reduced) {
          res = await calcPromise;
        } else {
          const stepMs = 220;
          const abortableSleep = (ms) =>
            new Promise((resolve) => {
              const id = setTimeout(resolve, ms);
              calcPromise.catch(() => {
                clearTimeout(id);
                resolve();
              });
            });

          // Stage 1 -> 2 -> 3 smoothly (~220ms each) while API runs in parallel
          setCalcProgressState({
            stepIndex: 1,
            percent: 25,
            title: "กำลังคำนวณยอด & ตรวจรางวัล...",
            meta: metaText,
            complete: false,
          });
          await abortableSleep(stepMs);
          if (apiError) throw apiError;

          setCalcProgressState({
            stepIndex: 2,
            percent: 55,
            title: "กำลังแยกยอด & คำนวณส่วนลด...",
            meta: metaText,
            complete: false,
          });
          await abortableSleep(stepMs);
          if (apiError) throw apiError;

          setCalcProgressState({
            stepIndex: 3,
            percent: 85,
            title: "กำลังเทียบผลรางวัล & ตรวจสอบเลขอั้น...",
            meta: metaText,
            complete: false,
          });
          if (!apiDone) {
            // Smoothly hold Stage 3 with live elapsed timer until the API resolves
            res = await calcPromise;
          } else {
            await abortableSleep(stepMs);
            res = await calcPromise;
          }

          // Tick Stage 4 to 100% + green checkmark so the user sees all 4 steps complete
          setCalcProgressState({
            stepIndex: 4,
            percent: 100,
            title: "✓ เสร็จสมบูรณ์!",
            meta: `สรุปผลครบ ${fmtNumberStr(res.summary.total_records)} รายการ • ถูกรางวัล ${fmtNumberStr(res.summary.winning_records)} ขา`,
            complete: true,
          });
          if (timerEl) {
            timerEl.textContent = `${((performance.now() - startedAt) / 1000).toFixed(1)} วิ`;
          }
          await sleep(220);
        }

        state.activeSheet = res.sheet;
        state.activeCalcSummary = res.summary;
        state.activeCalculations = (res.summary && res.summary.records) || [];
        state.isCalculating = false;
        state.justCalculated = true;
        loadingCard.classList.add("hidden");
        loadingCard.classList.remove("is-complete");
        renderVerifyTab();
        refreshSheets();
        showToast(
          `คำนวณสำเร็จ! ถูกรางวัล ${res.summary.winning_records} ขา • เงินรางวัล ${fmtNumberStr(res.summary.total_payout)} บาท`,
          "ok",
          5000
        );
        resultsSec.scrollIntoView({ behavior: reduced ? "auto" : "smooth", block: "start" });
      } catch (err) {
        state.isCalculating = false;
        loadingCard.classList.add("hidden");
        loadingCard.classList.remove("is-complete");
        renderCalculationSection();
        if (!err.isNetworkError) {
          showToast(`คำนวณไม่สำเร็จ: ${err.message}`, "err", 6000);
        }
      } finally {
        clearInterval(elapsedTimer);
        state.isCalculating = false;
        loadingCard.classList.add("hidden");
        loadingCard.classList.remove("is-complete");
        btn.disabled = false;
        btn.innerHTML = origHtml;
      }
    });

    $("btn-verdict-winners").addEventListener("click", () => {
      const filterCb = $("filter-winners-only");
      filterCb.checked = !filterCb.checked;
      renderCalculationSection();
      const auditBody = $("calc-audit-tbody");
      if (auditBody) {
        const table = auditBody.closest(".table-wrap") || auditBody;
        table.scrollIntoView({ behavior: prefersReducedMotion() ? "auto" : "smooth", block: "start" });
      }
    });

    $("filter-winners-only").addEventListener("change", renderCalculationSection);

    // P0-3: Open next unverified/uncalculated sheet
    const nextUnverifiedBtn = $("btn-next-unverified-sheet");
    if (nextUnverifiedBtn) {
      nextUnverifiedBtn.addEventListener("click", async () => {
        const origHtml = nextUnverifiedBtn.innerHTML;
        nextUnverifiedBtn.disabled = true;
        try {
          if (state.entriesDirty && state.activeSheetId) {
            try {
              await saveDirtyEntries();
            } catch (saveErr) {
              showToast(`บันทึกการแก้ไขก่อนเปลี่ยนแผ่นไม่สำเร็จ: ${saveErr.message}`, "err", 4500);
              return;
            }
          }
          const allSheets = await apiFetch("/api/sheets");
          state.sheets = allSheets;
          renderSheetsTable();
          renderCopySourceDropdown();

          const priority = { OCR_DONE: 0, VERIFIED: 1, ZONED: 2, NEW: 3 };
          const candidates = (allSheets || [])
            .filter((s) => !s.deleted_at && s.id !== state.activeSheetId && s.status !== "CALCULATED")
            .sort((a, b) => {
              const pa = priority[a.status] !== undefined ? priority[a.status] : 9;
              const pb = priority[b.status] !== undefined ? priority[b.status] : 9;
              if (pa !== pb) return pa - pb;
              return Number(a.id) - Number(b.id);
            });

          if (!candidates.length) {
            showToast("ตรวจครบทุกแผ่นแล้ว! ไม่มีแผ่นถัดไปที่รอตรวจ", "ok", 3800);
            return;
          }
          const next = candidates[0];
          const targetTab = next.status === "OCR_DONE" || next.status === "VERIFIED" ? "verify" : "mapper";
          await openSheet(next.id, targetTab);
          showToast(`เปิดแผ่น #${next.id} (${next.customer_name || next.original_filename}) [${next.status}]`, "info", 3200);
        } catch (err) {
          showToast(`ไม่สามารถโหลดแผ่นถัดไปได้: ${err.message}`, "err");
        } finally {
          nextUnverifiedBtn.disabled = false;
          nextUnverifiedBtn.innerHTML = origHtml;
        }
      });
    }
  }

  // -------------------------------------------------------------------------
  // TAB 4: DRAWS, WINNING NUMBERS, RESTRICTED & RULE SETS
  // -------------------------------------------------------------------------
  async function loadSelectedDrawDetail(drawId) {
    const delDrawBtn = $("btn-delete-draw");
    if (delDrawBtn) delDrawBtn.disabled = !drawId;
    if (!drawId) {
      state.selectedDrawDetail = null;
      $("settings-draw-status").textContent = "-";
      $("settings-draw-status").className = "status-badge";
      $("win-last3").value = "";
      $("win-last2").value = "";
      $("win-bottom2").value = "";
      $("restricted-tbody").innerHTML = '<tr><td colspan="5" class="empty-cell">เลือกงวดด้านบนเพื่อดูเลขอั้น</td></tr>';
      renderDrawSummary(null);
      renderDrawExposure(null);
      return;
    }
    try {
      const [detail, summary, exposure] = await Promise.all([
        apiFetch(`/api/draws/${drawId}`),
        apiFetch(`/api/draws/${drawId}/summary`),
        apiFetch(`/api/draws/${drawId}/exposure`),
      ]);
      state.selectedDrawDetail = detail;
      const st = $("settings-draw-status");
      st.textContent = detail.status;
      st.className = `status-badge status-${detail.status}`;
      $("win-last3").value = detail.prize_1st_last3 || "";
      $("win-last2").value = detail.prize_1st_last2 || "";
      $("win-bottom2").value = detail.prize_bottom_2 || "";
      renderRestrictedTable(detail.restricted_numbers || []);
      renderDrawSummary(summary);
      renderDrawExposure(exposure);
    } catch (err) {
      showToast(`โหลดข้อมูลงวดไม่สำเร็จ: ${err.message}`, "err");
    }
  }

  function renderDrawExposure(exposure) {
    if (exposure !== undefined) {
      state.selectedDrawExposure = exposure || null;
    }
    const data = state.selectedDrawExposure;
    const tbody = $("draw-exposure-tbody");
    const countEl = $("exposure-count-summary");
    if (!tbody) return;

    if (!data || !data.draw) {
      if (countEl) countEl.textContent = "0 เลข";
      tbody.innerHTML = '<tr><td colspan="9" class="empty-cell">เลือกงวดด้านบนเพื่อดูยอดรวมแยกตามเลข</td></tr>';
      return;
    }

    const catSel = $("exposure-category-filter");
    const searchEl = $("exposure-search-input");
    const catFilter = catSel ? catSel.value : "";
    const query = searchEl ? searchEl.value.trim() : "";

    const allItems = Array.isArray(data.items) ? data.items : [];
    const filtered = allItems.filter((it) => {
      if (catFilter && it.category !== catFilter) return false;
      if (query && !String(it.number || "").includes(query)) return false;
      return true;
    });

    if (countEl) {
      const totalAllTxt = fmtNumberStr(data.total_bet_all || "0");
      countEl.textContent =
        catFilter || query
          ? `แสดง ${filtered.length}/${allItems.length} เลข • ยอดแทงรวม ${totalAllTxt}`
          : `${allItems.length} เลข • ยอดแทงรวม ${totalAllTxt}`;
    }

    if (!allItems.length) {
      tbody.innerHTML = '<tr><td colspan="9" class="empty-cell">ยังไม่มีรายการเลขที่ยืนยันในงวดนี้</td></tr>';
      return;
    }
    if (!filtered.length) {
      tbody.innerHTML = '<tr><td colspan="9" class="empty-cell">ไม่พบตัวเลขตามเงื่อนไขที่กรอง</td></tr>';
      return;
    }

    tbody.innerHTML = filtered
      .map((it, idx) => {
        const isHighRisk = idx < 3 && toCents(it.potential_payout) > 0n;
        const customersTxt = Array.isArray(it.customers) && it.customers.length
          ? it.customers.join(", ")
          : "-";
        const restBadge = it.is_restricted
          ? '<span class="badge-restricted">เลขอั้น</span>'
          : '<span class="muted-text">-</span>';
        return `
          <tr class="${isHighRisk ? "risk-row-high" : ""}">
            <td><span class="risk-rank">${idx + 1}</span></td>
            <td><span class="cat-pill" style="background:${catColor(it.category)}">${esc(it.category)}</span></td>
            <td class="mono-input"><strong>${esc(it.number)}</strong></td>
            <td class="num">${esc(it.sheet_count)}</td>
            <td class="muted-text">${esc(customersTxt)}</td>
            <td class="num">${fmtNumberStr(it.total_bet)}</td>
            <td class="num">${fmtNumberStr(it.payout_rate)}</td>
            <td>${restBadge}</td>
            <td class="num ${isHighRisk ? "risk-payout-high" : ""}"><strong>${fmtNumberStr(it.potential_payout)}</strong></td>
          </tr>`;
      })
      .join("");
  }

  function formatDrawSummaryForLine(summary) {
    if (!summary || !summary.draw) return "";
    const d = summary.draw;
    const title = d.label ? `${d.draw_date} (${d.label})` : d.draw_date;
    const lines = [`📊 สรุปยอดงวด ${title}`];
    if (d.prize_1st_last3 || d.prize_bottom_2) {
      const p3 = d.prize_1st_last3 || "-";
      const p2b = d.prize_bottom_2 || "-";
      lines.push(`🏆 ผลรางวัล: 3บน ${p3} | 2ล่าง ${p2b}`);
    }
    lines.push(
      `รวมทั้งงวด: ${summary.sheet_count} ใบ (คำนวณแล้ว ${summary.calculated_sheet_count} ใบ)`,
      `ยอดซื้อ: ${fmtNumberStr(summary.total_gross)} | ส่วนลด: ${fmtNumberStr(summary.total_discount)} | สุทธิ: ${fmtNumberStr(summary.total_net_cost)}`,
      `ยอดถูกรางวัลรวม: ${fmtNumberStr(summary.total_payout)} บาท (${summary.winning_records} ขา)`
    );
    const agentCents = toCents(summary.agent_net_result);
    lines.push(
      `สรุปเจ้ามือ: ${agentCents >= 0n ? "กำไร +" : "จ่ายเพิ่ม "}${fmtNumberStr(summary.agent_net_result)} บาท`
    );

    const customers = summary.by_customer || [];
    if (customers.length) {
      lines.push("", "👤 สรุปแยกตามลูกค้า:");
      for (const c of customers) {
        const custNetCents = toCents(c.customer_net_result);
        const netLabel =
          custNetCents > 0n
            ? `ได้คืน +${fmtNumberStr(c.customer_net_result)}`
            : `จ่าย ${fmtNumberStr(c.customer_net_result)}`;
        const winTag = c.winning_records > 0 ? ` 🎉ถูก ${fmtNumberStr(c.total_payout)}` : " (ไม่ถูก)";
        lines.push(
          `• ${c.customer_name} (${c.sheet_count} ใบ): ซื้อ ${fmtNumberStr(c.total_gross)} | สุทธิ ${fmtNumberStr(c.total_net_cost)}${winTag} | ${netLabel}`
        );
        for (const s of c.sheets || []) {
          if (s.winners && s.winners.length) {
            const nums = s.winners
              .map((w) => `${w.category} ${w.number}=${fmtNumberStr(w.payout_amount)}`)
              .join(", ");
            lines.push(`   - ใบ #${s.sheet_id}: ถูก ${nums}`);
          }
        }
      }
    }
    return lines.join("\n");
  }

  async function copyTextToClipboard(text) {
    if (navigator.clipboard && window.isSecureContext) {
      await navigator.clipboard.writeText(text);
      return;
    }
    // Fallback for plain HTTP LAN URLs (e.g. http://192.168.1.x:8000)
    const ta = document.createElement("textarea");
    ta.value = text;
    ta.setAttribute("readonly", "");
    ta.style.position = "fixed";
    ta.style.left = "-9999px";
    document.body.appendChild(ta);
    ta.select();
    const ok = document.execCommand("copy");
    document.body.removeChild(ta);
    if (!ok) throw new Error("เบราว์เซอร์ไม่อนุญาตให้คัดลอกอัตโนมัติ");
  }

  function renderDrawSummary(summary) {
    state.selectedDrawSummary = summary || null;
    const titleEl = $("draw-summary-title");
    const countsEl = $("draw-summary-counts");
    const tbody = $("draw-summary-tbody");
    const custTbody = $("draw-summary-customers-tbody");
    const winnersSec = $("draw-summary-winners-section");
    const winnersTbody = $("draw-summary-winners-tbody");
    const profitCard = $("dsum-profit-card");
    const exportBtn = $("btn-export-draw-xlsx");
    const copyBtn = $("btn-copy-draw-line");

    if (!summary || !summary.draw) {
      titleEl.textContent = "ยังไม่เลือกงวด";
      countsEl.textContent = "0 แผ่น";
      $("dsum-gross").textContent = "0";
      $("dsum-discount").textContent = "0";
      $("dsum-net-cost").textContent = "0";
      $("dsum-payout").textContent = "0";
      $("dsum-profit").textContent = "0";
      $("dsum-profit-sub").textContent = "";
      profitCard.classList.remove("kpi-ok", "kpi-err");
      if (exportBtn) {
        exportBtn.href = "#";
        exportBtn.classList.add("disabled-link");
        exportBtn.setAttribute("aria-disabled", "true");
      }
      if (copyBtn) copyBtn.disabled = true;
      if (custTbody) {
        custTbody.innerHTML = '<tr><td colspan="9" class="empty-cell">เลือกงวดด้านบนเพื่อดูสรุปแยกตามลูกค้า</td></tr>';
      }
      tbody.innerHTML = '<tr><td colspan="10" class="empty-cell">เลือกงวดด้านบนเพื่อดูสรุปยอดรวมทั้งงวด</td></tr>';
      if (winnersSec) winnersSec.classList.add("hidden");
      if (winnersTbody) winnersTbody.innerHTML = "";
      return;
    }

    const d = summary.draw;
    titleEl.textContent = d.label ? `${d.draw_date} (${d.label})` : d.draw_date;
    countsEl.textContent = `ทั้งหมด ${summary.sheet_count} แผ่น • คำนวณแล้ว ${summary.calculated_sheet_count} แผ่น`;

    if (exportBtn) {
      exportBtn.href = `/api/draws/${d.id}/export/xlsx`;
      exportBtn.classList.remove("disabled-link");
      exportBtn.setAttribute("aria-disabled", "false");
    }
    if (copyBtn) copyBtn.disabled = false;

    $("dsum-gross").textContent = fmtNumberStr(summary.total_gross);
    $("dsum-discount").textContent = fmtNumberStr(summary.total_discount);
    $("dsum-net-cost").textContent = fmtNumberStr(summary.total_net_cost);
    $("dsum-payout").textContent = fmtNumberStr(summary.total_payout);

    const agentCents = toCents(summary.agent_net_result);
    const custCents = toCents(summary.customer_net_result);
    profitCard.classList.remove("kpi-ok", "kpi-err");
    profitCard.classList.add(agentCents >= 0n ? "kpi-ok" : "kpi-err");
    $("dsum-profit-label").textContent = agentCents >= 0n ? "กำไรเจ้ามือรวม (สุทธิ)" : "เจ้ามือจ่ายเพิ่มรวม (สุทธิ)";
    $("dsum-profit").textContent = `${agentCents > 0n ? "+" : ""}${fmtNumberStr(summary.agent_net_result)}`;
    $("dsum-profit-sub").textContent = `ฝั่งลูกค้ารวม: ${custCents > 0n ? "+" : ""}${fmtNumberStr(summary.customer_net_result)} • ถูกรางวัล ${summary.winning_records} ขา`;

    // 1. Per-customer table
    const customers = summary.by_customer || [];
    if (custTbody) {
      if (!customers.length) {
        custTbody.innerHTML = '<tr><td colspan="9" class="empty-cell">ยังไม่มีลูกค้าในงวดนี้</td></tr>';
      } else {
        custTbody.innerHTML = customers
          .map((c) => {
            const hasCalc = c.calculated_sheet_count > 0;
            const hasWin = Number(c.winning_records || 0) > 0;
            const cCustCents = toCents(c.customer_net_result);
            const cAgentCents = toCents(c.agent_net_result);
            const custNetCls = !hasCalc ? "muted-text" : cCustCents > 0n ? "text-ok" : "text-err";
            const agentNetCls = !hasCalc ? "muted-text" : cAgentCents >= 0n ? "text-ok" : "text-err";
            const custNetTxt = !hasCalc ? "-" : `${cCustCents > 0n ? "+" : ""}${fmtNumberStr(c.customer_net_result)}`;
            const agentNetTxt = !hasCalc ? "-" : `${cAgentCents > 0n ? "+" : ""}${fmtNumberStr(c.agent_net_result)}`;
            return `
              <tr class="${hasWin ? "row-winner" : ""}">
                <td><strong>${esc(c.customer_name)}</strong>${hasWin ? ' <span class="win-chip">ถูกรางวัล</span>' : ""}</td>
                <td class="num">${c.sheet_count}</td>
                <td class="num">${hasCalc ? fmtNumberStr(c.total_gross) : "-"}</td>
                <td class="num">${hasCalc ? fmtNumberStr(c.total_discount) : "-"}</td>
                <td class="num">${hasCalc ? fmtNumberStr(c.total_net_cost) : "-"}</td>
                <td class="num">${hasCalc ? esc(c.winning_records) : "-"}</td>
                <td class="num"><strong>${hasCalc ? fmtNumberStr(c.total_payout) : "-"}</strong></td>
                <td class="num ${custNetCls}">${custNetTxt}</td>
                <td class="num ${agentNetCls}">${agentNetTxt}</td>
              </tr>`;
          })
          .join("");
      }
    }

    // 2. Per-sheet table with winning number chips and 1-click Open button
    const rows = summary.by_sheet || [];
    if (!rows.length) {
      tbody.innerHTML = '<tr><td colspan="10" class="empty-cell">ยังไม่มีแผ่นหวยในงวดนี้</td></tr>';
    } else {
      tbody.innerHTML = rows
        .map((r) => {
          const sAgentCents = toCents(r.agent_net_result);
          const profitCls = !r.has_calculation ? "muted-text" : sAgentCents >= 0n ? "text-ok" : "text-err";
          const profitTxt = !r.has_calculation
            ? "-"
            : `${sAgentCents > 0n ? "+" : ""}${fmtNumberStr(r.agent_net_result)}`;
          const cust = r.customer_name ? esc(r.customer_name) : '<span class="muted-text">(ยังไม่ระบุ)</span>';
          const winnersList = r.winners || [];
          const hasWin = winnersList.length > 0;
          const winnersHtml = !r.has_calculation
            ? '<span class="muted-text">-</span>'
            : hasWin
              ? `<div class="win-chip-list">${winnersList
                  .map(
                    (w) =>
                      `<span class="win-chip" title="${esc(w.formula_text || "")}">${esc(w.category)} ${esc(w.number)} (${fmtNumberStr(w.payout_amount)})</span>`
                  )
                  .join("")}</div>`
              : '<span class="muted-text">ไม่ถูก</span>';
          return `
            <tr class="${hasWin ? "row-winner" : ""}">
              <td><span class="sheet-id-tag">#${r.sheet_id}</span></td>
              <td><strong>${cust}</strong> <span class="muted-text" style="font-size:11px">${esc(r.original_filename)}</span></td>
              <td><span class="status-badge status-${esc(r.status)}">${esc(r.status)}</span></td>
              <td>${winnersHtml}</td>
              <td class="num">${r.has_calculation ? fmtNumberStr(r.gross) : "-"}</td>
              <td class="num">${r.has_calculation ? fmtNumberStr(r.discount) : "-"}</td>
              <td class="num">${r.has_calculation ? fmtNumberStr(r.net_cost) : "-"}</td>
              <td class="num"><strong>${r.has_calculation ? fmtNumberStr(r.payout) : "-"}</strong></td>
              <td class="num ${profitCls}">${profitTxt}</td>
              <td class="actions-col">
                <button type="button" class="btn btn-primary btn-xs" data-open-draw-sheet="${r.sheet_id}">เปิดใบนี้</button>
              </td>
            </tr>`;
        })
        .join("");
    }

    // 3. Flat all-winners breakdown table
    const allWinners = summary.all_winners || [];
    if (winnersSec && winnersTbody) {
      if (allWinners.length > 0) {
        winnersSec.classList.remove("hidden");
        winnersTbody.innerHTML = allWinners
          .map(
            (w) => `
            <tr class="row-winner">
              <td><span class="sheet-id-tag">#${w.sheet_id}</span></td>
              <td><strong>${esc(w.customer_name)}</strong></td>
              <td>${esc(w.category)}</td>
              <td class="mono-input"><strong>${esc(w.number)}</strong></td>
              <td class="num">${fmtNumberStr(w.base_amount)}</td>
              <td class="muted-text">${esc(w.formula_text || "-")}</td>
              <td class="num text-ok"><strong>${fmtNumberStr(w.payout_amount)}</strong></td>
            </tr>`
          )
          .join("");
      } else {
        winnersSec.classList.add("hidden");
        winnersTbody.innerHTML = "";
      }
    }
  }

  function renderRestrictedTable(rows) {
    const tbody = $("restricted-tbody");
    if (!rows.length) {
      tbody.innerHTML = '<tr><td colspan="5" class="empty-cell">ยังไม่มีเลขอั้นในงวดนี้</td></tr>';
      return;
    }
    tbody.innerHTML = rows
      .map(
        (r) => `
        <tr>
          <td>${esc(r.category)}</td>
          <td class="mono-input"><strong>${esc(r.number)}</strong></td>
          <td class="num">${esc(r.payout_factor)}</td>
          <td class="muted-text">${esc(r.note || "-")}</td>
          <td class="actions-col">
            <button type="button" class="btn btn-danger-outline btn-xs" data-del-restricted="${r.id}">ลบ</button>
          </td>
        </tr>`
      )
      .join("");
  }

  function renderSettingsTab() {
    const sel = $("settings-draw-select");
    if (!state.selectedDrawId && state.draws.length) {
      state.selectedDrawId = state.draws[0].id;
    }
    sel.innerHTML = drawOptionsHtml(state.selectedDrawId, "-- เลือกงวด --");
    if (state.selectedDrawId) {
      loadSelectedDrawDetail(state.selectedDrawId);
    } else {
      loadSelectedDrawDetail(null);
    }
  }

  function renderRuleSetEditor() {
    const sel = $("settings-rule-select");
    sel.innerHTML = state.ruleSets
      .map((r) => `<option value="${r.id}" ${r.id === state.selectedRuleId ? "selected" : ""}>${esc(r.name)} (v${r.version})${r.is_default ? " [ค่าเริ่มต้น]" : ""}</option>`)
      .join("");
    const rule = state.ruleSets.find((r) => r.id === state.selectedRuleId);
    if (!rule) return;

    $("settings-rule-version").textContent = `v${rule.version}`;
    $("rule-name").value = rule.name;
    $("rule-odd-split").value = rule.odd_split_mode || "DECIMAL";

    const tbody = $("rules-categories-tbody");
    tbody.innerHTML = Object.entries(rule.rules || {})
      .map(([cat, cfg]) => {
        const isSplit = String(cfg.match_mode || "").toUpperCase() === "LAST3_SPLIT_50_50";
        const rateHtml = isSplit
          ? `<div class="dual-rate-cell">
               <label>ตรง <input type="text" data-rcat="${esc(cat)}" data-rfield="straight_payout_rate" value="${esc(cfg.straight_payout_rate ?? "500")}"></label>
               <label>โต๊ด <input type="text" data-rcat="${esc(cat)}" data-rfield="rumble_payout_rate" value="${esc(cfg.rumble_payout_rate ?? "100")}"></label>
             </div>`
          : `<input type="text" data-rcat="${esc(cat)}" data-rfield="payout_rate" value="${esc(cfg.payout_rate ?? "0")}">`;
        return `
          <tr>
            <td>
              <span class="cat-pill" style="background:${catColor(cat)}">${esc(cat)}</span>
              <div class="muted-text" style="font-size:11px">${esc(cfg.display_name || "")}</div>
            </td>
            <td class="num">${rateHtml}</td>
            <td class="num">
              <input type="text" data-rcat="${esc(cat)}" data-rfield="discount_pct" value="${esc(cfg.discount_pct ?? "0")}">
            </td>
          </tr>`;
      })
      .join("");
  }

  function initSettingsEvents() {
    $("draw-create-form").addEventListener("submit", async (e) => {
      e.preventDefault();
      const date = $("new-draw-date").value;
      const label = $("new-draw-label").value.trim();
      if (!date) return;
      try {
        const created = await apiFetch("/api/draws", {
          method: "POST",
          body: JSON.stringify({ draw_date: date, label }),
        });
        state.selectedDrawId = created.id;
        $("new-draw-label").value = "";
        await refreshDraws();
        renderSettingsTab();
        showToast(`สร้างงวด ${created.draw_date} สำเร็จ`, "ok");
      } catch (err) {
        showToast(`สร้างงวดไม่สำเร็จ: ${err.message}`, "err");
      }
    });

    $("settings-draw-select").addEventListener("change", (e) => {
      state.selectedDrawId = e.target.value ? Number(e.target.value) : null;
      loadSelectedDrawDetail(state.selectedDrawId);
    });

    $("btn-delete-draw").addEventListener("click", async () => {
      if (!state.selectedDrawId) return;
      const drawObj = state.draws.find((d) => d.id === state.selectedDrawId);
      const label = drawObj ? `${drawObj.draw_date}${drawObj.label ? ` (${drawObj.label})` : ""}` : `#${state.selectedDrawId}`;
      if (!confirm(`ต้องการลบงวด ${label} หรือไม่?\n(เลขอั้นของงวดนี้จะถูกลบไปด้วย และระบบจะเก็บข้อมูลเดิมไว้ในประวัติ Log)`)) return;
      try {
        await apiFetch(`/api/draws/${state.selectedDrawId}`, { method: "DELETE" });
        state.selectedDrawId = null;
        await refreshDraws();
        renderSettingsTab();
        refreshSheets();
        showToast(`ลบงวด ${label} และบันทึก Log แล้ว`, "ok");
      } catch (err) {
        showToast(`ลบงวดไม่สำเร็จ: ${err.message}`, "err");
      }
    });

    $("winning-form").addEventListener("submit", async (e) => {
      e.preventDefault();
      if (!state.selectedDrawId) {
        showToast("กรุณาเลือกหรือสร้างงวดก่อน", "warn");
        return;
      }
      try {
        const updated = await apiFetch(`/api/draws/${state.selectedDrawId}/winning`, {
          method: "PUT",
          body: JSON.stringify({
            prize_1st_last3: $("win-last3").value.trim() || null,
            prize_1st_last2: $("win-last2").value.trim() || null,
            prize_bottom_2: $("win-bottom2").value.trim() || null,
          }),
        });
        state.selectedDrawDetail = updated;
        const drawIdx = state.draws.findIndex((d) => Number(d.id) === Number(updated.id));
        if (drawIdx >= 0) {
          state.draws[drawIdx] = Object.assign({}, state.draws[drawIdx], updated);
        }
        $("win-last2").value = updated.prize_1st_last2 || "";
        $("settings-draw-status").textContent = updated.status;
        $("settings-draw-status").className = `status-badge status-${updated.status}`;
        showToast("บันทึกผลรางวัลเรียบร้อยแล้ว", "ok");
      } catch (err) {
        showToast(`บันทึกผลรางวัลไม่สำเร็จ: ${err.message}`, "err");
      }
    });

    $("btn-refresh-draw-summary").addEventListener("click", () => {
      if (state.selectedDrawId) loadSelectedDrawDetail(state.selectedDrawId);
    });

    const expCatFilter = $("exposure-category-filter");
    if (expCatFilter) {
      expCatFilter.addEventListener("change", () => renderDrawExposure());
    }
    const expSearchInput = $("exposure-search-input");
    if (expSearchInput) {
      expSearchInput.addEventListener("input", () => renderDrawExposure());
    }

    const cleanupCropsBtn = $("btn-cleanup-crops");
    if (cleanupCropsBtn) {
      cleanupCropsBtn.addEventListener("click", async () => {
        const statusEl = $("system-maint-status");
        const origText = cleanupCropsBtn.textContent;
        cleanupCropsBtn.disabled = true;
        cleanupCropsBtn.textContent = "กำลังล้างไฟล์...";
        try {
          const res = await apiFetch("/api/system/cleanup-crops", { method: "POST" });
          const freedBytes = Number(res.freed_bytes || 0);
          const freedLabel =
            freedBytes >= 1024 * 1024
              ? `${(freedBytes / (1024 * 1024)).toFixed(2)} MB`
              : `${(freedBytes / 1024).toFixed(1)} KB`;
          const msg = `ล้างไฟล์ครอปเก่าแล้ว ${res.removed_files} ไฟล์ (คืนพื้นที่ ${freedLabel})`;
          if (statusEl) statusEl.textContent = msg;
          showToast(msg, "ok");
        } catch (err) {
          showToast(`ล้างไฟล์ครอปไม่สำเร็จ: ${err.message}`, "err");
        } finally {
          cleanupCropsBtn.disabled = false;
          cleanupCropsBtn.textContent = origText;
        }
      });
    }

    // P0-2: 1-Click Batch Calculate All Sheets in Selected Draw
    const batchCalcBtns = Array.from(document.querySelectorAll("[data-batch-calc-draw]"));
    async function runBatchCalculateDraw() {
      if (!state.selectedDrawId) {
        showToast("กรุณาเลือกงวดหวยก่อนคำนวณทุกใบ", "warn");
        return;
      }
      const savedHtml = batchCalcBtns.map((b) => b.innerHTML);
      batchCalcBtns.forEach((b) => {
        b.disabled = true;
        b.innerHTML = '<span class="btn-spinner" aria-hidden="true"></span><span>กำลังคำนวณทุกใบ...</span>';
      });
      try {
        const res = await apiFetch(`/api/draws/${state.selectedDrawId}/calculate-all`, {
          method: "POST",
        });
        if (res && res.summary) {
          renderDrawSummary(res.summary);
        } else {
          await loadSelectedDrawDetail(state.selectedDrawId);
        }
        await refreshSheets();
        const errCnt = Array.isArray(res.errors) ? res.errors.length : 0;
        const errSuffix = errCnt > 0 ? ` • พบข้อผิดพลาด ${errCnt} ใบ` : "";
        showToast(
          `คำนวณสำเร็จ ${res.calculated_count} ใบ (ข้าม ${res.skipped_count} ใบ)${errSuffix}`,
          errCnt > 0 ? "warn" : "ok",
          5500
        );
      } catch (err) {
        if (!err.isNetworkError) {
          showToast(`คำนวณทุกใบไม่สำเร็จ: ${err.message}`, "err", 6000);
        }
      } finally {
        batchCalcBtns.forEach((b, i) => {
          b.disabled = false;
          b.innerHTML = savedHtml[i];
        });
      }
    }
    batchCalcBtns.forEach((b) => b.addEventListener("click", runBatchCalculateDraw));

    const copyLineBtn = $("btn-copy-draw-line");
    if (copyLineBtn) {
      copyLineBtn.addEventListener("click", async () => {
        const text = formatDrawSummaryForLine(state.selectedDrawSummary);
        if (!text) {
          showToast("กรุณาเลือกงวดก่อนคัดลอกสรุป", "warn");
          return;
        }
        try {
          await copyTextToClipboard(text);
          showToast("คัดลอกสรุปยอดส่ง LINE เรียบร้อยแล้ว", "ok");
        } catch (err) {
          showToast(`คัดลอกไม่สำเร็จ: ${err.message}`, "err");
        }
      });
    }

    $("draw-summary-tbody").addEventListener("click", (e) => {
      const btn = e.target.closest("[data-open-draw-sheet]");
      if (!btn) return;
      openSheet(Number(btn.dataset.openDrawSheet), "verify");
    });

    $("restricted-form").addEventListener("submit", async (e) => {
      e.preventDefault();
      if (!state.selectedDrawId) {
        showToast("กรุณาเลือกงวดก่อนเพิ่มเลขอั้น", "warn");
        return;
      }
      const rawTokens = $("rest-number").value
        .split(/[\s,]+/)
        .map((t) => t.trim())
        .filter(Boolean);
      const numbers = rawTokens.filter((t) => /^\d+$/.test(t));
      const invalid = rawTokens.filter((t) => !/^\d+$/.test(t));
      if (!numbers.length) {
        showToast("กรุณากรอกตัวเลขที่ถูกต้อง (เช่น 12, 21, 59, 95)", "warn");
        return;
      }
      const btn = $("btn-add-restricted");
      btn.disabled = true;
      const cat = $("rest-category").value;
      const factor = $("rest-factor").value.trim();
      const note = $("rest-note").value.trim();
      let addedCount = 0;
      try {
        for (const num of numbers) {
          await apiFetch(`/api/draws/${state.selectedDrawId}/restricted`, {
            method: "POST",
            body: JSON.stringify({
              category: cat,
              number: num,
              payout_factor: factor,
              note,
            }),
          });
          addedCount += 1;
        }
        $("rest-number").value = "";
        $("rest-note").value = "";
        await loadSelectedDrawDetail(state.selectedDrawId);
        const warnSuffix = invalid.length ? ` (ข้ามค่าที่ไม่ใช่ตัวเลข: ${invalid.join(", ")})` : "";
        showToast(`เพิ่ม/อัปเดตเลขอั้นแล้ว ${addedCount} เลข${warnSuffix}`, "ok");
      } catch (err) {
        showToast(`บันทึกเลขอั้นไม่สำเร็จ (สำเร็จไปแล้ว ${addedCount} เลข): ${err.message}`, "err");
      } finally {
        btn.disabled = false;
      }
    });

    $("restricted-tbody").addEventListener("click", async (e) => {
      const btn = e.target.closest("[data-del-restricted]");
      if (!btn || !state.selectedDrawId) return;
      const rid = Number(btn.dataset.delRestricted);
      try {
        await apiFetch(`/api/draws/${state.selectedDrawId}/restricted/${rid}`, { method: "DELETE" });
        await loadSelectedDrawDetail(state.selectedDrawId);
        showToast("ลบเลขอั้นเรียบร้อยแล้ว", "ok");
      } catch (err) {
        showToast(`ลบเลขอั้นไม่สำเร็จ: ${err.message}`, "err");
      }
    });

    $("settings-rule-select").addEventListener("change", (e) => {
      state.selectedRuleId = Number(e.target.value);
      renderRuleSetEditor();
    });

    $("rule-edit-form").addEventListener("submit", async (e) => {
      e.preventDefault();
      const rule = state.ruleSets.find((r) => r.id === state.selectedRuleId);
      if (!rule) return;

      // Deep-clone existing rules to preserve aliases/digits/match_mode metadata
      const nextRules = JSON.parse(JSON.stringify(rule.rules || {}));
      document.querySelectorAll("#rules-categories-tbody input[data-rcat]").forEach((inp) => {
        const cat = inp.dataset.rcat;
        const field = inp.dataset.rfield;
        if (nextRules[cat]) {
          nextRules[cat][field] = inp.value.trim();
        }
      });

      try {
        const updated = await apiFetch(`/api/rules/${rule.id}`, {
          method: "PUT",
          body: JSON.stringify({
            name: $("rule-name").value.trim(),
            odd_split_mode: $("rule-odd-split").value,
            rules: nextRules,
          }),
        });
        await refreshRuleSets();
        state.selectedRuleId = updated.id;
        renderRuleSetEditor();
        showToast(`บันทึกกติกา "${updated.name}" (v${updated.version}) เรียบร้อยแล้ว`, "ok");
      } catch (err) {
        showToast(`บันทึกกติกาไม่สำเร็จ: ${err.message}`, "err");
      }
    });
  }

  // -------------------------------------------------------------------------
  // Audit Log Modal
  // -------------------------------------------------------------------------
  async function loadAndRenderAuditLogs() {
    const tbody = $("audit-logs-tbody");
    const entityType = $("audit-entity-filter").value;
    const qs = new URLSearchParams({ limit: "100" });
    if (entityType) qs.set("entity_type", entityType);
    tbody.innerHTML = '<tr><td colspan="5" class="empty-cell">กำลังโหลดประวัติ...</td></tr>';
    try {
      const logs = await apiFetch(`/api/audit-logs?${qs.toString()}`);
      if (!logs.length) {
        tbody.innerHTML = '<tr><td colspan="5" class="empty-cell">ยังไม่มีประวัติการแก้ไขหรือลบ</td></tr>';
        return;
      }
      tbody.innerHTML = logs
        .map((log) => {
          const hasDetails = log.before !== null || log.after !== null;
          const beforeTxt = log.before !== null ? JSON.stringify(log.before, null, 2) : "(ไม่มี)";
          const afterTxt = log.after !== null ? JSON.stringify(log.after, null, 2) : "(ถูกลบ / ไม่มี)";
          const toggleBtn = hasDetails
            ? `<button type="button" class="btn btn-secondary btn-xs" data-toggle-audit-detail="${log.id}">ดูรายละเอียด</button>`
            : '<span class="muted-text">-</span>';
          const detailRow = hasDetails
            ? `<tr class="audit-detail-row hidden" id="audit-detail-${log.id}">
                 <td colspan="5">
                   <div class="audit-diff-grid">
                     <div class="audit-diff-panel">
                       <div class="audit-diff-label">ก่อน (Before)</div>
                       <pre class="audit-json-pre">${esc(beforeTxt)}</pre>
                     </div>
                     <div class="audit-diff-panel">
                       <div class="audit-diff-label">หลัง (After)</div>
                       <pre class="audit-json-pre">${esc(afterTxt)}</pre>
                     </div>
                   </div>
                 </td>
               </tr>`
            : "";
          return `
            <tr>
              <td class="muted-text" style="white-space:nowrap">${esc(fmtDateTime(log.created_at))}</td>
              <td><span class="action-badge action-${esc(log.action)}">${esc(log.action)}</span></td>
              <td class="mono-input" style="font-size:11.5px">${esc(log.entity_type)}${log.entity_id !== null && log.entity_id !== undefined ? ` #${log.entity_id}` : ""}</td>
              <td>${esc(log.summary || "-")}</td>
              <td class="actions-col">${toggleBtn}</td>
            </tr>
            ${detailRow}
          `;
        })
        .join("");
    } catch (err) {
      tbody.innerHTML = `<tr><td colspan="5" class="empty-cell">โหลดประวัติไม่สำเร็จ: ${esc(err.message)}</td></tr>`;
    }
  }

  function initAuditLogModalEvents() {
    const modal = $("audit-log-modal");
    $("btn-open-audit-logs").addEventListener("click", () => {
      modal.classList.remove("hidden");
      loadAndRenderAuditLogs();
    });
    $("btn-close-audit-logs").addEventListener("click", () => {
      modal.classList.add("hidden");
    });
    $("btn-refresh-audit-logs").addEventListener("click", loadAndRenderAuditLogs);
    $("audit-entity-filter").addEventListener("change", loadAndRenderAuditLogs);
    modal.addEventListener("click", (e) => {
      if (e.target === modal) modal.classList.add("hidden");
    });
    $("audit-logs-tbody").addEventListener("click", (e) => {
      const btn = e.target.closest("[data-toggle-audit-detail]");
      if (!btn) return;
      const row = $(`audit-detail-${btn.dataset.toggleAuditDetail}`);
      if (!row) return;
      const isHidden = row.classList.toggle("hidden");
      btn.textContent = isHidden ? "ดูรายละเอียด" : "ซ่อนรายละเอียด";
    });
  }

  function initCropZoomModalEvents() {
    const modal = $("crop-zoom-modal");
    $("btn-close-crop-zoom").addEventListener("click", () => {
      modal.classList.add("hidden");
    });
    modal.addEventListener("click", (e) => {
      if (e.target === modal) modal.classList.add("hidden");
    });
  }

  // -------------------------------------------------------------------------
  // Global Keyboard Shortcuts
  // -------------------------------------------------------------------------
  function initGlobalEvents() {
    document.querySelectorAll(".tab-btn").forEach((btn) => {
      btn.addEventListener("click", () => switchTab(btn.dataset.tab));
    });
    document.body.addEventListener("click", (e) => {
      const goto = e.target.closest("[data-goto-tab]");
      if (goto) switchTab(goto.dataset.gotoTab);
    });

    window.addEventListener("keydown", (e) => {
      if (e.key === "Escape") {
        if (!$("crop-zoom-modal").classList.contains("hidden")) {
          $("crop-zoom-modal").classList.add("hidden");
          return;
        }
        if (!$("audit-log-modal").classList.contains("hidden")) {
          $("audit-log-modal").classList.add("hidden");
          return;
        }
      }

      const tag = (e.target && e.target.tagName) || "";
      const isTyping = tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT" || e.target.isContentEditable;

      // F8 works anywhere in Verify tab (even inside an input!)
      if (e.key === "F8" && state.activeTab === "verify") {
        e.preventDefault();
        jumpToNextError();
        return;
      }

      if (isTyping) return;

      if (state.activeTab === "mapper") {
        if (CATEGORY_HOTKEYS[e.key]) {
          e.preventDefault();
          setBrushCategory(CATEGORY_HOTKEYS[e.key]);
        } else if (e.key === "Delete" || e.key === "Backspace") {
          if (state.mapper && state.mapper.deleteSelected()) {
            e.preventDefault();
          }
        }
      }
    });
  }

  // -------------------------------------------------------------------------
  // Boot
  // -------------------------------------------------------------------------
  async function boot() {
    initGlobalEvents();
    initAuditLogModalEvents();
    initCropZoomModalEvents();
    initInboxEvents();
    initMapperEvents();
    initVerifyEvents();
    initSettingsEvents();

    // Default today's date in New Draw form
    const today = new Date();
    const pad = (n) => String(n).padStart(2, "0");
    $("new-draw-date").value = `${today.getFullYear()}-${pad(today.getMonth() + 1)}-${pad(today.getDate())}`;

    await Promise.all([loadSystemInfo(), refreshDraws(), refreshRuleSets(), refreshSheets()]);
    renderMapperVisibility();
    renderVerifyVisibility();
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", boot);
  } else {
    boot();
  }
})();

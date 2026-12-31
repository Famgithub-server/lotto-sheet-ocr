/**
 * Interactive HTML5 Canvas Zone-Mapper for Lotto Sheet OCR.
 * Pure Vanilla JS with zero dependencies, keeping RAM usage minimal.
 *
 * All zone coordinates are stored normalized (0.0 .. 1.0):
 *   { label, category, x, y, w, h, split_ratio, expected_subtotal, row_count_hint, mode }
 */
(function (global) {
  "use strict";

  const CATEGORY_COLORS = {
    "ท้ายที่ 1": "#2563eb",
    "โต๊ดท้าย": "#ea580c",
    "ท้าย+โต๊ดท้าย": "#7c3aed",
    "บน": "#16a34a",
    "ล่าง": "#0d9488",
  };

  function getCategoryColor(category) {
    return CATEGORY_COLORS[category] || "#475569";
  }

  function hexToRgba(hex, alpha) {
    const clean = (hex || "#475569").replace("#", "");
    const num = parseInt(clean, 16);
    const r = (num >> 16) & 255;
    const g = (num >> 8) & 255;
    const b = num & 255;
    return `rgba(${r}, ${g}, ${b}, ${alpha})`;
  }

  function clamp(val, min, max) {
    return Math.max(min, Math.min(max, val));
  }

  function findNearest(arr, target) {
    if (!arr || !arr.length) return target;
    let best = arr[0];
    let bestDist = Math.abs(arr[0] - target);
    for (let i = 1; i < arr.length; i += 1) {
      const d = Math.abs(arr[i] - target);
      if (d < bestDist) {
        best = arr[i];
        bestDist = d;
      }
    }
    return best;
  }

  class ZoneMapperCanvas {
    constructor(canvas, options = {}) {
      this.canvas = canvas;
      this.ctx = canvas.getContext("2d");
      this.onChange = options.onChange || (() => {});
      this.onSelect = options.onSelect || (() => {});

      this.img = null;
      this.imgUrl = null;
      this.zones = [];
      this.selectedIndex = -1;
      this.activeCategory = "ท้ายที่ 1";
      this.drawMode = "FREEHAND"; // "FREEHAND" | "GRID_SNAP"
      this.gridData = null; // { x_lines, y_lines, column_pairs, bounds }
      this.zoom = "fit"; // "fit" or numeric scale string/number

      // Pointer drag state
      this.dragState = null; // { kind: 'draw'|'divider'|'resize', ... }
      this.draftZone = null;
      this.rafPending = false;

      // Display sizing
      this.displayW = 900;
      this.displayH = 600;

      this._bindEvents();
    }

    _bindEvents() {
      this._onPointerDown = (e) => this._handlePointerDown(e);
      this._onPointerMove = (e) => this._handlePointerMove(e);
      this._onPointerUp = (e) => this._handlePointerUp(e);
      this._onResize = () => this.fitToContainer();

      this.canvas.addEventListener("pointerdown", this._onPointerDown);
      this.canvas.addEventListener("pointermove", this._onPointerMove);
      this.canvas.addEventListener("pointerup", this._onPointerUp);
      this.canvas.addEventListener("pointercancel", this._onPointerUp);
      window.addEventListener("resize", this._onResize);
    }

    destroy() {
      this.canvas.removeEventListener("pointerdown", this._onPointerDown);
      this.canvas.removeEventListener("pointermove", this._onPointerMove);
      this.canvas.removeEventListener("pointerup", this._onPointerUp);
      this.canvas.removeEventListener("pointercancel", this._onPointerUp);
      window.removeEventListener("resize", this._onResize);
    }

    loadImage(url) {
      return new Promise((resolve, reject) => {
        if (!url) {
          this.img = null;
          this.imgUrl = null;
          this.scheduleRender();
          resolve();
          return;
        }
        const img = new Image();
        img.onload = () => {
          this.img = img;
          this.imgUrl = url;
          this.fitToContainer();
          resolve();
        };
        img.onerror = (err) => reject(err);
        img.src = url;
      });
    }

    setZones(zones, selectedIndex = -1) {
      this.zones = Array.isArray(zones)
        ? zones.map((z, i) => ({
            zone_order: z.zone_order != null ? z.zone_order : i,
            label: z.label || `Zone ${i + 1}`,
            category: z.category || this.activeCategory,
            x: Number(z.x) || 0,
            y: Number(z.y) || 0,
            w: Number(z.w) || 0.1,
            h: Number(z.h) || 0.1,
            split_ratio: z.split_ratio != null ? clamp(Number(z.split_ratio), 0.1, 0.9) : 0.55,
            expected_subtotal:
              z.expected_subtotal !== undefined && z.expected_subtotal !== null && z.expected_subtotal !== ""
                ? Number(z.expected_subtotal)
                : null,
            row_count_hint:
              z.row_count_hint !== undefined && z.row_count_hint !== null && z.row_count_hint !== ""
                ? Number(z.row_count_hint)
                : null,
            mode: z.mode || "FREEHAND",
          }))
        : [];
      this.selectedIndex = selectedIndex < this.zones.length ? selectedIndex : -1;
      this.scheduleRender();
    }

    getZones() {
      return this.zones;
    }

    setSelectedIndex(index) {
      this.selectedIndex = index >= 0 && index < this.zones.length ? index : -1;
      this.scheduleRender();
    }

    setActiveCategory(category) {
      this.activeCategory = category;
    }

    setDrawMode(mode) {
      this.drawMode = mode === "GRID_SNAP" ? "GRID_SNAP" : "FREEHAND";
      this.scheduleRender();
    }

    setGridData(gridData) {
      this.gridData = gridData || null;
      this.scheduleRender();
    }

    setZoom(zoom) {
      this.zoom = zoom || "fit";
      this.fitToContainer();
    }

    deleteSelected() {
      if (this.selectedIndex < 0 || this.selectedIndex >= this.zones.length) return false;
      this.zones.splice(this.selectedIndex, 1);
      this.zones.forEach((z, idx) => {
        z.zone_order = idx;
      });
      this.selectedIndex = Math.min(this.selectedIndex, this.zones.length - 1);
      this.scheduleRender();
      this.onChange(this.zones, this.selectedIndex);
      return true;
    }

    fitToContainer() {
      if (!this.img) return;
      const parent = this.canvas.parentElement;
      const availW = parent ? Math.max(320, parent.clientWidth - 4) : 900;
      const natW = this.img.naturalWidth || 900;
      const natH = this.img.naturalHeight || 600;

      let targetW;
      if (this.zoom === "fit") {
        targetW = availW;
      } else {
        const scale = parseFloat(this.zoom) || 1;
        targetW = Math.max(320, Math.round(availW * scale));
      }
      const targetH = Math.max(100, Math.round((natH / natW) * targetW));

      // Cap DPR at 2 to avoid huge backing buffers on 4 GB RAM laptops
      const dpr = Math.min(window.devicePixelRatio || 1, 2);
      this.displayW = targetW;
      this.displayH = targetH;

      this.canvas.style.width = `${targetW}px`;
      this.canvas.style.height = `${targetH}px`;
      this.canvas.width = Math.round(targetW * dpr);
      this.canvas.height = Math.round(targetH * dpr);
      this.ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      this.scheduleRender();
    }

    _toNormalized(clientX, clientY) {
      const rect = this.canvas.getBoundingClientRect();
      return {
        nx: clamp((clientX - rect.left) / rect.width, 0, 1),
        ny: clamp((clientY - rect.top) / rect.height, 0, 1),
        px: clientX - rect.left,
        py: clientY - rect.top,
      };
    }

    _hitTest(px, py) {
      const w = this.displayW;
      const h = this.displayH;

      // Check handles on top-most zones first
      for (let i = this.zones.length - 1; i >= 0; i -= 1) {
        const z = this.zones[i];
        const zx = z.x * w;
        const zy = z.y * h;
        const zw = z.w * w;
        const zh = z.h * h;
        const splitX = zx + zw * z.split_ratio;

        // Vertical divider handle (generous hit area for easy dragging)
        if (Math.abs(px - splitX) <= 8 && py >= zy + 4 && py <= zy + zh - 4) {
          return { kind: "divider", index: i };
        }

        // Edge resize handles on currently selected zone
        if (i === this.selectedIndex) {
          if (Math.abs(py - zy) <= 6 && px >= zx && px <= zx + zw) {
            return { kind: "resize", edge: "top", index: i };
          }
          if (Math.abs(py - (zy + zh)) <= 6 && px >= zx && px <= zx + zw) {
            return { kind: "resize", edge: "bottom", index: i };
          }
          if (Math.abs(px - zx) <= 6 && py >= zy && py <= zy + zh) {
            return { kind: "resize", edge: "left", index: i };
          }
          if (Math.abs(px - (zx + zw)) <= 6 && py >= zy && py <= zy + zh) {
            return { kind: "resize", edge: "right", index: i };
          }
        }
      }

      // Zone body selection
      for (let i = this.zones.length - 1; i >= 0; i -= 1) {
        const z = this.zones[i];
        const zx = z.x * w;
        const zy = z.y * h;
        const zw = z.w * w;
        const zh = z.h * h;
        if (px >= zx && px <= zx + zw && py >= zy && py <= zy + zh) {
          return { kind: "zone", index: i };
        }
      }
      return null;
    }

    _snapToGrid(startX, startY, curX, curY) {
      const g = this.gridData;
      if (!g || (!g.column_pairs?.length && (!g.x_lines?.length || !g.y_lines?.length))) {
        return {
          x: Math.min(startX, curX),
          y: Math.min(startY, curY),
          w: Math.abs(curX - startX),
          h: Math.abs(curY - startY),
          split_ratio: 0.55,
          row_count_hint: null,
          mode: "FREEHAND",
        };
      }

      const rawLeft = Math.min(startX, curX);
      const rawRight = Math.max(startX, curX);
      const rawTop = Math.min(startY, curY);
      const rawBottom = Math.max(startY, curY);

      // Snap vertically to containing detected horizontal grid lines so multi-row drags span cleanly
      let snapTop = rawTop;
      let snapBottom = rawBottom;
      let rowCountHint = null;
      if (g.y_lines && g.y_lines.length >= 2) {
        const yLines = [...g.y_lines].map(Number).sort((a, b) => a - b);

        // Top boundary: last horizontal line at or above min(startY, curY)
        let startRowIdx = 0;
        for (let i = 0; i < yLines.length - 1; i += 1) {
          if (yLines[i] <= rawTop) {
            startRowIdx = i;
          } else {
            break;
          }
        }

        // Bottom boundary: first horizontal line at or below max(startY, curY)
        let endRowIdx = yLines.length - 1;
        for (let i = startRowIdx + 1; i < yLines.length; i += 1) {
          if (yLines[i] >= rawBottom) {
            endRowIdx = i;
            break;
          }
        }

        if (endRowIdx <= startRowIdx) {
          endRowIdx = Math.min(yLines.length - 1, startRowIdx + 1);
        }

        snapTop = yLines[startRowIdx];
        snapBottom = yLines[endRowIdx];
        rowCountHint = endRowIdx - startRowIdx;
      }

      // Snap horizontally to the detected [Number | Price] column pair containing startX
      let snapX = rawLeft;
      let snapW = rawRight - rawLeft;
      let splitRatio = 0.55;

      if (g.column_pairs && g.column_pairs.length > 0) {
        let bestPair = g.column_pairs.find(
          (pair) => startX >= pair.x && startX <= pair.x + pair.w
        );
        if (!bestPair) {
          bestPair = g.column_pairs[0];
          let bestDist = Infinity;
          for (const pair of g.column_pairs) {
            const pCenter = pair.x + pair.w / 2;
            const dist = Math.abs(startX - pCenter);
            if (dist < bestDist) {
              bestDist = dist;
              bestPair = pair;
            }
          }
        }
        snapX = bestPair.x;
        snapW = bestPair.w;
        splitRatio = clamp(Number(bestPair.split_ratio) || 0.55, 0.15, 0.85);
      } else if (g.x_lines && g.x_lines.length >= 2) {
        const sx1 = findNearest(g.x_lines, rawLeft);
        const sx2 = findNearest(g.x_lines, rawRight);
        if (sx2 > sx1) {
          snapX = sx1;
          snapW = sx2 - sx1;
        }
      }

      const clampedX = clamp(snapX, 0, 0.99);
      const clampedY = clamp(snapTop, 0, 0.99);
      return {
        x: clampedX,
        y: clampedY,
        w: clamp(snapW, 0.01, 1 - clampedX),
        h: clamp(snapBottom - snapTop, 0.01, 1 - clampedY),
        split_ratio: splitRatio,
        row_count_hint: rowCountHint,
        mode: "GRID_SNAP",
      };
    }

    _updateCursor(px, py) {
      if (this.dragState) return;
      const hit = this._hitTest(px, py);
      if (!hit) {
        this.canvas.style.cursor = "crosshair";
      } else if (hit.kind === "divider") {
        this.canvas.style.cursor = "col-resize";
      } else if (hit.kind === "resize") {
        this.canvas.style.cursor = hit.edge === "top" || hit.edge === "bottom" ? "ns-resize" : "ew-resize";
      } else {
        this.canvas.style.cursor = "pointer";
      }
    }

    _handlePointerDown(e) {
      if (!this.img || e.button !== 0) return;
      const { nx, ny, px, py } = this._toNormalized(e.clientX, e.clientY);
      const hit = this._hitTest(px, py);

      // In Grid-Snap mode, dragging inside an empty area OR even across a column draws a new zone;
      // clicking divider/resize handle always edits that zone.
      if (hit && hit.kind === "divider") {
        this.selectedIndex = hit.index;
        this.onSelect(this.selectedIndex);
        this.dragState = { kind: "divider", index: hit.index };
        this.canvas.setPointerCapture(e.pointerId);
        this.scheduleRender();
        return;
      }

      if (hit && hit.kind === "resize") {
        this.dragState = { kind: "resize", index: hit.index, edge: hit.edge };
        this.canvas.setPointerCapture(e.pointerId);
        return;
      }

      // Clicking a zone selects it unless user drags a box starting inside (allow easy selection first)
      if (hit && hit.kind === "zone") {
        this.selectedIndex = hit.index;
        this.onSelect(this.selectedIndex);
        this.scheduleRender();
        return;
      }

      // Start drawing a new zone
      this.dragState = { kind: "draw", startX: nx, startY: ny };
      this.draftZone = {
        x: nx,
        y: ny,
        w: 0,
        h: 0,
        split_ratio: 0.55,
        category: this.activeCategory,
        mode: this.drawMode,
      };
      this.canvas.setPointerCapture(e.pointerId);
      this.scheduleRender();
    }

    _handlePointerMove(e) {
      if (!this.img) return;
      const { nx, ny, px, py } = this._toNormalized(e.clientX, e.clientY);

      if (!this.dragState) {
        this._updateCursor(px, py);
        return;
      }

      if (this.dragState.kind === "divider") {
        const z = this.zones[this.dragState.index];
        if (z && z.w > 0) {
          z.split_ratio = clamp((nx - z.x) / z.w, 0.1, 0.9);
          this.scheduleRender();
        }
        return;
      }

      if (this.dragState.kind === "resize") {
        const z = this.zones[this.dragState.index];
        if (!z) return;
        const minSize = 0.015;
        if (this.dragState.edge === "top") {
          const bottom = z.y + z.h;
          const newY = clamp(ny, 0, bottom - minSize);
          z.h = bottom - newY;
          z.y = newY;
        } else if (this.dragState.edge === "bottom") {
          z.h = clamp(ny - z.y, minSize, 1 - z.y);
        } else if (this.dragState.edge === "left") {
          const right = z.x + z.w;
          const newX = clamp(nx, 0, right - minSize);
          z.w = right - newX;
          z.x = newX;
        } else if (this.dragState.edge === "right") {
          z.w = clamp(nx - z.x, minSize, 1 - z.x);
        }
        this.scheduleRender();
        return;
      }

      if (this.dragState.kind === "draw") {
        if (this.drawMode === "GRID_SNAP" && this.gridData) {
          const snapped = this._snapToGrid(this.dragState.startX, this.dragState.startY, nx, ny);
          this.draftZone = {
            ...snapped,
            category: this.activeCategory,
          };
        } else {
          const x = Math.min(this.dragState.startX, nx);
          const y = Math.min(this.dragState.startY, ny);
          const w = Math.abs(nx - this.dragState.startX);
          const h = Math.abs(ny - this.dragState.startY);
          this.draftZone = {
            x,
            y,
            w,
            h,
            split_ratio: 0.55,
            row_count_hint: null,
            category: this.activeCategory,
            mode: "FREEHAND",
          };
        }
        this.scheduleRender();
      }
    }

    _handlePointerUp(e) {
      if (!this.dragState) return;
      try {
        this.canvas.releasePointerCapture(e.pointerId);
      } catch (_err) {
        // Ignore if not captured
      }

      const kind = this.dragState.kind;
      this.dragState = null;

      if (kind === "divider" || kind === "resize") {
        this.onChange(this.zones, this.selectedIndex);
        this.scheduleRender();
        return;
      }

      if (kind === "draw" && this.draftZone) {
        const dz = this.draftZone;
        this.draftZone = null;
        // Ignore tiny accidental clicks
        if (dz.w >= 0.015 && dz.h >= 0.015) {
          const nextNum = this.zones.length + 1;
          const newZone = {
            zone_order: this.zones.length,
            label: `โซน ${nextNum}`,
            category: dz.category || this.activeCategory,
            x: Number(dz.x.toFixed(5)),
            y: Number(dz.y.toFixed(5)),
            w: Number(dz.w.toFixed(5)),
            h: Number(dz.h.toFixed(5)),
            split_ratio: Number((dz.split_ratio || 0.55).toFixed(4)),
            expected_subtotal: null,
            row_count_hint: dz.row_count_hint != null ? Number(dz.row_count_hint) : null,
            mode: dz.mode || "FREEHAND",
          };
          this.zones.push(newZone);
          this.selectedIndex = this.zones.length - 1;
          this.onChange(this.zones, this.selectedIndex);
        }
        this.scheduleRender();
      }
    }

    scheduleRender() {
      if (this.rafPending) return;
      this.rafPending = true;
      requestAnimationFrame(() => {
        this.rafPending = false;
        this.render();
      });
    }

    render() {
      const ctx = this.ctx;
      const w = this.displayW;
      const h = this.displayH;
      ctx.clearRect(0, 0, w, h);

      if (!this.img) {
        ctx.fillStyle = "#e2e8f0";
        ctx.fillRect(0, 0, w, h);
        ctx.fillStyle = "#475569";
        ctx.font = "14px sans-serif";
        ctx.textAlign = "center";
        ctx.fillText("ไม่มีภาพตัวอย่าง", w / 2, h / 2);
        return;
      }

      // Base sheet preview
      ctx.drawImage(this.img, 0, 0, w, h);

      // Subtle cyan grid overlay when detected grid data exists
      if (this.gridData) {
        ctx.save();
        ctx.strokeStyle = this.drawMode === "GRID_SNAP" ? "rgba(6, 182, 212, 0.72)" : "rgba(6, 182, 212, 0.28)";
        ctx.lineWidth = this.drawMode === "GRID_SNAP" ? 1.25 : 1;

        for (const xl of this.gridData.x_lines || []) {
          const x = Math.round(xl * w) + 0.5;
          ctx.beginPath();
          ctx.moveTo(x, 0);
          ctx.lineTo(x, h);
          ctx.stroke();
        }
        for (const yl of this.gridData.y_lines || []) {
          const y = Math.round(yl * h) + 0.5;
          ctx.beginPath();
          ctx.moveTo(0, y);
          ctx.lineTo(w, y);
          ctx.stroke();
        }

        if (this.drawMode === "GRID_SNAP" && this.gridData.column_pairs?.length) {
          ctx.font = "bold 11px sans-serif";
          ctx.textAlign = "center";
          ctx.textBaseline = "middle";
          this.gridData.column_pairs.forEach((p, idx) => {
            const cx = (p.x + p.w / 2) * w;
            const cy = Math.max(12, p.y * h - 11);
            ctx.fillStyle = "rgba(8, 145, 178, 0.9)";
            ctx.fillRect(cx - 14, cy - 8, 28, 16);
            ctx.fillStyle = "#fff";
            ctx.fillText(`C${idx + 1}`, cx, cy);
          });
        }
        ctx.restore();
      }

      // Draw saved zones
      this.zones.forEach((z, idx) => {
        this._drawZone(ctx, z, idx, w, h, idx === this.selectedIndex, false);
      });

      // Draw live drag preview
      if (this.draftZone && this.draftZone.w > 0.004 && this.draftZone.h > 0.004) {
        this._drawZone(ctx, this.draftZone, -1, w, h, true, true);
      }
    }

    _drawZone(ctx, z, idx, w, h, isSelected, isDraft) {
      const color = getCategoryColor(z.category);
      const zx = z.x * w;
      const zy = z.y * h;
      const zw = z.w * w;
      const zh = z.h * h;
      const splitX = zx + zw * clamp(z.split_ratio || 0.55, 0.1, 0.9);

      ctx.save();
      // Fill
      ctx.fillStyle = hexToRgba(color, isDraft ? 0.25 : isSelected ? 0.2 : 0.12);
      ctx.fillRect(zx, zy, zw, zh);

      // Border
      ctx.strokeStyle = color;
      ctx.lineWidth = isSelected ? 3 : 2;
      if (isDraft) {
        ctx.setLineDash([6, 4]);
      }
      ctx.strokeRect(zx, zy, zw, zh);
      ctx.setLineDash([]);

      // Vertical center divider separating [Number | Price]
      ctx.strokeStyle = isSelected ? "#0f172a" : color;
      ctx.lineWidth = isSelected ? 2 : 1.5;
      ctx.setLineDash([5, 3]);
      ctx.beginPath();
      ctx.moveTo(splitX, zy);
      ctx.lineTo(splitX, zy + zh);
      ctx.stroke();
      ctx.setLineDash([]);

      // Draggable divider knob
      if (!isDraft) {
        const knobY = zy + zh / 2;
        ctx.fillStyle = isSelected ? "#0f172a" : color;
        ctx.strokeStyle = "#fff";
        ctx.lineWidth = 1.5;
        ctx.beginPath();
        ctx.roundRect(splitX - 6, knobY - 12, 12, 24, 4);
        ctx.fill();
        ctx.stroke();
      }

      // Small corner/edge visual cues for selected zone
      if (isSelected && !isDraft) {
        const midX = zx + zw / 2;
        const midY = zy + zh / 2;
        ctx.fillStyle = "#fff";
        ctx.strokeStyle = color;
        ctx.lineWidth = 2;
        [
          [midX, zy],
          [midX, zy + zh],
          [zx, midY],
          [zx + zw, midY],
        ].forEach(([hx, hy]) => {
          ctx.beginPath();
          ctx.arc(hx, hy, 4.5, 0, Math.PI * 2);
          ctx.fill();
          ctx.stroke();
        });
      }

      // Category badge label at top-left
      const badgeText =
        idx >= 0
          ? `#${idx + 1} ${z.category}`
          : z.row_count_hint
            ? `${z.category} (${z.row_count_hint} แถว)`
            : z.category;
      ctx.font = "bold 11.5px sans-serif";
      const textW = ctx.measureText(badgeText).width;
      const bw = Math.min(Math.max(textW + 12, 48), Math.max(zw, 70));
      const by = zy >= 20 ? zy - 19 : zy + 2;
      ctx.fillStyle = color;
      ctx.fillRect(zx, by, bw, 18);
      ctx.fillStyle = "#fff";
      ctx.textAlign = "left";
      ctx.textBaseline = "middle";
      ctx.fillText(badgeText, zx + 6, by + 9, bw - 8);

      // Tiny N / P headers inside zone top
      if (zw >= 50 && zh >= 36 && !isDraft) {
        ctx.font = "bold 10px sans-serif";
        ctx.fillStyle = "rgba(15, 23, 42, 0.72)";
        ctx.textAlign = "center";
        ctx.fillText("เลข", zx + (splitX - zx) / 2, zy + 11);
        ctx.fillText("ราคา", splitX + (zx + zw - splitX) / 2, zy + 11);
      }

      ctx.restore();
    }
  }

  global.ZoneMapperCanvas = ZoneMapperCanvas;
  global.getCategoryColor = getCategoryColor;
  global.CATEGORY_COLORS = CATEGORY_COLORS;
})(window);

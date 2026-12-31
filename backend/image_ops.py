"""OpenCV image preprocessing, grid detection, and interactive zone slicing.

Uses byte-buffer decode/encode so Unicode paths (e.g. Thai filenames on Windows)
work reliably with OpenCV.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Sequence

import cv2
import numpy as np


def read_image(path: str | Path) -> np.ndarray:
    """Read an image into a BGR numpy array (Unicode-safe on Windows)."""
    p = Path(path)
    data = np.frombuffer(p.read_bytes(), dtype=np.uint8)
    img = cv2.imdecode(data, cv2.IMREAD_COLOR)
    if img is None:
        raise ValueError(f"Failed to decode image file: {p}")
    return img


def write_image(path: str | Path, image: np.ndarray, quality: int | None = None) -> Path:
    """Write a numpy array image to disk (Unicode-safe on Windows)."""
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    ext = p.suffix.lower() or ".png"
    params: list[int] = []
    if ext in (".jpg", ".jpeg"):
        params = [int(cv2.IMWRITE_JPEG_QUALITY), int(quality if quality is not None else 85)]
    ok, buf = cv2.imencode(ext, image, params)
    if not ok:
        raise RuntimeError(f"Failed to encode image as {ext} for {p}")
    p.write_bytes(buf.tobytes())
    return p


def _estimate_skew_angle(gray: np.ndarray) -> float:
    """Estimate document skew angle in degrees from dominant horizontal lines."""
    h, w = gray.shape[:2]
    scale = 1.0
    if w > 1400:
        scale = 1400.0 / float(w)
        small = cv2.resize(gray, (int(w * scale), int(h * scale)), interpolation=cv2.INTER_AREA)
    else:
        small = gray

    edges = cv2.Canny(small, 50, 150, apertureSize=3)
    min_line_len = max(80, int(small.shape[1] * 0.2))
    lines = cv2.HoughLinesP(
        edges,
        rho=1,
        theta=np.pi / 1800,
        threshold=120,
        minLineLength=min_line_len,
        maxLineGap=20,
    )
    if lines is None:
        return 0.0

    angles: list[float] = []
    for x1, y1, x2, y2 in np.asarray(lines).reshape(-1, 4):
        dx = float(x2 - x1)
        dy = float(y2 - y1)
        if dx == 0:
            continue
        angle = float(np.degrees(np.arctan2(dy, dx)))
        if -12.0 <= angle <= 12.0:
            angles.append(angle)

    if len(angles) < 3:
        return 0.0
    return float(np.median(angles))


def _rotate_image(image: np.ndarray, angle: float) -> np.ndarray:
    """Rotate image around its center with white background padding."""
    h, w = image.shape[:2]
    center = (w / 2.0, h / 2.0)
    matrix = cv2.getRotationMatrix2D(center, angle, 1.0)
    return cv2.warpAffine(
        image,
        matrix,
        (w, h),
        flags=cv2.INTER_CUBIC,
        borderMode=cv2.BORDER_CONSTANT,
        borderValue=(255, 255, 255),
    )


def preprocess_sheet(
    image_path: str | Path,
    preview_dir: str | Path,
    *,
    sheet_id: int | None = None,
    max_width: int = 1600,
    jpeg_quality: int = 82,
    auto_deskew: bool = True,
) -> dict[str, Any]:
    """Load sheet image, optionally deskew in-place, and generate a lightweight JPEG preview.

    Keeping preview and working sheet in the same coordinate frame guarantees
    normalized zone coordinates ``(0..1)`` map identically across UI, grid
    detection, and zone slicing.
    """
    src = Path(image_path)
    img = read_image(src)
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)

    applied_angle = 0.0
    if auto_deskew:
        angle = _estimate_skew_angle(gray)
        if 0.3 <= abs(angle) <= 10.0:
            img = _rotate_image(img, angle)
            write_image(src, img, quality=95)
            applied_angle = round(angle, 2)

    h, w = img.shape[:2]
    if w > max_width:
        scale = float(max_width) / float(w)
        preview = cv2.resize(img, (max_width, max(1, int(round(h * scale)))), interpolation=cv2.INTER_AREA)
    else:
        preview = img

    preview_name = f"sheet_{sheet_id}_preview.jpg" if sheet_id is not None else f"{src.stem}_preview.jpg"
    preview_path = Path(preview_dir) / preview_name
    write_image(preview_path, preview, quality=jpeg_quality)

    return {
        "preview_path": str(preview_path),
        "width": int(w),
        "height": int(h),
        "preview_width": int(preview.shape[1]),
        "preview_height": int(preview.shape[0]),
        "deskew_angle": f"{applied_angle:.2f}",
    }


def rotate_sheet_90(
    image_path: str | Path,
    preview_dir: str | Path,
    *,
    angle: int,
    sheet_id: int | None = None,
    max_width: int = 1600,
    jpeg_quality: int = 82,
) -> dict[str, Any]:
    """Rotate a sheet image in-place by 90/180/270 degrees clockwise and regenerate preview."""
    rotate_codes = {
        90: cv2.ROTATE_90_CLOCKWISE,
        180: cv2.ROTATE_180,
        270: cv2.ROTATE_90_COUNTERCLOCKWISE,
    }
    angle_int = int(angle)
    if angle_int not in rotate_codes:
        raise ValueError(f"angle must be one of (90, 180, 270), got {angle!r}")

    src = Path(image_path)
    img = read_image(src)
    rotated = cv2.rotate(img, rotate_codes[angle_int])
    write_image(src, rotated, quality=95)

    h, w = rotated.shape[:2]
    if w > max_width:
        scale = float(max_width) / float(w)
        preview = cv2.resize(
            rotated, (max_width, max(1, int(round(h * scale)))), interpolation=cv2.INTER_AREA
        )
    else:
        preview = rotated

    preview_name = f"sheet_{sheet_id}_preview.jpg" if sheet_id is not None else f"{src.stem}_preview.jpg"
    preview_path = Path(preview_dir) / preview_name
    write_image(preview_path, preview, quality=jpeg_quality)

    return {
        "preview_path": str(preview_path),
        "width": int(w),
        "height": int(h),
        "angle": angle_int,
    }


def _cluster_positions(positions: np.ndarray, min_gap: int) -> list[int]:
    """Collapse adjacent 1D line pixels into single representative line coordinates."""
    if len(positions) == 0:
        return []
    sorted_pos = sorted(int(p) for p in positions)
    clusters: list[list[int]] = [[sorted_pos[0]]]
    for p in sorted_pos[1:]:
        if p - clusters[-1][-1] <= min_gap:
            clusters[-1].append(p)
        else:
            clusters.append([p])
    return [int(round(sum(c) / len(c))) for c in clusters]


def _extract_line_positions(mask: np.ndarray, axis: int, min_coverage: float, min_gap: int) -> list[int]:
    """Extract sorted 1D coordinates where a morphological line mask covers >= min_coverage."""
    # axis=0 -> horizontal lines (sum across columns, index is y)
    # axis=1 -> vertical lines (sum across rows, index is x)
    if axis == 0:
        projection = (mask > 0).sum(axis=1)
        length = mask.shape[1]
    else:
        projection = (mask > 0).sum(axis=0)
        length = mask.shape[0]
    indices = np.where(projection >= length * min_coverage)[0]
    return _cluster_positions(indices, min_gap=min_gap)


def detect_grid(image_path: str | Path) -> dict[str, Any]:
    """Detect printed table grid lines and return normalized ``(0.0..1.0)`` coordinates.

    Returns:
      - ``x_lines``: sorted normalized vertical line positions
      - ``y_lines``: sorted normalized horizontal line positions
      - ``column_pairs``: detected adjacent ``[Number | Price]`` column pairs
      - ``cells``: list of normalized cell rectangles ``{row, col, x, y, w, h}``
      - ``bounds``: outer table bounding box if detected
    """
    img = read_image(image_path)
    h, w = img.shape[:2]
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)

    binary = cv2.adaptiveThreshold(
        gray, 255, cv2.ADAPTIVE_THRESH_MEAN_C, cv2.THRESH_BINARY_INV, 15, 10
    )

    h_kernel_len = max(25, w // 25)
    v_kernel_len = max(25, h // 25)
    h_kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (h_kernel_len, 1))
    v_kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (1, v_kernel_len))

    h_mask = cv2.morphologyEx(binary, cv2.MORPH_OPEN, h_kernel)
    v_mask = cv2.morphologyEx(binary, cv2.MORPH_OPEN, v_kernel)

    # Dilate slightly to merge minor scan breaks before projecting
    h_mask = cv2.dilate(h_mask, np.ones((3, 3), dtype=np.uint8), iterations=1)
    v_mask = cv2.dilate(v_mask, np.ones((3, 3), dtype=np.uint8), iterations=1)

    y_px = _extract_line_positions(h_mask, axis=0, min_coverage=0.25, min_gap=max(6, h // 150))
    x_px = _extract_line_positions(v_mask, axis=1, min_coverage=0.17, min_gap=max(6, w // 150))

    # Restrict lines to table region when sufficient grid structure is found
    x_lines = [round(x / float(w), 5) for x in x_px]
    y_lines = [round(y / float(h), 5) for y in y_px]

    # Build raw columns (skip tiny border artifacts < 1% of image width)
    raw_cols: list[tuple[int, int]] = []
    for i in range(len(x_px) - 1):
        cw = x_px[i + 1] - x_px[i]
        if cw >= max(10, int(w * 0.01)):
            raw_cols.append((x_px[i], x_px[i + 1]))

    # Group adjacent columns into [Number | Price] pairs
    column_pairs: list[dict[str, Any]] = []
    if len(y_px) >= 2 and len(raw_cols) >= 2:
        table_top = y_px[0]
        table_bottom = y_px[-1]
        pair_idx = 0
        i = 0
        while i + 1 < len(raw_cols):
            left_x1, left_x2 = raw_cols[i]
            right_x1, right_x2 = raw_cols[i + 1]
            # Only pair contiguous columns
            if abs(right_x1 - left_x2) <= max(8, w // 100):
                px = left_x1
                pw = right_x2 - left_x1
                split_ratio = round((left_x2 - left_x1) / float(pw), 4) if pw > 0 else 0.5
                column_pairs.append(
                    {
                        "pair_index": pair_idx,
                        "x": round(px / float(w), 5),
                        "y": round(table_top / float(h), 5),
                        "w": round(pw / float(w), 5),
                        "h": round((table_bottom - table_top) / float(h), 5),
                        "split_ratio": split_ratio,
                    }
                )
                pair_idx += 1
                i += 2
            else:
                i += 1

    # Build normalized cell rectangles
    cells: list[dict[str, Any]] = []
    valid_rows = [
        (y_px[r], y_px[r + 1])
        for r in range(len(y_px) - 1)
        if (y_px[r + 1] - y_px[r]) >= max(8, int(h * 0.008))
    ]
    for r_idx, (y1, y2) in enumerate(valid_rows):
        for c_idx, (x1, x2) in enumerate(raw_cols):
            cells.append(
                {
                    "row": r_idx,
                    "col": c_idx,
                    "x": round(x1 / float(w), 5),
                    "y": round(y1 / float(h), 5),
                    "w": round((x2 - x1) / float(w), 5),
                    "h": round((y2 - y1) / float(h), 5),
                }
            )

    bounds = None
    if len(x_lines) >= 2 and len(y_lines) >= 2:
        bounds = {
            "x": x_lines[0],
            "y": y_lines[0],
            "w": round(x_lines[-1] - x_lines[0], 5),
            "h": round(y_lines[-1] - y_lines[0], 5),
        }

    return {
        "image_width": int(w),
        "image_height": int(h),
        "x_lines": x_lines,
        "y_lines": y_lines,
        "column_pairs": column_pairs,
        "cells": cells,
        "bounds": bounds,
        "row_count": len(valid_rows),
        "col_count": len(raw_cols),
    }


def _compute_ink_density(bgr_crop: np.ndarray, margin_ratio: float = 0.12) -> float:
    """Measure dark ink ratio inside a cell crop, ignoring outer grid border pixels."""
    if bgr_crop.size == 0:
        return 0.0
    h, w = bgr_crop.shape[:2]
    my = max(1, int(h * margin_ratio))
    mx = max(1, int(w * margin_ratio))
    interior = bgr_crop[my : max(my + 1, h - my), mx : max(mx + 1, w - mx)]
    if interior.size == 0:
        return 0.0

    gray = cv2.cvtColor(interior, cv2.COLOR_BGR2GRAY)
    # Reject nearly uniform blank regions quickly (adaptive threshold creates noise on blank paper)
    if float(np.std(gray)) < 8.0 and float(np.mean(gray)) > 200.0:
        return 0.0
    _, binary = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)
    ink_pixels = int((binary > 0).sum())
    return float(ink_pixels) / float(binary.size)


def _detect_zone_row_bands(roi: np.ndarray, row_count_hint: int | None = None) -> list[tuple[int, int]]:
    """Detect horizontal row boundaries inside a cropped zone ROI."""
    zh, zw = roi.shape[:2]
    if zh < 10:
        return [(0, zh)]

    if row_count_hint and row_count_hint > 0:
        step = zh / float(row_count_hint)
        return [(int(round(i * step)), int(round((i + 1) * step))) for i in range(row_count_hint)]

    gray = cv2.cvtColor(roi, cv2.COLOR_BGR2GRAY)
    binary = cv2.adaptiveThreshold(
        gray, 255, cv2.ADAPTIVE_THRESH_MEAN_C, cv2.THRESH_BINARY_INV, 15, 10
    )
    h_kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (max(15, int(zw * 0.45)), 1))
    h_mask = cv2.morphologyEx(binary, cv2.MORPH_OPEN, h_kernel)
    h_mask = cv2.dilate(h_mask, np.ones((3, 1), dtype=np.uint8), iterations=1)

    lines = _extract_line_positions(h_mask, axis=0, min_coverage=0.55, min_gap=max(6, zh // 80))

    # Ensure top (0) and bottom (zh) edges are included cleanly
    min_band = max(12, zh // 50)
    boundaries: list[int] = [0]
    for y in lines:
        if y - boundaries[-1] >= min_band and zh - y >= min_band:
            boundaries.append(y)
    boundaries.append(zh)

    if len(boundaries) >= 3:
        return [(boundaries[i], boundaries[i + 1]) for i in range(len(boundaries) - 1)]

    # Fallback: evenly divide based on typical handwritten row height
    est_rows = max(1, int(round(zh / max(24.0, zw * 0.28))))
    step = zh / float(est_rows)
    return [(int(round(i * step)), int(round((i + 1) * step))) for i in range(est_rows)]


def slice_zone_rows(
    image_path: str | Path,
    zone: dict[str, Any],
    crops_dir: str | Path,
    *,
    sheet_id: int,
    zone_id: int,
    skip_blank: bool = True,
    ink_threshold: float = 0.008,
) -> list[dict[str, Any]]:
    """Slice a normalized zone ``(x, y, w, h, split_ratio)`` into ``[number, price]`` row crops.

    Saves lightweight JPEG crops (quality 80) into ``<crops_dir>/sheet_<sheet_id>/``
    and returns row metadata including normalized bounding boxes, ink densities,
    crop file paths, and in-memory ``number_img``/``price_img`` numpy arrays
    (for zero-disk-read OCR — never serialize numpy arrays to JSON/DB).
    """
    img = read_image(image_path)
    img_h, img_w = img.shape[:2]

    zx = max(0.0, min(1.0, float(zone["x"])))
    zy = max(0.0, min(1.0, float(zone["y"])))
    zw = max(0.001, min(1.0 - zx, float(zone["w"])))
    zh = max(0.001, min(1.0 - zy, float(zone["h"])))
    split_ratio = max(0.1, min(0.9, float(zone.get("split_ratio", 0.55))))
    row_count_hint = zone.get("row_count_hint")

    px1 = int(round(zx * img_w))
    py1 = int(round(zy * img_h))
    px2 = min(img_w, max(px1 + 2, int(round((zx + zw) * img_w))))
    py2 = min(img_h, max(py1 + 2, int(round((zy + zh) * img_h))))

    roi = img[py1:py2, px1:px2]
    split_x = max(1, min(roi.shape[1] - 1, int(round(roi.shape[1] * split_ratio))))

    bands = _detect_zone_row_bands(roi, row_count_hint=int(row_count_hint) if row_count_hint else None)

    out_dir = Path(crops_dir) / f"sheet_{sheet_id}"
    out_dir.mkdir(parents=True, exist_ok=True)

    rows: list[dict[str, Any]] = []
    for row_idx, (ry1, ry2) in enumerate(bands):
        num_crop = roi[ry1:ry2, 0:split_x]
        price_crop = roi[ry1:ry2, split_x : roi.shape[1]]

        num_ink = _compute_ink_density(num_crop)
        price_ink = _compute_ink_density(price_crop)
        is_blank = num_ink < ink_threshold and price_ink < ink_threshold

        if skip_blank and is_blank:
            continue

        num_path = out_dir / f"zone_{zone_id}_r{row_idx:03d}_num.jpg"
        price_path = out_dir / f"zone_{zone_id}_r{row_idx:03d}_price.jpg"
        write_image(num_path, num_crop, quality=80)
        write_image(price_path, price_crop, quality=80)

        rows.append(
            {
                "row_index": row_idx,
                "zone_id": zone_id,
                "category": zone.get("category", ""),
                "bbox": {
                    "x": round(px1 / float(img_w), 5),
                    "y": round((py1 + ry1) / float(img_h), 5),
                    "w": round((px2 - px1) / float(img_w), 5),
                    "h": round((ry2 - ry1) / float(img_h), 5),
                },
                "number_crop_path": str(num_path),
                "price_crop_path": str(price_path),
                "number_img": num_crop,
                "price_img": price_crop,
                "number_ink": round(num_ink, 5),
                "price_ink": round(price_ink, 5),
                "is_blank": is_blank,
            }
        )

    return rows


def save_zone_strip(
    image_path: str | Path,
    zone: dict[str, Any],
    output_path: str | Path,
    *,
    max_width: int = 360,
) -> Path:
    """Crop a full zone column pair into a single compact high-contrast strip for VLM OCR.

    Preserves color channels (so blue/red handwriting remains distinct from printed
    black grid lines), gently enhances contrast, resizes down to ``max_width``
    preserving aspect ratio, and draws a thin subtle vertical divider at ``split_ratio``.
    """
    img = read_image(image_path)
    img_h, img_w = img.shape[:2]

    zx = max(0.0, min(1.0, float(zone["x"])))
    zy = max(0.0, min(1.0, float(zone["y"])))
    zw = max(0.001, min(1.0 - zx, float(zone["w"])))
    zh = max(0.001, min(1.0 - zy, float(zone["h"])))
    split_ratio = max(0.1, min(0.9, float(zone.get("split_ratio", 0.55))))

    px1 = int(round(zx * img_w))
    py1 = int(round(zy * img_h))
    px2 = min(img_w, max(px1 + 2, int(round((zx + zw) * img_w))))
    py2 = min(img_h, max(py1 + 2, int(round((zy + zh) * img_h))))

    roi = img[py1:py2, px1:px2]

    # Mild contrast enhancement on lightness channel so faint handwriting pops
    # while preserving pen ink color (blue/red/black).
    lab = cv2.cvtColor(roi, cv2.COLOR_BGR2LAB)
    l_ch, a_ch, b_ch = cv2.split(lab)
    clahe = cv2.createCLAHE(clipLimit=1.5, tileGridSize=(8, 8))
    l_enhanced = clahe.apply(l_ch)
    strip = cv2.cvtColor(cv2.merge((l_enhanced, a_ch, b_ch)), cv2.COLOR_LAB2BGR)

    sh, sw = strip.shape[:2]
    if max_width > 0 and sw > max_width:
        scale = float(max_width) / float(sw)
        new_h = max(1, int(round(sh * scale)))
        strip = cv2.resize(strip, (int(max_width), new_h), interpolation=cv2.INTER_AREA)

    # Draw a thin subtle vertical guide line at split_ratio after resize so it stays crisp.
    split_x = max(1, min(strip.shape[1] - 1, int(round(strip.shape[1] * split_ratio))))
    cv2.line(strip, (split_x, 0), (split_x, strip.shape[0] - 1), (150, 150, 150), 1)

    return write_image(output_path, strip, quality=92)


def _enhance_cell_for_strip(bgr: np.ndarray) -> np.ndarray:
    """Apply gentle LAB CLAHE contrast boost while keeping pen ink colors distinct."""
    if bgr.ndim == 2:
        bgr = cv2.cvtColor(bgr, cv2.COLOR_GRAY2BGR)
    lab = cv2.cvtColor(bgr, cv2.COLOR_BGR2LAB)
    l_ch, a_ch, b_ch = cv2.split(lab)
    clahe = cv2.createCLAHE(clipLimit=1.5, tileGridSize=(8, 8))
    return cv2.cvtColor(cv2.merge((clahe.apply(l_ch), a_ch, b_ch)), cv2.COLOR_LAB2BGR)


def _fit_cell_to_box(bgr: np.ndarray, box_w: int, box_h: int) -> np.ndarray:
    """Resize a cell crop to fit cleanly inside ``(box_w, box_h)`` centered on white."""
    canvas = np.full((box_h, box_w, 3), 255, dtype=np.uint8)
    h, w = bgr.shape[:2]
    if h == 0 or w == 0:
        return canvas
    scale = min(float(box_w) / float(w), float(box_h) / float(h))
    new_w = max(1, min(box_w, int(round(w * scale))))
    new_h = max(1, min(box_h, int(round(h * scale))))
    interp = cv2.INTER_AREA if scale < 1.0 else cv2.INTER_CUBIC
    resized = cv2.resize(bgr, (new_w, new_h), interpolation=interp)
    y0 = (box_h - new_h) // 2
    x0 = (box_w - new_w) // 2
    canvas[y0 : y0 + new_h, x0 : x0 + new_w] = resized
    return canvas


def save_uncertain_mini_strip(
    row_crop_pairs: Sequence[tuple[str | Path | np.ndarray, str | Path | np.ndarray]],
    output_path: str | Path,
    *,
    max_width: int = 280,
    row_height: int = 44,
) -> Path:
    """Stitch a small batch of ``(number_img_or_path, price_img_or_path)`` pairs into a compact mini-strip.

    Layout per row (height ``row_height``):
      ``[24px index gutter: 0, 1, ...] | [number half] | 1px divider | [price half]``
    separated by 1px horizontal lines, total width ``<= max_width``.
    """
    if not row_crop_pairs:
        raise ValueError("row_crop_pairs must contain at least one row pair.")

    gutter_w = 24
    target_w = max(gutter_w + 40, int(max_width))
    rh = max(24, int(row_height))
    content_w = target_w - gutter_w - 1  # reserve 1px vertical divider between number and price
    num_w = max(1, content_w // 2)
    price_w = max(1, content_w - num_w)

    n_rows = len(row_crop_pairs)
    total_h = n_rows * rh + max(0, n_rows - 1)  # 1px horizontal separators between rows
    canvas = np.full((total_h, target_w, 3), 255, dtype=np.uint8)

    divider_color = (140, 140, 140)
    gutter_sep_color = (180, 180, 180)
    text_color = (40, 40, 40)

    for idx, (num_path, price_path) in enumerate(row_crop_pairs):
        y0 = idx * (rh + 1)
        y1 = y0 + rh

        # Left crisp white index tag gutter (0, 1, 2, ...)
        label = str(idx)
        font = cv2.FONT_HERSHEY_SIMPLEX
        font_scale = 0.48
        thickness = 1
        (tw, th), _ = cv2.getTextSize(label, font, font_scale, thickness)
        tx = max(2, (gutter_w - tw) // 2)
        ty = y0 + (rh + th) // 2
        cv2.putText(canvas, label, (tx, ty), font, font_scale, text_color, thickness, cv2.LINE_AA)

        # Subtle vertical separator after index gutter
        cv2.line(canvas, (gutter_w - 1, y0), (gutter_w - 1, y1 - 1), gutter_sep_color, 1)

        # Number crop on left half (use in-memory array directly when provided)
        num_src = num_path if isinstance(num_path, np.ndarray) else read_image(num_path)
        num_img = _enhance_cell_for_strip(num_src)
        canvas[y0:y1, gutter_w : gutter_w + num_w] = _fit_cell_to_box(num_img, num_w, rh)

        # Thin 1px gray vertical divider between number and price
        div_x = gutter_w + num_w
        cv2.line(canvas, (div_x, y0), (div_x, y1 - 1), divider_color, 1)

        # Price crop on right half (use in-memory array directly when provided)
        price_src = price_path if isinstance(price_path, np.ndarray) else read_image(price_path)
        price_img = _enhance_cell_for_strip(price_src)
        canvas[y0:y1, div_x + 1 : div_x + 1 + price_w] = _fit_cell_to_box(price_img, price_w, rh)

        # 1px horizontal separator between rows
        if idx < n_rows - 1:
            sep_y = y1
            cv2.line(canvas, (0, sep_y), (target_w - 1, sep_y), divider_color, 1)

    return write_image(output_path, canvas, quality=92)

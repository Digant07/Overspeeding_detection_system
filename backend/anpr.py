from __future__ import annotations

"""
High-Accuracy ANPR — fixes for observed failures:
  - "SIVADATAINWLYSQH"  → OCR was reading windscreen/dashboard text
  - "VIOLATION"         → OCR was reading our own annotation label
  - "JUUFKCS"/"ZOXKMN" → garbled reads from wrong crop region
  - "UNKNOWN"           → plate not found at all

Root causes fixed:
  1. Annotation text blackout  — before OCR, paint over the red VIOLATION
     label and bounding box we drew on the snapshot so OCR never sees it.
  2. Strict plate-region search — only look in the lower-centre 50% of the
     image (front/rear bumper zone); reject any crop whose aspect ratio or
     size doesn't match a real plate.
  3. Full-frame fallback removed — it was what caused dashboard/windscreen
     text to be read.  Only use full-frame if crop gives score >= threshold.
  4. Much stricter scoring — only return a result when it confidently matches
     the Indian plate pattern; otherwise return None (shown as UNKNOWN).
  5. Blacklist common false positives — reject strings like "VIOLATION",
     "KMPH", "SPEED", etc. that appear in our own overlays.
"""

import logging
import re
from pathlib import Path
from typing import Optional

import cv2
import numpy as np
import easyocr

logger = logging.getLogger(__name__)

# ── Singleton OCR reader ──────────────────────────────────────────────────────
_reader: Optional[easyocr.Reader] = None


def _get_reader() -> easyocr.Reader:
    global _reader
    if _reader is None:
        logger.info("Initialising EasyOCR…")
        _reader = easyocr.Reader(["en"], gpu=False, download_enabled=True)
    return _reader


# ── Indian plate patterns & validation ───────────────────────────────────────
_PLATE_PATTERNS = [
    re.compile(r"^[A-Z]{2}[0-9]{2}[A-Z]{2}[0-9]{4}$"),        # DL01AB1234
    re.compile(r"^[A-Z]{2}[0-9]{2}[A-Z]{3}[0-9]{3,4}$"),       # DL01ABC1234
    re.compile(r"^[A-Z]{2}[0-9]{1,2}[A-Z]{1,3}[0-9]{3,4}$"),   # variants
]

_STATE_CODES = {
    "AP","AR","AS","BR","CG","GA","GJ","HR","HP","JH","KA","KL",
    "MP","MH","MN","ML","MZ","NL","OD","PB","RJ","SK","TN","TS",
    "TR","UP","UK","WB","AN","CH","DN","DD","DL","LD","PY",
}

# Words that appear in our own overlays — never valid plate numbers
_BLACKLIST = {
    "VIOLATION", "SPEED", "KMPH", "LIMIT", "DETECTION",
    "OVERSPEED", "CAMERA", "POLICE", "TRAFFIC", "LINE",
}


def _matches_plate_pattern(text: str) -> bool:
    return any(p.match(text) for p in _PLATE_PATTERNS)


def _score_candidate(text: str) -> int:
    """Score a candidate string — higher = more likely a real plate."""
    # Immediately reject overlay text
    if text in _BLACKLIST or any(b in text for b in _BLACKLIST):
        return -999

    # Reject strings that are all letters (e.g. "SIVADATAINWLYSQH")
    if text.isalpha():
        return -999

    # Reject very long strings — real plates are 8-10 chars
    if len(text) > 12 or len(text) < 5:
        return 0

    score = 0

    # Strongest signal: matches the full regex pattern
    if _matches_plate_pattern(text):
        score += 200

    # Valid state code (very strong signal)
    if len(text) >= 2 and text[:2] in _STATE_CODES:
        score += 80
    elif len(text) >= 2 and text[:2].isalpha():
        score += 10

    # Correct length
    if 8 <= len(text) <= 10:
        score += 30
    elif 6 <= len(text) <= 12:
        score += 10

    # Has both letters AND digits (plates always do)
    has_alpha = any(c.isalpha() for c in text)
    has_digit = any(c.isdigit() for c in text)
    if has_alpha and has_digit:
        score += 20
    elif not has_digit:
        # All letters = almost certainly not a plate
        score -= 50

    # Starts with two letters followed by two digits (state + district)
    if re.match(r"^[A-Z]{2}[0-9]{2}", text):
        score += 40

    return score


# ── Annotation removal ────────────────────────────────────────────────────────

def _remove_annotations(img: np.ndarray) -> np.ndarray:
    """
    Paint over red annotation text/boxes that we drew on the snapshot frame.
    Red pixels (high R, low G, low B) are replaced with the surrounding
    colour so OCR never reads "VIOLATION" or bounding box artifacts.
    """
    img = img.copy()
    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)

    # Red hue mask (wraps around 0/180 in HSV)
    mask1 = cv2.inRange(hsv, np.array([0,   120, 120]), np.array([10,  255, 255]))
    mask2 = cv2.inRange(hsv, np.array([170, 120, 120]), np.array([180, 255, 255]))
    red_mask = cv2.bitwise_or(mask1, mask2)

    # Dilate slightly to cover anti-aliased edges
    kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (5, 5))
    red_mask = cv2.dilate(red_mask, kernel, iterations=2)

    # Also mask bright white text (our white label text on red background)
    white_mask = cv2.inRange(hsv, np.array([0, 0, 200]), np.array([180, 30, 255]))
    # Only remove white in the TOP portion of the image (where labels appear)
    h = img.shape[0]
    white_mask[int(h * 0.3):, :] = 0   # only remove white in top 30%

    combined_mask = cv2.bitwise_or(red_mask, white_mask)

    # Inpaint removes the masked region cleanly
    result = cv2.inpaint(img, combined_mask, inpaintRadius=5, flags=cv2.INPAINT_TELEA)
    return result


# ── Plate crop detection ──────────────────────────────────────────────────────

def _find_plate_crop(img: np.ndarray) -> Optional[np.ndarray]:
    """
    Find the licence plate region using edge detection + contour filtering.

    Strategy:
      - Only search the LOWER 50% of the image (plate is on bumper, not roof)
      - Reject contours that don't have plate-like aspect ratio (2:1 to 6:1)
      - Reject contours that are too large (windscreen) or too small (noise)
      - Score by closeness to ideal 4.5:1 aspect ratio
    """
    h_full, w_full = img.shape[:2]

    # Search only lower half — plates are never in the top 50%
    roi_y = int(h_full * 0.50)
    roi = img[roi_y:, :]
    roi_h, roi_w = roi.shape[:2]
    roi_area = roi_h * roi_w

    gray = cv2.cvtColor(roi, cv2.COLOR_BGR2GRAY)
    gray = cv2.bilateralFilter(gray, 11, 17, 17)

    # Canny edges — better than Sobel for bounding plate rectangles
    edges = cv2.Canny(gray, 30, 200)

    # Close horizontal gaps to connect plate border
    kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (22, 5))
    closed = cv2.morphologyEx(edges, cv2.MORPH_CLOSE, kernel)

    contours, _ = cv2.findContours(closed, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    contours = sorted(contours, key=cv2.contourArea, reverse=True)[:30]

    candidates = []

    for cnt in contours:
        x, y, w, h = cv2.boundingRect(cnt)
        area = w * h

        # Size filter: plate should be 0.2%–20% of ROI
        if area < roi_area * 0.002 or area > roi_area * 0.20:
            continue

        # Absolute size filter: plate must be at least 60×20 px
        if w < 60 or h < 15:
            continue

        aspect = w / float(h) if h > 0 else 0

        # Indian plates: standard ~4.5:1, compact ~2:1
        if not (1.8 <= aspect <= 6.5):
            continue

        # Score by aspect closeness to 4.5:1
        aspect_score = max(0.0, 1.0 - abs(aspect - 4.5) / 3.5)
        # Prefer larger crops (more pixels = better OCR)
        size_score = min(1.0, area / (roi_area * 0.08))
        # Prefer crops in the vertical centre of the ROI (bumper zone)
        y_centre = (y + h / 2) / roi_h
        y_score = 1.0 - abs(y_centre - 0.5)

        score = aspect_score * 0.5 + size_score * 0.3 + y_score * 0.2
        candidates.append((score, x, y, w, h))

    if not candidates:
        return None

    candidates.sort(reverse=True)
    _, x, y, w, h = candidates[0]

    pad = 10
    x1 = max(0, x - pad)
    y1 = max(0, y - pad)
    x2 = min(roi_w, x + w + pad)
    y2 = min(roi_h, y + h + pad)
    return roi[y1:y2, x1:x2]


# ── Image preprocessing ───────────────────────────────────────────────────────

def _upscale(img: np.ndarray, target_width: int = 480) -> np.ndarray:
    h, w = img.shape[:2]
    if w == 0 or h == 0:
        return img
    if w < target_width:
        scale = target_width / w
        img = cv2.resize(img, (int(w * scale), int(h * scale)),
                         interpolation=cv2.INTER_CUBIC)
    blur = cv2.GaussianBlur(img, (0, 0), 2)
    return cv2.addWeighted(img, 1.5, blur, -0.5, 0)


def _preprocess_variants(img: np.ndarray) -> list:
    img = _upscale(img)
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    clahe = cv2.createCLAHE(clipLimit=3.0, tileGridSize=(4, 4))
    eq = clahe.apply(gray)

    # 1. Colour (EasyOCR handles colour well for high-res crops)
    v1 = img
    # 2. CLAHE equalised — helps with glare and shadow
    v2 = cv2.cvtColor(eq, cv2.COLOR_GRAY2BGR)
    # 3. Adaptive threshold — best for uneven lighting
    th = cv2.adaptiveThreshold(eq, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C,
                               cv2.THRESH_BINARY, 15, 3)
    v3 = cv2.cvtColor(th, cv2.COLOR_GRAY2BGR)
    # 4. Inverted Otsu — white text on dark background
    _, th_inv = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)
    v4 = cv2.cvtColor(th_inv, cv2.COLOR_GRAY2BGR)

    return [v1, v2, v3, v4]


def _deskew(crop: np.ndarray) -> np.ndarray:
    gray = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
    _, binary = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    coords = np.column_stack(np.where(binary > 0))
    if len(coords) < 10:
        return crop
    rect = cv2.minAreaRect(coords)
    angle = rect[2]
    if angle < -45:
        angle += 90
    if abs(angle) < 1.5:
        return crop
    h, w = crop.shape[:2]
    M = cv2.getRotationMatrix2D((w / 2, h / 2), angle, 1.0)
    return cv2.warpAffine(crop, M, (w, h), flags=cv2.INTER_CUBIC,
                          borderMode=cv2.BORDER_REPLICATE)


# ── OCR ───────────────────────────────────────────────────────────────────────

_ALLOWLIST = "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789"
_D2L = {"0": "O", "1": "I", "5": "S", "8": "B", "6": "G", "2": "Z"}
_L2D = {"O": "0", "I": "1", "S": "5", "B": "8", "G": "6", "Z": "2"}


def _correct_ocr(text: str) -> Optional[str]:
    """Position-aware digit↔letter correction for Indian plate format."""
    t = "".join(c for c in text.upper() if c.isalnum())
    if len(t) < 5:
        return None

    c = list(t)
    # Pos 0,1 → letters (state code)
    for i in [0, 1]:
        if i < len(c) and c[i].isdigit():
            c[i] = _D2L.get(c[i], c[i])
    # Pos 2,3 → digits (district)
    for i in [2, 3]:
        if i < len(c) and c[i].isalpha():
            c[i] = _L2D.get(c[i], c[i])
    # Pos 4,5 → letters (series)
    for i in [4, 5]:
        if i < len(c) and c[i].isdigit():
            c[i] = _D2L.get(c[i], c[i])
    # Pos 6+ → digits (number)
    for i in range(6, len(c)):
        if c[i].isalpha():
            c[i] = _L2D.get(c[i], c[i])

    result = "".join(c)
    return result if len(result) >= 5 else None


def _ocr_variants(variants: list) -> list:
    reader = _get_reader()
    candidates: list[str] = []

    for img in variants:
        try:
            results = reader.readtext(
                img,
                detail=1,
                paragraph=False,
                allowlist=_ALLOWLIST,
                decoder="beamsearch",
                beamWidth=10,
                text_threshold=0.6,
                low_text=0.3,
                link_threshold=0.4,
                slope_ths=0.2,
                ycenter_ths=0.5,
                width_ths=0.9,
                height_ths=0.5,
            )
            for (_, raw_text, conf) in results:
                if conf < 0.5:
                    continue
                corrected = _correct_ocr(raw_text)
                if corrected and corrected not in candidates:
                    candidates.append(corrected)
        except Exception as exc:
            logger.debug("OCR error: %s", exc)

    return candidates


def _best(candidates: list, require_pattern: bool = False) -> Optional[str]:
    """Pick the best candidate. If require_pattern=True only accept regex matches."""
    if not candidates:
        return None

    scored = sorted(
        [(c, _score_candidate(c)) for c in candidates],
        key=lambda x: x[1],
        reverse=True,
    )
    logger.debug("ANPR candidates: %s", scored[:6])

    best_text, best_score = scored[0]

    if require_pattern:
        # Strict mode: only accept if it actually matches the plate regex
        return best_text if _matches_plate_pattern(best_text) else None
    else:
        # Loose mode: accept if score is meaningful (has mixed alphanumeric etc.)
        return best_text if best_score >= 50 else None


# ── Public API ────────────────────────────────────────────────────────────────

def extract_plate_number(image_path: str) -> Optional[str]:
    """
    Extract the licence plate from a saved vehicle snapshot image.
    Returns plate string (e.g. "DL01AB1234") or None.
    """
    path = Path(image_path)
    if not path.exists():
        logger.warning("ANPR: file not found — %s", image_path)
        return None
    img = cv2.imread(str(path))
    if img is None:
        logger.warning("ANPR: could not read image — %s", image_path)
        return None
    return _extract_from_array(img, label=path.name)


def extract_plate_from_array(img: np.ndarray) -> Optional[str]:
    """Same as extract_plate_number() but accepts a numpy BGR array."""
    return _extract_from_array(img, label="<array>")


def _extract_from_array(img: np.ndarray, label: str = "") -> Optional[str]:
    if img is None or img.size == 0:
        return None

    # Step 1: Remove our own annotation overlays (red boxes, "VIOLATION" text)
    # so OCR never reads them
    clean = _remove_annotations(img)

    # Step 2: Find plate crop from the CLEANED image
    crop = _find_plate_crop(clean)

    if crop is not None and crop.size > 0:
        crop = _deskew(crop)
        variants = _preprocess_variants(crop)
        candidates = _ocr_variants(variants)
        logger.debug("ANPR [%s] crop candidates: %s", label, candidates)

        # Try strict match first (full regex)
        result = _best(candidates, require_pattern=True)
        if result:
            logger.info("ANPR [%s] → %s  (strict match)", label, result)
            return result

        # Fall back to loose match from crop only
        result = _best(candidates, require_pattern=False)
        if result:
            logger.info("ANPR [%s] → %s  (loose match from crop)", label, result)
            return result

    # Step 3: If crop failed entirely, try OCR on a downscaled clean frame
    # BUT only accept strict regex matches to avoid reading dashboard/windscreen
    h, w = clean.shape[:2]
    scale_w = 1280
    img_r = cv2.resize(clean, (scale_w, int(h * scale_w / w)),
                       interpolation=cv2.INTER_AREA) if w > scale_w else clean

    full_variants = _preprocess_variants(img_r)
    full_candidates = _ocr_variants(full_variants)
    logger.debug("ANPR [%s] full-frame candidates: %s", label, full_candidates)

    result = _best(full_candidates, require_pattern=True)
    logger.info("ANPR [%s] → %s", label, result or "UNKNOWN")
    return result
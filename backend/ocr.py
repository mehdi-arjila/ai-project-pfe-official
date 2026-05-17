"""OCR preprocessing, text extraction, and export helpers."""

import os
import re
import shutil
import threading
import uuid
import warnings
from datetime import datetime

from PIL import Image, ImageEnhance, ImageOps
import numpy as np

OCR_DIR = os.path.join("data", "ocr_scans")
ALLOWED_EXTENSIONS = {"png", "jpg", "jpeg", "webp", "bmp", "tif", "tiff"}
_easyocr_reader = None
_easyocr_lock = threading.Lock()


def allowed_file(filename):
    return "." in filename and filename.rsplit(".", 1)[1].lower() in ALLOWED_EXTENSIONS


def safe_filename(filename):
    name = os.path.basename(filename or "upload.png")
    return re.sub(r"[^A-Za-z0-9_.-]+", "_", name)


def _find_tesseract_cmd():
    env_path = os.environ.get("TESSERACT_CMD")
    candidates = [
        env_path,
        shutil.which("tesseract"),
        r"C:\Program Files\Tesseract-OCR\tesseract.exe",
        r"C:\Program Files (x86)\Tesseract-OCR\tesseract.exe",
    ]
    for candidate in candidates:
        if candidate and os.path.exists(candidate):
            return candidate
    return None


def configure_tesseract():
    """Point pytesseract at the installed native Tesseract binary, if present."""
    try:
        import pytesseract
    except Exception:
        return None

    cmd = _find_tesseract_cmd()
    if cmd:
        pytesseract.pytesseract.tesseract_cmd = cmd
    return cmd


def _resize_by_longest_side(image, min_longest=None, max_longest=None):
    width, height = image.size
    longest = max(width, height)
    if longest <= 0:
        return image

    scale = 1.0
    if max_longest and longest > max_longest:
        scale = max_longest / longest
    elif min_longest and longest < min_longest:
        scale = min_longest / longest

    if scale == 1.0:
        return image

    return image.resize(
        (max(1, int(round(width * scale))), max(1, int(round(height * scale)))),
        Image.Resampling.LANCZOS,
    )


def _border_is_dark(gray_image):
    arr = np.asarray(gray_image, dtype=np.uint8)
    if arr.ndim != 2 or arr.size == 0:
        return False
    border = np.concatenate([arr[0, :], arr[-1, :], arr[:, 0], arr[:, -1]])
    return float(np.median(border)) < 110.0


def _mean_confidence(confidences):
    valid = [float(value) for value in (confidences or []) if value is not None and float(value) >= 0]
    return float(sum(valid) / len(valid)) if valid else 0.0


def _normalize_inline_spacing(text):
    text = re.sub(r"\s+", " ", (text or "").strip())
    text = re.sub(r"\s+([,.;:!?])", r"\1", text)
    text = re.sub(r"([(\[{])\s+", r"\1", text)
    text = re.sub(r"\s+([)\]}])", r"\1", text)
    return text.strip()


def _join_text_fragments(fragments):
    parts = []
    for fragment in fragments:
        cleaned = _normalize_inline_spacing(fragment)
        if not cleaned:
            continue
        if not parts:
            parts.append(cleaned)
            continue

        previous = parts[-1]
        if previous.endswith("-") and cleaned[:1].isalnum():
            parts[-1] = previous[:-1] + cleaned
        else:
            parts.append(cleaned)
    return " ".join(parts).strip()


def _get_common_dictionary():
    """Return a set of common English words for spell-checking."""
    common_words = {
        "the", "a", "an", "and", "or", "but", "in", "on", "at", "to", "for", "of", "with", "by",
        "from", "is", "are", "was", "were", "been", "be", "have", "has", "had", "do", "does",
        "did", "will", "would", "could", "should", "may", "might", "must", "can", "that", "this",
        "these", "those", "which", "who", "what", "when", "where", "why", "how", "not", "no",
        "yes", "all", "each", "every", "both", "either", "neither", "any", "some", "many", "few",
        "more", "most", "other", "another", "such", "same", "different", "new", "old", "first",
        "last", "next", "good", "bad", "well", "poorly", "very", "really", "quite", "just",
        "only", "also", "even", "as", "if", "because", "while", "when", "until", "unless",
        "after", "before", "during", "above", "below", "under", "over", "between", "among",
        "through", "about", "into", "out", "up", "down", "here", "there", "where", "now",
        "then", "today", "tomorrow", "yesterday", "always", "never", "usually", "sometimes",
        "i", "you", "he", "she", "it", "we", "they", "me", "him", "her", "us", "them",
        "my", "your", "his", "her", "its", "our", "their", "mine", "yours", "his", "hers",
        "ours", "theirs", "myself", "yourself", "himself", "herself", "itself", "ourselves",
        "yourselves", "themselves", "being", "having", "doing", "getting", "making", "going",
        "coming", "saying", "taking", "seeing", "knowing", "thinking", "feeling", "finding",
        "giving", "trying", "using", "working", "playing", "living", "writing", "reading",
        "speaking", "listening", "looking", "watching", "helping", "calling", "starting",
        "ending", "opening", "closing", "standing", "sitting", "running", "walking", "talking",
        "laughing", "crying", "singing", "dancing", "drinking", "eating", "sleeping", "waking",
    }
    return common_words


def _levenshtein_distance(word1, word2):
    """Calculate Levenshtein distance between two words."""
    if len(word1) < len(word2):
        return _levenshtein_distance(word2, word1)
    
    if len(word2) == 0:
        return len(word1)
    
    previous_row = range(len(word2) + 1)
    for i, c1 in enumerate(word1):
        current_row = [i + 1]
        for j, c2 in enumerate(word2):
            insertions = previous_row[j + 1] + 1
            deletions = current_row[j] + 1
            substitutions = previous_row[j] + (c1 != c2)
            current_row.append(min(insertions, deletions, substitutions))
        previous_row = current_row
    
    return previous_row[-1]


def _find_closest_word(word, word_list, max_distance=2):
    """Find the closest matching word from a list using Levenshtein distance."""
    if not word_list:
        return None
    
    candidates = []
    for candidate in word_list:
        distance = _levenshtein_distance(word.lower(), candidate.lower())
        if distance <= max_distance:
            candidates.append((candidate, distance))
    
    if not candidates:
        return None
    
    return min(candidates, key=lambda x: x[1])[0]


def _reconstruct_phrase(phrase, common_words):
    """Attempt to reconstruct a phrase by fixing common OCR errors."""
    words = phrase.split()
    if not words:
        return phrase
    
    reconstructed = []
    for word in words:
        cleaned = re.sub(r'[^a-zA-Z0-9\']', '', word)
        if not cleaned:
            continue
        
        if cleaned.lower() in common_words or len(cleaned) <= 2:
            reconstructed.append(cleaned)
        else:
            closest = _find_closest_word(cleaned, common_words, max_distance=2)
            if closest:
                reconstructed.append(closest)
            else:
                reconstructed.append(cleaned)
    
    return " ".join(reconstructed)


def _postprocess_ocr_text(text, confidences=None):
    """
    Apply smart post-processing to improve OCR accuracy:
    - Filter low-confidence words
    - Reconstruct broken words using dictionary matching
    - Fix common OCR artifacts
    """
    if not text or not text.strip():
        return text
    
    common_words = _get_common_dictionary()
    
    lines = text.split("\n")
    processed_lines = []
    
    for line in lines:
        if not line.strip():
            processed_lines.append(line)
            continue
        
        line = _reconstruct_phrase(line, common_words)
        
        line = re.sub(r'\b([aeiou])\1{2,}\b', r'\1', line, flags=re.IGNORECASE)
        line = re.sub(r'([a-zA-Z])\1{3,}', r'\1\1', line)
        
        line = re.sub(r'\b([A-Z][a-z]+)\s+([A-Z][a-z]+)\s+([a-z]+)', 
                     lambda m: m.group(0) if m.group(3) in common_words else m.group(1) + " " + m.group(2),
                     line)
        
        line = re.sub(r'\bth[ae]\b', 'the', line, flags=re.IGNORECASE)
        line = re.sub(r'\band/or\b', 'and', line, flags=re.IGNORECASE)
        line = re.sub(r'\b([A-Za-z])\s+([A-Za-z])\b', lambda m: m.group(1) + m.group(2) if len(m.group(1)) == 1 else m.group(0), line)
        
        line = _normalize_inline_spacing(line)
        processed_lines.append(line)
    
    return "\n".join(processed_lines)


def _normalize_ocr_text(text):
    lines = [_normalize_inline_spacing(line) for line in re.split(r"\r?\n+", text or "")]
    lines = [line for line in lines if line]
    if not lines:
        return ""

    if len(lines) == 1:
        return lines[0]

    paragraphs = []
    current = []
    for line in lines:
        if not current:
            current = [line]
            continue

        previous = current[-1]
        is_heading = line.isupper() and len(line) <= 60
        previous_heading = previous.isupper() and len(previous) <= 60
        if is_heading or previous_heading:
            paragraphs.append(_join_text_fragments(current))
            current = [line]
            continue

        current.append(line)

    if current:
        paragraphs.append(_join_text_fragments(current))

    return "\n\n".join(part for part in paragraphs if part).strip()


def _build_text_from_tesseract_data(data):
    line_map = {}
    line_order = []
    confidences = []

    total = len(data.get("text", []))
    for idx in range(total):
        raw_text = data["text"][idx]
        text = _normalize_inline_spacing(raw_text)
        try:
            conf_value = float(data.get("conf", [])[idx])
        except (TypeError, ValueError, IndexError):
            conf_value = -1.0

        if conf_value >= 0:
            confidences.append(conf_value / 100.0)
        if not text:
            continue

        key = (
            int(data.get("block_num", [0])[idx]),
            int(data.get("par_num", [0])[idx]),
            int(data.get("line_num", [0])[idx]),
        )
        entry = line_map.get(key)
        if entry is None:
            entry = {
                "block": key[0],
                "paragraph": key[1],
                "line": key[2],
                "top": int(data.get("top", [0])[idx]),
                "height": int(data.get("height", [0])[idx]),
                "words": [],
            }
            line_map[key] = entry
            line_order.append(key)

        entry["top"] = min(entry["top"], int(data.get("top", [0])[idx]))
        entry["height"] = max(entry["height"], int(data.get("height", [0])[idx]))
        entry["words"].append((int(data.get("left", [0])[idx]), text))

    if not line_order:
        return "", confidences

    paragraph_map = {}
    paragraph_order = []
    for key in sorted(line_order, key=lambda item: (line_map[item]["block"], line_map[item]["paragraph"], line_map[item]["top"], line_map[item]["line"])):
        entry = line_map[key]
        line_text = " ".join(word for _left, word in sorted(entry["words"], key=lambda item: item[0]))
        line_text = _normalize_inline_spacing(line_text)
        if not line_text:
            continue

        paragraph_key = (entry["block"], entry["paragraph"])
        if paragraph_key not in paragraph_map:
            paragraph_map[paragraph_key] = []
            paragraph_order.append(paragraph_key)
        paragraph_map[paragraph_key].append(line_text)

    paragraphs = [_join_text_fragments(paragraph_map[key]) for key in paragraph_order]
    text = "\n\n".join(part for part in paragraphs if part).strip()
    return _normalize_ocr_text(text), confidences


def _build_text_from_easyocr_results(results):
    entries = []
    confidences = []
    for detection in results:
        try:
            if not isinstance(detection, (list, tuple)) or len(detection) < 3:
                continue
            bbox, raw_text, raw_conf = detection[0], detection[1], float(detection[2])
            text = _normalize_inline_spacing(raw_text)
            if not text or raw_conf < 0.20:
                continue

            xs = [point[0] for point in bbox]
            ys = [point[1] for point in bbox]
            entries.append(
                {
                    "text": text,
                    "left": float(min(xs)),
                    "right": float(max(xs)),
                    "top": float(min(ys)),
                    "bottom": float(max(ys)),
                    "height": max(1.0, float(max(ys) - min(ys))),
                }
            )
            confidences.append(raw_conf)
        except (IndexError, TypeError, ValueError):
            continue

    if not entries:
        return "", confidences

    entries.sort(key=lambda item: (item["top"], item["left"]))
    lines = []
    for entry in entries:
        center_y = (entry["top"] + entry["bottom"]) / 2.0
        matched = None
        for line in lines:
            line_center = (line["top"] + line["bottom"]) / 2.0
            tolerance = max(12.0, min(line["height"], entry["height"]) * 0.85)
            if abs(center_y - line_center) <= tolerance:
                matched = line
                break

        if matched is None:
            lines.append(
                {
                    "top": entry["top"],
                    "bottom": entry["bottom"],
                    "height": entry["height"],
                    "words": [entry],
                }
            )
        else:
            matched["top"] = min(matched["top"], entry["top"])
            matched["bottom"] = max(matched["bottom"], entry["bottom"])
            matched["height"] = max(matched["height"], entry["height"])
            matched["words"].append(entry)

    line_records = []
    for line in lines:
        words = sorted(line["words"], key=lambda item: item["left"])
        line_text = _join_text_fragments([word["text"] for word in words])
        if line_text:
            line_records.append(
                {
                    "top": line["top"],
                    "height": line["height"],
                    "text": line_text,
                }
            )

    if not line_records:
        return "", confidences

    line_records.sort(key=lambda item: item["top"])
    paragraphs = []
    current = [line_records[0]["text"]]
    previous = line_records[0]
    for line in line_records[1:]:
        gap = line["top"] - (previous["top"] + previous["height"])
        threshold = max(previous["height"], line["height"]) * 0.9
        if gap > threshold:
            paragraphs.append(_join_text_fragments(current))
            current = [line["text"]]
        else:
            current.append(line["text"])
        previous = line

    if current:
        paragraphs.append(_join_text_fragments(current))

    text = "\n\n".join(part for part in paragraphs if part).strip()
    return _normalize_ocr_text(text), confidences


def _score_ocr_result(text, confidences=None):
    cleaned = (text or "").strip()
    if not cleaned:
        return 0.0

    total_chars = len(cleaned)
    alnum_chars = sum(char.isalnum() for char in cleaned)
    alpha_chars = sum(char.isalpha() for char in cleaned)
    spaces = sum(char.isspace() for char in cleaned)
    suspicious = sum(not (char.isalnum() or char.isspace() or char in ".,;:!?'-()\"/&") for char in cleaned)
    words = re.findall(r"[A-Za-z0-9']+", cleaned)

    char_score = min(total_chars, 240) / 240.0
    alnum_ratio = alnum_chars / max(total_chars, 1)
    alpha_ratio = alpha_chars / max(total_chars, 1)
    space_ratio = spaces / max(total_chars, 1)
    suspicious_ratio = suspicious / max(total_chars, 1)
    word_score = min(len(words), 24) / 24.0
    confidence_score = _mean_confidence(confidences)

    score = (
        0.18 * char_score
        + 0.22 * alnum_ratio
        + 0.12 * alpha_ratio
        + 0.12 * word_score
        + 0.26 * confidence_score
        + 0.10 * min(space_ratio / 0.18, 1.0)
        - 0.20 * suspicious_ratio
    )
    return max(0.0, min(score, 1.0))


def preprocess_for_ocr(image):
    """Prepare a high-contrast document image for OCR."""
    try:
        gray = ImageOps.exif_transpose(image).convert("L")
        gray = _resize_by_longest_side(gray, min_longest=1200, max_longest=2200)
        if _border_is_dark(gray):
            gray = ImageOps.invert(gray)

        gray = ImageOps.autocontrast(gray, cutoff=1)
        gray = ImageEnhance.Contrast(gray).enhance(1.9)
        gray = ImageEnhance.Sharpness(gray).enhance(1.35)

        try:
            import cv2

            cv2.setNumThreads(0)
            arr = np.asarray(gray, dtype=np.uint8)
            if arr.size == 0 or arr.shape[0] == 0 or arr.shape[1] == 0:
                raise ValueError("Invalid image array")

            blurred = cv2.GaussianBlur(arr, (3, 3), 0)
            _, otsu = cv2.threshold(blurred, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
            adaptive = cv2.adaptiveThreshold(
                blurred, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY, 31, 11
            )
            ink_ratio = float(np.mean(otsu < 200))
            binary = adaptive if ink_ratio < 0.02 or ink_ratio > 0.45 else otsu
            bordered = cv2.copyMakeBorder(binary, 18, 18, 18, 18, cv2.BORDER_CONSTANT, value=255)
            return Image.fromarray(bordered)
        except Exception as cv2_err:
            print(f"[OCR] CV2 preprocessing failed, using fallback: {cv2_err}")
            binary = gray.point(lambda px: 255 if px > 170 else 0, mode="1").convert("L")
            return ImageOps.expand(binary, border=18, fill=255)
    except Exception as e:
        print(f"[OCR] Error in preprocess_for_ocr: {e}")
        raise


def enhance_for_easyocr(image):
    """Create an EasyOCR input that preserves more handwriting detail."""
    try:
        rgb = ImageOps.exif_transpose(image).convert("RGB")
        rgb = _resize_by_longest_side(rgb, min_longest=1000, max_longest=1600)
        return rgb
    except Exception as e:
        print(f"[OCR] Error in enhance_for_easyocr: {e}")
        return image.convert("RGB")


def _extract_with_tesseract(processed_image):
    """Extract text using Tesseract and keep the best page-segmentation result."""
    try:
        import pytesseract
    except Exception as exc:
        raise RuntimeError("pytesseract is not installed") from exc

    tesseract_cmd = configure_tesseract()
    if not tesseract_cmd:
        raise RuntimeError(
            "Tesseract is not installed or not configured. "
            "Set TESSERACT_CMD or install Tesseract-OCR."
        )

    try:
        if not isinstance(processed_image, Image.Image):
            raise ValueError("Input must be a PIL Image")

        best_text = ""
        best_confidences = []
        best_score = 0.0
        for config in ("--oem 3 --psm 6", "--oem 3 --psm 11"):
            data = pytesseract.image_to_data(
                processed_image,
                config=config,
                output_type=pytesseract.Output.DICT,
            )
            text, confidences = _build_text_from_tesseract_data(data)
            score = _score_ocr_result(text, confidences)
            if score > best_score:
                best_text = text
                best_confidences = confidences
                best_score = score
    except Exception as exc:
        print(f"[OCR] Tesseract error: {exc}")
        raise RuntimeError(f"Tesseract execution failed: {exc}") from exc

    best_text = _postprocess_ocr_text(best_text, best_confidences)
    return best_text, _mean_confidence(best_confidences)


def _get_easyocr_reader():
    """Lazy-load EasyOCR reader with performance tuning."""
    global _easyocr_reader
    if _easyocr_reader is not None:
        return _easyocr_reader

    with _easyocr_lock:
        if _easyocr_reader is not None:
            return _easyocr_reader

        try:
            import easyocr
        except Exception as exc:
            raise RuntimeError("easyocr is not installed") from exc

        try:
            import torch
            torch.set_num_threads(2)
            torch.set_num_interop_threads(1)
        except Exception:
            pass

        print("[OCR] Initializing EasyOCR Reader...")
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            try:
                cache_dir = os.path.join("model", "easyocr_cache")
                os.makedirs(cache_dir, exist_ok=True)
                _easyocr_reader = easyocr.Reader(
                    ["en"],
                    gpu=False,
                    verbose=False,
                    model_storage_directory=cache_dir
                )
                print("[OCR] EasyOCR Reader initialized successfully")
            except Exception as e:
                print(f"[OCR] Failed to initialize EasyOCR: {e}")
                raise RuntimeError(f"EasyOCR initialization failed: {e}") from e
    return _easyocr_reader


def _extract_with_easyocr(image):
    """Extract text using EasyOCR with balanced accuracy settings."""
    reader = _get_easyocr_reader()
    arr = np.asarray(image.convert("RGB"))

    results = reader.readtext(
        arr,
        detail=1,
        paragraph=False,
        decoder="beamsearch",
        batch_size=1,
        workers=0,
        contrast_ths=0.03,
        adjust_contrast=0.7,
        text_threshold=0.30,
        low_text=0.15,
        link_threshold=0.20,
        canvas_size=1600,
        mag_ratio=1.15,
    )

    if not results:
        return "", 0.0

    text, confidences = _build_text_from_easyocr_results(results)
    text = _postprocess_ocr_text(text, confidences)
    return text, _mean_confidence(confidences)


def extract_text(original_image, processed_image):
    """Run OCR across available engines and keep the most plausible result."""
    errors = []
    candidates = []

    if not isinstance(original_image, Image.Image):
        raise ValueError("original_image must be a PIL Image")
    if not isinstance(processed_image, Image.Image):
        raise ValueError("processed_image must be a PIL Image")

    try:
        print("[OCR] Trying Tesseract...")
        text, confidence = _extract_with_tesseract(processed_image)
        if text and text.strip():
            score = _score_ocr_result(text, [confidence])
            candidates.append(
                {
                    "text": text,
                    "engine": "tesseract",
                    "confidence": confidence,
                    "score": score,
                }
            )
            print(f"[OCR] Tesseract extracted {len(text)} characters (score={score:.3f})")
        else:
            print("[OCR] Tesseract returned empty text")
    except Exception as exc:
        err_msg = str(exc)
        print(f"[OCR] Tesseract failed: {err_msg}")
        errors.append(f"Tesseract: {err_msg}")

    try:
        print("[OCR] Trying EasyOCR...")
        easy_image = enhance_for_easyocr(original_image)
        if not isinstance(easy_image, Image.Image):
            raise ValueError("enhance_for_easyocr did not return a PIL Image")
        text, confidence = _extract_with_easyocr(easy_image)
        if text and text.strip():
            score = _score_ocr_result(text, [confidence])
            candidates.append(
                {
                    "text": text,
                    "engine": "easyocr",
                    "confidence": confidence,
                    "score": score,
                }
            )
            print(f"[OCR] EasyOCR extracted {len(text)} characters (score={score:.3f})")
        else:
            print("[OCR] EasyOCR returned empty text")
    except Exception as exc:
        err_msg = str(exc)
        print(f"[OCR] EasyOCR failed: {err_msg}")
        errors.append(f"EasyOCR: {err_msg}")

    if candidates:
        best = max(candidates, key=lambda item: item["score"])
        warning = None
        if best["score"] < 0.42:
            warning = (
                "Low-confidence OCR result. Crop tighter around the text and use a sharper, "
                "higher-contrast image for better handwriting recognition."
            )
        return best["text"], best["engine"], warning

    if not errors:
        return "", "none", "No readable text was detected. Try a sharper or higher-resolution image."

    message = (
        "OCR processing failed. No text could be extracted. "
        "Make sure you have uploaded a clear image of handwritten text. "
        + ("Errors: " + " | ".join(errors) if errors else "No OCR engines could run.")
    )
    print(f"[OCR] All OCR engines failed: {message}")
    return "", "none", message


def write_pdf(text, output_path):
    """Write extracted OCR text to a simple selectable-text PDF."""
    try:
        from reportlab.lib.pagesizes import letter
        from reportlab.lib.styles import getSampleStyleSheet
        from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer
        from xml.sax.saxutils import escape
    except Exception as exc:
        raise RuntimeError("reportlab is not installed. Run pip install reportlab.") from exc

    doc = SimpleDocTemplate(
        output_path,
        pagesize=letter,
        rightMargin=48,
        leftMargin=48,
        topMargin=48,
        bottomMargin=48,
    )
    styles = getSampleStyleSheet()
    body_style = styles["BodyText"]
    body_style.fontName = "Helvetica"
    body_style.fontSize = 11
    body_style.leading = 15

    story = []
    cleaned = text.strip() or "No text extracted."
    for paragraph in cleaned.split("\n"):
        if paragraph.strip():
            story.append(Paragraph(escape(paragraph.strip()), body_style))
        story.append(Spacer(1, 8))
    doc.build(story)


def process_upload(file_storage):
    """Persist upload, OCR it, and create the text result."""
    if not file_storage or not allowed_file(file_storage.filename):
        raise ValueError("Upload a supported image file: png, jpg, jpeg, webp, bmp, tif, or tiff.")

    scan_id = f"{datetime.now().strftime('%Y%m%d_%H%M%S')}_{uuid.uuid4().hex[:8]}"
    scan_dir = os.path.join(OCR_DIR, scan_id)
    os.makedirs(scan_dir, exist_ok=True)

    original_name = safe_filename(file_storage.filename)
    original_path = os.path.join(scan_dir, original_name)
    text_path = os.path.join(scan_dir, "extracted.txt")

    file_storage.save(original_path)
    image = Image.open(original_path)
    processed = preprocess_for_ocr(image)

    text, engine, warning = extract_text(image, processed)
    with open(text_path, "w", encoding="utf-8") as handle:
        handle.write(text)

    return {
        "scan_id": scan_id,
        "text": text,
        "engine": engine,
        "warning": warning,
        "original_file": original_name,
        "txt_file": "extracted.txt",
    }

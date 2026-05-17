"""Inference and preprocessing for canvas handwriting recognition."""

import base64
import os
import sys
import uuid
from datetime import datetime
from io import BytesIO

import numpy as np
from PIL import Image, ImageFilter, ImageOps

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from backend.model import CLASSES, DIGIT_INDICES, LETTER_INDICES, load_or_create_model

MODEL_PATH = "model/saved_model.h5"
DEBUG_DIR = os.path.join("data", "debug_predictions")
CONFIDENCE_THRESHOLD = 0.45

_model = None

PREDICTION_CATEGORIES = {
    "digits": DIGIT_INDICES,
    "letters": LETTER_INDICES,
}

CATEGORY_ALIASES = {
    "digit": "digits",
    "digits": "digits",
    "number": "digits",
    "numbers": "digits",
    "letter": "letters",
    "letters": "letters",
}


def get_model():
    global _model
    if _model is None:
        _model = load_or_create_model(MODEL_PATH)
    return _model


def reload_model():
    global _model
    _model = load_or_create_model(MODEL_PATH)
    return _model


def normalize_prediction_category(category):
    if not category:
        return "digits"
    return CATEGORY_ALIASES.get(str(category).strip().lower(), "digits")


def _decode_base64_image(image_data):
    if "," in image_data:
        image_data = image_data.split(",", 1)[1]
    img_bytes = base64.b64decode(image_data)
    return Image.open(BytesIO(img_bytes))


def _canvas_to_stroke_image(img):
    """Return a grayscale image with white strokes on a black background."""
    if img.mode == "RGBA":
        rgba = img.convert("RGBA")
        rgb = np.asarray(rgba.convert("RGB"), dtype=np.float32)
        alpha = np.asarray(rgba.getchannel("A"), dtype=np.float32) / 255.0
        gray = np.dot(rgb[..., :3], [0.299, 0.587, 0.114]) * alpha
        return Image.fromarray(np.clip(gray, 0, 255).astype(np.uint8), mode="L")

    gray_img = img.convert("L")
    arr = np.asarray(gray_img, dtype=np.uint8)
    border = np.concatenate([arr[0, :], arr[-1, :], arr[:, 0], arr[:, -1]])
    if np.median(border) > 127:
        gray_img = ImageOps.invert(gray_img)
    return gray_img


def _otsu_threshold(arr):
    hist, _ = np.histogram(arr.ravel(), bins=256, range=(0, 256))
    total = arr.size
    sum_total = np.dot(np.arange(256), hist)
    sum_bg = 0.0
    weight_bg = 0.0
    max_var = 0.0
    threshold = 40

    for value in range(256):
        weight_bg += hist[value]
        if weight_bg == 0:
            continue
        weight_fg = total - weight_bg
        if weight_fg == 0:
            break
        sum_bg += value * hist[value]
        mean_bg = sum_bg / weight_bg
        mean_fg = (sum_total - sum_bg) / weight_fg
        var_between = weight_bg * weight_fg * (mean_bg - mean_fg) ** 2
        if var_between > max_var:
            max_var = var_between
            threshold = value

    return max(25, min(180, int(threshold)))


def _clean_binary(stroke_img):
    stroke_img = ImageOps.autocontrast(stroke_img)
    stroke_img = stroke_img.filter(ImageFilter.MedianFilter(size=3))
    arr = np.asarray(stroke_img, dtype=np.uint8)
    threshold = _otsu_threshold(arr)
    binary = (arr > threshold).astype(np.uint8) * 255
    img = Image.fromarray(binary, mode="L")
    img = img.filter(ImageFilter.MaxFilter(size=3))
    img = img.filter(ImageFilter.MinFilter(size=3))
    return img


def _crop_content(binary_img):
    arr = np.asarray(binary_img, dtype=np.uint8)
    rows = np.where(np.any(arr > 0, axis=1))[0]
    cols = np.where(np.any(arr > 0, axis=0))[0]
    if rows.size == 0 or cols.size == 0:
        return binary_img

    pad = max(4, int(max(arr.shape) * 0.02))
    top = max(0, rows[0] - pad)
    bottom = min(arr.shape[0], rows[-1] + pad + 1)
    left = max(0, cols[0] - pad)
    right = min(arr.shape[1], cols[-1] + pad + 1)
    return binary_img.crop((left, top, right, bottom))


def _resize_preserve_aspect(img, target_box=20):
    width, height = img.size
    if width <= 0 or height <= 0:
        return Image.new("L", (target_box, target_box), 0)
    scale = target_box / max(width, height)
    new_size = (max(1, int(round(width * scale))), max(1, int(round(height * scale))))
    return img.resize(new_size, Image.Resampling.LANCZOS)


def _center_on_canvas(glyph, canvas_size=28):
    canvas = Image.new("L", (canvas_size, canvas_size), 0)
    x = (canvas_size - glyph.size[0]) // 2
    y = (canvas_size - glyph.size[1]) // 2
    canvas.paste(glyph, (x, y))

    arr = np.asarray(canvas, dtype=np.float32)
    coords = np.argwhere(arr > 0)
    if coords.size == 0:
        return canvas

    weights = arr[coords[:, 0], coords[:, 1]]
    cy = float(np.average(coords[:, 0], weights=weights))
    cx = float(np.average(coords[:, 1], weights=weights))
    shift_x = int(round(canvas_size / 2 - cx))
    shift_y = int(round(canvas_size / 2 - cy))

    shifted = Image.new("L", (canvas_size, canvas_size), 0)
    shifted.paste(canvas, (shift_x, shift_y))
    return shifted


def _save_debug_images(original, processed, centered):
    os.makedirs(DEBUG_DIR, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    token = uuid.uuid4().hex[:8]
    base = f"{stamp}_{token}"
    paths = {
        "original": os.path.join(DEBUG_DIR, f"{base}_original.png"),
        "processed": os.path.join(DEBUG_DIR, f"{base}_processed.png"),
        "centered": os.path.join(DEBUG_DIR, f"{base}_centered.png"),
    }
    original.save(paths["original"])
    processed.save(paths["processed"])
    centered.save(paths["centered"])
    return paths


def preprocess_image(image_data, debug=True):
    """Convert a canvas image into a centered 28x28 model tensor."""
    source = _decode_base64_image(image_data)
    original = _canvas_to_stroke_image(source)
    processed = _clean_binary(original)
    cropped = _crop_content(processed)
    resized = _resize_preserve_aspect(cropped, target_box=20)
    centered = _center_on_canvas(resized, canvas_size=28)
    centered = ImageOps.autocontrast(centered)

    arr = np.asarray(centered, dtype=np.float32) / 255.0
    tensor = arr.reshape(1, 28, 28, 1)
    debug_paths = _save_debug_images(original, processed, centered) if debug else {}
    return tensor, debug_paths


def preprocess_from_array(arr):
    img = Image.fromarray(arr.astype(np.uint8)).convert("L")
    processed = _clean_binary(img)
    cropped = _crop_content(processed)
    centered = _center_on_canvas(_resize_preserve_aspect(cropped, 20), 28)
    result = np.asarray(centered, dtype=np.float32) / 255.0
    return result.reshape(1, 28, 28, 1)


def _build_prediction_result(probs, category, debug_paths=None):
    selected_category = normalize_prediction_category(category)
    visible_indices = PREDICTION_CATEGORIES[selected_category]
    visible_labels = [CLASSES[idx] for idx in visible_indices]
    visible_scores = np.array([float(probs[idx]) for idx in visible_indices], dtype=np.float32)
    score_sum = float(np.sum(visible_scores))
    if score_sum > 0:
        visible_scores = visible_scores / score_sum

    top1_relative_idx = int(np.argmax(visible_scores))
    top1_label = visible_labels[top1_relative_idx]
    top1_confidence = float(visible_scores[top1_relative_idx])
    is_uncertain = top1_confidence < CONFIDENCE_THRESHOLD

    top3_relative_idx = np.argsort(visible_scores)[::-1][:3]
    top3 = [
        {
            "label": visible_labels[idx],
            "confidence": float(visible_scores[idx]),
        }
        for idx in top3_relative_idx
    ]

    return {
        "category": selected_category,
        "classes": visible_labels,
        "predicted": "uncertain prediction" if is_uncertain else top1_label,
        "display_label": "?" if is_uncertain else top1_label,
        "raw_predicted": top1_label,
        "confidence": top1_confidence,
        "uncertain": is_uncertain,
        "threshold": CONFIDENCE_THRESHOLD,
        "top3": top3,
        "all_scores": [float(p) for p in visible_scores],
        "full_scores": [float(p) for p in probs],
        "debug_images": debug_paths or {},
    }


def predict(image_data, category=None):
    model = get_model()
    processed, debug_paths = preprocess_image(image_data, debug=True)
    probs = model.predict(processed, verbose=0)[0]
    return _build_prediction_result(probs, category, debug_paths=debug_paths)


def get_layer_activations(image_data):
    import tensorflow as tf

    model = get_model()
    processed, _debug_paths = preprocess_image(image_data, debug=False)

    layer_names = ["conv1", "pool1", "conv2", "pool2", "dense1", "output_layer"]
    available = [layer.name for layer in model.layers]

    activation_outputs = []
    activation_layer_names = []
    for name in layer_names:
        if name in available:
            activation_outputs.append(model.get_layer(name).output)
            activation_layer_names.append(name)

    if not activation_outputs:
        return {}

    activation_model = tf.keras.Model(inputs=model.inputs, outputs=activation_outputs)
    activations = activation_model.predict(processed, verbose=0)
    if not isinstance(activations, list):
        activations = [activations]

    result = {}
    for name, act in zip(activation_layer_names, activations):
        act_flat = act.flatten()
        if act_flat.size == 0:
            continue
        sample_count = min(64, len(act_flat))
        sample_idx = np.random.choice(len(act_flat), sample_count, replace=False)
        result[name] = {
            "mean": float(np.mean(act_flat)),
            "max": float(np.max(act_flat)),
            "min": float(np.min(act_flat)),
            "sample": [
                float(v)
                for v in np.interp(
                    act_flat[sample_idx],
                    [act_flat.min(), act_flat.max() + 1e-8],
                    [0, 1],
                )
            ],
        }

    return result


if __name__ == "__main__":
    dummy = np.zeros((200, 200), dtype=np.uint8)
    dummy[40:160, 95:105] = 255

    tmp = BytesIO()
    Image.fromarray(dummy).save(tmp, format="PNG")
    b64 = base64.b64encode(tmp.getvalue()).decode()

    result = predict(b64, category="digits")
    print(f"Predicted: {result['predicted']} ({result['confidence'] * 100:.1f}%)")
    print(f"Top 3: {result['top3']}")

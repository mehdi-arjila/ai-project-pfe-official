"""Flask API for handwriting recognition, training, and OCR scanning."""

import os
import re
import sys
import threading
import uuid
from datetime import datetime
from io import BytesIO

import numpy as np
from flask import Flask, jsonify, request, send_file, send_from_directory
from flask_cors import CORS

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from backend.model import CLASSES, CLASS_TO_INDEX
from backend.ocr import OCR_DIR
from backend.predict import (
    PREDICTION_CATEGORIES,
    get_layer_activations,
    normalize_prediction_category,
    predict,
    preprocess_from_array,
    reload_model,
)
from backend.task_queue import TaskQueue

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FRONTEND_DIR = os.path.join(ROOT_DIR, "frontend")
PLOTS_DIR = os.path.join(ROOT_DIR, "model", "plots")
DATA_DIR = os.path.join(ROOT_DIR, "data", "user_drawings")
MODEL_PATH = os.path.join(ROOT_DIR, "model", "saved_model.h5")

app = Flask(__name__, static_folder=FRONTEND_DIR)
CORS(app)

training_state = {
    "is_training": False,
    "progress": 0,
    "message": "idle",
    "last_result": None,
}

ocr_task_queue = TaskQueue(max_workers=1)

os.makedirs(PLOTS_DIR, exist_ok=True)
os.makedirs(DATA_DIR, exist_ok=True)
os.makedirs(OCR_DIR, exist_ok=True)

# Initialize OCR engines on startup in background
print("[API] Initializing OCR engines on startup (in background)...")
def _init_easyocr_background():
    """Pre-load OCR engines in a background thread."""
    try:
        from backend.ocr import _get_easyocr_reader, configure_tesseract

        tesseract_cmd = configure_tesseract()
        if tesseract_cmd:
            print(f"[API] Tesseract configured: {tesseract_cmd}")
        else:
            print("[API] Tesseract not found. Scanner will rely on EasyOCR fallback.")

        print("[API] Pre-loading EasyOCR reader...")
        _get_easyocr_reader()
        print("[API] EasyOCR reader pre-loaded successfully!")
    except Exception as e:
        print(f"[API] Note: EasyOCR will be loaded on first use ({e})")

# Start background initialization
init_thread = threading.Thread(target=_init_easyocr_background, daemon=True)
init_thread.start()


@app.after_request
def add_no_cache_headers(response):
    """Avoid stale frontend JS/CSS while the app is under active development."""
    response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
    response.headers["Pragma"] = "no-cache"
    response.headers["Expires"] = "0"
    return response


@app.route("/")
def index():
    return send_from_directory(FRONTEND_DIR, "index.html")


@app.route("/scanner")
def scanner():
    return send_from_directory(FRONTEND_DIR, "scanner.html")


@app.route("/ocr_test_engines", methods=["GET"])
def ocr_test_engines():
    """Test if OCR engines are available and working."""
    from backend.ocr import _get_easyocr_reader, configure_tesseract
    
    result = {
        "tesseract": {"available": False, "error": None},
        "easyocr": {"available": False, "error": None},
    }
    
    # Test Tesseract
    try:
        import pytesseract
        tesseract_cmd = configure_tesseract()
        if not tesseract_cmd:
            raise RuntimeError("Tesseract executable not found")
        pytesseract.get_tesseract_version()
        result["tesseract"]["available"] = True
        result["tesseract"]["path"] = tesseract_cmd
    except Exception as e:
        result["tesseract"]["error"] = str(e)
    
    # Test EasyOCR
    try:
        reader = _get_easyocr_reader()
        result["easyocr"]["available"] = True
    except Exception as e:
        result["easyocr"]["error"] = str(e)
    
    return jsonify(result)


@app.route("/health", methods=["GET"])
def health():
    model_exists = os.path.exists(MODEL_PATH)
    return jsonify(
        {
            "status": "ok",
            "model_loaded": model_exists,
            "classes": CLASSES,
            "num_classes": len(CLASSES),
            "prediction_categories": {
                name: [CLASSES[idx] for idx in indices]
                for name, indices in PREDICTION_CATEGORIES.items()
            },
            "timestamp": datetime.now().isoformat(),
            "is_training": training_state["is_training"],
        }
    )


@app.route("/predict", methods=["POST"])
def predict_endpoint():
    try:
        data = request.get_json(force=True)
        if not data or "image" not in data:
            return jsonify({"error": "Missing 'image' field in request body"}), 400

        category = normalize_prediction_category(data.get("category"))
        result = predict(data["image"], category=category)

        try:
            result["activations"] = get_layer_activations(data["image"])
        except Exception as exc:
            print(f"[API] Activation debug skipped: {exc}")
            result["activations"] = {}

        return jsonify(result)
    except Exception as exc:
        print(f"[API] Prediction error: {exc}")
        return jsonify({"error": str(exc)}), 500


@app.route("/save_drawing", methods=["POST"])
def save_drawing():
    try:
        data = request.get_json(force=True)
        image = data.get("image", "")
        label = data.get("label", "unknown").upper()

        if not image:
            return jsonify({"error": "No image provided"}), 400
        if len(label) != 1 or label not in CLASSES:
            return jsonify({"error": "Label must be a single supported character"}), 400

        import base64
        from io import BytesIO
        from PIL import Image

        if "," in image:
            image = image.split(",", 1)[1]

        img_bytes = base64.b64decode(image)
        img = Image.open(BytesIO(img_bytes)).convert("RGBA")
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
        filename = f"{label}_{timestamp}.png"
        save_path = os.path.join(DATA_DIR, label)
        os.makedirs(save_path, exist_ok=True)
        img.save(os.path.join(save_path, filename))
        return jsonify({"status": "saved", "filename": filename})
    except Exception as exc:
        print(f"[API] Save drawing error: {exc}")
        return jsonify({"error": str(exc)}), 500


@app.route("/train", methods=["POST"])
def train_endpoint():
    if training_state["is_training"]:
        return jsonify({"error": "Training already in progress"}), 409

    data = request.get_json(force=True) or {}
    epochs = int(data.get("epochs", 15))

    def run_training():
        training_state["is_training"] = True
        training_state["progress"] = 0
        training_state["message"] = "Loading balanced MNIST + EMNIST datasets..."

        try:
            from backend.train import train_model

            additional_data = None
            if data.get("use_user_data") and os.path.exists(DATA_DIR):
                additional_data = _load_user_drawings()

            training_state["message"] = f"Training for {epochs} epochs..."
            training_state["progress"] = 10
            result = train_model(epochs=epochs, additional_data=additional_data)
            reload_model()

            training_state["last_result"] = result
            training_state["message"] = f"Done. Accuracy: {result['test_accuracy'] * 100:.1f}%"
            training_state["progress"] = 100
        except Exception as exc:
            training_state["message"] = f"Training failed: {exc}"
            print(f"[Train] Error: {exc}")
        finally:
            training_state["is_training"] = False

    threading.Thread(target=run_training, daemon=True).start()
    return jsonify({"status": "started", "message": f"Training started for {epochs} epochs"})


@app.route("/train_status", methods=["GET"])
def train_status():
    return jsonify(training_state)


@app.route("/plots/<filename>")
def serve_plot(filename):
    return send_from_directory(PLOTS_DIR, filename)


@app.route("/plots", methods=["GET"])
def list_plots():
    try:
        files = [f for f in os.listdir(PLOTS_DIR) if f.endswith(".png")]
        files.sort(reverse=True)
        return jsonify({"plots": files})
    except Exception:
        return jsonify({"plots": []})


@app.route("/ocr_scan", methods=["POST"])
def ocr_scan():
    try:
        file_storage = request.files.get("image")
        if not file_storage or not file_storage.filename:
            return jsonify({"error": "No image provided"}), 400

        # Generate unique task ID
        task_id = f"ocr_{datetime.now().strftime('%Y%m%d_%H%M%S')}_{uuid.uuid4().hex[:8]}"

        # Save uploaded file temporarily
        temp_dir = os.path.join(OCR_DIR, ".temp")
        os.makedirs(temp_dir, exist_ok=True)
        temp_path = os.path.join(temp_dir, f"{task_id}_{file_storage.filename}")
        file_storage.save(temp_path)

        # Submit async task
        task = ocr_task_queue.submit(task_id, _process_ocr_async, temp_path, file_storage.filename)

        return jsonify({
            "task_id": task.task_id,
            "status": task.status,
            "message": "OCR processing started in background"
        }), 202  # 202 Accepted

    except Exception as exc:
        print(f"[OCR] Error: {exc}")
        return jsonify({"error": str(exc)}), 400


def _process_ocr_async(temp_path, original_filename):
    """Background task function for OCR processing."""
    from PIL import Image
    import traceback
    
    try:
        print(f"[OCR] Starting async processing for: {original_filename}")
        
        # Validate temp file exists
        if not os.path.exists(temp_path):
            raise FileNotFoundError(f"Temp file not found: {temp_path}")
        print(f"[OCR] Temp file verified: {temp_path} ({os.path.getsize(temp_path)} bytes)")
        
        # Load and validate the image
        image = Image.open(temp_path)
        print(f"[OCR] Image opened. Format: {image.format}, Size: {image.size}, Mode: {image.mode}")
        
        # Verify image is readable
        image.verify()
        image = Image.open(temp_path)  # verify() closes the file
        print(f"[OCR] Image verification passed")

        # Create scan directory
        scan_id = f"{datetime.now().strftime('%Y%m%d_%H%M%S')}_{uuid.uuid4().hex[:8]}"
        scan_dir = os.path.join(OCR_DIR, scan_id)
        os.makedirs(scan_dir, exist_ok=True)
        print(f"[OCR] Scan directory created: {scan_dir}")

        # Process only the text result needed by the scanner UI.
        from backend.ocr import (
            safe_filename,
            preprocess_for_ocr,
            extract_text,
        )

        original_name = safe_filename(original_filename)
        original_path = os.path.join(scan_dir, original_name)
        text_path = os.path.join(scan_dir, "extracted.txt")

        # Save original
        image.save(original_path)
        print(f"[OCR] Original image saved: {original_path}")

        # Preprocess and OCR
        print(f"[OCR] Starting preprocessing...")
        try:
            processed = preprocess_for_ocr(image)
            print(f"[OCR] Preprocessing complete. Processed image size: {processed.size}")
        except Exception as e:
            print(f"[OCR] Error during preprocessing: {e}")
            traceback.print_exc()
            raise

        print(f"[OCR] Starting text extraction...")
        try:
            text, engine, warning = extract_text(image, processed)
            print(f"[OCR] Text extraction complete. Engine: {engine}, Text length: {len(text)}, Warning: {warning}")
        except Exception as e:
            print(f"[OCR] Error during text extraction: {e}")
            traceback.print_exc()
            raise
        
        with open(text_path, "w", encoding="utf-8") as f:
            f.write(text)

        # Clean up temp file
        try:
            os.remove(temp_path)
        except:
            pass

        result = {
            "scan_id": scan_id,
            "text": text,
            "engine": engine,
            "warning": warning,
            "original_file": original_name,
            "txt_file": "extracted.txt",
        }
        print(f"[OCR] Task completed successfully. Text: {text[:100]}..." if text else "[OCR] Task completed (no text)")
        return result

    except Exception as e:
        print(f"[OCR] Fatal error during processing: {str(e)}")
        traceback.print_exc()
        try:
            os.remove(temp_path)
        except:
            pass
        raise


@app.route("/ocr_task_status/<task_id>", methods=["GET"])
def ocr_task_status(task_id):
    """Check the status of an OCR processing task."""
    task = ocr_task_queue.get_status(task_id)
    if not task:
        return jsonify({"error": "Task not found"}), 404

    response = {
        "task_id": task.task_id,
        "status": task.status,
        "progress": task.progress,
    }

    if task.status == "done" and task.result:
        result = task.result
        response["text"] = result.get("text", "")
        response["engine"] = result.get("engine", "")
        response["warning"] = result.get("warning")
        response["scan_id"] = result.get("scan_id", "")

    elif task.status == "error":
        response["error"] = task.error

    return jsonify(response)


@app.route("/ocr_file/<scan_id>/<filename>")
def ocr_file(scan_id, filename):
    scan_path = _scan_dir(scan_id)
    return send_from_directory(scan_path, filename)


@app.route("/download_txt/<scan_id>")
def download_txt(scan_id):
    path = os.path.join(_scan_dir(scan_id), "extracted.txt")
    return send_file(path, as_attachment=True, download_name="extracted_handwriting.txt")


@app.route("/download_pdf/<scan_id>")
def download_pdf(scan_id):
    path = os.path.join(_scan_dir(scan_id), "extracted.pdf")
    return send_file(path, as_attachment=True, download_name="extracted_handwriting.pdf")


@app.route("/<path:filename>")
def serve_static(filename):
    return send_from_directory(FRONTEND_DIR, filename)


def _scan_dir(scan_id):
    if not re.fullmatch(r"[0-9]{8}_[0-9]{6}_[a-f0-9]{8}", scan_id or ""):
        raise ValueError("Invalid scan id")
    path = os.path.abspath(os.path.join(OCR_DIR, scan_id))
    base = os.path.abspath(OCR_DIR)
    if os.path.commonpath([base, path]) != base:
        raise ValueError("Invalid scan path")
    return path


def _load_user_drawings():
    """Load saved correction images using the same preprocessing as inference."""
    from PIL import Image

    x_list, y_list = [], []
    for class_name in os.listdir(DATA_DIR):
        class_path = os.path.join(DATA_DIR, class_name)
        if not os.path.isdir(class_path):
            continue

        label = class_name.upper()
        if label not in CLASS_TO_INDEX:
            continue

        for fname in os.listdir(class_path):
            if not fname.lower().endswith(".png"):
                continue
            try:
                img = Image.open(os.path.join(class_path, fname)).convert("L")
                arr = np.asarray(img, dtype=np.uint8)
                tensor = preprocess_from_array(arr)
                x_list.append(tensor.reshape(28, 28, 1))
                y_list.append(CLASS_TO_INDEX[label])
            except Exception:
                continue

    if not x_list:
        return None
    return np.asarray(x_list, dtype="float32"), np.asarray(y_list, dtype="int64")


if __name__ == "__main__":
    port = 5000
    print("=" * 55)
    print("  Handwriting Recognition API - Starting...")
    print(f"  Frontend: http://localhost:{port}")
    print(f"  Scanner:  http://localhost:{port}/scanner")
    print(f"  Health:   http://localhost:{port}/health")
    print("=" * 55)
    app.run(host="0.0.0.0", port=port, debug=False)

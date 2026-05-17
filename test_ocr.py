#!/usr/bin/env python
"""Diagnostic script to test OCR functionality."""

import os
import sys
from PIL import Image
import numpy as np

print("=" * 60)
print("OCR DIAGNOSTIC TEST")
print("=" * 60)

# Test 1: Check dependencies
print("\n[1] Checking Dependencies...")
try:
    import pytesseract
    from backend.ocr import configure_tesseract
    tesseract_cmd = configure_tesseract()
    if tesseract_cmd:
        print(f"  [OK] pytesseract installed, binary found at: {tesseract_cmd}")
    else:
        print("  [NO] pytesseract installed, but Tesseract binary was not found")
except ImportError:
    print("  [NO] pytesseract NOT installed")

try:
    import easyocr
    print("  [OK] easyocr installed")
except ImportError:
    print("  [NO] easyocr NOT installed")

try:
    import cv2
    print("  [OK] cv2 (OpenCV) installed")
except ImportError:
    print("  [NO] cv2 (OpenCV) NOT installed - will use PIL fallback")

# Test 2: Check backend imports
print("\n[2] Checking Backend Imports...")
try:
    from backend.ocr import preprocess_for_ocr, extract_text, _get_easyocr_reader
    print("  [OK] OCR module imports successful")
except Exception as e:
    print(f"  [NO] OCR module import failed: {e}")
    sys.exit(1)

# Test 3: Create test image
print("\n[3] Creating Test Image...")
try:
    # Create a simple test image with text
    test_img = Image.new('RGB', (200, 100), color='white')
    test_path = 'test_image.png'
    test_img.save(test_path)
    print(f"  [OK] Test image created: {test_path}")
except Exception as e:
    print(f"  [NO] Failed to create test image: {e}")
    sys.exit(1)

# Test 4: Test preprocessing
print("\n[4] Testing Image Preprocessing...")
try:
    processed = preprocess_for_ocr(test_img)
    print(f"  [OK] Preprocessing successful (output size: {processed.size})")
except Exception as e:
    print(f"  [NO] Preprocessing failed: {e}")
    import traceback
    traceback.print_exc()

# Test 5: Test OCR extraction
print("\n[5] Testing OCR Extraction...")
try:
    text, engine, warning = extract_text(test_img, processed)
    print(f"  [OK] OCR extraction completed")
    print(f"    - Engine used: {engine}")
    print(f"    - Text extracted: '{text}'")
    if warning:
        print(f"    - Warning: {warning}")
except Exception as e:
    print(f"  [NO] OCR extraction failed: {e}")
    import traceback
    traceback.print_exc()

# Test 6: Test EasyOCR Reader
print("\n[6] Testing EasyOCR Reader Initialization...")
try:
    reader = _get_easyocr_reader()
    print(f"  [OK] EasyOCR reader initialized: {type(reader)}")
except Exception as e:
    print(f"  [NO] EasyOCR reader initialization failed: {e}")
    import traceback
    traceback.print_exc()

# Cleanup
print("\n[7] Cleanup...")
try:
    if os.path.exists(test_path):
        os.remove(test_path)
        print("  [OK] Test image removed")
except:
    pass

print("\n" + "=" * 60)
print("DIAGNOSTIC TEST COMPLETE")
print("=" * 60)

# Debugging Scanner Upload Failure

If your scanner says "failed" when uploading a picture, follow these steps:

## Step 1: Check the Console Logs

When you upload an image:
1. **Open your browser's Developer Console** (F12 or Right-click → Inspect)
2. Go to the **Console** tab
3. Look for messages starting with `[Scanner]` or `[OCR]`
4. Take note of any error messages

The error message will tell you exactly what went wrong.

## Step 2: Check the Server Logs

1. Look at the terminal/console where you ran `python main.py`
2. Watch for log messages starting with `[OCR]`
3. These will show:
   - File upload details
   - Image format/size
   - Which OCR engine tried to process it
   - Why it failed

## Step 3: Run the Diagnostic Test

```bash
python test_ocr.py
```

This will test:
- ✓ All OCR dependencies (Tesseract, EasyOCR, OpenCV)
- ✓ Image preprocessing
- ✓ Text extraction
- ✓ Error handling

The output will tell you which components are working/failing.

## Step 4: Common Issues & Solutions

### Issue: "pytesseract is not installed"
**Solution:** Tesseract-OCR isn't installed on your computer
- Download from: https://github.com/UB-Mannheim/tesseract/wiki
- Install it
- Restart the server

### Issue: "EasyOCR initialization failed"
**Solution:** EasyOCR needs to download models (~100MB first time)
- Make sure you have internet connection
- First scan will be slow (~30-40 seconds) as it downloads models
- Subsequent scans will be faster

### Issue: "No readable text was detected"
**Solution:** The image doesn't have clear text
- Try uploading a clearer/higher-resolution image
- Make sure handwriting is dark and background is light
- Ensure the image is at least 800x800 pixels

### Issue: "No image provided"
**Solution:** The file didn't upload correctly
- Try a different image file
- Make sure the file is under 10MB
- Supported formats: PNG, JPG, JPEG, WEBP, BMP, TIF, TIFF

## Step 5: Check System Requirements

Make sure all dependencies are installed:

```bash
pip install -r requirements.txt
```

You need:
- Python 3.7+
- Flask
- TensorFlow
- Pillow
- NumPy
- EasyOCR
- PyTesseract

## Step 6: Test with a Sample Image

1. Take a screenshot of this text or write simple text on paper
2. Scan/photograph it
3. Upload to the scanner

If this works, your setup is correct and you just need better image quality.

## Debug Mode: Enable Verbose Logging

Edit `backend/api.py` and add this at line 3:
```python
import logging
logging.basicConfig(level=logging.DEBUG)
```

Then restart the server for more detailed logs.

## Still Having Issues?

1. Check the error message in browser console
2. Check server console logs  
3. Run `python test_ocr.py`
4. Share the error messages from steps 1-3

The error messages will guide you to the solution!

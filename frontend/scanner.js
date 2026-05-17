/**
 * scanner.js - Simple upload, OCR, and copy behavior for the scanner page.
 */

(function () {
  'use strict';

  const API = window.location.origin;
  const fileInput = document.getElementById('scan-file');
  const uploadZone = document.getElementById('upload-zone');
  const uploadLabel = document.getElementById('upload-label');
  const btnProcess = document.getElementById('btn-process');
  const btnClear = document.getElementById('btn-clear-scan');
  const btnCopy = document.getElementById('btn-copy-text');
  const ocrText = document.getElementById('ocr-text');
  const scanMeta = document.getElementById('scan-meta');
  const statusDot = document.getElementById('status-dot');
  const statusText = document.getElementById('status-text');
  const loadingOverlay = document.getElementById('loading-overlay');
  const loadingStatus = document.getElementById('loading-status');
  const progressFill = document.getElementById('progress-fill');
  const progressText = document.getElementById('progress-text');

  let selectedFile = null;

  function setStatus(kind, text) {
    statusDot.className = `status-dot ${kind}`;
    statusText.textContent = text;
  }

  function showLoading(visible = true, message = 'Processing image...') {
    if (visible) {
      loadingOverlay.classList.remove('hidden');
      loadingStatus.textContent = message;
      setProgress(0);
    } else {
      loadingOverlay.classList.add('hidden');
    }
  }

  function setProgress(percent) {
    progressFill.style.width = percent + '%';
    progressText.textContent = Math.round(percent) + '%';
  }

  function showToast(message, type = 'info') {
    const container = document.getElementById('toast-container');
    const toast = document.createElement('div');
    toast.className = `toast ${type}`;
    toast.textContent = message;
    container.appendChild(toast);
    setTimeout(() => {
      toast.style.animation = 'toast-out .3s ease forwards';
      setTimeout(() => toast.remove(), 350);
    }, 3000);
  }

  function resetScanner() {
    selectedFile = null;
    fileInput.value = '';
    uploadLabel.textContent = 'Choose image';
    scanMeta.textContent = '';
    ocrText.value = '';
    btnProcess.disabled = true;
    btnCopy.disabled = true;
    setStatus('online', 'Ready');
    showLoading(false);
  }

  function handleFile(file) {
    if (!file || !file.type.startsWith('image/')) {
      showToast('Upload an image file.', 'error');
      return;
    }

    selectedFile = file;
    uploadLabel.textContent = file.name;
    scanMeta.textContent = '';
    ocrText.value = '';
    btnProcess.disabled = false;
    btnCopy.disabled = true;
    setStatus('online', 'Ready');
  }

  async function waitForTask(taskId) {
    // 360 attempts * 1000ms = 6 minutes timeout (increased from 2 minutes)
    for (let attempts = 0; attempts < 360; attempts += 1) {
      await new Promise((resolve) => setTimeout(resolve, 1000));

      try {
        const response = await fetch(`${API}/ocr_task_status/${taskId}`);
        const result = await response.json();
        
        if (!response.ok) {
          console.error('[OCR] Task status error:', result);
          throw new Error(result.error || 'Failed to check scan status');
        }

        console.log(`[OCR] Task status (attempt ${attempts + 1}): ${result.status}`);

        if (result.status === 'done') {
          console.log('[OCR] Task completed:', result);
          setProgress(100);
          return result;
        }
        if (result.status === 'error') {
          console.error('[OCR] Task failed:', result.error);
          throw new Error(result.error || 'OCR processing failed');
        }
        
        setStatus('busy', 'Scanning... (' + (attempts + 1) + 's)');
        setProgress(Math.min(95, 20 + (attempts / 360) * 75));
      } catch (err) {
        console.error('[OCR] Error checking task status:', err);
        throw err;
      }
    }

    throw new Error('OCR processing timeout - taking too long. First scan may take 60+ seconds while models download.');
  }

  async function processScan() {
    if (!selectedFile) return;

    showLoading(true, 'Uploading image...');
    setProgress(10);
    btnProcess.disabled = true;
    btnCopy.disabled = true;
    scanMeta.textContent = '';
    ocrText.value = '';

    try {
      const formData = new FormData();
      formData.append('image', selectedFile);

      console.log('[Scanner] Starting upload for file:', selectedFile.name, selectedFile.size, 'bytes');
      setProgress(15);
      const uploadResponse = await fetch(`${API}/ocr_scan`, {
        method: 'POST',
        body: formData,
      });
      
      const uploadResult = await uploadResponse.json();
      console.log('[Scanner] Upload response:', uploadResponse.status, uploadResult);
      
      if (!uploadResponse.ok) {
        throw new Error(uploadResult.error || `Server error: ${uploadResponse.status}`);
      }

      console.log('[Scanner] Task created:', uploadResult.task_id);
      setProgress(20);
      showLoading(true, 'Processing with OCR... This may take 30-60s on first scan while models download.');
      const result = await waitForTask(uploadResult.task_id);
      
      console.log('[Scanner] OCR result:', result);
      ocrText.value = result.text || '';
      scanMeta.textContent = result.engine ? `Engine: ${result.engine}` : '';
      btnCopy.disabled = !ocrText.value.trim();
      setStatus('online', 'Complete');

      if (result.warning) {
        showToast(result.warning, 'info');
      } else {
        showToast('Scan complete.', 'success');
      }
    } catch (err) {
      console.error('[Scanner] Error during scan:', err);
      setStatus('offline', 'Failed');
      showToast(err.message, 'error');
    } finally {
      showLoading(false);
      btnProcess.disabled = !selectedFile;
    }
  }

  async function copyText() {
    const text = ocrText.value.trim();
    if (!text) return;
    try {
      await navigator.clipboard.writeText(text);
    } catch {
      ocrText.select();
      document.execCommand('copy');
    }
    showToast('Text copied.', 'success');
  }

  fileInput.addEventListener('change', () => handleFile(fileInput.files[0]));
  btnProcess.addEventListener('click', processScan);
  btnClear.addEventListener('click', resetScanner);
  btnCopy.addEventListener('click', copyText);

  uploadZone.addEventListener('dragover', (event) => {
    event.preventDefault();
    uploadZone.classList.add('dragging');
  });

  uploadZone.addEventListener('dragleave', () => {
    uploadZone.classList.remove('dragging');
  });

  uploadZone.addEventListener('drop', (event) => {
    event.preventDefault();
    uploadZone.classList.remove('dragging');
    handleFile(event.dataTransfer.files[0]);
  });

  resetScanner();
})();

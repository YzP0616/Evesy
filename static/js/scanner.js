(function () {
  const csrfMeta = document.querySelector('meta[name="csrf-token"]');
  const csrfToken = csrfMeta ? csrfMeta.getAttribute('content') : '';

  const eventSelect = document.getElementById('eventSelect');
  const cameraSelect = document.getElementById('cameraSelect');
  const startBtn = document.getElementById('startScanBtn');
  const stopBtn = document.getElementById('stopScanBtn');
  const refreshCamBtn = document.getElementById('refreshCamBtn');
  const statusBadge = document.getElementById('scannerStatusBadge');
  const cameraErrorBox = document.getElementById('cameraErrorBox');
  const placeholder = document.getElementById('cameraPlaceholder');

  const resultBox = document.getElementById('scanResultBox');
  const resultTitle = document.getElementById('resultTitle');
  const resultMessage = document.getElementById('resultMessage');
  const detailsEl = document.getElementById('participantDetails');
  const resEvent = document.getElementById('resEvent');
  const resName = document.getElementById('resName');
  const resRegId = document.getElementById('resRegId');
  const resOrg = document.getElementById('resOrg');
  const resStatus = document.getElementById('resStatus');
  const resTime = document.getElementById('resTime');

  const manualForm = document.getElementById('manualCheckinForm');
  const manualInput = document.getElementById('manualRegId');
  const manualSubmitBtn = document.getElementById('manualSubmitBtn');
  const scanHistoryList = document.getElementById('scanHistoryList');

  const liveTotal = document.getElementById('liveTotal');
  const liveCheckedIn = document.getElementById('liveCheckedIn');
  const livePct = document.getElementById('livePct');

  let html5QrCode = null;
  let isScanning = false;
  let isVerifying = false;
  let lastScannedToken = '';
  let lastScanTimestamp = 0;
  const sessionHistory = [];

  function getSelectedEventId() {
    if (!eventSelect) return null;
    const val = parseInt(eventSelect.value, 10);
    return Number.isNaN(val) ? null : val;
  }

  function showCameraError(msg) {
    if (!msg) {
      cameraErrorBox.classList.add('hidden');
      cameraErrorBox.textContent = '';
      return;
    }
    cameraErrorBox.textContent = msg;
    cameraErrorBox.classList.remove('hidden');
  }

  function setStatusBadge(label, variant) {
    statusBadge.textContent = label;
    statusBadge.className = 'badge badge-' + variant;
  }

  function updateLiveStats(stats) {
    if (!stats) return;
    if (liveTotal) liveTotal.textContent = stats.total;
    if (liveCheckedIn) liveCheckedIn.textContent = stats.checked_in;
    if (livePct) livePct.textContent = stats.attendance_percentage + '%';
  }

  function escapeHtml(str) {
    return String(str || '')
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;')
      .replace(/'/g, '&#39;');
  }

  function addHistoryItem(label, detail, variant) {
    if (sessionHistory.length === 0) {
      scanHistoryList.innerHTML = '';
    }
    const time = new Date().toLocaleTimeString();
    sessionHistory.unshift({ label, detail, variant, time });
    if (sessionHistory.length > 8) sessionHistory.pop();

    scanHistoryList.innerHTML = sessionHistory
      .map((item) => {
        return (
          '<div style="display:flex;justify-content:space-between;align-items:center;padding:8px 0;border-bottom:1px solid var(--border);gap:10px;">' +
          '<div><strong style="color:var(--navy);">' + escapeHtml(item.label) + '</strong><div style="font-size:0.78rem;color:var(--text-subtle);">' + escapeHtml(item.detail) + '</div></div>' +
          '<div style="text-align:right;"><span class="badge badge-' + item.variant + '">' + escapeHtml(item.time) + '</span></div>' +
          '</div>'
        );
      })
      .join('');
  }

  function renderResult(stateClass, title, message, participant) {
    resultBox.className = 'scan-result-card ' + stateClass;
    resultTitle.textContent = title;
    resultMessage.textContent = message;

    if (participant) {
      if (resEvent) resEvent.textContent = participant.event_name || '—';
      resName.textContent = participant.full_name;
      resRegId.textContent = participant.registration_id;
      resOrg.textContent = participant.organization;
      resStatus.textContent = participant.attendance_status;
      resTime.textContent = participant.check_in_time || '—';
      detailsEl.classList.remove('hidden');
    } else {
      detailsEl.classList.add('hidden');
    }
  }

  async function verifyEndpoint(url, bodyPayload) {
    const eventId = getSelectedEventId();
    if (!eventId) {
      renderResult(
        'state-error',
        'No Event Selected',
        'Please select an event before scanning or checking in participants.',
        null
      );
      return;
    }

    isVerifying = true;
    try {
      const response = await fetch(url, {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          'X-CSRF-Token': csrfToken,
        },
        body: JSON.stringify(Object.assign({}, bodyPayload, { event_id: eventId })),
      });

      const data = await response.json();

      if (data.stats) {
        updateLiveStats(data.stats);
      }

      if (data.status === 'checked_in') {
        renderResult(
          'state-success',
          'Check-In Successful',
          data.message,
          data.participant
        );
        addHistoryItem(
          data.participant.full_name,
          data.participant.registration_id + ' – Checked In',
          'success'
        );
      } else if (data.status === 'already_checked_in') {
        renderResult(
          'state-warning',
          'Already Checked In',
          data.message,
          data.participant
        );
        addHistoryItem(
          data.participant.full_name,
          data.participant.registration_id + ' – Duplicate scan blocked',
          'warning'
        );
      } else if (data.status === 'wrong_event') {
        renderResult(
          'state-error',
          'Wrong Event Ticket',
          data.message,
          data.participant
        );
        addHistoryItem(
          data.participant ? data.participant.full_name : 'Wrong Event',
          data.message,
          'error'
        );
      } else if (data.status === 'invalid') {
        renderResult('state-error', 'Verification Failed', data.message, null);
        addHistoryItem('Unrecognized Ticket', data.message, 'error');
      } else {
        renderResult(
          'state-error',
          'System Error',
          data.message || 'Unable to verify attendance due to a database error.',
          null
        );
      }
    } catch (err) {
      renderResult(
        'state-error',
        'Connection Error',
        'Could not reach the Evesy server to verify this ticket. Please check that the server is running.',
        null
      );
    } finally {
      isVerifying = false;
    }
  }

  async function loadCameras() {
    showCameraError('');
    if (typeof Html5Qrcode === 'undefined') {
      cameraSelect.innerHTML = '<option value="">Scanner library failed to load</option>';
      showCameraError('html5-qrcode library could not be loaded.');
      return;
    }

    try {
      const devices = await Html5Qrcode.getCameras();
      cameraSelect.innerHTML = '';
      if (!devices || devices.length === 0) {
        cameraSelect.innerHTML = '<option value="">No camera detected</option>';
        return;
      }
      devices.forEach((cam, index) => {
        const option = document.createElement('option');
        option.value = cam.id;
        option.textContent = cam.label || 'Camera ' + (index + 1);
        cameraSelect.appendChild(option);
      });
    } catch (err) {
      cameraSelect.innerHTML = '<option value="">Camera permission needed</option>';
      showCameraError(
        'Unable to enumerate cameras. Grant camera access in your browser or use Manual Registration ID Lookup.'
      );
    }
  }

  async function startScanning() {
    if (isScanning) return;
    if (!getSelectedEventId()) {
      showCameraError('Please select an event before starting the QR scanner.');
      return;
    }
    showCameraError('');

    if (typeof Html5Qrcode === 'undefined') {
      showCameraError('QR scanner library is unavailable.');
      return;
    }

    if (!html5QrCode) {
      html5QrCode = new Html5Qrcode('qr-reader');
    }

    const selectedCameraId = cameraSelect.value;
    const cameraConfig = selectedCameraId
      ? { deviceId: { exact: selectedCameraId } }
      : { facingMode: 'environment' };

    try {
      if (placeholder) placeholder.classList.add('hidden');
      await html5QrCode.start(
        cameraConfig,
        { fps: 10, qrbox: { width: 240, height: 240 } },
        (decodedText) => {
          const now = Date.now();
          if (
            isVerifying ||
            (decodedText === lastScannedToken && now - lastScanTimestamp < 2800)
          ) {
            return;
          }
          lastScannedToken = decodedText;
          lastScanTimestamp = now;
          verifyEndpoint('/api/verify-qr', { qr_token: decodedText });
        },
        () => {}
      );

      isScanning = true;
      startBtn.disabled = true;
      stopBtn.disabled = false;
      setStatusBadge('Scanning Active', 'success');
    } catch (err) {
      if (placeholder) placeholder.classList.remove('hidden');
      setStatusBadge('Camera Error', 'error');
      showCameraError(
        'Could not start camera (' + err + '). Ensure camera permissions are allowed and no other app is using the webcam.'
      );
    }
  }

  async function stopScanning() {
    if (!isScanning || !html5QrCode) return;
    try {
      await html5QrCode.stop();
      await html5QrCode.clear();
    } catch (err) {
    } finally {
      isScanning = false;
      startBtn.disabled = false;
      stopBtn.disabled = true;
      if (placeholder) placeholder.classList.remove('hidden');
      setStatusBadge('Camera Idle', 'neutral');
    }
  }

  startBtn.addEventListener('click', startScanning);
  stopBtn.addEventListener('click', stopScanning);
  refreshCamBtn.addEventListener('click', loadCameras);

  manualForm.addEventListener('submit', async (event) => {
    event.preventDefault();
    const regId = manualInput.value.trim();
    if (!regId) return;
    manualSubmitBtn.disabled = true;
    await verifyEndpoint('/api/manual-checkin', { registration_id: regId });
    manualSubmitBtn.disabled = false;
  });

  window.addEventListener('beforeunload', () => {
    if (isScanning && html5QrCode) {
      html5QrCode.stop().catch(() => {});
    }
  });

  loadCameras();
})();

// DOM Elements
const videoStream = document.getElementById('videoStream');
const videoPlaceholder = document.getElementById('videoPlaceholder');
const controlValue = document.getElementById('controlValue');
const statusBadge = document.getElementById('statusBadge');
const statusDot = document.getElementById('statusDot');
const statusText = document.getElementById('statusText');
const rangeFill = document.getElementById('rangeFill');
const fpsValue = document.getElementById('fpsValue');
const liveIndicator = document.getElementById('liveIndicator');
const startBtn = document.getElementById('startBtn');
const stopBtn = document.getElementById('stopBtn');

let currentValue = 1.0; // Start at middle of [0,2] range
let isConnected = false;
let isFeedActive = false;
let updateInterval = null;
let cameraStream = null;
let cameraWebSocket = null;
let videoElement = null;
let canvas = null;
let ctx = null;
let availableCameras = [];
let selectedCameraId = null;
let ipImage = null;
let ipSendTimer = null;

// Enumerate available cameras
async function enumerateCameras() {
    try {
        const devices = await navigator.mediaDevices.enumerateDevices();
        const videoDevices = devices.filter(device => device.kind === 'videoinput');
        
        const cameraSelect = document.getElementById('cameraSelect');
        if (!cameraSelect) {
            console.warn('Camera select element not found');
            return;
        }
        
        // Clear existing options
        cameraSelect.innerHTML = '<option value="">Select Camera...</option>';
        
        if (videoDevices.length === 0) {
            const option = document.createElement('option');
            option.value = '';
            option.textContent = 'No cameras found';
            option.disabled = true;
            cameraSelect.appendChild(option);
            console.log('No video input devices found');
            return;
        }
        
        availableCameras = videoDevices;
        videoDevices.forEach((device, index) => {
            const option = document.createElement('option');
            option.value = device.deviceId;
            // Use label if available, otherwise use index
            option.textContent = device.label || `Camera ${index + 1}`;
            cameraSelect.appendChild(option);
        });

        // Add IP Webcam option (points to server-configured video_url)
        const ipOption = document.createElement('option');
        ipOption.value = 'ip_webcam';
        ipOption.textContent = 'IP Webcam Stream';
        cameraSelect.appendChild(ipOption);
        
        console.log(`Found ${videoDevices.length} camera(s)`);
        
        // Auto-select first camera if available and none selected
        if (videoDevices.length > 0 && !selectedCameraId) {
            selectedCameraId = videoDevices[0].deviceId;
            cameraSelect.value = selectedCameraId;
        }
    } catch (error) {
        console.error('Error enumerating cameras:', error);
        const cameraSelect = document.getElementById('cameraSelect');
        if (cameraSelect) {
            cameraSelect.innerHTML = '<option value="">Error loading cameras</option>';
        }
    }
}

// Start feed using device camera
async function startFeed() {
    try {
        const cameraSelect = document.getElementById('cameraSelect');
        
        // If no cameras are listed, try to enumerate them first
        if (cameraSelect && cameraSelect.options.length <= 1) {
            console.log('No cameras found, attempting to enumerate...');
            await enumerateCameras();
        }
        
        const deviceId = cameraSelect.value || selectedCameraId;
        
        if (!deviceId) {
            alert('Please select a camera first. Click the refresh button (🔄) to load cameras.');
            return;
        }
        
        // If IP Webcam option selected, ask server to fetch and process the stream
        if (deviceId === 'ip_webcam') {
            try {
                // Tell server to start fetching the configured IP stream (server uses video_url)
                const resp = await fetch('/camera/use_stream', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({ use: true })
                });

                if (!resp.ok) throw new Error('Failed to request server to use IP stream');

                const info = await resp.json();

                // Show server-processed stream which now will be fed by the server's fetch thread
                videoStream.src = '/video_feed?' + new Date().getTime();
                videoStream.style.display = 'block';
                videoPlaceholder.classList.remove('visible');

                // Update UI state
                isFeedActive = true;
                startBtn.disabled = true;
                stopBtn.disabled = false;
                liveIndicator.classList.add('active');

                // Start updating control status
                if (updateInterval) clearInterval(updateInterval);
                updateInterval = setInterval(updateControlStatus, 100);
                updateControlStatus();
            } catch (err) {
                console.error('Error requesting server-side IP Webcam fetch:', err);
                alert('Failed to start IP Webcam on server. See console for details.');
            }

            return;
        }
        
        // Request camera access with specific device
        const constraints = {
            video: { 
                width: { ideal: 1280 },
                height: { ideal: 720 },
                deviceId: deviceId ? { exact: deviceId } : undefined
            } 
        };
        
        cameraStream = await navigator.mediaDevices.getUserMedia(constraints);
        
        // Create video element if it doesn't exist
        if (!videoElement) {
            videoElement = document.createElement('video');
            videoElement.autoplay = true;
            videoElement.playsInline = true;
            videoElement.style.display = 'none';
            document.body.appendChild(videoElement);
        }
        
        videoElement.srcObject = cameraStream;
        
        // Create canvas for frame capture
        if (!canvas) {
            canvas = document.createElement('canvas');
            canvas.style.display = 'none';
            document.body.appendChild(canvas);
            ctx = canvas.getContext('2d');
        }
        
        // Set canvas size to match video
        videoElement.addEventListener('loadedmetadata', () => {
            canvas.width = videoElement.videoWidth;
            canvas.height = videoElement.videoHeight;
        });
        
        // Connect to WebSocket for sending frames
        const protocol = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
        const wsUrl = `${protocol}//${window.location.host}/camera_feed`;
        cameraWebSocket = new WebSocket(wsUrl);
        
        cameraWebSocket.onopen = () => {
            console.log('Camera WebSocket connected');
            isFeedActive = true;
            startBtn.disabled = true;
            stopBtn.disabled = false;
            liveIndicator.classList.add('active');
            
            // Enumerate cameras again after permission is granted (to get proper labels)
            enumerateCameras().catch(err => {
                console.warn('Camera re-enumeration failed:', err);
            });
            
            // Start sending frames
            sendCameraFrames();
            
            // Start updating control status
            if (updateInterval) clearInterval(updateInterval);
            updateInterval = setInterval(updateControlStatus, 100);
            updateControlStatus();
        };
        
        cameraWebSocket.onerror = (error) => {
            console.error('Camera WebSocket error:', error);
            statusText.textContent = 'Connection Error';
        };
        
        cameraWebSocket.onclose = () => {
            console.log('Camera WebSocket closed');
        };
        
        // Display video stream
        videoStream.src = '/video_feed?' + new Date().getTime();
        videoStream.style.display = 'block';
        videoPlaceholder.classList.remove('visible');
        
    } catch (error) {
        console.error('Error accessing camera:', error);
        alert('Failed to access camera. Please ensure you have granted camera permissions.');
        statusText.textContent = 'Camera Error';
    }
}

// Send camera frames to backend
function sendCameraFrames() {
    if (!isFeedActive || !videoElement || !canvas || !ctx || !cameraWebSocket || cameraWebSocket.readyState !== WebSocket.OPEN) {
        return;
    }
    
    try {
        if (videoElement.readyState === videoElement.HAVE_ENOUGH_DATA) {
            // Draw video frame to canvas
            ctx.drawImage(videoElement, 0, 0, canvas.width, canvas.height);
            
            // Convert to base64
            const frameData = canvas.toDataURL('image/jpeg', 0.8);
            const base64Data = frameData.split(',')[1];
            
            // Send to backend
            cameraWebSocket.send(JSON.stringify({ frame: base64Data }));
        }
    } catch (error) {
        console.error('Error sending frame:', error);
    }
    
    // Continue sending frames at ~30fps
    setTimeout(sendCameraFrames, 33);
}

// Stop feed
async function stopFeed() {
    isFeedActive = false;
    
    // Stop camera stream
    if (cameraStream) {
        cameraStream.getTracks().forEach(track => track.stop());
        cameraStream = null;
    }
    
    // Close WebSocket
    if (cameraWebSocket) {
        cameraWebSocket.close();
        cameraWebSocket = null;
    }
    // Stop IP image sending if active
    if (ipSendTimer) {
        clearTimeout(ipSendTimer);
        ipSendTimer = null;
    }
    ipImage = null;

    // Tell server to stop fetching IP webcam if it was
    try {
        await fetch('/camera/use_stream', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ use: false })
        });
    } catch (err) {
        // Non-fatal
        console.warn('Failed to notify server to stop IP stream:', err);
    }
    
    // Stop video display
    if (videoElement && videoElement.srcObject) {
        videoElement.srcObject = null;
    }
    
    videoStream.src = '';
    videoStream.style.display = 'none';
    videoPlaceholder.classList.add('visible');
    startBtn.disabled = false;
    stopBtn.disabled = true;
    liveIndicator.classList.remove('active');
    
    // Stop updating control status
    if (updateInterval) clearInterval(updateInterval);
    
    statusText.textContent = 'Feed Stopped';
    statusDot.classList.remove('active');
    statusBadge.classList.remove('active');
    statusBadge.innerHTML = '<span class="badge-dot"></span><span>Inactive</span>';
    fpsValue.textContent = '--';
}

// Attach event listeners to buttons
startBtn.addEventListener('click', startFeed);
stopBtn.addEventListener('click', stopFeed);

// Update control value and status from backend
async function updateControlStatus() {
    try {
        const response = await fetch('/control_value');
        if (!response.ok) throw new Error('Failed to fetch');
        
        const data = await response.json();
        
        // Update value with animation
        if (Math.abs(currentValue - data.value) > 0.01) {
            animateValueChange(data.value);
        }
        
        currentValue = data.value;
        
        // Update range fill (now [0,2] instead of [-1,1])
        const fillPercentage = (data.value / 2) * 100;
        rangeFill.style.width = fillPercentage + '%';
        
        // Update selected prompt weight if one is selected (function checks internally)
        if (typeof window.updateSelectedPromptWeight === 'function') {
            window.updateSelectedPromptWeight(data.value);
        }
        
        // Handle prompt selection mode zone actions
        if (data.zone_action && typeof window.handlePromptZoneAction === 'function') {
            window.handlePromptZoneAction(data.zone_action);
        }
        
        // Update FPS
        if (data.fps !== undefined) {
            fpsValue.textContent = data.fps;
        }
        
        // Update status badge
        if (data.active) {
            statusBadge.classList.add('active');
            statusBadge.innerHTML = '<span class="badge-dot"></span><span>Active</span>';
            statusDot.classList.add('active');
            statusText.textContent = 'Active';
        } else {
            statusBadge.classList.remove('active');
            statusBadge.innerHTML = '<span class="badge-dot"></span><span>Inactive</span>';
            statusDot.classList.remove('active');
            statusText.textContent = 'Inactive';
        }
        
        // Mark as connected
        if (!isConnected) {
            isConnected = true;
            videoStream.style.opacity = '1';
        }
    } catch (error) {
        console.error('Error fetching control value:', error);
        if (isConnected) {
            isConnected = false;
            statusText.textContent = 'Disconnected';
        }
    }
}

// Animate value changes
function animateValueChange(newValue) {
    const startValue = currentValue;
    const startTime = Date.now();
    const duration = 300;
    
    function animate() {
        const elapsed = Date.now() - startTime;
        const progress = Math.min(elapsed / duration, 1);
        
        // Ease-out cubic
        const easeProgress = 1 - Math.pow(1 - progress, 3);
        const displayValue = startValue + (newValue - startValue) * easeProgress;
        
        controlValue.textContent = displayValue.toFixed(2);
        
        if (progress < 1) {
            requestAnimationFrame(animate);
        }
    }
    
    animate();
}

// Handle video stream connection
document.addEventListener('DOMContentLoaded', () => {
    // Initialize with placeholder shown
    videoPlaceholder.classList.add('visible');
    videoStream.style.display = 'none';
    
    // Try to enumerate cameras without permission first (some browsers allow this)
    enumerateCameras().catch(err => {
        console.log('Initial camera enumeration failed (permission may be required):', err);
    });
    
    // Listen for camera selection changes
    const cameraSelect = document.getElementById('cameraSelect');
    if (cameraSelect) {
        cameraSelect.addEventListener('change', (e) => {
            selectedCameraId = e.target.value;
            // If camera is active, restart with new camera
            if (isFeedActive) {
                stopFeed();
                setTimeout(() => startFeed(), 500);
            }
        });
    }
    
    // Add refresh cameras button handler
    const refreshCamerasBtn = document.getElementById('refreshCamerasBtn');
    if (refreshCamerasBtn) {
        refreshCamerasBtn.addEventListener('click', async () => {
            refreshCamerasBtn.disabled = true;
            refreshCamerasBtn.innerHTML = '<span>⏳</span>';
            
            try {
                // Try to get permission first to get proper labels
                try {
                    const stream = await navigator.mediaDevices.getUserMedia({ video: true });
                    stream.getTracks().forEach(track => track.stop());
                } catch (permError) {
                    console.log('Permission not granted, enumerating without labels');
                }
                
                await enumerateCameras();
            } catch (error) {
                console.error('Error refreshing cameras:', error);
            } finally {
                refreshCamerasBtn.disabled = false;
                refreshCamerasBtn.innerHTML = '<span>🔄</span>';
            }
        });
    }
    
    // Camera transformation controls
    const flipHBtn = document.getElementById('flipHBtn');
    const flipVBtn = document.getElementById('flipVBtn');
    const rotationSelect = document.getElementById('rotationSelect');
    
    // Load current transform settings
    async function loadCameraTransform() {
        try {
            const response = await fetch('/camera/transform');
            const settings = await response.json();
            
            if (flipHBtn) {
                flipHBtn.classList.toggle('active', settings.flip_h);
            }
            if (flipVBtn) {
                flipVBtn.classList.toggle('active', settings.flip_v);
            }
            if (rotationSelect) {
                rotationSelect.value = settings.rotation.toString();
            }
        } catch (error) {
            console.error('Error loading camera transform:', error);
        }
    }
    
    // Update camera transform on backend
    async function updateCameraTransform(updates) {
        try {
            const response = await fetch('/camera/transform', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify(updates)
            });
            const settings = await response.json();
            
            // Update UI to match backend state
            if (flipHBtn) {
                flipHBtn.classList.toggle('active', settings.flip_h);
            }
            if (flipVBtn) {
                flipVBtn.classList.toggle('active', settings.flip_v);
            }
            if (rotationSelect) {
                rotationSelect.value = settings.rotation.toString();
            }
        } catch (error) {
            console.error('Error updating camera transform:', error);
        }
    }
    
    // Horizontal flip button
    if (flipHBtn) {
        flipHBtn.addEventListener('click', async () => {
            const currentState = flipHBtn.classList.contains('active');
            await updateCameraTransform({ flip_h: !currentState });
        });
    }
    
    // Vertical flip button
    if (flipVBtn) {
        flipVBtn.addEventListener('click', async () => {
            const currentState = flipVBtn.classList.contains('active');
            await updateCameraTransform({ flip_v: !currentState });
        });
    }
    
    // Rotation select
    if (rotationSelect) {
        rotationSelect.addEventListener('change', async (e) => {
            await updateCameraTransform({ rotation: parseInt(e.target.value) });
        });
    }
    
    // Load initial transform settings
    loadCameraTransform();
    
    videoStream.addEventListener('load', () => {
        console.log('Video stream connected');
        videoStream.style.opacity = '1';
        videoStream.style.display = 'block';
        videoPlaceholder.classList.remove('visible');
        if (isFeedActive) {
            isConnected = true;
        }
    });
    
    videoStream.addEventListener('error', () => {
        console.error('Failed to load video stream');
        if (isFeedActive) {
            statusText.textContent = 'Stream Error';
            videoPlaceholder.classList.add('visible');
        }
    });
    
    videoStream.addEventListener('abort', () => {
        console.log('Video stream aborted');
        if (isFeedActive) {
            console.log('Attempting to reconnect...');
            setTimeout(() => {
                if (isFeedActive) {
                    videoStream.src = '/video_feed?' + new Date().getTime();
                }
            }, 1000);
        }
    });
});

// Update control value every 100ms for smooth UI updates
setInterval(updateControlStatus, 100);

// Initial call
updateControlStatus();

// Set initial range fill position (1.0 / 2.0 = 50%)
if (rangeFill) {
    rangeFill.style.width = '50%';
}

// Add smooth scroll behavior
document.documentElement.style.scrollBehavior = 'smooth';

console.log('Gesture to Music Maker - Frontend Loaded');

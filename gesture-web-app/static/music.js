// Music Playground JavaScript

let musicWebSocket = null;
let isPlaying = false;
let audioContext = null;
let audioQueue = [];
let nextPlayTime = 0; // Track when next chunk should play
let audioChunkCount = 0;
let currentGainNode = null; // For smooth crossfading
let smoothThread = null;
let liveModeEnabled = false;
let smoothModeEnabled = false;
let liveUpdateTimeout = null;
let lastConfig = null; // Track last config to detect changes
let selectedPromptIndex = null; // Index of the selected prompt for weight control (global scope)

// Initialize modern toggle buttons on page load
document.addEventListener('DOMContentLoaded', () => {
    const liveModeBtn = document.getElementById('liveModeBtn');
    const smoothModeBtn = document.getElementById('smoothModeBtn');
    
    if (liveModeBtn) {
        liveModeBtn.addEventListener('click', () => {
            const isActive = liveModeBtn.getAttribute('data-active') === 'true';
            liveModeBtn.setAttribute('data-active', !isActive);
            liveModeEnabled = !isActive;
            console.log('⚡ Live Mode:', liveModeEnabled ? 'ON' : 'OFF');
        });
    }
    
    if (smoothModeBtn) {
        smoothModeBtn.addEventListener('click', () => {
            const isActive = smoothModeBtn.getAttribute('data-active') === 'true';
            smoothModeBtn.setAttribute('data-active', !isActive);
            smoothModeEnabled = !isActive;
            console.log('🌊 Smooth Mode:', smoothModeEnabled ? 'ON' : 'OFF');
        });
    }
});

// Initialize audio context
function initAudioContext() {
    if (!audioContext) {
        audioContext = new (window.AudioContext || window.webkitAudioContext)();
        console.log('Audio context created, sample rate:', audioContext.sampleRate);
    }
    // Create a master gain node for instant muting
    if (!currentGainNode) {
        currentGainNode = audioContext.createGain();
        currentGainNode.connect(audioContext.destination);
    }
    return audioContext;
}

// Process audio queue - with seamless playback and buffering
async function processAudioQueue() {
    console.log('Starting audio queue processor...');
    nextPlayTime = audioContext.currentTime;
    
    while (isPlaying) {
        if (audioQueue.length > 0) {
            const audioBuffer = audioQueue.shift();
            try {
                const source = audioContext.createBufferSource();
                source.buffer = audioBuffer;
                source.connect(currentGainNode);
                
                // Schedule at calculated time to avoid gaps
                const scheduledTime = Math.max(audioContext.currentTime, nextPlayTime);
                source.start(scheduledTime);
                
                console.log('Playing audio chunk:', audioChunkCount++, 'Queue size:', audioQueue.length, 'Buffer:', (nextPlayTime - audioContext.currentTime).toFixed(2) + 's');
                
                // Update next play time
                nextPlayTime = scheduledTime + audioBuffer.duration;
                
                // Remove reference when done
                source.onended = () => {
                    source.disconnect();
                };
                
                // Keep a small buffer - if queue is getting low, wait for more data
                if (audioQueue.length < 2) {
                    await new Promise(resolve => setTimeout(resolve, 50));
                }
            } catch (error) {
                console.error('Error playing queued audio:', error);
            }
        } else {
            // Wait for more data
            await new Promise(resolve => setTimeout(resolve, 10));
        }
    }
    console.log('Audio queue processor stopped');
}

// Debounced live update - waits for user to stop changing before applying
function scheduleLiveUpdate(type = 'config') {
    if (!liveModeEnabled || !isPlaying) return;
    
    // Clear existing timeout
    if (liveUpdateTimeout) {
        clearTimeout(liveUpdateTimeout);
    }
    
    // Schedule new update after short delay (seamless feel but not too spammy)
    liveUpdateTimeout = setTimeout(() => {
        console.log('Applying live update:', type);
        if (type === 'prompts') {
            submitPromptsLive();
        } else {
            if (smoothModeEnabled) {
                startSmoothConfigUpdate();
            } else {
                submitConfigImmediately();
            }
        }
    }, 300); // 300ms debounce - feels immediate but avoids spam
}

// Add prompt row with modern ChatGPT-inspired design
function addPromptRow(text = '', weight = 1.0) {
    const promptsList = document.getElementById('prompts-list');
    const row = document.createElement('div');
    row.className = 'prompt-row';
    
    // Create prompt card container
    const promptCard = document.createElement('div');
    promptCard.className = 'prompt-card';
    
    // Text input container
    const inputContainer = document.createElement('div');
    inputContainer.className = 'prompt-input-container';
    
    const textarea = document.createElement('textarea');
    textarea.className = 'prompt-textarea';
    textarea.placeholder = 'Describe the music you want to generate...';
    textarea.value = text;
    textarea.rows = 1;
    
    // Auto-resize textarea
    textarea.addEventListener('input', function() {
        this.style.height = 'auto';
        this.style.height = Math.min(this.scrollHeight, 120) + 'px';
        
        clearTimeout(this.textTimeout);
        this.textTimeout = setTimeout(() => {
            scheduleLiveUpdate('prompts');
        }, 500);
    });
    
    inputContainer.appendChild(textarea);
    
    // Weight control container
    const weightContainer = document.createElement('div');
    weightContainer.className = 'prompt-weight-container';
    
    const weightLabel = document.createElement('div');
    weightLabel.className = 'prompt-weight-label';
    weightLabel.innerHTML = `
        <svg width="14" height="14" viewBox="0 0 24 24" fill="none">
            <path d="M12 2L2 7L12 12L22 7L12 2Z" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/>
            <path d="M2 17L12 22L22 17" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/>
            <path d="M2 12L12 17L22 12" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/>
        </svg>
        <span>Weight</span>
    `;
    
    const sliderContainer = document.createElement('div');
    sliderContainer.className = 'modern-slider-container';
    
    const slider = document.createElement('input');
    slider.type = 'range';
    slider.className = 'modern-slider';
    slider.min = '0';
    slider.max = '3';
    slider.step = '0.1';
    slider.value = weight;
    
    const sliderTrack = document.createElement('div');
    sliderTrack.className = 'slider-track';
    
    const sliderFill = document.createElement('div');
    sliderFill.className = 'slider-fill';
    sliderFill.style.width = ((weight / 3) * 100) + '%';
    
    const weightValue = document.createElement('div');
    weightValue.className = 'prompt-weight-value';
    weightValue.textContent = weight.toFixed(1);
    
    slider.addEventListener('input', (e) => {
        const val = parseFloat(e.target.value);
        weightValue.textContent = val.toFixed(1);
        sliderFill.style.width = ((val / 3) * 100) + '%';
        scheduleLiveUpdate('prompts');
    });
    
    sliderTrack.appendChild(sliderFill);
    sliderContainer.appendChild(sliderTrack);
    sliderContainer.appendChild(slider);
    
    weightContainer.appendChild(weightLabel);
    weightContainer.appendChild(sliderContainer);
    weightContainer.appendChild(weightValue);
    
    // Remove button
    const removeBtn = document.createElement('button');
    removeBtn.className = 'prompt-remove-btn';
    removeBtn.innerHTML = `
        <svg width="16" height="16" viewBox="0 0 16 16" fill="none">
            <path d="M12 4L4 12M4 4L12 12" stroke="currentColor" stroke-width="2" stroke-linecap="round"/>
        </svg>
    `;
    removeBtn.onclick = () => {
        // Get current index from dataset (always up to date)
        const currentIndex = parseInt(row.dataset.promptIndex);
        // Store if this prompt was selected before removal
        const wasSelected = (selectedPromptIndex === currentIndex);
        
        row.style.opacity = '0';
        row.style.transform = 'translateX(-20px)';
        setTimeout(() => {
            row.remove();
            // Update indices for remaining prompts (this will handle selection update)
            updatePromptIndices();
            
            // If the removed prompt was selected, deselect it
            if (wasSelected) {
                selectedPromptIndex = null;
                document.querySelectorAll('.prompt-card').forEach(card => {
                    card.classList.remove('selected-for-control');
                });
            }
            
            scheduleLiveUpdate('prompts');
        }, 200);
    };
    
    promptCard.appendChild(inputContainer);
    promptCard.appendChild(weightContainer);
    row.appendChild(promptCard);
    row.appendChild(removeBtn);
    
    promptsList.appendChild(row);
    
    // Update all indices after adding new prompt
    updatePromptIndices();
    
    // Get the index of this prompt (after updating indices)
    const promptIndex = parseInt(row.dataset.promptIndex);
    
    // Make prompt card clickable to select for gesture control
    promptCard.addEventListener('click', (e) => {
        // Don't select if clicking on textarea or slider
        if (e.target.tagName === 'TEXTAREA' || e.target.tagName === 'INPUT' || e.target.closest('.modern-slider-container')) {
            return;
        }
        
        // Deselect all prompts
        document.querySelectorAll('.prompt-card').forEach(card => {
            card.classList.remove('selected-for-control');
        });
        
        // Select this prompt
        promptCard.classList.add('selected-for-control');
        selectedPromptIndex = promptIndex;
        
        console.log(`Selected prompt ${promptIndex} for gesture control`);
    });
    
    // Trigger initial resize
    textarea.dispatchEvent(new Event('input'));
    
    // Entrance animation
    setTimeout(() => {
        row.style.opacity = '1';
        row.style.transform = 'translateY(0)';
    }, 10);
    
    return promptIndex;
}

// Helper function to update prompt indices after addition/removal
function updatePromptIndices() {
    const promptsList = document.getElementById('prompts-list');
    const rows = Array.from(promptsList.querySelectorAll('.prompt-row'));
    
    // Store which row was selected (by reference) before updating indices
    let selectedRow = null;
    if (selectedPromptIndex !== null) {
        selectedRow = rows.find(r => parseInt(r.dataset.promptIndex) === selectedPromptIndex);
    }
    
    // Update all indices to match their current position
    rows.forEach((r, idx) => {
        r.dataset.promptIndex = idx;
    });
    
    // Update selectedPromptIndex to match the new index of the selected row
    if (selectedRow) {
        const newIndex = rows.indexOf(selectedRow);
        if (newIndex >= 0) {
            selectedPromptIndex = newIndex;
            console.log(`Updated selected prompt index to ${newIndex}`);
        } else {
            // Selected row was removed
            selectedPromptIndex = null;
            document.querySelectorAll('.prompt-card').forEach(card => {
                card.classList.remove('selected-for-control');
            });
        }
    } else if (selectedPromptIndex !== null && selectedPromptIndex >= rows.length) {
        // Selected index is out of bounds
        selectedPromptIndex = null;
        document.querySelectorAll('.prompt-card').forEach(card => {
            card.classList.remove('selected-for-control');
        });
    }
}

// Update selected prompt weight based on gesture control value (global function)
window.updateSelectedPromptWeight = function(controlValue) {
    if (selectedPromptIndex === null) return;
    
    const promptsList = document.getElementById('prompts-list');
    const rows = Array.from(promptsList.querySelectorAll('.prompt-row'));
    
    // Find row by index (indices are always up to date)
    const row = rows[selectedPromptIndex];
    
    if (row) {
        const slider = row.querySelector('.modern-slider');
        const weightValue = row.querySelector('.prompt-weight-value');
        const sliderFill = row.querySelector('.slider-fill');
        
        if (slider && weightValue && sliderFill) {
            // Clamp value to [0, 2] and update slider (slider max is 3, so we scale)
            const newWeight = Math.max(0, Math.min(2, controlValue));
            slider.value = newWeight;
            weightValue.textContent = newWeight.toFixed(1);
            sliderFill.style.width = ((newWeight / 3) * 100) + '%';
            
            // If Live mode is enabled, update prompts immediately
            if (liveModeEnabled && isPlaying) {
                scheduleLiveUpdate('prompts');
            }
        }
    } else {
        // Prompt was removed, deselect
        selectedPromptIndex = null;
        document.querySelectorAll('.prompt-card').forEach(card => {
            card.classList.remove('selected-for-control');
        });
    }
};

// Handle prompt zone actions from gesture control (global function)
window.handlePromptZoneAction = function(action) {
    const promptsList = document.getElementById('prompts-list');
    const rows = Array.from(promptsList.querySelectorAll('.prompt-row'));
    
    if (rows.length === 0) return;
    
    if (action === 'up') {
        // Move selection up (decrease index)
        if (selectedPromptIndex === null) {
            // If nothing selected, select the last prompt
            selectedPromptIndex = rows.length - 1;
        } else if (selectedPromptIndex > 0) {
            // Move up one
            selectedPromptIndex--;
        } else {
            // Already at top, wrap to bottom
            selectedPromptIndex = rows.length - 1;
        }
    } else if (action === 'down') {
        // Move selection down (increase index)
        if (selectedPromptIndex === null) {
            // If nothing selected, select the first prompt
            selectedPromptIndex = 0;
        } else if (selectedPromptIndex < rows.length - 1) {
            // Move down one
            selectedPromptIndex++;
        } else {
            // Already at bottom, wrap to top
            selectedPromptIndex = 0;
        }
    }
    
    // Update visual selection
    document.querySelectorAll('.prompt-card').forEach(card => {
        card.classList.remove('selected-for-control');
    });
    
    if (selectedPromptIndex !== null && rows[selectedPromptIndex]) {
        const selectedCard = rows[selectedPromptIndex].querySelector('.prompt-card');
        if (selectedCard) {
            selectedCard.classList.add('selected-for-control');
            // Scroll into view if needed
            selectedCard.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
        }
    }
    
    console.log(`Prompt selection changed to index ${selectedPromptIndex} via gesture`);
    
    // After changing selection, set backend control value to the newly selected prompt's weight
    if (selectedPromptIndex !== null && rows[selectedPromptIndex]) {
        try {
            const weight = parseFloat(rows[selectedPromptIndex].querySelector('.modern-slider').value);
            // Clamp to [0,2] for server control
            const clamped = Math.max(0, Math.min(2, weight));
            setControlValueOnServer(clamped);
        } catch (err) {
            console.warn('Could not set server control from selected prompt:', err);
        }
    }
};


// When the user (or gesture) selects a prompt, update the backend control value
async function setControlValueOnServer(value) {
    try {
        const v = Math.max(0, Math.min(2, parseFloat(value)));
        const resp = await fetch('/control_value', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ value: v })
        });
        if (!resp.ok) throw new Error('Failed to set control value');
        const data = await resp.json();
        // Update local displayed control value quickly
        if (typeof window.updateSelectedPromptWeight === 'function') {
            window.updateSelectedPromptWeight(data.value);
        }
    } catch (err) {
        console.error('Error setting control value on server:', err);
    }
}

// Submit prompts live - seamlessly without interruption
function submitPromptsLive() {
    const prompts = [];
    document.querySelectorAll('.prompt-row').forEach(row => {
        const text = row.querySelector('.prompt-textarea').value;
        const weight = parseFloat(row.querySelector('.modern-slider').value);
        if (text.trim()) {
            prompts.push({ text: text.trim(), weight });
        }
    });
    
    if (musicWebSocket && musicWebSocket.readyState === WebSocket.OPEN && prompts.length > 0) {
        console.log('Sending prompts seamlessly:', prompts);
        musicWebSocket.send(JSON.stringify({ command: 'update_prompts', prompts }));
        updateStatus('🎵 Prompts updated');
    }
}

// Setup slider value displays (kept for compatibility, knobs handle their own values)
function setupSliders() {
    // No longer needed - rotary knobs handle their own value display
    console.log('Knobs initialized instead of sliders');
}

// Get current config from UI
function getConfig() {
    const prompts = [];
    document.querySelectorAll('.prompt-row').forEach(row => {
        const text = row.querySelector('.prompt-textarea').value;
        const weight = parseFloat(row.querySelector('.modern-slider').value);
        if (text.trim()) {
            prompts.push({ text: text.trim(), weight });
        }
    });
    
    return {
        prompts,
        bpm: getKnobValue('bpmKnob'),
        scale: getDropdownValue('scaleDropdown'),
        mode: getDropdownValue('modeDropdown'),
        guidance: getKnobValue('guidanceKnob'),
        density: getKnobValue('densityKnob'),
        brightness: getKnobValue('brightnessKnob'),
        temperature: getKnobValue('tempKnob'),
        top_k: getKnobValue('topkKnob'),
        mute_bass: document.getElementById('muteBassCheck').checked,
        mute_drums: document.getElementById('mutedrumsCheck').checked,
        only_bass_drums: document.getElementById('onlyBassDrumsCheck').checked,
        seed: parseInt(document.getElementById('seedInput').value) || 0,
    };
}

// Get knob value helper
function getKnobValue(id) {
    const knob = document.getElementById(id);
    return knob ? parseFloat(knob.dataset.value) : 0;
}

// Update status
function updateStatus(message, isError = false) {
    const statusEl = document.getElementById('musicStatus');
    statusEl.textContent = message;
    statusEl.parentElement.className = 'music-status' + (isError ? ' error' : isPlaying ? ' playing' : '');
}

// Start music
async function startMusic() {
    try {
        const config = getConfig();
        
        if (!config.prompts.length) {
            updateStatus('Please add at least one prompt', true);
            return;
        }
        
        // Validate config
        const validation = await fetch('/music/validate_config', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(config),
        }).then(r => r.json());
        
        if (!validation.valid) {
            updateStatus(`Error: ${validation.error}`, true);
            return;
        }
        
        isPlaying = true;
        audioQueue = []; // Clear any old queue
        audioChunkCount = 0;
        updateStatus('Connecting to Lyria...');
        
        // Disable play, enable pause/stop
        document.getElementById('playBtn').disabled = true;
        document.getElementById('pauseBtn').disabled = false;
        document.getElementById('stopBtn').disabled = false;
        
        // Initialize audio context
        initAudioContext();
        
        // Unmute gain node
        if (currentGainNode) {
            currentGainNode.gain.setValueAtTime(1, audioContext.currentTime);
        }
        
        // Resume audio context if suspended (required by many browsers)
        if (audioContext.state === 'suspended') {
            console.log('Audio context suspended, resuming...');
            await audioContext.resume();
            console.log('Audio context state:', audioContext.state);
        }
        
        // Start audio queue processor
        processAudioQueue();
        
        // Connect WebSocket
        const protocol = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
        const wsUrl = `${protocol}//${window.location.host}/music/stream`;
        console.log('Connecting to WebSocket:', wsUrl);
        musicWebSocket = new WebSocket(wsUrl);
        
        musicWebSocket.onopen = () => {
            console.log('Music WebSocket connected');
            musicWebSocket.send(JSON.stringify(config));
            lastConfig = config; // Store initial config
            updateStatus('🎵 Playing...');
        };
        
        musicWebSocket.onmessage = (event) => {
            const data = JSON.parse(event.data);
            console.log('WebSocket message received:', Object.keys(data));
            
            if (data.error) {
                console.error('Server error:', data.error);
                updateStatus(`Error: ${data.error}`, true);
                stopMusic();
            } else if (data.status) {
                console.log('Status:', data.status);
                updateStatus(data.status);
            } else if (data.audio) {
                console.log('Audio chunk received, size:', data.audio.length);
                // Decode and play audio
                playAudioChunk(data.audio);
            }
        };
        
        musicWebSocket.onerror = (error) => {
            console.error('WebSocket error:', error);
            updateStatus('Connection error', true);
        };
        
        musicWebSocket.onclose = () => {
            console.log('Music WebSocket closed');
            if (isPlaying) {
                isPlaying = false;
                updateStatus('Stopped');
                document.getElementById('playBtn').disabled = false;
                document.getElementById('pauseBtn').disabled = true;
                document.getElementById('stopBtn').disabled = true;
            }
        };
        
    } catch (error) {
        console.error('Start music error:', error);
        updateStatus(`Error: ${error.message}`, true);
    }
}

// Play audio chunk - with smooth handling of network issues
async function playAudioChunk(audioBase64) {
    try {
        if (!isPlaying) {
            console.log('Not playing, ignoring chunk');
            return;
        }
        
        if (audioBase64.length === 0) {
            console.warn('Received empty audio chunk');
            return;
        }
        
        // Decode base64 to binary
        const binaryString = atob(audioBase64);
        const bytes = new Uint8Array(binaryString.length);
        for (let i = 0; i < binaryString.length; i++) {
            bytes[i] = binaryString.charCodeAt(i);
        }
        
        // Lyria sends raw PCM audio (48kHz, 2 channels, 16-bit)
        const audioData = new Int16Array(bytes.buffer);
        
        // Create an AudioBuffer (48kHz, 2 channels)
        const sampleRate = 48000;
        const numberOfChannels = 2;
        const numberOfSamples = audioData.length / numberOfChannels;
        
        const audioBuffer = audioContext.createBuffer(numberOfChannels, numberOfSamples, sampleRate);
        console.log('Created AudioBuffer - samples:', numberOfSamples, 'duration:', (numberOfSamples / sampleRate).toFixed(3) + 's', 'queue:', audioQueue.length);
        
        // Fill the channels with audio data
        for (let channel = 0; channel < numberOfChannels; channel++) {
            const channelData = audioBuffer.getChannelData(channel);
            for (let i = 0; i < numberOfSamples; i++) {
                // Convert int16 to float32 (-1.0 to 1.0)
                channelData[i] = audioData[i * numberOfChannels + channel] / 32768.0;
            }
        }
        
        // Queue the audio
        audioQueue.push(audioBuffer);
        
        // Adaptive buffering - if queue is getting too large, warn
        if (audioQueue.length > 10) {
            console.warn('Queue getting large:', audioQueue.length, '- possible network congestion');
        }
        
    } catch (error) {
        console.error('Audio play error:', error);
        // Don't update status for every error - only log to console
    }
}

// Submit config immediately
function submitConfigImmediately(config = null) {
    if (!config) {
        config = getConfig();
    }
    
    if (musicWebSocket && musicWebSocket.readyState === WebSocket.OPEN) {
        console.log('Submitting config immediately');
        musicWebSocket.send(JSON.stringify({ command: 'update_config', config }));
        lastConfig = config;
    } else {
        updateStatus('Not connected', true);
    }
}

// Smooth config update - interpolates parameters over time
function startSmoothConfigUpdate() {
    if (!smoothModeEnabled) {
        // If smooth mode is off, just submit immediately
        submitConfigImmediately();
        return;
    }
    
    if (smoothThread) {
        console.log('Already smoothing');
        return;
    }
    
    if (!isPlaying) {
        console.log('Not playing, applying config immediately');
        submitConfigImmediately();
        return;
    }
    
    const steps = parseInt(document.getElementById('smoothSteps')?.value) || 5;
    const delay = parseFloat(document.getElementById('smoothDelay')?.value) || 0.1;
    
    const targetConfig = getConfig();
    
    // Get current values (from lastConfig or current sliders)
    const startGuidance = lastConfig ? lastConfig.guidance : parseFloat(document.getElementById('guidanceSlider').value);
    const startDensity = lastConfig ? lastConfig.density : parseFloat(document.getElementById('densitySlider').value);
    const startBrightness = lastConfig ? lastConfig.brightness : parseFloat(document.getElementById('brightnessSlider').value);
    const startTemp = lastConfig ? lastConfig.temperature : parseFloat(document.getElementById('tempSlider').value);
    
    console.log(`Smooth update: ${steps} steps, ${delay}s delay`);
    
    smoothThread = (async () => {
        for (let i = 1; i <= steps; i++) {
            if (!isPlaying) break;
            
            // Interpolate each parameter
            const ratio = i / steps;
            const interpConfig = {
                ...targetConfig,
                guidance: startGuidance + (targetConfig.guidance - startGuidance) * ratio,
                density: startDensity + (targetConfig.density - startDensity) * ratio,
                brightness: startBrightness + (targetConfig.brightness - startBrightness) * ratio,
                temperature: startTemp + (targetConfig.temperature - startTemp) * ratio,
            };
            
            if (musicWebSocket && musicWebSocket.readyState === WebSocket.OPEN) {
                musicWebSocket.send(JSON.stringify({ command: 'update_config', config: interpConfig }));
            }
            
            await new Promise(resolve => setTimeout(resolve, delay * 1000));
        }
        
        // Final config for precision
        lastConfig = targetConfig;
        if (musicWebSocket && musicWebSocket.readyState === WebSocket.OPEN) {
            musicWebSocket.send(JSON.stringify({ command: 'update_config', config: targetConfig }));
        }
        
        smoothThread = null;
    })();
}

// Handle live mode config changes
function onLiveConfigUpdate() {
    scheduleLiveUpdate('config');
}

// Pause music - IMMEDIATE STOP using gain node
function pauseMusic() {
    console.log('Pausing music immediately');
    
    if (musicWebSocket && musicWebSocket.readyState === WebSocket.OPEN) {
        musicWebSocket.send(JSON.stringify({ command: 'pause' }));
    }
    
    // INSTANT MUTE - this stops audio immediately
    if (currentGainNode) {
        currentGainNode.gain.setValueAtTime(0, audioContext.currentTime);
    }
    
    // Clear queue to prevent more audio from playing
    audioQueue = [];
    
    updateStatus('⏸ Paused');
    document.getElementById('playBtn').disabled = false;
    document.getElementById('pauseBtn').disabled = true;
}

// Stop music - IMMEDIATE STOP
function stopMusic() {
    console.log('Stopping music immediately');
    
    if (musicWebSocket && musicWebSocket.readyState === WebSocket.OPEN) {
        musicWebSocket.send(JSON.stringify({ command: 'stop' }));
        musicWebSocket.close();
    }
    
    // INSTANT MUTE
    if (currentGainNode) {
        currentGainNode.gain.setValueAtTime(0, audioContext.currentTime);
    }
    
    // Clear queue and reset state
    audioQueue = [];
    isPlaying = false;
    audioChunkCount = 0;
    nextPlayTime = 0;
    
    updateStatus('Stopped');
    document.getElementById('playBtn').disabled = false;
    document.getElementById('pauseBtn').disabled = true;
    document.getElementById('stopBtn').disabled = true;
}

// Initialize on page load
document.addEventListener('DOMContentLoaded', () => {
    setupSliders();
    
    // Add default prompts
    const defaultPrompts = ['Jazz Piano', 'Lo-fi Hip Hop', 'Ambient', 'Electronic'];
    defaultPrompts.forEach(p => addPromptRow(p, 1.0));
    
    // Bind live mode checkbox
    const liveModeCheck = document.getElementById('liveMode');
    if (liveModeCheck) {
        liveModeCheck.addEventListener('change', (e) => {
            liveModeEnabled = e.target.checked;
            console.log('Live mode:', liveModeEnabled);
        });
    }
    
    // Bind smooth mode checkbox
    const smoothModeCheck = document.getElementById('smoothMode');
    if (smoothModeCheck) {
        smoothModeCheck.addEventListener('change', (e) => {
            smoothModeEnabled = e.target.checked;
            console.log('Smooth mode:', smoothModeEnabled);
        });
    }
    
    // Bind config sliders to live mode changes
    const configSliders = ['bpmSlider', 'guidanceSlider', 'densitySlider', 'brightnessSlider', 'tempSlider', 'topkSlider'];
    configSliders.forEach(id => {
        const el = document.getElementById(id);
        if (el) {
            el.addEventListener('change', onLiveConfigUpdate);
        }
    });
    
    // Bind scale/mode selects
    const scaleSelect = document.getElementById('scaleSelect');
    const modeSelect = document.getElementById('modeSelect');
    if (scaleSelect) scaleSelect.addEventListener('change', onLiveConfigUpdate);
    if (modeSelect) modeSelect.addEventListener('change', onLiveConfigUpdate);
    
    // Bind checkboxes
    const checkboxes = ['muteBassCheck', 'mutedrumsCheck', 'onlyBassDrumsCheck'];
    checkboxes.forEach(id => {
        const el = document.getElementById(id);
        if (el) {
            el.addEventListener('change', onLiveConfigUpdate);
        }
    });
    
    // Initialize rotary knobs
    initializeRotaryKnobs();
    
    // Initialize toggle buttons
    initializeToggleButtons();
    
    // Initialize custom dropdowns
    initializeCustomDropdowns();
});

// ===== TOGGLE BUTTON SYSTEM =====
function initializeToggleButtons() {
    const toggleButtons = [
        { btnId: 'muteBassToggle', checkId: 'muteBassCheck' },
        { btnId: 'muteDrumsToggle', checkId: 'mutedrumsCheck' },
        { btnId: 'onlyBassDrumsToggle', checkId: 'onlyBassDrumsCheck' }
    ];
    
    toggleButtons.forEach(({ btnId, checkId }) => {
        const btn = document.getElementById(btnId);
        const checkbox = document.getElementById(checkId);
        
        if (btn && checkbox) {
            btn.addEventListener('click', () => {
                const isActive = btn.getAttribute('data-active') === 'true';
                btn.setAttribute('data-active', !isActive);
                btn.classList.toggle('active');
                checkbox.checked = !isActive;
                
                // Handle mutual exclusivity
                if (btnId === 'onlyBassDrumsToggle' && !isActive) {
                    // When Only Bass/Drums is activated, deactivate Mute Bass and Mute Drums
                    const muteBassBtn = document.getElementById('muteBassToggle');
                    const muteDrumsBtn = document.getElementById('muteDrumsToggle');
                    const muteBassCheck = document.getElementById('muteBassCheck');
                    const muteDrumsCheck = document.getElementById('mutedrumsCheck');
                    
                    if (muteBassBtn && muteBassCheck) {
                        muteBassBtn.setAttribute('data-active', 'false');
                        muteBassBtn.classList.remove('active');
                        muteBassCheck.checked = false;
                    }
                    if (muteDrumsBtn && muteDrumsCheck) {
                        muteDrumsBtn.setAttribute('data-active', 'false');
                        muteDrumsBtn.classList.remove('active');
                        muteDrumsCheck.checked = false;
                    }
                } else if ((btnId === 'muteBassToggle' || btnId === 'muteDrumsToggle') && !isActive) {
                    // When Mute Bass or Mute Drums is activated, deactivate Only Bass/Drums
                    const onlyBassDrumsBtn = document.getElementById('onlyBassDrumsToggle');
                    const onlyBassDrumsCheck = document.getElementById('onlyBassDrumsCheck');
                    
                    if (onlyBassDrumsBtn && onlyBassDrumsCheck && onlyBassDrumsBtn.getAttribute('data-active') === 'true') {
                        onlyBassDrumsBtn.setAttribute('data-active', 'false');
                        onlyBassDrumsBtn.classList.remove('active');
                        onlyBassDrumsCheck.checked = false;
                    }
                }
                
                // Trigger live update
                onLiveConfigUpdate();
            });
        }
    });
}

// ===== CUSTOM DROPDOWN SYSTEM =====
function initializeCustomDropdowns() {
    const dropdowns = document.querySelectorAll('.custom-dropdown');
    
    dropdowns.forEach(dropdown => {
        const selected = dropdown.querySelector('.dropdown-selected');
        const menu = dropdown.querySelector('.dropdown-menu');
        const options = dropdown.querySelectorAll('.dropdown-option');
        
        // Toggle dropdown
        selected.addEventListener('click', (e) => {
            e.stopPropagation();
            
            // Close other dropdowns
            document.querySelectorAll('.custom-dropdown').forEach(dd => {
                if (dd !== dropdown) {
                    dd.classList.remove('open');
                }
            });
            
            dropdown.classList.toggle('open');
        });
        
        // Select option
        options.forEach(option => {
            const value = option.dataset.value;
            
            // Mark initially selected option
            if (value === selected.dataset.value) {
                option.classList.add('selected');
            }
            
            option.addEventListener('click', (e) => {
                e.stopPropagation();
                
                // Update selected value
                selected.dataset.value = value;
                selected.querySelector('.dropdown-text').textContent = value;
                
                // Update selected class
                options.forEach(opt => opt.classList.remove('selected'));
                option.classList.add('selected');
                
                // Close dropdown
                dropdown.classList.remove('open');
                
                // Trigger live update
                onLiveConfigUpdate();
            });
        });
    });
    
    // Close dropdowns when clicking outside
    document.addEventListener('click', () => {
        document.querySelectorAll('.custom-dropdown').forEach(dd => {
            dd.classList.remove('open');
        });
    });
}

// Helper function to get dropdown value
function getDropdownValue(dropdownId) {
    const dropdown = document.getElementById(dropdownId);
    if (!dropdown) return '';
    const selected = dropdown.querySelector('.dropdown-selected');
    return selected ? selected.dataset.value : '';
}

// ===== ROTARY KNOB SYSTEM =====
function initializeRotaryKnobs() {
    // Add SVG gradient definition
    const svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
    svg.style.display = 'none';
    svg.innerHTML = `
        <defs>
            <linearGradient id="knobGradient" x1="0%" y1="0%" x2="100%" y2="100%">
                <stop offset="0%" style="stop-color:#ff4444;stop-opacity:1" />
                <stop offset="100%" style="stop-color:#ff8800;stop-opacity:1" />
            </linearGradient>
            <radialGradient id="knobBodyGrad">
                <stop offset="0%" style="stop-color:#e8e8e8"/>
                <stop offset="50%" style="stop-color:#f5f5f5"/>
                <stop offset="100%" style="stop-color:#d0d0d0"/>
            </radialGradient>
        </defs>
    `;
    document.body.appendChild(svg);
    
    // Initialize all knobs
    const knobs = document.querySelectorAll('.rotary-knob, .mini-knob');
    knobs.forEach(knob => {
        const min = parseFloat(knob.dataset.min);
        const max = parseFloat(knob.dataset.max);
        const value = parseFloat(knob.dataset.value);
        const step = parseFloat(knob.dataset.step);
        const isMini = knob.classList.contains('mini-knob');
        
        let currentValue = value;
        let isDragging = false;
        let centerX = 0;
        let centerY = 0;
        let lastAngle = 0;
        
        const progress = knob.querySelector('.knob-progress');
        const indicator = knob.querySelector('.knob-indicator');
        const valueDisplay = knob.querySelector('.knob-value');
        const ticksGroup = knob.querySelector('.knob-ticks');
        
        // Create indicator ticks (like a real encoder)
        const numTicks = isMini ? 11 : 21;
        const tickRadius = isMini ? 26 : 43;
        const tickLength = isMini ? 3 : 4;
        for (let i = 0; i < numTicks; i++) {
            const angle = (i / (numTicks - 1)) * 270 - 135;
            const rad = (angle * Math.PI) / 180;
            const x1 = Math.cos(rad) * (tickRadius - tickLength);
            const y1 = Math.sin(rad) * (tickRadius - tickLength);
            const x2 = Math.cos(rad) * tickRadius;
            const y2 = Math.sin(rad) * tickRadius;
            const tick = document.createElementNS('http://www.w3.org/2000/svg', 'line');
            tick.setAttribute('x1', x1);
            tick.setAttribute('y1', y1);
            tick.setAttribute('x2', x2);
            tick.setAttribute('y2', y2);
            ticksGroup.appendChild(tick);
        }
        
        const circumference = isMini ? 175.9 : 282.7;
        const rotationRange = 270; // degrees (-135 to +135)
        
        function updateKnob(val) {
            currentValue = Math.max(min, Math.min(max, val));
            const percentage = (currentValue - min) / (max - min);
            const offset = circumference * (1 - percentage);
            const rotation = percentage * rotationRange - 135;
            
            progress.style.strokeDashoffset = offset;
            indicator.style.transform = `rotate(${rotation}deg)`;
            
            // Format value display
            let displayValue = currentValue;
            if (step < 1) {
                displayValue = currentValue.toFixed(step.toString().split('.')[1]?.length || 1);
            } else {
                displayValue = Math.round(currentValue);
            }
            valueDisplay.textContent = displayValue;
            
            knob.dataset.value = currentValue;
        }
        
        function getAngleFromEvent(e) {
            const rect = knob.getBoundingClientRect();
            centerX = rect.left + rect.width / 2;
            centerY = rect.top + rect.height / 2;
            
            const clientX = e.clientX || e.touches[0].clientX;
            const clientY = e.clientY || e.touches[0].clientY;
            
            const deltaX = clientX - centerX;
            const deltaY = clientY - centerY;
            
            // Calculate angle in degrees (-180 to 180)
            let angle = Math.atan2(deltaY, deltaX) * (180 / Math.PI);
            return angle;
        }
        
        function onWheel(e) {
            e.preventDefault();
            
            // Scroll up = increase, scroll down = decrease
            const delta = -Math.sign(e.deltaY);
            let newValue = currentValue + (delta * step * 3); // 3x step for smoother scrolling
            
            // Snap to step
            newValue = Math.round(newValue / step) * step;
            
            updateKnob(newValue);
            
            // Trigger live update if enabled
            if (liveModeEnabled && isPlaying && knob.id.includes('Knob')) {
                scheduleLiveUpdate('config');
            } else if (knob.id.includes('Knob')) {
                onLiveConfigUpdate();
            }
        }
        
        // Make value display editable
        valueDisplay.contentEditable = true;
        valueDisplay.style.cursor = 'text';
        
        valueDisplay.addEventListener('focus', function() {
            this.dataset.previousValue = this.textContent;
        });
        
        valueDisplay.addEventListener('blur', function() {
            let inputValue = parseFloat(this.textContent);
            if (isNaN(inputValue)) {
                this.textContent = this.dataset.previousValue;
                return;
            }
            
            // Clamp to min/max
            inputValue = Math.max(min, Math.min(max, inputValue));
            // Snap to step
            inputValue = Math.round(inputValue / step) * step;
            
            updateKnob(inputValue);
            
            // Trigger live update
            if (knob.id.includes('Knob')) {
                onLiveConfigUpdate();
            }
        });
        
        valueDisplay.addEventListener('keydown', function(e) {
            if (e.key === 'Enter') {
                e.preventDefault();
                this.blur();
            }
            // Allow only numbers, decimal point, and control keys
            if (!/[0-9.]/.test(e.key) && !['Backspace', 'Delete', 'ArrowLeft', 'ArrowRight', 'Tab'].includes(e.key)) {
                e.preventDefault();
            }
        });
        
        // Event listeners (only scroll wheel)
        knob.addEventListener('wheel', onWheel, { passive: false });
        
        // Initialize position
        updateKnob(currentValue);
    });
}
from fastapi import FastAPI, HTTPException, WebSocket
from fastapi.responses import StreamingResponse, FileResponse
from fastapi.staticfiles import StaticFiles
from fastapi.middleware.cors import CORSMiddleware
import cv2
import numpy as np
import requests
import threading
import time
from collections import deque
import csv
import copy
import itertools
import sys
import os
import asyncio
from pydantic import BaseModel
from typing import Optional

# Music/Lyria imports
try:
    from google import genai
    from google.genai import types
    LYRIA_AVAILABLE = True
except ImportError:
    LYRIA_AVAILABLE = False
    print("Warning: genai not installed. Music features will be limited.")

# Add parent directory to path to import hand-gesture modules
hand_gesture_path = os.path.join(os.path.dirname(__file__), '..', 'hand-gesture')
sys.path.insert(0, hand_gesture_path)

from model import KeyPointClassifier, PointHistoryClassifier
from utils import CvFpsCalc
import mediapipe as mp

app = FastAPI()

# CORS middleware
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Define absolute paths
app_dir = os.path.dirname(os.path.abspath(__file__))
static_dir = os.path.join(app_dir, "static")
index_html_path = os.path.join(static_dir, "index.html")

# Serve static files
app.mount("/static", StaticFiles(directory=static_dir), name="static")

# Global variables
latest_frame = None
frame_lock = threading.Lock()
video_url = "http://127.0.0.1:8080/video"
use_camera = False  # Default to using device camera, True for using device camera
fetch_thread = None
fetch_thread_stop_event = threading.Event()

# Initialize MediaPipe hands
mp_hands = mp.solutions.hands
hands = mp_hands.Hands(
    static_image_mode=False,
    max_num_hands=2,
    min_detection_confidence=0.7,
    min_tracking_confidence=0.5,
)

# Load classifiers with absolute paths
keypoint_model_path = os.path.join(hand_gesture_path, 'model', 'keypoint_classifier', 'keypoint_classifier.tflite')
point_history_model_path = os.path.join(hand_gesture_path, 'model', 'point_history_classifier', 'point_history_classifier.tflite')

keypoint_classifier = KeyPointClassifier(model_path=keypoint_model_path)
point_history_classifier = PointHistoryClassifier(model_path=point_history_model_path)

# Load labels
keypoint_label_path = os.path.join(hand_gesture_path, 'model', 'keypoint_classifier', 'keypoint_classifier_label.csv')
point_history_label_path = os.path.join(hand_gesture_path, 'model', 'point_history_classifier', 'point_history_classifier_label.csv')

with open(keypoint_label_path, encoding='utf-8-sig') as f:
    keypoint_classifier_labels = [row[0] for row in csv.reader(f)]

with open(point_history_label_path, encoding='utf-8-sig') as f:
    point_history_classifier_labels = [row[0] for row in csv.reader(f)]

# FPS Calculator
cvFpsCalc = CvFpsCalc(buffer_len=10)

# Control state
control_value = 1.0  # Start at middle of [0,2] range
control_active = False
controlling_hand_label = None
control_start_x = 0
control_start_value = 0.0
hand_loss_start_time = None
hand_loss_timeout = 1.0
gesture_8_start_time = None
gesture_8_duration = 2.5
exit_time_remaining = None

# Camera transformation settings
camera_flip_h = True  # Flip horizontally by default (mirror mode)
camera_flip_v = False
camera_rotation = 0  # 0, 90, 180, or 270 degrees
transform_lock = threading.Lock()

# Prompt selection mode state
prompt_selection_mode_active = False
current_zone = None  # 'top_left', 'top_right', 'middle', 'bottom_left', 'bottom_right', None
last_zone_action = None  # Track last action to prevent spamming
zone_action_lock = threading.Lock()

# --- Music Playground State ---
# Get API key from environment or use directly here
LYRIA_API_KEY = os.getenv("LYRIA_API_KEY") or "AIzaSyDlA13qNVzfxAd65ljCjRM3kYVK2tHbqMk"
print(f"[STARTUP] LYRIA_API_KEY configured: {'Yes' if LYRIA_API_KEY else 'No'}")
print(f"[STARTUP] LYRIA_API_KEY value: {LYRIA_API_KEY[:20]}..." if LYRIA_API_KEY else "[STARTUP] No API key")
music_sessions = {}  # Store active WebSocket sessions for music streaming
music_lock = threading.Lock()

# Music Config Models
class MusicPrompt(BaseModel):
    text: str
    weight: float = 1.0

class MusicConfig(BaseModel):
    prompts: list[MusicPrompt]
    bpm: int = 120
    scale: str = "C major / A minor"
    mode: str = "Quality"
    guidance: float = 4.0
    density: float = 0.5
    brightness: float = 0.5
    temperature: float = 1.1
    top_k: int = 40
    mute_bass: bool = False
    mute_drums: bool = False
    only_bass_drums: bool = False
    seed: int = 0

# Scale and Mode mappings
SCALE_MAP = {
    "C major / A minor": "C_MAJOR_A_MINOR",
    "D♭ major / B♭ minor": "D_FLAT_MAJOR_B_FLAT_MINOR",
    "D major / B minor": "D_MAJOR_B_MINOR",
    "E♭ major / C minor": "E_FLAT_MAJOR_C_MINOR",
    "E major / C♯/D♭ minor": "E_MAJOR_D_FLAT_MINOR",
    "F major / D minor": "F_MAJOR_D_MINOR",
    "G♭ major / E♭ minor": "G_FLAT_MAJOR_E_FLAT_MINOR",
    "G major / E minor": "G_MAJOR_E_MINOR",
    "A♭ major / F minor": "A_FLAT_MAJOR_F_MINOR",
    "A major / F♯/G♭ minor": "A_MAJOR_G_FLAT_MINOR",
    "B♭ major / G minor": "B_FLAT_MAJOR_G_MINOR",
    "B major / G♯/A♭ minor": "B_MAJOR_A_FLAT_MINOR",
}

MODE_MAP = {
    "Quality": "QUALITY",
    "Diversity": "DIVERSITY",
    "Vocalization": "VOCALIZATION",
}

history_length = 16
point_history = deque(maxlen=history_length)
finger_gesture_history = deque(maxlen=history_length)


def fetch_frame_from_stream(stop_event: threading.Event):
    """Fetch frames from IP Webcam stream with retry logic. Stops when stop_event is set."""
    global latest_frame, frame_lock, video_url

    max_retries = 5
    retry_count = 0
    retry_delay = 2

    while not stop_event.is_set():
        try:
            print(f"Attempting to connect to video stream at {video_url}...")
            stream = requests.get(video_url, stream=True, timeout=5)

            if stream.status_code != 200:
                raise ConnectionError(f"Failed to connect: status code {stream.status_code}")

            print("Connected to video stream successfully!")
            retry_count = 0
            bytes_data = b''

            for chunk in stream.iter_content(chunk_size=1024):
                if stop_event.is_set():
                    try:
                        stream.close()
                    except:
                        pass
                    break

                if chunk:
                    bytes_data += chunk
                    a = bytes_data.find(b'\xff\xd8')
                    b = bytes_data.find(b'\xff\xd9')

                    if a != -1 and b != -1:
                        jpg = bytes_data[a:b+2]
                        bytes_data = bytes_data[b+2:]

                        if jpg:
                            frame = cv2.imdecode(np.frombuffer(jpg, dtype=np.uint8), cv2.IMREAD_COLOR)
                        else:
                            print("Warning: Received empty frame data from stream. Skipping.")
                        if frame is not None:
                            with frame_lock:
                                latest_frame = frame

        except (requests.exceptions.ConnectionError,
                requests.exceptions.Timeout,
                requests.exceptions.RequestException,
                ConnectionError) as e:
            retry_count += 1
            print(f"Connection error: {e}")
            print(f"Retry attempt {retry_count}/{max_retries}. Waiting {retry_delay}s before reconnecting...")

            if retry_count >= max_retries:
                print(f"Failed to connect after {max_retries} attempts. Retrying indefinitely with {retry_delay}s delay...")
                retry_count = 0

            # Sleep in small increments so we can exit faster when stopping
            waited = 0
            while waited < retry_delay and not stop_event.is_set():
                time.sleep(0.5)
                waited += 0.5


def calc_bounding_rect(image, landmarks):
    image_width, image_height = image.shape[1], image.shape[0]
    landmark_array = np.empty((0, 2), int)

    for _, landmark in enumerate(landmarks.landmark):
        landmark_x = min(int(landmark.x * image_width), image_width - 1)
        landmark_y = min(int(landmark.y * image_height), image_height - 1)
        landmark_point = [np.array((landmark_x, landmark_y))]
        landmark_array = np.append(landmark_array, landmark_point, axis=0)

    x, y, w, h = cv2.boundingRect(landmark_array)
    return [x, y, x + w, y + h]


def calc_landmark_list(image, landmarks):
    image_width, image_height = image.shape[1], image.shape[0]
    landmark_point = []

    for _, landmark in enumerate(landmarks.landmark):
        landmark_x = min(int(landmark.x * image_width), image_width - 1)
        landmark_y = min(int(landmark.y * image_height), image_height - 1)
        landmark_point.append([landmark_x, landmark_y])

    return landmark_point


def pre_process_landmark(landmark_list):
    temp_landmark_list = copy.deepcopy(landmark_list)
    base_x, base_y = 0, 0
    
    for index, landmark_point in enumerate(temp_landmark_list):
        if index == 0:
            base_x, base_y = landmark_point[0], landmark_point[1]
        temp_landmark_list[index][0] = temp_landmark_list[index][0] - base_x
        temp_landmark_list[index][1] = temp_landmark_list[index][1] - base_y

    temp_landmark_list = list(itertools.chain.from_iterable(temp_landmark_list))
    max_value = max(list(map(abs, temp_landmark_list)))

    def normalize_(n):
        return n / max_value

    temp_landmark_list = list(map(normalize_, temp_landmark_list))
    return temp_landmark_list


def pre_process_point_history(image, point_history):
    image_width, image_height = image.shape[1], image.shape[0]
    temp_point_history = copy.deepcopy(point_history)
    base_x, base_y = 0, 0
    
    for index, point in enumerate(temp_point_history):
        if index == 0:
            base_x, base_y = point[0], point[1]
        temp_point_history[index][0] = (temp_point_history[index][0] - base_x) / image_width
        temp_point_history[index][1] = (temp_point_history[index][1] - base_y) / image_height

    temp_point_history = list(itertools.chain.from_iterable(temp_point_history))
    return temp_point_history


def draw_landmarks(image, landmark_point):
    if len(landmark_point) > 0:
        colors = {
            "thumb": (0, 0, 255),
            "index": (0, 255, 0),
            "middle": (255, 0, 0),
            "ring": (255, 255, 0),
            "little": (255, 0, 255),
            "palm": (0, 255, 255),
        }

        # Draw finger connections
        connections = [
            ([2, 3, 4], "thumb"),
            ([5, 6, 7, 8], "index"),
            ([9, 10, 11, 12], "middle"),
            ([13, 14, 15, 16], "ring"),
            ([17, 18, 19, 20], "little"),
        ]
        
        for points, color_key in connections:
            for i in range(len(points) - 1):
                cv2.line(image, tuple(landmark_point[points[i]]), tuple(landmark_point[points[i+1]]), colors[color_key], 6)

        # Draw palm
        palm_points = [0, 1, 2, 5, 9, 13, 17, 0]
        for i in range(len(palm_points) - 1):
            cv2.line(image, tuple(landmark_point[palm_points[i]]), tuple(landmark_point[palm_points[i+1]]), colors["palm"], 6)

    return image


def draw_bounding_rect(use_brect, image, brect):
    if use_brect:
        cv2.rectangle(image, (brect[0], brect[1]), (brect[2], brect[3]), (0, 0, 0), 1)
    return image


def draw_info_text(image, brect, handedness, hand_sign_text):
    cv2.rectangle(image, (brect[0], brect[1]), (brect[2], brect[1] - 22), (0, 0, 0), -1)
    info_text = handedness.classification[0].label[0:]
    if hand_sign_text != "":
        info_text = info_text + ':' + hand_sign_text
    cv2.putText(image, info_text, (brect[0] + 5, brect[1] - 4), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (255, 255, 255), 1, cv2.LINE_AA)
    return image


def draw_zone_separators(image):
    """Draw zone separation lines for prompt selection mode"""
    height, width = image.shape[0], image.shape[1]
    
    # Calculate zone boundaries
    # Top third, middle third, bottom third
    top_boundary = height // 3
    bottom_boundary = 2 * height // 3
    middle_x = width // 2
    
    # Draw horizontal lines
    cv2.line(image, (0, top_boundary), (width, top_boundary), (255, 255, 0), 2)
    cv2.line(image, (0, bottom_boundary), (width, bottom_boundary), (255, 255, 0), 2)
    
    # Draw vertical line in top and bottom zones
    cv2.line(image, (middle_x, 0), (middle_x, top_boundary), (255, 255, 0), 2)
    cv2.line(image, (middle_x, bottom_boundary), (middle_x, height), (255, 255, 0), 2)
    
    return image


def get_zone_from_position(x, y, width, height):
    """Determine which zone a point is in"""
    top_boundary = height // 3
    bottom_boundary = 2 * height // 3
    middle_x = width // 2
    
    if y < top_boundary:
        # Top zone
        if x < middle_x:
            return 'top_left'
        else:
            return 'top_right'
    elif y > bottom_boundary:
        # Bottom zone
        if x < middle_x:
            return 'bottom_left'
        else:
            return 'bottom_right'
    else:
        # Middle zone
        return 'middle'


def draw_info(image, fps, control_value, control_active):
    cv2.putText(image, "FPS:" + str(fps), (10, 30), cv2.FONT_HERSHEY_SIMPLEX, 1.0, (0, 0, 0), 4, cv2.LINE_AA)
    cv2.putText(image, "FPS:" + str(fps), (10, 30), cv2.FONT_HERSHEY_SIMPLEX, 1.0, (255, 255, 255), 2, cv2.LINE_AA)

    val_text = f"Value: {control_value:.2f}"
    val_color = (0, 255, 0) if control_active else (255, 255, 255)

    cv2.putText(image, val_text, (10, 70), cv2.FONT_HERSHEY_SIMPLEX, 1.0, (0, 0, 0), 4, cv2.LINE_AA)
    cv2.putText(image, val_text, (10, 70), cv2.FONT_HERSHEY_SIMPLEX, 1.0, val_color, 2, cv2.LINE_AA)

    return image


def apply_camera_transforms(frame):
    """Apply camera transformations (flip and rotation) to frame"""
    global camera_flip_h, camera_flip_v, camera_rotation, transform_lock
    
    if frame is None:
        return None
    
    transformed = frame.copy()
    
    with transform_lock:
        flip_h = camera_flip_h
        flip_v = camera_flip_v
        rotation = camera_rotation
    
    # Apply horizontal flip
    if flip_h:
        transformed = cv2.flip(transformed, 1)  # 1 = horizontal flip
    
    # Apply vertical flip
    if flip_v:
        transformed = cv2.flip(transformed, 0)  # 0 = vertical flip
    
    # Apply rotation
    if rotation == 90:
        transformed = cv2.rotate(transformed, cv2.ROTATE_90_CLOCKWISE)
    elif rotation == 180:
        transformed = cv2.rotate(transformed, cv2.ROTATE_180)
    elif rotation == 270:
        transformed = cv2.rotate(transformed, cv2.ROTATE_90_COUNTERCLOCKWISE)
    
    return transformed


def process_frame(frame):
    """Process frame with gesture detection"""
    global control_value, control_active, controlling_hand_label, control_start_x, control_start_value
    global hand_loss_start_time, gesture_8_start_time, point_history, finger_gesture_history
    global prompt_selection_mode_active, current_zone, last_zone_action
    
    current_time = time.time()
    
    if frame is None:
        return None
    
    # Apply camera transformations before processing
    frame = apply_camera_transforms(frame)
    if frame is None:
        return None
    
    debug_image = copy.deepcopy(frame)
    image = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
    
    image.flags.writeable = False
    results = hands.process(image)
    image.flags.writeable = True
    
    gesture_8_detected_this_frame = False
    gesture_2_detected_this_frame = False
    gesture_3_detected_this_frame = False
    pointer_tip_pos = None
    
    if results.multi_hand_landmarks is not None:
        hand_loss_start_time = None
        
        for hand_landmarks, handedness in zip(results.multi_hand_landmarks, results.multi_handedness):
            brect = calc_bounding_rect(debug_image, hand_landmarks)
            landmark_list = calc_landmark_list(debug_image, hand_landmarks)
            
            pre_processed_landmark_list = pre_process_landmark(landmark_list)
            pre_processed_point_history_list = pre_process_point_history(debug_image, point_history)
            
            hand_sign_id = keypoint_classifier(pre_processed_landmark_list)
            
            current_hand_label = handedness.classification[0].label
            current_wrist_x = landmark_list[0][0]
            
            if hand_sign_id == 8:
                gesture_8_detected_this_frame = True
            
            if hand_sign_id == 2:
                gesture_2_detected_this_frame = True

            # Treat gesture 2 (pointer) and gesture 3 (peace) as pointer-bearing gestures
            if hand_sign_id in (2, 3):
                if hand_sign_id == 3:
                    gesture_3_detected_this_frame = True
                # Get pointer finger tip position (landmark 8)
                pointer_tip_pos = landmark_list[8]
                point_history.append(landmark_list[8])
            else:
                point_history.append([0, 0])
            
            if hand_sign_id == 1:
                if not control_active or current_hand_label != controlling_hand_label:
                    control_active = True
                    controlling_hand_label = current_hand_label
                    control_start_x = current_wrist_x
                    control_start_value = control_value
            
            elif hand_sign_id == 0:
                if control_active and current_hand_label == controlling_hand_label:
                    control_active = False
                    controlling_hand_label = None
            
            # Handle gesture 2 (pointer) and gesture 3 (peace) for prompt selection
            if hand_sign_id in (2, 3):
                # Cancel any active horizontal slider control when pointer/peace appears
                if control_active:
                    control_active = False
                    controlling_hand_label = None
                    print("[CONTROL] Slider control canceled by pointer/peace gesture")
                # Draw zone separators when pointer-bearing gesture is present (preview)
                debug_image = draw_zone_separators(debug_image)

                # Highlight pointer finger tip
                if pointer_tip_pos:
                    cv2.circle(debug_image, tuple(pointer_tip_pos), 15, (0, 255, 255), -1)
                    cv2.circle(debug_image, tuple(pointer_tip_pos), 15, (0, 0, 0), 2)

                # Determine current zone
                if pointer_tip_pos:
                    height, width = frame.shape[0], frame.shape[1]
                    new_zone = get_zone_from_position(pointer_tip_pos[0], pointer_tip_pos[1], width, height)

                    # Activation only occurs with gesture 2 (pointer)
                    if hand_sign_id == 2 and new_zone == 'middle':
                        if not prompt_selection_mode_active:
                            prompt_selection_mode_active = True
                            print("[PROMPT_SELECT] Mode activated")
                    else:
                        # If pointer is outside middle but mode is active and we were previously in middle, keep waiting for gesture change
                        pass

                    # Handle zone actions (only when the mode is active)
                    if prompt_selection_mode_active:
                        with zone_action_lock:
                            # Only trigger action on zone entry, not while staying in zone
                            if new_zone != current_zone:
                                # Reset action when leaving previous zone
                                last_zone_action = None

                                # If peace gesture (3) is present, flip the actions (top<->bottom)
                                flip_actions = (hand_sign_id == 3)

                                # Trigger action on entering new zone
                                if new_zone == 'top_left' or new_zone == 'top_right':
                                    # Move up in prompt list normally, flip to down if peace
                                    last_zone_action = 'down' if flip_actions else 'up'
                                    print(f"[PROMPT_SELECT] Zone {new_zone}: Move {'DOWN' if flip_actions else 'UP'}")
                                elif new_zone == 'bottom_left' or new_zone == 'bottom_right':
                                    # Move down in prompt list normally, flip to up if peace
                                    last_zone_action = 'up' if flip_actions else 'down'
                                    print(f"[PROMPT_SELECT] Zone {new_zone}: Move {'UP' if flip_actions else 'DOWN'}")
                                # No action for middle zone

                                current_zone = new_zone
                    else:
                        current_zone = new_zone
            else:
                # Gesture changed from pointer/peace to something else - deactivate mode
                if prompt_selection_mode_active:
                    prompt_selection_mode_active = False
                    current_zone = None
                    last_zone_action = None
                    print("[PROMPT_SELECT] Mode deactivated (gesture changed)")
            
            if control_active and current_hand_label == controlling_hand_label:
                delta_x = current_wrist_x - control_start_x
                value_change = (delta_x / (frame.shape[1] / 3.0))
                new_value = control_start_value + value_change
                control_value = max(0.0, min(2.0, new_value))
            
            finger_gesture_id = 0
            point_history_len = len(pre_processed_point_history_list)
            if point_history_len == (history_length * 2):
                finger_gesture_id = point_history_classifier(pre_processed_point_history_list)
            
            finger_gesture_history.append(finger_gesture_id)
            
            debug_image = draw_bounding_rect(True, debug_image, brect)
            debug_image = draw_landmarks(debug_image, landmark_list)
            debug_image = draw_info_text(debug_image, brect, handedness, keypoint_classifier_labels[hand_sign_id])
    
    else:
        point_history.append([0, 0])
        if hand_loss_start_time is None:
            hand_loss_start_time = current_time
        else:
            time_since_loss = current_time - hand_loss_start_time
            if time_since_loss > hand_loss_timeout and control_active:
                control_active = False
                controlling_hand_label = None
        gesture_8_start_time = None
    
    if gesture_8_detected_this_frame:
        if gesture_8_start_time is None:
            gesture_8_start_time = current_time
    else:
        gesture_8_start_time = None
    
    # Draw zone separators if mode is active (even if pointer/peace not detected this frame)
    if prompt_selection_mode_active:
        debug_image = draw_zone_separators(debug_image)

        # Draw centered text when the prompt selection mode is properly active
        try:
            text = "Prompt Selection"
            font = cv2.FONT_HERSHEY_SIMPLEX
            font_scale = max(1.0, frame.shape[1] / 600)
            thickness = 3
            (text_w, text_h), baseline = cv2.getTextSize(text, font, font_scale, thickness)
            x = max(10, (frame.shape[1] - text_w) // 2)
            y = max(10, (frame.shape[0] // 2) + (text_h // 2))

            # Draw outline
            cv2.putText(debug_image, text, (x, y), font, font_scale, (0, 0, 0), thickness + 2, cv2.LINE_AA)
            # Draw main text
            cv2.putText(debug_image, text, (x, y), font, font_scale, (255, 255, 255), thickness, cv2.LINE_AA)
        except Exception:
            # Non-fatal: if drawing fails for any reason, ignore and continue
            pass
    
    fps = cvFpsCalc.get()
    debug_image = draw_info(debug_image, fps, control_value, control_active)
    
    return debug_image


def video_stream_generator():
    """Generate video stream"""
    while True:
        with frame_lock:
            frame = latest_frame
        
        if frame is not None:
            processed_frame = process_frame(frame)
            if processed_frame is not None:
                ret, buffer = cv2.imencode('.jpg', processed_frame)
                if ret:
                    yield (b'--frame\r\n'
                           b'Content-Type: image/jpeg\r\n'
                           b'Content-Length: ' + f'{len(buffer)}'.encode() + b'\r\n\r\n' + buffer.tobytes() + b'\r\n')
        
        time.sleep(0.01)


def start_fetch_thread():
    """Start background thread to fetch IP webcam frames if not already running."""
    global fetch_thread, fetch_thread_stop_event, use_camera
    if fetch_thread and fetch_thread.is_alive():
        return True

    fetch_thread_stop_event.clear()
    fetch_thread = threading.Thread(target=fetch_frame_from_stream, args=(fetch_thread_stop_event,), daemon=True)
    fetch_thread.start()
    use_camera = False
    print('[CAMERA_FETCH] Started IP webcam fetch thread')
    return True


def stop_fetch_thread():
    """Stop the background fetch thread if running."""
    global fetch_thread, fetch_thread_stop_event
    if fetch_thread and fetch_thread.is_alive():
        fetch_thread_stop_event.set()
        fetch_thread.join(timeout=3)
        if fetch_thread.is_alive():
            print('[CAMERA_FETCH] Warning: fetch thread did not stop promptly')
        else:
            print('[CAMERA_FETCH] Stopped IP webcam fetch thread')
    fetch_thread = None


# WebSocket endpoint for receiving camera frames from frontend
@app.websocket("/camera_feed")
async def camera_feed_websocket(websocket: WebSocket):
    """Receive camera frames from frontend via WebSocket"""
    await websocket.accept()
    global latest_frame, frame_lock, use_camera
    
    use_camera = True
    print("[CAMERA] WebSocket connection accepted for camera feed")
    
    try:
        while True:
            # Receive frame data (base64 encoded image)
            data = await websocket.receive_text()
            import json
            import base64
            
            try:
                frame_data = json.loads(data)
                if 'frame' in frame_data:
                    # Decode base64 image
                    img_bytes = base64.b64decode(frame_data['frame'])
                    nparr = np.frombuffer(img_bytes, np.uint8)
                    frame = cv2.imdecode(nparr, cv2.IMREAD_COLOR)
                    
                    if frame is not None:
                        with frame_lock:
                            latest_frame = frame
            except Exception as e:
                print(f"[CAMERA] Error processing frame: {e}")
                continue
                
    except Exception as e:
        print(f"[CAMERA] WebSocket error: {e}")
    finally:
        use_camera = False
        print("[CAMERA] WebSocket connection closed")

# Start video fetching thread on startup (only if not using camera)
@app.on_event("startup")
async def startup_event():
    # Don't start stream fetching thread by default - use camera instead
    pass


@app.get("/")
async def get_index():
    return FileResponse(index_html_path, media_type="text/html")


@app.get("/video_feed")
async def video_feed():
    return StreamingResponse(video_stream_generator(), media_type="multipart/x-mixed-replace; boundary=frame")


@app.get("/video_url")
async def get_video_url():
    """Return configured IP Webcam URL so clients can directly use it as an option."""
    return {"video_url": video_url}


class CameraControlModel(BaseModel):
    use: bool
    url: Optional[str] = None


@app.post('/camera/use_stream')
async def set_camera_use_stream(payload: CameraControlModel):
    """Start or stop server-side fetching of the IP webcam stream.

    Payload: { use: bool, url?: string }
    """
    global video_url
    if payload.url:
        video_url = payload.url

    if payload.use:
        # Start background fetch
        started = start_fetch_thread()
        return {"status": "started", "video_url": video_url}
    else:
        # Stop background fetch
        stop_fetch_thread()
        return {"status": "stopped"}


@app.get("/control_value")
async def get_control_value():
    fps = cvFpsCalc.get()
    global prompt_selection_mode_active, current_zone, last_zone_action
    
    # Check for zone actions and reset after reading (one-time trigger)
    zone_action = None
    with zone_action_lock:
        if last_zone_action:
            zone_action = last_zone_action
            last_zone_action = None  # Reset after reading to prevent repeat triggers
    
    return {
        "value": control_value, 
        "active": control_active, 
        "fps": fps,
        "prompt_selection_mode": prompt_selection_mode_active,
        "zone_action": zone_action,
        "current_zone": current_zone
    }


class ControlValueModel(BaseModel):
    value: float


@app.post("/control_value")
async def set_control_value(payload: ControlValueModel):
    """Allow clients to set the current control value (clamped to [0,2]).

    This is used by the UI when switching prompt selection so the slider on
    the backend reflects the newly selected prompt's weight.
    """
    global control_value
    try:
        v = float(payload.value)
    except Exception:
        raise HTTPException(status_code=400, detail="Invalid value")

    control_value = max(0.0, min(2.0, v))
    return {"value": control_value}


# Camera transform model
class CameraTransform(BaseModel):
    flip_h: Optional[bool] = None
    flip_v: Optional[bool] = None
    rotation: Optional[int] = None

# Camera transformation endpoints
@app.post("/camera/transform")
async def set_camera_transform(transform: CameraTransform):
    """Update camera transformation settings"""
    global camera_flip_h, camera_flip_v, camera_rotation, transform_lock
    
    with transform_lock:
        if transform.flip_h is not None:
            camera_flip_h = transform.flip_h
        if transform.flip_v is not None:
            camera_flip_v = transform.flip_v
        if transform.rotation is not None:
            rotation = transform.rotation
            if rotation in [0, 90, 180, 270]:
                camera_rotation = rotation
            else:
                raise HTTPException(status_code=400, detail="Rotation must be 0, 90, 180, or 270")
    
    return {
        "flip_h": camera_flip_h,
        "flip_v": camera_flip_v,
        "rotation": camera_rotation
    }


@app.get("/camera/transform")
async def get_camera_transform():
    """Get current camera transformation settings"""
    global camera_flip_h, camera_flip_v, camera_rotation
    
    with transform_lock:
        return {
            "flip_h": camera_flip_h,
            "flip_v": camera_flip_v,
            "rotation": camera_rotation
        }


# --- Music Playground Endpoints ---
@app.post("/music/validate_config")
async def validate_music_config(config: MusicConfig):
    """Validate music configuration"""
    try:
        if not config.prompts:
            return {"valid": False, "error": "At least one prompt required"}
        if config.bpm < 60 or config.bpm > 200:
            return {"valid": False, "error": "BPM must be between 60-200"}
        if config.scale not in SCALE_MAP:
            return {"valid": False, "error": "Invalid scale"}
        if config.mode not in MODE_MAP:
            return {"valid": False, "error": "Invalid mode"}
        return {"valid": True}
    except Exception as e:
        return {"valid": False, "error": str(e)}


@app.websocket("/music/stream")
async def music_stream_websocket(websocket: WebSocket):
    """WebSocket endpoint for streaming generated music"""
    await websocket.accept()
    print(f"\n[MUSIC_STREAM] WebSocket connection accepted")
    
    if not LYRIA_AVAILABLE:
        print("[MUSIC_STREAM] ERROR: Lyria API not available (genai module not installed)")
        await websocket.send_json({"error": "Lyria API not available. Install: pip install google-genai"})
        await websocket.close()
        return
    
    print(f"[MUSIC_STREAM] LYRIA_API_KEY is set: {bool(LYRIA_API_KEY)}")
    
    if not LYRIA_API_KEY:
        print("[MUSIC_STREAM] ERROR: LYRIA_API_KEY not set")
        await websocket.send_json({"error": "LYRIA_API_KEY environment variable not set"})
        await websocket.close()
        return
    
    session_id = None
    try:
        # Receive initial config
        data = await websocket.receive_text()
        print(f"[MUSIC_STREAM] Received config from client: {data[:100]}...")
        import json
        config_data = json.loads(data)
        print(f"[MUSIC_STREAM] Parsed config data with keys: {list(config_data.keys())}")
        config = MusicConfig(**config_data)
        print(f"[MUSIC_STREAM] MusicConfig created successfully")
        
        session_id = os.urandom(8).hex()
        print(f"[MUSIC_STREAM] Session ID: {session_id}")
        
        await websocket.send_json({"status": "Connecting to Lyria..."})
        
        try:
            print(f"[MUSIC_STREAM] Creating Lyria client...")
            client = genai.Client(api_key=LYRIA_API_KEY, http_options={'api_version': 'v1alpha'})
            print(f"[MUSIC_STREAM] Client created successfully")
        except Exception as e:
            print(f"[MUSIC_STREAM] ERROR creating client: {e}")
            await websocket.send_json({"error": f"Failed to create Lyria client: {str(e)}"})
            await websocket.close()
            return
        
        try:
            print(f"[MUSIC_STREAM] Attempting to connect to Lyria with model: models/lyria-realtime-exp")
            async with client.aio.live.music.connect(model='models/lyria-realtime-exp') as session:
                print(f"[MUSIC_STREAM] ✓ Connected to Lyria session successfully")
                with music_lock:
                    music_sessions[session_id] = session
                
                # Set weighted prompts
                prompts = [types.WeightedPrompt(text=p.text, weight=p.weight) for p in config.prompts]
                print(f"[MUSIC_STREAM] Setting {len(prompts)} prompts: {[p.text for p in prompts]}")
                await session.set_weighted_prompts(prompts=prompts)
                
                # Build music config
                scale_enum = getattr(types.Scale, SCALE_MAP.get(config.scale, "C_MAJOR_A_MINOR"), types.Scale.C_MAJOR_A_MINOR)
                mode_enum = getattr(types.MusicGenerationMode, MODE_MAP.get(config.mode, "QUALITY"), types.MusicGenerationMode.QUALITY)
                
                music_config = types.LiveMusicGenerationConfig(
                    bpm=config.bpm,
                    scale=scale_enum,
                    music_generation_mode=mode_enum,
                    guidance=config.guidance,
                    density=config.density,
                    brightness=config.brightness,
                    temperature=config.temperature,
                    top_k=config.top_k,
                    mute_bass=config.mute_bass,
                    mute_drums=config.mute_drums,
                    only_bass_and_drums=config.only_bass_drums,
                    seed=config.seed if config.seed > 0 else None
                )
                
                print(f"[MUSIC_STREAM] Setting music config: BPM={config.bpm}, guidance={config.guidance}")
                await session.set_music_generation_config(config=music_config)
                print(f"[MUSIC_STREAM] Starting music playback")
                await session.play()
                
                await websocket.send_json({"status": "Playing"})
                
                # Stream audio chunks to client
                audio_chunk_count = 0
                print(f"[MUSIC_STREAM] Starting to receive audio chunks...")
                async for message in session.receive():
                    if message.server_content.audio_chunks:
                        audio_data = message.server_content.audio_chunks[0].data
                        audio_chunk_count += 1
                        # Send audio as base64
                        import base64
                        audio_b64 = base64.b64encode(audio_data).decode('utf-8')
                        print(f"[MUSIC_STREAM] ✓ Received and sending audio chunk {audio_chunk_count}, size: {len(audio_data)} bytes, b64 size: {len(audio_b64)}")
                        await websocket.send_json({"audio": audio_b64})
                    
                    # Check for client messages (pause, stop, etc.)
                    try:
                        client_msg = await asyncio.wait_for(websocket.receive_text(), timeout=0.1)
                        cmd_data = json.loads(client_msg)
                        cmd = cmd_data.get("command")
                        print(f"[MUSIC_STREAM] Received command: {cmd}")
                        
                        if cmd == "pause":
                            await session.pause()
                        elif cmd == "play":
                            await session.play()
                        elif cmd == "stop":
                            print(f"[MUSIC_STREAM] Stop command received, closing connection")
                            break
                        elif cmd == "update_prompts":
                            new_prompts = [types.WeightedPrompt(text=p["text"], weight=p.get("weight", 1.0)) for p in cmd_data.get("prompts", [])]
                            await session.set_weighted_prompts(prompts=new_prompts)
                        elif cmd == "update_config":
                            new_config_data = cmd_data.get("config", {})
                            music_config = types.LiveMusicGenerationConfig(
                                bpm=new_config_data.get("bpm", config.bpm),
                                guidance=new_config_data.get("guidance", config.guidance),
                                density=new_config_data.get("density", config.density),
                                brightness=new_config_data.get("brightness", config.brightness),
                                temperature=new_config_data.get("temperature", config.temperature),
                                top_k=new_config_data.get("top_k", config.top_k),
                            )
                            await session.set_music_generation_config(config=music_config)
                    except asyncio.TimeoutError:
                        pass
                    
                print(f"[MUSIC_STREAM] Stopping session, total chunks sent: {audio_chunk_count}")
                await session.stop()
        except Exception as e:
            print(f"[MUSIC_STREAM] ERROR in Lyria session: {type(e).__name__}: {e}")
            import traceback
            traceback.print_exc()
            try:
                await websocket.send_json({"error": f"Session error: {str(e)}"})
            except:
                pass
    
    except Exception as e:
        print(f"[MUSIC_STREAM] ERROR in music stream: {type(e).__name__}: {e}")
        import traceback
        traceback.print_exc()
        try:
            await websocket.send_json({"error": str(e)})
        except:
            pass
    
    finally:
        print(f"[MUSIC_STREAM] Closing WebSocket connection")
        if session_id:
            with music_lock:
                music_sessions.pop(session_id, None)
                print(f"[MUSIC_STREAM] Session {session_id} cleaned up")
        try:
            await websocket.close()
        except:
            pass


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="127.0.0.1", port=8000)

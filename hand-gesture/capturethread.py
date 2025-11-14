# threaded_mjpeg_capture.py
import threading, time
import requests
import cv2
import numpy as np

class MJPEGCaptureThread:
    def __init__(self, url, timeout=5):
        self.url = url
        self.timeout = timeout
        self.latest_frame = None
        self.running = False
        self._thread = None

    def start(self):
        if self.running:
            return
        self.running = True
        self._thread = threading.Thread(target=self._reader, daemon=True)
        self._thread.start()

    def stop(self):
        self.running = False
        if self._thread:
            self._thread.join(timeout=1)

    def _reader(self):
        # keep reconnecting on errors
        while self.running:
            try:
                with requests.get(self.url, stream=True, timeout=self.timeout) as r:
                    if r.status_code != 200:
                        time.sleep(0.5)
                        continue
                    bytes_buf = b''
                    for chunk in r.iter_content(chunk_size=1024):
                        if not self.running:
                            break
                        bytes_buf += chunk
                        a = bytes_buf.find(b'\xff\xd8')
                        b = bytes_buf.find(b'\xff\xd9')
                        if a != -1 and b != -1 and b > a:
                            jpg = bytes_buf[a:b+2]
                            bytes_buf = bytes_buf[b+2:]
                            img = cv2.imdecode(np.frombuffer(jpg, dtype=np.uint8), cv2.IMREAD_COLOR)
                            if img is None:
                                continue
                            # store only the latest frame (overwrite)
                            self.latest_frame = img
            except Exception as e:
                # reconnect/backoff
                print("MJPEG reader error:", e)
                time.sleep(0.5)

# Example integration with Mediapipe (skeleton)
def run_main_loop(mjpeg_url):
    cap_thread = MJPEGCaptureThread(mjpeg_url)
    cap_thread.start()

    # Mediapipe setup (lightweight)
    import mediapipe as mp
    mp_hands = mp.solutions.hands
    hands = mp_hands.Hands(
        static_image_mode=False,      # use tracking mode
        max_num_hands=1,              # reduce if you only need 1 hand
        min_detection_confidence=0.5,
        min_tracking_confidence=0.5
    )

    try:
        while True:
            frame = cap_thread.latest_frame
            if frame is None:
                # nothing received yet
                time.sleep(0.01)
                continue

            # Resize down if needed (faster processing)
            frame_proc = cv2.resize(frame, (640, 360))  # tune resolution
            img_rgb = cv2.cvtColor(frame_proc, cv2.COLOR_BGR2RGB)

            img_rgb.flags.writeable = False
            results = hands.process(img_rgb)
            img_rgb.flags.writeable = True

            # convert back for display/drawing
            display = cv2.cvtColor(img_rgb, cv2.COLOR_RGB2BGR)

            # draw results (example)
            if results.multi_hand_landmarks:
                for lm in results.multi_hand_landmarks:
                    mp.solutions.drawing_utils.draw_landmarks(display, lm, mp_hands.HAND_CONNECTIONS)

            cv2.imshow("Live (low-latency)", display)
            if cv2.waitKey(1) & 0xFF == ord('q'):
                break
    finally:
        cap_thread.stop()
        hands.close()
        cv2.destroyAllWindows()


if __name__ == "__main__":
    URL = "http://127.0.0.1:8080/video"  # your adb-forwarded URL
    run_main_loop(URL)

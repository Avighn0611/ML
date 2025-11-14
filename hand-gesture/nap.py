#!/usr/bin/env python
# -*- coding: utf-8 -*-
import csv
import copy
import argparse
import itertools
import time  # Added for exit timer
from collections import Counter
from collections import deque

import cv2 as cv
import numpy as np
import mediapipe as mp

from utils import CvFpsCalc
from model import KeyPointClassifier
from model import PointHistoryClassifier
from capturethread import MJPEGCaptureThread  # Import the class


def get_args():
    parser = argparse.ArgumentParser()

    parser.add_argument("--device", type=int, default=0)
    parser.add_argument("--width", help='cap width', type=int, default=960)
    parser.add_argument("--height", help='cap height', type=int, default=540)

    parser.add_argument('--use_static_image_mode', action='store_true')
    parser.add_argument("--min_detection_confidence",
                        help='min_detection_confidence',
                        type=float,
                        default=0.7)
    parser.add_argument("--min_tracking_confidence",
                        help='min_tracking_confidence',
                        type=int,
                        default=0.5)

    args = parser.parse_args()

    return args


def main():
    # Argument parsing #################################################################
    args = get_args()

    cap_device = args.device
    cap_width = args.width
    cap_height = args.height

    use_static_image_mode = args.use_static_image_mode
    min_detection_confidence = args.min_detection_confidence
    min_tracking_confidence = args.min_tracking_confidence

    use_brect = True
    video_url = "http://127.0.0.1:8080/video"   # IP Webcam URL

    # Camera preparation ###############################################################
    cap_thread = MJPEGCaptureThread(video_url)  # Use MJPEGCaptureThread
    cap_thread.start()

    # Model load #############################################################
    mp_hands = mp.solutions.hands
    hands = mp_hands.Hands(
        static_image_mode=use_static_image_mode,
        max_num_hands=2,
        min_detection_confidence=min_detection_confidence,
        min_tracking_confidence=min_tracking_confidence,
    )

    keypoint_classifier = KeyPointClassifier()

    point_history_classifier = PointHistoryClassifier()

    # Read labels ###########################################################
    with open('model/keypoint_classifier/keypoint_classifier_label.csv',
              encoding='utf-8-sig') as f:
        keypoint_classifier_labels = csv.reader(f)
        keypoint_classifier_labels = [
            row[0] for row in keypoint_classifier_labels
        ]
    with open(
            'model/point_history_classifier/point_history_classifier_label.csv',
            encoding='utf-8-sig') as f:
        point_history_classifier_labels = csv.reader(f)
        point_history_classifier_labels = [
            row[0] for row in point_history_classifier_labels
        ]

    # FPS Measurement ########################################################
    cvFpsCalc = CvFpsCalc(buffer_len=10)

    # Coordinate history #################################################################
    history_length = 16
    point_history = deque(maxlen=history_length)

    # Finger gesture history ################################################
    finger_gesture_history = deque(maxlen=history_length)

    # Custom State Variables #################################################
    control_value = 0.0
    control_active = False
    controlling_hand_label = None  # 'Left' or 'Right'
    control_start_x = 0            # Pixel coordinate of wrist at gesture start
    control_start_value = 0.0      # The value when gesture 1 was initiated
    
    # Hand loss tracking
    hand_loss_start_time = None
    hand_loss_timeout = 1.0  # 1 second

    # Exit gesture (index 8) tracking
    gesture_8_start_time = None
    gesture_8_duration = 2.5  # 2.5 seconds
    exit_time_remaining = None

    running = True
    # ########################################################################

    while running:
        fps = cvFpsCalc.get()
        current_time = time.time()

        # Process Key (ESC: end) #################################################
        key = cv.waitKey(10)
        if key == 27:  # ESC
            running = False
            break

        # Camera capture #####################################################
        frame = cap_thread.latest_frame
        if frame is None:
            # No frame received yet
            time.sleep(0.01)
            continue
        frame = cv.resize(frame, (cap_width, cap_height))  # Resize to match args
        image = cv.flip(frame, 1)  # Mirror display
        debug_image = copy.deepcopy(image)

        # Detection implementation #############################################################
        image = cv.cvtColor(image, cv.COLOR_BGR2RGB)

        image.flags.writeable = False
        results = hands.process(image)
        image.flags.writeable = True

        gesture_8_detected_this_frame = False

        # ####################################################################
        if results.multi_hand_landmarks is not None:
            # Hands are visible, reset hand loss timer
            hand_loss_start_time = None
            
            for hand_landmarks, handedness in zip(results.multi_hand_landmarks,
                                                  results.multi_handedness):
                # Bounding box calculation
                brect = calc_bounding_rect(debug_image, hand_landmarks)
                # Landmark calculation
                landmark_list = calc_landmark_list(debug_image, hand_landmarks)

                # Conversion to relative coordinates / normalized coordinates
                pre_processed_landmark_list = pre_process_landmark(
                    landmark_list)
                pre_processed_point_history_list = pre_process_point_history(
                    debug_image, point_history)

                # Hand sign classification
                hand_sign_id = keypoint_classifier(pre_processed_landmark_list)

                # --- Custom Logic Start ---

                current_hand_label = handedness.classification[0].label
                current_wrist_x = landmark_list[0][0]  # Wrist X

                # Check for Exit Gesture
                if hand_sign_id == 8:
                    gesture_8_detected_this_frame = True

                # Check for Control Gestures
                if hand_sign_id == 1:
                    # Activate control or pass the baton
                    if not control_active or current_hand_label != controlling_hand_label:
                        print(f"Control activated by {current_hand_label} hand.")
                        control_active = True
                        controlling_hand_label = current_hand_label
                        control_start_x = current_wrist_x
                        control_start_value = control_value  # Start from current value

                elif hand_sign_id == 0:
                    # Deactivate if this is the controlling hand
                    if control_active and current_hand_label == controlling_hand_label:
                        print(f"Control deactivated by {current_hand_label} hand.")
                        control_active = False
                        controlling_hand_label = None

                # Value Update Logic
                if control_active and current_hand_label == controlling_hand_label:
                    # This is the active hand, update the value
                    delta_x = current_wrist_x - control_start_x

                    # Normalize delta_x. Let's say 1/3 screen width = full range
                    value_change = (delta_x / (cap_width / 3.0))

                    new_value = control_start_value + value_change

                    # Clamp the value between -1.0 and 1.0
                    control_value = max(-1.0, min(1.0, new_value))

                # --- Custom Logic End ---

                if hand_sign_id == 2:  # Point gesture
                    point_history.append(landmark_list[8])
                else:
                    point_history.append([0, 0])

                # Finger gesture classification
                finger_gesture_id = 0
                point_history_len = len(pre_processed_point_history_list)
                if point_history_len == (history_length * 2):
                    finger_gesture_id = point_history_classifier(
                        pre_processed_point_history_list)

                # Calculates the gesture IDs in the latest detection
                finger_gesture_history.append(finger_gesture_id)
                most_common_fg_id = Counter(
                    finger_gesture_history).most_common()

                # Drawing part
                debug_image = draw_bounding_rect(use_brect, debug_image, brect)
                debug_image = draw_landmarks(debug_image, landmark_list)
                debug_image = draw_info_text(
                    debug_image,
                    brect,
                    handedness,
                    keypoint_classifier_labels[hand_sign_id],
                    point_history_classifier_labels[most_common_fg_id[0][0]],
                )

            # Global Exit Gesture Logic (after checking all hands)
            if gesture_8_detected_this_frame:
                if gesture_8_start_time is None:
                    gesture_8_start_time = current_time

                exit_time_elapsed = current_time - gesture_8_start_time
                exit_time_remaining = gesture_8_duration - exit_time_elapsed

                if exit_time_elapsed >= gesture_8_duration:
                    print("Exiting via Gesture 8...")
                    running = False
                    break  # Exit while loop
            else:
                # Reset timer if no hand is showing gesture 8
                gesture_8_start_time = None
                exit_time_remaining = None

        else:
            # NO HANDS DETECTED
            point_history.append([0, 0])

            # Start or check hand loss timer
            if hand_loss_start_time is None:
                # First frame of hand loss
                hand_loss_start_time = current_time
            else:
                # Check if loss duration exceeds timeout
                time_since_loss = current_time - hand_loss_start_time
                if time_since_loss > hand_loss_timeout and control_active:
                    print(f"Hand lost for > {hand_loss_timeout}s, deactivating control.")
                    control_active = False
                    controlling_hand_label = None
                    # We keep hand_loss_start_time set until hands reappear

            # Reset exit timer on hand loss
            gesture_8_start_time = None
            exit_time_remaining = None

        debug_image = draw_point_history(debug_image, point_history)
        debug_image = draw_info(debug_image, fps, control_value, control_active,
                                exit_time_remaining)

        # Screen reflection #############################################################
        cv.imshow('Hand Gesture Recognition', debug_image)

    cap_thread.stop()  # Stop the MJPEGCaptureThread
    cv.destroyAllWindows()


# Removed select_mode function

def calc_bounding_rect(image, landmarks):
    image_width, image_height = image.shape[1], image.shape[0]

    landmark_array = np.empty((0, 2), int)

    for _, landmark in enumerate(landmarks.landmark):
        landmark_x = min(int(landmark.x * image_width), image_width - 1)
        landmark_y = min(int(landmark.y * image_height), image_height - 1)

        landmark_point = [np.array((landmark_x, landmark_y))]

        landmark_array = np.append(landmark_array, landmark_point, axis=0)

    x, y, w, h = cv.boundingRect(landmark_array)

    return [x, y, x + w, y + h]


def calc_landmark_list(image, landmarks):
    image_width, image_height = image.shape[1], image.shape[0]

    landmark_point = []

    # Keypoint
    for _, landmark in enumerate(landmarks.landmark):
        landmark_x = min(int(landmark.x * image_width), image_width - 1)
        landmark_y = min(int(landmark.y * image_height), image_height - 1)
        # landmark_z = landmark.z

        landmark_point.append([landmark_x, landmark_y])

    return landmark_point


def pre_process_landmark(landmark_list):
    temp_landmark_list = copy.deepcopy(landmark_list)

    # Convert to relative coordinates
    base_x, base_y = 0, 0
    for index, landmark_point in enumerate(temp_landmark_list):
        if index == 0:
            base_x, base_y = landmark_point[0], landmark_point[1]

        temp_landmark_list[index][0] = temp_landmark_list[index][0] - base_x
        temp_landmark_list[index][1] = temp_landmark_list[index][1] - base_y

    # Convert to a one-dimensional list
    temp_landmark_list = list(
        itertools.chain.from_iterable(temp_landmark_list))

    # Normalization
    max_value = max(list(map(abs, temp_landmark_list)))

    def normalize_(n):
        return n / max_value

    temp_landmark_list = list(map(normalize_, temp_landmark_list))

    return temp_landmark_list


def pre_process_point_history(image, point_history):
    image_width, image_height = image.shape[1], image.shape[0]

    temp_point_history = copy.deepcopy(point_history)

    # Convert to relative coordinates
    base_x, base_y = 0, 0
    for index, point in enumerate(temp_point_history):
        if index == 0:
            base_x, base_y = point[0], point[1]

        temp_point_history[index][0] = (temp_point_history[index][0] -
                                        base_x) / image_width
        temp_point_history[index][1] = (temp_point_history[index][1] -
                                        base_y) / image_height

    # Convert to a one-dimensional list
    temp_point_history = list(
        itertools.chain.from_iterable(temp_point_history))

    return temp_point_history


# Removed logging_csv function


def draw_landmarks(image, landmark_point):
    if len(landmark_point) > 0:
        # Colors for each part
        colors = {
            "thumb": (0, 0, 255),  # Red
            "index": (0, 255, 0),  # Green
            "middle": (255, 0, 0),  # Blue
            "ring": (255, 255, 0),  # Cyan
            "little": (255, 0, 255),  # Magenta
            "palm": (0, 255, 255),  # Yellow
        }

        # Thumb
        cv.line(image, tuple(landmark_point[2]), tuple(landmark_point[3]),
                colors["thumb"], 6)
        cv.line(image, tuple(landmark_point[3]), tuple(landmark_point[4]),
                colors["thumb"], 6)

        # Index finger
        cv.line(image, tuple(landmark_point[5]), tuple(landmark_point[6]),
                colors["index"], 6)
        cv.line(image, tuple(landmark_point[6]), tuple(landmark_point[7]),
                colors["index"], 6)
        cv.line(image, tuple(landmark_point[7]), tuple(landmark_point[8]),
                colors["index"], 6)

        # Middle finger
        cv.line(image, tuple(landmark_point[9]), tuple(landmark_point[10]),
                colors["middle"], 6)
        cv.line(image, tuple(landmark_point[10]), tuple(landmark_point[11]),
                colors["middle"], 6)
        cv.line(image, tuple(landmark_point[11]), tuple(landmark_point[12]),
                colors["middle"], 6)

        # Ring finger
        cv.line(image, tuple(landmark_point[13]), tuple(landmark_point[14]),
                colors["ring"], 6)
        cv.line(image, tuple(landmark_point[14]), tuple(landmark_point[15]),
                colors["ring"], 6)
        cv.line(image, tuple(landmark_point[15]), tuple(landmark_point[16]),
                colors["ring"], 6)

        # Little finger
        cv.line(image, tuple(landmark_point[17]), tuple(landmark_point[18]),
                colors["little"], 6)
        cv.line(image, tuple(landmark_point[18]), tuple(landmark_point[19]),
                colors["little"], 6)
        cv.line(image, tuple(landmark_point[19]), tuple(landmark_point[20]),
                colors["little"], 6)

        # Palm
        cv.line(image, tuple(landmark_point[0]), tuple(landmark_point[1]),
                colors["palm"], 6)
        cv.line(image, tuple(landmark_point[1]), tuple(landmark_point[2]),
                colors["palm"], 6)
        cv.line(image, tuple(landmark_point[2]), tuple(landmark_point[5]),
                colors["palm"], 6)
        cv.line(image, tuple(landmark_point[5]), tuple(landmark_point[9]),
                colors["palm"], 6)
        cv.line(image, tuple(landmark_point[9]), tuple(landmark_point[13]),
                colors["palm"], 6)
        cv.line(image, tuple(landmark_point[13]), tuple(landmark_point[17]),
                colors["palm"], 6)
        cv.line(image, tuple(landmark_point[17]), tuple(landmark_point[0]),
                colors["palm"], 6)

    return image


def draw_bounding_rect(use_brect, image, brect):
    if use_brect:
        # Outer rectangle
        cv.rectangle(image, (brect[0], brect[1]), (brect[2], brect[3]),
                     (0, 0, 0), 1)

    return image


def draw_info_text(image, brect, handedness, hand_sign_text,
                   finger_gesture_text):
    cv.rectangle(image, (brect[0], brect[1]), (brect[2], brect[1] - 22),
                 (0, 0, 0), -1)

    info_text = handedness.classification[0].label[0:]
    if hand_sign_text != "":
        info_text = info_text + ':' + hand_sign_text
    cv.putText(image, info_text, (brect[0] + 5, brect[1] - 4),
               cv.FONT_HERSHEY_SIMPLEX, 0.6, (255, 255, 255), 1, cv.LINE_AA)

    # if finger_gesture_text != "":
    #     cv.putText(image, "Finger Gesture:" + finger_gesture_text, (10, 60),
    #                cv.FONT_HERSHEY_SIMPLEX, 1.0, (0, 0, 0), 4, cv.LINE_AA)
    #     cv.putText(image, "Finger Gesture:" + finger_gesture_text, (10, 60),
    #                cv.FONT_HERSHEY_SIMPLEX, 1.0, (255, 255, 255), 2,
    #                cv.LINE_AA)

    return image


def draw_point_history(image, point_history):
    for index, point in enumerate(point_history):
        if point[0] != 0 and point[1] != 0:
            cv.circle(image, (point[0], point[1]), 1 + int(index / 2),
                      (152, 251, 152), 2)

    return image


def draw_info(image, fps, control_value, control_active, exit_time_remaining):
    # FPS
    cv.putText(image, "FPS:" + str(fps), (10, 30), cv.FONT_HERSHEY_SIMPLEX,
               1.0, (0, 0, 0), 4, cv.LINE_AA)
    cv.putText(image, "FPS:" + str(fps), (10, 30), cv.FONT_HERSHEY_SIMPLEX,
               1.0, (255, 255, 255), 2, cv.LINE_AA)

    # Display control value
    val_text = f"Value: {control_value:.2f}"
    # Green if active, white if not
    val_color = (0, 255, 0) if control_active else (255, 255, 255)

    cv.putText(image, val_text, (10, 70),
               cv.FONT_HERSHEY_SIMPLEX, 1.0, (0, 0, 0), 4, cv.LINE_AA)
    cv.putText(image, val_text, (10, 70),
               cv.FONT_HERSHEY_SIMPLEX, 1.0, val_color, 2, cv.LINE_AA)

    # Display exit timer
    if exit_time_remaining is not None and exit_time_remaining > 0:
        exit_text = f"Exiting in: {exit_time_remaining:.1f}s"
        cv.putText(image, exit_text, (10, 110),
                   cv.FONT_HERSHEY_SIMPLEX, 1.0, (0, 0, 255), 4, cv.LINE_AA)
        cv.putText(image, exit_text, (10, 110),
                   cv.FONT_HERSHEY_SIMPLEX, 1.0, (255, 255, 255), 2, cv.LINE_AA)

    return image


if __name__ == '__main__':
    main()
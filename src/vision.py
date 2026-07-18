#!/usr/bin/env python3
"""
Vision module for AURA AI Glasses Assistant.
Handles camera capture and object detection using OpenCV DNN.
"""

import cv2
import numpy as np
from typing import List, Dict, Any, Optional, Tuple
from pathlib import Path
from datetime import datetime
import threading


class ObjectDetector:
    """
    Lightweight object detection using OpenCV DNN.
    Uses a pre-trained YOLO model for object detection.
    """

    # COCO dataset class names (80 classes)
    COCO_CLASSES = [
        "person", "bicycle", "car", "motorcycle", "airplane", "bus", "train",
        "truck", "boat", "traffic light", "fire hydrant", "stop sign",
        "parking meter", "bench", "bird", "cat", "dog", "horse", "sheep",
        "cow", "elephant", "bear", "zebra", "giraffe", "backpack", "umbrella",
        "handbag", "tie", "suitcase", "frisbee", "skis", "snowboard",
        "sports ball", "kite", "baseball bat", "baseball glove", "skateboard",
        "surfboard", "tennis racket", "bottle", "wine glass", "cup", "fork",
        "knife", "spoon", "bowl", "banana", "apple", "sandwich", "orange",
        "broccoli", "carrot", "hot dog", "pizza", "donut", "cake", "chair",
        "couch", "potted plant", "bed", "dining table", "toilet", "tv",
        "laptop", "mouse", "remote", "keyboard", "cell phone", "microwave",
        "oven", "toaster", "sink", "refrigerator", "book", "clock", "vase",
        "scissors", "teddy bear", "hair drier", "toothbrush"
    ]

    def __init__(
        self,
        model_type: str = "yolov3_tiny",
        confidence_threshold: float = 0.4
    ):
        """
        Initialize the object detector.

        Args:
            model_type: "yolov3_tiny" or "ssd_mobilenet"
            confidence_threshold: Minimum confidence for detections (0-1)
        """
        self.model_type = model_type
        self.confidence_threshold = confidence_threshold
        self._net: Optional[cv2.dnn.Net] = None
        self._model_loaded = False

    def _download_yolo_files(self, model_dir: Path) -> Tuple[Optional[str], Optional[str]]:
        """Download YOLOv3-tiny weights and config files."""
        weights_path = model_dir / "yolov3-tiny.weights"
        config_path = model_dir / "yolov3-tiny.cfg"

        if not weights_path.exists():
            print("[Vision] Downloading YOLOv3-tiny weights (~35MB)...")
            url = "https://pjreddie.com/media/files/yolov3-tiny.weights"
            try:
                import requests
                response = requests.get(url, stream=True, timeout=60)
                response.raise_for_status()
                with open(weights_path, 'wb') as f:
                    for chunk in response.iter_content(chunk_size=8192):
                        f.write(chunk)
                print("[Vision] YOLOv3-tiny weights downloaded")
            except Exception as e:
                print(f"[Vision] Failed to download weights: {e}")
                return None, None

        if not config_path.exists():
            # Minimal YOLOv3-tiny config
            config_content = """[net]
batch=1
subdivisions=1
width=416
height=416
channels=3
momentum=0.9
decay=0.0005
angle=0
saturation=1.5
exposure=1.5
hue=.1

[convolutional]
batch_normalize=1
filters=16
size=3
stride=1
pad=1
activation=leaky

[maxpool]
size=2
stride=2

[convolutional]
batch_normalize=1
filters=32
size=3
stride=1
pad=1
activation=leaky

[maxpool]
size=2
stride=2

[convolutional]
batch_normalize=1
filters=64
size=3
stride=1
pad=1
activation=leaky

[maxpool]
size=2
stride=2

[convolutional]
batch_normalize=1
filters=128
size=3
stride=1
pad=1
activation=leaky

[maxpool]
size=2
stride=2

[convolutional]
batch_normalize=1
filters=256
size=3
stride=1
pad=1
activation=leaky

[maxpool]
size=2
stride=2

[convolutional]
batch_normalize=1
filters=512
size=3
stride=1
pad=1
activation=leaky

[maxpool]
size=2
stride=1

[convolutional]
batch_normalize=1
filters=1024
size=3
stride=1
pad=1
activation=leaky

###########

[convolutional]
batch_normalize=1
filters=256
size=1
stride=1
pad=1
activation=leaky

[convolutional]
batch_normalize=1
filters=512
size=3
stride=1
pad=1
activation=leaky

[convolutional]
size=1
stride=1
pad=1
filters=255
activation=linear

[yolo]
mask = 3,4,5
anchors = 10,14,  23,27,  37,58,  81,82,  135,169,  344,319
classes=80
num=6
do_random_crop=1
objectness=1
cost=x

[route]
layers=-4

[convolutional]
batch_normalize=1
filters=128
size=1
stride=1
pad=1
activation=leaky

[upsample]
stride=2

[route]
layers=-1,14

[convolutional]
batch_normalize=1
filters=256
size=3
stride=1
pad=1
activation=leaky

[convolutional]
size=1
stride=1
pad=1
filters=255
activation=linear

[yolo]
mask = 0,1,2
anchors = 10,14,  23,27,  37,58,  81,82,  135,169,  344,319
classes=80
num=6
do_random_crop=1
objectness=1
cost=x
"""
            with open(config_path, 'w') as f:
                f.write(config_content)
            print("[Vision] YOLOv3-tiny config created")

        return str(weights_path), str(config_path)

    def _ensure_model_loaded(self) -> bool:
        """Load the detection model."""
        if self._model_loaded:
            return True

        model_dir = Path.home() / ".aura" / "models"
        model_dir.mkdir(parents=True, exist_ok=True)

        try:
            if self.model_type == "yolov3_tiny":
                weights_path, config_path = self._download_yolo_files(model_dir)
                if not weights_path or not config_path:
                    return False

                print("[Vision] Loading YOLOv3-tiny model...")
                self._net = cv2.dnn.readNetFromDarknet(config_path, weights_path)
                self._net.setPreferableBackend(cv2.dnn.DNN_BACKEND_OPENCV)
                self._net.setPreferableTarget(cv2.dnn.DNN_TARGET_CPU)
                self._model_loaded = True
                print("[Vision] Model loaded successfully")
                return True

            elif self.model_type == "ssd_mobilenet":
                # Use OpenCV's built-in SSD model
                print("[Vision] Using SSD MobileNet...")
                model_url = "https://raw.githubusercontent.com/opencv/opencv_3rdparty/dnn_samples_face/deploy.prototxt"
                weights_url = "https://raw.githubusercontent.com/opencv/opencv_3rdparty/dnn_samples_face/res10_300x300_ssd_iter_140000.caffemodel"

                config_path = model_dir / "deploy.prototxt"
                weights_path = model_dir / "res10_300x300_ssd_iter_140000.caffemodel"

                if not config_path.exists():
                    import requests
                    response = requests.get(model_url, timeout=30)
                    with open(config_path, 'wb') as f:
                        f.write(response.content)

                if not weights_path.exists():
                    import requests
                    response = requests.get(weights_url, timeout=60)
                    with open(weights_path, 'wb') as f:
                        f.write(response.content)

                self._net = cv2.dnn.readNetFromCaffe(str(config_path), str(weights_path))
                self._net.setPreferableBackend(cv2.dnn.DNN_BACKEND_OPENCV)
                self._net.setPreferableTarget(cv2.dnn.DNN_TARGET_CPU)
                self._model_loaded = True
                print("[Vision] SSD MobileNet loaded")
                return True

        except Exception as e:
            print(f"[Vision] Failed to load model: {e}")
            return False

        return False

    def detect_objects(
        self,
        frame: np.ndarray,
        proximity_thresholds: Optional[Dict[str, float]] = None
    ) -> List[Dict[str, Any]]:
        """
        Detect objects in the given frame.

        Args:
            frame: BGR image from camera
            proximity_thresholds: Distance thresholds for categorization

        Returns:
            List of detected objects with label, confidence, and distance zone
        """
        if not self._ensure_model_loaded():
            return []

        if proximity_thresholds is None:
            proximity_thresholds = {
                "very_close": 0.5,
                "close": 1.5,
                "medium": 3.0,
                "far": 5.0
            }

        height, width = frame.shape[:2]

        if self.model_type == "yolov3_tiny":
            blob = cv2.dnn.blobFromImage(
                frame, 1/255.0, (416, 416), swapRB=True, crop=False
            )
            self._net.setInput(blob)
            layer_names = self._net.getLayerNames(self._net.getUnconnectedOutLayersNames())
            outputs = self._net.forward(layer_names)

            detections = []
            for output in outputs:
                for detection in output:
                    scores = detection[5:]
                    class_id = np.argmax(scores)
                    confidence = scores[class_id]

                    if confidence > self.confidence_threshold:
                        box = detection[0:4] * np.array([width, height, width, height])
                        (center_x, center_y, w, h) = box.astype(int)

                        distance_zone = self._estimate_distance(
                            h, height, proximity_thresholds
                        )

                        detections.append({
                            "label": self.COCO_CLASSES[class_id],
                            "confidence": float(confidence),
                            "bbox": (int(center_x - w/2), int(center_y - h/2),
                                    int(w), int(h)),
                            "distance": distance_zone,
                            "center_y": center_y
                        })

            return self._non_max_suppression(detections)

        elif self.model_type == "ssd_mobilenet":
            blob = cv2.dnn.blobFromImage(
                cv2.resize(frame, (300, 300)), 1.0,
                (300, 300), (104.0, 177.0, 123.0)
            )
            self._net.setInput(blob)
            detections = self._net.forward()

            results = []
            for i in range(detections.shape[2]):
                confidence = detections[0, 0, i, 2]
                if confidence > self.confidence_threshold:
                    class_id = int(detections[0, 0, i, 1])
                    box = detections[0, 0, i, 3:7] * np.array([width, height, width, height])
                    (start_x, start_y, end_x, end_y) = box.astype(int)

                    h = end_y - start_y
                    distance_zone = self._estimate_distance(h, height, proximity_thresholds)

                    results.append({
                        "label": self.COCO_CLASSES[class_id] if class_id < len(self.COCO_CLASSES) else "unknown",
                        "confidence": float(confidence),
                        "bbox": (start_x, start_y, end_x - start_x, end_y - start_y),
                        "distance": distance_zone,
                        "center_y": (start_y + end_y) // 2
                    })

            return results

        return []

    def _estimate_distance(
        self,
        object_height_px: int,
        frame_height: int,
        thresholds: Dict[str, float]
    ) -> str:
        """
        Estimate distance zone based on object size in frame.
        This is a simple heuristic - not accurate but useful for guidance.
        """
        height_ratio = object_height_px / frame_height

        if height_ratio > 0.5:
            return "very_close"
        elif height_ratio > 0.25:
            return "close"
        elif height_ratio > 0.1:
            return "medium"
        elif height_ratio > 0.05:
            return "far"
        else:
            return "distant"

    def _non_max_suppression(
        self,
        detections: List[Dict],
        iou_threshold: float = 0.5
    ) -> List[Dict]:
        """Apply non-maximum suppression to remove duplicate detections."""
        if not detections:
            return []

        boxes = np.array([d["bbox"] for d in detections])
        scores = np.array([d["confidence"] for d in detections])

        x1 = boxes[:, 0]
        y1 = boxes[:, 1]
        x2 = boxes[:, 0] + boxes[:, 2]
        y2 = boxes[:, 1] + boxes[:, 3]

        areas = (x2 - x1) * (y2 - y1)
        order = scores.argsort()[::-1]

        keep = []
        while order.size > 0:
            i = order[0]
            keep.append(i)

            xx1 = np.maximum(x1[i], x1[order[1:]])
            yy1 = np.maximum(y1[i], y1[order[1:]])
            xx2 = np.minimum(x2[i], x2[order[1:]])
            yy2 = np.minimum(y2[i], y2[order[1:]])

            w = np.maximum(0.0, xx2 - xx1)
            h = np.maximum(0.0, yy2 - yy1)
            inter = w * h

            iou = inter / (areas[i] + areas[order[1:]] - inter)
            order = order[1:][iou < iou_threshold]

        return [detections[i] for i in keep]


class Camera:
    """Camera capture and management."""

    def __init__(
        self,
        camera_index: int = 0,
        frame_width: int = 800,
        frame_height: int = 600,
        fps: int = 30
    ):
        self.camera_index = camera_index
        self.frame_width = frame_width
        self.frame_height = frame_height
        self.fps = fps
        self._capture: Optional[cv2.VideoCapture] = None
        self._running = False
        self._latest_frame: Optional[np.ndarray] = None
        self._lock = threading.Lock()

    def start(self) -> bool:
        """Start camera capture."""
        try:
            self._capture = cv2.VideoCapture(self.camera_index)
            self._capture.set(cv2.CAP_PROP_FRAME_WIDTH, self.frame_width)
            self._capture.set(cv2.CAP_PROP_FRAME_HEIGHT, self.frame_height)
            self._capture.set(cv2.CAP_PROP_FPS, self.fps)

            if not self._capture.isOpened():
                print("[Camera] Failed to open camera")
                return False

            self._running = True
            print(f"[Camera] Started on camera {self.camera_index}")
            return True

        except Exception as e:
            print(f"[Camera] Failed to start: {e}")
            return False

    def stop(self) -> None:
        """Stop camera capture."""
        self._running = False
        if self._capture:
            self._capture.release()
            self._capture = None

    def get_frame(self) -> Optional[np.ndarray]:
        """Get the latest frame from the camera."""
        if not self._capture or not self._running:
            return None

        ret, frame = self._capture.read()
        if ret:
            return frame
        return None

    def is_opened(self) -> bool:
        """Check if camera is open and ready."""
        return self._capture is not None and self._capture.isOpened()


class TextDetector:
    """
    OCR for reading mode using EasyOCR.
    Detects and reads text in the camera frame.
    """

    def __init__(self, languages: List[str] = ["en"]):
        self.languages = languages
        self._reader = None
        self._loading = False

    def _ensure_loaded(self) -> bool:
        """Lazy-load EasyOCR."""
        if self._reader is not None:
            return True
        if self._loading:
            return False

        self._loading = True
        try:
            import easyocr
            print("[OCR] Loading EasyOCR (first time may take 1-2 minutes)...")
            self._reader = easyocr.Reader(self.languages, gpu=False, verbose=False)
            print("[OCR] Ready")
            return True
        except ImportError:
            print("[ERROR] easyocr not installed. Run: pip install easyocr")
            return False
        except Exception as e:
            print(f"[ERROR] Failed to load EasyOCR: {e}")
            return False
        finally:
            self._loading = False

    def detect_text(self, frame: np.ndarray, min_confidence: float = 0.6) -> List[Dict[str, Any]]:
        """
        Detect and read text in the frame.

        Returns:
            List of text regions with text, confidence, and bounding box
        """
        if not self._ensure_loaded():
            return []

        try:
            results = self._reader.readtext(frame, min_size=10)

            text_regions = []
            for bbox, text, confidence in results:
                if confidence >= min_confidence:
                    text_regions.append({
                        "text": text,
                        "confidence": float(confidence),
                        "bbox": bbox
                    })

            return text_regions

        except Exception as e:
            print(f"[OCR] Detection failed: {e}")
            return []


if __name__ == "__main__":
    detector = ObjectDetector(model_type="yolov3_tiny")
    camera = Camera()

    if camera.start():
        frame = camera.get_frame()
        if frame is not None:
            detections = detector.detect_objects(frame)
            print(f"Detected: {detections}")
        camera.stop()

"""
frames.py -- pull evenly-spaced JPEG frames out of a video for the VLM to look at.

V-JEPA 2 ingests raw video; a chat VLM ingests images. This bridges the two: it samples N frames
across a time window and returns them base64-encoded, plus their timestamps.
"""
import base64
import cv2


def probe(path):
    """Return (duration_seconds, fps, frame_count) for a video."""
    cap = cv2.VideoCapture(path)
    fps = cap.get(cv2.CAP_PROP_FPS) or 25.0
    n = cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0
    cap.release()
    return (n / fps if fps else 0.0), fps, int(n)


def sample_frames(path, n=8, t_start=0.0, t_end=None, max_width=640, quality=70):
    """Grab n frames evenly spaced in [t_start, t_end]. Returns list of (timestamp, base64_jpeg)."""
    cap = cv2.VideoCapture(path)
    fps = cap.get(cv2.CAP_PROP_FPS) or 25.0
    total = cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0
    dur = total / fps if fps else 0.0
    if t_end is None or t_end <= 0:
        t_end = dur
    t_end = min(t_end, dur) if dur else t_end

    out = []
    span = max(t_end - t_start, 0.0)
    for i in range(n):
        t = t_start + (span * (i + 0.5) / n)  # center of each window
        cap.set(cv2.CAP_PROP_POS_MSEC, t * 1000.0)
        ok, frame = cap.read()
        if not ok or frame is None:
            continue
        h, w = frame.shape[:2]
        if w > max_width:
            scale = max_width / w
            frame = cv2.resize(frame, (max_width, int(h * scale)))
        ok, buf = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, quality])
        if ok:
            out.append((round(t, 2), base64.b64encode(buf.tobytes()).decode()))
    cap.release()
    return out

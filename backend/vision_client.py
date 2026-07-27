"""
vision_client.py -- the perception layer: watches the kitchen camera and reads off what the cook
is doing as a `(verb, noun, confidence)` triple.

    VlmPerception -- extracts real frames from the video and asks a vision-language model (via
                     OpenRouter) to recognize, per time-window, which of the recipe's candidate
                     actions is happening -> a real (verb, noun, confidence) triple.

Returns a list of "segments":
    {"t_start": float, "t_end": float, "predicted_verb": str, "predicted_noun": str, "confidence": float}

current_step_idx (where the recipe expects the cook to be) is NOT decided here -- server.py tracks it
across the timeline, so the perception layer stays stateless and swappable.
"""
import json

import openrouter
import frames


# ------------------------------------------------------------------ VLM perception (real frames)
class VlmPerception:
    """Uses a vision-language model as the action recognizer. Genuinely looks at video frames."""

    name = "vlm"

    def __init__(self, model=None):
        self.model = model or openrouter.VLM_MODEL

    def predict(self, video_path, recipe, duration, t_start=0.0, t_end=None, n_segments=8):
        candidates = [f'{s["key_action"]["verb"]} {s["key_action"]["noun"]}' for s in recipe["steps"]]
        fr = frames.sample_frames(video_path, n=n_segments, t_start=t_start, t_end=t_end)
        if not fr:
            raise RuntimeError("could not read frames from video")
        timestamps = [t for t, _ in fr]
        images = [b for _, b in fr]

        prompt = (
            "You are V-JEPA 2, a video action-recognition model watching a FIRST-PERSON cooking video.\n"
            f"You are given {len(images)} frames in time order (frame 1 earliest). The cook is making "
            f"'{recipe['title']}'.\n"
            "For EACH frame, output the single cooking action happening, chosen from this candidate list "
            "(or \"none\" if no candidate clearly applies):\n"
            + "\n".join(f"  - {c}" for c in candidates) + "\n\n"
            "Return STRICT JSON: a list of one object per frame, in order:\n"
            '[{"verb": "<verb>", "noun": "<noun>", "confidence": 0.0-1.0}, ...]\n'
            "Use the EXACT verb and noun from a candidate (split on the space). If none applies, "
            'use {"verb":"none","noun":"none","confidence":0.3}. confidence = how sure you are the '
            "action is visible. Output ONLY the JSON array."
        )
        raw = openrouter.chat([openrouter.vision_message(prompt, images)],
                              model=self.model, max_tokens=800)
        preds = self._parse(raw, len(images))

        segments = []
        # build windows from the sampled timestamps
        for i, (t, pred) in enumerate(zip(timestamps, preds)):
            t0 = t_start if i == 0 else round((timestamps[i - 1] + t) / 2, 2)
            t1 = (t_end or duration) if i == len(timestamps) - 1 else round((t + timestamps[i + 1]) / 2, 2)
            segments.append({
                "t_start": round(float(t0), 2),
                "t_end": round(float(t1), 2),
                "predicted_verb": str(pred.get("verb", "none")).strip().lower(),
                "predicted_noun": str(pred.get("noun", "none")).strip().lower(),
                "confidence": round(float(pred.get("confidence", 0.3)), 2),
            })
        return segments

    @staticmethod
    def _parse(raw, n):
        s = raw.strip().replace("```json", "").replace("```", "").strip()
        try:
            arr = json.loads(s)
        except json.JSONDecodeError:
            import re
            m = re.search(r"\[[\s\S]*\]", s)
            arr = json.loads(m.group(0)) if m else []
        if not isinstance(arr, list):
            arr = []
        # pad/trim to n
        while len(arr) < n:
            arr.append({"verb": "none", "noun": "none", "confidence": 0.3})
        return arr[:n]

    def classify_pov(self, video_path, n=4):
        """Ask the VLM whether the footage is first-person/egocentric cooking. Returns a dict."""
        fr = frames.sample_frames(video_path, n=n)
        prompt = (
            "Classify this kitchen footage for a hands-free cooking assistant. Answer STRICT JSON: "
            '{"first_person": true/false, "cooking": true/false, "reason": "<=8 words"}. '
            "first_person = egocentric/POV: camera at the cook's eye level, hands enter from the bottom, "
            "no face of the cook, looking down at the work surface. Overhead/tripod/talking-to-camera "
            "shots are NOT first_person."
        )
        raw = openrouter.chat([openrouter.vision_message(prompt, [b for _, b in fr])],
                              model=self.model, max_tokens=120)
        s = raw.strip().replace("```json", "").replace("```", "").strip()
        try:
            return json.loads(s)
        except json.JSONDecodeError:
            return {"first_person": None, "cooking": None, "reason": raw[:60]}

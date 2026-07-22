"""
vjepa_client.py -- pluggable stand-in for V-JEPA 2, the copilot's load-bearing video world model.

V-JEPA 2 watches the kitchen camera and predicts the cook's action as a `(verb, noun, confidence)`
triple. It is off-the-shelf, GPU-hungry, and cannot run in this build environment, so this module
exposes one small interface with interchangeable backends:

    VlmVJepa  -- DEFAULT when OPENROUTER_API_KEY is set. Extracts real frames from the POV video and
                 asks a vision-language model (via OpenRouter) to recognize, per time-window, which of
                 the recipe's candidate actions is happening -> a real (verb, noun, confidence) triple.
                 A chat VLM standing in for V-JEPA 2: same output contract, no GPU or weights needed.
    MockVJepa -- deterministic, no network. Synthesizes a plausible triple sequence by walking the
                 recipe's key-actions. Used for the scenario simulator and as an automatic fallback.

Both return a list of "segments":
    {"t_start": float, "t_end": float, "predicted_verb": str, "predicted_noun": str, "confidence": float}

current_step_idx (where the recipe expects the cook to be) is NOT decided here -- server.py tracks it
across the timeline so the same triples work regardless of which backend produced them.
"""
import os
import json
import random

import openrouter
import frames


# ------------------------------------------------------------------ interface
class VJepaClient:
    name = "base"

    def predict(self, video_path, recipe, duration, t_start=0.0, t_end=None, n_segments=8,
                scenario="on_track", seed=0):
        raise NotImplementedError


# ------------------------------------------------------------------ VLM backend (real frames)
class VlmVJepa(VJepaClient):
    """Uses a vision-language model as the action recognizer. Genuinely looks at video frames."""

    name = "vlm"

    def __init__(self, model=None):
        self.model = model or openrouter.VLM_MODEL

    def predict(self, video_path, recipe, duration, t_start=0.0, t_end=None, n_segments=8,
                scenario="on_track", seed=0):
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


# ------------------------------------------------------------------ mock backend (no network)
class MockVJepa(VJepaClient):
    """Deterministic GPU-free stand-in. Synthesizes a triple sequence from the recipe's key-actions.

    scenario:
        on_track      -- performs each step in order (mostly silent / confirm alerts)
        skip_critical -- omits the first critical step (server's tracker then fires the WARN)
        random        -- occasional low-confidence / mismatched predictions
    """

    name = "mock"

    def predict(self, video_path, recipe, duration, t_start=0.0, t_end=None, n_segments=8,
                scenario="skip_critical", seed=0):
        rng = random.Random(seed)
        steps = recipe["steps"]
        duration = float(duration) if duration else float(len(steps) * 6)

        if scenario == "skip_critical":
            seq = self._skip_critical(steps, rng)
        elif scenario == "random":
            seq = self._random(steps, rng)
        else:
            seq = self._on_track(steps, rng)

        seg_len = duration / len(seq)
        return [{
            "t_start": round(i * seg_len, 2),
            "t_end": round((i + 1) * seg_len, 2),
            "predicted_verb": v,
            "predicted_noun": nn,
            "confidence": round(c, 2),
        } for i, (v, nn, c) in enumerate(seq)]

    def _on_track(self, steps, rng):
        return [(s["key_action"]["verb"], s["key_action"]["noun"], rng.uniform(0.80, 0.93)) for s in steps]

    def _skip_critical(self, steps, rng):
        crit = next((s for s in steps if s["critical"] and s["idx"] < len(steps)), None)
        c = crit["idx"] if crit else None
        seq = []
        for s in steps:
            if c is not None and s["idx"] == c:
                continue  # cook skips the critical step
            ka = s["key_action"]
            seq.append((ka["verb"], ka["noun"], rng.uniform(0.80, 0.90)))
        return seq

    def _random(self, steps, rng):
        seq = []
        for s in steps:
            ka = s["key_action"]
            if rng.random() < 0.25:
                seq.append((ka["verb"], "something", rng.uniform(0.20, 0.45)))
            else:
                seq.append((ka["verb"], ka["noun"], rng.uniform(0.55, 0.9)))
        return seq


# ------------------------------------------------------------------ factory
def get_vjepa_client(source="auto"):
    """source: 'vlm' | 'mock' | 'auto' (vlm if OPENROUTER_API_KEY present, else mock)."""
    if source == "mock":
        return MockVJepa()
    if source == "vlm":
        return VlmVJepa()
    return VlmVJepa() if os.environ.get("OPENROUTER_API_KEY", "").strip() else MockVJepa()

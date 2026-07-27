"""
server.py -- FastAPI backend for the SideChef Cooking Copilot.

Pipeline per request:
    kitchen video (from the library)
      -> perception layer (VLM)       ..... (verb, noun, confidence) triples per time-window
      -> progress tracker             ..... where the recipe expects the cook to be (current_step_idx)
      -> guidance layer (LLM)         ..... one-sentence spoken cue (warn/nudge/confirm/silent/refuse)

Run:  uvicorn server:app --reload --port 8000   (from the backend/ directory)
"""
import os
import sys
import json
from typing import Optional
from concurrent.futures import ThreadPoolExecutor

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

import openrouter
import frames
from vision_client import VlmPerception
from alert_llm import get_alert_model

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src"))
from model_reference import _match_step  # noqa: E402

openrouter.load_dotenv()

VIDEO_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "videos")
CORPUS = json.load(open(os.path.join(ROOT, "recipes", "recipe_corpus.json")))["recipes"]

app = FastAPI(title="SideChef Cooking Copilot API")
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])

# serve the POV videos (StaticFiles supports HTTP range requests, needed for <video> seeking)
if os.path.isdir(VIDEO_DIR):
    app.mount("/videos", StaticFiles(directory=VIDEO_DIR), name="videos")

_DURATION_CACHE = {}


def _duration(video):
    path = os.path.join(VIDEO_DIR, video)
    if video not in _DURATION_CACHE:
        _DURATION_CACHE[video] = round(frames.probe(path)[0], 1) if os.path.exists(path) else 0.0
    return _DURATION_CACHE[video]


def _recipe_public(rid, r):
    return {
        "recipe_id": rid,
        "title": r["title"],
        "cuisine": r.get("cuisine"),
        "video": r.get("pov_video"),
        "steps": [{"step_id": s["step_id"], "idx": s["idx"], "text": s["text"],
                   "critical": s["critical"], "key_action": s["key_action"]} for s in r["steps"]],
    }


# ------------------------------------------------------------------ read endpoints
@app.get("/api/health")
def health():
    return {
        "ok": True,
        "vlm_ready": bool(os.environ.get("OPENROUTER_API_KEY", "").strip()),
        "vlm_model": openrouter.VLM_MODEL,
        "llm_model": openrouter.LLM_MODEL,
    }


@app.get("/api/recipes")
def recipes():
    return {"recipes": [_recipe_public(rid, r) for rid, r in CORPUS.items()]}


@app.get("/api/library")
def library():
    """Recipes that have a first-person POV video attached -- the 'video database'."""
    items = []
    for rid, r in CORPUS.items():
        vid = r.get("pov_video")
        if not vid:
            continue
        items.append({
            "recipe_id": rid,
            "title": r["title"],
            "cuisine": r.get("cuisine"),
            "video": vid,
            "video_url": f"/videos/{vid}",
            "duration": _duration(vid),
        })
    return {"library": items}


@app.get("/api/pov")
def pov(recipe_id: str):
    """Use the VLM to confirm the recipe's video is genuine first-person footage."""
    r = CORPUS.get(recipe_id)
    if not r or not r.get("pov_video"):
        raise HTTPException(404, "no video for that recipe")
    path = os.path.join(VIDEO_DIR, r["pov_video"])
    return VlmPerception().classify_pov(path)


# ------------------------------------------------------------------ analyze endpoint
class AnalyzeReq(BaseModel):
    recipe_id: str
    alert_backend: str = "openrouter"  # 'openrouter' | 'reference'
    version: str = "v0.3"
    n_segments: int = 6
    t_start: float = 0.0
    t_end: Optional[float] = None


# A prediction below this is a guess, not evidence -- it must not rewrite the cook's progress.
TRACK_MIN_CONF = 0.50


def _track_current_step(recipe, segments):
    """Assign each segment the step the recipe EXPECTS the cook on.

    Progress is derived from `done` -- the furthest step actually OBSERVED -- rather than by
    bumping a pointer on every match. Cooking steps span many segments (grilling takes minutes),
    so seeing the same step again means the cook is STILL ON IT, not that they fell behind. The
    old "cur = matched.idx + 1 on every match" rule made every later correct reading look like
    the cook had gone backwards, which is what drove the false-alarm warns.

    Returns list of (current_step_idx, matched_step_id_or_None).
    """
    n = len(recipe["steps"])
    done = 0          # furthest step index we have credible evidence the cook reached
    out = []
    for seg in segments:
        step = _match_step(recipe, seg["predicted_verb"], seg["predicted_noun"])
        expected = min(done + 1, n)
        if step is None or float(seg["confidence"]) < TRACK_MIN_CONF:
            # unrecognized or low-confidence: carries no evidence, so progress is unchanged
            out.append((expected, step["step_id"] if step else None))
            continue
        idx = step["idx"]
        # ahead of where we expect -> they skipped [expected, idx-1]; report from `expected` so the
        # judge can name the skipped step. Otherwise they are on `idx` (still on it, or back on it).
        out.append((expected if idx > expected else idx, step["step_id"]))
        done = max(done, idx)
    return out


def _suppress_repeats(segments, alerts):
    """Speak a cue once, then go quiet until something actually changes.

    Grilling chicken spans many segments, so the judge legitimately returns the same CONFIRM over
    and over. Saying it every time is nagging, which is the one thing a hands-free copilot must not
    do. A cue is a repeat when the action, the decision AND the cited step all match the last thing
    we actually said out loud -- intervening SILENT segments don't reset it, because from the
    cook's side nothing was said in between.

    Mutates `alerts` in place: a suppressed cue becomes silent, and records what it was via
    `suppressed_from` so the UI can show why it went quiet.
    """
    last_spoken = None
    for seg, a in zip(segments, alerts):
        if a.get("alert_type") == "silent":
            continue
        key = (a.get("alert_type"), a.get("referenced_step"),
               seg["predicted_verb"], seg["predicted_noun"])
        if key == last_spoken:
            a["suppressed_from"] = a["alert_type"]
            a["alert_type"] = "silent"
            a["message"] = ""
        else:
            last_spoken = key


@app.post("/api/analyze")
def analyze(req: AnalyzeReq):
    recipe = CORPUS.get(req.recipe_id)
    if not recipe:
        raise HTTPException(404, "unknown recipe_id")
    video = recipe.get("pov_video")
    duration = _duration(video) if video else 0.0

    # 1) perception layer -> triples
    if not video:
        raise HTTPException(404, "that recipe has no video attached")
    client = VlmPerception()
    try:
        segments = client.predict(os.path.join(VIDEO_DIR, video), recipe, duration,
                                  t_start=req.t_start, t_end=req.t_end,
                                  n_segments=req.n_segments)
    except Exception as e:
        # surface the real failure -- never substitute fabricated triples for real perception
        raise HTTPException(502, f"perception layer failed: {e}")
    vision_backend = client.name

    # 2) progress tracker (pure, sequential) -> current_step_idx per segment
    tracked = _track_current_step(recipe, segments)

    # 3) LLM alert layer -- independent per segment, so run them in parallel
    alert_model = get_alert_model(req.alert_backend, req.version)

    def alert_for(i):
        cur, _ = tracked[i]
        seg = segments[i]
        tick = {
            "id": f"{req.recipe_id}-seg{i}",
            "recipe_id": req.recipe_id,
            "current_step_idx": cur,
            "predicted_verb": seg["predicted_verb"],
            "predicted_noun": seg["predicted_noun"],
            "confidence": seg["confidence"],
            "user_utterance": "",
        }
        return alert_model(tick, recipe)

    with ThreadPoolExecutor(max_workers=min(6, len(segments) or 1)) as ex:
        alerts = list(ex.map(alert_for, range(len(segments))))

    # 4) repeat suppression -- say it once, then stay out of the way
    _suppress_repeats(segments, alerts)

    timeline = []
    for i, seg in enumerate(segments):
        cur, matched = tracked[i]
        a = alerts[i]
        timeline.append({
            "t_start": seg["t_start"],
            "t_end": seg["t_end"],
            "triple": {"verb": seg["predicted_verb"], "noun": seg["predicted_noun"],
                       "confidence": seg["confidence"]},
            "current_step_idx": cur,
            "matched_step_id": matched,
            "alert": {
                "alert_type": a.get("alert_type"),
                "message": a.get("message"),
                "referenced_step": a.get("referenced_step"),
                "confidence_band": a.get("confidence_band"),
                "refusal_reason": a.get("refusal_reason"),
                "suppressed_from": a.get("suppressed_from"),
            },
        })

    return {
        "recipe": _recipe_public(req.recipe_id, recipe),
        "video_url": f"/videos/{video}" if video else None,
        "duration": duration,
        "vision_backend": vision_backend,
        "alert_backend": req.alert_backend,
        # the model ids actually used this run; llm_model is None when the rule-based layer ran
        "vlm_model": client.model,
        "llm_model": getattr(alert_model, "model", None),
        "prompt_version": req.version,
        "timeline": timeline,
    }


# serve the built frontend if present (production single-serve)
_DIST = os.path.join(ROOT, "frontend", "dist")
if os.path.isdir(_DIST):
    app.mount("/", StaticFiles(directory=_DIST, html=True), name="app")

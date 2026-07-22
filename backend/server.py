"""
server.py -- FastAPI backend for the SideChef Cooking Copilot.

Pipeline per request:
    POV video (from the library)
      -> V-JEPA stand-in (VLM or mock)  ..... (verb, noun, confidence) triples per time-window
      -> progress tracker              ..... where the recipe expects the cook to be (current_step_idx)
      -> LLM alert layer (OpenRouter)  ..... one-sentence spoken guidance (warn/nudge/confirm/silent/refuse)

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
from vjepa_client import get_vjepa_client, VlmVJepa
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
    return VlmVJepa().classify_pov(path)


# ------------------------------------------------------------------ analyze endpoint
class AnalyzeReq(BaseModel):
    recipe_id: str
    source: str = "auto"          # 'vlm' | 'mock' | 'auto'
    scenario: str = "on_track"    # mock only
    alert_backend: str = "openrouter"  # 'openrouter' | 'reference'
    version: str = "v0.3"
    n_segments: int = 6
    t_start: float = 0.0
    t_end: Optional[float] = None


def _track_current_step(recipe, segments):
    """Assign each segment the step the recipe EXPECTS the cook on, advancing as actions complete.
    Returns list of (current_step_idx, matched_step_id_or_None)."""
    steps = recipe["steps"]
    n = len(steps)
    cur = 1
    out = []
    for seg in segments:
        step = _match_step(recipe, seg["predicted_verb"], seg["predicted_noun"])
        out.append((cur, step["step_id"] if step else None))
        if step and step["idx"] >= cur:
            cur = min(n + 1, step["idx"] + 1)   # cook completed this step; expect the next one
    return out


@app.post("/api/analyze")
def analyze(req: AnalyzeReq):
    recipe = CORPUS.get(req.recipe_id)
    if not recipe:
        raise HTTPException(404, "unknown recipe_id")
    video = recipe.get("pov_video")
    duration = _duration(video) if video else 0.0

    # 1) V-JEPA stand-in -> triples
    try:
        client = get_vjepa_client(req.source)
        video_path = os.path.join(VIDEO_DIR, video) if video else None
        segments = client.predict(video_path, recipe, duration,
                                  t_start=req.t_start, t_end=req.t_end,
                                  n_segments=req.n_segments, scenario=req.scenario)
    except Exception as e:
        # graceful fallback to the deterministic mock so the app never dead-ends
        client = get_vjepa_client("mock")
        segments = client.predict(video_path, recipe, duration,
                                  n_segments=req.n_segments, scenario=req.scenario or "on_track")
        vjepa_backend = f"mock (fallback: {e})"
    else:
        vjepa_backend = client.name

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
            },
        })

    return {
        "recipe": _recipe_public(req.recipe_id, recipe),
        "video_url": f"/videos/{video}" if video else None,
        "duration": duration,
        "vjepa_backend": vjepa_backend,
        "alert_backend": req.alert_backend,
        "timeline": timeline,
    }


# serve the built frontend if present (production single-serve)
_DIST = os.path.join(ROOT, "frontend", "dist")
if os.path.isdir(_DIST):
    app.mount("/", StaticFiles(directory=_DIST, html=True), name="app")

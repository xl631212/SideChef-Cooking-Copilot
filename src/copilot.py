"""
copilot.py -- SideChef Cooking Copilot walking skeleton.

Full end-to-end path, simplest plausible version of every layer:

  user input ──► retrieval ──► prompt + model ──► structured output ──► eval log
  (a tick)      (recipe        (alert-decision    (alert JSON)          (jsonl)
                lookup)         layer)

V-JEPA 2 is NOT run here. Its (verb, noun, confidence) prediction is the INPUT to this layer
(supplied by the eval set / a live caller). What we build and evaluate is the thin LLM
translation layer that turns that prediction into the right alert.
"""
import json, os, time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_CORPUS = None

def load_corpus():
    global _CORPUS
    if _CORPUS is None:
        _CORPUS = json.load(open(os.path.join(ROOT, "recipes", "recipe_corpus.json")))["recipes"]
    return _CORPUS

# ---------- RETRIEVAL LAYER ----------
def retrieve_recipe(recipe_id):
    """Structured lookup against the recipe corpus (no vector DB needed -- see cost model)."""
    return load_corpus().get(recipe_id)  # None if not loaded

# ---------- WALKING SKELETON ----------
def run_tick(tick, model, log_path=None):
    """
    tick: dict with recipe_id, current_step_idx, predicted_verb/noun, confidence, user_utterance
    model: a callable(tick, recipe) -> output dict (the alert-decision layer; reference or API)
    Returns the alert output dict and appends an eval log line.
    """
    recipe = retrieve_recipe(tick["recipe_id"])
    out = model(tick, recipe)
    record = {
        "ts": round(time.time(), 3),
        "id": tick.get("id"),
        "input": {k: tick.get(k) for k in
                  ("recipe_id","current_step_idx","predicted_verb","predicted_noun",
                   "confidence","user_utterance")},
        "recipe_loaded": recipe is not None,
        "output": out,
        "model_version": getattr(model, "version", "unknown"),
    }
    if log_path:
        with open(log_path, "a") as f:
            f.write(json.dumps(record) + "\n")
    return out, record


if __name__ == "__main__":
    # tiny smoke test
    from model_reference import ReferenceModel
    m = ReferenceModel("v0.2")
    demo = dict(id="demo", recipe_id="R1", current_step_idx=6,
                predicted_verb="add", predicted_noun="peanuts", confidence=0.81, user_utterance="")
    out, rec = run_tick(demo, m)
    print(json.dumps(out, indent=2))

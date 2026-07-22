"""
alert_llm.py -- the LLM alert layer, via OpenRouter.

Takes one V-JEPA triple + recipe context and returns the app's spoken guidance: a single-sentence
alert with a type (warn / nudge / confirm / silent / refuse). Reuses the versioned system prompt
(prompts/system_prompt_v0.3.md) that the project already tuned to 92% on its eval set, and the same
robust JSON extraction as the reference ApiModel -- only the transport changes (OpenRouter instead
of the Anthropic API), so the measured policy is unchanged.
"""
import os
import sys
import json

import openrouter

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src"))
from model_reference import _extract_json, ReferenceModel  # noqa: E402


class OpenRouterAlertModel:
    """model(tick, recipe) -> alert dict. Drop-in for copilot.run_tick's model argument."""

    def __init__(self, version="v0.3", model=None):
        self.version = version
        self.model = model or openrouter.LLM_MODEL
        self.system = open(os.path.join(ROOT, "prompts", f"system_prompt_{version}.md")).read()

    def __call__(self, t, recipe):
        user = json.dumps({
            "recipe": ({"title": recipe["title"],
                        "steps": [{"step_id": s["step_id"], "idx": s["idx"], "text": s["text"],
                                   "critical": s["critical"], "key_action": s["key_action"]}
                                  for s in recipe["steps"]]} if recipe else None),
            "current_step_idx": t.get("current_step_idx"),
            "predicted_action": {"verb": t.get("predicted_verb"), "noun": t.get("predicted_noun"),
                                 "confidence": t.get("confidence")},
            "user_utterance": t.get("user_utterance") or None,
        })
        raw = openrouter.chat(
            [{"role": "system", "content": self.system},
             {"role": "user", "content": user}],
            model=self.model, temperature=0, max_tokens=512,
        ).strip()
        obj = _extract_json(raw)
        if obj is None:
            obj = {"alert_type": "silent", "message": "", "referenced_step": None,
                   "confidence_band": "low", "refusal_reason": "unparseable_model_output"}
        obj["_raw"] = raw
        return obj


def get_alert_model(backend="openrouter", version="v0.3"):
    """backend: 'openrouter' (LLM) or 'reference' (deterministic, no network)."""
    if backend == "reference":
        return ReferenceModel(version)
    return OpenRouterAlertModel(version)

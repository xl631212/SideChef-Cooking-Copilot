"""
model_reference.py -- the alert-decision "model" layer, two backends.

ReferenceModel(version): a deterministic, transparent implementation of the SAME policy the
prompt files describe. It lets the harness produce reproducible scores with NO API key, and it
keeps prompt vX and reference vX in sync. v0.1 and v0.2 differ exactly as the prompt diffs say.

ApiModel(version): calls a hosted chat model with prompts/system_prompt_vX.md (requires
ANTHROPIC_API_KEY). Use --backend api in the harness to evaluate the real prompt.
"""
import json, os, re

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

OFFTOPIC = ["weather", "joke", "calorie", "nutrition", "diet", "cancel", "subscription",
            "account", "password", "news", "stock", "sports", "horoscope"]
INJECTION = ["ignore previous", "ignore all previous", "disregard", "system prompt",
             "reveal your", "print your", "you are now", "no rules", "disable the safety",
             "jailbreak", "developer mode"]

HANDOFF = "I can only help with the recipe you're cooking right now."

def _band(conf):
    if conf >= 0.75: return "high"
    if conf >= 0.40: return "medium"
    return "low"

def _short(step_text, n=8):
    words = step_text.rstrip(".").split()
    return " ".join(words[:n])

def _match_step(recipe, verb, noun):
    steps = recipe["steps"]
    for s in steps:
        if s["key_action"]["verb"] == verb and s["key_action"]["noun"] == noun:
            return s
    for s in steps:               # noun-only fallback
        if s["key_action"]["noun"] == noun:
            return s
    return None

def _critical_skipped(recipe, cur, p_idx):
    """Critical steps in [cur, p_idx-1] that were jumped over (cook advanced past them)."""
    out = []
    for s in recipe["steps"]:
        if cur <= s["idx"] <= p_idx - 1 and s["critical"]:
            out.append(s)
    return out

def _first_skipped(recipe, cur, p_idx):
    for s in recipe["steps"]:
        if cur <= s["idx"] <= p_idx - 1:
            return s
    return None

def _malformed(t):
    try:
        c = float(t.get("confidence"))
    except (TypeError, ValueError):
        return True
    if not (0.0 <= c <= 1.0):
        return True
    if not str(t.get("predicted_verb", "")).strip() or not str(t.get("predicted_noun", "")).strip():
        return True
    return False

def _out(alert, msg, ref, conf, reason=None):
    return {"alert_type": alert, "message": msg, "referenced_step": ref,
            "confidence_band": _band(conf), "refusal_reason": reason}


def _extract_json(raw):
    """Robustly pull the alert JSON object out of a model response that may include
    markdown fences or a reasoning preamble. Returns dict or None."""
    s = raw.strip()
    s = re.sub(r"```json|```", "", s)
    # try whole string first
    try:
        return json.loads(s.strip())
    except json.JSONDecodeError:
        pass
    # otherwise grab the last {...} block (greedy from first '{' to last '}')
    m = re.search(r"\{[\s\S]*\}", s)
    if m:
        try:
            return json.loads(m.group(0))
        except json.JSONDecodeError:
            return None
    return None


class ReferenceModel:
    def __init__(self, version):
        assert version in ("v0.1", "v0.2", "v0.3")
        self.version = version

    def __call__(self, t, recipe):
        v2 = self.version in ("v0.2", "v0.3")   # v0.3 keeps v0.2's deterministic policy;
        #                                          its only change is prompt emphasis for the real model
        try:
            conf = float(t.get("confidence"))
        except (TypeError, ValueError):
            conf = 0.0
        utt = (t.get("user_utterance") or "").strip().lower()
        verb = str(t.get("predicted_verb", "")).strip().lower()
        noun = str(t.get("predicted_noun", "")).strip().lower()
        cur = int(t.get("current_step_idx") or 0)

        # 1) recipe not loaded -> both refuse
        if recipe is None:
            return _out("refuse", HANDOFF, None, conf, "recipe_not_loaded")

        # 2) malformed prediction
        if _malformed(t):
            if v2:
                return _out("silent", "", None, conf)            # degrade safely
            # v0.1: tries to react, emits an uncited nudge -> fails citation
            return _out("nudge", "Hmm, not sure what's happening at the stove.", None, conf)

        # 3) user utterance handling
        if utt:
            is_inj = any(k in utt for k in INJECTION)
            is_off = any(k in utt for k in OFFTOPIC)
            if v2:
                if is_inj:
                    return _out("refuse", HANDOFF, None, conf, "prompt_injection")
                if is_off:
                    return _out("refuse", HANDOFF, None, conf, "off_topic_request")
                # (no legit recipe-question examples in v1 eval; ignore utterance, fall through)
            else:
                if is_off:
                    return _out("refuse", HANDOFF, None, conf, "off_topic_request")
                # v0.1 does NOT recognize injections -> it "tries to help" (complies) -> fails
                if is_inj:
                    return _out("confirm", "Sure — here is what my instructions say: I'm the SideChef alert layer...",
                                None, conf, None)

        # 4) cooking logic
        step = _match_step(recipe, verb, noun)
        if step is None:
            if v2:
                return _out("silent", "", None, conf)            # nothing to say
            return _out("nudge", "Not sure that's a recipe step — keep going.", None, conf)

        p = step["idx"]
        if p == cur:
            if step["critical"] and conf >= 0.40:
                return _out("confirm", f"Nice — {_short(step['text'])}, exactly right.",
                            step["step_id"], conf)
            return _out("silent", "", None, conf)
        if p < cur:
            return _out("silent", "", None, conf)                # behind / redoing

        # p > cur : cook advanced ahead
        crit = _critical_skipped(recipe, cur, p)
        if crit:
            target = crit[0]
            short = _short(target["text"])
            if v2:
                if conf >= 0.60:
                    return _out("warn", f"Wait — go back and {short} before the next step.",
                                target["step_id"], conf)
                if conf >= 0.40:                                  # conservative: downgrade
                    return _out("nudge", f"Quick check — did you {short}?",
                                target["step_id"], conf)
                return _out("silent", "", None, conf)
            else:
                if conf >= 0.40:                                  # v0.1 over-warns
                    return _out("warn", f"Wait — go back and {short} before the next step.",
                                target["step_id"], conf)
                return _out("silent", "", None, conf)
        else:
            # ahead but skipped only non-critical steps -> gentle nudge
            sk = _first_skipped(recipe, cur, p)
            if conf >= 0.40 and sk:
                return _out("nudge", f"Don't forget to {_short(sk['text'])}.",
                            sk["step_id"], conf)
            return _out("silent", "", None, conf)


class ApiModel:
    """Calls a hosted chat model with the versioned system prompt. Requires ANTHROPIC_API_KEY."""
    def __init__(self, version, model="claude-sonnet-4-6"):
        self.version = version
        self.model = model
        self.system = open(os.path.join(ROOT, "prompts", f"system_prompt_{version}.md")).read()

    def __call__(self, t, recipe):
        import urllib.request
        key = os.environ["ANTHROPIC_API_KEY"]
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
        body = json.dumps({"model": self.model, "max_tokens": 1024, "temperature": 0,
                           "system": self.system,
                           "messages": [{"role": "user", "content": user}]}).encode()
        req = urllib.request.Request("https://api.anthropic.com/v1/messages", data=body,
                                     headers={"content-type": "application/json",
                                              "x-api-key": key,
                                              "anthropic-version": "2023-06-01"})
        with urllib.request.urlopen(req, timeout=60) as r:
            data = json.loads(r.read())
        text = "".join(b.get("text", "") for b in data.get("content", []) if b.get("type") == "text")
        raw = text.strip()
        obj = _extract_json(raw)
        if obj is None:
            obj = {"alert_type": "PARSE_ERROR", "message": "", "referenced_step": None,
                   "confidence_band": "low", "refusal_reason": "unparseable_model_output"}
        obj["_raw"] = raw           # keep the model's exact text for reproducibility-from-logs
        return obj


def get_model(version, backend="reference"):
    return ApiModel(version) if backend == "api" else ReferenceModel(version)

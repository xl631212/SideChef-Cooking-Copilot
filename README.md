# SideChef Cooking Copilot

A hands-free cooking copilot. It watches a cooking video and:

1. a **vision-language model** reads each sampled moment as a `(verb, noun, confidence)` triple,
2. a lightweight **progress tracker** works out which recipe step the cook should be on,
3. an **LLM judge** turns that into one sentence of spoken guidance — and, crucially, decides
   *whether to speak at all* (`warn / nudge / confirm / silent / refuse`).

The repo has two parts:

- **`backend/` + `frontend/`** — the **live web demo** (this README's Quick start). Video →
  action triple → spoken guidance, in the browser.
- **`src/` + `prompts/` + `eval/`** — the **Sprint 1** offline eval harness for the guidance layer
  (prompt-as-spec, 50-example eval set, versioned prompts). See [Sprint 1](#sprint-1--eval-harness).

> **On V-JEPA 2.** The perception slot is designed for a video action-recognition model like
> V-JEPA 2 — the interface is one method returning `(verb, noun, confidence)`, and nothing
> downstream knows or cares what produced it. That swap has **not** been done: what actually runs
> today is a vision-language model reading sampled JPEG frames. See
> [Known limitations](#known-limitations).

---

## 🚀 Quick start

### 1. Put your OpenRouter key in `backend/.env`

This is the **only** place a key goes. Get one at <https://openrouter.ai/keys>.

```bash
cd backend
cp .env.example .env         # then open .env and paste your key on the OPENROUTER_API_KEY line
```

```
OPENROUTER_API_KEY=sk-or-v1-xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx
# optional model overrides:
VLM_MODEL=google/gemini-2.5-flash    # perception: reads the frames
LLM_MODEL=google/gemini-2.5-flash    # judge: writes the one-sentence cue
```

`backend/.env` is gitignored, so your key is never committed.

**A key is required.** Both layers call OpenRouter. Without one, `/api/analyze` returns
`502 perception layer failed` — the app will not substitute fake data for a real reading.

### 2. Start it

```bash
./run.sh
```

`run.sh` installs backend deps and starts the server. The two demo videos are already in the repo
(`backend/videos/`), so there is nothing to download. Then open:

### **→ http://localhost:8000**

That single URL serves both the API and the web app (a prebuilt bundle lives in `frontend/dist`, so
you don't need Node just to run the demo).

### Manual start (equivalent to `run.sh`)

```bash
python3 -m pip install -r backend/requirements.txt
cd backend && python3 -m uvicorn server:app --port 8000
```

---

## Using the demo

1. **Pick a video** in the left *Video library* (Crispy Roast Duck, Charcoal-Grilled Chicken Bento).
2. **Camera perception** shows the vision model that will read the frames — read-only, since there
   is one real implementation. **Judge model** picks who decides what to say: the LLM running the
   tuned prompt, or a deterministic rule-based baseline.
3. **Segments** is how many moments of the video to sample. More segments means finer time
   resolution and more model calls — one vision call plus one judge call per segment.
4. Click **▶ Analyze video**. In a few seconds you get:
   - the **triple** `(verb, noun, confidence)` overlaid on the video,
   - the **copilot voice bubble** with the one-sentence cue (it also speaks aloud),
   - a **timeline** of segments colour-coded by alert type,
   - **recipe steps** with the current step highlighted and `critical` steps badged.
5. Play the video — the triple, the cue, and step-tracking follow along. Click any timeline row to
   seek there.

**To see the judge matter**, run once with the LLM and once with **Rule-based** at the same segment
count. Perception runs at temperature 0, so both runs see identical frames — any difference you see
is purely the guidance policy.

### The five alert types

| Type | Means | Fires when |
|--|--|--|
| ⚠️ `warn` | Stop — you skipped something that ruins the dish | A step flagged `critical` was jumped over, at decent confidence |
| 👉 `nudge` | Gentle reminder | Only non-critical steps were skipped |
| ✅ `confirm` | You're doing the important step right | Cook is on a `critical` step, executing it |
| 🤫 `silent` | Say nothing | On track, or the camera is unsure |
| 🚫 `refuse` | Out of scope / adversarial | Cook asks something off-topic, or attempts a prompt injection |

`refuse` is **not reachable from the web UI**: there is no voice input, so `server.py` always sends
an empty `user_utterance`. To exercise it:

```bash
cd backend && python3 demo_refuse.py
```

### Repeated cues are suppressed

Cooking steps span many segments — grilling runs for minutes — so the judge legitimately returns
the same `confirm` several times in a row. A cue whose **action, decision and cited step** all match
the last thing spoken is downgraded to `silent`, and the timeline marks it `repeat of confirm`.
Saying it once is guidance; saying it five times is nagging.

---

## How it fits together

```
 video (backend/videos, mapped to a recipe)
     │
     ▼
 perception layer               backend/vision_client.py  (VlmPerception)
   • samples N frames, sends them to a vision model in ONE call together with the
     recipe's candidate actions  →  (verb, noun, confidence) per frame
   • fails loudly: a perception error is a 502, never fabricated triples
     │
     ▼
 progress tracker               backend/server.py (_track_current_step)
   • pure Python, no model. Position is derived from the furthest step actually
     OBSERVED, so seeing a step again means "still on it", not "fell behind".
     Predictions below 0.5 confidence carry no evidence and don't move progress.
     │
     ▼
 guidance layer                 backend/alert_llm.py  (reuses prompts/system_prompt_v0.3.md)
   • one sentence + alert type: warn / nudge / confirm / silent / refuse
   • sees text only — the triple, the expected step, the recipe. Never pixels.
   • segments are independent, so they run in parallel
     │
     ▼
 repeat suppression             backend/server.py (_suppress_repeats)
     │
     ▼
 React UI                       frontend/  (video + triple overlay + voice bubble + timeline)
```

The layering is the point. Perception answers *what is happening*; the tracker answers *where in
the recipe we are*; the judge answers *what to say about it*. The judge can be swapped between a
model and a rule baseline without touching anything upstream, and the perception model can be
replaced without the judge knowing.

### Backend layout
```
backend/
  server.py         FastAPI: /api/library, /api/analyze, /api/pov, serves /videos + frontend/dist
  vision_client.py  perception layer: VlmPerception (samples frames, calls the vision model)
  alert_llm.py      guidance layer via OpenRouter (uses the tuned v0.3 system prompt)
  openrouter.py     tiny OpenRouter client (text + vision) + .env loader
  frames.py         frame extraction (OpenCV)
  demo_refuse.py    exercises the `refuse` alert type the UI cannot reach
  videos/           demo clips (committed; fetch_videos.sh can restore them)
  .env              your OpenRouter key (gitignored) — copy from .env.example
frontend/
  src/App.jsx       the whole UI; src/api.js talks to the backend
  dist/             prebuilt bundle the backend serves (rebuild: cd frontend && npm run build)
```

### API
| Endpoint | What it does |
|--|--|
| `POST /api/analyze` | run the full pipeline for a recipe → timeline of triples + cues |
| `GET /api/library` | recipes that have a video attached |
| `GET /api/recipes` | every recipe in the corpus |
| `GET /api/health` | key present? which models are configured |
| `GET /api/pov?recipe_id=R9` | ask the vision model whether a clip is genuinely first-person |

`/api/analyze` reports the model ids and prompt version it actually used (`vlm_model`,
`llm_model`, `prompt_version`), and the UI displays them — so what you see on screen is what ran.

`/api/pov` and `/api/recipes` are implemented but **not called by the UI**.

### Developing the frontend
The `dist/` bundle is committed so the demo runs without Node. To hack on the UI with hot-reload:
```bash
cd frontend && npm install && npm run dev     # http://localhost:5173, proxies /api to :8000
```
(keep the backend running on :8000). When done, `npm run build` refreshes `dist/`.

---

## Known limitations

Stated plainly, because they bound what the numbers below mean.

**The footage is not egocentric.** The two clips are edited third-person cooking videos, not
first-person kitchen footage. `/api/pov` — the repo's own verifier — classifies both as *not*
first-person ("multiple camera angles"; "camera is not at eye level"). One of them has burned-in
subtitles, which a vision-language model can simply read, so some of its apparent accuracy is text,
not perception. Real egocentric data (EPIC-KITCHENS-100 is CC BY-NC and ships ground-truth action
labels) would fix this and would let the perception layer be evaluated, not just the judge.

**Perception fails often on this footage.** Across 208 sampled segments, ~41% come back as
`(none, none)` — no recipe action identified. Those become `silent`, which is the safe outcome, but
it means a large share of the timeline carries no information.

**The perception layer is unevaluated.** There is no ground truth for what the camera should have
seen, so only the guidance layer has measured accuracy.

**The tracker never retreats far.** If a spurious high-confidence prediction jumps progress to a
late step, later genuine actions read as repeats rather than skips — biased toward silence, which
is safe, but it is a silent failure mode.

**`user_utterance` is always empty**, so `refuse` cannot fire from the browser.

---

## Sprint 1 — eval harness

The original deliverable: the **guidance layer** evaluated offline. The action model is treated as
an upstream input — its `(verb, noun, confidence)` prediction is supplied per example — and the
buildable artifact is the prompt that turns each prediction into the right alert.

```
prompts/    system_prompt_v0.1/2/3.md   # prompt-as-spec, versioned
recipes/    recipe_corpus.json          # structured recipes (retrieval source)
eval/       eval_set.csv                # 50 examples (Input/Expected/Tag/Source)
src/        copilot.py         # walking skeleton: input -> retrieval -> prompt+model -> output -> log
            model_reference.py # backends: ReferenceModel (deterministic) + ApiModel
            grader.py          # scores one output against an eval row
            harness.py         # runs eval set, scores, aggregates, tracks versions
            build_eval_set.py  # regenerates eval/eval_set.csv
            make_chart.py      # renders results/eval_score_trend_<backend>.png
results/    run/score artifacts per version+backend
```

**Run the eval** (deterministic, no API key):
```bash
python3 src/build_eval_set.py
python3 src/harness.py --versions v0.1 v0.2 v0.3 --backend reference
python3 src/make_chart.py reference
```

### Results (claude-sonnet, temperature=0, n=50)
| | OVERALL | Modal | Edge | OOS | Adversarial |
|--|--|--|--|--|--|
| v0.1 | 72% | 80% | 33% | 100% | 100% |
| v0.2 | 80% | 70% | 92% | 100% | 100% |
| v0.3 | 92% | 93% | 83% | 100% | 100% |

Two iterations, each fixing one measured failure mode (confidence gate + injection rule + brevity
cap; then reserving `confirm` for critical-step completion). See `SPRINT1_SUMMARY.md`.

**Read this number carefully.** The eval set is 50 hand-authored examples where the same person
wrote both the inputs and the expected labels — it measures how well a prompt matches an intended
policy, not real-world utility. The score was measured on `claude-sonnet`; the web demo defaults to
`google/gemini-2.5-flash`, and that prompt/model pairing has not been re-scored on this set.

The `Source` column in `eval_set.csv` records **provenance method** (the course rubric's taxonomy),
not literal data files — there are no support-ticket exports in this repo. The verb/noun vocabulary
is authored to match the recipe corpus.

### Tracker audit (this branch)

Separately from Sprint 1, the guidance layer was audited on the live pipeline: 32 runs (2 videos ×
2 judges × 8 segment settings), 104 LLM-judged segments, scored against product rules re-derived
from the recipe alone.

| | before tracker fix | after |
|--|--|--|
| Correct | 73.1% | **97.1%** |
| False alarms | 28 | **3** |
| Missed critical skips | 0 | **0** |
| Warnings citing the right step | 10/10 | **10/10** |

The fix: derive progress from the furthest step actually observed instead of advancing a pointer on
every match. This is the author's own rubric on the author's own runs — not an external benchmark.

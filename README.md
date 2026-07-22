# SideChef Cooking Copilot

A hands-free cooking copilot. It watches a **first-person (POV) cooking video**, and:

1. a **V-JEPA 2** action model recognizes what the cook is doing as a `(verb, noun, confidence)` triple,
2. a lightweight **progress tracker** figures out which recipe step the cook should be on,
3. an **LLM** turns that into one sentence of spoken guidance — and, crucially, decides *whether to
   speak at all* (`warn / nudge / confirm / silent / refuse`).

The repo has two parts:

- **`backend/` + `frontend/`** — the **live web demo** (this README's Quick start). Real POV video →
  V-JEPA 2 triple → LLM guidance, in the browser.
- **`src/` + `prompts/` + `eval/`** — the **Sprint 1** offline eval harness for the LLM alert layer
  (prompt-as-spec, 50-example eval set, versioned prompts). See [Sprint 1](#sprint-1--eval-harness) below.

---

## 🚀 Quick start (the web demo)

### 1. Put your OpenRouter key in `backend/.env`

This is the **only** place a key goes. Get one at <https://openrouter.ai/keys>.

```bash
cd backend
cp .env.example .env         # then open .env and paste your key on the OPENROUTER_API_KEY line
```

`backend/.env` looks like this (it is gitignored, so your key is never committed):

```
OPENROUTER_API_KEY=sk-or-v1-xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx
# optional model overrides:
VLM_MODEL=google/gemini-2.5-flash    # the vision model standing in for V-JEPA 2
LLM_MODEL=google/gemini-2.5-flash    # the alert brain that writes the guidance sentence
```

### 2. Start it

```bash
./run.sh
```

`run.sh` installs backend deps and starts the server. The two POV demo videos are already included
in the repo (`backend/videos/`), so there's nothing to download. Then open:

### **→ http://localhost:8000**

That single URL serves both the API and the web app (a prebuilt bundle lives in `frontend/dist`, so
you don't need Node just to run the demo).

> Without a key, the app still runs using the **Simulated** action model + rule-based alerts — but
> V-JEPA 2 (real vision) and the LLM guidance need the key.

### Manual start (equivalent to `run.sh`)

```bash
python3 -m pip install -r backend/requirements.txt
cd backend && python3 -m uvicorn server:app --port 8000
# videos are already in backend/videos/; run videos/fetch_videos.sh only if you need to restore them
```

---

## Using the demo

1. **Pick a video** in the left *Video library* — both are verified first-person POV clips
   (Crispy Roast Duck, Charcoal-Grilled Chicken Bento).
2. **Action model** = `V-JEPA 2` (looks at real frames), **Alert brain** = `LLM (OpenRouter)`.
3. Click **▶ Analyze video**. In a few seconds you get:
   - the **V-JEPA 2 triple** `(verb, noun, confidence)` overlaid on the video,
   - the **copilot voice bubble** with the one-sentence guidance (it also speaks aloud),
   - a **timeline** of segments color-coded by alert type,
   - **recipe steps** with the current step highlighted.
4. Play the video — the triple, guidance, and step-tracking follow along. Click any timeline row to seek.

Switch **Action model → Simulated** and **Scenario → “Skips a critical step”** to force a dramatic
⚠️ WARN that cites the skipped critical step (useful when you want to see every alert type).

---

## How it fits together

```
 POV video (backend/videos, mapped to a recipe)
     │
     ▼
 V-JEPA 2 action model            backend/vjepa_client.py
   • VlmVJepa  — extracts real frames, asks a vision model (OpenRouter) to pick the
                 recipe's action per time-window  → (verb, noun, confidence)
   • MockVJepa — deterministic scripted triples (Simulated mode / offline fallback)
   • RealVJepa — adapter for a real hosted V-JEPA 2 endpoint (set VJEPA_URL)
     │
     ▼
 progress tracker                 backend/server.py (_track_current_step)
   • follows the cook through the recipe → current_step_idx per segment
     │
     ▼
 LLM alert layer                  backend/alert_llm.py  (reuses prompts/system_prompt_v0.3.md)
   • one sentence + alert type: warn / nudge / confirm / silent / refuse
     │
     ▼
 React UI                         frontend/  (video + triple overlay + voice bubble + timeline)
```

The V-JEPA role is **pluggable**: the default `VlmVJepa` uses a vision-language model as a GPU-free
stand-in for V-JEPA 2, but exporting `VJEPA_URL` swaps in a real V-JEPA 2 server with no other changes.
A VLM is also used to **verify** each library clip is genuinely first-person (`GET /api/pov`).

### Backend layout
```
backend/
  server.py         FastAPI: /api/library, /api/analyze, /api/pov, serves /videos + frontend/dist
  vjepa_client.py   V-JEPA 2 stand-in: VlmVJepa (vision) | MockVJepa | RealVJepa
  alert_llm.py      LLM alert layer via OpenRouter (uses the tuned v0.3 system prompt)
  openrouter.py     tiny OpenRouter client (text + vision) + .env loader
  frames.py         frame extraction (OpenCV)
  videos/           POV demo clips (committed; fetch_videos.sh can restore them)
  .env              your OpenRouter key (gitignored) — copy from .env.example
frontend/
  src/App.jsx       the whole UI; src/api.js talks to the backend
  dist/             prebuilt bundle the backend serves (rebuild: cd frontend && npm run build)
```

### API
| Endpoint | What it does |
|--|--|
| `GET /api/library` | POV videos in the library (each mapped to a recipe) |
| `GET /api/analyze` (POST) | run the full pipeline for a recipe → timeline of triples + alerts |
| `GET /api/pov?recipe_id=R9` | VLM check that the clip is genuine first-person footage |
| `GET /api/health` | key present? which models are configured |

### Developing the frontend
The `dist/` bundle is committed so the demo runs without Node. To hack on the UI with hot-reload:
```bash
cd frontend && npm install && npm run dev     # http://localhost:5173, proxies /api to :8000
```
(keep the backend running on :8000). When done, `npm run build` refreshes `dist/`.

---

## Sprint 1 — eval harness

The original deliverable: the thin **LLM alert-decision layer** evaluated offline. V-JEPA 2 is treated
as an upstream input — its `(verb, noun, confidence)` prediction is supplied per example — and the
buildable/evaluable artifact is the prompt that turns each prediction into the right alert.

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

Two iterations, each fixing one measured failure mode (confidence gate + injection rule + brevity cap;
then reserving `confirm` for critical-step completion). See `SPRINT1_SUMMARY.md`.

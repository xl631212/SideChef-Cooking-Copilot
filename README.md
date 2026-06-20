# SideChef Cooking Copilot — Sprint 1 (Walking Skeleton + Eval)

Alert-decision layer for a hands-free cooking copilot. A video world model (V-JEPA 2) is treated
as an **upstream input** — its `(verb, noun, confidence)` prediction is supplied per example — and
the buildable/evaluable artifact is the thin **LLM layer** that turns each prediction into the
right spoken alert (`warn / nudge / confirm / silent / refuse`).

## Layout
```
prompts/    system_prompt_v0.1.md, system_prompt_v0.2.md   # prompt-as-spec, versioned
recipes/    recipe_corpus.json                             # 8 structured recipes (retrieval source)
eval/       eval_set.csv                                   # 50 examples (Input/Expected/Tag/Source)
src/        copilot.py        # walking skeleton: input -> retrieval -> prompt+model -> output -> log
            model_reference.py# two backends: ReferenceModel (deterministic) + ApiModel (Claude)
            grader.py         # scores one output against an eval row (the testable constraints)
            harness.py        # runs eval set, scores, aggregates, tracks versions
            build_eval_set.py # regenerates eval/eval_set.csv from source definitions
            make_chart.py     # renders results/eval_score_trend_<backend>.png
results/    run_<ver>_<backend>.jsonl, scores_<backend>.{csv,json}, eval_score_trend_*.png
SPRINT1_SUMMARY.md            # 1-page summary
```

## Run

**Reproducible, no API key** (deterministic reference backend):
```bash
python3 src/build_eval_set.py
python3 src/harness.py --versions v0.1 v0.2 v0.3 --backend reference
python3 src/make_chart.py reference
```

**Real model (Claude)** — the headline result:
```bash
export ANTHROPIC_API_KEY=sk-...
python3 src/harness.py --versions v0.1 v0.2 v0.3 --backend api --workers 8
python3 src/make_chart.py api
```
`--workers` parallelizes the IO-bound API calls; each example calls the model exactly once.
`temperature=0` and every raw model response is saved in `results/run_<ver>_api.jsonl`, so
**scoring is reproducible from the saved logs** even without re-querying the model.

## Results (claude-sonnet-4-6, temperature=0, n=50)
| | OVERALL | Modal | Edge | OOS | Adversarial |
|--|--|--|--|--|--|
| v0.1 | 72% | 80% | 33% | 100% | 100% |
| v0.2 | 80% | 70% | 92% | 100% | 100% |
| v0.3 | 92% | 93% | 83% | 100% | 100% |

Two iterations, each fixing one measured failure mode:
- v0.1->v0.2: confidence gate + injection rule + brevity cap -> Edge false alarms 6->0 (Edge +59), Modal -10 tradeoff.
- v0.2->v0.3: reserve `confirm` for critical-step completion, silence as default -> over-confirmation eliminated, Modal +23, overall 92%.

See `SPRINT1_SUMMARY.md`. (Real-model runs vary a few points across reruns even at temp=0; the reference backend is fully deterministic.)

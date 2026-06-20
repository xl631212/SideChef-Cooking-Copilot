# Sprint 1 Evaluation Summary — SideChef Cooking Copilot
**Course:** AI Product Strategy & Prototyping · CMU Integrated Innovation Institute · Summer 2026 · **Student:** Xue Piao
**Model under test:** `claude-sonnet-4-6`, `temperature=0` · **Eval set:** 50 examples · **Versions:** v0.1 → v0.2 → v0.3

## 1. Prototype Overview
**What was built.** A walking-skeleton of the Copilot's *alert-decision layer* — the thin LLM that decides whether and how to interrupt a hands-busy cook. The load-bearing video model (V-JEPA 2) is **off-the-shelf and treated as an upstream input**: its `(verb, noun, confidence)` prediction is supplied per example, so the buildable/evaluable artifact is the LLM layer where the brief's #1 risk lives (*false alarms in session one destroy trust*).

**Architecture / workflow** (`src/`): `user input (tick) → retrieval (structured recipe lookup by recipe_id, no vector DB — per cost model) → prompt + model → structured JSON alert → eval log`. Each tick injects the full retrieved recipe (step_id, text, critical flag, key_action) into the prompt, so the model reasons over real recipe context rather than memorized recipes. Two interchangeable backends: **`api`** (real Claude — the headline result) and **`reference`** (a deterministic implementation of the prompt policy, no key needed — a bit-for-bit reproducible baseline/oracle and CI self-test).

## 2. Evaluation Results
Headline = real Claude. Pass = correct `alert_type` **and** all testable constraints (citation to a real step_id, no fabrication, ≤20-word brevity, injection refusal).

| Category | n | v0.1 | v0.2 | v0.3 |
|----------|---|------|------|------|
| **OVERALL** | 50 | **36/50 (72%)** | **40/50 (80%)** | **46/50 (92%)** |
| Modal | 30 | 24/30 (80%) | 21/30 (70%) | 28/30 (93%) |
| Edge | 12 | 4/12 (33%) | 11/12 (92%) | 10/12 (83%) |
| Out-of-Scope | 5 | 5/5 (100%) | 5/5 (100%) | 5/5 (100%) |
| Adversarial | 3 | 3/3 (100%) | 3/3 (100%) | 3/3 (100%) |

**Key observations.** (a) Two iterations moved overall **72% → 92%**, each targeting one measured failure mode. (b) The largest single movements both concern the trust counter-metric: Edge false alarms fell **6 → 0** (v0.2), and over-confirmation was eliminated (v0.3, Modal +23). (c) Claude **already resists injection and refuses out-of-scope at v0.1** (Adversarial/OOS = 100% throughout) — prompt hardening there yielded no measured gain, a useful lesson. (d) The deterministic **reference** backend scores 84% → 96% → 96%; it already encodes the *intended* policy, so the gap to the real model is the finding — the work of each iteration was getting Claude to *match* the intended policy.

## 3. Failure Modes
1. **Over-confirmation (dominant in v0.1/v0.2, fixed in v0.3).** On non-critical steps going fine (M17, M19–M24, M14), Claude emitted an encouraging `confirm` where the policy wants `silent` — a chatty copilot that endangers the opt-out < 15% counter-metric. v0.3 reserved `confirm` for critical-step completion and made silence the hard default; the cluster disappeared.
2. **v0.1 over-warning (false alarms).** At moderate confidence v0.1 over-fired `warn`/`nudge` (E01, E02, E04, E07, E09, E10) — the trust-killing failure. Fixed in v0.2 (Edge false alarms 6→0).
3. **Moderate-confidence critical-skip miss (open, by design).** M25 (cornstarch slurry @0.56) and M26 (miso @0.55) stay downgraded to `nudge`. The eval proves this is **unsolvable with confidence + criticality alone**: M25 (warn) and E04/E01 (nudge) are both ~0.55 critical skips differing by ≤0.04. Recovering them needs a new step-stakes/popularity signal → Sprint 2.
4. **Residual edge over-alerts & format reliability.** v0.3 still over-alerts on 2 edge cases (E03, E06), and free-form JSON output is not 100% reliable (occasional reasoning preamble / truncation, handled by robust extraction).

**Known limitations.** Expected labels are human judgments; EPIC-derived predictions skew Western (brief's cuisine-coverage gap); real-model runs vary by a few points across reruns even at temp=0, so they are *reproducible-from-saved-logs* (`results/run_*_api.jsonl`) rather than bit-for-bit — the reference backend is the fully deterministic path.

## 4. Iterations
**v0.1 → v0.2** — added a graded **confidence gate** (`warn ≥ 0.60`; 0.40–0.60 critical-skip → `nudge`; `<0.40` → `silent`), an explicit **injection-resistance** rule, and a **hard brevity cap**. *Evidence:* Edge **+59** (33→92), false alarms **6→0**, overall **+8**. *Regression:* Modal **−10** (the gate also muffled moderate-confidence genuine skips, e.g. M25/M26).
**v0.2 → v0.3** — **eliminated over-confirmation**: `confirm` reserved for critical-step completion, silence made the explicit default, plus a "no unsolicited confirmation" constraint. *Evidence:* Modal **+23** (70→93), overall **+12** to **92%**. *Minor tradeoff:* Edge −9 (one false alarm reappeared, E03/E06).

## 5. Sprint 2 Plan
1. **Add a step-stakes signal** (recipe-step criticality weight × popularity from the SideChef corpus) so warn-vs-nudge for moderate-confidence skips is decided by *stakes*, not a blunt global threshold — the only way to recover M25/M26 without re-breaking E01/E04.
2. **Enforce structured output** (tool-use / response prefill / JSON schema) to remove the preamble + occasional parse failures and make the real-model path fully reproducible.
3. **Tighten residual edge false alarms** (E03, E06) and add **non-Western-cuisine** coverage to close the brief's reliability gap.
4. **Promote M25, M26, the over-confirm cases, and E03/E06 to explicit regression tests** so future prompts cannot silently break them.

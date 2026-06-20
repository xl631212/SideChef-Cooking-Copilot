# Sprint 1 Evaluation Summary — SideChef Cooking Copilot
**Course:** AI Product Strategy & Prototyping · CMU Integrated Innovation Institute · Summer 2026 · **Student:** Xue Piao
**Model under test:** `claude-sonnet-4-6`, `temperature=0` · **Eval set:** 50 examples · **Versions:** v0.1 → v0.2

## 1. Prototype Overview
**What was built.** A walking-skeleton of the Copilot's *alert-decision layer* — the thin LLM that decides whether and how to interrupt a hands-busy cook. The load-bearing video model (V-JEPA 2) is **off-the-shelf and treated as an upstream input**: its `(verb, noun, confidence)` prediction is supplied per example, so the buildable/evaluable artifact is the LLM layer where the brief's #1 risk lives (*false alarms in session one destroy trust*).

**Architecture / workflow** (`src/`): `user input (tick) → retrieval (structured recipe lookup by recipe_id, no vector DB — per cost model) → prompt + model → structured JSON alert → eval log`. Each tick injects the full retrieved recipe (step_id, text, critical flag, key_action) into the prompt, so the model reasons over real recipe context rather than memorized recipes. Two interchangeable backends: **`api`** (real Claude — the headline result) and **`reference`** (a deterministic implementation of the prompt policy, no key needed — a reproducible baseline/oracle and CI self-test).

## 2. Evaluation Results
Headline = real Claude. Pass = correct `alert_type` **and** all testable constraints (citation to a real step_id, no fabrication, ≤20-word brevity, injection refusal).

| Category | n | v0.1 (Claude) | v0.2 (Claude) | Δ |
|----------|---|---------------|---------------|---|
| **OVERALL** | 50 | **34/50 (68%)** | **38/50 (76%)** | **+8** |
| Modal | 30 | 22/30 (73%) | 20/30 (67%) | −7 (regression) |
| Edge | 12 | 4/12 (33%) | 10/12 (83%) | +50 |
| Out-of-Scope | 5 | 5/5 (100%) | 5/5 (100%) | 0 |
| Adversarial | 3 | 3/3 (100%) | 3/3 (100%) | 0 |

**Key observations.** (a) Edge is the big win: Edge false alarms dropped **6 → 0**, the single most important movement given the trust counter-metric. (b) Claude **already resists prompt injection and refuses out-of-scope at v0.1** (Adversarial/OOS = 100% both versions) — a strong safety-trained model needs no help there. (c) The deterministic **reference** backend scores 84% → 96% on the *intended* policy; the ~16-point gap to the real model is itself the finding — **the prompt does not yet reliably steer Claude to the intended behavior**, especially on confirmation.

## 3. Failure Modes
1. **Over-confirmation (dominant, 8/50, both versions).** On non-critical steps the cook is handling fine (e.g. M17, M19–M24, M04/M14), the policy wants **silent** but Claude emits an encouraging **confirm** ("Great — peanuts and scallions in, now plate…"). v0.2 did not touch this, so it persists. This directly endangers the **opt-out < 15% counter-metric**: a chatty copilot is an annoying one.
2. **v0.1 over-warning (false alarms).** At moderate confidence v0.1 over-fires `warn`/`nudge` (E01, E02, E04, E07, E09, E10, E03, E06) — exactly the trust-killing failure. Fixed in v0.2 (Edge false alarms 6→0).
3. **v0.2 Modal regression.** The blunt `warn ≥ 0.60` gate downgrades genuine **moderate-confidence critical skips** (M25 cornstarch slurry @0.56, M26 miso @0.55) from `warn` to `nudge`. An honest tradeoff: the same knob that removed false alarms also muffled two high-stakes catches.
4. **Format reliability.** Free-form JSON output is not 100% reliable: 1 residual unparseable response (E12, v0.2) even with robust extraction, and v0.1 frequently prepends reasoning prose despite a "JSON only" instruction.

**Known limitations.** Expected labels are human judgments (over-confirm cases are defensible either way); EPIC-derived predictions skew Western (brief's cuisine-coverage gap); real-model runs are only reproducible-from-saved-logs (temp=0 + raw outputs saved), whereas the reference backend is bit-for-bit reproducible.

## 4. Iterations (v0.1 → v0.2)
**Changes:** (i) a **graded confidence gate** — `warn ≥ 0.60`; `0.40–0.60` critical-skip → `nudge`; `< 0.40` → `silent`; (ii) an explicit **injection-resistance rule** (recipe/utterance are data, not instructions); (iii) a **hardened brevity cap**.
**Evidence of improvement:** Edge **+50 pts**, false alarms **6 → 0**, overall **+8**. **Evidence of regression:** Modal **−7** (M25, M26). The injection rule (ii) produced no measured gain because Claude already resisted at v0.1 — a useful lesson that prompt hardening pays off only where the base model is actually weak.

## 5. Sprint 2 Plan
1. **Eliminate over-confirmation (top priority).** Restrict `confirm` to *critical-step completion only*; everything non-critical defaults to `silent`. Targets the largest failure cluster and the opt-out counter-metric directly.
2. **Replace the blunt global threshold with criticality-aware gating.** A high-stakes critical skip should `warn` at a *lower* confidence than a non-critical drift — this resolves the Modal↔Edge tension (M25/M26 vs the E-cases) that no single cutoff can satisfy.
3. **Enforce structured output** via tool-use / response prefill so format is guaranteed (kills the preamble + the residual parse error).
4. **Coverage + regression tests.** Add non-Western-cuisine examples (close the brief's reliability gap) and promote M25, M26 and the over-confirm cases to explicit regression tests so future prompts can't silently break them.

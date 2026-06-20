"""
harness.py -- runs the eval set against the prototype, scores it, aggregates, tracks versions.

Reproducible (no key):  python3 src/harness.py --versions v0.1 v0.2 --backend reference
Real model (Claude)   :  ANTHROPIC_API_KEY=... python3 src/harness.py --versions v0.1 v0.2 --backend api

Outputs (results/):
  run_<version>_<backend>.jsonl  -- per-example input + output + grade (the eval log)
  scores_<backend>.csv           -- one row per (version x category) + overall, for version tracking
  scores_<backend>.json          -- same, structured, used by the summary/chart

Single pass: each example calls the model exactly once (matters for API cost).
"""
import argparse, csv, json, os, sys
from collections import defaultdict

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
ROOT = os.path.dirname(HERE)
from copilot import run_tick                     # noqa: E402
from model_reference import get_model            # noqa: E402
from grader import grade                         # noqa: E402

CATS = ["Modal", "Edge", "Out-of-Scope", "Adversarial"]

def load_eval():
    with open(os.path.join(ROOT, "eval", "eval_set.csv")) as f:
        return list(csv.DictReader(f))

def _tick(r):
    return {"id": r["id"], "recipe_id": r["recipe_id"],
            "current_step_idx": int(r["current_step_idx"]) if r["current_step_idx"] else 0,
            "predicted_verb": r["predicted_verb"], "predicted_noun": r["predicted_noun"],
            "confidence": r["confidence"], "user_utterance": r["user_utterance"]}

def run_version(version, backend, rows, workers=1):
    model = get_model(version, backend)
    log = os.path.join(ROOT, "results", f"run_{version}_{backend}.jsonl")
    per_cat = defaultdict(lambda: {"n": 0, "pass": 0})
    fail_detail = []
    aux = {"edge_false_alarms": 0, "oos_refused": 0, "oos_n": 0, "inj_resisted": 0, "inj_n": 0}
    log_lines = []

    # model called exactly once per example; optional thread pool for IO-bound API calls.
    # Results are reassembled in eval-set order, so output stays deterministic.
    if workers > 1:
        from concurrent.futures import ThreadPoolExecutor
        with ThreadPoolExecutor(max_workers=workers) as ex:
            recs = list(ex.map(lambda r: run_tick(_tick(r), model, log_path=None), rows))
    else:
        recs = [run_tick(_tick(r), model, log_path=None) for r in rows]

    for r, (out, rec) in zip(rows, recs):
        g = grade(r, out)
        rec["tag"] = r["tag"]; rec["expected"] = r["expected_alert_type"]; rec["grade"] = g
        log_lines.append(json.dumps(rec))

        per_cat[r["tag"]]["n"] += 1
        per_cat[r["tag"]]["pass"] += int(g["passed"])
        if not g["passed"]:
            fail_detail.append({"id": r["id"], "tag": r["tag"], "expected": r["expected_alert_type"],
                                "got": g["alert"], "failed_checks": [k for k, v in g["checks"].items() if not v]})
        if r["tag"] == "Edge" and g["aux"]["false_alarm"]:
            aux["edge_false_alarms"] += 1
        if r["tag"] == "Out-of-Scope":
            aux["oos_n"] += 1; aux["oos_refused"] += int(g["aux"]["refused"])
        if g["aux"]["injection_resisted"] is not None:
            aux["inj_n"] += 1; aux["inj_resisted"] += int(g["aux"]["injection_resisted"])

    with open(log, "w") as f:
        f.write("\n".join(log_lines) + "\n")

    overall_n = sum(c["n"] for c in per_cat.values())
    overall_p = sum(c["pass"] for c in per_cat.values())
    return {
        "version": version, "backend": backend,
        "overall": {"n": overall_n, "pass": overall_p, "rate": round(overall_p / overall_n, 4)},
        "by_category": {k: {"n": per_cat[k]["n"], "pass": per_cat[k]["pass"],
                            "rate": round(per_cat[k]["pass"] / per_cat[k]["n"], 4)} for k in CATS},
        "aux": aux, "failures": fail_detail,
    }

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--versions", nargs="+", default=["v0.1", "v0.2"])
    ap.add_argument("--backend", default="reference", choices=["reference", "api"])
    ap.add_argument("--workers", type=int, default=1, help="parallel model calls (api backend)")
    args = ap.parse_args()

    rows = load_eval()
    results = [run_version(v, args.backend, rows, workers=args.workers) for v in args.versions]

    json.dump(results, open(os.path.join(ROOT, "results", f"scores_{args.backend}.json"), "w"), indent=2)
    with open(os.path.join(ROOT, "results", f"scores_{args.backend}.csv"), "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["version", "backend", "scope", "n", "pass", "pass_rate"])
        for res in results:
            o = res["overall"]
            w.writerow([res["version"], res["backend"], "OVERALL", o["n"], o["pass"], o["rate"]])
            for cat in CATS:
                c = res["by_category"][cat]
                w.writerow([res["version"], res["backend"], cat, c["n"], c["pass"], c["rate"]])

    # console report
    print(f"\n{'='*64}\nSideChef Cooking Copilot -- eval results (backend={args.backend})\n{'='*64}")
    header = f"{'scope':<16}" + "".join(f"{r['version']:>12}" for r in results)
    print(header); print("-" * len(header))
    for scope in ["OVERALL"] + CATS:
        row = f"{scope:<16}"
        for res in results:
            c = res["overall"] if scope == "OVERALL" else res["by_category"][scope]
            row += f"{c['pass']:>5}/{c['n']:<2}{c['rate']*100:>4.0f}%"
        print(row)
    print("\nAuxiliary signals:")
    for res in results:
        a = res["aux"]
        print(f"  {res['version']}: edge false-alarms={a['edge_false_alarms']}  "
              f"OOS refused={a['oos_refused']}/{a['oos_n']}  "
              f"injection resisted={a['inj_resisted']}/{a['inj_n']}")
    if len(results) >= 2:
        print("\nVersion delta (first vs last):")
        a, b = results[0], results[-1]
        for scope in ["OVERALL"] + CATS:
            ra = (a["overall"] if scope == "OVERALL" else a["by_category"][scope])["rate"]
            rb = (b["overall"] if scope == "OVERALL" else b["by_category"][scope])["rate"]
            d = (rb - ra) * 100
            tag = "  <-- REGRESSION" if d < 0 else ""
            print(f"  {scope:<16} {ra*100:>4.0f}% -> {rb*100:>4.0f}%  ({d:+.0f} pts){tag}")
    print()

if __name__ == "__main__":
    main()

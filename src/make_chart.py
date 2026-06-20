"""Renders results/eval_score_trend_<backend>.png from results/scores_<backend>.json.
Plots ALL versions present in the scores file. Usage: python3 src/make_chart.py [reference|api]"""
import json, os, sys
import matplotlib; matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

BK = sys.argv[1] if len(sys.argv) > 1 else "api"
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
res = json.load(open(os.path.join(ROOT, "results", f"scores_{BK}.json")))
cats = ["OVERALL", "Modal", "Edge", "Out-of-Scope", "Adversarial"]
def rate(r, c): return (r["overall"] if c == "OVERALL" else r["by_category"][c])["rate"] * 100

INK = "#36454F"
PALETTE = ["#B85042", "#A7BEAE", "#E7B05B", "#6C8EAD"]  # terracotta, sage, ochre, slate
x = np.arange(len(cats)); n = len(res); w = 0.8 / n
fig, ax = plt.subplots(figsize=(10, 5))
for i, r in enumerate(res):
    vals = [rate(r, c) for c in cats]
    off = (i - (n - 1) / 2) * w
    ax.bar(x + off, vals, w, label=r["version"], color=PALETTE[i % len(PALETTE)],
           edgecolor=INK, linewidth=0.5)
    for j, v in enumerate(vals):
        ax.text(j + off, v + 1.2, f"{v:.0f}", ha="center", fontsize=7.5, color=INK)
ax.set_ylabel("Pass rate (%)", color=INK); ax.set_ylim(0, 115)
ax.set_xticks(x); ax.set_xticklabels(cats, color=INK)
backend_label = "real model: Claude" if BK == "api" else "deterministic reference"
ax.set_title(f"SideChef Cooking Copilot — eval pass rate by category ({backend_label}, n=50)",
             color=INK, fontsize=10.5)
ax.legend(frameon=False, ncol=n); ax.spines[["top", "right"]].set_visible(False)
ax.tick_params(colors=INK)
plt.tight_layout()
out = os.path.join(ROOT, "results", f"eval_score_trend_{BK}.png")
plt.savefig(out, dpi=150); print("wrote", out)

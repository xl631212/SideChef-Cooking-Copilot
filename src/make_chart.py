"""Generates results/eval_score_trend_<backend>.png from results/scores_<backend>.json.
Usage: python3 src/make_chart.py [reference|api]   (default: api)"""
import json, os, sys
import matplotlib; matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

BK = sys.argv[1] if len(sys.argv) > 1 else "api"
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
res = json.load(open(os.path.join(ROOT, "results", f"scores_{BK}.json")))
v1, v2 = res[0], res[-1]
cats = ["OVERALL", "Modal", "Edge", "Out-of-Scope", "Adversarial"]
def rate(r, c): return (r["overall"] if c == "OVERALL" else r["by_category"][c])["rate"] * 100
a = [rate(v1, c) for c in cats]; b = [rate(v2, c) for c in cats]

INK, TERRA, SAGE = "#36454F", "#B85042", "#A7BEAE"
x = np.arange(len(cats)); w = 0.38
fig, ax = plt.subplots(figsize=(9, 5))
ax.bar(x - w/2, a, w, label=v1["version"], color=TERRA, edgecolor=INK, linewidth=0.6)
ax.bar(x + w/2, b, w, label=v2["version"], color=SAGE, edgecolor=INK, linewidth=0.6)
for i, (va, vb) in enumerate(zip(a, b)):
    ax.text(i - w/2, va + 1.5, f"{va:.0f}", ha="center", fontsize=9, color=INK)
    ax.text(i + w/2, vb + 1.5, f"{vb:.0f}", ha="center", fontsize=9, color=INK)
mi = cats.index("Modal")
ax.annotate("regression", xy=(mi + w/2, b[mi]), xytext=(mi + 0.05, max(b[mi]-22, 30)),
            fontsize=8.5, color=TERRA, ha="center",
            arrowprops=dict(arrowstyle="->", color=TERRA, lw=1.1))
ei = cats.index("Edge")
ax.annotate("+50 (false alarms 6->0)", xy=(ei + w/2, b[ei]), xytext=(ei, b[ei] + 8),
            fontsize=8, color="#3a6b4f", ha="center")
ax.set_ylabel("Pass rate (%)", color=INK); ax.set_ylim(0, 115)
ax.set_xticks(x); ax.set_xticklabels(cats, color=INK)
backend_label = "real model: Claude" if BK == "api" else "deterministic reference"
ax.set_title(f"SideChef Cooking Copilot — eval pass rate by category ({backend_label}, n=50)",
             color=INK, fontsize=10.5)
ax.legend(frameon=False); ax.spines[["top", "right"]].set_visible(False); ax.tick_params(colors=INK)
plt.tight_layout()
out = os.path.join(ROOT, "results", f"eval_score_trend_{BK}.png")
plt.savefig(out, dpi=150); print("wrote", out)

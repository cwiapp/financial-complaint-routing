"""Build four publication figures from stage-three aggregate results only.

No complaint narrative, identifier, row-level prediction or hash is read here.
Run after ``phase3.py`` has written ``results/summary.json``.
"""

from __future__ import annotations

import argparse
import json
import math
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib import font_manager
import numpy as np


HERE = Path(__file__).resolve().parent
DEFAULT_SUMMARY = HERE / "results" / "summary.json"
MODEL_ORDER = ("naive_bayes", "logistic_regression", "rbf_svc")
MODEL_NAME = {"naive_bayes": "朴素贝叶斯", "logistic_regression": "逻辑回归", "rbf_svc": "RBF 支持向量机"}
MODEL_SHORT = {"naive_bayes": "NB", "logistic_regression": "LR", "rbf_svc": "RBF-SVC"}
CLASS_ORDER = (
    "Debt collection",
    "Checking or savings account",
    "Credit card",
    "Money transfer, virtual currency, or money service",
    "Mortgage",
    "Credit reporting or other personal consumer reports",
)
CLASS_NAME = {
    CLASS_ORDER[0]: "债务催收",
    CLASS_ORDER[1]: "存取款账户",
    CLASS_ORDER[2]: "信用卡",
    CLASS_ORDER[3]: "转账与虚拟货币",
    CLASS_ORDER[4]: "按揭",
    CLASS_ORDER[5]: "征信报告",
}
GROUP_NAME = {
    "length_lt500": "短文本 <500 字符",
    "length_500_1999": "中等长度 500-1999",
    "length_ge2000": "长文本 ≥2000 字符",
    "redacted": "含遮盖标记",
    "not_redacted": "不含遮盖标记",
    "may_1_15": "5 月上半月",
    "may_16_31": "5 月下半月",
}
GROUP_SHORT = {
    "length_lt500": "短",
    "length_500_1999": "中",
    "length_ge2000": "长",
    "redacted": "遮盖",
    "not_redacted": "无遮盖",
    "may_1_15": "上半月",
    "may_16_31": "下半月",
}
CLASS_SHORT = {
    CLASS_ORDER[0]: "催收",
    CLASS_ORDER[1]: "账户",
    CLASS_ORDER[2]: "信用卡",
    CLASS_ORDER[3]: "转账",
    CLASS_ORDER[4]: "按揭",
    CLASS_ORDER[5]: "征信",
}
GREYS = ("#bdbdbd", "#787878", "#303030")
OUTLINE = "#171717"


def configure_style() -> None:
    font = Path(r"C:\Windows\Fonts\msyh.ttc")
    if font.exists():
        font_manager.fontManager.addfont(str(font))
        family = font_manager.FontProperties(fname=str(font)).get_name()
    else:
        family = "DejaVu Sans"
    plt.rcParams.update({
        "font.family": family,
        "font.size": 11,
        "axes.titlesize": 12,
        "axes.labelsize": 11,
        "xtick.labelsize": 10,
        "ytick.labelsize": 10,
        "legend.fontsize": 10,
        "text.color": "black",
        "axes.labelcolor": "black",
        "axes.edgecolor": "black",
        "axes.titlecolor": "black",
        "xtick.color": "black",
        "ytick.color": "black",
        "figure.facecolor": "white",
        "axes.facecolor": "white",
        "savefig.facecolor": "white",
        "svg.fonttype": "none",
    })


def save(fig: plt.Figure, out_dir: Path, name: str) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    fig.savefig(out_dir / f"{name}.png", dpi=200, bbox_inches="tight", pad_inches=0.12)
    fig.savefig(out_dir / f"{name}.svg", bbox_inches="tight", pad_inches=0.12)
    plt.close(fig)


def interval(value) -> tuple[float, float] | None:
    if value is None:
        return None
    if isinstance(value, (list, tuple)) and len(value) == 2:
        return float(value[0]), float(value[1])
    if isinstance(value, dict):
        for lo, hi in (("low", "high"), ("lower", "upper"), ("lo", "hi"), ("2.5%", "97.5%")):
            if lo in value and hi in value:
                return float(value[lo]), float(value[hi])
    raise ValueError(f"Unsupported confidence interval: {value!r}")


def wilson(successes: float, n: int) -> tuple[float, float]:
    if n <= 0:
        return math.nan, math.nan
    z = 1.959963984540054
    p = successes / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return max(0.0, c - h), min(1.0, c + h)


def per_class_recall(metrics: dict, label: str) -> float:
    values = metrics.get("per_class", metrics.get("per_class_recall"))
    if values is None:
        raise KeyError("May model metrics need per_class or per_class_recall")
    if isinstance(values, dict):
        cell = values[label]
        return float(cell["recall"] if isinstance(cell, dict) else cell)
    for cell in values:
        if cell.get("class") == label or cell.get("label") == label:
            return float(cell["recall"])
    raise KeyError(f"Recall absent for {label}")


def figure1_model_f1(summary: dict, out_dir: Path) -> None:
    family_best = summary["family_best"]
    may_models = {m: summary["may_retrospective"]["models"][m]["metrics"] for m in MODEL_ORDER}
    x = np.arange(len(MODEL_ORDER), dtype=float)
    width = 0.34
    val = [float(family_best[m]["macro_f1"]) for m in MODEL_ORDER]
    may = [float(may_models[m]["macro_f1"]) for m in MODEL_ORDER]
    ci = [interval(may_models[m].get("macro_f1_95_bootstrap")) for m in MODEL_ORDER]
    fig, ax = plt.subplots(figsize=(6.6, 3.4), layout="constrained")
    a = ax.bar(x - width / 2, val, width, color="#c8c8c8", edgecolor=OUTLINE,
               linewidth=0.7, label="4 月验证")
    ax.bar(x + width / 2, may, width, color="#626262", edgecolor=OUTLINE,
           linewidth=0.7, hatch="///", label="5 月回顾性复评")
    for i, item in enumerate(ci):
        if item is not None:
            lo, hi = item
            ax.errorbar(x[i] + width / 2, may[i],
                        yerr=[[max(0.0, may[i] - lo)], [max(0.0, hi - may[i])]],
                        fmt="none", ecolor="black", capsize=4, linewidth=1.1)
    ax.bar_label(a, fmt="%.3f", padding=3, fontsize=10)
    for i, value in enumerate(may):
        top = ci[i][1] if ci[i] is not None else value
        ax.text(x[i] + width / 2, top + 0.018, f"{value:.3f}", ha="center", fontsize=10)
    ax.set(ylim=(0, 1.06), ylabel="宏平均 F1", title="三种方法在同一时间划分上的宏平均 F1")
    ax.set_xticks(x, [MODEL_SHORT[m] for m in MODEL_ORDER])
    ax.grid(axis="y", color="#dddddd", linewidth=0.6)
    ax.set_axisbelow(True)
    ax.legend(loc="upper left", frameon=False)
    save(fig, out_dir, "fig1_model_macro_f1")


def figure2_class_recall(summary: dict, out_dir: Path) -> None:
    may_models = {m: summary["may_retrospective"]["models"][m]["metrics"] for m in MODEL_ORDER}
    y = np.arange(len(CLASS_ORDER), dtype=float)
    height = 0.24
    fig, ax = plt.subplots(figsize=(6.6, 3.4), layout="constrained")
    for i, model in enumerate(MODEL_ORDER):
        values = [per_class_recall(may_models[model], label) for label in CLASS_ORDER]
        ax.barh(y + (i - 1) * height, values, height,
                color=GREYS[i], edgecolor=OUTLINE, linewidth=0.5,
                hatch="///" if i == 1 else None, label=MODEL_SHORT[model])
    ax.set_yticks(y, [CLASS_NAME[c] for c in CLASS_ORDER])
    ax.invert_yaxis()
    ax.set(xlim=(0, 1.01), xlabel="召回率", title="5 月回顾性复评：六类产品召回率")
    ax.grid(axis="x", color="#dddddd", linewidth=0.6)
    ax.set_axisbelow(True)
    ax.set_ylim(5.55, -0.8)
    ax.legend(ncol=3, loc="upper right", frameon=False, handlelength=1.3,
              columnspacing=0.9, borderpad=0.2)
    save(fig, out_dir, "fig2_may_class_recall")


def _ablation_values(summary: dict) -> tuple[float, float]:
    item = summary["logistic_ablation"]
    full = summary["family_best"]["logistic_regression"]["macro_f1"]
    unigram = item.get("validation_macro_f1")
    if full is None or unigram is None:
        raise KeyError("logistic_ablation needs full and unigram macro-F1")
    return float(full), float(unigram)


def _learning_points(summary: dict) -> tuple[list[float], list[float]]:
    entries = summary["logistic_learning_curve"]
    if isinstance(entries, dict):
        entries = entries.get("points", entries.get("results", []))
    fractions, scores = [], []
    for item in entries:
        fraction = item.get("fraction", item.get("train_fraction"))
        score = item.get("macro_f1", item.get("validation_macro_f1"))
        if fraction is None or score is None:
            raise KeyError("Learning-curve point needs fraction and macro_f1")
        fractions.append(float(fraction))
        scores.append(float(score))
    return fractions, scores


def figure3_validation_diagnostics(summary: dict, out_dir: Path) -> None:
    full, unigram = _ablation_values(summary)
    fractions, scores = _learning_points(summary)
    robustness = summary["validation_robustness"]
    fig = plt.figure(figsize=(6.6, 3.8))
    grid = fig.add_gridspec(2, 2, left=0.11, right=0.98, bottom=0.16,
                            top=0.92, hspace=0.68, wspace=0.38)
    left = fig.add_subplot(grid[0, 0])
    right = fig.add_subplot(grid[0, 1])
    bottom = fig.add_subplot(grid[1, :])
    bars = left.barh([0, 1], [full, unigram], height=0.5,
                     color=["#5f5f5f", "#bebebe"], edgecolor=OUTLINE, linewidth=0.7)
    left.set_yticks([0, 1], ["1-2 gram", "1 gram"])
    left.invert_yaxis()
    left.set(xlim=(0, 1.02), title="A  LR 词组消融")
    left.set_xticks([0, 0.5, 1])
    for bar, value in zip(bars, (full, unigram)):
        left.text(min(0.98, value + 0.03), bar.get_y() + bar.get_height() / 2,
                  f"{value:.3f}", va="center", fontsize=10)
    right.plot([100 * f for f in fractions], scores, color="#333333", marker="o",
               markersize=5.5, linewidth=1.3)
    right.set(xlim=(20, 105), ylim=(0.0, 1.0), title="B  LR 学习曲线")
    right.set_xticks([25, 50, 100])
    for x, y in zip(fractions, scores):
        right.annotate(f"{y:.2f}", (100 * x, y), textcoords="offset points",
                       xytext=(0, 5), ha="center", fontsize=10)
    y = np.arange(len(MODEL_ORDER))
    clean = [float(robustness[m]["clean_macro_f1"]) for m in MODEL_ORDER]
    perturbed = [float(robustness[m]["perturbed_macro_f1"]) for m in MODEL_ORDER]
    for i, (a, b) in enumerate(zip(clean, perturbed)):
        bottom.plot([a, b], [i, i], color="#8a8a8a", linewidth=1.2)
    bottom.scatter(clean, y, s=45, c="white", edgecolors="black", marker="o", label="原始")
    bottom.scatter(perturbed, y, s=45, c="#333333", edgecolors="black", marker="s", label="删词")
    bottom.set_yticks(y, [MODEL_SHORT[m] for m in MODEL_ORDER])
    bottom.invert_yaxis()
    lower = max(0.0, min(clean + perturbed) - 0.07)
    upper = min(1.0, max(clean + perturbed) + 0.07)
    bottom.set(xlim=(lower, upper), xlabel="宏 F1（局部范围）", title="C  每十词删一词：4 月敏感性")
    bottom.legend(loc="lower left", ncol=2, frameon=False, handlelength=1.0,
                  columnspacing=0.7, borderpad=0.1)
    for ax in (left, right, bottom):
        ax.grid(axis="x", color="#e0e0e0", linewidth=0.6)
        ax.set_axisbelow(True)
    save(fig, out_dir, "fig3_validation_diagnostics")


def _matrix(value) -> tuple[list[str], list[list[int]]]:
    if isinstance(value, list):
        return list(CLASS_ORDER), [[int(x) for x in row] for row in value]
    if all(label in value for label in CLASS_ORDER):
        return list(CLASS_ORDER), [[int(value[true].get(pred, 0)) for pred in CLASS_ORDER]
                                   for true in CLASS_ORDER]
    labels = list(value.get("labels", CLASS_ORDER))
    matrix = value.get("matrix", value.get("counts"))
    if matrix is None:
        raise KeyError("Confusion matrix needs matrix or counts")
    return labels, [[int(x) for x in row] for row in matrix]


def figure4_error_profile(summary: dict, out_dir: Path) -> None:
    may = summary["may_retrospective"]
    selected = summary["selection_basis"]["selected_family"]
    confusion = may.get("selected_confusion_matrix", may["models"][selected]["metrics"].get("confusion_matrix"))
    labels, matrix = _matrix(confusion)
    if len(labels) != 6 or len(matrix) != 6 or any(len(row) != 6 for row in matrix):
        raise ValueError("Expected 6×6 selected-model confusion matrix")
    subgroups = may.get("subgroups_selected", {})
    if not subgroups:
        raise KeyError("May subgroup summary is missing")
    fig, axes = plt.subplots(1, 2, figsize=(6.6, 3.8),
                             gridspec_kw={"width_ratios": [1.15, 0.85]})
    fig.subplots_adjust(left=0.09, right=0.98, top=0.88, bottom=0.26, wspace=0.42)
    ax = axes[0]
    from matplotlib.colors import LinearSegmentedColormap
    cmap = LinearSegmentedColormap.from_list("light-grey", ["#ffffff", "#adadad"])
    ax.imshow(matrix, cmap=cmap, interpolation="nearest", aspect="equal")
    for i in range(6):
        for j in range(6):
            ax.text(j, i, str(matrix[i][j]), ha="center", va="center", color="black", fontsize=10)
    names = [CLASS_SHORT.get(label, label) for label in labels]
    ax.set_xticks(range(6), names, rotation=50, ha="right")
    ax.set_yticks(range(6), names)
    ax.set(xlabel="预测", ylabel="真实", title=f"A  5 月混淆矩阵（{MODEL_SHORT[selected]}）")
    ax.set_xticks(np.arange(-0.5, 6, 1), minor=True)
    ax.set_yticks(np.arange(-0.5, 6, 1), minor=True)
    ax.grid(which="minor", color="white", linewidth=1.3)
    ax.tick_params(which="minor", bottom=False, left=False)
    ax = axes[1]
    ordered = [key for key in GROUP_SHORT if key in subgroups]
    ordered.extend(key for key in subgroups if key not in ordered)
    y = np.arange(len(ordered))
    for i, key in enumerate(ordered):
        item = subgroups[key]
        n = int(item["n"])
        if n >= 30:
            accuracy = float(item["accuracy"])
            lo, hi = wilson(accuracy * n, n)
            ax.errorbar(accuracy, i, xerr=[[accuracy - lo], [hi - accuracy]],
                        fmt="o", color="black", ecolor="#555555", capsize=3)
        else:
            ax.text(0.04, i, "n<30", va="center", fontsize=10, color="black")
    ax.set_yticks(y, [f"{GROUP_SHORT.get(key, key)} ({subgroups[key]['n']})" for key in ordered])
    ax.invert_yaxis()
    ax.set(xlim=(0, 1.02), xlabel="准确率及 95% 区间", title="B  描述性子组")
    ax.set_xticks([0, 0.5, 1.0])
    ax.grid(axis="x", color="#e0e0e0", linewidth=0.6)
    ax.set_axisbelow(True)
    save(fig, out_dir, "fig4_error_profile")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--summary", type=Path, default=DEFAULT_SUMMARY)
    parser.add_argument("--output-dir", type=Path, default=HERE / "results")
    args = parser.parse_args()
    summary = json.loads(args.summary.read_text(encoding="utf-8"))
    configure_style()
    figure1_model_f1(summary, args.output_dir)
    figure2_class_recall(summary, args.output_dir)
    figure3_validation_diagnostics(summary, args.output_dir)
    figure4_error_profile(summary, args.output_dir)
    print("Generated 4 figures (PNG and SVG) from aggregate summary only")


if __name__ == "__main__":
    main()

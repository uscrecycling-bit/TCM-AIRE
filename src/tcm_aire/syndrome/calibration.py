"""概率校准与适用范围（v1.1）。

问题：仲景模型 v1 对 1 号病例给出“阳明 98.4%”，但病例 9 项信息它只认得 3 项——概率没有校准，
也不知道自己超出了适用范围。

两层修正：
1. 温度缩放（temperature scaling）：p ∝ exp(jll / T)，T 用交叉验证的样本外预测拟合（最小化负对数似然）。
   评估用**嵌套**交叉验证：外层留出的题目从不参与 T 的拟合。
2. 覆盖率收缩：coverage = 模型认识的输入项 / 全部输入项。最终概率 = c·p + (1−c)·均匀分布，
   coverage < 0.6 时标记“超出适用范围”。信息越少，越接近“说不知道”。
"""

from __future__ import annotations

import numpy as np

T_GRID = np.logspace(-1, 3, 80)
OUT_OF_SCOPE_BELOW = 0.6


def softmax(z: np.ndarray, T: float = 1.0) -> np.ndarray:
    z = z / T
    z = z - z.max(axis=1, keepdims=True)
    e = np.exp(z)
    return e / e.sum(axis=1, keepdims=True)


def nll(jll: np.ndarray, y_idx: np.ndarray, T: float) -> float:
    p = softmax(jll, T)
    return float(-np.mean(np.log(np.clip(p[np.arange(len(y_idx)), y_idx], 1e-12, 1.0))))


def fit_temperature(jll: np.ndarray, y_idx: np.ndarray) -> float:
    losses = [nll(jll, y_idx, T) for T in T_GRID]
    return float(T_GRID[int(np.argmin(losses))])


def _folds(n: int, k: int, seed: int) -> list[np.ndarray]:
    idx = np.random.default_rng(seed).permutation(n)
    return [idx[i::k] for i in range(k)]


def oof_jll(make_clf, X, y: np.ndarray, classes: np.ndarray, k: int = 5, seed: int = 0) -> np.ndarray:
    """k 折样本外的联合对数似然（列顺序与 classes 一致）。"""
    out = np.full((X.shape[0], len(classes)), -1e9)
    for test in _folds(X.shape[0], k, seed):
        train = np.setdiff1d(np.arange(X.shape[0]), test)
        clf = make_clf().fit(X[train], y[train])
        cols = [int(np.where(classes == c)[0][0]) for c in clf.classes_]
        out[np.ix_(test, cols)] = clf.predict_joint_log_proba(X[test])
    return out


def ece_top(prob: np.ndarray, y_idx: np.ndarray, bins: int = 10) -> float:
    conf = prob.max(axis=1)
    correct = (prob.argmax(axis=1) == y_idx).astype(float)
    e = 0.0
    for b in range(bins):
        lo, hi = b / bins, (b + 1) / bins
        m = (conf >= lo) & ((conf < hi) | (b == bins - 1))
        if m.any():
            e += m.mean() * abs(conf[m].mean() - correct[m].mean())
    return float(e)


def nested_evaluation(make_clf, X, y: np.ndarray, k: int = 5, seed: int = 0) -> dict:
    """外层 k 折：内层在训练部分拟合 T；报告校准前后的 ECE、NLL、准确率（外层样本外）。"""
    classes = np.unique(y)
    y_idx = np.searchsorted(classes, y)
    raw, cal, temps = np.zeros((len(y), len(classes))), np.zeros((len(y), len(classes))), []
    for test in _folds(len(y), k, seed):
        train = np.setdiff1d(np.arange(len(y)), test)
        inner = oof_jll(make_clf, X[train], y[train], classes, k=k, seed=seed + 1)
        T = fit_temperature(inner, y_idx[train])
        temps.append(T)
        clf = make_clf().fit(X[train], y[train])
        jll = np.full((len(test), len(classes)), -1e9)
        cols = [int(np.where(classes == c)[0][0]) for c in clf.classes_]
        jll[:, cols] = clf.predict_joint_log_proba(X[test])
        raw[test], cal[test] = softmax(jll, 1.0), softmax(jll, T)
    acc = float((raw.argmax(1) == y_idx).mean())
    return {
        "accuracy": acc,
        "ece_before": ece_top(raw, y_idx), "ece_after": ece_top(cal, y_idx),
        "nll_before": float(-np.mean(np.log(np.clip(raw[np.arange(len(y)), y_idx], 1e-12, 1)))),
        "nll_after": float(-np.mean(np.log(np.clip(cal[np.arange(len(y)), y_idx], 1e-12, 1)))),
        "mean_confidence_before": float(raw.max(1).mean()), "mean_confidence_after": float(cal.max(1).mean()),
        "temperatures": [round(t, 3) for t in temps], "folds": k,
    }


def shrink(prob: np.ndarray, coverage: float) -> np.ndarray:
    c = float(np.clip(coverage, 0.0, 1.0))
    return c * prob + (1 - c) / prob.shape[-1]


def scope(coverage: float) -> dict:
    return {"coverage": round(coverage, 3), "out_of_scope": coverage < OUT_OF_SCOPE_BELOW,
            "note": ("输入中多数信息模型不认识，结果已向“不确定”收缩，仅供研究参考" if coverage < OUT_OF_SCOPE_BELOW
                     else "输入大部分可被模型识别")}

"""仲景辨证模型 v1（研究态）：用《伤寒论》+《金匮要略》学习六经归属与方证对应。

两个子模型（配置在看到评测结果之前固定，未在评测集上调参）：
- 六经：字符 1–2 元语法（条文已遮蔽六经名）+ 四诊所见 → 补集朴素贝叶斯（ComplementNB, alpha=0.5）
- 方证：为每个方剂建立“方证画像”= 其他所有正向引用该方的条文（伤寒 + 金匮，方名均遮蔽），
        与题目做 TF-IDF（字符 1–2 元）余弦相似度，加四诊所见重合度，选得分最高的候选方

防泄漏：
- 评测题目的原条文永不进入训练（留一法）；
- 《金匮要略》中与任一评测条文共享 ≥12 字连续片段的条文（两书重出的文字）全部剔除。

输出只是研究用的分类结果，不构成诊疗建议；进入任何下游流程前须经 M6 安全过滤。
"""

from __future__ import annotations

import json
import re
from collections import defaultdict
from pathlib import Path

import numpy as np

from ..benchmark import tasks as T
from ..benchmark.adapters import Prediction

ROOT = Path(__file__).resolve().parents[3]
JINKUI = ROOT / "data" / "classics" / "jinkui"
MODEL_ID = "zhongjing-syndrome-v1"
VERSION = "1.0.0"
CONFIG = {
    "channel": {"vectorizer": "char_ngram(1,2)+findings", "model": "ComplementNB", "alpha": 0.5},
    "formula": {"vectorizer": "tfidf_char_ngram(1,2)", "similarity": "cosine", "findings_weight": 0.3,
                "profile_sources": ["傷寒論(留一)", "金匱要略(防泄漏過濾)"]},
    "leak_ngram": 12,
}
PUNCT = "、。；，：！？"


def _rows(p: Path) -> list[dict]:
    return [json.loads(x) for x in p.read_text(encoding="utf-8").splitlines() if x.strip()]


def _strip(s: str) -> str:
    return "".join(ch for ch in s if ch not in PUNCT)


def _grams(s: str, n: int) -> set[str]:
    s = _strip(s)
    return {s[i:i + n] for i in range(len(s) - n + 1)}


def _features(case: dict) -> list[str]:
    return ([f"症:{f['term']}" for f in case["inquiry"]] + [f"脈:{p}" for p in case["pulse"]]
            + [f"舌:{t}" for t in case["tongue"]])


def _doc(case: dict) -> str:
    """供向量化的文本：遮蔽后的条文 + 四诊所见标记。"""
    return case["narrative"] + " " + " ".join(_features(case))


class _Base:
    version = VERSION
    license = "Apache-2.0 (TCM-AIRE code) / CC BY-SA 4.0 (training data)"

    @staticmethod
    def _sk():
        try:
            from sklearn.feature_extraction.text import CountVectorizer, TfidfVectorizer
            from sklearn.naive_bayes import ComplementNB
        except ImportError as e:  # pragma: no cover
            raise ImportError("仲景模型需要 scikit-learn：pip install -e '.[ml]'") from e
        return CountVectorizer, TfidfVectorizer, ComplementNB


class ZhongjingChannelAdapter(_Base):
    """六经归属：留一法训练补集朴素贝叶斯。"""

    name = f"{MODEL_ID}-channel"

    def __init__(self, items: list[T.Item]) -> None:
        CountVectorizer, _, ComplementNB = self._sk()
        self.items = items
        self.docs = [_doc(i.case) for i in items]
        self.y = np.array([i.meta["channel"] for i in items])
        self.vec = CountVectorizer(analyzer="char", ngram_range=(1, 2), token_pattern=None)
        self.X = self.vec.fit_transform(self.docs)   # 词表只含字符片段，不含标签信息
        self.NB = ComplementNB
        self.index = {i.item_id: k for k, i in enumerate(items)}

    def predict(self, task: str, item: T.Item) -> Prediction:
        k = self.index[item.item_id]
        mask = np.ones(len(self.items), dtype=bool)
        mask[k] = False                                   # 留一：本题不参与训练
        clf = self.NB(alpha=CONFIG["channel"]["alpha"]).fit(self.X[mask], self.y[mask])
        proba = clf.predict_proba(self.X[k])[0]
        top = clf.classes_[int(np.argmax(proba))]
        letter = next(L for L, v in item.options.items() if v == top)
        return Prediction(letter, raw=json.dumps(dict(zip(clf.classes_, np.round(proba, 3).tolist(), strict=True)),
                                                 ensure_ascii=False))


class ZhongjingFormulaAdapter(_Base):
    """方证对应：方证画像（伤寒留一 + 金匮防泄漏）与题目的 TF-IDF 相似度。"""

    name = f"{MODEL_ID}-formula"

    def __init__(self, items: list[T.Item]) -> None:
        _, TfidfVectorizer, _ = self._sk()
        self.items = items
        names = {f["name_trad"] for f in _rows(T.FORMULAS)} | {f["name_trad"] for f in _rows(JINKUI / "formulas.jsonl")}
        self.names = sorted(names, key=len, reverse=True)
        bench_grams: set[str] = set()
        clauses = {c["clause_no"]: c["text_trad"] for c in _rows(T.CLAUSES)}
        for t in T.TASKS:
            for it in T.load(t)[0]:
                if "clause_no" not in it.meta:      # 只对伤寒条文题做防泄漏（金匮病篇题另行处理）
                    continue
                bench_grams |= _grams(clauses[it.meta["clause_no"]], CONFIG["leak_ngram"])
        self.jinkui_docs: dict[str, list[str]] = defaultdict(list)
        self.jinkui_excluded = 0
        for c in _rows(JINKUI / "clauses.jsonl"):
            pos = {r["formula"] for r in c["formula_relations"] if r["relation"] in T.POSITIVE}
            if not pos:
                continue
            if _grams(c["text_trad"], CONFIG["leak_ngram"]) & bench_grams:
                self.jinkui_excluded += 1          # 与评测条文重出：剔除
                continue
            doc = self._mask(c["text_trad"]) + " " + " ".join(
                [f"症:{s['term']}" for s in c["symptoms"]] + [f"脈:{p}" for p in c["pulses"]])
            for f in pos:
                self.jinkui_docs[f].append(doc)
        corpus = [_doc(i.case) for i in items] + [d for ds in self.jinkui_docs.values() for d in ds]
        self.vec = TfidfVectorizer(analyzer="char", ngram_range=(1, 2), token_pattern=None, sublinear_tf=True)
        self.vec.fit(corpus)

    def _mask(self, text: str) -> str:
        for n in self.names:
            text = text.replace(n, "某方")
        return re.sub(r"方[一二三四五六七八九十百]+。?", "", text)

    def _profile(self, formula: str, exclude_id: str) -> tuple[str, set[str]]:
        docs, feats = [], set()
        for it in self.items:
            if it.item_id != exclude_id and it.meta["answer_formula"] == formula:
                docs.append(_doc(it.case))
                feats |= set(_features(it.case))
        docs += self.jinkui_docs.get(formula, [])
        return " ".join(docs), feats

    def predict(self, task: str, item: T.Item) -> Prediction:
        q = self.vec.transform([_doc(item.case)])
        mine = set(_features(item.case))
        w = CONFIG["formula"]["findings_weight"]
        scores = {}
        for letter, formula in sorted(item.options.items()):
            text, feats = self._profile(formula, item.item_id)
            if not text:
                scores[letter] = 0.0
                continue
            v = self.vec.transform([text])
            cos = float((q @ v.T).toarray()[0, 0])
            overlap = len(mine & feats) / len(mine) if mine else 0.0
            scores[letter] = (1 - w) * cos + w * overlap
        best = max(scores, key=lambda k: (scores[k], -ord(k)))
        return Prediction(best, raw=json.dumps({k: round(v, 3) for k, v in scores.items()}))

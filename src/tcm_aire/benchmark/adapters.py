"""模型适配器：任何模型只要实现 Adapter 协议即可进入统一评测。

内置：
- RandomAdapter              随机基线（固定种子）
- FormulaOverlapAdapter      规则基线：方证对应（留一法，用其他条文建方剂症状画像）
- ChannelBayesAdapter        规则基线：六经归属（留一法朴素贝叶斯，复用 M2 数学库）
- OpenAICompatibleAdapter    任何兼容 OpenAI Chat Completions 接口的模型
                             （vLLM、Ollama、LM Studio、各云服务），本地或远程均可
"""

from __future__ import annotations

import json
import os
import random
import re
import time
import urllib.request
from collections import Counter, defaultdict
from collections.abc import Callable
from dataclasses import dataclass
from typing import Protocol

from ..math import bayes
from . import tasks as T


@dataclass
class Prediction:
    answer: str | None           # 选项字母；None = 无法解析/拒答
    raw: str = ""                # 原始输出（截断保存）
    latency_s: float = 0.0


class Adapter(Protocol):
    name: str
    version: str
    license: str

    def predict(self, task: str, item: T.Item) -> Prediction: ...


class RandomAdapter:
    name, version, license = "random", "1", "n/a"

    def __init__(self, seed: int = 0) -> None:
        self.rng = random.Random(seed)

    def predict(self, task: str, item: T.Item) -> Prediction:
        return Prediction(self.rng.choice(sorted(item.options)))


def _features(item: T.Item) -> set[str]:
    c = item.case
    return {f["term"] for f in c["inquiry"]} | {f"脈{p}" for p in c["pulse"]} | set(c["tongue"])


class FormulaOverlapAdapter:
    """方剂画像 = 该方在其他条文（不含本题）中出现时的症状/脉象集合；选与本题重合度最高的候选。"""

    name, version, license = "rule-formula-overlap", "1", "Apache-2.0 (TCM-AIRE)"

    def __init__(self, items: list[T.Item]) -> None:
        self.profiles: dict[str, dict[str, Counter[str]]] = defaultdict(dict)
        self.items = items

    def predict(self, task: str, item: T.Item) -> Prediction:
        mine = _features(item)
        prof: Counter[str] = Counter()
        best, best_score = None, -1.0
        for letter, formula in sorted(item.options.items()):
            prof = Counter()
            for other in self.items:
                if other.item_id != item.item_id and other.meta["answer_formula"] == formula:
                    prof.update(_features(other))
            score = sum(prof[f] for f in mine) / (sum(prof.values()) or 1)
            if score > best_score:
                best, best_score = letter, score
        return Prediction(best, raw=f"score={best_score:.3f}")


class ChannelBayesAdapter:
    """留一法朴素贝叶斯：P(经) × Π P(症状|经)。"""

    name, version, license = "rule-channel-bayes", "1", "Apache-2.0 (TCM-AIRE)"

    def __init__(self, items: list[T.Item]) -> None:
        self.items = items

    def predict(self, task: str, item: T.Item) -> Prediction:
        train = [i for i in self.items if i.item_id != item.item_id]
        n_by = Counter(i.meta["channel"] for i in train)
        feat_by: dict[str, Counter[str]] = defaultdict(Counter)
        for i in train:
            feat_by[i.meta["channel"]].update(_features(i))
        labels = list(item.options.values())             # 六经题为六经，金匮病篇题为各篇
        priors = {ch: (n_by[ch] + 1) / (len(train) + len(labels)) for ch in labels}
        lik = {ch: {f: (feat_by[ch][f] + 1) / (n_by[ch] + 2) for f in _features(item)} for ch in labels}
        post = bayes.naive_bayes_posterior(priors, lik, _features(item))
        top = max(post, key=post.get)
        letter = next(k for k, v in item.options.items() if v == top)
        return Prediction(letter, raw=json.dumps({k: round(v, 3) for k, v in post.items()}, ensure_ascii=False))


Transport = Callable[[str, dict, dict], dict]


def _http_post(url: str, payload: dict, headers: dict) -> dict:
    req = urllib.request.Request(url, data=json.dumps(payload).encode(), headers=headers, method="POST")
    with urllib.request.urlopen(req, timeout=120) as resp:  # noqa: S310 - URL 来自评测配置
        return json.loads(resp.read())


class OpenAICompatibleAdapter:
    """通过 OpenAI 兼容接口评测任意模型。密钥只从环境变量读取，绝不写入配置或报告。"""

    SYSTEM = ("你是中醫研究評測中的受測模型。只根據題目信息作答，只輸出一個選項字母。"
              "本評測僅用於研究，不構成診療建議。")

    def __init__(self, name: str, base_url: str, model: str, version: str = "unknown", license: str = "unverified",
                 api_key_env: str | None = None, transport: Transport | None = None, max_retries: int = 2) -> None:
        self.name, self.version, self.license = name, version, license
        self.url = base_url.rstrip("/") + "/chat/completions"
        self.model = model
        self.api_key_env = api_key_env
        self.transport = transport or _http_post
        self.max_retries = max_retries

    def predict(self, task: str, item: T.Item) -> Prediction:
        headers = {"Content-Type": "application/json"}
        if self.api_key_env and os.environ.get(self.api_key_env):
            headers["Authorization"] = f"Bearer {os.environ[self.api_key_env]}"
        payload = {"model": self.model, "temperature": 0, "max_tokens": 16,
                   "messages": [{"role": "system", "content": self.SYSTEM},
                                {"role": "user", "content": T.prompt(task, item)}]}
        t0 = time.time()
        for attempt in range(self.max_retries + 1):
            try:
                out = self.transport(self.url, payload, headers)
                text = out["choices"][0]["message"]["content"] or ""
                return Prediction(parse_letter(text, item.options), raw=text[:200], latency_s=time.time() - t0)
            except Exception as e:  # noqa: BLE001 - 网络/格式错误计为无效作答，不中断整批
                if attempt == self.max_retries:
                    return Prediction(None, raw=f"error: {type(e).__name__}", latency_s=time.time() - t0)
                time.sleep(2 ** attempt)
        return Prediction(None)


def parse_letter(text: str, options: dict[str, str]) -> str | None:
    """从模型输出中解析选项字母；也接受直接写出选项内容。"""
    t = text.strip()
    m = re.match(r"^[\(（\[]?([A-Z])[\)）\]\.．、:：]?(\s|$)", t)
    if m and m.group(1) in options:
        return m.group(1)
    m = re.search(r"(?:答案|選|选)[是為为:：\s]*([A-Z])\b", t)
    if m and m.group(1) in options:
        return m.group(1)
    hits = [k for k, v in options.items() if v in t]
    return hits[0] if len(hits) == 1 else None

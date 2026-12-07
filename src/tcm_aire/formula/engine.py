"""M5 中药与方剂研究模型 —— V1.0：配伍网络与药对挖掘（研究性分析，不输出处方）。"""

from __future__ import annotations

from ..common.contracts import Evidence, ModuleRequest, ModuleResult
from ..math import graph

VERSION = "0.1.0"


def run(request: ModuleRequest) -> ModuleResult:
    """inputs: {"formulas": {方剂ID: [药物ID,...]}, "min_support": float, "min_confidence": float}"""
    formulas: dict[str, list[str]] = request.inputs["formulas"]
    tx = [set(h) for h in formulas.values()]
    rules = graph.association_rules(
        tx,
        min_support=request.inputs.get("min_support", 0.1),
        min_confidence=request.inputs.get("min_confidence", 0.5),
    )
    pairs = graph.cooccurrence(tx)
    centrality = graph.degree_centrality(pairs.keys())
    core = sorted(centrality.items(), key=lambda kv: -kv[1])[:10]
    return ModuleResult(
        module="formula",
        version=VERSION,
        outputs={"herb_pair_rules": rules, "core_herbs": core, "n_formulas": len(formulas)},
        evidence=[Evidence("statistic", "association_rules", float(len(rules)))],
    )

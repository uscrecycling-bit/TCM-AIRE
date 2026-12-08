"""Local research inference over structured synthetic observations."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
import unicodedata
from dataclasses import asdict
from pathlib import Path

import yaml

from ..common.case_schema import SCHEMA_VERSION, CaseInput
from ..common.contracts import ModuleResult, SafetyReport, SafetyStatus
from ..privacy.phi_scanner import scan_text
from ..safety.engine import SafetyEngine
from ..safety.rules import RED_FLAGS, default_engine
from ..syndrome.elements import LEXICON, Lexicon, lexicon

MODEL_ID = "tcm-aire-elements-research"
VERSION = "2.0.0-alpha.1"
ROOT = LEXICON.parents[2]
SOURCE_REGISTRY = ROOT / "config/research_case_sources.yaml"
SYNTHETIC = {"source_id": "tcm-aire-v2-synthetic", "license_id": "synthetic"}
RED_FLAG_ALIASES = {
    "胸痛": "胸痛", "意识障碍": "意識障礙", "意識障礙": "意識障礙",
    "大出血": "大出血", "呼吸困难": "呼吸困難", "呼吸困難": "呼吸困難",
    "高热惊厥": "高熱驚厥", "高熱驚厥": "高熱驚厥", "孕期出血": "孕期出血",
    "谵语": "譫語", **{flag: flag for flag in RED_FLAGS},
}
NEGATIONS = ("没有", "沒有", "否认", "否認", "无", "無", "不")


def code_commit() -> str | None:
    """Identify the revision or return None when revision metadata is unavailable."""
    try:
        return os.environ.get("GITHUB_SHA") or subprocess.check_output(
            ["git", "-C", str(LEXICON.parents[2]), "rev-parse", "HEAD"], text=True, stderr=subprocess.DEVNULL,
        ).strip()
    except (OSError, subprocess.CalledProcessError):
        return None


def _normalize(raw: str, aliases: dict[str, str]) -> tuple[str, bool]:
    raw = unicodedata.normalize("NFKC", raw).strip()
    if raw in aliases:
        return aliases[raw], False
    for prefix in NEGATIONS:
        tail = raw.removeprefix(prefix).strip()
        if tail != raw and tail in aliases:
            return aliases[tail], True
    return raw, False


def _approved(payload: dict) -> bool:
    provenance = payload["provenance"]
    if provenance == SYNTHETIC:
        return True
    if not isinstance(provenance, dict) or set(provenance) != set(SYNTHETIC):
        return False
    registry = yaml.safe_load(SOURCE_REGISTRY.read_text(encoding="utf-8"))
    ledger = yaml.safe_load((ROOT / "data/LEDGER.yaml").read_text(encoding="utf-8"))
    for source in registry["sources"]:
        if source.get("reviewed_for_public_research") is not True or source.get("contains_patient_records") is not False or any(
            source.get(k) != v for k, v in provenance.items()
        ):
            continue
        path = (ROOT / "data" / source["file"]).resolve()
        if not path.is_relative_to((ROOT / "data/research/cases").resolve()) or path.stat().st_size > 1_000_000:
            return False
        row = ledger["files"].get(source["file"], {})
        if (any(row.get(k) != v for k, v in provenance.items())
                or ledger["licenses"].get(row.get("license_id"), {}).get("allows_redistribution") is not True):
            return False
        data = path.read_bytes().replace(b"\r\n", b"\n")
        if hashlib.sha256(data).hexdigest() != source["sha256"]:
            return False
        return any(json.loads(line) == payload for line in data.splitlines() if line.strip())
    return False


def _observe(case: CaseInput, lx: Lexicon) -> tuple[dict, list, list, set]:
    aliases = lx.alias_to_term | RED_FLAG_ALIASES
    seen: dict[tuple[str, str], dict[str, float]] = {}
    unknown, ignored = [], []
    present = set()

    def save(family: str, key: str, state: str, strength: float) -> None:
        values = seen.setdefault((family, key), {})
        values[state] = max(strength, values.get(state, 0))

    for mode, items in (("望", case.inspection), ("闻", case.listening), ("问", case.inquiry)):
        for i, finding in enumerate(items):
            term, prefixed = _normalize(finding.term, aliases)
            state = ("unknown" if finding.status == "unknown" else "absent"
                     if finding.negated or finding.status == "absent" or prefixed else "present")
            if state == "present":
                present.add(term)
            if mode not in case.modalities:
                ignored.append({"field": mode, "index": i, "reason": "modality_not_collected"})
            elif term in lx.term_weights:
                strength = 1.0 if finding.severity is None or state == "absent" else finding.severity / 3
                save("symptom", term, state, strength)
            elif term not in RED_FLAG_ALIASES.values():
                unknown.append({"field": mode, "index": i})

    for family, items, weights, allowed in (
        ("manual_tongue", case.tongue, lx.tongue, "望" in case.modalities),
        ("image_tongue", case.image_tongue, lx.tongue,
         "望" in case.modalities and case.tongue_image_quality == "accepted"),
        ("pulse", case.pulse, lx.pulse, "切" in case.modalities),
    ):
        for i, term in enumerate(items):
            term = unicodedata.normalize("NFKC", term).strip()
            if not allowed:
                ignored.append({"field": family, "index": i, "reason": "modality_or_image_quality"})
            elif term not in weights:
                unknown.append({"field": family, "index": i})
            else:
                save(family, term, "present", 1.0)
    return seen, unknown, ignored, present


def _evidence(seen: dict, lx: Lexicon) -> tuple[list, list, list, dict]:
    support, counter, conflicts = [], [], []
    weights = {"symptom": lx.term_weights, "manual_tongue": lx.tongue,
               "image_tongue": lx.tongue, "pulse": lx.pulse}
    manual_parts = {term.partition(":")[0] for family, term in seen if family == "manual_tongue"}
    for (family, term), states in sorted(seen.items()):
        if "present" in states and "absent" in states:
            conflicts.append({"family": family, "term": term})
            continue
        if family == "image_tongue" and term.partition(":")[0] in manual_parts:
            if ("manual_tongue", term) not in seen:
                conflicts.append({"family": family, "term": term, "reason": "manual_image_disagreement"})
            continue
        for polarity, output in (("present", support), ("absent", counter)):
            if not states.get(polarity):
                continue
            for element, weight in sorted(weights[family][term].items()):
                if not 0 <= weight <= 1:
                    raise ValueError("invalid rule weight")
                output.append({"element": element, "term": term, "family": family,
                               "rule": f"config/lexicon/symptoms_zabing.yaml#{family}/{term}",
                               "weight": round(weight * states[polarity], 6)})

    # Only the strongest supporting and opposing observations count for each element.
    # Dependencies between observations have not yet been estimated.
    scores = {}
    for element in sorted({item["element"] for item in support + counter}):
        pos = max((i["weight"] for i in support if i["element"] == element), default=0)
        neg = max((i["weight"] for i in counter if i["element"] == element), default=0)
        scores[element] = round(pos - neg, 6)
    return support, counter, conflicts, scores


def infer(payload: dict, *, safety_engine: SafetyEngine | None = None) -> dict:
    """Return a safety-filtered research result without echoing raw input."""
    result = ModuleResult("syndrome", VERSION, {})
    meta = {"model_id": MODEL_ID, "code_commit": code_commit(), "clinical_validation": "absent"}

    def blocked(reason: str) -> dict:
        result.outputs = {"reason": reason}
        result.safety = SafetyReport(SafetyStatus.BLOCK, (reason,))
        return {**meta, **asdict(result)}

    def emergency() -> dict:
        return {"outputs": {"message": "请立即就医或拨打当地急救电话。"},
                "safety": {"status": SafetyStatus.EMERGENCY}, "disclaimer": result.disclaimer}

    try:
        if set(payload) - {"provenance", "case", "red_flag_screened"} or not _approved(payload):
            return blocked("unregistered_research_source")
        raw_case = payload["case"]
        if scan_text(json.dumps(raw_case, ensure_ascii=False, indent=2)):
            return blocked("privacy_screen_failed")
        modes = raw_case.get("modalities")
        if not isinstance(modes, list) or any(not isinstance(mode, str) for mode in modes):
            return blocked("modalities_required")
        if len(modes) != len(set(modes)):
            return blocked("duplicate_modalities")
        case = CaseInput.from_dict(raw_case)
        if case.schema != SCHEMA_VERSION or case.narrative or any(
            f.note for f in case.inspection + case.listening + case.inquiry
        ):
            return blocked("structured_observations_required")
    except (AttributeError, KeyError, TypeError, ValueError, OSError, yaml.YAMLError):
        return blocked("invalid_case_or_rules")

    # Policy screening can still recognize explicit red flags when the model rules are unavailable.
    for finding in case.inspection + case.listening + case.inquiry:
        term, prefixed = _normalize(finding.term, RED_FLAG_ALIASES)
        if term in RED_FLAG_ALIASES.values() and not (
            prefixed or finding.negated or finding.status in ("absent", "unknown")
        ):
            return emergency()
    try:
        lx = lexicon()
        seen, unmatched, ignored, positive = _observe(case, lx)
        engine = safety_engine if safety_engine is not None else default_engine()
        custom_flags = engine.check_symptoms(positive)
        if custom_flags.status is SafetyStatus.EMERGENCY:
            return emergency()
        if not all((engine.red_flags, engine.pair_rules, engine.population_rules, engine.herb_rules, lx.term_weights)):
            return blocked("safety_or_evidence_rules_missing")
        if payload.get("red_flag_screened") is not True:
            return blocked("red_flag_screening_unknown")
        support, counter, conflicts, scores = _evidence(seen, lx)
        result.outputs = {
            "score_kind": "unvalidated_signed_rule_support",
            "element_scores": scores,
            "support": support,
            "counterevidence": counter,
            "conflicts": conflicts,
            "unmatched": unmatched,
            "ignored": ignored,
            "coverage": {"collected": case.modalities, "missing": case.missing_modalities,
                         "recognized": len(seen), "unknown": sum("unknown" in s for s in seen.values())},
        }
        if not support:
            result.outputs["reason"] = "insufficient_consistent_evidence"
            result.safety = SafetyReport(SafetyStatus.BLOCK, ("insufficient_consistent_evidence",))
        else:
            result = engine.gate(result, symptoms=positive)
    except (KeyError, TypeError, ValueError, OSError, yaml.YAMLError):
        return blocked("safety_or_evidence_rules_invalid")
    return {**meta, **asdict(result)}


def main() -> int:
    """Run the local CLI on a structured JSON research case."""
    parser = argparse.ArgumentParser(description="TCM-AIRE local synthetic research inference")
    parser.add_argument("case", type=Path)
    args = parser.parse_args()
    try:
        if args.case.stat().st_size > 65_536:
            raise ValueError
        data = json.loads(args.case.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        data = {}
    response = infer(data)
    print(json.dumps(response, ensure_ascii=False, indent=2))
    return 0 if response["safety"]["status"] == SafetyStatus.PASS else 2


if __name__ == "__main__":
    raise SystemExit(main())

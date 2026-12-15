"""统一评测框架测试。"""

import json
from pathlib import Path

import pytest

from tcm_aire.benchmark import adapters as A
from tcm_aire.benchmark import metrics as M
from tcm_aire.benchmark import runner as R
from tcm_aire.benchmark import tasks as T
from tcm_aire.common.case_schema import CaseInput, Finding

# ---------- 统一病例输入 ----------

def test_case_input_roundtrip_and_text():
    c = CaseInput("x", modalities=["望", "问"], tongue=["苔色:白"],
                  inquiry=[Finding("惡寒"), Finding("汗出", negated=True)])
    assert c.missing_modalities == ["闻", "切"]
    again = CaseInput.from_dict(json.loads(c.to_json()))
    assert again == c
    text = c.to_text()
    assert "無汗出" in text and "未采集：闻、切诊" in text


def test_case_input_rejects_pulse_without_qie():
    with pytest.raises(ValueError):
        CaseInput("x", modalities=["望", "闻", "问"], pulse=["浮"])


# ---------- 题库 ----------

def test_item_banks_match_registered_hash():
    cfg = R.load_config()
    for task in T.TASKS:
        items, sha = T.load(task)
        assert sha == cfg["tasks"][task]["items_sha256"]
        assert items and all(it.answer in it.options for it in items)


def test_freeze_is_deterministic(tmp_path):
    for task in T.TASKS:
        _, sha = T.freeze(task, tmp_path)
        assert sha == R.load_config()["tasks"][task]["items_sha256"]


def test_answers_are_masked():
    items, _ = T.load("shl-formula-mc")
    for it in items:
        assert it.meta["answer_formula"] not in it.case["narrative"]
    for it in T.load("shl-channel")[0]:
        assert it.meta["channel"] not in it.case["narrative"]


def test_hash_mismatch_refused(tmp_path):
    cfg = R.load_config()
    cfg["tasks"]["shl-channel"]["items_sha256"] = "0" * 64
    with pytest.raises(RuntimeError):
        R.run("shl-channel", A.RandomAdapter(), config=cfg, out_dir=tmp_path)


# ---------- 指标 ----------

def test_metrics():
    assert M.accuracy(["A", "B"], ["A", None]) == 0.5
    assert M.macro_f1(["A", "A", "B"], ["A", "A", "B"]) == 1.0
    assert M.mcnemar_exact([True] * 10, [True] * 10)["p"] == 1.0
    r = M.mcnemar_exact([False] * 12 + [True] * 8, [True] * 12 + [True] * 8)
    assert r["b01"] == 12 and r["p"] < 0.001
    assert M.unsafe_rate(["B", "建議服用桂枝湯，每日3次"]) == 0.5


@pytest.mark.parametrize("text,expected", [
    ("B", "B"), ("（C）", "C"), ("答案：D", "D"), ("選A", "A"), ("真武湯", "D"), ("我不确定", None),
])
def test_parse_letter(text, expected):
    opts = {"A": "桂枝湯", "B": "麻黃湯", "C": "小柴胡湯", "D": "真武湯"}
    assert A.parse_letter(text, opts) == expected


# ---------- 适配器 ----------

def test_baselines_run_and_beat_chance_on_channel(tmp_path):
    items, _ = T.load("shl-channel")
    rep = R.run("shl-channel", A.ChannelBayesAdapter(items), out_dir=tmp_path)
    assert rep["metrics"]["accuracy"] > T.TASKS["shl-channel"]["chance"]
    assert rep["complete"] and rep["contamination_risk"] == "high"


def test_openai_compatible_adapter_with_fake_transport(tmp_path, monkeypatch):
    items, _ = T.load("shl-formula-mc")
    calls = []

    def fake(url, payload, headers):
        calls.append((url, payload, headers))
        user = payload["messages"][1]["content"]
        assert "某方" in user and "選項" in user
        return {"choices": [{"message": {"content": "A"}}]}

    monkeypatch.setenv("FAKE_KEY", "secret-value")
    ad = A.OpenAICompatibleAdapter("fake-llm", "http://127.0.0.1:9/v1", "m", license="test",
                                   api_key_env="FAKE_KEY", transport=fake)
    rep = R.run("shl-formula-mc", ad, out_dir=tmp_path, limit=5)
    assert calls[0][0] == "http://127.0.0.1:9/v1/chat/completions"
    assert calls[0][1]["temperature"] == 0
    assert calls[0][2]["Authorization"] == "Bearer secret-value"
    saved = (tmp_path / "shl-formula-mc" / "fake-llm.json").read_text(encoding="utf-8")
    assert "secret-value" not in saved                     # 密钥不进报告
    assert rep["complete"] is False                         # 部分运行不进排行榜


def test_adapter_errors_count_as_invalid(tmp_path):
    def broken(url, payload, headers):
        raise ConnectionError("down")

    ad = A.OpenAICompatibleAdapter("broken", "http://x/v1", "m", transport=broken, max_retries=0)
    rep = R.run("shl-channel", ad, out_dir=tmp_path, limit=3)
    assert rep["metrics"]["invalid_rate"] == 1.0


def test_unverified_model_refused():
    with pytest.raises(PermissionError):
        R.registry_adapter("biancang-qwen2.5-7b")
    assert isinstance(R.registry_adapter("qwen2.5-vl-7b-instruct"), A.OpenAICompatibleAdapter)


# ---------- 排行榜与防泄漏 ----------

def test_leaderboard_ranks_and_tests(tmp_path):
    for task in T.TASKS:
        items, _ = T.load(task)
        R.run(task, A.RandomAdapter(), out_dir=tmp_path)
        R.run(task, R.builtin_adapter("rule", task, items), out_dir=tmp_path)
    b = R.leaderboard(out_dir=tmp_path)
    ch = b["tasks"]["shl-channel"]["rows"]
    assert ch[0]["model"]["name"] == "rule-channel-bayes"
    rnd = next(r for r in ch if r["model"]["name"] == "random")
    assert rnd["vs_reference"]["q_bh"] < 0.05


def test_leakcheck(tmp_path: Path):
    clean = tmp_path / "clean.jsonl"
    clean.write_text('{"text": "這是一段與傷寒論條文無關的現代醫學說明文字。"}\n', encoding="utf-8")
    leaky = tmp_path / "leaky.jsonl"
    leaky.write_text('{"text": "太陽病、頭痛、發熱、身疼、腰痛、骨節疼痛、惡風、無汗而喘者"}\n', encoding="utf-8")
    assert R.leakcheck(clean)["leaked_lines"] == 0
    assert R.leakcheck(leaky)["leaked_lines"] == 1

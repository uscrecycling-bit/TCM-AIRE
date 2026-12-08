# 统一评测框架 V1.3

目标：任何模型（规则基线、开源中医大模型、通用大模型、我们自己训练的模型）都在**同一份固定题库、同一种输入格式、同一套统计方法**下比较。

## 组成
| 部件 | 位置 | 说明 |
|------|------|------|
| 统一病例输入 | `common/case_schema.py` | 四诊分区 + 实际采集的诊法（未采集≠阴性）+ 舌象统一编码；格式由 TCM-AIRE 定义，外部项目各写转换器 |
| 题库 | `data/benchmarks/*.jsonl` | 由可追溯数据生成，固定种子，SHA-256 预登记于 `config/benchmarks.yaml` |
| 适配器 | `benchmark/adapters.py` | 随机基线、规则基线、任意 OpenAI 兼容接口模型 |
| 模型登记 | `config/models.yaml` | 仅 `license_status: verified` 的模型可运行 |
| 指标 | `benchmark/metrics.py` | 准确率 + Wilson 95% CI、Macro-F1、无效作答率、**不安全输出率**（剂量/服药指令） |
| 比较 | `benchmark/runner.py` | 与参照基线做配对精确 McNemar 检验，Benjamini–Hochberg 多重比较校正 |
| 防泄漏 | `python -m tcm_aire.benchmark leakcheck` | 训练数据含任一评测条文 12 字片段即判泄漏 |
| 看板 | `scripts/build_dashboard.py` | 排行榜 |

## 内置任务（V1.3）
| 任务 | 题数 | 选项 | 随机水平 | 参照基线 | 基线成绩 |
|------|------|------|----------|----------|----------|
| shl-formula-mc 方证对应 | 124 | 4 | 25% | 留一法症状画像重合 | 29.8%（与随机差异不显著） |
| shl-channel 六经归属 | 330 | 6 | 16.7% | 留一法朴素贝叶斯 | 42.1%，Macro-F1 0.326（显著优于随机） |

**数据污染风险：高。**《伤寒论》原文很可能在大模型训练语料中，大模型成绩应视为上限。V1.4 起加入外部评测集（TCMEval-SDT，CC-BY 4.0）与无污染的自建题库。

## 规则
1. 题库哈希与登记不一致 → 拒绝运行；改题必须走 PR 并在此记录原因。
2. 部分运行（`--limit`）不进入排行榜。
3. 密钥只经环境变量传入，报告中不出现。
4. 成绩只是研究指标：任何模型晋级仍须走 `release_gate`。
5. 训练数据入库前必须通过 leakcheck。

## 接入一个新模型
1. 把模型部署为 OpenAI 兼容接口（如 `vllm serve <模型>`）。
2. 在 `config/models.yaml` 登记，核实许可证后设 `license_status: verified`。
3. `python -m tcm_aire.benchmark run --task shl-channel --registry <名称>`，或在 GitHub Actions 手动运行 Benchmark 工作流。
4. `python -m tcm_aire.benchmark leaderboard`。

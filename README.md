# TCM-AIRE

**中医自主智能研究与治疗辅助引擎**
*Traditional Chinese Medicine — Autonomous Intelligent Research Engine*

> ⚠️ **研究用途声明**：TCM-AIRE 是开源 **医学研究系统**，不是医疗器械，不提供诊断或治疗服务。
> 所有模型输出仅供研究，不构成诊疗建议。任何模型在未经独立医学验证与人工审批前，**禁止用于临床治疗**（见 [医疗安全政策](docs/safety/MEDICAL_SAFETY_POLICY.md)）。

TCM-AIRE 是一套独立的开源 AI 医学研究系统，与股票量化系统、易学预测系统**完全分离**：
不共享代码、数据库、密钥、模型或 CI 流水线。

## 目标

建立一套开放式、自动运转、自主学习、自主研究、持续进化的中医 AI 医学研究系统——
同时保证 **患者隐私** 与 **医疗安全** 永远优先于自动化。

## 八大独立模块

| # | 模块 | 包路径 | 职责 |
|---|------|--------|------|
| M1 | 中医知识数据库 | `tcm_aire.knowledge` | 经典、术语、证候、中药、方剂的结构化知识与出处 |
| M2 | 中医数学研究库 | `tcm_aire.math` | 模糊集、贝叶斯、图论、动力系统、统计检验 |
| M3 | 辨证推理模型 | `tcm_aire.syndrome` | 四诊信息 → 证候概率分布（可解释） |
| M4 | 病机演变模型 | `tcm_aire.pathogenesis` | 证候/病机的时间演变与传变路径 |
| M5 | 中药与方剂研究模型 | `tcm_aire.formula` | 方证对应、配伍规律、剂量与药对分析 |
| M6 | 现代医学与医疗安全模型 | `tcm_aire.safety` | 配伍禁忌、毒性、药物相互作用、红旗症状 |
| M7 | 临床疗效验证引擎 | `tcm_aire.validation` | 回顾性评估、统计检验、偏倚与校准 |
| M8 | 自主学习与进化引擎 | `tcm_aire.evolution` | 自动采集→研究→训练→测试→提出升级方案 |

| — | 舌象模块 | `tcm_aire.tongue` | 舌象图片“用完即删”分析、拍摄质量检查、舌象标签体系（远程望诊输入） |

横向支撑：`governance`（模型注册、审核、版本、回滚）、`privacy`（去标识化与 PHI 扫描）、
`research`（每日/每周/每月任务）、`agents`（多 Agent 协作）、`dashboard`（研究看板）。

## 快速开始

```bash
git clone https://github.com/<你的账号>/TCM-AIRE.git
cd TCM-AIRE
python -m pip install -e ".[dev]"
pytest -q                                   # 运行测试
python -m tcm_aire.research.tasks daily     # 本地跑一次每日研究任务
python scripts/build_dashboard.py           # 生成 dashboard/index.html
```

## 文档

每日研究任务校验仓库中的《伤寒论》数据并重建 SQLite 知识库。本地快照在
`reports/daily/knowledge.sqlite`；成功的 GitHub Actions 运行提供
`tcm-aire-knowledge-snapshot` 下载包，内含快照和上游署名清单，保留 30 天。

- [系统总体架构 V1.0](docs/architecture/ARCHITECTURE_V1.0.md)
- [统一开发协议](docs/protocol/DEVELOPMENT_PROTOCOL.md)
- [多 AI Agent 协作规则](AGENTS.md)
- [医疗安全政策](docs/safety/MEDICAL_SAFETY_POLICY.md)
- [数据治理与隐私](docs/data/DATA_GOVERNANCE.md)
- [数据库结构](database/schema/001_core.sql)
- [V1.0 独立复查请求](docs/review/REVIEW_REQUEST_V1.0.md)
- [舌象图像模块设计](docs/design/TONGUE_IMAGE_V1.md)
- [统一评测框架](docs/design/EVALUATION_V1.md)

## 模型生命周期（核心安全机制）

```
draft → research → validated_research → clinical_candidate ⇢ clinical_approved
  └────── 自动流水线可达范围 ──────┘    └── 仅限人工医学审核委员会签署 ──┘
```

自动化流水线**最多**只能把模型推进到 `validated_research`。
`clinical_candidate` 及以上必须由具备资质的人类审核者签署并记录在案，代码层面强制执行
（见 `src/tcm_aire/governance/release_gate.py`）。

## 开发状态

`V1.1 知识库首批数据` — 在 V1.0 框架之上，加入《伤寒论》宋本结构化数据：
398 条、113 方、85 味药，含方证关系、症状与脉象（自动抽取，待专家复核）。
见 [data/classics/shanghanlun](data/classics/shanghanlun/README.md)。

## 授权

- 源代码：Apache-2.0（见 `LICENSE`）
- 研究资料：仅收录公有领域或具有明确合法授权的资料，逐条记录授权来源（见 `data/LEDGER.yaml`）
- 《伤寒论》结构化数据：CC BY-SA 4.0（古籍原文为公有领域；底本句读与元数据来自 [medicalcloud/shokanron](https://github.com/medicalcloud/shokanron)）
- 患者数据：**永不**进入本仓库

## 贡献

请先阅读 [CONTRIBUTING.md](CONTRIBUTING.md) 与 [AGENTS.md](AGENTS.md)。安全问题请按 [SECURITY.md](SECURITY.md) 私下报告。

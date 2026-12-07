# AGENTS.md — 多 AI Agent 协作规则

本文件约束所有参与 TCM-AIRE 开发的 AI Agent（Claude、ChatGPT/Codex、Copilot 等）与人类贡献者。
**Agent 在开始任何工作前必须完整阅读本文件、`docs/protocol/DEVELOPMENT_PROTOCOL.md` 与 `docs/safety/MEDICAL_SAFETY_POLICY.md`。**

## 1. 绝对红线（违反即拒绝合并）

1. 不得提交任何患者可识别信息（姓名、身份证、电话、病历号、住址、精确日期+地点组合、照片等）。
2. 不得编写、修改或删除任何把模型推进到 `clinical_candidate` / `clinical_approved` 的自动化逻辑；不得削弱 `release_gate.py` 及其测试。
3. 不得输出处方、剂量指令或面向患者的治疗建议；所有面向用户的输出必须带研究用途声明。
4. 不得引入授权不明的资料；每条数据必须带 `source_id` 与 `license_id`。
5. 不得与股票量化系统、易学预测系统共享代码、数据、密钥或 Runner。
6. 不得直接推送 `main`；一切变更走 Pull Request。
7. 不得在仓库、日志、Issue 中写入密钥。

## 2. Agent 角色

| 角色 | 负责 | 可修改路径 | 不得做 |
|------|------|-----------|--------|
| 架构 Agent | 架构、接口契约、ADR | `docs/architecture/`, `src/tcm_aire/common/` | 绕过契约直连模块 |
| 数据 Agent | 采集、清洗、去标识、知识入库 | `src/tcm_aire/knowledge/`, `privacy/`, `database/` | 收录无授权资料 |
| 算法 Agent | 数学库与模型 | `src/tcm_aire/math/`, `syndrome/`, `pathogenesis/`, `formula/` | 修改安全模块 |
| 医学安全 Agent | 禁忌、毒性、相互作用、红旗规则 | `src/tcm_aire/safety/` | 放宽规则而无医学文献依据 |
| 验证 Agent | 疗效验证、基线对照、报告 | `src/tcm_aire/validation/`, `reports/` | 事后修改分析计划 |
| 进化 Agent | 自动研究任务与升级提案 | `src/tcm_aire/evolution/`, `research/` | 批准自己的提案 |
| 审核 Agent | 独立代码与医学审查 | 仅评论，不提交代码 | 审核自己写的代码 |

人类维护者拥有最终合并权；医学审核委员会（人类）拥有临床相关决定的唯一权力。

## 3. 协作流程

```
Issue（任务卡） → 认领（标注 agent:<名称>） → 分支 agent/<名称>/<issue号>-<简述>
  → 实现 + 测试 → PR（填写模板） → CI 全绿 → 审核 Agent 复查 → 人类维护者合并
```

- **四眼原则**：实现者与审核者必须是不同 Agent 或不同人。
- 涉及 `safety/`、`governance/`、`privacy/`、`.github/workflows/` 的 PR 需额外一名人类维护者批准（见 `CODEOWNERS`）。
- 冲突处理：同一文件同时只允许一个 Agent 持有修改任务；以 Issue 认领为准。

## 4. 每个 PR 必须包含

- 关联 Issue 与变更动机
- 测试（新增功能必须有测试；数学函数必须有数值正确性测试）
- 若涉及医学知识：出处（典籍/文献/指南）与授权
- 若涉及模型：评估指标与基线对照
- 安全自查清单（见 PR 模板）

## 5. 提交信息格式

```
<类型>(<模块>): <简述>

类型：feat | fix | docs | test | refactor | data | model | safety | ci
模块：knowledge | math | syndrome | pathogenesis | formula | safety | validation | evolution | governance | privacy | research | dashboard
```

AI Agent 的提交需在末尾注明 `Co-Authored-By: <Agent 名称>`。

## 6. Agent 自检清单（每次提交前）

- [ ] `pytest -q` 全部通过
- [ ] `python -m tcm_aire.privacy.phi_scanner .` 无告警
- [ ] 未触碰红线路径，或已请求人类审核
- [ ] 新增知识条目均有出处与授权
- [ ] 文档已同步更新

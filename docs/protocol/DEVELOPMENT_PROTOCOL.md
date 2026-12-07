# 统一开发协议 V1.0

适用于所有人类与 AI 贡献者。与 [AGENTS.md](../../AGENTS.md) 冲突时以更严格者为准。

## 1. 技术基线
- 语言：Python ≥ 3.11；数学库仅依赖标准库 + NumPy（可选）。
- 数据库：SQLite（V1.x），SQL 保持 PostgreSQL 兼容。
- 打包：`pyproject.toml`，源码在 `src/tcm_aire/`。
- 测试：pytest；覆盖率目标：`math`、`safety`、`governance`、`privacy` ≥ 90%。
- 风格：ruff（lint + format），类型标注必填，公开函数必须有 docstring（中英文均可）。

## 2. 模块契约
所有 L3 模块对外只暴露：
```python
def run(request: ModuleRequest) -> ModuleResult
```
`ModuleResult` 必含：`module`, `version`, `outputs`, `evidence`（证据链）, `uncertainty`, `safety`（M6 检查结果）, `disclaimer`。
定义见 `src/tcm_aire/common/contracts.py`。新增字段只能向后兼容地添加。

## 3. 分支与版本
- `main`：受保护，只接受 PR；需 CI 全绿 + ≥1 审核。
- 分支命名：`agent/<名称>/<issue>-<简述>` 或 `human/<用户名>/<issue>-<简述>`；自动任务：`auto/<任务>/<日期>`。
- 发布：`vMAJOR.MINOR.PATCH` 标签；模型版本独立于代码版本，记录在 `model_registry`。

## 4. 数据协议
1. 新数据源先登记 `source` 与 `license`，提交授权证明链接。
2. 原始数据不入仓；入仓的仅为结构化、公有领域或已授权数据，或合成数据。
3. 任何 `case_record` 必须是去标识化数据，并通过 PHI 扫描；年龄 >89 归并为 "90+"，日期仅保留到年或相对天数。
4. 数据集以内容哈希版本化，禁止原地修改。

## 5. 模型协议
1. 每个模型必须有：模型卡（用途、限制、训练数据、指标）、基线对照、M7 验证报告。
2. 预注册：评估指标和阈值在训练前写入 `model_evaluation.plan`，事后不得修改。
3. 指标低于基线 → 不得晋级。
4. 晋级/回滚只能通过 `governance.release_gate` 执行并写审计日志。

## 6. 医学内容协议
- 经典引用注明典籍、篇章、条文号与版本。
- 现代医学内容注明指南/文献（DOI 或 PMID）。
- 流派分歧并存记录，不强行统一。
- 安全规则的放宽必须附文献依据，并经医学安全 Agent + 人类审核。

## 7. 自动化协议
- 自动任务只写 `reports/` 与 `auto/*` 分支，通过 PR 合入。
- 自动任务使用最小权限 `GITHUB_TOKEN`；无临床相关环境的访问权。
- 任务失败须在看板标红，连续 3 次失败自动开 Issue。

## 8. 审查协议
- 架构级变更需 ADR（`docs/architecture/adr/NNNN-标题.md`）。
- 版本里程碑（V1.0、V1.1…）需提交独立外部复查（如 ChatGPT、人类专家），复查意见与处理记录存于 `docs/review/`。

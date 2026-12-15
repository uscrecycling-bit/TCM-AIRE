# 更新日志

## V1.6 — 安全规则库（M6）
- 古籍规则：十八反（含后世扩展标注）、十九畏、妊娠服药禁忌歌、本经下品“多毒”提示
- 现代规则：含马兜铃酸药材监管（关木通、广防己、青木香等）与古名品种鉴别（防己、通草、细辛），逐条附出处
- 药名经 herb_aliases 规范化后匹配；规则写入 herb_contraindication
- 仲景 291 方全面审查：十八反 4 方（甘遂半夏汤、赤丸、附子粳米汤、栝蒌瞿麦丸）、十九畏 2 方

## V1.5 — 张仲景知识图谱与仲景辨证模型 v1
- 知识图谱（伤寒 + 金匮 + 本经）：1,732 节点 / 6,174 边，导出 JSON/CSV；配伍、药对、方族、方证统计报告
- zhongjing-syndrome-v1（研究态）：六经 70.6%（基线 42.1%）、方证 41.1%（基线 29.8%），均显著优于基线
- 首个经 release_gate 登记的模型；模型卡 docs/models/zhongjing-syndrome-v1.md

## V1.4 — 金匮要略、神农本草经、难经入库
- 金匮 25 篇 595 条 178 方；本经 363 药；难经 81 难；药名规范表；迁移 003

## V1.3（进行中）— 统一评测框架
- 统一病例输入格式 `common/case_schema.py`（四诊分区、缺失诊法显式记录）
- 固定题库：方证对应（124 题）、六经归属（330 题），哈希预登记
- 适配器：随机/规则基线、任意 OpenAI 兼容接口模型；模型登记需核实许可证
- 指标：准确率+CI、Macro-F1、无效率、不安全输出率；配对 McNemar + BH 校正；排行榜与看板
- 训练数据防泄漏检查 leakcheck；Benchmark 手动工作流

## V1.2（进行中）— 舌象优先（远程场景：舌可拍照，脉无法远程采集）
- 新增 `tcm_aire.tongue`：用完即删接收层（同意校验、去 EXIF/GPS、覆写删除、无痕审计）、拍摄质量检查与重拍建议、
  统一舌象标签体系（含 TCM-Tongue 数据集标签映射）、Lab 颜色特征基线
- 古籍舌象抽取 `extract_tongue`，《伤寒论》7 条舌象入库（clause_finding.tongue）
- 辨证模型新增缺切诊模式：未采集诊法按“未知”处理并提高不确定度
- 舌象数据集登记 `config/datasets/tongue.yaml`；CI 禁止在 data/ 提交图片
- 设计文档 `docs/design/TONGUE_IMAGE_V1.md`

## V1.1（进行中）— 知识库首批数据：《伤寒论》宋本
- 新增 `data/classics/shanghanlun/`：398 条、113 方、85 味药（CC BY-SA 4.0）
- 新增 `knowledge.classic_parser`：药物剂量、方名、方证关系、症状、脉象解析
- 新增 `scripts/ingest_shanghanlun.py`、`knowledge.load_classics`、迁移 `002_classics.sql`
- 新增症状词表与宋本方名核对清单（`config/lexicon/`、`config/classics/`）
- 数据库连接改为按序执行迁移（`schema_migration` 表）
- PHI 扫描覆盖 `.jsonl`，并修正把 git 哈希误判为手机号的问题
- 看板新增知识库统计

## V1.0 — 架构基线
- 系统总体架构、数据库结构、数学库、治理闸门、隐私扫描、AGENTS.md、开发协议、CI/CD 与研究工作流

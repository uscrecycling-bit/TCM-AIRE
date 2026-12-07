# 更新日志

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

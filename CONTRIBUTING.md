# 贡献指南

1. 阅读 [AGENTS.md](AGENTS.md)、[统一开发协议](docs/protocol/DEVELOPMENT_PROTOCOL.md)、[医疗安全政策](docs/safety/MEDICAL_SAFETY_POLICY.md)。
2. 从 Issue 认领任务，按命名规则建分支。
3. 本地运行：
   ```bash
   pip install -e ".[dev]"
   ruff check src tests scripts
   pytest -q
   python -m tcm_aire.privacy.phi_scanner .
   ```
4. 提交 PR 并完整填写模板。

**永远不要**提交真实病例、患者信息或授权不明的资料。医学内容必须标注出处。

# 《傷寒論》宋本結構化數據 V1.1

> 研究用途，不構成診療建議。全部為**自動抽取**（`needs_review: true`），須經中醫專家複核後才能用於模型訓練或評估。

## 內容

| 文件 | 條數 | 說明 |
|------|------|------|
| `clauses.jsonl` | 398 | 條文：繁體（異體字已規範）、簡體、篇名、六經、方證關係、症狀、脈象、底本原文 |
| `formulas.jsonl` | 113 | 方劑：組成、**原文劑量**、炮製、煎服法原文、首見條文 |
| `herbs.jsonl` | 85 | 藥物：出現於多少方、所在方劑 |
| `MANIFEST.json` | — | 底本 commit、生成時間、統計、核對結果、SHA-256 |

六經分佈：太陽 178、陽明 84、少陽 10、太陰 8、少陰 45、厥陰 56、霍亂 10、陰陽易差後勞復 7。

## 方證關係 `relation`

`主之` · `宜` · `與` · `可與` · `不可與`（禁用關係，如第 17 條“酒客不可與桂枝湯”）· `屬` · `提及`

## 處理說明

- **底本**：[medicalcloud/shokanron](https://github.com/medicalcloud/shokanron)（宋本，趙開美翻刻本系統），日本新字體經 OpenCC `jp2t` 轉繁體、`t2s` 轉簡體；再規範 眞→真、呉→吳、鷄→雞、倶→俱、沈→沉 等。
- **底本漏錄的方**：第 149 條半夏瀉心湯、第 243 條吳茱萸湯的組成，取自底本校注所引維基文庫宋本，記錄於 `supplemented_from`。
- **方名**：以 `config/classics/shanghanlun_formulas.yaml` 核對清單比對，114 個方名全部對上（禹餘糧丸宋本原缺組成）。底本異寫保留在 `name_source`。
- **劑量**：只保留原文（如“三兩”“十八銖”“各十分”“等分”），**不做現代克數折算**——漢代度量衡折算存在學術爭議，須專家另行標註依據。`amount_text: null` 表示原文未載。
- **症狀**：按 `config/lexicon/symptoms_shanghanlun.yaml` 詞表最長優先匹配，否定形式（無汗、不惡寒、不渴）單獨列出；抽取前先屏蔽方名與治法用語。或然症（“或……”）未與主症區分。
- **脈象**：“脈浮緊”拆為 浮、緊。

## 重新生成

```bash
git clone --depth 1 https://github.com/medicalcloud/shokanron /tmp/shokanron
pip install opencc
python scripts/ingest_shanghanlun.py /tmp/shokanron     # 生成本目錄
python -m tcm_aire.knowledge.load_classics              # 載入 database/knowledge.sqlite
```

## 授權與署名

古籍原文屬公有領域。底本整理者新增的句讀與元數據為 CC BY-SA 4.0，故本目錄數據整體以 **CC BY-SA 4.0** 發布。

署名：傷寒論（宋本）原文・注・現代語訳（Hideaki Takata） https://github.com/medicalcloud/shokanron

本目錄不收錄底本的校異說明與日文/英文譯文。

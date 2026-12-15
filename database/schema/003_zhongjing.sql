-- TCM-AIRE 数据库迁移 003：仲景全书、神农本草经、难经；药名规范化
-- 依赖 001、002。

-- 底本药名写法 → 规范药名（config/classics/herb_aliases.yaml）
CREATE TABLE herb_alias (
    raw_name        TEXT PRIMARY KEY,
    canonical_id    TEXT NOT NULL REFERENCES term(term_id),   -- herb:<规范名>
    bencao_name     TEXT,                                     -- 本经条目名（孙辑本写法），可空
    certainty       TEXT NOT NULL CHECK (certainty IN ('high','uncertain')),
    note            TEXT
);

-- 《神农本草经》药物条目
CREATE TABLE bencao_drug (
    bencao_id       TEXT PRIMARY KEY,          -- 'bencao:1-003'
    name_trad       TEXT NOT NULL,
    name_simp       TEXT NOT NULL,
    grade           TEXT NOT NULL CHECK (grade IN ('上品','中品','下品')),
    tastes          TEXT,                      -- JSON 数组：["甘"]
    nature          TEXT,                      -- 平 / 微寒 / 溫 …
    toxicity_note   TEXT,
    indications_trad TEXT,
    indications_simp TEXT,
    aliases         TEXT,                      -- JSON 数组（一名）
    habitat         TEXT,
    long_term_use_claim INTEGER NOT NULL DEFAULT 0 CHECK (long_term_use_claim IN (0,1)),
    source_id       TEXT NOT NULL REFERENCES source(source_id),
    license_id      TEXT NOT NULL REFERENCES license(license_id)
);

-- 规范药物 ↔ 本经条目
CREATE TABLE herb_bencao (
    herb_id         TEXT NOT NULL REFERENCES term(term_id),
    bencao_id       TEXT NOT NULL REFERENCES bencao_drug(bencao_id),
    certainty       TEXT NOT NULL CHECK (certainty IN ('high','uncertain')),
    PRIMARY KEY (herb_id, bencao_id)
);

CREATE INDEX idx_classic_clause_book ON classic_clause(book);
CREATE INDEX idx_formula_herb_herb ON formula_herb(herb_id);

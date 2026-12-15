-- TCM-AIRE 数据库迁移 002：经典条文（V1.1 起，首批《伤寒论》宋本）
-- 依赖 001_core.sql。

ALTER TABLE term ADD COLUMN name_zh_simp TEXT;

CREATE TABLE classic_clause (
    clause_id       TEXT PRIMARY KEY,          -- 'shanghanlun:song:012'
    book            TEXT NOT NULL,             -- '傷寒論'
    edition         TEXT NOT NULL,             -- '宋本（趙開美翻刻本系統）'
    clause_no       INTEGER NOT NULL,
    chapter         TEXT NOT NULL,             -- 篇名（繁体）
    channel         TEXT,                      -- 六经/篇类：太陽 陽明 少陽 太陰 少陰 厥陰 霍亂 …
    text_trad       TEXT NOT NULL,
    text_simp       TEXT NOT NULL,
    needs_review    INTEGER NOT NULL DEFAULT 1 CHECK (needs_review IN (0,1)),
    source_id       TEXT NOT NULL REFERENCES source(source_id),
    license_id      TEXT NOT NULL REFERENCES license(license_id),
    UNIQUE (book, edition, clause_no)
);

-- 条文与方剂的关系：主之 / 宜 / 與 / 可與 / 不可與 / 屬 / 提及
CREATE TABLE clause_formula (
    clause_id       TEXT NOT NULL REFERENCES classic_clause(clause_id),
    formula_id      TEXT NOT NULL REFERENCES formula(formula_id),
    relation        TEXT NOT NULL CHECK (relation IN ('主之','宜','與','可與','不可與','屬','提及','方')),
    seq             INTEGER NOT NULL,          -- 在条文中出现的顺序
    PRIMARY KEY (clause_id, formula_id, relation, seq)
);

-- 条文中自动抽取的症状与脉象（needs_review=1 直到专家复核）
CREATE TABLE clause_finding (
    clause_id       TEXT NOT NULL REFERENCES classic_clause(clause_id),
    term_id         TEXT NOT NULL REFERENCES term(term_id),
    finding_type    TEXT NOT NULL CHECK (finding_type IN ('symptom','pulse','tongue')),
    method          TEXT NOT NULL,             -- 'rule+lexicon_v1.1' / 'expert'
    needs_review    INTEGER NOT NULL DEFAULT 1 CHECK (needs_review IN (0,1)),
    PRIMARY KEY (clause_id, term_id, finding_type)
);

CREATE INDEX idx_clause_channel ON classic_clause(channel);
CREATE INDEX idx_clause_formula_formula ON clause_formula(formula_id);
CREATE INDEX idx_clause_finding_term ON clause_finding(term_id);

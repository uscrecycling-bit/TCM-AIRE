-- TCM-AIRE 数据库结构 V1.0
-- 目标：SQLite（V1.x），语法保持 PostgreSQL 兼容。
-- 约定：所有知识表必须带 source_id 与 license_id；时间用 ISO-8601 文本（UTC）。

PRAGMA foreign_keys = ON;

-- ========== 出处与授权 ==========
CREATE TABLE license (
    license_id      TEXT PRIMARY KEY,          -- 如 'public-domain', 'CC-BY-4.0'
    name            TEXT NOT NULL,
    url             TEXT,
    allows_redistribution INTEGER NOT NULL CHECK (allows_redistribution IN (0,1)),
    notes           TEXT
);

CREATE TABLE source (
    source_id       TEXT PRIMARY KEY,          -- 如 'shanghanlun-song-edition'
    title           TEXT NOT NULL,
    source_type     TEXT NOT NULL CHECK (source_type IN ('classic','guideline','paper','database','dataset','expert','synthetic')),
    author          TEXT,
    edition         TEXT,
    year            INTEGER,
    identifier      TEXT,                      -- DOI / PMID / ISBN / URL
    license_id      TEXT NOT NULL REFERENCES license(license_id),
    created_at      TEXT NOT NULL
);

-- ========== 术语与标准映射 ==========
CREATE TABLE term (
    term_id         TEXT PRIMARY KEY,
    name_zh         TEXT NOT NULL,
    name_en         TEXT,
    category        TEXT NOT NULL CHECK (category IN ('symptom','tongue','pulse','syndrome','pathogenesis','therapy','herb','formula','disease','other')),
    definition      TEXT,
    school          TEXT,                      -- 流派，可空
    source_id       TEXT NOT NULL REFERENCES source(source_id),
    license_id      TEXT NOT NULL REFERENCES license(license_id)
);

CREATE TABLE term_mapping (
    term_id         TEXT NOT NULL REFERENCES term(term_id),
    standard        TEXT NOT NULL,             -- 'GB/T16751', 'GB/T20348', 'ICD-11-TM', 'ICD-10', 'SNOMED'
    code            TEXT NOT NULL,
    match_type      TEXT NOT NULL CHECK (match_type IN ('exact','broad','narrow','related')),
    PRIMARY KEY (term_id, standard, code)
);

-- ========== 知识实体 ==========
CREATE TABLE symptom (
    symptom_id      TEXT PRIMARY KEY REFERENCES term(term_id),
    diagnostic_method TEXT NOT NULL CHECK (diagnostic_method IN ('望','闻','问','切')),
    is_red_flag     INTEGER NOT NULL DEFAULT 0 CHECK (is_red_flag IN (0,1))
);

CREATE TABLE syndrome (
    syndrome_id     TEXT PRIMARY KEY REFERENCES term(term_id),
    parent_id       TEXT REFERENCES syndrome(syndrome_id),
    system          TEXT                       -- 八纲/脏腑/六经/卫气营血/三焦/气血津液
);

CREATE TABLE pathogenesis (
    pathogenesis_id TEXT PRIMARY KEY REFERENCES term(term_id),
    description     TEXT
);

CREATE TABLE herb (
    herb_id         TEXT PRIMARY KEY REFERENCES term(term_id),
    latin_name      TEXT,
    nature          TEXT,                      -- 寒热温凉平
    flavor          TEXT,                      -- 酸苦甘辛咸淡涩
    meridians       TEXT,                      -- 归经，逗号分隔
    toxicity        TEXT NOT NULL DEFAULT 'none' CHECK (toxicity IN ('none','mild','moderate','severe')),
    dose_min_g      REAL,
    dose_max_g      REAL,
    dose_source_id  TEXT REFERENCES source(source_id)
);

CREATE TABLE formula (
    formula_id      TEXT PRIMARY KEY REFERENCES term(term_id),
    origin_source_id TEXT REFERENCES source(source_id),
    therapy         TEXT
);

CREATE TABLE formula_herb (
    formula_id      TEXT NOT NULL REFERENCES formula(formula_id),
    herb_id         TEXT NOT NULL REFERENCES herb(herb_id),
    role            TEXT CHECK (role IN ('君','臣','佐','使')),
    dose_text       TEXT,                      -- 原文剂量，保持原样
    dose_g_modern   REAL,                      -- 现代折算，需注明折算依据
    source_id       TEXT NOT NULL REFERENCES source(source_id),
    PRIMARY KEY (formula_id, herb_id, source_id)
);

CREATE TABLE syndrome_symptom (
    syndrome_id     TEXT NOT NULL REFERENCES syndrome(syndrome_id),
    symptom_id      TEXT NOT NULL REFERENCES symptom(symptom_id),
    weight          REAL NOT NULL CHECK (weight BETWEEN 0 AND 1),
    necessity       TEXT NOT NULL DEFAULT 'supporting' CHECK (necessity IN ('primary','secondary','supporting','exclusive')),
    source_id       TEXT NOT NULL REFERENCES source(source_id),
    PRIMARY KEY (syndrome_id, symptom_id, source_id)
);

CREATE TABLE formula_syndrome (
    formula_id      TEXT NOT NULL REFERENCES formula(formula_id),
    syndrome_id     TEXT NOT NULL REFERENCES syndrome(syndrome_id),
    source_id       TEXT NOT NULL REFERENCES source(source_id),
    PRIMARY KEY (formula_id, syndrome_id, source_id)
);

CREATE TABLE herb_contraindication (
    rule_id         TEXT PRIMARY KEY,
    rule_type       TEXT NOT NULL CHECK (rule_type IN ('十八反','十九畏','妊娠禁忌','毒性剂量','中西药相互作用','特殊人群','其他')),
    herb_a          TEXT NOT NULL REFERENCES herb(herb_id),
    herb_b          TEXT REFERENCES herb(herb_id),
    drug_name       TEXT,                      -- 西药名（相互作用）
    population      TEXT,                      -- 孕妇/儿童/肝肾功能不全等
    severity        TEXT NOT NULL CHECK (severity IN ('caution','avoid','contraindicated')),
    evidence        TEXT,
    source_id       TEXT NOT NULL REFERENCES source(source_id)
);

CREATE TABLE pathogenesis_transition (
    from_state      TEXT NOT NULL REFERENCES term(term_id),
    to_state        TEXT NOT NULL REFERENCES term(term_id),
    prior_prob      REAL CHECK (prior_prob BETWEEN 0 AND 1),
    condition_text  TEXT,                      -- 传变条件（如 误治、失治）
    source_id       TEXT NOT NULL REFERENCES source(source_id),
    PRIMARY KEY (from_state, to_state, source_id)
);

-- ========== 研究数据（仅去标识化 / 合成） ==========
CREATE TABLE dataset (
    dataset_id      TEXT PRIMARY KEY,
    name            TEXT NOT NULL,
    content_hash    TEXT NOT NULL UNIQUE,      -- 快照哈希，不可原地修改
    is_synthetic    INTEGER NOT NULL CHECK (is_synthetic IN (0,1)),
    deidentified    INTEGER NOT NULL CHECK (deidentified = 1),
    ethics_ref      TEXT,                      -- 伦理批件编号（真实数据必填）
    source_id       TEXT NOT NULL REFERENCES source(source_id),
    license_id      TEXT NOT NULL REFERENCES license(license_id),
    created_at      TEXT NOT NULL
);

CREATE TABLE case_record (
    case_id         TEXT PRIMARY KEY,          -- 随机 ID，与任何外部病历号不可关联
    dataset_id      TEXT NOT NULL REFERENCES dataset(dataset_id),
    sex             TEXT CHECK (sex IN ('M','F','U')),
    age_band        TEXT,                      -- '0-9' ... '80-89', '90+'
    region_level1   TEXT,                      -- 仅省级
    visit_day       INTEGER                    -- 相对首诊天数
);

CREATE TABLE case_finding (
    case_id         TEXT NOT NULL REFERENCES case_record(case_id),
    visit_day       INTEGER NOT NULL,
    finding_type    TEXT NOT NULL CHECK (finding_type IN ('symptom','syndrome','formula','outcome','lab')),
    term_id         TEXT REFERENCES term(term_id),
    value_num       REAL,
    value_text      TEXT,
    PRIMARY KEY (case_id, visit_day, finding_type, term_id)
);

-- ========== 模型治理 ==========
CREATE TABLE model_registry (
    model_id        TEXT NOT NULL,             -- 如 'syndrome.baseline'
    version         TEXT NOT NULL,             -- 语义化版本
    module          TEXT NOT NULL CHECK (module IN ('syndrome','pathogenesis','formula','safety','validation','evolution')),
    status          TEXT NOT NULL CHECK (status IN ('draft','research','validated_research','clinical_candidate','clinical_approved','deprecated','rolled_back')),
    is_active       INTEGER NOT NULL DEFAULT 0 CHECK (is_active IN (0,1)),
    code_commit     TEXT NOT NULL,
    dataset_hash    TEXT,
    model_card_path TEXT NOT NULL,
    created_at      TEXT NOT NULL,
    PRIMARY KEY (model_id, version)
);

CREATE TABLE model_evaluation (
    eval_id         TEXT PRIMARY KEY,
    model_id        TEXT NOT NULL,
    version         TEXT NOT NULL,
    plan            TEXT NOT NULL,             -- 预注册的分析计划（JSON），训练前写入
    plan_hash       TEXT NOT NULL,
    metrics         TEXT,                      -- JSON
    baseline_metrics TEXT,                     -- JSON
    passed          INTEGER CHECK (passed IN (0,1)),
    report_path     TEXT,
    created_at      TEXT NOT NULL,
    FOREIGN KEY (model_id, version) REFERENCES model_registry(model_id, version)
);

CREATE TABLE review_decision (
    decision_id     TEXT PRIMARY KEY,
    model_id        TEXT NOT NULL,
    version         TEXT NOT NULL,
    from_status     TEXT NOT NULL,
    to_status       TEXT NOT NULL,
    reviewer        TEXT NOT NULL,
    reviewer_type   TEXT NOT NULL CHECK (reviewer_type IN ('human','agent','automation')),
    reviewer_credential TEXT,                  -- 临床晋级必须填写执业资质
    decision        TEXT NOT NULL CHECK (decision IN ('approve','reject','rollback')),
    rationale       TEXT NOT NULL,
    created_at      TEXT NOT NULL,
    FOREIGN KEY (model_id, version) REFERENCES model_registry(model_id, version)
);

-- ========== 运行与审计 ==========
CREATE TABLE research_run (
    run_id          TEXT PRIMARY KEY,
    cadence         TEXT NOT NULL CHECK (cadence IN ('daily','weekly','monthly','manual')),
    task            TEXT NOT NULL,
    status          TEXT NOT NULL CHECK (status IN ('running','succeeded','failed')),
    started_at      TEXT NOT NULL,
    finished_at     TEXT,
    summary         TEXT,                      -- JSON
    git_ref         TEXT
);

CREATE TABLE upgrade_proposal (
    proposal_id     TEXT PRIMARY KEY,
    run_id          TEXT REFERENCES research_run(run_id),
    target          TEXT NOT NULL,             -- 模块或模型
    rationale       TEXT NOT NULL,
    evidence        TEXT,                      -- JSON：指标对比
    pr_url          TEXT,
    status          TEXT NOT NULL CHECK (status IN ('proposed','accepted','rejected')),
    created_at      TEXT NOT NULL
);

CREATE TABLE audit_log (
    audit_id        INTEGER PRIMARY KEY AUTOINCREMENT,
    actor           TEXT NOT NULL,
    actor_type      TEXT NOT NULL CHECK (actor_type IN ('human','agent','automation')),
    action          TEXT NOT NULL,
    target          TEXT NOT NULL,
    detail          TEXT,
    prev_hash       TEXT,                      -- 哈希链，防篡改
    entry_hash      TEXT NOT NULL,
    created_at      TEXT NOT NULL
);

-- 审计日志只增不改
CREATE TRIGGER audit_log_no_update BEFORE UPDATE ON audit_log
BEGIN SELECT RAISE(ABORT, 'audit_log is append-only'); END;
CREATE TRIGGER audit_log_no_delete BEFORE DELETE ON audit_log
BEGIN SELECT RAISE(ABORT, 'audit_log is append-only'); END;

-- 每个 model_id 只能有一个生效版本
CREATE UNIQUE INDEX one_active_version ON model_registry(model_id) WHERE is_active = 1;

CREATE INDEX idx_term_category ON term(category);
CREATE INDEX idx_case_finding_term ON case_finding(term_id);

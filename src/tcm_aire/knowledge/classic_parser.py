"""经典条文解析器（V1.1：《伤寒论》宋本）。

纯函数，不做 I/O，便于测试。输入是已加句读的条文原文（繁体），输出结构化的
方剂、药物剂量、方证关系、症状与脉象。所有抽取结果都是**自动抽取，需专家复核**。

剂量只保留原文（如“三兩”“十八銖”），不做现代克数折算：汉代度量衡折算存在学术争议
（1 两约合 15.6 g 与约合 3 g 等不同主张），折算须由专家另行标注依据。
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

NUMERALS = "一二三四五六七八九十百半"
UNITS = ("方寸匕", "錢匕", "錢", "兩", "銖", "斤", "升", "合", "枚", "個", "箇", "分", "尺", "把", "株", "莖", "雞子大", "斗")
# 名称中自带数字的药物，避免被当成剂量切开
HERBS_WITH_NUMERALS = ("五味子", "太一禹餘糧")
# 字形规范化（OpenCC 输出中的异体字 → 常用繁体）
CHAR_NORMALIZE = str.maketrans({"眞": "真", "呉": "吳", "鷄": "雞", "衞": "衛", "竜": "龍", "倶": "俱", "沈": "沉"})

FORMULA_SUFFIX = ("湯", "散", "丸")
RELATION_PREFIXES = (  # 长的在前；值为规范化的方证关系
    ("不可與", "不可與"), ("不可服", "不可與"), ("不中與", "不可與"),
    ("可與", "可與"), ("宜服", "宜"), ("宜", "宜"), ("先與", "與"), ("更與", "與"), ("復與", "與"),
    ("當與", "與"), ("與", "與"), ("可服", "可與"), ("服", "與"), ("屬", "屬"), ("後以", "與"), ("當以", "與"),
    ("以", "與"),
)
PUNCT = "、。；，：！？"
PULSE_CHARS = "浮沉遲數緩緊弦滑澀濇細微洪大弱實虛促結代長短芤動伏散小"


@dataclass(frozen=True)
class HerbDose:
    herb: str
    amount_text: str          # 原文剂量，如“三兩”“一兩六銖”；空字符串表示原文未写
    processing: str = ""      # 炮制/修治，如“去皮”“炙”

    @property
    def raw(self) -> str:
        return f"{self.herb}{self.amount_text}" + (f"（{self.processing}）" if self.processing else "")


@dataclass
class FormulaBlock:
    name: str
    herbs: list[HerbDose]
    preparation: str          # “右N味……”煎服法原文
    name_method: str          # 'heading' | 'inferred_last_mentioned'
    indication: str = ""      # 附方标题后的主治文字（《金匮要略》附方）


@dataclass
class FormulaMention:
    name: str
    relation: str             # 主之 | 宜 | 與 | 可與 | 不可與 | 屬 | 提及
    negated: bool = False


@dataclass
class ClauseParse:
    text: str                 # 条文正文（不含方药）
    formulas: list[FormulaBlock] = field(default_factory=list)
    mentions: list[FormulaMention] = field(default_factory=list)


def _clean(s: str) -> str:
    return s.strip().rstrip("。").strip()


def parse_herb_line(line: str) -> list[HerbDose]:
    """解析药物行：以全角空格分隔，支持“各三兩”共用剂量。"""
    tokens = [t for t in re.split(r"[　\s]+", _clean(line)) if t]
    out: list[HerbDose] = []
    pending: list[tuple[str, str]] = []   # (药名, 本药自己的炮制)，剂量待后面的“各”给出
    for tok in tokens:
        procs = re.findall(r"（([^）]*)）", tok)
        processing = "、".join(procs)
        tok = re.sub(r"（[^）]*）", "", tok)
        shared = re.match(rf"^(.+?)各((?:[{NUMERALS}]+|等).*)$", tok)
        if shared:
            # 共用剂量；炮制只属于各自的药，不向前传播
            out += [HerbDose(n, "各" + shared.group(2), p) for n, p in pending]
            out.append(HerbDose(shared.group(1), "各" + shared.group(2), processing))
            pending = []
            continue
        if tok.endswith("等分") and len(tok) > 2:          # “礬石等分”（无“各”字）
            out += [HerbDose(n, "等分", p) for n, p in pending]
            out.append(HerbDose(tok[:-2], "等分", processing))
            pending = []
            continue
        name, amount = _split_name_amount(tok)
        if not amount:
            pending.append((name, processing))
            continue
        out += [HerbDose(n, "", p) for n, p in pending]
        pending = []
        out.append(HerbDose(name, amount, processing))
    out += [HerbDose(n, "", p) for n, p in pending]
    return out


def _split_name_amount(tok: str) -> tuple[str, str]:
    for special in HERBS_WITH_NUMERALS:
        if tok.startswith(special):
            return special, tok[len(special):]
    m = re.search(r"如.+大$", tok)
    if m and m.start() > 0:                     # 石膏如雞子大
        return tok[: m.start()], tok[m.start():]
    m = re.search(rf"[{NUMERALS}]", tok[1:])    # 从第 2 字起找数字，避免“半夏”的“半”
    if not m:
        return tok, ""
    start = m.start() + 1
    name, amount = tok[:start], tok[start:]
    for size in ("大者", "小者"):              # 附子大者一枚 → 附子 / 大者一枚
        if name.endswith(size) and len(name) > len(size):
            name, amount = name[: -len(size)], size + amount
    if not any(u in amount for u in UNITS):
        return tok, ""
    return name, amount


HAN = r"\u3400-\u4dbf\u4e00-\u9fff\U00020000-\U0002ebef"   # 含扩展 A/B（如“䗪”）
NAME_TAILS = r"主之|下之|小和之|微發汗|發汗|攻之|和之"


def _formula_names_in(text: str, known: frozenset[str] = frozenset()) -> list[FormulaMention]:
    """从条文正文中找出方名及其方证关系（按出现顺序）。

    known：已知方名集合（全书“××方”标题与核对清单）。若候选串以某个已知方名结尾，
    取最长的已知方名，以去掉混入的叙述文字。
    """
    out: list[FormulaMention] = []
    for seg in re.split(rf"[{PUNCT}]", text):
        seg = re.sub(r"（[^）]*）", "", seg).strip()
        m = (re.search(rf"([{HAN}]{{1,16}}?(?:湯|散|丸|蜜煎導))(主之|下之|方)?$", seg)
             or re.search(rf"([{HAN}]{{1,16}}?(?:湯|散|丸))({NAME_TAILS})", seg))
        if not m or seg[m.end(1):m.end(1) + 1] == "藥":
            continue
        name, tail = m.group(1), m.group(2) or ""
        head = seg[: m.start()]
        relation = "主之" if tail == "主之" else "提及"
        for pre, rel in RELATION_PREFIXES:
            if name.startswith(pre) and len(name) > len(pre) + 1:
                name = name[len(pre):]
                relation = relation if relation == "主之" else rel
                break
            if head.endswith(pre):
                relation = relation if relation == "主之" else rel
                break
        if known:
            hits = [k for k in known if name.endswith(k)]
            if hits:
                name = max(hits, key=len)
        if tail and tail not in ("主之", "方") and relation == "提及":
            relation = "與"
        if len(name) < 2 or name in ("湯", "散", "丸"):
            continue
        out.append(FormulaMention(name, relation, relation == "不可與"))
    return out


FORMULA_TAIL = r"(?:飲子|湯|散|丸|煎|酒|膏|飲|方)"
ANNOTATED_HEADING = re.compile(rf"^([{HAN}]{{2,20}}?{FORMULA_TAIL})(?:（[^）]*）)?[　\s:：]+(.+)$", re.S)


def _is_prep(s: str) -> bool:
    return s.startswith(("右", "上")) and "味" in s[:6]


def parse_clause(original: str, known: frozenset[str] = frozenset(),
                 annotated_headings: bool = False) -> ClauseParse:
    """original：某条“原文”部分（多段，空行分隔，繁体）。

    annotated_headings：允许带括注的方名标题（“××湯方（小品云…）”）和附方标题
    （“千金翼炙甘草湯（一云復脈湯）　治虛勞不足……”）。《伤寒论》保持关闭，
    以保证其数据与评测题库的哈希不变。
    """
    original = original.translate(CHAR_NORMALIZE)
    paras = [p.strip() for p in original.strip().split("\n\n") if p.strip()]
    text_parts: list[str] = []
    blocks: list[FormulaBlock] = []
    i = 0
    heading: str | None = None
    indication = ""
    while i < len(paras):
        p = paras[i]
        nxt = paras[i + 1] if i + 1 < len(paras) else ""
        head = p.rstrip("。")
        if annotated_headings:
            head = re.sub(r"（[^）]*）", "", head).strip()
            m = re.match(rf"^([{HAN}]{{2,16}})方[、，](.+)$", head)
            if m:                                   # “蛇床子散方、溫陰中坐藥。”
                heading, indication = m.group(1), m.group(2)
                i += 1
                continue
            if nxt.startswith(("右", "上")) and "味" in nxt[:6]:
                first, _, rest = p.partition("　")
                first = re.sub(r"（[^）]*）", "", first)
                if rest and re.fullmatch(rf"[{HAN}]{{2,16}}{FORMULA_TAIL}", first) and parse_herb_line(rest):
                    # “鼈甲煎丸方　鼈甲十二分（炙）……”“茯苓澤瀉湯（…）　茯苓半斤……”同行；药物炮制括注保留
                    heading, p = (first[:-1] if first.endswith("方") else first), rest
            m = ANNOTATED_HEADING.match(p)
            after2 = paras[i + 2] if i + 2 < len(paras) else ""
            if (m and not re.fullmatch(rf"[{HAN}]{{2,16}}方", head) and not _is_prep(nxt) and _is_prep(after2)
                    and not re.search(rf"[{NUMERALS}](?:{'|'.join(UNITS)})", m.group(2)[:12])):
                heading, indication = m.group(1), m.group(2).rstrip("。")
                i += 1
                continue
        after = paras[i + 2] if i + 2 < len(paras) else ""
        if (annotated_headings and re.fullmatch(rf"[{HAN}]{{2,16}}(?:湯|散|丸|煎)", head)
                and after.startswith(("右", "上")) and "味" in after[:6]):
            heading = head            # 不带“方”字的方名标题：“王不留行散”
            i += 1
            continue
        max_len = 16 if annotated_headings else 14
        if re.fullmatch(rf"[{HAN}]{{2,{max_len}}}方", head):
            heading = head[:-1]
            i += 1
            continue
        if nxt.startswith(("右", "上")) and "味" in nxt[:6]:
            herbs = parse_herb_line(p)
            shared = re.search(r"[右上][一二三四五六七八九十]+味、?(各[^、。]*?(?:分|兩|銖)|等分)", nxt)
            if shared and all(not h.amount_text for h in herbs):   # 剂量写在煎服法中：“右四味、各十分”“右三味、等分”
                herbs = [HerbDose(h.herb, shared.group(1), h.processing) for h in herbs]
            blocks.append(FormulaBlock(heading or "", herbs, nxt, "heading" if heading else "", indication))
            heading, indication = None, ""
            i += 2
            continue
        if not blocks:
            text_parts.append(p)
        i += 1

    text = "\n".join(text_parts)
    mentions = _formula_names_in(text, known)
    unnamed = [b for b in blocks if not b.name]
    if unnamed and mentions:
        # 没有标题的方块：依次取条文中最后提到的、尚未被命名的方名
        named = {b.name for b in blocks if b.name}
        candidates = [m.name for m in mentions if m.name not in named]
        for b, name in zip(reversed(unnamed), reversed(candidates), strict=False):
            b.name, b.name_method = name, "inferred_last_mentioned"
    for b in blocks:
        if not b.name_method:
            b.name_method = "unresolved"
    return ClauseParse(text, blocks, mentions)


def extract_pulses(text: str) -> list[str]:
    """脉象：把“脈浮緊”拆成 ['浮','緊']。"""
    found: list[str] = []
    for m in re.finditer(rf"脈(?:陰陽俱|陰陽|寸口|寸緩關|俱|皆)?([{PULSE_CHARS}]+)", text):
        run = m.group(1)
        j = 0
        while j < len(run):
            two = run[j:j + 2]
            if two in ("洪大", "微細", "沉細"):
                parts = [two] if two == "洪大" else list(two)
                j += 2
            else:
                parts = [run[j]]
                j += 1
            for q in parts:
                if q not in found:
                    found.append(q)
    return found


def match_lexicon(text: str, lexicon: list[str]) -> list[str]:
    """最长优先、不重叠的词表匹配。词表中显式列出否定形式（如“無汗”“不惡寒”），
    以保证“不惡寒”不会被误抽为“惡寒”。"""
    terms = sorted(set(lexicon), key=len, reverse=True)
    taken = [False] * len(text)
    hits: list[tuple[int, str]] = []
    for t in terms:
        start = 0
        while (k := text.find(t, start)) != -1:
            if not any(taken[k:k + len(t)]):
                for x in range(k, k + len(t)):
                    taken[x] = True
                hits.append((k, t))
            start = k + 1
    seen: list[str] = []
    for _, t in sorted(hits):
        if t not in seen:
            seen.append(t)
    return seen


# ---------- 舌象 ----------
# 规范化特征码：舌色 / 舌態 / 苔色 / 苔質 / 舌面（润燥）
_TONGUE_BODY_COLOR = {"淡": "淡", "紅": "紅", "絳": "絳", "青": "青", "紫": "紫"}
_COAT_COLOR = {"白": "白", "黃": "黃", "黑": "黑", "灰": "灰"}
_COAT_QUALITY = {"滑": "滑", "膩": "膩", "厚": "厚", "薄": "薄", "剝": "剝"}
_SURFACE = {"燥": "燥", "乾": "乾", "潤": "潤"}
_MOTION = {"強": "強", "縱": "縱", "痿": "痿", "卷": "卷", "難言": "難言"}


def extract_tongue(text: str) -> list[dict]:
    """抽取舌象片段及规范化特征。

    返回 [{"phrase": "舌上白胎滑", "features": ["苔色:白", "苔質:滑"]}, ...]
    “胎”是古籍“苔”的写法。“舌上如胎”（似苔非苔）记为 苔質:如胎。
    """
    out: list[dict] = []
    for m in re.finditer(r"舌[上本]?[^、。；，：（）]{0,6}", text):
        phrase = m.group(0)
        rest = phrase[1:]
        feats: list[str] = []
        if "如胎" in rest:
            feats.append("苔質:如胎")
        elif "胎" in rest or "苔" in rest:
            k = max(rest.find("胎"), rest.find("苔"))
            before, after = rest[:k], rest[k + 1:]
            feats += [f"苔色:{v}" for c, v in _COAT_COLOR.items() if c in before]
            feats += [f"苔質:{v}" for c, v in _COAT_QUALITY.items() if c in after or c in before]
            if not any(f.startswith(("苔色", "苔質")) for f in feats):
                feats.append("苔:有")
        else:
            body = rest.lstrip("上本")
            if body[:1] in _TONGUE_BODY_COLOR:
                feats.append(f"舌色:{_TONGUE_BODY_COLOR[body[:1]]}")
            elif body[:1] == "黃":   # 古籍“舌黃”未分舌质或舌苔，后世注家多解为苔黄
                feats.append("舌苔色未分:黃")
            feats += [f"舌態:{v}" for c, v in _MOTION.items() if c in body[:3]]
        surface = [v for c, v in _SURFACE.items() if c in rest[:4]]
        if "燥" in surface:
            surface = ["燥"]      # “乾燥”只记一次
        feats += [f"舌面:{v}" for v in surface]
        if feats:
            out.append({"phrase": phrase, "features": list(dict.fromkeys(feats))})
    return out

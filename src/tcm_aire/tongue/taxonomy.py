"""舌象标签体系（V1.2）。

统一编码 = 古籍抽取（knowledge.classic_parser.extract_tongue）与图像模型共用的标签，
这样“条文中的舌象”和“照片中的舌象”可以在同一套特征上对齐。
外部数据集的标签通过 DATASET_MAPPINGS 映射进来，映射不了的保留为 unmapped。
"""

from __future__ import annotations

TAXONOMY: dict[str, list[str]] = {
    "舌色": ["淡白", "淡紅", "紅", "絳", "青", "紫"],
    "舌形": ["胖大", "瘦薄", "齒痕", "裂紋", "點刺", "老", "嫩"],
    "舌態": ["強", "痿", "縱", "卷", "顫動", "歪斜", "難言"],
    "苔色": ["白", "黃", "灰", "黑"],
    "苔質": ["薄", "厚", "潤", "滑", "燥", "膩", "腐", "剝", "如胎"],
    "舌面": ["潤", "燥", "乾"],
    "局部": ["舌尖紅", "舌邊齒痕", "腎區凹陷", "腎區凸起", "肝膽區凹陷", "肝膽區凸起",
             "脾胃區凹陷", "心肺區凹陷", "心肺區凸起"],
}

ALL_CODES = {f"{k}:{v}" for k, vs in TAXONOMY.items() for v in vs}

# TCM-Tongue（Jin et al., 2025；Dryad doi:10.5061/dryad.1c59zw48r）的 20 个标签
DATASET_MAPPINGS: dict[str, dict[str, str | None]] = {
    "tcm_tongue_2025": {
        "Healthy tongue": None,                # 不是单一特征，作为“正常”参照
        "Tongue with peeling coating": "苔質:剝",
        "Red tongue": "舌色:紅",
        "Purple tongue": "舌色:紫",
        "Chubby tongue": "舌形:胖大",
        "Thin tongue": "舌形:瘦薄",
        "Red dot tongue": "舌形:點刺",
        "Cracked tongue": "舌形:裂紋",
        "Dentate tongue": "舌形:齒痕",
        "White-coated tongue": "苔色:白",
        "Yellow-coated tongue": "苔色:黃",
        "Black-coated tongue": "苔色:黑",
        "Smooth-coated tongue": "苔質:剝",     # 光滑无苔（镜面舌）归入剥苔谱系，待专家确认
        "Sunken kidney area": "局部:腎區凹陷",
        "Protruding kidney area": "局部:腎區凸起",
        "Concave liver/gallbladder area": "局部:肝膽區凹陷",
        "Protruding liver/gallbladder area": "局部:肝膽區凸起",
        "Sunken spleen/stomach area": "局部:脾胃區凹陷",
        "Sunken heart/lung area": "局部:心肺區凹陷",
        "Protruding heart/lung area": "局部:心肺區凸起",
    },
}

# 古籍抽取码 → 统一码（古籍写法较粗，部分无法一一对应）
CLASSIC_TO_TAXONOMY = {
    "苔:有": None,
    "舌苔色未分:黃": None,     # 古籍未分舌质舌苔，不强行归类
}


def map_label(dataset: str, label: str) -> str | None:
    code = DATASET_MAPPINGS[dataset].get(label)
    if code is not None and code not in ALL_CODES:
        raise ValueError(f"mapping produced unknown code {code}")
    return code

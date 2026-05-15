"""
Utility scoring for the exchange-argument sort.

U(school, major) = w_tier × tier_score
                 + w_city × city_score
                 + w_major × major_type_score

Exchange argument guarantee: optimal slot ordering = descending U.
(Proof: for independent admission events, E[U(A before B)] > E[U(B before A)] iff U_A > U_B)

Major classification: specialist vs generalist
  specialist  = career path requires this specific degree (licensed professions)
  generalist  = school tier dominates; major is transferable credential
  semi        = strong professional path but license not strictly required
"""

from dataclasses import dataclass, field
from typing import Optional

# ── Major type classification ─────────────────────────────────────────────
# Key = level3_name (from raw_json) or sp_name keyword
# Determined by: does China have a mandatory 职业资格证书 tied to this major?

SPECIALIST_LEVEL3 = {
    # 医学 — 执业医师/护士证
    '临床医学类', '口腔医学类', '中医学类', '中西医结合类',
    '针灸推拿类', '护理学类',
    # 药学 — 执业药师
    '药学类', '中药学类',
    # 法学 — 法律职业资格
    '法学类',
    # 建筑/土木 — 注册建筑师/结构工程师/建造师
    '建筑类', '土木类',
    # 教育 — 教师资格证 (师范类)
    '教育学类',
    # 医学技术
    '医学技术类',
}

SEMI_SPECIALIST_LEVEL3 = {
    # 会计 — CPA路径强但非必须
    '财务会计类', '会计学类',
    # 城乡规划 — 注册规划师
    '城乡规划类',
    # 测绘 — 测绘资质
    '测绘类',
    # 卫生检验/公共卫生
    '公共卫生与预防医学类',
}

# Everything else → generalist
# (计算机/电子/机械/材料/化工/经管/文史哲/理学/传媒 等)

SPECIALIST_KEYWORDS = {
    '临床', '口腔', '中医', '针灸', '护理', '助产',
    '药学', '中药', '法学', '建筑学', '土木工程',
    '师范', '教育学',
}

def classify_major(level3_name: str, sp_name: str) -> str:
    """
    Returns 'specialist', 'semi', or 'generalist'.
    level3_name from raw_json; sp_name is the specific major name.
    """
    if level3_name in SPECIALIST_LEVEL3:
        return 'specialist'
    if level3_name in SEMI_SPECIALIST_LEVEL3:
        return 'semi'
    # Keyword fallback on sp_name
    for kw in SPECIALIST_KEYWORDS:
        if kw in sp_name:
            return 'specialist'
    return 'generalist'


# ── Specialty school domain-leader bonus ──────────────────────────────────
#
# These schools are industry leaders in their domain despite not holding a
# 985/211 label.  When a student's major_keywords overlap a school's specialty,
# the bonus is added to tier_score before computing effective_tier.
#
# Rationale: 本科 tier_score = 0.30.  Adding 0.35 lifts a 政法 school to ~0.65,
# comparable to mid-211 prestige for law-focused students — which reflects
# actual graduate outcomes and bar-exam pass rates.
#
# Keyword matching: partial containment (student_kw ⊆ school_kw or vice-versa).
# Only applies when prefs.target_major_keywords is non-empty.

SPECIALTY_SCHOOLS: dict[int, dict[str, float]] = {

    # ── 政法类 (五院四系) ──────────────────────────────────────────────────
    # 本科 (0.30) → boosted to ~0.65 for law queries
    # Invariant: boosted_tier = 0.30 + bonus must stay below 211 minimum effective_tier
    # (0.75 × 0.80 = 0.60).  So bonus < 0.30 for all 本科 schools.
    180:  {'法学': 0.28, '法律': 0.28, '知识产权': 0.28, '国际法': 0.28,
            '刑事': 0.28, '民商法': 0.28, '侦查': 0.28, '诉讼': 0.28},   # 西南政法大学
    323:  {'法学': 0.28, '法律': 0.28, '知识产权': 0.28, '国际法': 0.28,
            '刑事': 0.28, '民商法': 0.28, '诉讼': 0.28},                   # 华东政法大学
    376:  {'法学': 0.25, '法律': 0.25, '知识产权': 0.23, '刑事': 0.23},   # 西北政法大学
    1011: {'法学': 0.18, '法律': 0.18},                                    # 上海政法学院

    # ── 财经类 ────────────────────────────────────────────────────────────
    # 本科 (0.30) → boosted to ~0.55-0.58 for finance/economics queries
    229:  {'金融': 0.28, '经济': 0.28, '会计': 0.28, '财务': 0.28,
            '统计': 0.25, '贸易': 0.25, '财经': 0.28},                     # 东北财经大学
    175:  {'金融': 0.25, '经济': 0.25, '会计': 0.25, '财务': 0.25,
            '统计': 0.22, '财经': 0.25},                                    # 江西财经大学
    164:  {'金融': 0.25, '经济': 0.25, '会计': 0.25, '财务': 0.25,
            '财经': 0.25},                                                   # 南京财经大学
    258:  {'金融': 0.22, '经济': 0.22, '会计': 0.22, '财务': 0.22},        # 浙江财经大学
    84:   {'金融': 0.22, '经济': 0.22, '会计': 0.22, '财务': 0.22},        # 天津财经大学

    # ── 外语类 ────────────────────────────────────────────────────────────
    # 本科 (0.30) → boosted to ~0.55-0.58 for language queries
    290:  {'英语': 0.28, '翻译': 0.28, '日语': 0.28, '法语': 0.28,
            '德语': 0.28, '外语': 0.28, '国际': 0.22, '西班牙': 0.28},    # 广东外语外贸大学
    193:  {'英语': 0.28, '翻译': 0.28, '日语': 0.28, '法语': 0.28,
            '外语': 0.28, '国际': 0.22},                                    # 四川外国语大学
    87:   {'英语': 0.25, '翻译': 0.25, '日语': 0.25, '法语': 0.25,
            '外语': 0.25, '国际': 0.20},                                    # 天津外国语大学
    216:  {'英语': 0.25, '翻译': 0.25, '日语': 0.25, '外语': 0.25},        # 大连外国语大学
    373:  {'英语': 0.22, '翻译': 0.22, '日语': 0.22, '外语': 0.22},        # 西安外国语大学

    # ── 医学类 (非双一流/非211 但省级强校) ───────────────────────────────
    # 本科 (0.30) → boosted to ~0.50-0.55 for medical queries
    168:  {'临床': 0.25, '口腔': 0.22, '医学': 0.22, '护理': 0.18,
            '药学': 0.18},                                                   # 南京医科大学
    178:  {'临床': 0.22, '口腔': 0.20, '医学': 0.20, '护理': 0.18},        # 重庆医科大学
    295:  {'临床': 0.20, '口腔': 0.18, '医学': 0.18},                       # 广州医科大学
}


EXTRA_DOMAIN_LEADER_SCHOOLS: dict[int, set[str]] = {
    # 211/双一流 already have tier prestige; this list lets major-first scoring
    # still recognise domain strength as专业匹配质量, not just school tier.
    569: {'法学', '法律', '知识产权', '国际法', '刑事', '民商法', '诉讼'},  # 中国政法大学
    414: {'法学', '法律', '知识产权', '国际法', '刑事', '民商法', '诉讼'},  # 中南财经政法大学
}


def _keyword_overlap(student_kw: str, school_kw: str) -> bool:
    return bool(student_kw and school_kw and (student_kw in school_kw or school_kw in student_kw))


def _specialty_bonus(school_id: int, target_major_keywords: list) -> float:
    """
    Returns the specialty boost for this school given the student's major keywords.
    0.0 if no match or school not in SPECIALTY_SCHOOLS.
    """
    if not school_id or school_id not in SPECIALTY_SCHOOLS:
        return 0.0
    if not target_major_keywords:
        return 0.0
    best = 0.0
    school_spec = SPECIALTY_SCHOOLS[school_id]
    for student_kw in target_major_keywords:
        for school_kw, bonus in school_spec.items():
            if _keyword_overlap(student_kw, school_kw):
                if bonus > best:
                    best = bonus
    return best


def _domain_leader_match(school_id: int, target_major_keywords: list) -> bool:
    """True when the school is a recognised domain leader for the requested major."""
    if not school_id or not target_major_keywords:
        return False

    specialty = SPECIALTY_SCHOOLS.get(school_id)
    if specialty:
        for student_kw in target_major_keywords:
            if any(_keyword_overlap(student_kw, school_kw) for school_kw in specialty):
                return True

    extra = EXTRA_DOMAIN_LEADER_SCHOOLS.get(school_id)
    if extra:
        for student_kw in target_major_keywords:
            if any(_keyword_overlap(student_kw, school_kw) for school_kw in extra):
                return True

    return False


# ── Preferences ───────────────────────────────────────────────────────────

@dataclass
class Preferences:
    """
    Student preferences collected via questionnaire.
    All fields optional — defaults give maximum coverage.
    """
    # Hard constraints (filter before scoring)
    min_tier: str = '专科'        # '985', '211', '双一流', '本科', '专科'
    preferred_cities: list = field(default_factory=list)   # [] = no preference
    target_major_keywords: list = field(default_factory=list)  # [] = no preference
    major_type_preference: Optional[str] = None   # 'specialist', 'generalist', None

    prefer_home_province: bool = False   # True = boost all schools in student's province

    # Soft weights (must sum approximately to 1.0)
    w_tier: float = 0.50
    w_city: float = 0.30
    w_major: float = 0.20

    def __post_init__(self):
        total = self.w_tier + self.w_city + self.w_major
        if abs(total - 1.0) > 0.01:
            # Normalize
            self.w_tier /= total
            self.w_city /= total
            self.w_major /= total


TIER_ORDER = ['985', '211', '双一流', '本科', '专科']

def tier_at_least(school_tier: str, min_tier: str) -> bool:
    """Returns True if school_tier >= min_tier in prestige."""
    try:
        return TIER_ORDER.index(school_tier) <= TIER_ORDER.index(min_tier)
    except ValueError:
        return True


# ── Utility scorer ─────────────────────────────────────────────────────────

def utility_score(
    tier_score: float,
    city: str,
    sp_name: str,
    level3_name: str,
    prefs: Preferences,
    prestige_within_tier: float = 0.5,
    school_province_id: int = 0,
    student_province_id: int = 0,
    school_id: int = 0,
) -> float:
    """
    Computes utility U ∈ [0, 1] for a (school, major) pair.

    tier_score:            from UniMeta.tier_score (985=1.0, 211=0.75, ...)
    city:                  school's city string (human-readable)
    sp_name:               specific major name
    level3_name:           major discipline category
    prefs:                 student preferences
    prestige_within_tier:  0→1, normalised rank-selectivity within same tier
                           (1.0 = most selective in tier, 0.0 = least selective)
                           Pre-computed by recommend engine across candidate set.
    school_id:             used to apply specialty domain-leader bonus (SPECIALTY_SCHOOLS)
    """
    # Tier component: blend tier_score with within-tier prestige (20% weight)
    # Apply specialty bonus first (e.g. 西政 + 法学 query → treat as ~211 prestige)
    bonus = _specialty_bonus(school_id, prefs.target_major_keywords)
    boosted_tier = min(tier_score + bonus, 1.0)
    effective_tier = boosted_tier * (0.80 + 0.20 * prestige_within_tier)

    # City score
    in_province = (prefs.prefer_home_province
                   and school_province_id > 0
                   and school_province_id == student_province_id)
    city_match = bool(prefs.preferred_cities and any(c in city for c in prefs.preferred_cities))
    if prefs.preferred_cities or prefs.prefer_home_province:
        city_score = 1.0 if (city_match or in_province) else 0.2
    else:
        city_score = 0.5

    # Major score
    if prefs.target_major_keywords:
        major_match = any(kw in sp_name for kw in prefs.target_major_keywords)
        if major_match:
            major_score = 1.0 if _domain_leader_match(school_id, prefs.target_major_keywords) else 0.80
        else:
            major_score = 0.2
    else:
        if prefs.major_type_preference:
            mtype = classify_major(level3_name, sp_name)
            major_score = 1.0 if mtype == prefs.major_type_preference else 0.4
        else:
            major_score = 0.5

    return (prefs.w_tier * effective_tier
            + prefs.w_city * city_score
            + prefs.w_major * major_score)

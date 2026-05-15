#!/usr/bin/env python3
"""
scenario_test.py — End-to-end output quality tests for realistic student profiles.

Tests that recommendations are USEFUL, not just algorithmically correct.
Covers: school diversity, tier appropriateness, major matching, 换制 provinces,
        home province boost, specialist/generalist balance.

WHAT THIS CATCHES THAT selftest.py DOES NOT:
  - Too few distinct schools (e.g., 10 schools filling 30 slots with cap=3)
  - Specialist majors dominating when student has no preference
  - Wrong switch_note direction (历史类 vs 物理类)
  - Unreasonably low school diversity for keyword queries

Run: /usr/bin/python3 scenario_test.py
"""

import sys, os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from engine.data_loader import DataLoader
from engine.recommend import RecommendationEngine, Query
from engine.utility import (
    Preferences,
    classify_major,
    is_low_path_clarity_major,
    major_path_note,
)
from engine.drift import SWITCHING_2025

PASS_N = 0; FAIL_N = 0

def ok(label):
    global PASS_N; PASS_N += 1
    print(f"  ✓  {label}")

def fail(label, detail=''):
    global FAIL_N; FAIL_N += 1
    print(f"  ✗  {label}" + (f"  [{detail}]" if detail else ''))

def check(cond, label, detail=''):
    ok(label) if cond else fail(label, detail)


print("Loading engine...")
dl = DataLoader()
eng = RecommendationEngine(dl)
print(f"  {len(dl.school_stats):,} school_stats | {len(dl.uni_meta):,} schools\n")


def run(province_id, category, score, **kw):
    """Helper: score→rank→Query→recs."""
    rank = dl.score_to_rank(province_id, 2025, category, score)
    if rank is None:
        rank = dl.get_pool_total(province_id, 2025, category) or 999999
    q = Query(
        province_id=province_id,
        student_rank=rank,
        category=category,
        prefs=Preferences(**{k: v for k, v in kw.items()
                             if k in Preferences.__dataclass_fields__}),
        max_slots=kw.get('max_slots', 30),
        strict_major_match=kw.get('strict_major_match', True),
        chong_target=kw.get('chong_target', 0.20),
        bao_target=kw.get('bao_target', 0.30),
    )
    recs = eng.recommend(q)
    meta = eng.recommend_summary(recs, q)
    cov  = eng.coverage_probability(recs)
    return recs, meta, cov, rank


def distinct_schools(recs):
    return len({r.school_id for r in recs})


def top_tier(recs, n=5):
    """Most common tier in top-N results."""
    from collections import Counter
    tiers = Counter(r.tier for r in recs[:n])
    return tiers.most_common(1)[0][0] if tiers else None


def specialist_fraction(recs, n=5):
    """Fraction of top-N that are specialist majors."""
    top = recs[:n]
    if not top: return 0.0
    return sum(1 for r in top if classify_major(r.level3_name, r.sp_name) == 'specialist') / len(top)


# ══════════════════════════════════════════════════════════════════════════════
# Scenario 1: 广东 物理类 580分 — typical mid-range, no preferences
# ══════════════════════════════════════════════════════════════════════════════
print("=== S1: 广东 物理类 580分 无偏好 ===")
recs1, meta1, cov1, rank1 = run(44, '物理类', 580,
    min_tier='本科', w_tier=0.45, w_city=0.30, w_major=0.25)

check(recs1,            f"has results ({len(recs1)})")
ds1 = distinct_schools(recs1)
check(ds1 >= 15,        f"distinct schools ≥15: got {ds1}",
      "cap=3 causes only 10 distinct schools — reduce to 2")
check(cov1 >= 0.90,     f"coverage ≥90%: {cov1:.1%}")
check(meta1['bao'] >= 6, f"保 slots ≥6: {meta1['bao']}")

# Top 5 should not be dominated by specialist majors when no preference is set
sp_frac1 = specialist_fraction(recs1, n=5)
check(sp_frac1 <= 0.40, f"top-5 specialist fraction ≤40%: {sp_frac1:.0%}",
      "specialist majors dominate due to DB ordering; need generalist tiebreaker")

print()


# ══════════════════════════════════════════════════════════════════════════════
# Scenario 2: 广东 物理类 620分 + 法学 关键词
# ══════════════════════════════════════════════════════════════════════════════
print("=== S2: 广东 物理类 620分 法学 ===")
recs2, meta2, cov2, rank2 = run(44, '物理类', 620,
    min_tier='本科',
    preferred_cities=['广州', '深圳', '北京', '上海'],
    target_major_keywords=['法学', '法律'],
    w_tier=0.45, w_city=0.30, w_major=0.25,
    strict_major_match=True)

check(recs2,            f"has results ({len(recs2)})")
match_rate2 = sum(1 for r in recs2 if r.major_match) / len(recs2) if recs2 else 0
check(match_rate2 == 1.0, f"all recs match 法学 (strict): {match_rate2:.0%}")
ds2 = distinct_schools(recs2)
check(ds2 >= 12,        f"distinct schools ≥12 with kw: got {ds2}",
      "cap=2 with keywords causes duplicates; reduce to 1")

# 西南政法 (id=180) or 中政大 (id=569) should appear for a law query at reasonable rank
major_law_schools = {180, 323, 376, 569}  # 西政, 华政, 西北政法, 中政大
found_law = any(r.school_id in major_law_schools for r in recs2)
check(found_law,        "a major law school (西政/华政/中政大) appears in result")
print()


# ══════════════════════════════════════════════════════════════════════════════
# Scenario 2b: 江苏 历史类 620分 + 法学 + 专业优先
# ══════════════════════════════════════════════════════════════════════════════
print("=== S2b: 江苏 历史类 620分 法学 专业优先 ===")
recs2b, meta2b, cov2b, rank2b = run(32, '历史类', 620,
    min_tier='本科',
    target_major_keywords=['法学', '法律'],
    w_tier=0.30, w_city=0.20, w_major=0.50,
    strict_major_match=True)

check(recs2b,           f"has results ({len(recs2b)})")
found_swup = any(r.school_id == 180 for r in recs2b)
check(found_swup,       "西南政法大学 appears for 江苏 法学 专业优先")
print()


# ══════════════════════════════════════════════════════════════════════════════
# Scenario 2c: Other domain-leader majors under 专业优先
# ══════════════════════════════════════════════════════════════════════════════
print("=== S2c: 领域强校 专业优先 ===")
recs2c_fin, meta2c_fin, cov2c_fin, rank2c_fin = run(42, '历史类', 570,
    min_tier='本科',
    target_major_keywords=['金融', '经济', '会计'],
    w_tier=0.30, w_city=0.20, w_major=0.50,
    strict_major_match=True)
finance_leaders = {229, 175, 164, 258, 84}
check(any(r.school_id in finance_leaders for r in recs2c_fin),
      "财经强校 appears for 财经类 专业优先")

recs2c_lang, meta2c_lang, cov2c_lang, rank2c_lang = run(42, '历史类', 590,
    min_tier='本科',
    target_major_keywords=['英语', '翻译', '外语'],
    w_tier=0.30, w_city=0.20, w_major=0.50,
    strict_major_match=True)
language_leaders = {290, 193, 87, 216, 373}
check(any(r.school_id in language_leaders for r in recs2c_lang),
      "外语强校 appears for 外语类 专业优先")

recs2c_med, meta2c_med, cov2c_med, rank2c_med = run(41, '物理类', 540,
    min_tier='本科',
    target_major_keywords=['临床', '医学', '口腔', '护理'],
    w_tier=0.30, w_city=0.20, w_major=0.50,
    strict_major_match=True)
medical_leaders = {168, 178, 295}
check(any(r.school_id in medical_leaders for r in recs2c_med),
      "医科强校 appears for 医学类 专业优先")
print()


# ══════════════════════════════════════════════════════════════════════════════
# Scenario 2d: Expanded domain leaders under 专业优先
# ══════════════════════════════════════════════════════════════════════════════
print("=== S2d: 扩展领域强校 专业优先 ===")
domain_cases = [
    ('师范', 32, '历史类', 530,
     ['师范', '教育', '学前教育', '体育', '思想政治'],
     {589, 473, 241, 622}),
    ('电子/通信', 32, '物理类', 540,
     ['电子', '通信', '集成电路', '微电子', '半导体', '信号'],
     {160, 159, 184, 532}),
    ('交通', 32, '物理类', 540,
     ['交通', '交通运输', '交通工程', '道路', '桥梁', '车辆工程'],
     {488, 157, 1018}),
    ('电力', 32, '物理类', 500,
     ['电气', '电力', '能源', '新能源', '智能电网'],
     {393, 317, 146, 1041}),
    ('建筑', 32, '物理类', 500,
     ['土木', '建筑学', '城乡规划', '工程管理', '道路', '桥梁', '工程造价'],
     {351, 572, 212, 528, 322}),
    ('农林', 32, '物理类', 535,
     ['农学', '林学', '园艺', '农业', '环境', '生态', '水产', '动物'],
     {169, 287, 468}),
]
for label, province_id, category, score, keywords, leaders in domain_cases:
    recs, meta, cov, rank = run(province_id, category, score,
        min_tier='本科',
        target_major_keywords=keywords,
        w_tier=0.30, w_city=0.20, w_major=0.50,
        strict_major_match=True)
    check(any(r.school_id in leaders for r in recs),
          f"{label}强校 appears for {label} 专业优先")
print()


# ══════════════════════════════════════════════════════════════════════════════
# Scenario 3: 河南 历史类 560分 — 换制 province, 历史类
# ══════════════════════════════════════════════════════════════════════════════
print("=== S3: 河南 历史类 560分 换制省份 ===")
recs3, meta3, cov3, rank3 = run(41, '历史类', 560,
    min_tier='本科', w_tier=0.45, w_city=0.30, w_major=0.25)

check(recs3,            f"has results ({len(recs3)}) [was 0 before 文科→历史类 drift fix]")
ds3 = distinct_schools(recs3)
check(ds3 >= 15,        f"distinct schools ≥15: got {ds3}")
check('文科→历史类' in meta3.get('switch_note', ''),
      f"switch_note says '文科→历史类': '{meta3.get('switch_note','')}'")
check(sum(1 for r in recs3 if r.is_year1_switch) > 0,
      f"some recs have is_year1_switch=True")
print()


# ══════════════════════════════════════════════════════════════════════════════
# Scenario 4: 四川 物理类 600分 — 换制 province, 物理类
# ══════════════════════════════════════════════════════════════════════════════
print("=== S4: 四川 物理类 600分 换制省份 ===")
recs4, meta4, cov4, rank4 = run(51, '物理类', 600,
    min_tier='本科', w_tier=0.45, w_city=0.30, w_major=0.25)

check(recs4,            f"has results ({len(recs4)})")
ds4 = distinct_schools(recs4)
check(ds4 >= 15,        f"distinct schools ≥15: got {ds4}")
check('理科→物理类' in meta4.get('switch_note', ''),
      f"switch_note says '理科→物理类': '{meta4.get('switch_note','')}'")
print()


# Actual 2025 物理/历史 admission rows must override old 文/理 drift projections.
print("=== S4b: 四川 历史类 2025真实线优先 ===")
scu_hist = dl.get_stats(99, 51, '历史类')  # 四川大学
check(scu_hist is not None, "四川大学 历史类 stats exists")
check(round(scu_hist.mu_rank) == 4765,
      f"四川大学 uses actual 2025 历史类 rank: {scu_hist.mu_rank:.0f}",
      "drift projection overwrote actual 2025 admission rank")
print()


# ══════════════════════════════════════════════════════════════════════════════
# Scenario 4c: 四川 历史类 580分 — 路径依赖专业不能静默排第一
# ══════════════════════════════════════════════════════════════════════════════
print("=== S4c: 四川 历史类 580分 路径依赖专业降权 ===")
recs4c, meta4c, cov4c, rank4c = run(51, '历史类', 580,
    min_tier='本科', w_tier=0.70, w_city=0.20, w_major=0.10)

check(recs4c,           f"has results ({len(recs4c)})")
check(not is_low_path_clarity_major(recs4c[0].sp_name, recs4c[0].level3_name),
      f"top result is not path-dependent major: {recs4c[0].school_name} {recs4c[0].sp_name}",
      "broad management/public-administration majors should not silently rank first")
check(bool(major_path_note('公共事业管理')),
      "path-dependent majors carry a visible note")
print()


# ══════════════════════════════════════════════════════════════════════════════
# Scenario 5: 江苏 历史类 550分 — 标定校准省份 (mu_shift=+1.45σ)
# ══════════════════════════════════════════════════════════════════════════════
print("=== S5: 江苏 历史类 550分 (校准省份) ===")
recs5, meta5, cov5, rank5 = run(32, '历史类', 550,
    min_tier='本科', w_tier=0.45, w_city=0.30, w_major=0.25)

check(recs5,            f"has results ({len(recs5)})")
ds5 = distinct_schools(recs5)
check(ds5 >= 12,        f"distinct schools ≥12: got {ds5}")
# With heavy calibration correction, pool is small → fewer matches expected
check(len(recs5) >= 10, f"≥10 recommendations (pool only 56k, 1.45σ shift): {len(recs5)}")
print()


# ══════════════════════════════════════════════════════════════════════════════
# Scenario 6: 北京 综合 640分 + 985 tier filter
# ══════════════════════════════════════════════════════════════════════════════
print("=== S6: 北京 综合 640分 985院校 ===")
recs6, meta6, cov6, rank6 = run(11, '综合', 640,
    min_tier='985', w_tier=0.55, w_city=0.25, w_major=0.20)

check(recs6,            f"has results ({len(recs6)})")
check(all(r.tier == '985' for r in recs6),
      f"all recs are 985 (tier filter)")
check(meta6['chong'] >= 1, f"has 冲 slots: {meta6['chong']}")
print()


# ══════════════════════════════════════════════════════════════════════════════
# Scenario 7: 浙江 综合 600分 — 3+3 province
# ══════════════════════════════════════════════════════════════════════════════
print("=== S7: 浙江 综合 600分 ===")
recs7, meta7, cov7, rank7 = run(33, '综合', 600,
    min_tier='本科', w_tier=0.45, w_city=0.30, w_major=0.25)

check(recs7,            f"has results ({len(recs7)})")
ds7 = distinct_schools(recs7)
check(ds7 >= 15,        f"distinct schools ≥15: got {ds7}")
check(cov7 >= 0.90,     f"coverage ≥90%: {cov7:.1%}")
print()


# ══════════════════════════════════════════════════════════════════════════════
# Scenario 8: 广东 物理类 550分 + prefer_home_province
# ══════════════════════════════════════════════════════════════════════════════
print("=== S8: 广东 物理类 550分 prefer_home_province ===")
recs8_no, _, _, _  = run(44, '物理类', 550,
    min_tier='本科', prefer_home_province=False,
    w_tier=0.45, w_city=0.30, w_major=0.25)
recs8_yes, _, _, _ = run(44, '物理类', 550,
    min_tier='本科', prefer_home_province=True,
    w_tier=0.45, w_city=0.30, w_major=0.25)

gd_no  = sum(1 for r in recs8_no  if dl.uni_meta.get(r.school_id) and dl.uni_meta[r.school_id].province_id == 44)
gd_yes = sum(1 for r in recs8_yes if dl.uni_meta.get(r.school_id) and dl.uni_meta[r.school_id].province_id == 44)
check(gd_yes > gd_no,  f"home pref increases 广东 schools: {gd_no}→{gd_yes}")
check(recs8_yes,       f"has results with home pref ({len(recs8_yes)})")
print()


# ══════════════════════════════════════════════════════════════════════════════
# Scenario 9: 湖北 物理类 580分 + 医学 keywords
# ══════════════════════════════════════════════════════════════════════════════
print("=== S9: 湖北 物理类 580分 医学 ===")
recs9, meta9, cov9, rank9 = run(42, '物理类', 580,
    min_tier='本科',
    target_major_keywords=['临床', '医学', '口腔', '护理'],
    w_tier=0.35, w_city=0.25, w_major=0.40,
    strict_major_match=True)

check(recs9,            f"has results ({len(recs9)})")
if recs9:
    match_rate9 = sum(1 for r in recs9 if r.major_match) / len(recs9)
    check(match_rate9 == 1.0, f"all recs match medical kw (strict): {match_rate9:.0%}")
    ds9 = distinct_schools(recs9)
    check(ds9 >= 10,    f"distinct schools ≥10 for medical kw: got {ds9}",
          "cap=1 for kw reduces duplicates")
print()


# ══════════════════════════════════════════════════════════════════════════════
# Scenario 10: 新疆 理科 500分 — 文理科 province (older system)
# ══════════════════════════════════════════════════════════════════════════════
print("=== S10: 新疆 理科 500分 文理科 ===")
recs10, meta10, cov10, rank10 = run(65, '理科', 500,
    min_tier='本科', w_tier=0.45, w_city=0.30, w_major=0.25)

check(recs10,           f"has results ({len(recs10)})")
check(len(recs10) >= 5, f"≥5 results (sparse data province): {len(recs10)}")
print()


# ══════════════════════════════════════════════════════════════════════════════
# Cross-scenario: diversity baseline
# Verify EVERY scenario above meets minimum distinct-school threshold
# ══════════════════════════════════════════════════════════════════════════════
print("=== Cross-scenario: school diversity baseline ===")
scenarios = [
    ("S1 广东物580无偏",  recs1,  15),
    ("S3 河南史560换制",  recs3,  15),
    ("S4 四川物600换制",  recs4,  15),
    ("S5 江苏史550校准",  recs5,  12),
    ("S7 浙江综600",     recs7,  15),
]
all_pass = True
for label, recs, threshold in scenarios:
    ds = distinct_schools(recs)
    ok(f"{label}: {ds} distinct schools (≥{threshold})") if ds >= threshold else (
        fail(f"{label}: only {ds} distinct schools (≥{threshold} needed)") or None)
    if ds < threshold: all_pass = False


# ══════════════════════════════════════════════════════════════════════════════
# Summary
# ══════════════════════════════════════════════════════════════════════════════
print(f"\n{'='*55}")
print(f"  PASSED: {PASS_N}   FAILED: {FAIL_N}   TOTAL: {PASS_N+FAIL_N}")
print(f"{'='*55}")
if FAIL_N == 0:
    print("  All scenario quality checks passed ✓")
else:
    print(f"  {FAIL_N} quality issue(s) — see failures above")
    sys.exit(1)

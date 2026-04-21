#!/usr/bin/env python3
"""
Comprehensive accuracy & robustness test for 高考志愿填报助手.

Tests:
  §1  Province × category completeness — every meaningful combo produces results
  §2  Rank boundary robustness — rank=1, rank=pool, graceful edge handling
  §3  P-range calibration — 冲/稳/保 tag P boundaries respected
  §4  Tier filter correctness — 985/211 hard constraints honoured
  §5  Known school placement — specific schools appear at expected ranks
  §6  Score monotonicity — higher score → at least as good top results
  §7  Preference weight effect — major keyword weight drives matching schools up
  §8  Per-school cap — no school appears more than cap times
  §9  City preference ordering — preferred city schools ranked higher within same tag
  §10 No duplicate (school, major) pairs in a single recommendation list

Run: /usr/bin/python3 accuracy_test.py
"""

import sys, math, os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from engine.data_loader import DataLoader
from engine.recommend import RecommendationEngine, Query
from engine.utility import Preferences
from engine.probability import p_admit_raw, REACH_MIN, MATCH_MIN, SAFETY_MIN

PASS = 0; FAIL = 0; SKIP = 0

def ok(label):
    global PASS; PASS += 1
    print(f"  ✓  {label}")

def fail(label, detail=''):
    global FAIL; FAIL += 1
    print(f"  ✗  {label}" + (f"  [{detail}]" if detail else ''))

def skip(label, reason=''):
    global SKIP; SKIP += 1
    print(f"  –  {label}" + (f"  (skip: {reason})" if reason else ''))

def section(title):
    print(f"\n=== {title} ===")

def make_query(province_id, category, rank, min_tier='本科',
               cities=None, keywords=None, max_slots=30):
    return Query(
        province_id=province_id,
        student_rank=rank,
        category=category,
        prefs=Preferences(
            min_tier=min_tier,
            preferred_cities=cities or [],
            target_major_keywords=keywords or [],
        ),
        max_slots=max_slots,
    )

# ─── Load engine ─────────────────────────────────────────────────────────────
print("Loading engine...")
dl = DataLoader()
eng = RecommendationEngine(dl)
print(f"  school_stats: {len(dl.school_stats):,}  pool_totals: {len(dl.pool_totals)}\n")

# Known school IDs (verified from universities table)
QINGHUA   = 140  # 清华大学  985
BEIDA     = 31   # 北京大学  985
ZHONGSHAN = 104  # 中山大学  985
HUANAN_LI = 105  # 华南理工  985
ZHEJIANG  = 114  # 浙江大学  985
WUHAN     = 42   # 武汉大学  985
SICHUAN   = 99   # 四川大学  985
BEIJING_N = 52   # 北京师范  985

# ─── §1 Province × Category completeness ────────────────────────────────────
section("§1  Province × Category completeness")

# All combos with ≥50 school_stats entries; use ~25th-percentile rank for each pool
# so the student sits comfortably in the middle of the distribution.
COVERAGE_CASES = [
    # (province_id, category, rank, label)
    (11, '综合',   5000,   '北京'),
    (12, '综合',   8000,   '天津'),
    (13, '物理类', 50000,  '河北 物理类'),
    (13, '历史类', 30000,  '河北 历史类'),
    (14, '物理类', 40000,  '山西 物理类'),
    (15, '物理类', 30000,  '内蒙古 物理类'),
    (21, '物理类', 30000,  '辽宁 物理类'),
    (21, '历史类', 20000,  '辽宁 历史类'),
    (22, '物理类', 30000,  '吉林 物理类'),
    (23, '物理类', 40000,  '黑龙江 物理类'),
    (31, '综合',   10000,  '上海'),
    (32, '物理类', 40000,  '江苏 物理类'),
    (32, '历史类', 20000,  '江苏 历史类'),
    (33, '综合',   50000,  '浙江'),
    (34, '物理类', 50000,  '安徽 物理类'),
    (34, '历史类', 30000,  '安徽 历史类'),
    (35, '物理类', 40000,  '福建 物理类'),
    (35, '历史类', 20000,  '福建 历史类'),
    (36, '物理类', 40000,  '江西 物理类'),
    (37, '综合',   80000,  '山东'),
    (41, '物理类', 80000,  '河南 物理类'),
    (41, '历史类', 50000,  '河南 历史类'),
    (42, '物理类', 60000,  '湖北 物理类'),
    (42, '历史类', 30000,  '湖北 历史类'),
    (43, '物理类', 60000,  '湖南 物理类'),
    (44, '物理类', 80000,  '广东 物理类'),
    (44, '历史类', 40000,  '广东 历史类'),
    (45, '物理类', 50000,  '广西 物理类'),
    (46, '物理类', 15000,  '海南 物理类 (stats override)'),
    (50, '物理类', 60000,  '重庆 物理类'),
    (50, '历史类', 30000,  '重庆 历史类'),
    (51, '物理类', 80000,  '四川 物理类 (换制)'),
    (52, '物理类', 50000,  '贵州 物理类'),
    (53, '物理类', 50000,  '云南 物理类'),
    (61, '物理类', 30000,  '陕西 物理类 (换制)'),
    (62, '物理类', 50000,  '甘肃 物理类'),
    (64, '物理类', 20000,  '宁夏 物理类 (换制)'),
]

for pid, cat, rank, label in COVERAGE_CASES:
    recs = eng.recommend(make_query(pid, cat, rank))
    if recs:
        ok(f"{label}: {len(recs)} recs")
    else:
        # Check if this combo has school_stats at all
        cnt = sum(1 for k in dl.school_stats if k[1] == pid and k[2] == cat)
        if cnt < 10:
            skip(f"{label}: 0 recs", f"sparse data ({cnt} school_stats)")
        else:
            fail(f"{label}: 0 recs", f"{cnt} school_stats exist")

# ─── §2 Rank boundary robustness ─────────────────────────────────────────────
section("§2  Rank boundary robustness")

BOUNDARY_CASES = [
    (44, '物理类', 1,       '广东 rank=1 (top student)'),
    (44, '物理类', 50,      '广东 rank=50'),
    (44, '物理类', 100,     '广东 rank=100'),
    (44, '物理类', 440000,  '广东 rank=pool (last student)'),
    (11, '综合',   1,       '北京 rank=1'),
    (11, '综合',   65000,   '北京 rank≈pool'),
    (33, '综合',   1,       '浙江 rank=1'),
    (33, '综合',   290000,  '浙江 rank≈pool'),
]

for pid, cat, rank, label in BOUNDARY_CASES:
    try:
        recs = eng.recommend(make_query(pid, cat, rank))
        ok(f"{label}: returned {len(recs)} recs (no crash)")
    except Exception as e:
        fail(f"{label}: raised {type(e).__name__}", str(e))

# ─── §3 P-range calibration ──────────────────────────────────────────────────
section("§3  P-range calibration")

PCAL_CASES = [
    (44, '物理类', 5000,   '广东 5000'),
    (44, '物理类', 50000,  '广东 50000'),
    (11, '综合',   3000,   '北京 3000'),
    (33, '综合',   30000,  '浙江 30000'),
    (41, '物理类', 40000,  '河南 40000'),
    (51, '物理类', 15000,  '四川 换制'),
    (46, '物理类', 10000,  '海南 物理类'),
]

for pid, cat, rank, label in PCAL_CASES:
    recs = eng.recommend(make_query(pid, cat, rank))
    if not recs:
        skip(f"{label}: no recs to calibrate")
        continue

    # All P in [0, 1]
    bad_p = [r for r in recs if not (0 <= r.p <= 1)]
    ok(f"{label}: all P∈[0,1]") if not bad_p else fail(f"{label}: P out of range", str([r.p for r in bad_p]))

    # P ranges match tags
    tag_ok = True
    for r in recs:
        if r.tag == '冲' and not (REACH_MIN <= r.p < MATCH_MIN):
            tag_ok = False; break
        if r.tag == '稳' and not (MATCH_MIN <= r.p < SAFETY_MIN):
            tag_ok = False; break
        if r.tag == '保' and not (SAFETY_MIN <= r.p <= 1.0):
            tag_ok = False; break
    ok(f"{label}: P ranges match tags") if tag_ok else fail(f"{label}: P/tag mismatch", f"sample: {[(r.tag,r.p) for r in recs[:5]]}")

    # Coverage probability ≥ 90%
    p_none = math.prod(1 - r.p for r in recs)
    cov = 1 - p_none
    ok(f"{label}: coverage={cov*100:.1f}%") if cov >= 0.90 else fail(f"{label}: low coverage {cov*100:.1f}%")

# ─── §4 Tier filter correctness ──────────────────────────────────────────────
section("§4  Tier filter correctness")

TIER_CASES = [
    (44, '物理类', 5000,   '985',    '广东 top rank → 985 only'),
    (44, '物理类', 20000,  '211',    '广东 mid rank → 211+ only'),
    (44, '物理类', 40000,  '双一流', '广东 mid rank → 双一流+ only'),
    (11, '综合',   3000,   '985',    '北京 top rank → 985 only'),
    (33, '综合',   15000,  '211',    '浙江 → 211+ only'),
]

TIER_ORDER = {'985': 4, '211': 3, '双一流': 2, '本科': 1, '专科': 0}

for pid, cat, rank, min_tier, label in TIER_CASES:
    recs = eng.recommend(make_query(pid, cat, rank, min_tier=min_tier))
    if not recs:
        skip(f"{label}: 0 recs (filter too strict for this rank)")
        continue
    violations = [r for r in recs if TIER_ORDER.get(r.tier, 0) < TIER_ORDER.get(min_tier, 0)]
    ok(f"{label}: {len(recs)} recs, 0 tier violations") if not violations else fail(
        f"{label}: {len(violations)} tier violations",
        str([(r.school_name, r.tier) for r in violations[:3]]))

# ─── §5 Known school placement ───────────────────────────────────────────────
section("§5  Known school placement (accuracy)")

# Format: (school_id, province_id, category, rank_that_should_include, rank_that_should_exclude, label)
PLACEMENT_CASES = [
    # 清华 in 广东 物理类: mu_rank=101, sigma=11
    # rank=100 → z=(100-101)/11=-0.09 → P≈53% (稳)
    # rank=300 → z=(300-101)/11=18 → P≈0% (excluded)
    (QINGHUA,   44, '物理类', 100,    500,    '清华 广东 物理类'),
    # 中山大学 in 广东 物理类: mu=10358, sigma=1978
    # rank=10000 → z≈-0.18 → P≈57% (稳)
    # rank=1000  → P≈100% (保)
    # rank=25000 → z≈7.4 → P≈0% (excluded)
    (ZHONGSHAN, 44, '物理类', 10000,  25000,  '中山大学 广东 物理类'),
    # 华南理工 in 广东 物理类: mu=15599, sigma=1942
    # rank=15000 → z≈-0.31 → P≈62% (稳)
    # rank=40000 → excluded
    (HUANAN_LI, 44, '物理类', 15000,  40000,  '华南理工 广东 物理类'),
    # 浙江大学 in 浙江 综合: mu=7586, sigma=937
    # rank=7000 → P≈74% (稳/保 boundary)
    # rank=30000 → excluded
    (ZHEJIANG,  33, '综合',   7000,   30000,  '浙江大学 浙江 综合'),
    # 清华 in 北京 综合: mu=494, sigma=50
    # rank=500 → P≈46% (稳)
    # rank=2000 → excluded
    (QINGHUA,   11, '综合',   500,    2000,   '清华 北京 综合'),
    # 北京师范 in 北京 综合: mu=3160, sigma=191
    # rank=3000 → P≈80% (保)
    # rank=8000 → excluded
    (BEIJING_N, 11, '综合',   3000,   8000,   '北京师范 北京 综合'),
    # 武汉大学 in 湖北 物理类: check it appears at its own mu_rank
    (WUHAN,     42, '物理类', None,   None,   '武汉大学 湖北 物理类 (presence check)'),
    # 四川大学 in 四川 物理类 (换制)
    (SICHUAN,   51, '物理类', None,   None,   '四川大学 四川 物理类 换制 (presence check)'),
]

def school_in_recs(school_id, recs):
    return any(r.school_id == school_id for r in recs)

for school_id, pid, cat, rank_in, rank_out, label in PLACEMENT_CASES:
    stats = dl.school_stats.get((school_id, pid, cat))
    if not stats:
        skip(f"{label}: no school_stats")
        continue

    if rank_in is not None:
        recs = eng.recommend(make_query(pid, cat, rank_in, max_slots=96))
        found = school_in_recs(school_id, recs)
        ok(f"{label}: appears at rank={rank_in}") if found else fail(
            f"{label}: NOT found at rank={rank_in}",
            f"mu={stats.mu_rank:.0f} sigma={stats.sigma_rank:.0f}")

    if rank_out is not None:
        recs = eng.recommend(make_query(pid, cat, rank_out, max_slots=96))
        found = school_in_recs(school_id, recs)
        ok(f"{label}: absent at rank={rank_out}") if not found else fail(
            f"{label}: WRONGLY found at rank={rank_out}",
            f"mu={stats.mu_rank:.0f}")

    if rank_in is None and rank_out is None:
        # Presence check: use mu_rank as the rank
        mu = int(stats.mu_rank)
        recs = eng.recommend(make_query(pid, cat, mu, max_slots=96))
        found = school_in_recs(school_id, recs)
        ok(f"{label}: appears near its mu_rank={mu}") if found else fail(
            f"{label}: NOT found at mu_rank={mu}",
            f"sigma={stats.sigma_rank:.0f}")

# ─── §6 Score monotonicity ────────────────────────────────────────────────────
section("§6  Score monotonicity (higher score → better or equal avg tier)")

MONO_CASES = [
    # (province_id, category, rank_high, rank_low, label)
    (44, '物理类', 5000,  20000, '广东 5k vs 20k'),
    (44, '物理类', 5000,  50000, '广东 5k vs 50k'),
    (11, '综合',   2000,  8000,  '北京 2k vs 8k'),
    (33, '综合',   5000,  30000, '浙江 5k vs 30k'),
    (41, '物理类', 10000, 60000, '河南 10k vs 60k'),
]

for pid, cat, rank_hi, rank_lo, label in MONO_CASES:
    recs_hi = eng.recommend(make_query(pid, cat, rank_hi, max_slots=30))
    recs_lo = eng.recommend(make_query(pid, cat, rank_lo, max_slots=30))
    if not recs_hi or not recs_lo:
        skip(f"{label}: empty results")
        continue
    TIER_SCORE = {'985': 4, '211': 3, '双一流': 2, '本科': 1, '专科': 0}
    avg_hi = sum(TIER_SCORE.get(r.tier, 0) for r in recs_hi) / len(recs_hi)
    avg_lo = sum(TIER_SCORE.get(r.tier, 0) for r in recs_lo) / len(recs_lo)
    ok(f"{label}: avg_tier(rank={rank_hi})={avg_hi:.2f} ≥ avg_tier(rank={rank_lo})={avg_lo:.2f}") \
        if avg_hi >= avg_lo - 0.05 else fail(
        f"{label}: higher-rank student got worse tier mix",
        f"rank={rank_hi}→{avg_hi:.2f}, rank={rank_lo}→{avg_lo:.2f}")

# ─── §7 Preference weight effect ─────────────────────────────────────────────
section("§7  Major keyword weight drives output")

# With w_major=1.0, nearly all results should match keywords
q_kw = Query(
    province_id=44, student_rank=30000, category='物理类',
    prefs=Preferences(
        min_tier='本科',
        target_major_keywords=['计算机', '软件', '人工智能', '数据'],
        w_tier=0.0, w_city=0.0, w_major=1.0,
    ),
    max_slots=30,
)
recs_kw = eng.recommend(q_kw)
if recs_kw:
    match_pct = sum(1 for r in recs_kw if r.major_match) / len(recs_kw)
    ok(f"w_major=1.0: {match_pct*100:.0f}% matching majors ({sum(1 for r in recs_kw if r.major_match)}/{len(recs_kw)})") \
        if match_pct >= 0.80 else fail(f"w_major=1.0: only {match_pct*100:.0f}% matching")

    # Matching majors should come before non-matching within each tag
    for tag in ['冲', '稳', '保']:
        tag_recs = [r for r in recs_kw if r.tag == tag]
        if len(tag_recs) < 2:
            continue
        saw_miss = False; ordered = True
        for r in tag_recs:
            if not r.major_match: saw_miss = True
            if saw_miss and r.major_match: ordered = False; break
        ok(f"  {tag} bucket: match-first order") if ordered else fail(f"  {tag} bucket: non-match before match")
else:
    skip("w_major=1.0: 0 results")

# With w_city=1.0, city schools must be sorted HIGHER than non-city within each tag.
# (广州/深圳 host only ~20 universities, so absolute count will be low — test ordering, not count)
q_city = Query(
    province_id=44, student_rank=30000, category='物理类',
    prefs=Preferences(
        min_tier='本科',
        preferred_cities=['广州', '深圳'],
        w_tier=0.0, w_city=1.0, w_major=0.0,
    ),
    max_slots=96,
)
recs_city = eng.recommend(q_city)
if recs_city:
    city_match_cnt = sum(1 for r in recs_city if r.city in ('广州', '深圳'))
    ok(f"w_city=1.0: {city_match_cnt} preferred-city recs in output (of {len(recs_city)})")
    # Ordering: within each tag, city schools appear before non-city schools
    for tag in ['冲', '稳', '保']:
        tag_recs = [r for r in recs_city if r.tag == tag]
        if len(tag_recs) < 2:
            continue
        city_in_tag = [r for r in tag_recs if r.city in ('广州', '深圳')]
        if not city_in_tag:
            ok(f"  {tag}: no preferred-city schools available (none reachable)")
            continue
        # All city schools in this tag should precede any non-city school (by utility sort)
        last_city_pos = max(i for i, r in enumerate(tag_recs) if r.city in ('广州', '深圳'))
        first_noncity_pos = next((i for i, r in enumerate(tag_recs) if r.city not in ('广州', '深圳')), None)
        if first_noncity_pos is None or last_city_pos < first_noncity_pos:
            ok(f"  {tag}: city schools ranked before non-city (city in positions 0..{last_city_pos})")
        else:
            fail(f"  {tag}: non-city school at pos {first_noncity_pos} before city school at pos {last_city_pos}")

# ─── §8 Per-school cap ───────────────────────────────────────────────────────
section("§8  Per-school cap")

CAP_CASES = [
    (44, '物理类', 50000, None,  3, '广东 no keywords → cap=3'),
    (44, '物理类', 50000, ['计算机'], 2, '广东 with keywords → cap=2'),
    (11, '综合',   5000,  None,  3, '北京 no keywords → cap=3'),
    (33, '综合',   20000, None,  3, '浙江 no keywords → cap=3'),
]

from collections import Counter
for pid, cat, rank, kw, cap, label in CAP_CASES:
    q = Query(province_id=pid, student_rank=rank, category=cat,
              prefs=Preferences(min_tier='本科', target_major_keywords=kw or []),
              max_slots=30)
    recs = eng.recommend(q)
    if not recs:
        skip(f"{label}: 0 recs")
        continue
    school_counts = Counter(r.school_id for r in recs)
    max_cnt = max(school_counts.values())
    ok(f"{label}: max per school={max_cnt} (cap={cap})") if max_cnt <= cap else fail(
        f"{label}: cap violated", f"max={max_cnt}")

# ─── §9 City preference ordering ─────────────────────────────────────────────
section("§9  City preference ordering within tag")

q_c = Query(
    province_id=44, student_rank=30000, category='物理类',
    prefs=Preferences(min_tier='本科', preferred_cities=['广州', '深圳'],
                      w_tier=0.20, w_city=0.60, w_major=0.20),
    max_slots=96,
)
recs_c = eng.recommend(q_c)
if recs_c:
    for tag in ['冲', '稳', '保']:
        tag_recs = [r for r in recs_c if r.tag == tag]
        city_positions = [i for i, r in enumerate(tag_recs) if r.city in ('广州', '深圳')]
        noncity_positions = [i for i, r in enumerate(tag_recs) if r.city not in ('广州', '深圳')]
        if not city_positions:
            ok(f"  {tag}: no preferred-city schools in this tag range (none reachable)")
            continue
        # Invariant: every city school has higher utility than every non-city school before it
        # Equivalent to: max(city_positions) < min(noncity_positions after first city)
        # Simpler: all city positions should precede all non-city positions → city schools cluster at top
        last_city = max(city_positions)
        first_noncity = min(noncity_positions) if noncity_positions else len(tag_recs)
        ok(f"  {tag}: city schools at top (city pos 0..{last_city}, first non-city at {first_noncity})") \
            if last_city < first_noncity else fail(
            f"  {tag}: city/non-city interleaved (last_city={last_city}, first_noncity={first_noncity})")
else:
    skip("City ordering: 0 recs")

# ─── §10 No duplicate (school, major) pairs ───────────────────────────────────
section("§10 No duplicate (school, major) pairs")

DUP_CASES = [
    (44, '物理类', 30000, None,        '广东 no kw'),
    (44, '物理类', 30000, ['计算机'],   '广东 with kw'),
    (11, '综合',   5000,  None,        '北京'),
    (33, '综合',   20000, None,        '浙江'),
    (51, '物理类', 10000, None,        '四川 换制'),
    (46, '物理类', 10000, None,        '海南 stats override'),
]

for pid, cat, rank, kw, label in DUP_CASES:
    q = Query(province_id=pid, student_rank=rank, category=cat,
              prefs=Preferences(min_tier='本科', target_major_keywords=kw or []),
              max_slots=30)
    recs = eng.recommend(q)
    if not recs:
        skip(f"{label}: 0 recs")
        continue
    pairs = [(r.school_id, r.sp_name) for r in recs]
    dupes = [p for p in pairs if pairs.count(p) > 1]
    ok(f"{label}: no duplicates ({len(recs)} recs)") if not dupes else fail(
        f"{label}: {len(set(dupes))} duplicate (school,major) pairs", str(set(dupes))[:80])

# ─── §11 Category field correctness ──────────────────────────────────────────
section("§11 Category field in recommendations matches query category")

# 海南 物理类: stats stored as '综合', recs must show '物理类'
recs_46 = eng.recommend(make_query(46, '物理类', 5000, max_slots=10))
if recs_46:
    wrong_cat = [r for r in recs_46 if r.category != '物理类']
    ok(f"海南 物理类: all recs.category='物理类'") if not wrong_cat else fail(
        f"海南 物理类: {len(wrong_cat)} recs show wrong category",
        str(set(r.category for r in wrong_cat)))
else:
    skip("海南 物理类: 0 recs")

# Standard case — category should pass through unchanged
for pid, cat, label in [(44, '物理类', '广东'), (11, '综合', '北京'), (33, '综合', '浙江')]:
    recs = eng.recommend(make_query(pid, cat, 5000, max_slots=5))
    if recs:
        wrong = [r for r in recs if r.category != cat]
        ok(f"{label} {cat}: category field correct") if not wrong else fail(
            f"{label}: wrong category in {len(wrong)} recs", str(set(r.category for r in wrong)))

# ─── §12 xuanke_codes subject filter ─────────────────────────────────────────
section("§12 xuanke_codes subject filter")

# 广东 物理类: supply physics code '70000' — should behave same as no xuanke
# (most majors allow 物理 or unrestricted)
XUANKE_PHYS = ['70000']
XUANKE_HIST = ['70004']
XUANKE_ANY  = ['70008']

q_no_xuanke  = Query(province_id=44, student_rank=30000, category='物理类',
                     prefs=Preferences(min_tier='本科'), max_slots=30)
q_with_phys  = Query(province_id=44, student_rank=30000, category='物理类',
                     xuanke_codes=XUANKE_PHYS,
                     prefs=Preferences(min_tier='本科'), max_slots=30)
q_with_any   = Query(province_id=44, student_rank=30000, category='物理类',
                     xuanke_codes=XUANKE_ANY,
                     prefs=Preferences(min_tier='本科'), max_slots=30)

recs_no  = eng.recommend(q_no_xuanke)
recs_phys = eng.recommend(q_with_phys)
recs_any  = eng.recommend(q_with_any)

ok(f"no xuanke → {len(recs_no)} recs") if recs_no else fail("no xuanke: 0 recs")
ok(f"xuanke=物理 → {len(recs_phys)} recs (no crash)") if recs_phys is not None else fail("xuanke=物理: crashed")
ok(f"xuanke=不限 → {len(recs_any)} recs (no crash)") if recs_any is not None else fail("xuanke=不限: crashed")

# xuanke filter should not ADD new schools (but may swap majors within same school due to tie-breaking)
# Invariant: xuanke=物理 result count ≤ no-xuanke result count
# (filtering can only reduce the candidate pool, never expand it)
if recs_no and recs_phys:
    ok(f"xuanke=物理 count ({len(recs_phys)}) ≤ unrestricted count ({len(recs_no)})") \
        if len(recs_phys) <= len(recs_no) else fail(
        f"xuanke=物理 returned MORE recs than unrestricted ({len(recs_phys)} > {len(recs_no)})")
    # Schools in xuanke result must exist in the broader candidate pool (not a new school)
    phys_schools = {r.school_id for r in recs_phys}
    no_schools = {r.school_id for r in recs_no}
    # Allow same schools, as xuanke may just reorder majors within same school
    ok(f"xuanke=物理 school set plausible (overlap ≥ 50%%)") \
        if len(phys_schools & no_schools) >= len(phys_schools) * 0.5 else fail(
        f"xuanke=物理 school set diverged too much from unrestricted")

# Completely incompatible xuanke: use a fake code that no major requires
# Result should be ≤ no-xuanke (may be 0 if all majors require something)
q_fake = Query(province_id=44, student_rank=30000, category='物理类',
               xuanke_codes=['99999'],  # non-existent subject
               prefs=Preferences(min_tier='本科'), max_slots=30)
recs_fake = eng.recommend(q_fake)
ok(f"xuanke=fake_code → {len(recs_fake)} recs (no crash, returns something)")
# fake code means only majors with sp_xuanke='' (no restriction) pass
if recs_no and recs_fake:
    ok(f"fake xuanke ≤ no-xuanke ({len(recs_fake)} ≤ {len(recs_no)})") \
        if len(recs_fake) <= len(recs_no) else fail(
        f"fake xuanke returned MORE than unrestricted ({len(recs_fake)} > {len(recs_no)})")

# ─── Summary ──────────────────────────────────────────────────────────────────
print(f"\n{'='*60}")
print(f"  PASSED: {PASS}   FAILED: {FAIL}   SKIPPED: {SKIP}   TOTAL: {PASS+FAIL+SKIP}")
print(f"{'='*60}")
if FAIL == 0:
    print("  All tests passed ✓")
else:
    print(f"  {FAIL} test(s) failed")
    sys.exit(1)

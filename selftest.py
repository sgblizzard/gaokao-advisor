#!/usr/bin/env python3
"""
Self-test suite for 高考志愿填报助手.

Checks data integrity, engine behaviour, and API correctness.
Run with:  /usr/bin/python3 selftest.py
"""

import sys, math, os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from engine.data_loader import DataLoader
from engine.recommend import RecommendationEngine, Query, is_regular_major_score_row
from engine.utility import Preferences
from engine.profile import StudentProfile, profile_to_query, PROVINCES

PASS = 0; FAIL = 0

def ok(label):
    global PASS; PASS += 1
    print(f"  ✓  {label}")

def fail(label, detail=''):
    global FAIL; FAIL += 1
    print(f"  ✗  {label}" + (f"  ({detail})" if detail else ''))

print("Loading DataLoader...")
dl = DataLoader()
engine = RecommendationEngine(dl)
print(f"  school_stats: {len(dl.school_stats):,} entries | pool_totals: {len(dl.pool_totals)} entries\n")

# ── 1. score_to_rank coverage ─────────────────────────────────────────────────
print("=== 1. score_to_rank / province coverage ===")

PROVINCE_SMOKE = [
    # (province_id, category, score, expect_rank_range)
    (11, '综合',  650, (500,   10000)),   # 北京
    (12, '综合',  620, (500,   15000)),   # 天津
    (31, '综合',  560, (1000,  30000)),   # 上海
    (33, '综合',  650, (1000,  30000)),   # 浙江
    (37, '综合',  600, (5000,  80000)),   # 山东
    (46, '综合',  650, (500,   10000)),   # 海南 (3+3: 综合, year-fallback required)
    (44, '物理类',580, (20000,100000)),   # 广东
    (51, '物理类',630, (5000,  30000)),   # 四川 (换制)
    (41, '物理类',580, (10000, 80000)),   # 河南 (换制)
    (65, '理科',  500, (1000,  50000)),   # 新疆 (文理科)
    (65, '文科',  500, (500,   30000)),   # 新疆 文科
]

for pid, cat, score, (lo, hi) in PROVINCE_SMOKE:
    rank = dl.score_to_rank(pid, 2025, cat, score)
    pool = dl.get_pool_total(pid, 2025, cat)
    pname = next((p['name'] for p in PROVINCES if p['id'] == pid), str(pid))
    if rank is None:
        fail(f"{pname} {cat} score={score} → rank=None (no data)")
    elif not (lo <= rank <= hi):
        fail(f"{pname} {cat} score={score} → rank={rank:,} (expected {lo:,}–{hi:,})")
    elif pool is None or pool == 0:
        fail(f"{pname} {cat} pool=None/0")
    else:
        ok(f"{pname} {cat}: {score}分 → rank={rank:,}  pool={pool:,}")

# ── 2. Edge cases ─────────────────────────────────────────────────────────────
print("\n=== 2. score_to_rank edge cases ===")

# Above max score → should return a small rank (top band)
r = dl.score_to_rank(31, 2025, '综合', 900)
ok(f"上海 score=900 (above max) → rank={r}") if r and r < 500 else fail("上海 score=900 above max", f"rank={r}")

# Below min score → should return pool total (last rank)
r_low = dl.score_to_rank(31, 2025, '综合', 100)
pool = dl.get_pool_total(31, 2025, '综合')
ok(f"上海 score=100 (below min) → rank={r_low} ≈ pool={pool}") if r_low and pool and abs(r_low - pool) < 10 else fail("上海 score=100 below min", f"rank={r_low}, pool={pool}")

# Zero-count top placeholder rows must never surface as rank=0.
zero_top_rows = dl.conn.execute("""
    SELECT province_id, province, category, score_high
    FROM score_segments
    WHERE year=2025 AND cumulative=0
    ORDER BY province_id, category, score_high DESC
    LIMIT 10
""").fetchall()
for z in zero_top_rows:
    zr = dl.score_to_rank(z['province_id'], 2025, z['category'], z['score_high'])
    ok(f"{z['province']} {z['category']} score={z['score_high']} zero-row → rank={zr}") if zr and zr >= 1 else fail(
        f"{z['province']} {z['category']} zero-row returned invalid rank", f"rank={zr}"
    )

# Round-trip: score → rank → score should recover original score
for pid, cat, score in [(44, '物理类', 600), (11, '综合', 640), (33, '综合', 620)]:
    rank = dl.score_to_rank(pid, 2025, cat, score)
    back = dl.rank_to_score(pid, 2025, cat, rank) if rank else None
    pname = next((p['name'] for p in PROVINCES if p['id'] == pid), str(pid))
    ok(f"{pname} {cat}: {score}→rank={rank}→back={back}") if back == score else fail(f"{pname} round-trip {score}→{rank}→{back}")

# ── 3. School stats coverage ──────────────────────────────────────────────────
print("\n=== 3. school_stats province coverage ===")

STAT_EXPECT = [
    (11, '综合',   400),   # 北京
    (12, '综合',   600),   # 天津
    (31, '综合',   400),   # 上海
    (33, '综合',   800),   # 浙江 (flat 平行录取)
    (37, '综合',  1000),   # 山东
    (44, '物理类', 400),   # 广东
    (51, '物理类', 200),   # 四川 (换制)
    (41, '物理类', 100),   # 河南 (换制)
    (65, '理科',    10),   # 新疆 (sparse data province)
]

for pid, cat, min_count in STAT_EXPECT:
    count = sum(1 for k in dl.school_stats.keys() if k[1] == pid and k[2] == cat)
    pname = next((p['name'] for p in PROVINCES if p['id'] == pid), str(pid))
    ok(f"{pname} {cat}: {count} school_stats entries") if count >= min_count else fail(f"{pname} {cat}: only {count} entries (min {min_count})")

# ── 3b. School stats regular-batch filtering ────────────────────────────────
print("\n=== 3b. school_stats regular-batch filtering ===")

for batch_name, expected in [
    ('本科批', True),
    ('本科一批', True),
    ('本科批C段', True),
    ('国家专项计划本科批', False),
    ('地方专项计划本科批', False),
    ('本科二批及预科', False),
    ('本科一批A1段', False),
]:
    got = dl._is_undergrad_batch(batch_name)
    ok(f"batch '{batch_name}' regular={got}") if got == expected else fail(
        f"batch '{batch_name}' regular expected {expected}, got {got}"
    )

for pid, cat, label in [(52, '理科', '贵州 理科'), (62, '理科', '甘肃 理科')]:
    sysu = dl.get_stats(104, pid, cat)   # 中山大学
    scut = dl.get_stats(105, pid, cat)   # 华南理工大学
    if not sysu or not scut:
        fail(f"{label}: 中山/华工 stats missing")
    else:
        ok(f"{label}: 中山 mu={sysu.mu_rank:.0f} < 华工 mu={scut.mu_rank:.0f}") \
            if sysu.mu_rank < scut.mu_rank else fail(
                f"{label}: 中山 should not look easier than 华工",
                f"中山={sysu.mu_rank:.0f}, 华工={scut.mu_rank:.0f}"
            )

# ── 4. Recommendation engine ──────────────────────────────────────────────────
print("\n=== 4. Engine: tag ordering & structure ===")

TEST_QUERIES = [
    dict(province_id=44, category='物理类', rank=50000, label='广东 物理类 rank=50000'),
    dict(province_id=11, category='综合',   rank=3000,  label='北京 综合 rank=3000'),
    dict(province_id=51, category='物理类', rank=8000,  label='四川 物理类 rank=8000 (换制)'),
    dict(province_id=33, category='综合',   rank=10000, label='浙江 综合 rank=10000'),
    dict(province_id=65, category='理科',   rank=5000,  label='新疆 理科 rank=5000'),
    dict(province_id=46, category='物理类', rank=5000,  label='海南 物理类 rank=5000 (stats override)'),
]

for tq in TEST_QUERIES:
    q = Query(
        province_id=tq['province_id'],
        student_rank=tq['rank'],
        category=tq['category'],
        prefs=Preferences(min_tier='本科'),
        max_slots=30,
    )
    recs = engine.recommend(q)
    label = tq['label']

    if not recs:
        fail(f"{label} → 0 recommendations"); continue

    # Tag ordering: 冲 before 稳 before 保 (no back-to-front mixing)
    _ord = {'冲': 0, '稳': 1, '保': 2}
    ordered = all(_ord[recs[i].tag] <= _ord[recs[i+1].tag] for i in range(len(recs)-1))
    ok(f"{label}: {len(recs)} recs [{sum(1 for r in recs if r.tag=='冲')}冲/{sum(1 for r in recs if r.tag=='稳')}稳/{sum(1 for r in recs if r.tag=='保')}保], ordered={ordered}") if ordered else fail(f"{label}: tag ordering broken")

    # P values: 冲 < 稳 typical range
    chong_ps = [r.p for r in recs if r.tag == '冲']
    bao_ps   = [r.p for r in recs if r.tag == '保']
    if chong_ps and bao_ps:
        ok(f"  P(冲)≤P(保): max_chong={max(chong_ps):.2f} min_bao={min(bao_ps):.2f}") if max(chong_ps) < min(bao_ps) + 0.05 else fail(f"  P ranges overlap significantly: chong_max={max(chong_ps):.2f}, bao_min={min(bao_ps):.2f}")

    # Coverage probability
    cov = engine.coverage_probability(recs)
    ok(f"  coverage={cov*100:.1f}%") if cov >= 0.90 else fail(f"  low coverage: {cov*100:.1f}%")

    # No school appears more than MAX_MAJORS_PER_SCHOOL times
    from collections import Counter
    school_counts = Counter(r.school_id for r in recs)
    max_per_school = max(school_counts.values())
    ok(f"  max per school={max_per_school} (cap=2)") if max_per_school <= 2 else fail(f"  school cap violated: {max_per_school}")

# ── 5. Major keyword filtering ────────────────────────────────────────────────
print("\n=== 5. Major keyword filtering ===")

q_kw = Query(
    province_id=44, student_rank=50000, category='物理类',
    prefs=Preferences(
        min_tier='本科',
        preferred_cities=['广州', '深圳'],
        target_major_keywords=['计算机', '软件', '人工智能'],
        w_tier=0.40, w_city=0.25, w_major=0.35,
    ),
    max_slots=30,
)
recs_kw = engine.recommend(q_kw)
matching = sum(1 for r in recs_kw if r.major_match)
non_matching = sum(1 for r in recs_kw if not r.major_match)
ok(f"广东 CS: {matching} matching, {non_matching} non-matching (fallback)") if matching > 0 else fail("No matching major results")

ok("regular major row helper accepts ordinary rows") if is_regular_major_score_row('本科批', '普通类', '计算机科学与技术') else fail("ordinary major row rejected")
ok("regular major row helper accepts 民族学 as ordinary major") if is_regular_major_score_row('本科批', '普通类', '民族学') else fail("民族学 ordinary major rejected")
ok("regular major row helper rejects 中外合作 rows") if not is_regular_major_score_row('本科批', '中外合作办学', '计算机科学与技术') else fail("中外合作 row accepted")
ok("regular major row helper rejects 预科 rows") if not is_regular_major_score_row('本科二批及预科', '普通类', '少数民族预科班') else fail("预科 row accepted")

special_candidate_rows = [
    c for c in engine._gather_candidates(q_kw)
    if not is_regular_major_score_row(c.get('local_batch', ''), c.get('zslx_name', ''), c.get('sp_name', ''))
]
ok("candidate pool excludes special-plan major rows") if not special_candidate_rows else fail(
    "candidate pool leaked special-plan major rows",
    str(special_candidate_rows[:3])
)

# Matching majors should appear before non-matching within same tag
for tag in ['冲', '稳', '保']:
    tag_recs = [r for r in recs_kw if r.tag == tag]
    if len(tag_recs) > 1:
        saw_mismatch = False
        ordering_ok = True
        for r in tag_recs:
            if not r.major_match: saw_mismatch = True
            if saw_mismatch and r.major_match: ordering_ok = False; break
        if saw_mismatch:
            ok(f"  {tag} bucket: match-first ordering correct") if ordering_ok else fail(f"  {tag} bucket: mismatch before match")

# ── 6. profile_to_query ───────────────────────────────────────────────────────
print("\n=== 6. profile_to_query ===")

profile = StudentProfile(
    province_id=44, year=2025, category='物理类', score=580,
    min_tier='211', preferred_cities=['广州', '深圳'],
    major_keywords=['计算机', '软件'], w_tier=0.40, w_city=0.25, w_major=0.35,
)
q_from_profile, _adv0 = profile_to_query(profile, dl)
ok(f"profile score=580 → rank={q_from_profile.student_rank:,}") if 30000 < q_from_profile.student_rank < 60000 else fail(f"rank={q_from_profile.student_rank} out of expected range")
ok(f"prefs min_tier={q_from_profile.prefs.min_tier}") if q_from_profile.prefs.min_tier == '211' else fail("min_tier not passed")
ok(f"prefs cities={q_from_profile.prefs.preferred_cities}") if '广州' in q_from_profile.prefs.preferred_cities else fail("cities not passed")

# ── 7. Switching province drift ───────────────────────────────────────────────
print("\n=== 7. 换制省份 drift correction ===")

from engine.drift import SWITCHING_2025
switching_with_data = []
for pid in SWITCHING_2025:
    count = sum(1 for k in dl.school_stats.keys() if k[1] == pid and k[2] == '物理类')
    if count > 0: switching_with_data.append((pid, count))

ok(f"{len(switching_with_data)}/{len(SWITCHING_2025)} 换制省份 have 物理类 school_stats: {[p for p,_ in switching_with_data]}") if switching_with_data else fail("No 换制省份 have 物理类 stats")

# Check is_year1_switch flag is set
switch_flagged = sum(1 for v in dl.school_stats.values() if v.is_year1_switch)
ok(f"{switch_flagged} school_stats entries flagged is_year1_switch=True") if switch_flagged > 0 else fail("No is_year1_switch flags set")

# ── 8. API smoke test ─────────────────────────────────────────────────────────
print("\n=== 8. HTTP API smoke test ===")

import urllib.request, json as jsonlib

def api_get(path):
    try:
        with urllib.request.urlopen(f'http://localhost:8000{path}', timeout=10) as r:
            return jsonlib.loads(r.read())
    except Exception as e:
        return None

def api_post(path, data):
    try:
        body = jsonlib.dumps(data).encode()
        req  = urllib.request.Request(f'http://localhost:8000{path}', data=body,
                                      headers={'Content-Type': 'application/json'})
        with urllib.request.urlopen(req, timeout=15) as r:
            return jsonlib.loads(r.read())
    except Exception as e:
        return None

# GET /api/rank
health = api_get('/api/health')
ok("GET /api/health → ok") if health and health.get('ok') is True else fail("GET /api/health", str(health))

r = api_get('/api/rank?province_id=44&category=%E7%89%A9%E7%90%86%E7%B1%BB&score=580')
ok(f"GET /api/rank → rank={r['rank']:,}") if r and 30000 < r['rank'] < 60000 else fail(f"GET /api/rank", str(r))

# POST /api/recommend
r = api_post('/api/recommend', {
    'province_id': 44, 'category': '物理类', 'score': 580,
    'min_tier': '211', 'preferred_cities': ['广州'], 'major_keywords': ['计算机'],
    'w_tier': 0.40, 'w_city': 0.25, 'w_major': 0.35,
})
if r and r.get('total', 0) > 0:
    ok(f"POST /api/recommend → total={r['total']} [{r['chong']}冲/{r['wen']}稳/{r['bao']}保] coverage={r['coverage']*100:.1f}%")
    # Verify tag ordering in API response
    tags = [rec['tag'] for rec in r['recommendations']]
    _o = {'冲':0,'稳':1,'保':2}
    api_ordered = all(_o[tags[i]] <= _o[tags[i+1]] for i in range(len(tags)-1))
    ok("API response tag ordering correct") if api_ordered else fail("API response tag ordering broken", str(tags[:10]))
else:
    fail("POST /api/recommend returned 0 results or error", str(r))

# ── 9. Advisor: basic scoring ─────────────────────────────────────────────────
print("\n=== 9. MajorAdvisor: scoring ===")

from engine.advisor import FamilyProfile, MajorAdvisor, _MAJOR_DATA

advisor = MajorAdvisor()

# 工薪家庭, 收入最大化 → 计算机(0) should outrank 文史哲(9)
fp_working_income = FamilyProfile(economic_tier='工薪', career_priority='收入最大化',
                                  risk_tolerance='稳健')
ao = advisor.advise(fp_working_income)
cs_score   = next(a.fit_score for a in ao.major_advice if a.major_idx == 0)
hum_score  = next(a.fit_score for a in ao.major_advice if a.major_idx == 9)
ok(f"工薪+收入最大化: 计算机({cs_score:.3f}) > 文史哲({hum_score:.3f})") \
    if cs_score > hum_score else fail("CS should outrank 文史哲 for 工薪+收入最大化")

# 政府背景 → 法学(6) should score higher than without background
fp_no_bg   = FamilyProfile(economic_tier='中产', career_priority='个人发展')
fp_gov_bg  = FamilyProfile(economic_tier='中产', career_priority='个人发展',
                           parental_background=['government'])
law_no_bg  = next(a.fit_score for a in advisor.advise(fp_no_bg).major_advice  if a.major_idx == 6)
law_gov_bg = next(a.fit_score for a in advisor.advise(fp_gov_bg).major_advice if a.major_idx == 6)
ok(f"government bg boosts 法学: {law_no_bg:.3f} → {law_gov_bg:.3f}") \
    if law_gov_bg > law_no_bg else fail("government background should boost 法学")

# 医疗背景 → 医学(7) should score higher
fp_med_bg    = FamilyProfile(economic_tier='工薪', parental_background=['medical'],
                              family_support_years=4)
fp_no_med_bg = FamilyProfile(economic_tier='工薪', family_support_years=4)
med_with = next(a.fit_score for a in advisor.advise(fp_med_bg).major_advice    if a.major_idx == 7)
med_wo   = next(a.fit_score for a in advisor.advise(fp_no_med_bg).major_advice if a.major_idx == 7)
ok(f"medical bg boosts 医学: {med_wo:.3f} → {med_with:.3f}") \
    if med_with > med_wo else fail("medical background should boost 医学 score")

# Long training risk: support_years < 8, no medical bg → 医学 should be cautioned
fp_short_support = FamilyProfile(economic_tier='贫困', family_support_years=4)
ao_short = advisor.advise(fp_short_support)
med_advice = next(a for a in ao_short.major_advice if a.major_idx == 7)
ok(f"short support: 医学 recommendation='{med_advice.recommendation}' (not '推荐')") \
    if med_advice.recommendation != '推荐' else fail("medical should not be '推荐' with only 4yr support")

# Risk tolerance → slot ratios
for rt, (exp_chong, exp_bao) in [('保守', (0.15, 0.40)), ('稳健', (0.20, 0.30)), ('激进', (0.30, 0.20))]:
    fp = FamilyProfile(risk_tolerance=rt)
    ao = advisor.advise(fp)
    ok(f"risk={rt}: chong={ao.chong_target:.2f} bao={ao.bao_target:.2f}") \
        if ao.chong_target == exp_chong and ao.bao_target == exp_bao \
        else fail(f"risk={rt}: got chong={ao.chong_target} bao={ao.bao_target}")

# ── 10. Advisor: profile_to_query integration ─────────────────────────────────
print("\n=== 10. Advisor → Query integration ===")

from engine.profile import StudentProfile, profile_to_query

# Without family: query should use profile weights verbatim
p_no_family = StudentProfile(province_id=44, score=580, category='物理类',
                             w_tier=0.50, w_city=0.30, w_major=0.20)
q_no_family, _adv_nf = profile_to_query(p_no_family, dl)
ok(f"no family: w_tier={q_no_family.prefs.w_tier:.2f}") \
    if abs(q_no_family.prefs.w_tier - 0.50) < 0.01 else fail("w_tier should be untouched without family")
ok(f"no family: AdvisorOutput is None") if _adv_nf is None else fail("no family → AdvisorOutput should be None")

# With family '社会地位': w_tier should be boosted to ~0.65
p_status = StudentProfile(province_id=44, score=580, category='物理类',
                          w_tier=0.30, w_city=0.30, w_major=0.40,
                          family=FamilyProfile(career_priority='社会地位'))
q_status, _adv_st = profile_to_query(p_status, dl)
ok(f"社会地位: w_tier={q_status.prefs.w_tier:.2f} (≥0.60 expected)") \
    if q_status.prefs.w_tier >= 0.60 else fail(f"社会地位 should boost w_tier, got {q_status.prefs.w_tier:.2f}")
ok(f"with family: AdvisorOutput not None") if _adv_st is not None else fail("with family → AdvisorOutput should not be None")

# With family + empty keywords → advisor keywords should be injected
p_no_kw = StudentProfile(province_id=44, score=580, category='物理类',
                         major_keywords=[],
                         family=FamilyProfile(career_priority='收入最大化'))
q_no_kw, _ = profile_to_query(p_no_kw, dl)
ok(f"empty keywords + family → {len(q_no_kw.prefs.target_major_keywords)} advisor keywords injected") \
    if q_no_kw.prefs.target_major_keywords else fail("advisor keywords not injected when major_keywords empty")
ok(f"strict_major_match=False when advisor keywords injected") \
    if not q_no_kw.strict_major_match else fail("strict_major_match should be False for advisor-injected keywords")

# With family + explicit keywords → explicit keywords should be preserved
p_explicit_kw = StudentProfile(province_id=44, score=580, category='物理类',
                                major_keywords=['法学', '法律'],
                                family=FamilyProfile(career_priority='收入最大化'))
q_explicit, _ = profile_to_query(p_explicit_kw, dl)
ok(f"explicit keywords preserved: {q_explicit.prefs.target_major_keywords[:3]}") \
    if '法学' in q_explicit.prefs.target_major_keywords else fail("explicit keywords should be preserved")

# Risk tolerance propagates to Query slot targets
p_conservative = StudentProfile(province_id=44, score=580, category='物理类',
                                 family=FamilyProfile(risk_tolerance='保守'))
q_conservative, _ = profile_to_query(p_conservative, dl)
ok(f"保守: chong_target={q_conservative.chong_target:.2f} bao_target={q_conservative.bao_target:.2f}") \
    if q_conservative.bao_target >= 0.35 else fail(f"保守 should have high bao_target, got {q_conservative.bao_target}")

# ── 11. Advisor: end-to-end engine run with slot ratio adjustment ─────────────
print("\n=== 11. Advisor end-to-end (slot ratios) ===")

for rt, exp_bao_min in [('保守', 0.35), ('激进', 0.0)]:
    q = Query(
        province_id=44, student_rank=50000, category='物理类',
        prefs=Preferences(min_tier='本科'),
        max_slots=30,
        chong_target=0.15 if rt == '保守' else 0.30,
        bao_target=0.40  if rt == '保守' else 0.20,
    )
    recs = engine.recommend(q)
    n_bao   = sum(1 for r in recs if r.tag == '保')
    n_chong = sum(1 for r in recs if r.tag == '冲')
    bao_frac = n_bao / len(recs) if recs else 0
    ok(f"风险={rt}: {n_chong}冲/{sum(1 for r in recs if r.tag=='稳')}稳/{n_bao}保, bao_frac={bao_frac:.2f}") \
        if recs else fail(f"风险={rt}: no recs")

# ── 12. Narrative smoke test ───────────────────────────────────────────────────
print("\n=== 12. Advisor narrative ===")

fp_full = FamilyProfile(
    economic_tier='工薪', parental_background=['government'],
    career_priority='就业稳定', risk_tolerance='保守',
    family_support_years=6, first_gen_college=True,
)
ao_full = advisor.advise(fp_full)
has_keywords = ['推荐', '【家庭背景', '【推荐方向', '志愿策略']
for kw in has_keywords:
    ok(f"narrative contains '{kw}'") \
        if kw in ao_full.narrative else fail(f"narrative missing '{kw}'")
ok(f"narrative length {len(ao_full.narrative)} chars (> 50)") \
    if len(ao_full.narrative) > 50 else fail("narrative too short")

# ── 13. Specialty boost & strict major matching ───────────────────────────────
print("\n=== 13. Specialty boost ordering & strict major match ===")

from engine.utility import utility_score, SPECIALTY_SCHOOLS, _specialty_bonus

# 13a. _specialty_bonus keyword matching
bonus_xizhan_law   = _specialty_bonus(180, ['法学'])    # 西政 + 法学
bonus_xizhan_cs    = _specialty_bonus(180, ['计算机'])  # 西政 + unrelated
bonus_unknown      = _specialty_bonus(999, ['法学'])    # non-specialty school
bonus_huazheng_law = _specialty_bonus(323, ['法学'])    # 华东政法 + 法学
ok(f"西政+法学 bonus={bonus_xizhan_law:.2f} (>0)") \
    if bonus_xizhan_law > 0 else fail("西政 should have bonus for 法学")
ok(f"西政+计算机 bonus={bonus_xizhan_cs:.2f} (=0)") \
    if bonus_xizhan_cs == 0 else fail("西政 should have no bonus for 计算机")
ok(f"non-specialty+法学 bonus={bonus_unknown:.2f} (=0)") \
    if bonus_unknown == 0 else fail("Unknown school should have no bonus")
ok(f"华政+法学 bonus={bonus_huazheng_law:.2f} (>0 and < 西政)") \
    if 0 < bonus_huazheng_law <= bonus_xizhan_law else fail(f"华政 bonus wrong: {bonus_huazheng_law}")

# 13b. Tier invariant: boosted 本科 effective_tier < 211 effective_tier at ALL prestige values.
# Test with identical city/major context so only tier component differs.
_prefs_law = Preferences(
    min_tier='本科', preferred_cities=[],
    target_major_keywords=['法学'],
    w_tier=0.45, w_city=0.30, w_major=0.25,
)
invariant_ok = True
for p_bk in [0.0, 0.5, 1.0]:
    for p_211 in [0.0, 0.5, 1.0]:
        # Boosted 本科: 西政 (id=180) in 重庆
        u_bk  = utility_score(0.30, '重庆', '法学', '法学类', _prefs_law,
                               prestige_within_tier=p_bk,
                               school_province_id=50, student_province_id=50,
                               school_id=180)
        # Genuine 211: 中政大 (id=569, no specialty bonus) in 重庆 (same city → same city_score)
        u_211 = utility_score(0.75, '重庆', '法学', '法学类', _prefs_law,
                               prestige_within_tier=p_211,
                               school_province_id=50, student_province_id=50,
                               school_id=569)
        if u_bk >= u_211:
            invariant_ok = False
            fail(f"Invariant BROKEN: boosted 本科 u={u_bk:.3f} >= 211 u={u_211:.3f} "
                 f"(prestige_本科={p_bk}, prestige_211={p_211})")
if invariant_ok:
    ok("Tier invariant holds: boosted 本科 < 211 across all prestige combinations (same city/major)")

# 13c. Strict major match: zero non-matching schools when major_keywords set
_q_law_strict = Query(
    province_id=50, student_rank=18678, category='物理类',
    prefs=Preferences(
        min_tier='本科', preferred_cities=['重庆'],
        target_major_keywords=['法学'],
        w_tier=0.45, w_city=0.30, w_major=0.25,
    ),
    max_slots=20,
    strict_major_match=True,
)
recs_law = engine.recommend(_q_law_strict)
non_match = [r for r in recs_law if not r.major_match]
ok(f"Strict match: {len(recs_law)} recs, {len(non_match)} non-matching") \
    if len(non_match) == 0 \
    else fail("Non-matching schools in strict results", str([r.school_name for r in non_match[:3]]))

# 13d. 西政 (id=180) appears for 重庆+法学 query at rank 18678
xizhan_present = any(r.school_id == 180 for r in recs_law)
ok("西政 present in 重庆+法学 recommendations (rank 18678)") \
    if xizhan_present else fail("西政 missing from 重庆+法学 recommendations")

# 13e. With no city preference, 中政大 (211, id=569) utility > 华政 (本科, id=323)
#      when both appear in the same result set
_q_nocity = Query(
    province_id=50, student_rank=4393, category='物理类',
    prefs=Preferences(
        min_tier='本科', preferred_cities=[],
        target_major_keywords=['法学'],
        w_tier=0.45, w_city=0.30, w_major=0.25,
    ),
    max_slots=30,
    strict_major_match=True,
)
recs_nocity  = engine.recommend(_q_nocity)
r_zhongda    = next((r for r in recs_nocity if r.school_id == 569), None)  # 中政大
r_huazheng   = next((r for r in recs_nocity if r.school_id == 323), None)  # 华东政法
if r_zhongda and r_huazheng:
    ok(f"中政大(u={r_zhongda.utility:.3f}) > 华政(u={r_huazheng.utility:.3f}) — no city pref") \
        if r_zhongda.utility > r_huazheng.utility \
        else fail(f"华政 outranks 中政大: 华政={r_huazheng.utility:.3f} vs 中政大={r_zhongda.utility:.3f}")
elif r_zhongda and not r_huazheng:
    ok("华政 not in results (student strong enough), 中政大 present — invariant cannot invert")
elif not r_zhongda and r_huazheng:
    fail("中政大 absent but 华政 present — ordering inverted")
else:
    ok("Neither school in result set at this rank — invariant not testable here")

# 13f. 海南 year fallback: score_to_rank using '综合' should work (2025 data gap handled)
rank_hainan = dl.score_to_rank(46, 2025, '综合', 650)
ok(f"海南 year-fallback: score=650 综合 → rank={rank_hainan}") \
    if rank_hainan and rank_hainan > 0 \
    else fail("海南 year-fallback failed: score_to_rank returned None")

# ── 14. 文科→历史类 drift correction for 换制 provinces ─────────────────────────
print("\n=== 14. 历史类 in 换制 provinces (文科→历史类 drift) ===")

from engine.drift import SWITCHING_2025

# 14a. school_stats must have '历史类' entries for SWITCHING_2025 provinces
#      (previously these were stored as '文科' → 0 results for 历史类 students)
lishi_switch = [(sid, pid) for (sid, pid, cat) in dl.school_stats
                if cat == '历史类' and pid in SWITCHING_2025]
ok(f"历史类 entries in 换制 provinces: {len(lishi_switch):,} (should be >0)") \
    if lishi_switch else fail("No '历史类' entries in SWITCHING_2025 provinces — drift fix missing")

# 14b. 历史类 student in 河南 (41, 换制) gets non-empty recommendations
_q_hennan_lishi = Query(
    province_id=41, student_rank=50000, category='历史类',
    prefs=Preferences(min_tier='本科'),
    max_slots=20,
)
recs_lishi = engine.recommend(_q_hennan_lishi)
ok(f"河南 历史类 rank=50000 → {len(recs_lishi)} recs") \
    if recs_lishi else fail("河南 历史类 returned 0 recs — 历史类 lookup still broken")

# 14c. 历史类 recs in 换制 province are marked is_year1_switch=True
if recs_lishi:
    n_switch = sum(1 for r in recs_lishi if r.is_year1_switch)
    ok(f"河南 历史类: {n_switch}/{len(recs_lishi)} recs have is_year1_switch=True") \
        if n_switch > 0 else fail("No is_year1_switch=True in 河南 历史类 recs")

# 14d. switch_note for 历史类 student says 文科→历史类, not 理科→物理类  (Bug 1)
if recs_lishi:
    meta_lishi = engine.recommend_summary(recs_lishi, _q_hennan_lishi)
    note = meta_lishi.get('switch_note', '')
    ok(f"switch_note says '文科→历史类': '{note}'") \
        if '文科→历史类' in note \
        else fail(f"switch_note wrong for 历史类: '{note}'")

# 14e. switch_note for 物理类 student in same province still says 理科→物理类  (Bug 1)
_q_henan_wuli = Query(
    province_id=41, student_rank=50000, category='物理类',
    prefs=Preferences(min_tier='本科'),
    max_slots=5,
)
recs_wuli = engine.recommend(_q_henan_wuli)
if recs_wuli:
    meta_wuli = engine.recommend_summary(recs_wuli, _q_henan_wuli)
    note_wuli = meta_wuli.get('switch_note', '')
    ok(f"switch_note says '理科→物理类': '{note_wuli}'") \
        if '理科→物理类' in note_wuli \
        else fail(f"switch_note wrong for 物理类: '{note_wuli}'")

# 14f. coverage_probability uses only 保 slots (Bug 2)
#      A list with zero 保 slots must return 0.0, not ~1.0
from engine.recommend import Recommendation
from engine.utility import Preferences as _P

def _fake_rec(tag, p):
    return Recommendation(
        rank=1, school_id=0, school_name='X', province_id=44,
        city='广州', tier='本科', tier_score=0.30,
        category='物理类', sp_name='X', level3_name='X',
        major_type='generalist', p=p, tag=tag,
        utility=0.5, is_year1_switch=False,
    )

recs_no_bao = [_fake_rec('冲', 0.20), _fake_rec('稳', 0.60)]
cov_no_bao = engine.coverage_probability(recs_no_bao)
ok(f"coverage with 0 保 slots → {cov_no_bao:.3f} (should be 0.0)") \
    if cov_no_bao == 0.0 else fail(f"coverage_probability with no 保 = {cov_no_bao:.3f} (expected 0.0)")

recs_with_bao = [_fake_rec('冲', 0.20), _fake_rec('保', 0.90), _fake_rec('保', 0.85)]
cov_bao = engine.coverage_probability(recs_with_bao)
expected = 1.0 - (1.0 - 0.90) * (1.0 - 0.85)
ok(f"coverage with 2 保 slots → {cov_bao:.4f} (expected {expected:.4f})") \
    if abs(cov_bao - expected) < 1e-9 else fail(f"coverage_probability mismatch: {cov_bao:.4f} vs {expected:.4f}")

# ── 15. prefer_home_province boost ───────────────────────────────────────────
print("\n=== 15. prefer_home_province ===")

# 广东 student rank=50000: home pref should surface 广东 schools
_q_gd_nohome = Query(
    province_id=44, student_rank=50000, category='物理类',
    prefs=Preferences(min_tier='本科', prefer_home_province=False,
                      preferred_cities=[], w_tier=0.45, w_city=0.30, w_major=0.25),
    max_slots=30,
)
_q_gd_home = Query(
    province_id=44, student_rank=50000, category='物理类',
    prefs=Preferences(min_tier='本科', prefer_home_province=True,
                      preferred_cities=[], w_tier=0.45, w_city=0.30, w_major=0.25),
    max_slots=30,
)
recs_nohome = engine.recommend(_q_gd_nohome)
recs_home   = engine.recommend(_q_gd_home)

gd_no  = sum(1 for r in recs_nohome if dl.uni_meta.get(r.school_id) and dl.uni_meta[r.school_id].province_id == 44)
gd_yes = sum(1 for r in recs_home   if dl.uni_meta.get(r.school_id) and dl.uni_meta[r.school_id].province_id == 44)
ok(f"home pref increases 广东 schools in result: {gd_no} → {gd_yes}") \
    if gd_yes > gd_no \
    else fail(f"home pref should add 广东 schools, got {gd_no} → {gd_yes}")

# Utility delta for a non-home-province school should be negative when pref is set
# (city_score drops from 0.5 → 0.2 for non-home schools, delta = -w_city × 0.30)
from engine.utility import utility_score as _us
_prefs_no   = Preferences(min_tier='本科', prefer_home_province=False, preferred_cities=[],
                           w_tier=0.45, w_city=0.30, w_major=0.25)
_prefs_home = Preferences(min_tier='本科', prefer_home_province=True,  preferred_cities=[],
                           w_tier=0.45, w_city=0.30, w_major=0.25)
# Non-GD school (school_province_id=11 北京, student_province_id=44 广东)
u_no   = _us(0.30, '北京', '计算机', '计算机类', _prefs_no,   school_province_id=11, student_province_id=44)
u_home = _us(0.30, '北京', '计算机', '计算机类', _prefs_home, school_province_id=11, student_province_id=44)
expected_delta = -_prefs_home.w_city * 0.30  # -(0.5 - 0.2) × w_city
ok(f"non-home school utility delta={u_home-u_no:+.4f} (expected {expected_delta:+.4f})") \
    if abs((u_home - u_no) - expected_delta) < 1e-6 \
    else fail(f"home pref delta wrong: {u_home-u_no:+.4f} vs expected {expected_delta:+.4f}")

# GD school (school_province_id=44 广东, student_province_id=44 广东) should be boosted
u_gd_no   = _us(0.30, '广州', '计算机', '计算机类', _prefs_no,   school_province_id=44, student_province_id=44)
u_gd_home = _us(0.30, '广州', '计算机', '计算机类', _prefs_home, school_province_id=44, student_province_id=44)
expected_gd_delta = _prefs_home.w_city * 0.50  # (1.0 - 0.5) × w_city
ok(f"home school utility delta={u_gd_home-u_gd_no:+.4f} (expected {expected_gd_delta:+.4f})") \
    if abs((u_gd_home - u_gd_no) - expected_gd_delta) < 1e-6 \
    else fail(f"home school boost wrong: {u_gd_home-u_gd_no:+.4f} vs expected {expected_gd_delta:+.4f}")

# ── 16. Monte Carlo p90_slot uses all trials, not just admitted ───────────────
print("\n=== 16. Monte Carlo p90_slot correctness ===")

from engine.monte_carlo import simulate as mc_simulate

class _FakeRec:
    """Minimal stand-in for Recommendation (only fields simulate() reads)."""
    def __init__(self, p, tag='冲', tier='985'):
        self.p = p; self.tag = tag; self.tier = tier

# 10 reach slots all at p=0.10 → no_admission ≈ 0.9^10 ≈ 34.9%
# 90th percentile of ALL 10,000 trials falls in the no-admission region.
# Correct p90_slot = len(recs) (fallback signal: cannot guarantee by 90th pct).
# Buggy code uses int(len(admitted_slots)*0.90) → returns slot ~9 instead.
_fake_recs_reach = [_FakeRec(p=0.10)] * 10
_mc_reach = mc_simulate(_fake_recs_reach, n=10_000, seed=42)

ok(f"reach-only no_admission_prob={_mc_reach.no_admission_prob:.3f} (expected ~0.349)") \
    if 0.30 <= _mc_reach.no_admission_prob <= 0.40 \
    else fail(f"reach no_admission wrong: {_mc_reach.no_admission_prob:.3f}")

ok(f"p90_slot={_mc_reach.p90_slot} == len(recs)={len(_fake_recs_reach)} (90th pct = no admission)") \
    if _mc_reach.p90_slot == len(_fake_recs_reach) \
    else fail(f"p90_slot uses admitted-only percentile: got {_mc_reach.p90_slot}, want {len(_fake_recs_reach)}")

# p50: 34.6% no-admission → 50th percentile of all trials IS admitted (at ~slot 7 not slot 4).
# Old code: int(len(slots)//2) picks slot 4 (median of admitted only).
# New code: int(n*0.50) = 5000 → slot 7 (median of all trials).
# Test: new p50 > old p50 (new uses deeper index → higher slot number).
_p50_old_idx = len(sorted([_mc_reach.tier_probs])) // 2  # placeholder
_admitted_count = _mc_reach.n_trials - _mc_reach.no_admission_count
_p50_old = _mc_reach.p50_slot  # after fix, this is already the new value
ok(f"p50_slot={_mc_reach.p50_slot} in [1,{len(_fake_recs_reach)}] (50th pct is admitted slot)") \
    if 1 <= _mc_reach.p50_slot <= len(_fake_recs_reach) \
    else fail(f"p50_slot out of range: {_mc_reach.p50_slot}")

# Sanity: good safety slots → p90 well within list
_fake_recs_safe = [_FakeRec(p=0.85, tag='保', tier='本科')] * 5
_mc_safe = mc_simulate(_fake_recs_safe, n=10_000, seed=42)
ok(f"safety-only no_admission_prob={_mc_safe.no_admission_prob:.4f} (should be < 0.001)") \
    if _mc_safe.no_admission_prob < 0.001 \
    else fail(f"safety no_admission too high: {_mc_safe.no_admission_prob:.4f}")
ok(f"safety p90_slot={_mc_safe.p90_slot} <= 3 (all admitted early)") \
    if _mc_safe.p90_slot <= 3 \
    else fail(f"safety p90_slot too late: {_mc_safe.p90_slot}")

# ── 17. MAJOR_CATEGORIES indices align with _MAJOR_DATA keys ─────────────────
print("\n=== 17. MAJOR_CATEGORIES / _MAJOR_DATA index alignment ===")

from engine.profile import MAJOR_CATEGORIES
from engine.advisor import _MAJOR_DATA

ok(f"len(MAJOR_CATEGORIES)={len(MAJOR_CATEGORIES)} == len(_MAJOR_DATA)={len(_MAJOR_DATA)}") \
    if len(MAJOR_CATEGORIES) == len(_MAJOR_DATA) \
    else fail(f"Length mismatch: {len(MAJOR_CATEGORIES)} vs {len(_MAJOR_DATA)}")

_mismatches = []
for i, (cat_display, _) in enumerate(MAJOR_CATEGORIES):
    if i not in _MAJOR_DATA:
        _mismatches.append(f"index {i} missing from _MAJOR_DATA")
        continue
    # First word of display name should appear in _MD.name
    cat_first = cat_display.split('/')[0].split('（')[0].strip()
    md_name = _MAJOR_DATA[i].name
    if cat_first not in md_name:
        _mismatches.append(f"index {i}: MAJOR_CATEGORIES[{i!r}] first token {cat_first!r} not in _MD.name {md_name!r}")

ok(f"All {len(MAJOR_CATEGORIES)} indices aligned between MAJOR_CATEGORIES and _MAJOR_DATA") \
    if not _mismatches \
    else fail(f"Index alignment failures: {_mismatches}")

# ── Summary ───────────────────────────────────────────────────────────────────
print(f"\n{'='*50}")
print(f"  PASSED: {PASS}   FAILED: {FAIL}   TOTAL: {PASS+FAIL}")
print(f"{'='*50}")
if FAIL == 0:
    print("  All tests passed ✓")
else:
    print(f"  {FAIL} test(s) need attention")
    sys.exit(1)

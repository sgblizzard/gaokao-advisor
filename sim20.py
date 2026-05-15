#!/usr/bin/env python3
"""
sim20.py — 20 simulated student profiles → recommendations → sanity analysis.

Each profile has:  province, category, score, risk, min_tier, keywords,
                   prefer_home, w_tier/city/major

Output: one row per student + detailed flag analysis.
"""

import sys, os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from engine.data_loader import DataLoader
from engine.recommend import RecommendationEngine, Query
from engine.utility import Preferences
from collections import Counter

print("Loading engine...")
dl = DataLoader()
eng = RecommendationEngine(dl)
print(f"  {len(dl.school_stats):,} school_stats | {len(dl.uni_meta):,} schools\n")


# ── 20 profiles ───────────────────────────────────────────────────────────────
PROFILES = [
    # id, prov, cat, score, risk(chong,bao), min_tier, kws, prefer_home, (w_t,w_c,w_m)
    # --- 广东 (物理类, diverse scores) ---
    ("P01_GD_680_物", 44, "物理类", 680, (0.30, 0.20), "985",  [],              False, (0.55,0.25,0.20)),
    ("P02_GD_620_物", 44, "物理类", 620, (0.20, 0.30), "211",  [],              False, (0.45,0.30,0.25)),
    ("P03_GD_580_物", 44, "物理类", 580, (0.20, 0.30), "本科", [],              False, (0.45,0.30,0.25)),
    ("P04_GD_540_物", 44, "物理类", 540, (0.10, 0.40), "本科", [],              True,  (0.40,0.35,0.25)),
    ("P05_GD_500_物", 44, "物理类", 500, (0.10, 0.50), "本科", [],              True,  (0.35,0.40,0.25)),
    # --- 广东 历史类 ---
    ("P06_GD_580_史", 44, "历史类", 580, (0.20, 0.30), "211",  [],              False, (0.45,0.30,0.25)),
    # --- 河南 (换制省份) ---
    ("P07_HN_620_物", 41, "物理类", 620, (0.25, 0.25), "211",  [],              False, (0.45,0.30,0.25)),
    ("P08_HN_570_史", 41, "历史类", 570, (0.20, 0.30), "本科", [],              False, (0.45,0.30,0.25)),
    # --- 四川 (换制省份) ---
    ("P09_SC_620_物", 51, "物理类", 620, (0.25, 0.25), "211",  [],              False, (0.45,0.30,0.25)),
    ("P10_SC_560_物", 51, "物理类", 560, (0.15, 0.35), "本科", [],              True,  (0.40,0.35,0.25)),
    # --- 浙江 (3+3 综合) ---
    ("P11_ZJ_650_综", 33, "综合",   650, (0.25, 0.25), "211",  [],              False, (0.45,0.30,0.25)),
    ("P12_ZJ_590_综", 33, "综合",   590, (0.20, 0.30), "本科", [],              True,  (0.40,0.35,0.25)),
    # --- 江苏 (高强度校准 +1.45σ) ---
    ("P13_JS_560_史", 32, "历史类", 560, (0.20, 0.30), "本科", [],              False, (0.45,0.30,0.25)),
    # --- 湖北 ---
    ("P14_HB_600_物", 42, "物理类", 600, (0.20, 0.30), "211",  [],              False, (0.45,0.30,0.25)),
    ("P15_HB_570_物医", 42,"物理类",570, (0.15, 0.35), "211",
        ["临床", "医学", "口腔"],                                   False, (0.35,0.25,0.40)),
    # --- 北京 ---
    ("P16_BJ_670_综", 11, "综合",   670, (0.30, 0.20), "985",  [],              False, (0.55,0.25,0.20)),
    # --- 关键词专项 ---
    ("P17_GD_640_法", 44, "物理类", 640, (0.25, 0.25), "211",
        ["法学", "法律", "知识产权"],                               False, (0.40,0.30,0.30)),
    ("P18_GD_600_CS", 44, "物理类", 600, (0.20, 0.30), "211",
        ["计算机", "软件", "人工智能", "数据"],                     False, (0.40,0.30,0.30)),
    # --- 文理科省份 ---
    ("P19_XJ_530_理", 65, "理科",   530, (0.15, 0.40), "本科", [],              False, (0.45,0.30,0.25)),
    ("P20_YN_510_文", 53, "历史类", 510, (0.10, 0.50), "本科", [],              True,  (0.40,0.35,0.25)),
]

# ── Run all profiles ───────────────────────────────────────────────────────────
results = []
for prof in PROFILES:
    pid, prov, cat, score, (chong_t, bao_t), min_tier, kws, home, (wt, wc, wm) = prof

    rank = dl.score_to_rank(prov, 2025, cat, score)
    if rank is None:
        rank = dl.get_pool_total(prov, 2025, cat) or 999999

    pool = dl.get_pool_total(prov, 2025, cat) or 1
    percentile = rank / pool * 100

    q = Query(
        province_id=prov,
        student_rank=rank,
        category=cat,
        prefs=Preferences(
            min_tier=min_tier,
            preferred_cities=[],
            target_major_keywords=kws,
            prefer_home_province=home,
            w_tier=wt, w_city=wc, w_major=wm,
        ),
        max_slots=30,
        strict_major_match=bool(kws),
        chong_target=chong_t,
        bao_target=bao_t,
    )

    recs = eng.recommend(q)
    meta = eng.recommend_summary(recs, q)
    cov  = eng.coverage_probability(recs)

    tags  = Counter(r.tag for r in recs)
    tiers = Counter(r.tier for r in recs)
    n_schools = len({r.school_id for r in recs})
    match_rate = sum(1 for r in recs if r.major_match) / len(recs) if recs else 0
    switch_note = meta.get('switch_note', '')

    results.append({
        'id': pid, 'prov': prov, 'cat': cat, 'score': score, 'rank': rank,
        'pct': percentile, 'n': len(recs),
        'chong': tags['冲'], 'wen': tags['稳'], 'bao': tags['保'],
        'cov': cov, 'schools': n_schools,
        'tiers': tiers, 'match': match_rate,
        'switch': switch_note,           # full note for checking
        'switch_disp': switch_note[:12] if switch_note else '',
        'min_tier': min_tier,
    })


# ── Print summary table ────────────────────────────────────────────────────────
HDR = (f"{'ID':<20} {'分':>4} {'排名':>7} {'%池':>6} {'n':>3} "
       f"{'冲/稳/保':>9} {'cov':>5} {'校':>3} {'主要档位':>10} {'kw%':>4} {'换制'}")
SEP = "─" * 110
print(HDR)
print(SEP)

for r in results:
    t = r['tiers']
    tier_str = '/'.join(f"{k}:{v}" for k, v in sorted(t.items(),
                         key=lambda x: {'985':0,'211':1,'双一流':2,'本科':3,'专科':4}.get(x[0],9))
                        if v > 0)
    chong_pct = r['chong'] / r['n'] * 100 if r['n'] else 0
    bao_pct   = r['bao']   / r['n'] * 100 if r['n'] else 0
    slot_str  = f"{r['chong']}/{r['wen']}/{r['bao']}"
    print(f"{r['id']:<20} {r['score']:>4} {r['rank']:>7,} {r['pct']:>5.1f}% "
          f"{r['n']:>3} {slot_str:>9} {r['cov']:>4.0%} {r['schools']:>3} "
          f"{tier_str:<20} {r['match']:>3.0%} {r['switch_disp']}")


# ── Flags / anomalies ─────────────────────────────────────────────────────────
print(f"\n{'='*70}")
print("ANOMALY CHECK")
print('='*70)

flags = []
for r in results:
    pid = r['id']
    n = r['n']
    if n == 0:
        flags.append(f"  ❌ {pid}: 0 results")
        continue

    chong_frac = r['chong'] / n
    bao_frac   = r['bao']   / n

    # 1. Empty result
    if n < 5:
        flags.append(f"  ⚠  {pid}: too few results ({n})")

    # 2. School diversity
    if r['schools'] < 10:
        flags.append(f"  ⚠  {pid}: only {r['schools']} distinct schools")

    # 3. Coverage
    if r['cov'] < 0.80:
        flags.append(f"  ⚠  {pid}: low coverage {r['cov']:.0%}")

    SWITCHING = {14, 15, 41, 51, 53, 61, 63, 64}

    # 5. 换制 note direction (check full note, not truncated)
    if r['prov'] in SWITCHING and r['switch']:
        if r['cat'] in ('物理类', '理科') and '理科→物理类' not in r['switch']:
            flags.append(f"  ⚠  {pid}: 物理类换制 but note='{r['switch'][:30]}'")
        if r['cat'] in ('历史类', '文科') and '文科→历史类' not in r['switch']:
            flags.append(f"  ⚠  {pid}: 历史类换制 but note='{r['switch'][:30]}'")
    if r['prov'] in SWITCHING and not r['switch']:
        flags.append(f"  ⚠  {pid}: 换制省份 but no switch_note")

    # 6. Keyword match rate
    if r['match'] < 0.95 and 'kw' in pid.lower():
        flags.append(f"  ⚠  {pid}: keyword match rate {r['match']:.0%} < 95%")

    # 7. Tier filter respected
    min_t = r['min_tier']
    tier_rank = {'985': 0, '211': 1, '双一流': 2, '本科': 3, '专科': 4}
    for tier, cnt in r['tiers'].items():
        if tier_rank.get(tier, 99) > tier_rank.get(min_t, 99):
            flags.append(f"  ❌ {pid}: min_tier={min_t} but has {cnt} {tier} schools")

    # 8. 保守 student should not be reach-heavy
    # (not directly available, but flag if bao<20% for non-aggressive)
    # 9. 激进 students: if chong_target≥0.25, flag if chong_frac<0.15
    # (can't check risk from results dict; skip)

if flags:
    for f in flags:
        print(f)
else:
    print("  ✓  No anomalies detected")

print(f"\n{'='*70}")
print(f"  {len(results)} profiles | {sum(r['n'] for r in results)} total recs")
print(f"  Avg schools/result: {sum(r['schools'] for r in results)/len(results):.1f}")
print(f"  Avg coverage:       {sum(r['cov'] for r in results)/len(results):.1%}")

#!/usr/bin/env python3
"""
CLI smoke test for the recommendation engine.

Usage:
    /usr/bin/python3 recommend_cli.py

Tests two queries:
  1. 四川 物理类 rank=5000  (top scorer in 2025-switching province)
  2. 广东 物理类 rank=50000 (mid-range in stable new-gaokao province)
"""

import sys, os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import time
from engine.data_loader import DataLoader
from engine.recommend import RecommendationEngine, Query
from engine.utility import Preferences
from engine.monte_carlo import simulate

print("Loading data...")
t0 = time.time()
dl = DataLoader()
engine = RecommendationEngine(dl)
print(f"Ready in {time.time()-t0:.1f}s\n")
print(dl.summary())
print()

# ── Score → rank conversion tests ────────────────────────────────────────
print("=== 分数→位次测试 ===")
tests = [
    (51, 2025, '物理类', 650),   # normal
    (51, 2025, '物理类', 580),   # normal
    (44, 2025, '物理类', 600),   # normal
    (31, 2025, '3+3综合', 550),  # Shanghai
    (31, 2025, '3+3综合', 700),  # above table max (623)
    (31, 2025, '3+3综合', 400),  # below table min (402)
    (31, 2025, '3+3综合', 623),  # exact max
    (51, 2025, '物理类', 692),   # top-band score
    (51, 2025, '物理类', 700),   # above top-band
]
for pid, yr, cat, score in tests:
    rank = dl.score_to_rank(pid, yr, cat, score)
    back = dl.rank_to_score(pid, yr, cat, rank) if rank else None
    print(f"  p={pid} {cat}: score={score} → rank={rank}  (反查={back})")
print()

# ── Query 1: 四川 物理类 top scorer ──────────────────────────────────────
score_q1 = 630
rank_q1 = dl.score_to_rank(51, 2025, '物理类', score_q1) or 5000
print("=" * 65)
print(f"Query 1: 四川(51) 物理类 {score_q1}分 → 位次≈{rank_q1}")
print("         偏好：北京/上海/成都，不限专业")
print("=" * 65)

q1 = Query(
    province_id=51,
    student_rank=rank_q1,
    category='物理类',
    prefs=Preferences(
        min_tier='211',
        preferred_cities=['北京', '上海', '成都'],
        w_tier=0.55, w_city=0.30, w_major=0.15,
    ),
    max_slots=30,
)

recs1 = engine.recommend(q1)
meta1 = engine.recommend_summary(recs1, q1)
print(f"\n共 {meta1['total']} 条推荐  [冲{meta1['chong']} 稳{meta1['wen']} 保{meta1['bao']}]")
if meta1['switch_note']:
    print(f"  ⚠  {meta1['switch_note']}")
print()
print(f"{'#':>3}  {'学校':<20} {'专业':<18} {'层次':<6} {'概率':>6}  {'档位'} {'效用':>6}")
print("-" * 78)
for r in recs1[:20]:
    mismatch = ' *专业不符' if not r.major_match else ''
    print(f"{r.rank:>3}  {r.school_name:<20} {r.sp_name[:16]:<18} "
          f"{r.tier:<6} {r.p*100:>5.1f}%  {r.tag}   {r.utility:>6.3f}{mismatch}")

coverage = engine.coverage_probability(recs1)
print(f"\n覆盖概率 P(至少录取1所): {coverage*100:.2f}%")

sim1 = simulate(recs1, n=10000)
print()
print(sim1.summary())

# ── Query 2: 广东 物理类 mid-range ────────────────────────────────────────
print("\n" + "=" * 60)
print("Query 2: 广东(44) 物理类 rank=50000")
print("         偏好：广州/深圳，想学计算机类")
print("=" * 60)

q2 = Query(
    province_id=44,
    student_rank=50000,
    category='物理类',
    prefs=Preferences(
        min_tier='本科',
        preferred_cities=['广州', '深圳'],
        target_major_keywords=['计算机', '软件', '人工智能', '数据'],
        w_tier=0.40, w_city=0.25, w_major=0.35,
    ),
    max_slots=30,
)

recs2 = engine.recommend(q2)
meta2 = engine.recommend_summary(recs2, q2)
print(f"\n共 {meta2['total']} 条推荐  [冲{meta2['chong']} 稳{meta2['wen']} 保{meta2['bao']}]")
if meta2['major_mismatch_count']:
    print(f"  注：{meta2['major_mismatch_count']} 条专业不符（兜底志愿，标注*）")
print()
print(f"{'#':>3}  {'学校':<20} {'专业':<18} {'层次':<6} {'概率':>6}  {'档位'} {'效用':>6}")
print("-" * 78)
for r in recs2[:20]:
    mismatch = ' *' if not r.major_match else ''
    print(f"{r.rank:>3}  {r.school_name:<20} {r.sp_name[:16]:<18} "
          f"{r.tier:<6} {r.p*100:>5.1f}%  {r.tag}   {r.utility:>6.3f}{mismatch}")

coverage2 = engine.coverage_probability(recs2)
print(f"\n覆盖概率: {coverage2*100:.2f}%")

sim2 = simulate(recs2, n=10000)
print()
print(sim2.summary())

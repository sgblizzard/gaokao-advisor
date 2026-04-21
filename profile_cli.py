#!/usr/bin/env python3
"""
高考志愿填报助手 — 交互式主入口

Usage:
    /usr/bin/python3 profile_cli.py

Collects student profile via questionnaire, then runs the recommendation
engine and displays a ranked list of school+major suggestions.
"""

import sys, os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import time
from engine.data_loader import DataLoader
from engine.recommend import RecommendationEngine
from engine.profile import collect_cli, profile_to_query
from engine.monte_carlo import simulate

# ── Load data ─────────────────────────────────────────────────────────────────
print("正在加载数据库...")
t0 = time.time()
dl = DataLoader()
engine = RecommendationEngine(dl)
print(f"加载完成 ({time.time()-t0:.1f}s)  {dl.summary()}\n")

# ── Collect profile ───────────────────────────────────────────────────────────
profile = collect_cli(dl)
query, _adv = profile_to_query(profile, dl)

print(f"\n已生成查询：省份 {profile.province_name}  {profile.category}  "
      f"{profile.score}分 → 全省约第 {query.student_rank:,} 名")

# ── Run engine ────────────────────────────────────────────────────────────────
print("\n正在生成志愿推荐列表，请稍候…")
t1 = time.time()
recs  = engine.recommend(query)
meta  = engine.recommend_summary(recs, query)
print(f"完成 ({time.time()-t1:.2f}s)\n")

# ── Display results ───────────────────────────────────────────────────────────
print("=" * 72)
print(f"  推荐结果  共 {meta['total']} 条  "
      f"[冲 {meta['chong']}  稳 {meta['wen']}  保 {meta['bao']}]")
if meta['switch_note']:
    print(f"  ⚠  {meta['switch_note']}")
if meta['major_mismatch_count']:
    print(f"  注：{meta['major_mismatch_count']} 条专业不符（兜底志愿，标注*）")
print("=" * 72)
print(f"{'#':>3}  {'学校':<20} {'专业':<18} {'层次':<6} {'概率':>6}  {'档位'} {'效用':>6}")
print("-" * 72)

for r in recs:
    flag = ' *' if not r.major_match else ''
    print(f"{r.rank:>3}  {r.school_name:<20} {r.sp_name[:16]:<18} "
          f"{r.tier:<6} {r.p*100:>5.1f}%  {r.tag}   {r.utility:>6.3f}{flag}")

coverage = engine.coverage_probability(recs)
print(f"\n覆盖概率 P(至少录取1所): {coverage*100:.2f}%")

# ── Monte Carlo simulation ────────────────────────────────────────────────────
print("\n正在模拟录取结果（10,000次）…")
sim = simulate(recs, n=10000)
print()
print(sim.summary())

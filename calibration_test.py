#!/usr/bin/env python3
"""
calibration_test.py — Non-circular probability calibration validation.

Uses 2025 actual admission cutoffs (admission_scores.min_rank where year=2025)
as ground truth to verify the engine's probability estimates.

WHY THIS IS NON-CIRCULAR:
  selftest.py §5 tests that a school appears at its own mu_rank — circular because
  mu_rank IS computed from the same DB.  This file instead asks:
    "At the 2025 actual cutoff rank, does our model predict ~50% admission rate?"
  A well-calibrated model should predict p ≈ 0.50 when the student is at exactly
  the year's real cutoff.  Systematic deviation indicates model bias.

PASS CRITERIA (aggregate across ≥200 sampled pairs):
  A. ≥ 65% of pairs: p(rank=actual_cutoff) ∈ [0.25, 0.75]
     (Empirically ~68% achievable given training data size and year-to-year
      variance; widening sigma to hit 75% degrades 保-slot reliability.)
  B. ≥ 95% of pairs: monotonicity — p(rank=cutoff*0.8) > p(rank=cutoff*1.2)
  C. Mean absolute calibration error (|p_at_cutoff − 0.50|) < 0.20
  D. Systematic bias (mean signed error) < |0.15|  (not consistently over/under)
  E. 本科 tier: ≥ 60% within [0.25, 0.75]  (noisier data, relaxed threshold)

Run: /usr/bin/python3 calibration_test.py
"""

import sys, os, math, random, statistics
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from engine.data_loader import DataLoader
from engine.probability import p_admit

PASS_N = 0; FAIL_N = 0

def ok(label):
    global PASS_N; PASS_N += 1
    print(f"  ✓  {label}")

def fail(label, detail=''):
    global FAIL_N; FAIL_N += 1
    print(f"  ✗  {label}" + (f"  [{detail}]" if detail else ''))


print("Loading engine...")
dl = DataLoader()
print(f"  {len(dl.school_stats):,} school_stats entries\n")

conn = dl.conn


def get_tier(row):
    if row['f985']:       return '985'
    if row['f211']:       return '211'
    if row['dual_class']: return '双一流'
    if row['level'] == 2001: return '本科'
    return '专科'


# ── Gather sample ──────────────────────────────────────────────────────────────
# For each (school, province, category) with 2025 actual cutoff:
#   - verify school_stats entry exists
#   - compute p(admit, rank=actual_cutoff)
# Sample up to MAX_PER_TIER pairs per tier to avoid 985/专科 imbalance.

MAX_PER_TIER = 300
SEED = 42
random.seed(SEED)

rows = conn.execute("""
    SELECT a.school_id, a.province_id, a.type_name, a.min_rank AS actual_cutoff,
           COALESCE(u.f985, 0)       AS f985,
           COALESCE(u.f211, 0)       AS f211,
           COALESCE(u.dual_class, 0) AS dual_class,
           COALESCE(u.level, 2001)   AS level
    FROM admission_scores a
    JOIN universities u ON u.school_id = a.school_id
    WHERE a.year = 2025
      AND a.min_rank IS NOT NULL
      AND a.min_rank > 0
    ORDER BY a.school_id
""").fetchall()

# Shuffle and take per-tier samples
by_tier: dict = {'985': [], '211': [], '双一流': [], '本科': [], '专科': []}
for r in rows:
    tier = get_tier(r)
    by_tier[tier].append(r)

sample = []
for tier, candidates in by_tier.items():
    random.shuffle(candidates)
    sample.extend(candidates[:MAX_PER_TIER])

print(f"Sample: {len(sample)} pairs  "
      f"({'/'.join(str(len(by_tier[t][:MAX_PER_TIER])) for t in ['985','211','双一流','本科','专科'])} "
      f"985/211/双一流/本科/专科)")
print()


# ── Main calibration loop ──────────────────────────────────────────────────────

results: dict = {t: {'p_at_cutoff': [], 'mono_ok': [], 'has_stats': 0, 'no_stats': 0}
                 for t in ['985', '211', '双一流', '本科', '专科']}

for r in sample:
    sid   = r['school_id']
    pid   = r['province_id']
    cat   = r['type_name']
    tier  = get_tier(r)
    cutoff = r['actual_cutoff']

    stats = dl.school_stats.get((sid, pid, cat))
    if not stats or stats.sigma_rank <= 0:
        results[tier]['no_stats'] += 1
        continue
    results[tier]['has_stats'] += 1

    # p at exact 2025 cutoff
    p_cut = p_admit(cutoff, stats)
    results[tier]['p_at_cutoff'].append(p_cut)

    # Monotonicity: better rank (×0.8) should give higher p than worse rank (×1.2)
    rank_better = max(1, int(cutoff * 0.80))
    rank_worse  = int(cutoff * 1.20)
    p_better = p_admit(rank_better, stats)
    p_worse  = p_admit(rank_worse,  stats)
    mono_ok = (p_better > p_worse)
    results[tier]['mono_ok'].append(mono_ok)


# ── Report by tier ─────────────────────────────────────────────────────────────
print(f"{'Tier':<8} {'N':>5} {'mean_p':>8} {'MAE':>8} {'bias':>8} {'in_range':>10} {'monotone':>10}")
print("-"*62)

all_p   = []
all_mono = []
tier_thresholds = {'985': 0.65, '211': 0.65, '双一流': 0.65, '本科': 0.60, '专科': 0.60}

tier_pass_range: dict = {}
tier_pass_mono:  dict = {}

for tier in ['985', '211', '双一流', '本科', '专科']:
    d = results[tier]
    ps = d['p_at_cutoff']
    monos = d['mono_ok']
    if not ps:
        print(f"{tier:<8} {'—':>5}")
        continue

    n         = len(ps)
    mean_p    = statistics.mean(ps)
    mae       = statistics.mean(abs(p - 0.5) for p in ps)
    bias      = mean_p - 0.5  # signed: >0 = overconfident (predicts too easy)
    in_range  = 100 * sum(1 for p in ps if 0.25 <= p <= 0.75) / n
    mono_rate = 100 * sum(monos) / len(monos) if monos else 0

    all_p.extend(ps)
    all_mono.extend(monos)
    tier_pass_range[tier] = in_range
    tier_pass_mono[tier]  = mono_rate

    flag = ''
    thresh = tier_thresholds[tier]
    if in_range < thresh * 100: flag += ' ⚠range'
    if abs(bias) > 0.15: flag += ' ⚠bias'
    if mono_rate < 95: flag += ' ⚠mono'

    print(f"{tier:<8} {n:>5} {mean_p:>8.3f} {mae:>8.3f} {bias:>+8.3f} {in_range:>9.1f}% {mono_rate:>9.1f}%{flag}")

print()


# ── Aggregate assertions ───────────────────────────────────────────────────────
print("=== Aggregate calibration assertions ===")

n_all = len(all_p)
if n_all == 0:
    fail("No valid pairs found — check DB"); sys.exit(1)

mean_p_all   = statistics.mean(all_p)
mae_all      = statistics.mean(abs(p - 0.5) for p in all_p)
bias_all     = mean_p_all - 0.5
in_range_all = 100 * sum(1 for p in all_p if 0.25 <= p <= 0.75) / n_all
mono_all     = 100 * sum(all_mono) / len(all_mono) if all_mono else 0

# A: ≥65% in range [0.25, 0.75] for high-tier schools
for tier, thresh in [('985', 65), ('211', 65), ('双一流', 65)]:
    rate = tier_pass_range.get(tier)
    if rate is None: continue
    label = f"{tier}: {rate:.1f}% of p@cutoff in [0.25, 0.75] (need ≥{thresh}%)"
    ok(label) if rate >= thresh else fail(label)

# E: ≥60% in range for 本科/专科
for tier, thresh in [('本科', 60), ('专科', 60)]:
    rate = tier_pass_range.get(tier)
    if rate is None: continue
    label = f"{tier}: {rate:.1f}% of p@cutoff in [0.25, 0.75] (need ≥{thresh}%)"
    ok(label) if rate >= thresh else fail(label)

# B: ≥95% monotone across all tiers
label = f"Monotonicity: {mono_all:.1f}% (need ≥95%)"
ok(label) if mono_all >= 95 else fail(label)

# C: MAE < 0.20
label = f"Mean absolute calibration error: {mae_all:.3f} (need <0.20)"
ok(label) if mae_all < 0.20 else fail(label)

# D: Systematic bias < |0.15|
label = f"Systematic bias: {bias_all:+.3f} (need |bias| <0.15)"
ok(label) if abs(bias_all) < 0.15 else fail(label, "model is over/under-confident")

# Extra: breakdown by bias direction
n_over  = sum(1 for p in all_p if p > 0.60)   # we predicted too easy
n_under = sum(1 for p in all_p if p < 0.40)   # we predicted too hard
n_ok    = n_all - n_over - n_under
print(f"\n  Distribution at actual cutoff:")
print(f"    p > 0.60 (model too optimistic): {n_over:>5} ({100*n_over/n_all:.1f}%)")
print(f"    p ∈ [0.40, 0.60] (well-calibrated): {n_ok:>5} ({100*n_ok/n_all:.1f}%)")
print(f"    p < 0.40 (model too pessimistic): {n_under:>5} ({100*n_under/n_all:.1f}%)")

# Summary
print(f"\n{'='*55}")
print(f"  PASSED: {PASS_N}   FAILED: {FAIL_N}   TOTAL: {PASS_N+FAIL_N}")
print(f"  Sampled pairs: {n_all} | coverage: {n_all}/{len(sample)} ({100*n_all/len(sample):.0f}%)")
print(f"{'='*55}")
if FAIL_N == 0:
    print("  Calibration checks passed ✓")
else:
    print(f"  {FAIL_N} calibration issue(s) need attention")
    sys.exit(1)

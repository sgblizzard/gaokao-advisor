#!/usr/bin/env python3
"""
Generate synthetic student profiles and run end-to-end checks through the HTTP API.

The script uses the local DB to choose realistic scores, then calls:
  - GET  /api/rank
  - POST /api/recommend

It also runs a Monte Carlo cascade simulation over returned recommendations.

Run:
  BASE_URL=http://localhost:8000 /usr/bin/python3 e2e_simulation.py
"""

from __future__ import annotations

import datetime as _dt
import json
import math
import os
import sys
import urllib.error
import urllib.parse
import urllib.request
from collections import Counter
from pathlib import Path
from types import SimpleNamespace
from typing import Any

ROOT = Path(__file__).resolve().parent
REPORT_DIR = ROOT / "reports"
BASE_URL = os.environ.get("BASE_URL", "http://localhost:8000").rstrip("/")
YEAR = 2025

sys.path.insert(0, str(ROOT))

from engine.data_loader import DataLoader  # noqa: E402
from engine.monte_carlo import simulate  # noqa: E402
from engine.profile import PROVINCES  # noqa: E402

TIER_ORDER = {"985": 4, "211": 3, "双一流": 2, "本科": 1, "专科": 0}
TAG_ORDER = {"冲": 0, "稳": 1, "保": 2}


def now_stamp() -> str:
    return _dt.datetime.now().strftime("%Y%m%d_%H%M%S")


def get_json(path: str) -> tuple[int, dict[str, Any]]:
    try:
        with urllib.request.urlopen(f"{BASE_URL}{path}", timeout=20) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        try:
            payload = json.loads(exc.read().decode("utf-8"))
        except Exception:
            payload = {"error": str(exc)}
        return exc.code, payload


def post_json(path: str, payload: dict[str, Any]) -> tuple[int, dict[str, Any]]:
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(
        f"{BASE_URL}{path}",
        data=data,
        headers={"Content-Type": "application/json; charset=utf-8"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        try:
            payload = json.loads(exc.read().decode("utf-8"))
        except Exception:
            payload = {"error": str(exc)}
        return exc.code, payload


def check_server() -> None:
    status, _ = get_json("/api/rank?province_id=21&category=%E7%89%A9%E7%90%86%E7%B1%BB&score=600&year=2025")
    if status != 200:
        raise RuntimeError(f"API is not healthy at {BASE_URL}; /api/rank returned HTTP {status}")


def score_for_rank(dl: DataLoader, province_id: int, category: str, rank_fraction: float) -> tuple[int, int, int]:
    pool = dl.get_pool_total(province_id, YEAR, category)
    if not pool:
        raise ValueError(f"No pool for province={province_id} category={category}")
    rank = max(1, min(pool, int(pool * rank_fraction)))
    score = dl.rank_to_score(province_id, YEAR, category, rank)
    if score is None:
        raise ValueError(f"No score for rank={rank} province={province_id} category={category}")
    score = max(1, min(750, int(score)))
    return score, rank, pool


def baseline_cases(dl: DataLoader) -> list[dict[str, Any]]:
    cases: list[dict[str, Any]] = []
    for province in PROVINCES:
        if province["id"] == 54:
            # Known upstream gap: Tibet lacks public 2025 one-score-one-rank and
            # local major-score data, so it is excluded from pass/fail E2E.
            continue
        for category in province["categories"]:
            pool = dl.get_pool_total(province["id"], YEAR, category)
            if not pool:
                continue
            score, target_rank, _ = score_for_rank(dl, province["id"], category, 0.25)
            cases.append(
                {
                    "name": f"baseline::{province['name']}::{category}",
                    "province_id": province["id"],
                    "province": province["name"],
                    "category": category,
                    "score": score,
                    "target_rank": target_rank,
                    "max_slots": 30,
                    "min_tier": "本科",
                    "major_keywords": [],
                    "preferred_cities": [],
                    "xuanke_codes": [],
                    "expect_recs": True,
                    "expect_keyword_strict": False,
                    "expect_coverage": True,
                }
            )
    return cases


def keyword_cases(dl: DataLoader) -> list[dict[str, Any]]:
    specs = [
        (44, "广东", "物理类", 0.16, ["计算机", "软件", "人工智能"], ["广州", "深圳"], ["70000", "70001", "70002"]),
        (21, "辽宁", "物理类", 0.18, ["计算机", "软件"], ["沈阳", "大连", "北京"], ["70000", "70001", "70002"]),
        (51, "四川", "物理类", 0.18, ["电子", "通信", "计算机"], ["成都", "重庆"], ["70000", "70001", "70002"]),
        (41, "河南", "物理类", 0.16, ["自动化", "机械"], ["郑州", "武汉", "西安"], ["70000", "70001", "70002"]),
        (13, "河北", "历史类", 0.16, ["法学", "法律"], ["北京", "天津"], []),
        (42, "湖北", "历史类", 0.18, ["法学", "新闻"], ["武汉", "长沙"], []),
        (11, "北京", "综合", 0.15, ["金融", "会计"], ["北京", "上海"], []),
        (33, "浙江", "综合", 0.16, ["临床", "口腔", "医学"], ["杭州", "上海"], []),
        (65, "新疆", "理科", 0.16, ["临床", "药学", "医学"], ["乌鲁木齐", "西安"], []),
    ]
    cases: list[dict[str, Any]] = []
    for pid, province, category, frac, keywords, cities, xuanke in specs:
        score, target_rank, _ = score_for_rank(dl, pid, category, frac)
        cases.append(
            {
                "name": f"keyword::{province}::{category}::{keywords[0]}",
                "province_id": pid,
                "province": province,
                "category": category,
                "score": score,
                "target_rank": target_rank,
                "max_slots": 20,
                "min_tier": "本科",
                "major_keywords": keywords,
                "preferred_cities": cities,
                "xuanke_codes": xuanke,
                "expect_recs": True,
                "expect_keyword_strict": True,
                "expect_coverage": False,
            }
        )
    return cases


def family_cases(dl: DataLoader) -> list[dict[str, Any]]:
    specs = [
        {
            "province_id": 44, "province": "广东", "category": "物理类", "frac": 0.35,
            "economic_tier": "工薪", "parental_background": [], "career_priority": "就业稳定",
            "risk_tolerance": "稳健", "family_support_years": 6, "first_gen_college": True,
            "postgrad_willing": "视情况", "overseas_plan": "无计划",
        },
        {
            "province_id": 21, "province": "辽宁", "category": "历史类", "frac": 0.35,
            "economic_tier": "工薪", "parental_background": ["government"], "career_priority": "就业稳定",
            "risk_tolerance": "保守", "family_support_years": 6, "first_gen_college": True,
            "postgrad_willing": "否", "overseas_plan": "无计划",
        },
        {
            "province_id": 51, "province": "四川", "category": "物理类", "frac": 0.35,
            "economic_tier": "中产", "parental_background": ["technical"], "career_priority": "个人发展",
            "risk_tolerance": "稳健", "family_support_years": 8, "first_gen_college": False,
            "postgrad_willing": "考研", "overseas_plan": "研究生出国",
        },
        {
            "province_id": 37, "province": "山东", "category": "综合", "frac": 0.35,
            "economic_tier": "工薪", "parental_background": [], "career_priority": "收入最大化",
            "risk_tolerance": "激进", "family_support_years": 4, "first_gen_college": True,
            "postgrad_willing": "否", "overseas_plan": "无计划",
        },
        {
            "province_id": 33, "province": "浙江", "category": "综合", "frac": 0.28,
            "economic_tier": "富裕", "parental_background": ["medical"], "career_priority": "社会地位",
            "risk_tolerance": "稳健", "family_support_years": 10, "first_gen_college": False,
            "postgrad_willing": "考研", "overseas_plan": "无计划",
        },
        {
            "province_id": 13, "province": "河北", "category": "历史类", "frac": 0.28,
            "economic_tier": "中产", "parental_background": ["legal"], "career_priority": "社会地位",
            "risk_tolerance": "稳健", "family_support_years": 8, "first_gen_college": False,
            "postgrad_willing": "考研", "overseas_plan": "无计划",
        },
        {
            "province_id": 11, "province": "北京", "category": "综合", "frac": 0.28,
            "economic_tier": "中产", "parental_background": ["finance"], "career_priority": "收入最大化",
            "risk_tolerance": "激进", "family_support_years": 8, "first_gen_college": False,
            "postgrad_willing": "考研", "overseas_plan": "研究生出国",
        },
        {
            "province_id": 42, "province": "湖北", "category": "历史类", "frac": 0.35,
            "economic_tier": "工薪", "parental_background": ["education"], "career_priority": "就业稳定",
            "risk_tolerance": "保守", "family_support_years": 6, "first_gen_college": True,
            "postgrad_willing": "视情况", "overseas_plan": "无计划",
        },
        {
            "province_id": 32, "province": "江苏", "category": "物理类", "frac": 0.25,
            "economic_tier": "工薪", "parental_background": ["business"], "career_priority": "个人兴趣",
            "risk_tolerance": "稳健", "family_support_years": 5, "first_gen_college": True,
            "postgrad_willing": "否", "overseas_plan": "无计划",
        },
        {
            "province_id": 65, "province": "新疆", "category": "理科", "frac": 0.25,
            "economic_tier": "贫困", "parental_background": [], "career_priority": "未确定",
            "risk_tolerance": "保守", "family_support_years": 3, "first_gen_college": True,
            "postgrad_willing": "否", "overseas_plan": "无计划",
        },
        {
            "province_id": 50, "province": "重庆", "category": "物理类", "frac": 0.30,
            "economic_tier": "富裕", "parental_background": ["business"], "career_priority": "个人发展",
            "risk_tolerance": "激进", "family_support_years": 10, "first_gen_college": False,
            "postgrad_willing": "考博", "overseas_plan": "本科出国",
        },
        {
            "province_id": 61, "province": "陕西", "category": "历史类", "frac": 0.30,
            "economic_tier": "工薪", "parental_background": ["military"], "career_priority": "就业稳定",
            "risk_tolerance": "稳健", "family_support_years": 6, "first_gen_college": True,
            "postgrad_willing": "考研", "overseas_plan": "无计划",
        },
    ]
    cases: list[dict[str, Any]] = []
    for spec in specs:
        pid = spec["province_id"]
        province = spec["province"]
        category = spec["category"]
        frac = spec["frac"]
        score, target_rank, _ = score_for_rank(dl, pid, category, frac)
        family_profile = {
            "economic_tier": spec["economic_tier"],
            "parental_background": spec["parental_background"],
            "career_priority": spec["career_priority"],
            "risk_tolerance": spec["risk_tolerance"],
            "family_support_years": spec["family_support_years"],
            "first_gen_college": spec["first_gen_college"],
            "postgrad_willing": spec["postgrad_willing"],
            "overseas_plan": spec["overseas_plan"],
        }
        cases.append(
            {
                "name": (
                    f"family::{province}::{category}::"
                    f"{family_profile['economic_tier']}::{family_profile['career_priority']}"
                ),
                "province_id": pid,
                "province": province,
                "category": category,
                "score": score,
                "target_rank": target_rank,
                "max_slots": 30,
                "min_tier": "本科",
                "major_keywords": [],
                "preferred_cities": [],
                "xuanke_codes": [],
                "family_profile": family_profile,
                "expect_recs": True,
                "expect_keyword_strict": False,
                "expect_coverage": True,
                "expect_advisor": True,
            }
        )
    return cases


def boundary_cases(dl: DataLoader) -> list[dict[str, Any]]:
    specs = [
        (44, "广东", "物理类"),
        (13, "河北", "历史类"),
        (11, "北京", "综合"),
        (65, "新疆", "理科"),
    ]
    cases: list[dict[str, Any]] = []
    for pid, province, category in specs:
        high_score = dl.get_score_max(pid, YEAR, category) or score_for_rank(dl, pid, category, 0.01)[0]
        low_score, low_rank, _ = score_for_rank(dl, pid, category, 0.75)
        cases.append(
            {
                "name": f"boundary-top::{province}::{category}",
                "province_id": pid,
                "province": province,
                "category": category,
                "score": max(1, min(750, int(high_score))),
                "target_rank": 1,
                "max_slots": 20,
                "min_tier": "本科",
                "major_keywords": [],
                "preferred_cities": [],
                "xuanke_codes": [],
                "expect_recs": True,
                "expect_keyword_strict": False,
                "expect_coverage": False,
            }
        )
        cases.append(
            {
                "name": f"boundary-low::{province}::{category}",
                "province_id": pid,
                "province": province,
                "category": category,
                "score": low_score,
                "target_rank": low_rank,
                "max_slots": 20,
                "min_tier": "本科",
                "major_keywords": [],
                "preferred_cities": [],
                "xuanke_codes": [],
                "expect_recs": False,
                "expect_keyword_strict": False,
                "expect_coverage": False,
            }
        )
    return cases


def generate_cases(dl: DataLoader) -> list[dict[str, Any]]:
    return baseline_cases(dl) + keyword_cases(dl) + family_cases(dl) + boundary_cases(dl)


def payload_for(case: dict[str, Any]) -> dict[str, Any]:
    payload = {
        "province_id": case["province_id"],
        "category": case["category"],
        "score": case["score"],
        "min_tier": case.get("min_tier", "本科"),
        "preferred_cities": case.get("preferred_cities", []),
        "major_keywords": case.get("major_keywords", []),
        "xuanke_codes": case.get("xuanke_codes", []),
        "max_slots": case.get("max_slots", 30),
    }
    if "family_profile" in case:
        payload["family_profile"] = case["family_profile"]
    return payload


def validate_case(case: dict[str, Any], rank_status: int, rank_data: dict[str, Any],
                  rec_status: int, rec_data: dict[str, Any]) -> tuple[list[str], list[str], dict[str, Any]]:
    failures: list[str] = []
    warnings: list[str] = []
    metrics: dict[str, Any] = {}

    if rank_status != 200:
        failures.append(f"/api/rank returned HTTP {rank_status}: {rank_data}")
        return failures, warnings, metrics
    rank = rank_data.get("rank")
    pool = rank_data.get("pool")
    if not isinstance(rank, int) or rank <= 0:
        failures.append(f"invalid rank response: {rank_data}")
    if not isinstance(pool, int) or pool <= 0:
        failures.append(f"invalid pool response: {rank_data}")

    if rec_status != 200:
        failures.append(f"/api/recommend returned HTTP {rec_status}: {rec_data}")
        return failures, warnings, metrics

    recs = rec_data.get("recommendations", [])
    total = rec_data.get("total")
    metrics.update(
        {
            "rank": rank,
            "pool": pool,
            "total": total,
            "coverage": rec_data.get("coverage"),
            "chong": rec_data.get("chong"),
            "wen": rec_data.get("wen"),
            "bao": rec_data.get("bao"),
        }
    )

    if total != len(recs):
        failures.append(f"total={total} does not equal len(recommendations)={len(recs)}")
    if case.get("expect_recs", True) and not recs:
        failures.append("expected recommendations but got none")
    if not recs:
        return failures, warnings, metrics

    if (rec_data.get("chong", 0) + rec_data.get("wen", 0) + rec_data.get("bao", 0)) != total:
        failures.append("tag counts do not add up to total")

    if any(not (0 <= r.get("p", -1) <= 1) for r in recs):
        failures.append("one or more probabilities are outside [0, 1]")

    for r in recs:
        p = r.get("p")
        tag = r.get("tag")
        if tag == "冲" and not (0.10 <= p < 0.45):
            failures.append(f"冲 probability out of range: {p}")
            break
        if tag == "稳" and not (0.45 <= p < 0.75):
            failures.append(f"稳 probability out of range: {p}")
            break
        if tag == "保" and not (0.75 <= p <= 1.0):
            failures.append(f"保 probability out of range: {p}")
            break

    if any(TAG_ORDER.get(recs[i].get("tag"), 99) > TAG_ORDER.get(recs[i + 1].get("tag"), 99) for i in range(len(recs) - 1)):
        failures.append("recommendation tags are not ordered 冲 -> 稳 -> 保")

    pairs = [(r.get("school_name"), r.get("sp_name")) for r in recs]
    if len(set(pairs)) != len(pairs):
        failures.append("duplicate school/major pair in recommendation list")

    school_counts = Counter(r.get("school_name") for r in recs)
    if school_counts and max(school_counts.values()) > 2:
        failures.append(f"per-school cap exceeded: {max(school_counts.values())}")

    min_tier = case.get("min_tier", "本科")
    tier_floor = TIER_ORDER.get(min_tier, 1)
    tier_violations = [r for r in recs if TIER_ORDER.get(r.get("tier"), -1) < tier_floor]
    if tier_violations:
        failures.append(f"tier filter violated: {[(r.get('school_name'), r.get('tier')) for r in tier_violations[:3]]}")

    if case.get("expect_keyword_strict"):
        mismatches = [r for r in recs if not r.get("major_match")]
        if mismatches:
            failures.append(f"strict keyword case returned non-matching majors: {len(mismatches)}")

    if case.get("expect_advisor"):
        advisor_note = rec_data.get("advisor_note")
        advisor_top = rec_data.get("advisor_top_majors")
        if not advisor_note:
            failures.append("family profile case did not return advisor_note")
        if not isinstance(advisor_top, list) or not advisor_top:
            failures.append("family profile case did not return advisor_top_majors")

        fp = case.get("family_profile", {})
        if fp.get("risk_tolerance") == "保守" and total >= 20 and rec_data.get("bao", 0) < rec_data.get("chong", 0):
            failures.append("conservative family profile produced fewer 保 slots than 冲 slots")
        if fp.get("risk_tolerance") == "激进" and total >= 20 and rec_data.get("chong", 0) == 0:
            warnings.append("aggressive family profile produced no 冲 slots")

        metrics["advisor"] = {
            "note_len": len(advisor_note or ""),
            "top_majors": [
                {
                    "major_name": item.get("major_name"),
                    "recommendation": item.get("recommendation"),
                    "fit_score": item.get("fit_score"),
                }
                for item in (advisor_top or [])[:6]
            ],
        }

    sim_recs = [SimpleNamespace(**r) for r in recs]
    sim = simulate(sim_recs, n=1_000, seed=case["case_index"] + 1000)
    metrics["monte_carlo"] = {
        "n_trials": sim.n_trials,
        "no_admission_prob": round(sim.no_admission_prob, 4),
        "avg_slot": round(sim.avg_slot, 2),
        "p50_slot": sim.p50_slot,
        "p90_slot": sim.p90_slot,
        "tier_probs": {k: round(v, 4) for k, v in sim.tier_probs.items()},
        "tag_probs": {k: round(v, 4) for k, v in sim.tag_probs.items()},
    }
    if case.get("expect_coverage") and len(recs) >= 10:
        coverage = rec_data.get("coverage", 0)
        if coverage < 0.90:
            warnings.append(f"safety-slot coverage below 90%: {coverage}")
        if sim.no_admission_prob > 0.12:
            failures.append(f"Monte Carlo no-admission probability is high: {sim.no_admission_prob:.3f}")

    return failures, warnings, metrics


def write_reports(report: dict[str, Any]) -> dict[str, str]:
    REPORT_DIR.mkdir(exist_ok=True)
    stamp = now_stamp()
    json_path = REPORT_DIR / f"e2e_simulation_{stamp}.json"
    md_path = REPORT_DIR / f"e2e_simulation_{stamp}.md"
    json_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    lines = [
        "# Gaokao Advisor E2E Simulation",
        "",
        f"- Generated: {report['generated_at']}",
        f"- Base URL: `{report['base_url']}`",
        f"- Cases: {report['summary']['cases']}",
        f"- Failures: {report['summary']['failures']}",
        f"- Warnings: {report['summary']['warnings']}",
        "",
        "## Failed Cases",
        "",
    ]
    failed = [c for c in report["cases"] if c["failures"]]
    if failed:
        lines.append("| Case | Failures |")
        lines.append("|---|---|")
        for c in failed:
            lines.append(f"| `{c['name']}` | {'; '.join(c['failures'])} |")
    else:
        lines.append("No failed cases.")

    warned = [c for c in report["cases"] if c["warnings"]]
    lines.extend(["", "## Warnings", ""])
    if warned:
        lines.append("| Case | Warnings |")
        lines.append("|---|---|")
        for c in warned:
            lines.append(f"| `{c['name']}` | {'; '.join(c['warnings'])} |")
    else:
        lines.append("No warnings.")

    family = [c for c in report["cases"] if c["name"].startswith("family::")]
    lines.extend(["", "## Family Profile Cases", ""])
    if family:
        lines.append("| Case | Score | Total | 冲 | 稳 | 保 | Coverage | Advisor Top Majors |")
        lines.append("|---|---:|---:|---:|---:|---:|---:|---|")
        for c in family:
            m = c["metrics"]
            majors = "、".join(
                item.get("major_name", "")
                for item in c.get("advisor_top_majors", [])[:3]
                if item.get("major_name")
            )
            lines.append(
                f"| `{c['name']}` | {c['score']} | {m.get('total', '')} | "
                f"{m.get('chong', '')} | {m.get('wen', '')} | {m.get('bao', '')} | "
                f"{m.get('coverage', '')} | {majors} |"
            )
    else:
        lines.append("No family profile cases.")
    md_path.write_text("\n".join(lines), encoding="utf-8")
    return {"json": str(json_path), "markdown": str(md_path)}


def main() -> int:
    try:
        check_server()
    except Exception as exc:
        print(str(exc), file=sys.stderr)
        return 2

    dl = DataLoader(str(ROOT / "data" / "gaokao.db"))
    cases = generate_cases(dl)

    results = []
    for index, case in enumerate(cases):
        case["case_index"] = index
        qs = urllib.parse.urlencode(
            {
                "province_id": case["province_id"],
                "category": case["category"],
                "score": case["score"],
                "year": YEAR,
            }
        )
        rank_status, rank_data = get_json(f"/api/rank?{qs}")
        rec_status, rec_data = post_json("/api/recommend", payload_for(case))
        failures, warnings, metrics = validate_case(case, rank_status, rank_data, rec_status, rec_data)
        results.append(
            {
                "name": case["name"],
                "province": case["province"],
                "category": case["category"],
                "score": case["score"],
                "payload": payload_for(case),
                "rank_status": rank_status,
                "recommend_status": rec_status,
                "metrics": metrics,
                "advisor_note": rec_data.get("advisor_note", ""),
                "advisor_top_majors": rec_data.get("advisor_top_majors", [])[:6],
                "recommendation_sample": rec_data.get("recommendations", [])[:5],
                "failures": failures,
                "warnings": warnings,
            }
        )

    failure_count = sum(len(c["failures"]) for c in results)
    warning_count = sum(len(c["warnings"]) for c in results)
    report = {
        "generated_at": _dt.datetime.now().isoformat(timespec="seconds"),
        "base_url": BASE_URL,
        "summary": {
            "cases": len(results),
            "failures": failure_count,
            "warnings": warning_count,
            "status": "PASS" if failure_count == 0 else "FAIL",
        },
        "cases": results,
    }
    report["report_files"] = write_reports(report)

    print(json.dumps(report["summary"], ensure_ascii=False, indent=2))
    print(f"JSON report: {report['report_files']['json']}")
    print(f"Markdown report: {report['report_files']['markdown']}")
    return 1 if failure_count else 0


if __name__ == "__main__":
    raise SystemExit(main())

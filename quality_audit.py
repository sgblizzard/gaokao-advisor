#!/usr/bin/env python3
"""
User-visible quality audit for the Gaokao advisor.

This catches plausible "the app looks wrong" failures that ordinary smoke tests
miss: contaminated school lines, peer-school probability inversions, narrow
result pools, and suspicious recommendation outputs across simulated users.

Run:
  /usr/bin/python3 quality_audit.py
  /usr/bin/python3 quality_audit.py --quick
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import math
import sqlite3
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent
DB_PATH = ROOT / "data" / "gaokao.db"
REPORT_DIR = ROOT / "reports"
YEAR = 2025

sys.path.insert(0, str(ROOT))

from engine.data_loader import DataLoader  # noqa: E402
from engine.probability import p_admit  # noqa: E402
from engine.profile import PROVINCES  # noqa: E402
from engine.recommend import Query, RecommendationEngine, is_regular_major_score_row  # noqa: E402
from engine.utility import Preferences  # noqa: E402


SEVERITY_ORDER = {"low": 1, "medium": 2, "high": 3}

SPECIAL_BATCH_KEYWORDS = (
    "专项", "预科", "单列", "援疆", "民族", "定向", "A1段",
    "特殊类型", "优师", "建档立卡", "革命老区", "边防", "地矿", "苏区",
)


@dataclass(frozen=True)
class PeerRule:
    label: str
    harder_school_id: int
    easier_school_id: int
    severity: str = "high"


PEER_RULES = [
    # Confirmed from user feedback: in ordinary school-level selectivity,
    # 中山大学 should not become dramatically easier than 华南理工大学.
    PeerRule("中山大学 应不易于 华南理工大学", 104, 105, "high"),
]

REVIEW_PEER_RULES = [
    # These are review-list rules only.  They can be major/domain sensitive, so
    # they should not block release unless manually promoted to PEER_RULES.
    PeerRule("四川大学 / 西南交通大学", 99, 51, "medium"),
    PeerRule("重庆大学 / 西南大学", 119, 934, "medium"),
]


PROFILE_SPECS = [
    {
        "name": "无偏好",
        "prefs": Preferences(min_tier="本科", w_tier=0.45, w_city=0.30, w_major=0.25),
        "strict": True,
        "chong_target": 0.20,
        "bao_target": 0.30,
    },
    {
        "name": "学校优先",
        "prefs": Preferences(min_tier="本科", w_tier=0.65, w_city=0.20, w_major=0.15),
        "strict": True,
        "chong_target": 0.20,
        "bao_target": 0.30,
    },
    {
        "name": "计算机专业优先",
        "prefs": Preferences(
            min_tier="本科",
            target_major_keywords=["计算机", "软件", "人工智能", "数据", "网络安全"],
            w_tier=0.30,
            w_city=0.20,
            w_major=0.50,
        ),
        "strict": True,
        "chong_target": 0.20,
        "bao_target": 0.30,
    },
    {
        "name": "法学专业优先",
        "prefs": Preferences(
            min_tier="本科",
            target_major_keywords=["法学", "法律", "知识产权"],
            w_tier=0.30,
            w_city=0.20,
            w_major=0.50,
        ),
        "strict": True,
        "chong_target": 0.20,
        "bao_target": 0.30,
    },
    {
        "name": "保守策略",
        "prefs": Preferences(min_tier="本科", w_tier=0.45, w_city=0.30, w_major=0.25),
        "strict": True,
        "chong_target": 0.15,
        "bao_target": 0.40,
    },
]


def stamp() -> str:
    return dt.datetime.now().strftime("%Y%m%d_%H%M%S")


def rowdict(row: sqlite3.Row) -> dict[str, Any]:
    return {k: row[k] for k in row.keys()}


class QualityAudit:
    def __init__(self) -> None:
        self.issues: list[dict[str, Any]] = []

    def add(self, severity: str, code: str, message: str, **detail: Any) -> None:
        self.issues.append(
            {
                "severity": severity,
                "code": code,
                "message": message,
                "detail": detail,
            }
        )

    def count(self, severity: str) -> int:
        return sum(1 for issue in self.issues if issue["severity"] == severity)

    def fail_count(self, fail_on: str) -> int:
        if fail_on == "none":
            return 0
        threshold = SEVERITY_ORDER[fail_on]
        return sum(
            1 for issue in self.issues
            if SEVERITY_ORDER[issue["severity"]] >= threshold
        )


def open_db() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def has_special_keyword(*values: str) -> bool:
    text = " ".join(v or "" for v in values)
    return any(kw in text for kw in SPECIAL_BATCH_KEYWORDS)


def audit_batch_filters(conn: sqlite3.Connection, dl: DataLoader, audit: QualityAudit) -> dict[str, Any]:
    rows = conn.execute(
        """
        SELECT batch_name, COUNT(*) AS rows
        FROM admission_scores
        WHERE batch_name IS NOT NULL AND batch_name != ''
        GROUP BY batch_name
        ORDER BY rows DESC
        """
    ).fetchall()

    leaked = []
    special_names = []
    for row in rows:
        batch_name = row["batch_name"]
        if has_special_keyword(batch_name):
            special_names.append(rowdict(row))
            if dl._is_undergrad_batch(batch_name):
                leaked.append(rowdict(row))

    if leaked:
        audit.add(
            "high",
            "SPECIAL_BATCH_INCLUDED",
            "Special admission batches are still accepted as ordinary school lines.",
            examples=leaked[:20],
            count=len(leaked),
        )

    major_rows = conn.execute(
        """
        SELECT local_batch, zslx_name, COUNT(*) AS rows
        FROM major_scores
        WHERE level1_name LIKE '本科%'
        GROUP BY local_batch, zslx_name
        ORDER BY rows DESC
        """
    ).fetchall()
    special_major_rows = [
        rowdict(r)
        for r in major_rows
        if not is_regular_major_score_row(r["local_batch"], r["zslx_name"], "")
    ]

    return {
        "special_admission_batch_names": len(special_names),
        "leaked_admission_batch_names": len(leaked),
        "special_major_row_groups": len(special_major_rows),
        "special_major_rows_present": sum(int(r["rows"]) for r in special_major_rows),
    }


def collect_school_outliers(conn: sqlite3.Connection, dl: DataLoader, limit: int = 30) -> list[dict[str, Any]]:
    rows = conn.execute(
        """
        SELECT school_id, province_id, year, type_name, batch_name, min_rank
        FROM admission_scores
        WHERE min_rank IS NOT NULL AND min_rank > 0
        ORDER BY school_id, province_id, type_name, year
        """
    ).fetchall()

    from collections import defaultdict

    grouped = defaultdict(list)
    for row in rows:
        if not dl._is_undergrad_batch(row["batch_name"]):
            continue
        pool = dl.get_pool_total(row["province_id"], row["year"], row["type_name"])
        if not pool:
            continue
        key = (row["school_id"], row["province_id"], row["type_name"])
        grouped[key].append((row["year"], row["min_rank"], pool, row["batch_name"] or ""))

    outliers = []
    for (school_id, province_id, category), entries in grouped.items():
        normalised = dl._normalise_school_entries(entries)
        kept_years = {year for year, _rank, _pool in normalised}
        for year, rank, pool, batch_name in entries:
            if year not in kept_years:
                uni = dl.uni_meta.get(school_id)
                province = next((p["name"] for p in PROVINCES if p["id"] == province_id), str(province_id))
                outliers.append(
                    {
                        "school_id": school_id,
                        "school": uni.name if uni else str(school_id),
                        "province_id": province_id,
                        "province": province,
                        "category": category,
                        "year": year,
                        "batch_name": batch_name,
                        "rank": rank,
                        "percentile": round(rank / pool, 4),
                    }
                )

    outliers.sort(key=lambda item: item["percentile"], reverse=True)
    return outliers[:limit]


def audit_school_outliers(conn: sqlite3.Connection, dl: DataLoader, audit: QualityAudit) -> dict[str, Any]:
    examples = collect_school_outliers(conn, dl, limit=30)
    if examples:
        audit.add(
            "low",
            "SCHOOL_LINE_OUTLIERS_REVIEW",
            "Some historical school lines were excluded as robust outliers; review top examples when updating data.",
            examples=examples,
            count=len(examples),
        )
    return {"review_examples": examples}


def peer_probability_max_gap(dl: DataLoader, harder_id: int, easier_id: int, province_id: int, category: str) -> dict[str, Any]:
    harder = dl.get_stats(harder_id, province_id, category)
    easier = dl.get_stats(easier_id, province_id, category)
    if not harder or not easier:
        return {}

    best = {"gap": 0.0, "rank": None, "p_harder": None, "p_easier": None}
    for frac in (0.002, 0.005, 0.01, 0.02, 0.05, 0.10, 0.15, 0.25, 0.40, 0.60):
        rank = max(1, int(harder.pool_total * frac))
        p_harder = p_admit(rank, harder)
        p_easier = p_admit(rank, easier)
        gap = p_harder - p_easier
        if gap > best["gap"]:
            best = {
                "gap": gap,
                "rank": rank,
                "p_harder": p_harder,
                "p_easier": p_easier,
            }
    best["mu_harder"] = harder.mu_rank
    best["mu_easier"] = easier.mu_rank
    best["mu_ratio"] = harder.mu_rank / easier.mu_rank if easier.mu_rank else 0.0
    return best


def audit_peer_rules(dl: DataLoader, audit: QualityAudit) -> dict[str, Any]:
    checked = []
    for rule in PEER_RULES + REVIEW_PEER_RULES:
        for (school_id, province_id, category), _stats in dl.school_stats.items():
            if school_id != rule.harder_school_id:
                continue
            if not dl.get_stats(rule.easier_school_id, province_id, category):
                continue

            result = peer_probability_max_gap(
                dl, rule.harder_school_id, rule.easier_school_id, province_id, category
            )
            if not result:
                continue
            checked.append({"rule": rule.label, "province_id": province_id, "category": category, **result})

            severe_mu = result["mu_ratio"] >= 1.50
            severe_prob = result["gap"] >= 0.35 and result["p_harder"] >= 0.80 and result["p_easier"] <= 0.50
            review_mu = result["mu_ratio"] >= 1.25
            review_prob = result["gap"] >= 0.25

            if severe_mu or severe_prob:
                audit.add(
                    rule.severity,
                    "PEER_PROBABILITY_INVERSION",
                    f"{rule.label} has a large probability inversion.",
                    province_id=province_id,
                    category=category,
                    rank=result["rank"],
                    p_harder=round(result["p_harder"], 3),
                    p_easier=round(result["p_easier"], 3),
                    mu_harder=round(result["mu_harder"]),
                    mu_easier=round(result["mu_easier"]),
                    mu_ratio=round(result["mu_ratio"], 2),
                )
            elif rule.severity != "high" and (review_mu or review_prob):
                audit.add(
                    "low",
                    "PEER_RELATION_REVIEW",
                    f"{rule.label} differs from the review expectation; check whether this is domain-specific or data noise.",
                    province_id=province_id,
                    category=category,
                    rank=result["rank"],
                    p_harder=round(result["p_harder"], 3),
                    p_easier=round(result["p_easier"], 3),
                    mu_ratio=round(result["mu_ratio"], 2),
                )

    return {"checked": len(checked)}


def scenario_iter(dl: DataLoader, max_scenarios: int):
    percentiles = (0.03, 0.10, 0.20, 0.30)
    generated = 0
    for province in PROVINCES:
        province_id = province["id"]
        if province_id == 54:
            continue
        for category in province["categories"]:
            pool = dl.get_pool_total(province_id, YEAR, category)
            if not pool:
                continue
            for percentile in percentiles:
                rank = max(1, int(pool * percentile))
                score = dl.rank_to_score(province_id, YEAR, category, rank)
                for spec in PROFILE_SPECS:
                    if generated >= max_scenarios:
                        return
                    generated += 1
                    yield {
                        "id": f"{province['name']}-{category}-p{int(percentile * 100)}-{spec['name']}",
                        "province_id": province_id,
                        "province": province["name"],
                        "category": category,
                        "rank": rank,
                        "score": score,
                        "profile": spec,
                    }


def audit_one_scenario(dl: DataLoader, engine: RecommendationEngine, audit: QualityAudit, sc: dict[str, Any]) -> dict[str, Any]:
    label = sc["id"]
    spec = sc["profile"]
    q = Query(
        province_id=sc["province_id"],
        student_rank=sc["rank"],
        category=sc["category"],
        prefs=spec["prefs"],
        max_slots=30,
        strict_major_match=spec["strict"],
        chong_target=spec["chong_target"],
        bao_target=spec["bao_target"],
    )
    candidates = engine._gather_candidates(q)
    special_candidate_rows = [
        c for c in candidates
        if not is_regular_major_score_row(c.get("local_batch", ""), c.get("zslx_name", ""), c.get("sp_name", ""))
    ]
    if special_candidate_rows:
        audit.add(
            "high",
            "SIM_SPECIAL_MAJOR_CANDIDATE",
            f"{label} has special-plan major rows in the recommendation candidate pool.",
            examples=[
                {
                    "school_id": c["school_id"],
                    "sp_name": c.get("sp_name", ""),
                    "local_batch": c.get("local_batch", ""),
                    "zslx_name": c.get("zslx_name", ""),
                }
                for c in special_candidate_rows[:10]
            ],
        )

    recs = engine._recommend_from_candidates(q, candidates)
    meta = engine.recommend_summary(recs, q)
    stat_count = sum(1 for key in dl.school_stats if key[1] == sc["province_id"] and key[2] == sc["category"])
    pool = dl.get_pool_total(sc["province_id"], YEAR, sc["category"]) or 0
    rank_percentile = sc["rank"] / pool if pool else 1.0

    if stat_count >= 50 and not recs:
        severity = "high" if rank_percentile <= 0.35 else "low"
        audit.add(
            severity,
            "SIM_ZERO_RECS",
            f"{label} produced no recommendations.",
            school_stats=stat_count,
            rank_percentile=round(rank_percentile, 3),
        )
        return {"id": label, "total": 0, "school_stats": stat_count}

    if not recs:
        return {"id": label, "total": 0, "school_stats": stat_count}

    if any(not (0.0 <= r.p <= 1.0) for r in recs):
        audit.add("high", "SIM_BAD_PROBABILITY", f"{label} produced p outside [0, 1].")

    order = {"冲": 0, "稳": 1, "保": 2}
    if any(order[recs[i].tag] > order[recs[i + 1].tag] for i in range(len(recs) - 1)):
        audit.add("high", "SIM_TAG_ORDER", f"{label} recommendation tags are out of order.")

    if q.prefs.target_major_keywords and q.strict_major_match:
        mismatches = [r for r in recs if not r.major_match]
        if mismatches:
            audit.add(
                "high",
                "SIM_STRICT_MAJOR_MISMATCH",
                f"{label} returned non-matching majors under strict keyword mode.",
                examples=[f"{r.school_name} {r.sp_name}" for r in mismatches[:10]],
            )

    distinct = len({r.school_id for r in recs})
    if len(recs) >= 20 and distinct < 10:
        audit.add(
            "medium",
            "SIM_LOW_SCHOOL_DIVERSITY",
            f"{label} has low school diversity.",
            total=len(recs),
            distinct_schools=distinct,
        )

    coverage = engine.coverage_probability(recs)
    if len(recs) >= 10 and meta["bao"] >= 3 and coverage < 0.90:
        audit.add("medium", "SIM_LOW_COVERAGE", f"{label} has low safety-slot coverage.", coverage=round(coverage, 3))

    by_school = {r.school_id: r for r in recs}
    for rule in PEER_RULES:
        harder = by_school.get(rule.harder_school_id)
        easier = by_school.get(rule.easier_school_id)
        if harder and easier and harder.p - easier.p >= 0.35:
            audit.add(
                "high",
                "SIM_VISIBLE_PEER_INVERSION",
                f"{label} visibly ranks {rule.label} with an implausible probability gap.",
                harder=f"{harder.school_name} {harder.sp_name}",
                easier=f"{easier.school_name} {easier.sp_name}",
                p_harder=harder.p,
                p_easier=easier.p,
            )

    return {
        "id": label,
        "total": len(recs),
        "distinct_schools": distinct,
        "tags": {tag: sum(1 for r in recs if r.tag == tag) for tag in ("冲", "稳", "保")},
        "coverage": round(coverage, 4),
    }


def audit_simulated_users(dl: DataLoader, engine: RecommendationEngine, audit: QualityAudit, max_scenarios: int) -> dict[str, Any]:
    cases = []
    for sc in scenario_iter(dl, max_scenarios):
        cases.append(audit_one_scenario(dl, engine, audit, sc))
    return {
        "scenarios_run": len(cases),
        "zero_result_cases": sum(1 for c in cases if c["total"] == 0),
        "sample": cases[:20],
    }


def write_reports(report: dict[str, Any]) -> dict[str, str]:
    REPORT_DIR.mkdir(exist_ok=True)
    report_id = stamp()
    json_path = REPORT_DIR / f"quality_audit_{report_id}.json"
    md_path = REPORT_DIR / f"quality_audit_{report_id}.md"
    json_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    lines = [
        "# Gaokao Advisor Quality Audit",
        "",
        f"- Generated: {report['generated_at']}",
        f"- Status: {report['summary']['status']}",
        f"- High: {report['summary']['high']}",
        f"- Medium: {report['summary']['medium']}",
        f"- Low: {report['summary']['low']}",
        f"- Scenarios run: {report['checks']['simulated_users']['scenarios_run']}",
        "",
        "## Issues",
        "",
    ]
    if report["issues"]:
        lines.append("| Severity | Code | Message |")
        lines.append("|---|---|---|")
        for issue in report["issues"]:
            lines.append(f"| {issue['severity']} | `{issue['code']}` | {issue['message']} |")
    else:
        lines.append("No issues found.")
    lines.append("")
    lines.append("## Checks")
    lines.append("")
    lines.append("```json")
    lines.append(json.dumps(report["checks"], ensure_ascii=False, indent=2))
    lines.append("```")
    md_path.write_text("\n".join(lines), encoding="utf-8")
    return {"json": str(json_path), "markdown": str(md_path)}


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Audit user-visible recommendation quality.")
    parser.add_argument("--quick", action="store_true", help="Run fewer simulated user scenarios.")
    parser.add_argument("--max-scenarios", type=int, default=None, help="Maximum simulated user scenarios.")
    parser.add_argument(
        "--fail-on",
        choices=("high", "medium", "low", "none"),
        default="high",
        help="Exit non-zero when issues at or above this severity are found.",
    )
    parser.add_argument("--no-report", action="store_true", help="Do not write JSON/Markdown report files.")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    if not DB_PATH.exists():
        print(f"Missing database: {DB_PATH}", file=sys.stderr)
        return 2

    max_scenarios = args.max_scenarios
    if max_scenarios is None:
        max_scenarios = 80 if args.quick else 300

    audit = QualityAudit()
    conn = open_db()
    dl = DataLoader(str(DB_PATH))
    engine = RecommendationEngine(dl)

    report: dict[str, Any] = {
        "generated_at": dt.datetime.now().isoformat(timespec="seconds"),
        "database": str(DB_PATH),
        "checks": {},
    }
    report["checks"]["batch_filters"] = audit_batch_filters(conn, dl, audit)
    report["checks"]["school_outliers"] = audit_school_outliers(conn, dl, audit)
    report["checks"]["peer_rules"] = audit_peer_rules(dl, audit)
    report["checks"]["simulated_users"] = audit_simulated_users(dl, engine, audit, max_scenarios)
    report["issues"] = audit.issues
    report["summary"] = {
        "high": audit.count("high"),
        "medium": audit.count("medium"),
        "low": audit.count("low"),
        "fail_on": args.fail_on,
        "status": "FAIL" if audit.fail_count(args.fail_on) else "PASS",
    }
    if not args.no_report:
        report["report_files"] = write_reports(report)

    print(json.dumps(report["summary"], ensure_ascii=False, indent=2))
    if "report_files" in report:
        print(f"JSON report: {report['report_files']['json']}")
        print(f"Markdown report: {report['report_files']['markdown']}")
    return 1 if audit.fail_count(args.fail_on) else 0


if __name__ == "__main__":
    raise SystemExit(main())

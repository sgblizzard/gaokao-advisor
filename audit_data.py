#!/usr/bin/env python3
"""
Data and algorithm audit for the Gaokao advisor.

Checks:
  - SQLite integrity and table coverage
  - 2025 score-segment completeness for app-supported province/categories
  - score-segment monotonicity and zero-rank hazards
  - raw 2025 HTML segment files against DB rows where raw HTML is available
  - orphan/null core data
  - recommendation-engine smoke across supported province/category pairs

Run:
  /usr/bin/python3 audit_data.py
"""

from __future__ import annotations

import datetime as _dt
import json
import os
import re
import sqlite3
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent
DB_PATH = ROOT / "data" / "gaokao.db"
REPORT_DIR = ROOT / "reports"
YEAR = 2025

sys.path.insert(0, str(ROOT))

from engine.data_loader import DataLoader, _SEGMENT_CAT  # noqa: E402
from engine.profile import PROVINCES  # noqa: E402
from engine.recommend import Query, RecommendationEngine  # noqa: E402
from engine.utility import Preferences  # noqa: E402

try:
    from crawl_2025_segments import parse_table_from_html  # noqa: E402
except Exception as exc:  # pragma: no cover - reported at runtime
    parse_table_from_html = None
    PARSER_IMPORT_ERROR = str(exc)
else:
    PARSER_IMPORT_ERROR = ""


KNOWN_GAPS = {
    ("score_segments", YEAR, 54, "物理类"): "Tibet does not usually publish a public one-score-one-rank table.",
    ("score_segments", YEAR, 54, "历史类"): "Tibet does not usually publish a public one-score-one-rank table.",
    ("major_scores", YEAR, 54, None): "2025 Tibet major-level admission scores are absent in the local source set.",
}

PROVINCE_BY_ID = {p["id"]: p for p in PROVINCES}
PROVINCE_BY_NAME = {p["name"]: p for p in PROVINCES}


def now_stamp() -> str:
    return _dt.datetime.now().strftime("%Y%m%d_%H%M%S")


def rowdict(row: sqlite3.Row) -> dict[str, Any]:
    return {k: row[k] for k in row.keys()}


class Audit:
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

    def hard_count(self) -> int:
        return sum(1 for issue in self.issues if issue["severity"] == "hard")

    def warning_count(self) -> int:
        return sum(1 for issue in self.issues if issue["severity"] == "warning")


def open_db() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def expected_segment_pairs() -> list[tuple[int, str, str]]:
    pairs = []
    for province in PROVINCES:
        for category in province["categories"]:
            db_category = _SEGMENT_CAT.get(category, category)
            pairs.append((province["id"], category, db_category))
    return pairs


def collect_counts(conn: sqlite3.Connection) -> dict[str, Any]:
    counts: dict[str, Any] = {}
    for table in ["universities", "score_segments", "admission_scores", "major_scores", "enrollment_plans"]:
        counts[table] = conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]

    for table in ["score_segments", "admission_scores", "major_scores", "enrollment_plans"]:
        rows = conn.execute(
            f"""
            SELECT year, COUNT(*) AS rows, COUNT(DISTINCT province_id) AS provinces
            FROM {table}
            GROUP BY year
            ORDER BY year
            """
        ).fetchall()
        counts[f"{table}_by_year"] = [rowdict(r) for r in rows]

    return counts


def check_sqlite_integrity(conn: sqlite3.Connection, audit: Audit) -> dict[str, str]:
    result = {
        "integrity_check": conn.execute("PRAGMA integrity_check").fetchone()[0],
        "quick_check": conn.execute("PRAGMA quick_check").fetchone()[0],
    }
    for key, value in result.items():
        if value != "ok":
            audit.add("hard", "SQLITE_INTEGRITY", f"{key} failed", value=value)
    return result


def check_orphans_and_nulls(conn: sqlite3.Connection, audit: Audit) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for table in ["admission_scores", "major_scores", "enrollment_plans"]:
        orphan_count = conn.execute(
            f"""
            SELECT COUNT(*)
            FROM {table} t
            LEFT JOIN universities u ON u.school_id = t.school_id
            WHERE u.school_id IS NULL
            """
        ).fetchone()[0]
        result[f"{table}_orphan_schools"] = orphan_count
        if orphan_count:
            audit.add("hard", "ORPHAN_SCHOOL", f"{table} has school IDs absent from universities", count=orphan_count)

    null_checks = {
        "score_segments": ["province_id", "province", "year", "category", "score_high", "score_low", "count", "cumulative"],
        "admission_scores": ["school_id", "province_id", "year", "type_code", "type_name", "batch"],
        "major_scores": ["school_id", "province_id", "year", "type_code", "sp_name"],
        "enrollment_plans": ["school_id", "province_id", "year", "type_code", "sp_name"],
    }
    for table, cols in null_checks.items():
        predicate = " OR ".join(f"{col} IS NULL" for col in cols)
        count = conn.execute(f"SELECT COUNT(*) FROM {table} WHERE {predicate}").fetchone()[0]
        result[f"{table}_null_core"] = count
        if count:
            audit.add("hard", "NULL_CORE", f"{table} has NULL core fields", count=count, columns=cols)

    admission_missing_rank = conn.execute(
        "SELECT COUNT(*) FROM admission_scores WHERE year>=2021 AND min_rank IS NULL"
    ).fetchone()[0]
    result["admission_scores_missing_min_rank_2021_plus"] = admission_missing_rank
    if admission_missing_rank:
        audit.add(
            "warning",
            "MISSING_MIN_RANK",
            "Some admission_scores rows lack min_rank and are ignored by school-stat loading.",
            count=admission_missing_rank,
        )

    admission_missing_score = conn.execute(
        "SELECT COUNT(*) FROM admission_scores WHERE year>=2021 AND min_score IS NULL AND min_rank IS NOT NULL"
    ).fetchone()[0]
    result["admission_scores_missing_min_score_with_rank_2021_plus"] = admission_missing_score
    if admission_missing_score:
        audit.add(
            "warning",
            "MISSING_MIN_SCORE",
            "Some admission_scores rows lack min_score but retain min_rank; rank-based prediction remains usable.",
            count=admission_missing_score,
        )

    return result


def check_2025_coverage(conn: sqlite3.Connection, audit: Audit) -> dict[str, Any]:
    result: dict[str, Any] = {"score_segments": [], "table_province_coverage": {}}

    for pid, ui_category, db_category in expected_segment_pairs():
        province = PROVINCE_BY_ID[pid]["name"]
        count, pool, min_score, max_score = conn.execute(
            """
            SELECT COUNT(*), MAX(cumulative), MIN(score_high), MAX(score_high)
            FROM score_segments
            WHERE province_id=? AND year=? AND category=?
            """,
            (pid, YEAR, db_category),
        ).fetchone()
        item = {
            "province_id": pid,
            "province": province,
            "ui_category": ui_category,
            "db_category": db_category,
            "rows": count,
            "pool": pool,
            "min_score_high": min_score,
            "max_score_high": max_score,
        }
        result["score_segments"].append(item)
        if count == 0:
            key = ("score_segments", YEAR, pid, ui_category)
            if key in KNOWN_GAPS:
                audit.add("warning", "KNOWN_DATA_GAP", f"{province} {ui_category} score_segments absent", reason=KNOWN_GAPS[key])
            else:
                audit.add("hard", "MISSING_SCORE_SEGMENTS", f"{province} {ui_category} score_segments absent")

    for table in ["admission_scores", "major_scores", "enrollment_plans"]:
        rows = conn.execute(
            f"""
            SELECT province_id, COUNT(*) AS rows, COUNT(DISTINCT school_id) AS schools
            FROM {table}
            WHERE year=?
            GROUP BY province_id
            ORDER BY province_id
            """,
            (YEAR,),
        ).fetchall()
        by_pid = {r["province_id"]: rowdict(r) for r in rows}
        result["table_province_coverage"][table] = list(by_pid.values())
        for province in PROVINCES:
            pid = province["id"]
            if pid in by_pid:
                continue
            key = (table, YEAR, pid, None)
            pname = province["name"]
            if key in KNOWN_GAPS:
                audit.add("warning", "KNOWN_DATA_GAP", f"{pname} missing from {table} {YEAR}", reason=KNOWN_GAPS[key])
            else:
                audit.add("hard", "MISSING_PROVINCE_DATA", f"{pname} missing from {table} {YEAR}", table=table)

    return result


def check_score_segments(conn: sqlite3.Connection, audit: Audit) -> dict[str, Any]:
    groups = conn.execute(
        """
        SELECT province_id, province, year, category, COUNT(*) AS rows,
               SUM(count) AS sum_count, MAX(cumulative) AS pool,
               MIN(score_high) AS min_score, MAX(score_high) AS max_score
        FROM score_segments
        WHERE year=?
        GROUP BY province_id, year, category
        ORDER BY province_id, category
        """,
        (YEAR,),
    ).fetchall()

    result: list[dict[str, Any]] = []
    dl = DataLoader(str(DB_PATH))

    duplicate_count = conn.execute(
        """
        SELECT COUNT(*) FROM (
          SELECT province_id, year, category, score_high, score_low, COUNT(*) AS c
          FROM score_segments
          GROUP BY province_id, year, category, score_high, score_low
          HAVING c > 1
        )
        """
    ).fetchone()[0]
    if duplicate_count:
        audit.add("hard", "DUPLICATE_SEGMENTS", "score_segments has duplicate unique-key groups", count=duplicate_count)

    bad_values_2025 = conn.execute(
        """
        SELECT COUNT(*)
        FROM score_segments
        WHERE year=?
          AND (score_high < 0 OR score_low < 0 OR score_high > 900 OR score_low > 900
               OR count < 0 OR cumulative < 0)
        """
        ,
        (YEAR,),
    ).fetchone()[0]
    bad_values_historical = conn.execute(
        """
        SELECT COUNT(*)
        FROM score_segments
        WHERE year<>?
          AND (score_high < 0 OR score_low < 0 OR score_high > 900 OR score_low > 900
               OR count < 0 OR cumulative < 0)
        """,
        (YEAR,),
    ).fetchone()[0]
    if bad_values_2025:
        audit.add("hard", "BAD_SEGMENT_VALUES", "2025 score_segments has negative or out-of-range values", count=bad_values_2025)
    if bad_values_historical:
        audit.add(
            "warning",
            "HISTORICAL_SEGMENT_VALUES",
            "Historical score_segments has negative or out-of-range values outside the 2025 app path.",
            count=bad_values_historical,
        )

    for group in groups:
        rows = conn.execute(
            """
            SELECT score_high, score_low, count, cumulative
            FROM score_segments
            WHERE province_id=? AND year=? AND category=?
            ORDER BY score_high DESC, score_low DESC
            """,
            (group["province_id"], group["year"], group["category"]),
        ).fetchall()

        monotonic = True
        guarded_monotonic = True
        prev = -1
        guarded_prev = -1
        for r in rows:
            if r["cumulative"] < prev:
                monotonic = False
            rank = dl.score_to_rank(group["province_id"], group["year"], group["category"], r["score_high"])
            if rank is not None and rank < guarded_prev:
                guarded_monotonic = False
            if rank is not None:
                guarded_prev = rank
            prev = r["cumulative"]

        zero_rows = [r for r in rows if r["cumulative"] == 0]
        invalid_zero_rank = []
        for r in zero_rows[:20]:
            rank = dl.score_to_rank(group["province_id"], group["year"], group["category"], r["score_high"])
            if rank is None or rank <= 0:
                invalid_zero_rank.append({"score": r["score_high"], "rank": rank})

        diff = int(group["sum_count"] or 0) - int(group["pool"] or 0)
        diff_ratio = abs(diff) / int(group["pool"] or 1)
        item = {
            **rowdict(group),
            "sum_minus_pool": diff,
            "sum_minus_pool_ratio": round(diff_ratio, 6),
            "monotonic_cumulative": monotonic,
            "guarded_rank_monotonic": guarded_monotonic,
            "zero_cumulative_rows": len(zero_rows),
        }
        result.append(item)

        label = f"{group['province']} {group['category']}"
        if not monotonic:
            audit.add(
                "warning",
                "NON_MONOTONIC_SOURCE_CUMULATIVE",
                f"{label} source cumulative rank table has local downward glitches; score_to_rank applies a monotonic guard.",
            )
        if not guarded_monotonic:
            audit.add("hard", "NON_MONOTONIC_RANK_LOOKUP", f"{label} score_to_rank is not monotonic after guard")
        if invalid_zero_rank:
            audit.add("hard", "ZERO_RANK_LOOKUP", f"{label} still maps zero placeholder rows to invalid ranks", examples=invalid_zero_rank)
        if zero_rows:
            audit.add(
                "warning",
                "ZERO_CUMULATIVE_PLACEHOLDER",
                f"{label} has zero-count top placeholder rows; rank lookup now guards against rank=0.",
                count=len(zero_rows),
            )
        if diff:
            severity = "warning"
            audit.add(
                severity,
                "SEGMENT_SUM_MISMATCH",
                f"{label} SUM(count) does not equal MAX(cumulative)",
                diff=diff,
                ratio=round(diff_ratio, 6),
                rows=group["rows"],
                pool=group["pool"],
            )

    return {
        "groups": result,
        "duplicate_groups": duplicate_count,
        "bad_values_2025": bad_values_2025,
        "bad_values_historical": bad_values_historical,
    }


def _normalise_raw_category(province_name: str, stem: str) -> str:
    category = re.sub(r"_(?:refetch|v\d+|manual|ocr|copy)$", "", stem)
    province = PROVINCE_BY_NAME.get(province_name)
    if province and province["mode"] == "3+3":
        return "3+3综合"
    if category == "综合":
        return "3+3综合"
    return category


def check_raw_html(conn: sqlite3.Connection, audit: Audit) -> dict[str, Any]:
    if parse_table_from_html is None:
        audit.add("warning", "RAW_PARSER_UNAVAILABLE", "Could not import raw HTML parser", error=PARSER_IMPORT_ERROR)
        return {"parser_available": False, "error": PARSER_IMPORT_ERROR, "groups": []}

    raw_dir = ROOT / "data" / "raw" / "segments_2025"
    html_files = [p for p in raw_dir.glob("*/*.html") if p.parent.name != "_images"]
    grouped: dict[tuple[str, str], list[Path]] = {}
    for path in html_files:
        province_name = path.parent.name
        category = _normalise_raw_category(province_name, path.stem)
        grouped.setdefault((province_name, category), []).append(path)

    checks: list[dict[str, Any]] = []
    for (province_name, category), paths in sorted(grouped.items()):
        province = PROVINCE_BY_NAME.get(province_name)
        if not province:
            audit.add("warning", "RAW_UNKNOWN_PROVINCE", "Raw segment HTML has unknown province directory", province=province_name)
            continue
        pid = province["id"]
        db_rows = conn.execute(
            """
            SELECT score_high, score_low, count, cumulative
            FROM score_segments
            WHERE province_id=? AND year=? AND category=?
            ORDER BY score_high DESC, score_low DESC
            """,
            (pid, YEAR, category),
        ).fetchall()
        db_tuples = [(r["score_high"], r["score_low"], r["count"], r["cumulative"]) for r in db_rows]
        variant_checks = []
        for path in paths:
            text = path.read_text(errors="replace")
            parsed = parse_table_from_html(text)
            parsed_sorted = sorted(parsed, key=lambda x: (x[0], x[1]), reverse=True)
            match = parsed_sorted == db_tuples
            variant_checks.append(
                {
                    "file": str(path.relative_to(ROOT)),
                    "parsed_rows": len(parsed),
                    "db_rows": len(db_tuples),
                    "match": match,
                }
            )

        any_match = any(v["match"] for v in variant_checks)
        checks.append(
            {
                "province": province_name,
                "province_id": pid,
                "category": category,
                "variants": variant_checks,
                "any_match": any_match,
            }
        )

        if db_rows and not any_match:
            audit.add(
                "warning",
                "RAW_DB_MISMATCH",
                f"Raw 2025 HTML for {province_name} {category} is not exactly comparable to DB rows",
                variants=variant_checks,
            )
        if not db_rows:
            audit.add(
                "warning",
                "RAW_WITHOUT_DB_GROUP",
                f"Raw 2025 HTML exists but DB group is absent for {province_name} {category}",
                variants=variant_checks,
            )

    return {"parser_available": True, "groups": checks}


def check_engine_smoke(audit: Audit) -> dict[str, Any]:
    dl = DataLoader(str(DB_PATH))
    engine = RecommendationEngine(dl)
    cases: list[dict[str, Any]] = []

    for province in PROVINCES:
        pid = province["id"]
        if pid == 54:
            continue
        for category in province["categories"]:
            pool = dl.get_pool_total(pid, YEAR, category)
            if not pool:
                continue
            rank = max(1, int(pool * 0.25))
            q = Query(
                province_id=pid,
                student_rank=rank,
                category=category,
                prefs=Preferences(min_tier="本科"),
                max_slots=30,
            )
            recs = engine.recommend(q)
            coverage = engine.coverage_probability(recs)
            stat_count = sum(1 for key in dl.school_stats if key[1] == pid and key[2] == category)
            item = {
                "province_id": pid,
                "province": province["name"],
                "category": category,
                "pool": pool,
                "rank": rank,
                "school_stats": stat_count,
                "recommendations": len(recs),
                "coverage": round(coverage, 4),
                "tags": {tag: sum(1 for r in recs if r.tag == tag) for tag in ["冲", "稳", "保"]},
            }
            cases.append(item)

            label = f"{province['name']} {category}"
            if stat_count >= 50 and not recs:
                audit.add("hard", "ENGINE_ZERO_RECS", f"{label} produced no recommendations despite sufficient school_stats", school_stats=stat_count)
            if recs:
                if any(not (0.0 <= r.p <= 1.0) for r in recs):
                    audit.add("hard", "ENGINE_BAD_PROBABILITY", f"{label} produced p outside [0, 1]")
                order = {"冲": 0, "稳": 1, "保": 2}
                if any(order[recs[i].tag] > order[recs[i + 1].tag] for i in range(len(recs) - 1)):
                    audit.add("hard", "ENGINE_TAG_ORDER", f"{label} recommendation tags are out of order")
                if len(recs) >= 10 and coverage < 0.90:
                    audit.add("warning", "ENGINE_LOW_COVERAGE", f"{label} safety-slot coverage below 90%", coverage=round(coverage, 4))

    return {"cases": cases}


def write_reports(report: dict[str, Any]) -> dict[str, str]:
    REPORT_DIR.mkdir(exist_ok=True)
    stamp = now_stamp()
    json_path = REPORT_DIR / f"data_audit_{stamp}.json"
    md_path = REPORT_DIR / f"data_audit_{stamp}.md"
    json_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    lines = [
        "# Gaokao Advisor Data Audit",
        "",
        f"- Generated: {report['generated_at']}",
        f"- Database: `{report['database']}`",
        f"- Hard failures: {report['summary']['hard_failures']}",
        f"- Warnings: {report['summary']['warnings']}",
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
    lines.extend(["", "## Counts", "", "```json", json.dumps(report["counts"], ensure_ascii=False, indent=2), "```", ""])
    md_path.write_text("\n".join(lines), encoding="utf-8")
    return {"json": str(json_path), "markdown": str(md_path)}


def main() -> int:
    if not DB_PATH.exists():
        print(f"Missing database: {DB_PATH}", file=sys.stderr)
        return 2

    audit = Audit()
    conn = open_db()
    report: dict[str, Any] = {
        "generated_at": _dt.datetime.now().isoformat(timespec="seconds"),
        "database": str(DB_PATH),
        "checks": {},
    }

    report["checks"]["sqlite"] = check_sqlite_integrity(conn, audit)
    report["counts"] = collect_counts(conn)
    report["checks"]["orphans_and_nulls"] = check_orphans_and_nulls(conn, audit)
    report["checks"]["coverage_2025"] = check_2025_coverage(conn, audit)
    report["checks"]["score_segments"] = check_score_segments(conn, audit)
    report["checks"]["raw_html"] = check_raw_html(conn, audit)
    report["checks"]["engine_smoke"] = check_engine_smoke(audit)

    report["issues"] = audit.issues
    report["summary"] = {
        "hard_failures": audit.hard_count(),
        "warnings": audit.warning_count(),
        "status": "PASS" if audit.hard_count() == 0 else "FAIL",
    }
    report["report_files"] = write_reports(report)

    print(json.dumps(report["summary"], ensure_ascii=False, indent=2))
    print(f"JSON report: {report['report_files']['json']}")
    print(f"Markdown report: {report['report_files']['markdown']}")
    return 1 if audit.hard_count() else 0


if __name__ == "__main__":
    raise SystemExit(main())

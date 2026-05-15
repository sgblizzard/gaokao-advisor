#!/usr/bin/env python3
"""Semantic audit for advisor E2E reports."""

from __future__ import annotations

import argparse
import collections
import datetime as dt
import json
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parent
DEFAULT_RULES = ROOT / "semantic_rules.json"
REPORT_DIR = ROOT / "reports"


def load_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def family_cases(report: dict[str, Any]) -> list[dict[str, Any]]:
    return [
        case for case in report.get("cases", [])
        if str(case.get("name", "")).startswith("family::")
    ]


def top_majors(case: dict[str, Any], n: int = 3) -> list[str]:
    return [
        item.get("major_name", "")
        for item in case.get("advisor_top_majors", [])[:n]
        if item.get("major_name")
    ]


def add_issue(issues: list[dict[str, Any]], severity: str, rule: str, case: str, message: str) -> None:
    issues.append({
        "severity": severity,
        "rule": rule,
        "case": case,
        "message": message,
    })


def audit(report: dict[str, Any], rules: dict[str, Any]) -> dict[str, Any]:
    cases = family_cases(report)
    issues: list[dict[str, Any]] = []
    thresholds = rules["thresholds"]
    bg_expectations = rules["background_expectations"]
    stem_heavy = set(rules["major_groups"]["stem_heavy"])

    for case in cases:
        name = case["name"]
        profile = case.get("payload", {}).get("family_profile", {})
        top3 = top_majors(case, 3)

        if not top3:
            add_issue(issues, "failure", "advisor_top3_present", name, "advisor_top_majors is empty")
            continue

        for bg in profile.get("parental_background", []):
            expectation = bg_expectations.get(bg)
            if not expectation:
                continue
            expected = expectation["top3_any"]
            if not any(major in top3 for major in expected):
                add_issue(
                    issues,
                    "failure",
                    f"background::{bg}",
                    name,
                    f"expected one of {expected} in top 3, got {top3}",
                )

        if case.get("category") == "历史类":
            stem_count = sum(1 for major in top3 if major in stem_heavy)
            if stem_count > thresholds["history_top3_stem_heavy_max"]:
                add_issue(
                    issues,
                    "failure",
                    "category::history_stem_dominance",
                    name,
                    f"history category top 3 is STEM-heavy: {top3}",
                )

    top1_counts = collections.Counter(top_majors(case, 1)[0] for case in cases if top_majors(case, 1))
    top3_counts = collections.Counter(major for case in cases for major in top_majors(case, 3))
    n_cases = max(1, len(cases))

    for major, count in top1_counts.items():
        share = count / n_cases
        if share > thresholds["max_top1_share"]:
            add_issue(
                issues,
                "failure",
                "concentration::top1",
                "*",
                f"{major} appears as top 1 in {count}/{n_cases} family cases ({share:.1%})",
            )

    for major, count in top3_counts.items():
        share = count / n_cases
        if share > thresholds["max_top3_share"]:
            add_issue(
                issues,
                "failure",
                "concentration::top3",
                "*",
                f"{major} appears in top 3 in {count}/{n_cases} family cases ({share:.1%})",
            )

    failures = [i for i in issues if i["severity"] == "failure"]
    warnings = [i for i in issues if i["severity"] == "warning"]
    return {
        "generated_at": dt.datetime.now().isoformat(timespec="seconds"),
        "source_report": report.get("report_files", {}).get("json", ""),
        "summary": {
            "family_cases": len(cases),
            "failures": len(failures),
            "warnings": len(warnings),
            "status": "PASS" if not failures else "FAIL",
        },
        "top1_counts": dict(top1_counts.most_common()),
        "top3_counts": dict(top3_counts.most_common()),
        "issues": issues,
    }


def write_reports(result: dict[str, Any]) -> dict[str, str]:
    REPORT_DIR.mkdir(exist_ok=True)
    stamp = dt.datetime.now().strftime("%Y%m%d_%H%M%S")
    json_path = REPORT_DIR / f"semantic_audit_{stamp}.json"
    md_path = REPORT_DIR / f"semantic_audit_{stamp}.md"
    json_path.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")

    lines = [
        "# Advisor Semantic Audit",
        "",
        f"- Generated: {result['generated_at']}",
        f"- Family cases: {result['summary']['family_cases']}",
        f"- Failures: {result['summary']['failures']}",
        f"- Warnings: {result['summary']['warnings']}",
        f"- Status: {result['summary']['status']}",
        "",
        "## Issues",
        "",
    ]
    if result["issues"]:
        lines.append("| Severity | Rule | Case | Message |")
        lines.append("|---|---|---|---|")
        for issue in result["issues"]:
            lines.append(
                f"| {issue['severity']} | `{issue['rule']}` | `{issue['case']}` | {issue['message']} |"
            )
    else:
        lines.append("No issues.")

    lines.extend(["", "## Top 1 Distribution", ""])
    lines.append("| Major | Count |")
    lines.append("|---|---:|")
    for major, count in result["top1_counts"].items():
        lines.append(f"| {major} | {count} |")

    lines.extend(["", "## Top 3 Distribution", ""])
    lines.append("| Major | Count |")
    lines.append("|---|---:|")
    for major, count in result["top3_counts"].items():
        lines.append(f"| {major} | {count} |")

    md_path.write_text("\n".join(lines), encoding="utf-8")
    return {"json": str(json_path), "markdown": str(md_path)}


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("report", type=Path)
    parser.add_argument("--rules", type=Path, default=DEFAULT_RULES)
    parser.add_argument("--fail-on-issues", action="store_true")
    args = parser.parse_args()

    result = audit(load_json(args.report), load_json(args.rules))
    files = write_reports(result)
    print(json.dumps(result["summary"], ensure_ascii=False, indent=2))
    print(f"JSON report: {files['json']}")
    print(f"Markdown report: {files['markdown']}")

    if args.fail_on_issues and result["summary"]["status"] != "PASS":
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())


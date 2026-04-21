#!/usr/bin/env python3
"""
高考志愿填报AI助手 — ETL: 原始JSON → SQLite

用法:
  python etl.py              # 全部导入
  python etl.py --stage schools    # 只导入学校
  python etl.py --stage scores     # 只导入省级分数
  python etl.py --stage specials   # 只导入专业级分数
  python etl.py --stage plans      # 只导入招生计划

输出: data/gaokao.db (SQLite)
"""

import argparse
import json
import logging
import os
import sqlite3
import sys
import time
from pathlib import Path

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
)
log = logging.getLogger("etl")

RAW_DIR = Path("data/raw")
DB_PATH = Path("data/gaokao.db")

PROVINCE_NAMES = {
    11: "北京", 12: "天津", 13: "河北", 14: "山西", 15: "内蒙古",
    21: "辽宁", 22: "吉林", 23: "黑龙江",
    31: "上海", 32: "江苏", 33: "浙江", 34: "安徽", 35: "福建",
    36: "江西", 37: "山东",
    41: "河南", 42: "湖北", 43: "湖南", 44: "广东", 45: "广西", 46: "海南",
    50: "重庆", 51: "四川", 52: "贵州", 53: "云南", 54: "西藏",
    61: "陕西", 62: "甘肃", 63: "青海", 64: "宁夏", 65: "新疆",
}


def create_schema(conn: sqlite3.Connection):
    conn.executescript("""
    -- 省份
    CREATE TABLE IF NOT EXISTS provinces (
        province_id   INTEGER PRIMARY KEY,
        name          TEXT NOT NULL
    );

    -- 高校
    CREATE TABLE IF NOT EXISTS universities (
        school_id     INTEGER PRIMARY KEY,
        name          TEXT NOT NULL,
        province_id   INTEGER,
        province_name TEXT,
        city          TEXT,
        county        TEXT,
        type_name     TEXT,       -- 综合类/理工类/...
        level         TEXT,       -- 普通本科/专科/...
        nature        TEXT,       -- 公办/民办
        f985          INTEGER DEFAULT 0,
        f211          INTEGER DEFAULT 0,
        dual_class    INTEGER DEFAULT 0,  -- 双一流
        belong        TEXT,       -- 隶属 (教育部/省属/...)
        create_date   TEXT,       -- 建校年份
        num_subject   INTEGER,   -- 学科数量
        num_master    INTEGER,   -- 硕士点
        num_doctor    INTEGER,   -- 博士点
        num_academician INTEGER, -- 院士数
        num_lab       INTEGER,   -- 国家重点实验室
        area          INTEGER,   -- 占地面积(亩)
        ruanke_rank   TEXT,      -- 软科排名
        qs_rank       TEXT,      -- QS排名
        xyh_rank      TEXT,      -- 校友会排名
        raw_json      TEXT       -- 完整原始数据
    );

    -- 省级录取分数 (学校×省×年×批次×科类)
    CREATE TABLE IF NOT EXISTS admission_scores (
        id            INTEGER PRIMARY KEY AUTOINCREMENT,
        school_id     INTEGER NOT NULL,
        province_id   INTEGER NOT NULL,
        year          INTEGER NOT NULL,
        type_code     TEXT,         -- 1=理科 2=文科 2073=物理类 2074=历史类 etc
        type_name     TEXT,
        batch         TEXT,
        batch_name    TEXT,
        min_score     INTEGER,
        min_rank      INTEGER,
        score_spread  TEXT,         -- 线差
        UNIQUE(school_id, province_id, year, type_code, batch)
    );

    -- 专业级录取分数
    CREATE TABLE IF NOT EXISTS major_scores (
        id            INTEGER PRIMARY KEY AUTOINCREMENT,
        school_id     INTEGER NOT NULL,
        province_id   INTEGER NOT NULL,
        year          INTEGER NOT NULL,
        type_code     TEXT,
        batch         TEXT,
        special_id    TEXT,
        sp_name       TEXT,        -- 专业名称
        spname        TEXT,        -- 完整专业名(含备注)
        min_score     INTEGER,
        max_score     INTEGER,
        avg_score     INTEGER,
        min_rank      TEXT,
        enroll_count  TEXT,        -- 录取人数
        zslx_name     TEXT,        -- 招生类型(普通/国家专项等)
        local_batch   TEXT,
        level1_name   TEXT,
        sp_xuanke     TEXT,        -- 选科要求
        raw_json      TEXT
    );

    -- 招生计划
    CREATE TABLE IF NOT EXISTS enrollment_plans (
        id            INTEGER PRIMARY KEY AUTOINCREMENT,
        school_id     INTEGER NOT NULL,
        province_id   INTEGER NOT NULL,
        year          INTEGER NOT NULL,
        type_code     TEXT,
        batch         TEXT,
        special_id    TEXT,
        sp_name       TEXT,
        spname        TEXT,
        plan_count    TEXT,        -- 招生人数
        length        TEXT,        -- 学制
        tuition       TEXT,        -- 学费
        zslx_name     TEXT,
        local_batch   TEXT,
        level1_name   TEXT,
        sp_xuanke     TEXT,
        raw_json      TEXT
    );

    -- 索引
    CREATE INDEX IF NOT EXISTS idx_admission_school ON admission_scores(school_id);
    CREATE INDEX IF NOT EXISTS idx_admission_province ON admission_scores(province_id);
    CREATE INDEX IF NOT EXISTS idx_admission_year ON admission_scores(year);
    CREATE INDEX IF NOT EXISTS idx_admission_lookup ON admission_scores(province_id, year, min_rank);

    CREATE INDEX IF NOT EXISTS idx_major_school ON major_scores(school_id);
    CREATE INDEX IF NOT EXISTS idx_major_province ON major_scores(province_id);
    CREATE INDEX IF NOT EXISTS idx_major_year ON major_scores(year);
    CREATE INDEX IF NOT EXISTS idx_major_name ON major_scores(sp_name);

    CREATE INDEX IF NOT EXISTS idx_plan_school ON enrollment_plans(school_id);
    CREATE INDEX IF NOT EXISTS idx_plan_province ON enrollment_plans(province_id);
    CREATE INDEX IF NOT EXISTS idx_plan_year ON enrollment_plans(year);
    """)
    conn.commit()


def safe_int(v):
    if v is None or v == "" or v == "-" or v == "0":
        return None
    try:
        return int(v)
    except (ValueError, TypeError):
        return None


def load_provinces(conn: sqlite3.Connection):
    conn.executemany(
        "INSERT OR IGNORE INTO provinces (province_id, name) VALUES (?, ?)",
        PROVINCE_NAMES.items(),
    )
    conn.commit()
    log.info(f"Loaded {len(PROVINCE_NAMES)} provinces")


def load_universities(conn: sqlite3.Connection):
    info_dir = RAW_DIR / "school_info"
    if not info_dir.exists():
        log.warning("No school_info directory")
        return

    conn.execute("DELETE FROM universities")
    files = list(info_dir.glob("*.json"))
    rows = []

    for f in files:
        d = json.loads(f.read_text())
        school_id = int(f.stem)

        type_map = {"5000": "综合类", "5001": "理工类", "5002": "农林类",
                     "5003": "医药类", "5004": "师范类", "5005": "语言类",
                     "5006": "财经类", "5007": "政法类", "5008": "体育类",
                     "5009": "艺术类", "5010": "民族类", "5012": "军事类"}
        nature_map = {"36000": "公办", "36001": "民办", "36002": "中外合作办学"}

        rows.append((
            school_id,
            d.get("name", ""),
            safe_int(d.get("province_id")),
            PROVINCE_NAMES.get(safe_int(d.get("province_id")) or 0, ""),
            d.get("city_id", ""),
            d.get("county_id", ""),
            type_map.get(d.get("type"), d.get("type", "")),
            d.get("level", ""),
            nature_map.get(d.get("school_nature"), d.get("school_nature", "")),
            1 if d.get("f985") == "1" else 0,
            1 if d.get("f211") == "1" else 0,
            1 if d.get("dual_class") in ("38000",) else 0,
            d.get("belong", ""),
            d.get("create_date", ""),
            safe_int(d.get("num_subject")),
            safe_int(d.get("num_master")),
            safe_int(d.get("num_doctor")),
            safe_int(d.get("num_academician")),
            safe_int(d.get("num_lab")),
            safe_int(d.get("area")),
            d.get("ruanke_rank", ""),
            d.get("qs_rank", ""),
            d.get("xyh_rank", ""),
            json.dumps(d, ensure_ascii=False),
        ))

    conn.executemany("""
        INSERT OR REPLACE INTO universities
        (school_id, name, province_id, province_name, city, county,
         type_name, level, nature, f985, f211, dual_class, belong,
         create_date, num_subject, num_master, num_doctor, num_academician,
         num_lab, area, ruanke_rank, qs_rank, xyh_rank, raw_json)
        VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
    """, rows)
    conn.commit()
    log.info(f"Loaded {len(rows)} universities")


def load_admission_scores(conn: sqlite3.Connection):
    score_dir = RAW_DIR / "provincescore"
    if not score_dir.exists():
        log.warning("No provincescore directory")
        return

    conn.execute("DELETE FROM admission_scores")
    batch_size = 5000
    rows = []
    total = 0

    for school_dir in score_dir.iterdir():
        if not school_dir.is_dir():
            continue
        school_id = int(school_dir.name)

        for prov_file in school_dir.glob("*.json"):
            province_id = int(prov_file.stem)
            try:
                data = json.loads(prov_file.read_text())
            except json.JSONDecodeError:
                continue

            # Structure: { "2025": { "2073": [...], "2074": [...] }, "2024": { "1": [...], "2": [...] } }
            for year_str, types in data.items():
                year = safe_int(year_str)
                if not year:
                    continue
                for type_code, entries in types.items():
                    if not isinstance(entries, list):
                        continue
                    for entry in entries:
                        rows.append((
                            school_id,
                            province_id,
                            year,
                            type_code,
                            entry.get("type_name", ""),
                            entry.get("batch", ""),
                            entry.get("batch_name", ""),
                            safe_int(entry.get("min")),
                            safe_int(entry.get("min_section")),
                            str(entry.get("score_spread", "")),
                        ))

                        if len(rows) >= batch_size:
                            _insert_admission(conn, rows)
                            total += len(rows)
                            rows = []

    if rows:
        _insert_admission(conn, rows)
        total += len(rows)

    conn.commit()
    log.info(f"Loaded {total:,} admission score records")


def _insert_admission(conn, rows):
    conn.executemany("""
        INSERT OR IGNORE INTO admission_scores
        (school_id, province_id, year, type_code, type_name, batch,
         batch_name, min_score, min_rank, score_spread)
        VALUES (?,?,?,?,?,?,?,?,?,?)
    """, rows)


def load_major_scores(conn: sqlite3.Connection):
    spec_dir = RAW_DIR / "specialscore"
    if not spec_dir.exists():
        log.warning("No specialscore directory")
        return

    conn.execute("DELETE FROM major_scores")
    batch_size = 5000
    rows = []
    total = 0

    for school_dir in spec_dir.iterdir():
        if not school_dir.is_dir():
            continue
        school_id = int(school_dir.name)

        for year_dir in school_dir.iterdir():
            if not year_dir.is_dir():
                continue
            year = int(year_dir.name)

            for prov_file in year_dir.glob("*.json"):
                province_id = int(prov_file.stem)
                try:
                    data = json.loads(prov_file.read_text())
                except json.JSONDecodeError:
                    continue

                # Structure: { "1_7_0": { "numFound": N, "item": [...] }, ... }
                for key, group in data.items():
                    if not isinstance(group, dict) or "item" not in group:
                        continue
                    parts = key.split("_")
                    type_code = parts[0] if len(parts) > 0 else ""
                    batch = parts[1] if len(parts) > 1 else ""

                    for entry in group["item"]:
                        rows.append((
                            school_id,
                            province_id,
                            year,
                            type_code,
                            batch,
                            entry.get("special_id", ""),
                            entry.get("sp_name", ""),
                            entry.get("spname", ""),
                            safe_int(entry.get("min")),
                            safe_int(entry.get("max")),
                            safe_int(entry.get("average")),
                            str(entry.get("min_section", "")),
                            str(entry.get("lq_num", "")),
                            entry.get("zslx_name", ""),
                            entry.get("local_batch_name", ""),
                            entry.get("level1_name", ""),
                            entry.get("sp_xuanke", ""),
                            json.dumps(entry, ensure_ascii=False),
                        ))

                        if len(rows) >= batch_size:
                            _insert_majors(conn, rows)
                            total += len(rows)
                            rows = []

    if rows:
        _insert_majors(conn, rows)
        total += len(rows)

    conn.commit()
    log.info(f"Loaded {total:,} major score records")


def _insert_majors(conn, rows):
    conn.executemany("""
        INSERT INTO major_scores
        (school_id, province_id, year, type_code, batch, special_id,
         sp_name, spname, min_score, max_score, avg_score, min_rank,
         enroll_count, zslx_name, local_batch, level1_name, sp_xuanke, raw_json)
        VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
    """, rows)


def load_enrollment_plans(conn: sqlite3.Connection):
    plan_dir = RAW_DIR / "specialplan"
    if not plan_dir.exists():
        log.warning("No specialplan directory")
        return

    conn.execute("DELETE FROM enrollment_plans")
    batch_size = 5000
    rows = []
    total = 0

    for school_dir in plan_dir.iterdir():
        if not school_dir.is_dir():
            continue
        school_id = int(school_dir.name)

        for year_dir in school_dir.iterdir():
            if not year_dir.is_dir():
                continue
            year = int(year_dir.name)

            for prov_file in year_dir.glob("*.json"):
                province_id = int(prov_file.stem)
                try:
                    data = json.loads(prov_file.read_text())
                except json.JSONDecodeError:
                    continue

                for key, group in data.items():
                    if not isinstance(group, dict) or "item" not in group:
                        continue
                    parts = key.split("_")
                    type_code = parts[0] if len(parts) > 0 else ""
                    batch = parts[1] if len(parts) > 1 else ""

                    for entry in group["item"]:
                        rows.append((
                            school_id,
                            province_id,
                            year,
                            type_code,
                            batch,
                            entry.get("special_id", ""),
                            entry.get("sp_name", ""),
                            entry.get("spname", ""),
                            str(entry.get("num", "")),
                            str(entry.get("length", "")),
                            str(entry.get("tuition", "")),
                            entry.get("zslx_name", ""),
                            entry.get("local_batch_name", ""),
                            entry.get("level1_name", ""),
                            entry.get("sp_xuanke", ""),
                            json.dumps(entry, ensure_ascii=False),
                        ))

                        if len(rows) >= batch_size:
                            _insert_plans(conn, rows)
                            total += len(rows)
                            rows = []

    if rows:
        _insert_plans(conn, rows)
        total += len(rows)

    conn.commit()
    log.info(f"Loaded {total:,} enrollment plan records")


def _insert_plans(conn, rows):
    conn.executemany("""
        INSERT INTO enrollment_plans
        (school_id, province_id, year, type_code, batch, special_id,
         sp_name, spname, plan_count, length, tuition, zslx_name,
         local_batch, level1_name, sp_xuanke, raw_json)
        VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
    """, rows)


def print_summary(conn: sqlite3.Connection):
    tables = ["provinces", "universities", "admission_scores", "major_scores", "enrollment_plans"]
    log.info("=== Database Summary ===")
    for t in tables:
        count = conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
        log.info(f"  {t}: {count:,} rows")

    # Sample queries
    log.info("=== Sample: 985 Universities ===")
    for row in conn.execute(
        "SELECT name, province_name, num_master, num_doctor FROM universities WHERE f985=1 ORDER BY ruanke_rank LIMIT 10"
    ):
        log.info(f"  {row[0]} ({row[1]}) — 硕{row[2]} 博{row[3]}")

    log.info("=== Sample: 清华大学 in 四川 2024 ===")
    for row in conn.execute("""
        SELECT year, type_name, batch_name, min_score, min_rank
        FROM admission_scores
        WHERE school_id=140 AND province_id=51 AND year>=2023
        ORDER BY year DESC, type_code
    """):
        log.info(f"  {row[0]} {row[1]} {row[2]}: {row[3]}分 / 位次{row[4]}")

    log.info("=== Sample: Years covered ===")
    for row in conn.execute(
        "SELECT year, COUNT(*) FROM admission_scores GROUP BY year ORDER BY year"
    ):
        log.info(f"  {row[0]}: {row[1]:,} records")

    db_size = DB_PATH.stat().st_size / 1024 / 1024
    log.info(f"=== Database size: {db_size:.1f} MB ===")


def main():
    parser = argparse.ArgumentParser(description="高考数据 ETL")
    parser.add_argument("--stage", type=str, default=None,
                        choices=["schools", "scores", "specials", "plans"])
    args = parser.parse_args()

    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(DB_PATH), timeout=30)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    conn.execute("PRAGMA cache_size=-200000")  # 200MB cache

    create_schema(conn)

    t0 = time.time()

    if args.stage is None or args.stage == "schools":
        load_provinces(conn)
        load_universities(conn)

    if args.stage is None or args.stage == "scores":
        load_admission_scores(conn)

    if args.stage is None or args.stage == "specials":
        load_major_scores(conn)

    if args.stage is None or args.stage == "plans":
        load_enrollment_plans(conn)

    elapsed = time.time() - t0
    log.info(f"ETL completed in {elapsed:.0f}s")

    print_summary(conn)
    conn.close()


if __name__ == "__main__":
    os.chdir(Path(__file__).parent)
    main()

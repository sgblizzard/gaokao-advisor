#!/usr/bin/env python3
"""
一分一段表 ETL: CSV → SQLite (score_segments table)
Data source: sdgedfegw/Gaokao-score-distribution (459,899 rows, 29 provinces, 1996-2024)
"""

import csv
import os
import sqlite3
import time
from pathlib import Path

os.chdir(Path(__file__).parent)

DB_PATH = Path("data/gaokao.db")
CSV_PATH = Path("data/raw/score_segments.csv")

PROVINCE_MAP = {
    "北京": 11, "天津": 12, "河北": 13, "山西": 14, "内蒙古": 15,
    "辽宁": 21, "吉林": 22, "黑龙江": 23,
    "上海": 31, "江苏": 32, "浙江": 33, "安徽": 34, "福建": 35,
    "江西": 36, "山东": 37,
    "河南": 41, "湖北": 42, "湖南": 43, "广东": 44, "广西": 45, "海南": 46,
    "重庆": 50, "四川": 51, "贵州": 52, "云南": 53, "西藏": 54,
    "陕西": 61, "甘肃": 62, "青海": 63, "宁夏": 64, "新疆": 65,
}


def create_table(conn):
    conn.executescript("""
    CREATE TABLE IF NOT EXISTS score_segments (
        id           INTEGER PRIMARY KEY AUTOINCREMENT,
        province_id  INTEGER NOT NULL,
        province     TEXT NOT NULL,
        year         INTEGER NOT NULL,
        category     TEXT NOT NULL,   -- 文科/理科/物理类/历史类/综合/3+1+1综合/3+3综合
        exam_mode    TEXT,            -- 3+1+2/3+3/3+X etc
        score_high   INTEGER NOT NULL,
        score_low    INTEGER NOT NULL,
        count        INTEGER NOT NULL, -- 该分段人数
        cumulative   INTEGER NOT NULL, -- 累计人数（从高分往下）
        total_score  INTEGER,          -- 满分（750等）
        UNIQUE(province_id, year, category, score_high, score_low)
    );
    CREATE INDEX IF NOT EXISTS idx_seg_province ON score_segments(province_id);
    CREATE INDEX IF NOT EXISTS idx_seg_year ON score_segments(year);
    CREATE INDEX IF NOT EXISTS idx_seg_lookup ON score_segments(province_id, year, category, score_high);
    """)
    conn.commit()


def load(conn):
    conn.execute("DELETE FROM score_segments")

    batch_size = 10000
    rows = []
    total = 0
    skipped = 0

    with open(CSV_PATH, encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        for row in reader:
            pname = row["省级行政区"].strip()
            pid = PROVINCE_MAP.get(pname)
            if pid is None:
                skipped += 1
                continue

            try:
                rows.append((
                    pid,
                    pname,
                    int(row["年份"]),
                    row["综合"].strip(),
                    row["模式"].strip(),
                    int(row["最高分"]),
                    int(row["最低分"]),
                    int(row["人数"]),
                    int(row["累计"]),
                    int(row["总分(裸分)"]) if row["总分(裸分)"].strip() else None,
                ))
            except (ValueError, KeyError):
                skipped += 1
                continue

            if len(rows) >= batch_size:
                conn.executemany("""
                    INSERT OR IGNORE INTO score_segments
                    (province_id, province, year, category, exam_mode,
                     score_high, score_low, count, cumulative, total_score)
                    VALUES (?,?,?,?,?,?,?,?,?,?)
                """, rows)
                total += len(rows)
                rows = []

    if rows:
        conn.executemany("""
            INSERT OR IGNORE INTO score_segments
            (province_id, province, year, category, exam_mode,
             score_high, score_low, count, cumulative, total_score)
            VALUES (?,?,?,?,?,?,?,?,?,?)
        """, rows)
        total += len(rows)

    conn.commit()
    print(f"Loaded {total:,} rows, skipped {skipped}")


def summary(conn):
    total = conn.execute("SELECT COUNT(*) FROM score_segments").fetchone()[0]
    print(f"Total rows: {total:,}")

    print("\nProvinces × years covered:")
    for row in conn.execute("""
        SELECT province, MIN(year), MAX(year), COUNT(DISTINCT year)
        FROM score_segments GROUP BY province_id ORDER BY province_id
    """):
        print(f"  {row[0]}: {row[1]}-{row[2]} ({row[3]} years)")

    print("\nCategories:")
    for row in conn.execute("SELECT category, COUNT(*) FROM score_segments GROUP BY category ORDER BY COUNT(*) DESC"):
        print(f"  {row[0]}: {row[1]:,}")

    print("\nSample — 四川 物理类 2024 top-10:")
    for row in conn.execute("""
        SELECT score_high, count, cumulative FROM score_segments
        WHERE province_id=51 AND year=2024 AND category='物理类'
        ORDER BY score_high DESC LIMIT 10
    """):
        print(f"  {row[0]}分: {row[1]}人 / 累计{row[2]}")


if __name__ == "__main__":
    conn = sqlite3.connect(str(DB_PATH), timeout=30)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")

    t0 = time.time()
    create_table(conn)
    load(conn)
    summary(conn)
    print(f"\nDone in {time.time()-t0:.1f}s")
    conn.close()

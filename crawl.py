#!/usr/bin/env python3
"""
高考志愿填报AI助手 — 数据爬虫
从 static-data.gaokao.cn CDN 抓取全量高考录取数据

用法:
  # 全量抓取 (无代理)
  python crawl.py

  # 通过 transock SOCKS5 代理
  python crawl.py --proxy socks5://127.0.0.1:1080

  # 只抓取特定阶段
  python crawl.py --stage schools        # 只抓学校列表
  python crawl.py --stage info           # 只抓学校详情
  python crawl.py --stage scores         # 只抓录取分数
  python crawl.py --stage specialscores  # 只抓专业级分数
  python crawl.py --stage plans          # 只抓招生计划

  # 调整并发
  python crawl.py --concurrency 20

数据存储: data/raw/ 目录下按类型组织
"""

import asyncio
import argparse
import json
import logging
import os
import re
import sys
import time
from pathlib import Path

import aiohttp
from tqdm import tqdm

# --- Configuration ---

CDN_BASE = "https://static-data.gaokao.cn/www/2.0"
API_BASE = "https://api.zjzw.cn/web/api"
DATA_DIR = Path("data/raw")
LOG_FILE = Path("data/crawl.log")

# Province IDs used by the API
PROVINCE_IDS = [
    11, 12, 13, 14, 15,  # 北京 天津 河北 山西 内蒙古
    21, 22, 23,           # 辽宁 吉林 黑龙江
    31, 32, 33, 34, 35, 36, 37,  # 上海 江苏 浙江 安徽 福建 江西 山东
    41, 42, 43, 44, 45, 46,      # 河南 湖北 湖南 广东 广西 海南
    50, 51, 52, 53,       # 重庆 四川 贵州 云南
    54,                   # 西藏
    61, 62, 63, 64, 65,   # 陕西 甘肃 青海 宁夏 新疆
]

PROVINCE_NAMES = {
    11: "北京", 12: "天津", 13: "河北", 14: "山西", 15: "内蒙古",
    21: "辽宁", 22: "吉林", 23: "黑龙江",
    31: "上海", 32: "江苏", 33: "浙江", 34: "安徽", 35: "福建",
    36: "江西", 37: "山东",
    41: "河南", 42: "湖北", 43: "湖南", 44: "广东", 45: "广西", 46: "海南",
    50: "重庆", 51: "四川", 52: "贵州", 53: "云南", 54: "西藏",
    61: "陕西", 62: "甘肃", 63: "青海", 64: "宁夏", 65: "新疆",
}

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                  "AppleWebKit/537.36 (KHTML, like Gecko) "
                  "Chrome/131.0.0.0 Safari/537.36",
    "Accept": "application/json, text/plain, */*",
    "Referer": "https://www.gaokao.cn/",
}

# --- Logging ---

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[
        logging.StreamHandler(sys.stdout),
    ],
)
log = logging.getLogger("crawl")


# --- Helpers ---

def save_json(path: Path, data):
    """Save JSON to file, creating parent dirs."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=None)


def load_json(path: Path):
    """Load JSON from file if exists."""
    if path.exists():
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    return None


class Stats:
    """Track crawl statistics."""
    def __init__(self):
        self.fetched = 0
        self.skipped = 0
        self.errors = 0
        self.empty = 0
        self.start_time = time.time()

    def report(self, stage: str):
        elapsed = time.time() - self.start_time
        log.info(
            f"[{stage}] fetched={self.fetched} skipped={self.skipped} "
            f"errors={self.errors} empty={self.empty} time={elapsed:.0f}s"
        )


# --- Fetcher ---

class GaokaoCrawler:
    def __init__(self, concurrency: int = 10, proxy: str | None = None):
        self.concurrency = concurrency
        self.proxy = proxy
        self.sem = asyncio.Semaphore(concurrency)
        self.session: aiohttp.ClientSession | None = None

    async def __aenter__(self):
        connector = None
        if self.proxy:
            from aiohttp_socks import ProxyConnector
            connector = ProxyConnector.from_url(self.proxy)
            log.info(f"Using proxy: {self.proxy}")

        self.session = aiohttp.ClientSession(
            connector=connector,
            headers=HEADERS,
            timeout=aiohttp.ClientTimeout(total=30),
        )
        return self

    async def __aexit__(self, *args):
        if self.session:
            await self.session.close()

    async def fetch_json(self, url: str, retries: int = 3) -> dict | None:
        """Fetch a URL and return parsed JSON, with retries."""
        async with self.sem:
            for attempt in range(retries):
                try:
                    async with self.session.get(url) as resp:
                        if resp.status == 404:
                            return None
                        if resp.status == 403:
                            log.warning(f"403 Forbidden: {url}")
                            return None
                        resp.raise_for_status()
                        data = await resp.json(content_type=None)
                        if data and data.get("code") == "0000":
                            return data
                        return None
                except (aiohttp.ClientError, asyncio.TimeoutError, json.JSONDecodeError) as e:
                    if attempt < retries - 1:
                        await asyncio.sleep(1 * (attempt + 1))
                    else:
                        log.debug(f"Failed after {retries} attempts: {url} — {e}")
                        return None
        return None

    # --- Stage 1: School List ---

    async def crawl_school_list(self, stats: Stats) -> list[int]:
        """Get all school IDs. Try API first, fallback to SQL dump."""
        out_file = DATA_DIR / "school_list.json"

        # Resume: if we already have the list, use it
        existing = load_json(out_file)
        if existing:
            ids = [s["school_id"] for s in existing]
            log.info(f"Loaded {len(ids)} school IDs from cache")
            stats.skipped += 1
            return ids

        log.info("Fetching school list from API...")
        all_schools = []
        page = 1
        page_size = 20

        while True:
            url = f"{API_BASE}/?uri=apidata/api/gk/school/lists&page={page}&size={page_size}"
            data = await self.fetch_json(url)

            if not data or "data" not in data:
                if page == 1:
                    log.warning("API unreachable (geo-blocked?). Falling back to SQL dump.")
                    return self._school_ids_from_sql()
                break

            items = data["data"].get("item", [])
            if not items:
                break

            all_schools.extend(items)
            total = data["data"].get("numFound", 0)

            if len(all_schools) >= total:
                break
            page += 1

        if all_schools:
            save_json(out_file, all_schools)
            stats.fetched += 1
            log.info(f"Got {len(all_schools)} schools from API")
            return [s["school_id"] for s in all_schools]

        return self._school_ids_from_sql()

    def _school_ids_from_sql(self) -> list[int]:
        """Extract school IDs from the gkvr_system SQL dump."""
        sql_path = Path("research/gkvr_system.sql")
        if not sql_path.exists():
            log.error("No SQL dump found. Run with --proxy or download SQL dump first.")
            return []

        ids = set()
        with open(sql_path) as f:
            for line in f:
                if line.startswith("INSERT INTO `school_info`"):
                    m = re.search(r"VALUES \((\d+)", line)
                    if m:
                        ids.add(int(m.group(1)))
        log.info(f"Extracted {len(ids)} school IDs from SQL dump")
        return sorted(ids)

    # --- Stage 2: School Info ---

    async def crawl_school_info(self, school_ids: list[int], stats: Stats):
        """Fetch info.json for each school."""
        tasks = []
        for sid in school_ids:
            out_file = DATA_DIR / "school_info" / f"{sid}.json"
            if out_file.exists():
                stats.skipped += 1
                continue
            tasks.append(self._fetch_school_info(sid, out_file, stats))

        if not tasks:
            log.info(f"School info: all {len(school_ids)} already cached")
            return

        log.info(f"Fetching info for {len(tasks)} schools ({stats.skipped} cached)...")
        for f in tqdm(asyncio.as_completed(tasks), total=len(tasks), desc="School info"):
            await f

    async def _fetch_school_info(self, sid: int, out_file: Path, stats: Stats):
        url = f"{CDN_BASE}/school/{sid}/info.json"
        data = await self.fetch_json(url)
        if data and "data" in data:
            save_json(out_file, data["data"])
            stats.fetched += 1
        else:
            stats.empty += 1

    # --- Stage 3: Data Dictionaries (which provinces/years have data) ---

    async def crawl_dicts(self, school_ids: list[int], stats: Stats) -> dict:
        """Fetch dic/provincescore.json to know which province×year combos exist."""
        all_dicts = {}
        tasks = []

        for sid in school_ids:
            out_file = DATA_DIR / "dic" / f"{sid}.json"
            if out_file.exists():
                cached = load_json(out_file)
                if cached:
                    all_dicts[sid] = cached
                    stats.skipped += 1
                    continue
            tasks.append(self._fetch_dict(sid, out_file, all_dicts, stats))

        if tasks:
            log.info(f"Fetching data dicts for {len(tasks)} schools ({stats.skipped} cached)...")
            for f in tqdm(asyncio.as_completed(tasks), total=len(tasks), desc="Data dicts"):
                await f
        else:
            log.info(f"Data dicts: all {len(school_ids)} already cached")

        return all_dicts

    async def _fetch_dict(self, sid: int, out_file: Path, all_dicts: dict, stats: Stats):
        url = f"{CDN_BASE}/school/{sid}/dic/provincescore.json"
        data = await self.fetch_json(url)
        if data and "data" in data:
            newsdata = data["data"].get("newsdata", {})
            save_json(out_file, newsdata)
            all_dicts[sid] = newsdata
            stats.fetched += 1
        else:
            stats.empty += 1

    # --- Stage 4: Province-level Admission Scores ---

    async def crawl_province_scores(self, dicts: dict, stats: Stats):
        """For each school, fetch province-level scores."""
        tasks = []
        for sid, dic in dicts.items():
            provinces = dic.get("province", [])
            for prov in provinces:
                out_file = DATA_DIR / "provincescore" / str(sid) / f"{prov}.json"
                if out_file.exists():
                    stats.skipped += 1
                    continue
                tasks.append(self._fetch_province_score(sid, prov, out_file, stats))

        if not tasks:
            log.info(f"Province scores: all cached ({stats.skipped} files)")
            return

        log.info(f"Fetching province scores: {len(tasks)} requests ({stats.skipped} cached)...")
        for f in tqdm(asyncio.as_completed(tasks), total=len(tasks), desc="Province scores"):
            await f

    async def _fetch_province_score(self, sid: int, prov: int, out_file: Path, stats: Stats):
        url = f"{CDN_BASE}/school/{sid}/provincescore/{prov}.json"
        data = await self.fetch_json(url)
        if data and "data" in data:
            save_json(out_file, data["data"])
            stats.fetched += 1
        else:
            stats.empty += 1

    # --- Stage 5: Major-level (Special) Scores ---

    async def crawl_special_scores(self, dicts: dict, stats: Stats):
        """For each school×year×province, fetch major-level scores."""
        tasks = []
        for sid, dic in dicts.items():
            year_map = dic.get("year", {})
            for prov_str, years in year_map.items():
                prov = int(prov_str)
                for year in years:
                    out_file = DATA_DIR / "specialscore" / str(sid) / str(year) / f"{prov}.json"
                    if out_file.exists():
                        stats.skipped += 1
                        continue
                    tasks.append(self._fetch_special_score(sid, year, prov, out_file, stats))

        if not tasks:
            log.info(f"Special scores: all cached ({stats.skipped} files)")
            return

        log.info(f"Fetching special scores: {len(tasks)} requests ({stats.skipped} cached)...")
        for f in tqdm(asyncio.as_completed(tasks), total=len(tasks), desc="Special scores"):
            await f

    async def _fetch_special_score(self, sid: int, year: int, prov: int, out_file: Path, stats: Stats):
        url = f"{CDN_BASE}/schoolspecialscore/{sid}/{year}/{prov}.json"
        data = await self.fetch_json(url)
        if data and "data" in data:
            save_json(out_file, data["data"])
            stats.fetched += 1
        else:
            stats.empty += 1

    # --- Stage 6: Enrollment Plans ---

    async def crawl_plans(self, dicts: dict, stats: Stats):
        """For each school×year×province, fetch enrollment plans."""
        # Plans use a separate dic endpoint; reuse year map as approximation
        tasks = []
        for sid, dic in dicts.items():
            year_map = dic.get("year", {})
            for prov_str, years in year_map.items():
                prov = int(prov_str)
                for year in years:
                    out_file = DATA_DIR / "specialplan" / str(sid) / str(year) / f"{prov}.json"
                    if out_file.exists():
                        stats.skipped += 1
                        continue
                    tasks.append(self._fetch_plan(sid, year, prov, out_file, stats))

        if not tasks:
            log.info(f"Plans: all cached ({stats.skipped} files)")
            return

        log.info(f"Fetching enrollment plans: {len(tasks)} requests ({stats.skipped} cached)...")
        for f in tqdm(asyncio.as_completed(tasks), total=len(tasks), desc="Enrollment plans"):
            await f

    async def _fetch_plan(self, sid: int, year: int, prov: int, out_file: Path, stats: Stats):
        url = f"{CDN_BASE}/schoolspecialplan/{sid}/{year}/{prov}.json"
        data = await self.fetch_json(url)
        if data and "data" in data:
            save_json(out_file, data["data"])
            stats.fetched += 1
        else:
            stats.empty += 1

    # --- Orchestration ---

    async def run(self, stages: list[str] | None = None):
        """Run the full crawl pipeline or specific stages."""
        all_stages = ["schools", "info", "dicts", "scores", "specialscores", "plans"]
        if stages is None:
            stages = all_stages

        # Stage 1: School list (always needed)
        stats = Stats()
        school_ids = await self.crawl_school_list(stats)
        stats.report("schools")
        if not school_ids:
            log.error("No school IDs found. Cannot continue.")
            return
        log.info(f"Total schools: {len(school_ids)}")

        if "info" in stages:
            stats = Stats()
            await self.crawl_school_info(school_ids, stats)
            stats.report("info")

        # Stage 3: Data dicts (needed for scores/plans)
        dicts = {}
        if any(s in stages for s in ["dicts", "scores", "specialscores", "plans"]):
            stats = Stats()
            dicts = await self.crawl_dicts(school_ids, stats)
            stats.report("dicts")
            log.info(f"Schools with score data: {len(dicts)}")

        if "scores" in stages and dicts:
            stats = Stats()
            await self.crawl_province_scores(dicts, stats)
            stats.report("scores")

        if "specialscores" in stages and dicts:
            stats = Stats()
            await self.crawl_special_scores(dicts, stats)
            stats.report("specialscores")

        if "plans" in stages and dicts:
            stats = Stats()
            await self.crawl_plans(dicts, stats)
            stats.report("plans")

        # Summary
        total_files = sum(1 for _ in DATA_DIR.rglob("*.json"))
        total_size = sum(f.stat().st_size for f in DATA_DIR.rglob("*.json"))
        log.info(f"Done. {total_files} files, {total_size / 1024 / 1024:.1f} MB in {DATA_DIR}")


# --- CLI ---

def main():
    parser = argparse.ArgumentParser(description="高考数据爬虫")
    parser.add_argument("--proxy", type=str, default=None,
                        help="SOCKS5 proxy URL (e.g. socks5://127.0.0.1:1080)")
    parser.add_argument("--concurrency", type=int, default=10,
                        help="Max concurrent requests (default: 10)")
    parser.add_argument("--stage", type=str, default=None,
                        choices=["schools", "info", "dicts", "scores", "specialscores", "plans"],
                        help="Run only a specific stage")
    args = parser.parse_args()

    # Setup log file
    LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
    file_handler = logging.FileHandler(LOG_FILE, encoding="utf-8")
    file_handler.setFormatter(logging.Formatter("%(asctime)s [%(levelname)s] %(message)s"))
    log.addHandler(file_handler)

    stages = [args.stage] if args.stage else None

    async def _run():
        async with GaokaoCrawler(concurrency=args.concurrency, proxy=args.proxy) as crawler:
            await crawler.run(stages)

    asyncio.run(_run())


if __name__ == "__main__":
    os.chdir(Path(__file__).parent)
    main()

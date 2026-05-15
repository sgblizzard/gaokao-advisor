#!/usr/bin/env python3
"""
2025年高考一分一段表爬取 + ETL
Source: gaokao.eol.cn (HTML tables), eea.gd.gov.cn (ZIP), eol.cn CDN (images)

Usage:
  python3 crawl_2025_segments.py              # 全部
  python3 crawl_2025_segments.py --stage html # 只爬HTML省份
  python3 crawl_2025_segments.py --stage zip  # 只下载广东ZIP
  python3 crawl_2025_segments.py --stage img  # 只下载图片省份
  python3 crawl_2025_segments.py --parse-only # 跳过下载，只解析+插入DB
"""

import argparse
import html as html_module
import io
import json
import os
import re
import sqlite3
import sys
import time
import urllib.request
import zipfile
from html.parser import HTMLParser
from pathlib import Path

os.chdir(Path(__file__).parent)

DB_PATH = Path("data/gaokao.db")
RAW_DIR = Path("data/raw/segments_2025")
RAW_DIR.mkdir(parents=True, exist_ok=True)

PROVINCE_MAP = {
    "北京": 11, "天津": 12, "河北": 13, "山西": 14, "内蒙古": 15,
    "辽宁": 21, "吉林": 22, "黑龙江": 23,
    "上海": 31, "江苏": 32, "浙江": 33, "安徽": 34, "福建": 35,
    "江西": 36, "山东": 37,
    "河南": 41, "湖北": 42, "湖南": 43, "广东": 44, "广西": 45, "海南": 46,
    "重庆": 50, "四川": 51, "贵州": 52, "云南": 53,
    "陕西": 61, "甘肃": 62, "青海": 63, "宁夏": 64,
}

HEADERS = {
    'User-Agent': 'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36',
    'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8',
    'Accept-Language': 'zh-CN,zh;q=0.9',
    'Referer': 'https://www.eol.cn/',
}

# 种子URL：每省一个起始URL（物理类 or 综合）
# format: province_name → (base_url, seed_path)
SEED_URLS = {
    "北京":   ("https://gaokao.eol.cn/bei_jing", "/dongtai/202506/t20250625_2676934.shtml"),
    "山西":   ("https://gaokao.eol.cn/shan_xi",  "/dongtai/202506/t20250626_2677293.shtml"),
    "内蒙古": ("https://gaokao.eol.cn/nei_meng",  "/dongtai/202506/t20250625_2676868.shtml"),
    "辽宁":   ("https://gaokao.eol.cn/liao_ning", "/dongtai/202506/t20250624_2676779.shtml"),
    "吉林":   ("https://gaokao.eol.cn/ji_lin",    "/dongtai/202506/t20250625_2677006.shtml"),
    "黑龙江": ("https://gaokao.eol.cn/hei_long_jiang", "/dongtai/202506/t20250624_2676679.shtml"),
    "山东":   ("https://gaokao.eol.cn/shan_dong", "/dongtai/202506/t20250625_2677092.shtml"),
    "江苏":   ("https://gaokao.eol.cn/jiang_su",  "/dongtai/202506/t20250625_2676968.shtml"),
    "安徽":   ("https://gaokao.eol.cn/an_hui",    "/dongtai/202506/t20250625_2676962.shtml"),
    "福建":   ("https://gaokao.eol.cn/fu_jian",   "/dongtai/202507/t20250702_2678456.shtml"),
    "河南":   ("https://gaokao.eol.cn/he_nan",    "/dongtai/202506/t20250625_2676858.shtml"),
    "湖南":   ("https://gaokao.eol.cn/hu_nan",    "/dongtai/202506/t20250625_2676955.shtml"),
    "广西":   ("https://gaokao.eol.cn/guang_xi",  "/dongtai/202506/t20250625_2677013.shtml"),
    "海南":   ("https://gaokao.eol.cn/hai_nan",   "/dongtai/202507/t20250702_2678468.shtml"),
    "重庆":   ("https://gaokao.eol.cn/chong_qing", "/dongtai/202506/t20250624_2676749.shtml"),
    "四川":   ("https://gaokao.eol.cn/si_chuan",  "/dongtai/202507/t20250702_2678480.shtml"),
    "陕西":   ("https://gaokao.eol.cn/shan_xi_sheng", "/dongtai/202506/t20250625_2677115.shtml"),
    "甘肃":   ("https://gaokao.eol.cn/gan_su",    "/dongtai/202507/t20250702_2678473.shtml"),
    "青海":   ("https://gaokao.eol.cn/qing_hai",  "/dongtai/202506/t20250625_2677001.shtml"),
    "宁夏":   ("https://gaokao.eol.cn/ning_xia",  "/dongtai/202506/t20250625_2677008.shtml"),
}

# 广东ZIP
GD_ZIP_URL = "https://eea.gd.gov.cn/attachment/0/583/583759/4734449.zip"

# 图片省份：province → [(category, url), ...]
IMAGE_PROVINCES = {
    "天津": [
        ("综合", "https://gaokao.eol.cn/tian_jin/dongtai/202506/t20250623_2676444.shtml"),
    ],
    "上海": [
        ("综合", "https://gaokao.eol.cn/shang_hai/dongtai/202506/t20250623_2676338.shtml"),
    ],
    "浙江": [
        ("综合", "https://gaokao.eol.cn/zhe_jiang/dongtai/202506/t20250625_2677143.shtml"),
    ],
    "湖北": [
        ("物理类+历史类", "https://gaokao.eol.cn/hu_bei/dongtai/202506/t20250625_2677129.shtml"),
    ],
    "云南": [
        ("综合", "https://gaokao.eol.cn/yun_nan/dongtai/202507/t20250701_2678266.shtml"),
    ],
}

# ─────────────────────────────────────────────
# HTML Parser
# ─────────────────────────────────────────────

class TableParser(HTMLParser):
    """提取页面中的第一个数据表格（跳过表头行）"""
    def __init__(self):
        super().__init__()
        self.in_table = False
        self.in_cell = False
        self.rows = []
        self.current_row = []
        self.current_cell = []
        self.depth = 0

    def handle_starttag(self, tag, attrs):
        if tag == 'table':
            if not self.in_table:
                self.in_table = True
            self.depth += 1
        elif tag == 'tr' and self.in_table:
            self.current_row = []
        elif tag in ('td', 'th') and self.in_table:
            self.in_cell = True
            self.current_cell = []

    def handle_endtag(self, tag):
        if tag == 'table':
            self.depth -= 1
            if self.depth == 0:
                self.in_table = False
        elif tag == 'tr' and self.in_table:
            if self.current_row:
                self.rows.append(self.current_row)
        elif tag in ('td', 'th') and self.in_table:
            self.in_cell = False
            self.current_row.append(''.join(self.current_cell).strip())

    def handle_data(self, data):
        if self.in_cell:
            self.current_cell.append(data)


def fetch_url(url, retries=3, delay=1.5):
    for attempt in range(retries):
        try:
            req = urllib.request.Request(url, headers=HEADERS)
            with urllib.request.urlopen(req, timeout=20) as r:
                return r.read()
        except Exception as e:
            if attempt == retries - 1:
                raise
            print(f"    retry {attempt+1}: {e}")
            time.sleep(delay * (attempt + 1))


def save_raw(pname, category, content, suffix=".html"):
    d = RAW_DIR / pname
    d.mkdir(exist_ok=True)
    fname = d / f"{category}{suffix}"
    fname.write_bytes(content if isinstance(content, bytes) else content.encode())
    return fname


def find_sibling_links(html_text, base_url):
    """从页面中找到兄弟类别链接（物理类/历史类/综合等）"""
    # 找含有物理/历史/文科/理科/综合的相对链接
    pattern = r'href="(\./t\d+_\d+\.shtml)"[^>]*>([^<]*(?:物理|历史|理科|文科|综合|三校)[^<]*)'
    links = re.findall(pattern, html_text)
    # 也找绝对路径
    abs_pattern = r'href="(https?://gaokao\.eol\.cn/[^"]*t\d+_\d+\.shtml)"[^>]*>([^<]*(?:物理|历史|理科|文科|综合|三校)[^<]*)'
    links += re.findall(abs_pattern, html_text)

    result = []
    base_dir = base_url.rsplit('/', 1)[0]
    for href, text in links:
        text = text.strip()
        if href.startswith('./'):
            full_url = base_dir + '/' + href[2:]
        elif href.startswith('http'):
            full_url = href
        else:
            full_url = base_dir + '/' + href
        category = detect_category_from_text(text)
        if category:
            result.append((category, full_url))
    return result


def detect_category_from_text(text):
    text = text.strip()
    if '物理' in text:
        return '物理类'
    elif '历史' in text:
        return '历史类'
    elif '理科' in text:
        return '理科'
    elif '文科' in text:
        return '文科'
    elif '综合' in text or '3+3' in text:
        return '综合'
    elif '三校' in text or '三校生' in text:
        return '三校生'
    return None


def detect_category_from_page(html_text, url):
    """从页面标题/h1/h2推断该页是哪个类别"""
    # 标题
    title_m = re.search(r'<title>([^<]+)</title>', html_text, re.IGNORECASE)
    h1_m = re.search(r'<h[12][^>]*>([^<]+)</h[12]>', html_text, re.IGNORECASE)
    candidates = []
    if title_m:
        candidates.append(title_m.group(1))
    if h1_m:
        candidates.append(h1_m.group(1))
    # 也看前200字符的td内容（可能有表头）
    candidates.append(html_text[:500])

    for text in candidates:
        cat = detect_category_from_text(text)
        if cat:
            return cat

    # fallback：检查URL是否含有暗示（有时URL里有物理/历史字样）
    return None


def parse_table_from_html(html_text):
    """解析HTML中的分数表格，返回[(score_high, score_low, count, cumulative), ...]"""
    parser = TableParser()
    parser.feed(html_text)

    rows = []
    for row in parser.rows:
        if len(row) < 3:
            continue
        # 清洗
        cells = [re.sub(r'[^\d\-~～～]', '', c).strip() for c in row[:3]]

        # 分数列可能是 "750" 或 "750-745" 或 "750～745"
        score_cell = cells[0]
        count_cell = cells[1]
        cumul_cell = cells[2]

        # 跳过表头行
        if not score_cell or not count_cell.isdigit():
            continue

        # 解析分数段
        m = re.match(r'(\d+)[^\d]+(\d+)', score_cell)
        if m:
            sh, sl = int(m.group(1)), int(m.group(2))
        elif score_cell.isdigit():
            sh = sl = int(score_cell)
        else:
            continue

        try:
            cnt = int(count_cell)
            cum = int(cumul_cell)
        except ValueError:
            continue

        # 基本合法性：分数0-900，人数>0
        if not (0 < sh <= 900 and 0 < sl <= 900 and cnt >= 0 and cum >= 0):
            continue

        rows.append((sh, sl, cnt, cum))

    return rows


# ─────────────────────────────────────────────
# Stage: HTML provinces
# ─────────────────────────────────────────────

def crawl_html_provinces():
    print("=== Stage: HTML provinces ===")
    fetched = []

    for pname, (base_url, seed_path) in SEED_URLS.items():
        seed_url = base_url + seed_path
        print(f"\n{pname}: {seed_url}")

        # 下载种子页
        try:
            content = fetch_url(seed_url)
        except Exception as e:
            print(f"  ERROR fetching seed: {e}")
            continue
        time.sleep(0.8)

        html_text = content.decode('utf-8', errors='replace')

        # 检测种子页自身的类别
        seed_cat = detect_category_from_page(html_text, seed_url)
        if not seed_cat:
            seed_cat = '物理类'  # 默认假设第一页是物理类
        print(f"  种子页类别: {seed_cat}")

        # 保存原始HTML
        save_raw(pname, seed_cat, html_text)
        fetched.append((pname, seed_cat, seed_url, html_text))

        # 找兄弟链接
        siblings = find_sibling_links(html_text, seed_url)
        # 去重（避免重复抓同一个）
        seen_urls = {seed_url}
        for sib_cat, sib_url in siblings:
            if sib_url in seen_urls:
                continue
            seen_urls.add(sib_url)
            print(f"  兄弟页: {sib_cat} → {sib_url}")
            try:
                sib_content = fetch_url(sib_url)
                sib_html = sib_content.decode('utf-8', errors='replace')
                save_raw(pname, sib_cat, sib_html)
                fetched.append((pname, sib_cat, sib_url, sib_html))
                time.sleep(0.8)
            except Exception as e:
                print(f"    ERROR: {e}")

    print(f"\n共下载 {len(fetched)} 个页面")
    return fetched


# ─────────────────────────────────────────────
# Stage: Guangdong ZIP
# ─────────────────────────────────────────────

def crawl_guangdong_zip():
    print("=== Stage: 广东ZIP ===")
    zip_path = RAW_DIR / "广东" / "4734449.zip"
    zip_path.parent.mkdir(exist_ok=True)

    if zip_path.exists():
        print(f"  已存在: {zip_path} ({zip_path.stat().st_size:,} bytes)")
    else:
        print(f"  下载: {GD_ZIP_URL}")
        try:
            data = fetch_url(GD_ZIP_URL)
            zip_path.write_bytes(data)
            print(f"  已保存: {zip_path} ({len(data):,} bytes)")
        except Exception as e:
            print(f"  ERROR: {e}")
            return

    # 列出ZIP内容
    try:
        with zipfile.ZipFile(zip_path) as zf:
            names = zf.namelist()
            print(f"  ZIP包含 {len(names)} 个文件:")
            for n in names:
                info = zf.getinfo(n)
                print(f"    {n} ({info.file_size:,} bytes)")
    except Exception as e:
        print(f"  ZIP检查失败: {e}")


# ─────────────────────────────────────────────
# Stage: Image provinces
# ─────────────────────────────────────────────

def crawl_images():
    print("=== Stage: 图片省份 ===")
    img_dir = RAW_DIR / "_images"
    img_dir.mkdir(exist_ok=True)

    for pname, entries in IMAGE_PROVINCES.items():
        for category, page_url in entries:
            print(f"\n{pname} ({category}): {page_url}")
            try:
                content = fetch_url(page_url)
                html_text = content.decode('utf-8', errors='replace')
                time.sleep(0.8)
            except Exception as e:
                print(f"  ERROR fetching page: {e}")
                continue

            # 找图片链接
            img_urls = re.findall(
                r'https?://[^\s"\'<>]+(?:W02\d+|gaokao\.eol\.cn[^\s"\'<>]+)\.(jpg|jpeg|png|gif)',
                html_text, re.IGNORECASE
            )
            # 更宽泛的图片搜索
            img_urls += re.findall(
                r'https?://(?:img|static|upload)[^\s"\'<>]+\.(jpg|jpeg|png)',
                html_text, re.IGNORECASE
            )
            # eol.cn 图片通常是 /upload/image/ 路径
            img_urls += re.findall(
                r'(https?://gaokao\.eol\.cn/[^\s"\'<>]+\.(?:jpg|jpeg|png))',
                html_text, re.IGNORECASE
            )

            # 保存页面原始HTML
            save_raw(f"_images", f"{pname}_{category}_page", html_text)

            if not img_urls:
                print(f"  未找到图片链接，保存页面HTML供手动处理")
                print(f"  页面已保存: {RAW_DIR}/_images/{pname}_{category}_page.html")
                continue

            # 去重
            seen = set()
            for img_item in img_urls:
                url = img_item[0] if isinstance(img_item, tuple) else img_item
                if url in seen:
                    continue
                seen.add(url)
                suffix = Path(url.split('?')[0]).suffix or '.jpg'
                fname = img_dir / f"{pname}_{category}_{len(seen)}{suffix}"
                if fname.exists():
                    print(f"  已存在: {fname.name}")
                    continue
                try:
                    img_data = fetch_url(url)
                    fname.write_bytes(img_data)
                    print(f"  下载: {fname.name} ({len(img_data):,} bytes)")
                    time.sleep(0.5)
                except Exception as e:
                    print(f"  ERROR downloading {url}: {e}")


# ─────────────────────────────────────────────
# ETL: HTML → DB
# ─────────────────────────────────────────────

def etl_html_to_db(conn):
    print("=== ETL: HTML → DB ===")
    total_inserted = 0

    for pname, pid in PROVINCE_MAP.items():
        pdir = RAW_DIR / pname
        if not pdir.exists():
            continue

        for html_file in pdir.glob("*.html"):
            category = html_file.stem  # filename = category name
            html_text = html_file.read_text(errors='replace')
            rows = parse_table_from_html(html_text)

            if not rows:
                print(f"  {pname}/{category}: 解析0行，跳过")
                continue

            db_rows = [
                (pid, pname, 2025, category, "3+1+2", sh, sl, cnt, cum, 750)
                for sh, sl, cnt, cum in rows
            ]

            inserted = 0
            for row in db_rows:
                try:
                    conn.execute("""
                        INSERT OR IGNORE INTO score_segments
                        (province_id, province, year, category, exam_mode,
                         score_high, score_low, count, cumulative, total_score)
                        VALUES (?,?,?,?,?,?,?,?,?,?)
                    """, row)
                    inserted += conn.total_changes - (inserted + total_inserted - total_inserted)
                except Exception:
                    pass

            conn.commit()
            # Recount via SELECT
            n = conn.execute("""
                SELECT COUNT(*) FROM score_segments
                WHERE province_id=? AND year=2025 AND category=?
            """, (pid, category)).fetchone()[0]
            print(f"  {pname}/{category}: {len(rows)}行解析 → DB现有{n}行")
            total_inserted += len(db_rows)

    print(f"ETL完成，处理{total_inserted}行")


def etl_guangdong_zip(conn):
    print("=== ETL: 广东ZIP → DB ===")
    zip_path = RAW_DIR / "广东" / "4734449.zip"
    if not zip_path.exists():
        print("  ZIP文件不存在，跳过")
        return

    pid = PROVINCE_MAP["广东"]

    try:
        with zipfile.ZipFile(zip_path) as zf:
            names = zf.namelist()
            print(f"  文件列表: {names}")

            for name in names:
                # 根据文件名判断类别
                category = None
                n_lower = name.lower()
                if '物理' in name:
                    category = '物理类'
                elif '历史' in name:
                    category = '历史类'
                elif '理科' in name:
                    category = '理科'
                elif '文科' in name:
                    category = '文科'
                elif '综合' in name:
                    category = '综合'

                # 只处理CSV/TXT格式（Excel需要额外依赖，单独处理）
                if name.endswith('.csv') or name.endswith('.txt'):
                    data = zf.read(name).decode('utf-8-sig', errors='replace')
                    rows = []
                    for line in data.splitlines():
                        parts = re.split(r'[,\t]', line.strip())
                        if len(parts) >= 3:
                            try:
                                sh = sl = int(parts[0])
                                cnt = int(parts[1])
                                cum = int(parts[2])
                                rows.append((sh, sl, cnt, cum))
                            except ValueError:
                                continue
                    if rows and category:
                        conn.executemany("""
                            INSERT OR IGNORE INTO score_segments
                            (province_id, province, year, category, exam_mode,
                             score_high, score_low, count, cumulative, total_score)
                            VALUES (?,?,?,?,?,?,?,?,?,?)
                        """, [(pid, "广东", 2025, category, "3+1+2", sh, sl, cnt, cum, 750)
                              for sh, sl, cnt, cum in rows])
                        conn.commit()
                        print(f"  {name} ({category}): {len(rows)}行")
                elif name.endswith('.xlsx') or name.endswith('.xls'):
                    # 解压到临时目录，提示用openpyxl或手动处理
                    extract_path = RAW_DIR / "广东" / name
                    extract_path.write_bytes(zf.read(name))
                    print(f"  解压Excel: {extract_path}")
                    print(f"  → 需要openpyxl解析，运行: pip install openpyxl 后重新执行")
    except Exception as e:
        print(f"  ERROR: {e}")


# ─────────────────────────────────────────────
# Main
# ─────────────────────────────────────────────

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--stage', choices=['html', 'zip', 'img', 'etl', 'all'], default='all')
    parser.add_argument('--parse-only', action='store_true')
    args = parser.parse_args()

    conn = sqlite3.connect(str(DB_PATH), timeout=30)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")

    if args.parse_only:
        etl_html_to_db(conn)
        etl_guangdong_zip(conn)
        conn.close()
        return

    stage = args.stage

    if stage in ('html', 'all'):
        crawl_html_provinces()

    if stage in ('zip', 'all'):
        crawl_guangdong_zip()

    if stage in ('img', 'all'):
        crawl_images()

    if stage in ('etl', 'all'):
        etl_html_to_db(conn)
        etl_guangdong_zip(conn)

    # Summary
    print("\n=== 2025数据汇总 ===")
    for r in conn.execute("""
        SELECT province, category, COUNT(*), MIN(score_high), MAX(score_high)
        FROM score_segments WHERE year=2025
        GROUP BY province_id, category ORDER BY province_id
    """):
        print(f"  {r[0]} {r[1]}: {r[2]}行 ({r[4]}-{r[3]}分)")

    conn.close()


if __name__ == "__main__":
    main()

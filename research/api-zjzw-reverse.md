# 掌上高考 (gaokao.cn) API Reverse Engineering Report

**Date**: 2026-04-09
**Target**: api.zjzw.cn / api.eol.cn / static-data.gaokao.cn

---

## 1. Architecture Overview

The platform uses **three data access layers**:

| Layer | Domain | Auth Required | Data Freshness |
|-------|--------|---------------|----------------|
| Dynamic API | `api.zjzw.cn/web/api/` | signsafe on some endpoints | Real-time |
| Dynamic API (mirror) | `api.eol.cn/web/api/` | Same as above | Real-time |
| Static JSON (CDN) | `static-data.gaokao.cn/www/2.0/` | None | Cached/periodic |
| Legacy API | `api.eol.cn/gkcx/api/` | signsafe | Deprecated (returns empty) |

**Key finding**: The static CDN layer (`static-data.gaokao.cn`) serves most admission data as plain JSON files on Alibaba Cloud OSS -- no authentication, no signing, no encryption. This is the primary data source for the recommendation engine.

The dynamic API at `api.zjzw.cn` serves school/major listings without signsafe validation (tested and confirmed). Score and plan endpoints via the dynamic API return empty data without proper signing, but equivalent data is available via the static CDN.

---

## 2. Signsafe Signing Algorithm

### Algorithm: HMAC-SHA1 -> Base64 -> MD5

**Secret key**: `D23ABC@#56`

#### Step-by-step:

1. **Construct the signing string**: Take the full request URL, strip the protocol (`https://`), keeping `domain/path?params` (without signsafe itself)
2. **Normalize**: Replace `%2F` with `/`, strip leading `/`
3. **HMAC-SHA1**: Sign the UTF-8 encoded string with key `D23ABC@#56`
4. **Base64 encode**: Convert the HMAC result to Base64 string
5. **MD5 hash**: Take the MD5 of the Base64 string -- this is the signsafe value

#### JavaScript implementation (confirmed from GitHub repo `downdawn/JSreverse`):

```javascript
const CryptoJS = require('crypto-js');

function get_sign(params) {
    // params = "api.eol.cn/gkcx/api/?admissions=&...&year=2019" (no protocol, no signsafe)
    data = CryptoJS.enc.Utf8.parse(params);
    key = "D23ABC@#56";
    data1 = CryptoJS.enc.Base64.stringify(CryptoJS.HmacSHA1(data, key));
    let sign = CryptoJS.MD5(data1).toString();
    return sign;
}
```

#### Signing string construction (from the Python demo):

```python
from urllib.parse import urlparse

def get_signing_string(base_url, params_dict):
    """
    Construct the string to sign.
    Example output: "api.eol.cn/gkcx/api/?admissions=&central=&...&year=2019"
    """
    words = [f"{k}={v}" for k, v in params_dict.items()]
    data = "&".join(words)
    url_data = urlparse(base_url)
    return url_data.netloc + url_data.path + "?" + data
```

#### Python implementation:

```python
import hmac
import hashlib
import base64

def generate_signsafe(signing_string):
    """
    signing_string: "api.zjzw.cn/web/api/?keyword=&page=1&...&uri=apidata/api/gk/school/lists"
    """
    key = b"D23ABC@#56"
    message = signing_string.encode('utf-8')
    hmac_sha1 = hmac.new(key, message, hashlib.sha1).digest()
    b64 = base64.b64encode(hmac_sha1).decode('utf-8')
    md5 = hashlib.md5(b64.encode('utf-8')).hexdigest()
    return md5
```

---

## 3. Response Decryption (AES)

Some dynamic API endpoints return encrypted data in the `encrydata` field (not `data`). Decryption uses AES-CBC with PBKDF2-derived keys.

#### Constants:

| Parameter | Value |
|-----------|-------|
| PBKDF2 password (for key) | `D23ABC@#56` |
| PBKDF2 salt (for key) | `secret` |
| PBKDF2 key iterations | 1000 |
| PBKDF2 key size | 8 words (256 bits) |
| PBKDF2 password (for IV) | The `uri` parameter value (e.g., `apidata/api/gk/score/special`) |
| PBKDF2 salt (for IV) | `secret` |
| PBKDF2 IV iterations | 1000 |
| PBKDF2 IV size | 4 words (128 bits) |
| PBKDF2 hash algorithm | SHA-256 |
| AES mode | CBC |
| AES padding | PKCS7 |

#### JavaScript decryption:

```javascript
function get_data(encryptedHex, uri) {
    // Derive the AES key
    P = CryptoJS.PBKDF2("D23ABC@#56", "secret", {
        keySize: 8,
        iterations: 1e3,
        hasher: CryptoJS.algo.SHA256
    }).toString();

    // Derive the IV using the URI parameter as password
    q = CryptoJS.PBKDF2(uri, "secret", {
        keySize: 4,
        iterations: 1e3,
        hasher: CryptoJS.algo.SHA256
    }).toString();

    H = CryptoJS.lib.CipherParams.create({
        ciphertext: CryptoJS.enc.Hex.parse(encryptedHex)
    });

    B = CryptoJS.AES.decrypt(H, CryptoJS.enc.Hex.parse(P), {
        iv: CryptoJS.enc.Hex.parse(q)
    });

    return JSON.parse(B.toString(CryptoJS.enc.Utf8));
}
```

#### Derived key values (constant, can be pre-computed):

```
AES Key (hex): 4587dc9b6a7c3e9ef3b920f994edc3a210c460977528138d41e58b9b02c94ffd
```

The IV varies per endpoint since it's derived from the `uri` parameter.

---

## 4. API Endpoints

### 4.1 Dynamic API (api.zjzw.cn / api.eol.cn)

**Base URL**: `https://api.zjzw.cn/web/api/` or `https://api.eol.cn/web/api/`
**Method**: GET or POST (both work for most endpoints)
**Content-Type**: `application/json` or query string parameters

#### 4.1.1 School List (CONFIRMED WORKING WITHOUT SIGNSAFE)

```
GET https://api.zjzw.cn/web/api/?uri=apidata/api/gk/school/lists&page=1&size=20
```

| Parameter | Required | Description | Example |
|-----------|----------|-------------|---------|
| uri | Yes | `apidata/api/gk/school/lists` | Fixed |
| page | Yes | Page number | `1` |
| size | Yes | Results per page (max ~20) | `20` |
| keyword | No | Search by school name | `清华` |
| province_id | No | Filter by province | `11` (Beijing) |
| type | No | School type code | `5000` (综合类) |
| f985 | No | 985 university filter | `1` |
| f211 | No | 211 university filter | `1` |
| dual_class | No | 双一流 filter | `38000` |
| nature | No | Public/private | `36000` (公办) |
| school_type | No | Degree level | `6000` |
| sort | No | Sort field | `view_total` |
| ranktype | No | Rank type | |
| request_type | No | | `1` |
| admissions | No | Admissions status | |
| central | No | Central ministry | |
| department | No | Department | |
| is_dual_class | No | | |
| is_doublehigh | No | | |

**Response**:
```json
{
  "code": "0000",
  "message": "成功---success",
  "data": {
    "numFound": 2954,
    "item": [
      {
        "school_id": 140,
        "name": "清华大学",
        "province_id": "11",
        "province_name": "北京",
        "city_name": "北京市",
        "county_name": "海淀区",
        "level_name": "本科",
        "type_name": "综合类",
        "nature_name": "公办",
        "dual_class_name": "双一流",
        "f211": "1",
        "f985": "1",
        "belong": "教育部",
        "view_total_number": "30654457",
        "code_enroll": "1000300"
      }
    ]
  }
}
```

#### 4.1.2 Major/Specialty List

```
GET https://api.zjzw.cn/web/api/?uri=apidata/api/gk/special/lists&page=1&size=20
```

NOTE: This endpoint returned numFound=0 in testing. May require signsafe or may have migrated to v3 API.

| Parameter | Description |
|-----------|-------------|
| uri | `apidata/api/gk/special/lists` |
| keyword | Major name search |
| level1, level2, level3 | Major category hierarchy |
| page, size | Pagination |
| sort | Sort field |

#### 4.1.3 Score Endpoints (may require signsafe or return encrypted data)

| URI Parameter | Description |
|---------------|-------------|
| `apidata/api/gk/score/province` | Province admission score lines per school |
| `apidata/api/gk/score/special` | Major-level admission scores |

These returned empty arrays without signsafe during testing. Data is available via static CDN instead.

#### 4.1.4 Plan Endpoints

| URI Parameter | Description |
|---------------|-------------|
| `apidata/api/gk/plan/school` | School enrollment plans |
| `apidata/api/gkv3/plan/school` | V3 enrollment plans |

### 4.2 Static CDN (CONFIRMED WORKING -- NO AUTH)

**Base URL**: `https://static-data.gaokao.cn/www/2.0/`
**Storage**: Alibaba Cloud OSS (`pro-data-static.oss-cn-beijing.aliyuncs.com`)
**Method**: GET
**Format**: JSON files

#### 4.2.1 School Info

```
GET https://static-data.gaokao.cn/www/2.0/school/{school_id}/info.json
```

Returns comprehensive school details: name, type, rankings (软科, QS, US News, 校友会), num_subject, num_master, num_doctor, num_academician, province_score_min, etc.

#### 4.2.2 School Rankings

```
GET https://static-data.gaokao.cn/www/2.0/school/{school_id}/rank.json
```

#### 4.2.3 Province Admission Score Lines (CRITICAL FOR RECOMMENDATION)

```
GET https://static-data.gaokao.cn/www/2.0/school/{school_id}/provincescore/{province_id}.json
```

Returns multi-year score data organized by year -> type -> batch:

```json
{
  "code": "0000",
  "data": {
    "2025": {
      "3": [
        {
          "school_id": "140",
          "province_id": "11",
          "type": "3",
          "batch": "14",
          "min": "685",
          "min_section": "461",
          "type_name": "综合",
          "batch_name": "本科批",
          "score_spread": "255"
        }
      ]
    },
    "2024": { ... }
  }
}
```

#### 4.2.4 Major/Specialty Admission Scores

```
GET https://static-data.gaokao.cn/www/2.0/schoolspecialscore/{school_id}/{year}/{province_id}.json
```

Returns per-major score data including min, max, average, min_section (rank), grouped by `{type}_{batch}_{special_group}`:

```json
{
  "code": "0000",
  "data": {
    "3_14_175116": {
      "numFound": 5,
      "item": [
        {
          "school_id": "140",
          "special_id": "95708",
          "type": "3",
          "batch": "14",
          "min": 688,
          "max": 0,
          "average": 0,
          "min_section": "423",
          "spname": "建筑类（五年）（含建筑学、城乡规划、风景园林）",
          "level2_name": "工学",
          "level3_name": "建筑类",
          "local_batch_name": "本科批",
          "diff": 254,
          "sg_info": "不限"
        }
      ]
    }
  }
}
```

#### 4.2.5 Enrollment Plans (招生计划)

```
GET https://static-data.gaokao.cn/www/2.0/schoolspecialplan/{school_id}/{year}/{province_id}.json
```

Returns enrollment plan data grouped by `{type}_{batch}_{special_group}`:

```json
{
  "item": [
    {
      "school_id": "140",
      "special_id": "1919505",
      "type": "3",
      "batch": "14",
      "num": 20,
      "tuition": "5000",
      "spname": "电子信息类（含电子信息科学与技术）",
      "level1_name": "本科(普通)",
      "level2_name": "工学",
      "level3_name": "电子信息类",
      "local_batch_name": "本科批",
      "zslx_name": "普通类",
      "sg_info": "物理必选"
    }
  ]
}
```

#### 4.2.6 Data Dictionaries (index files for available data)

```
GET https://static-data.gaokao.cn/www/2.0/school/{school_id}/dic/provincescore.json
GET https://static-data.gaokao.cn/www/2.0/school/{school_id}/dic/specialscore.json
GET https://static-data.gaokao.cn/www/2.0/school/{school_id}/dic/specialplan.json
```

These return metadata about what data is available: which provinces, years, types (文理/综合), and batches exist for a given school. **Essential for knowing which data files to request.**

Dictionary structure:
```json
{
  "data": {
    "newsdata": {
      "province": [11, 12, 13, ...],
      "year": {
        "14": [2025, 2024, 2023, 2022, 2021],
        "32": [2025, 2024, 2023, 2022, 2021]
      },
      "type": {
        "11_2025": [3],
        "11_2024": [3],
        "14_2025": [2073, 2074],
        "14_2024": [1, 2],
        "62_2023": [1, 2]
      }
    }
  }
}
```

Type codes:
- `1` = 理科 (Science)
- `2` = 文科 (Liberal Arts)
- `3` = 综合 (Comprehensive reform -- used in Beijing, Shanghai, Zhejiang, etc.)
- `2073`, `2074` = New type codes (2025+ reforms, likely 物理类/历史类)

---

## 5. Reference Data

### Province IDs

| ID | Province | ID | Province |
|----|----------|-----|----------|
| 11 | 北京 | 41 | 河南 |
| 12 | 天津 | 42 | 湖北 |
| 13 | 河北 | 43 | 湖南 |
| 14 | 山西 | 44 | 广东 |
| 15 | 内蒙古 | 45 | 广西 |
| 21 | 辽宁 | 46 | 海南 |
| 22 | 吉林 | 50 | 重庆 |
| 23 | 黑龙江 | 51 | 四川 |
| 31 | 上海 | 52 | 贵州 |
| 32 | 江苏 | 53 | 云南 |
| 33 | 浙江 | 54 | 西藏 |
| 34 | 安徽 | 61 | 陕西 |
| 35 | 福建 | 62 | 甘肃 |
| 36 | 江西 | 63 | 青海 |
| 37 | 山东 | 64 | 宁夏 |
|    |        | 65 | 新疆 |

### School Type Codes

| Code | Meaning |
|------|---------|
| 5000 | 综合类 |
| 6000 | 普通本科 |
| 36000 | 公办 |
| 37000 | 民办 |
| 38000 | 双一流 |

### Batch Codes (from observed data)

| Code | Meaning |
|------|---------|
| 7 | 专科批 |
| 14 | 本科批 / 本科一批 |
| 32 | 本科二批 |
| 36 | 本科提前批A段 |
| Others | Various special batches |

### School ID Range

School IDs range from approximately 20 to 4000+. Total schools: ~2954 (from numFound in school list).

---

## 6. Anti-Scraping Measures

### Observed:

1. **CSDN content protection**: CSDN uses JavaScript obfuscation (encrypted `window.onload` payload) to prevent automated content scraping. Returns 521 status to simple HTTP clients.

2. **Signsafe on score endpoints**: The dynamic API score/plan endpoints return empty data without valid signsafe. However, equivalent data is freely available via the static CDN.

3. **No rate limiting detected**: 5 rapid sequential requests to the dynamic API all returned HTTP 200 without throttling. Static CDN (Aliyun OSS) likely has higher limits.

4. **No CORS restrictions**: API responds to requests from any origin.

5. **No required cookies or auth tokens**: Tested without cookies or tokens -- data returned successfully.

6. **User-Agent**: Standard browser User-Agent is sufficient. No advanced fingerprinting detected.

### NOT observed:

- IP-based rate limiting (in small-scale testing)
- CAPTCHA challenges
- Cookie-based session requirements
- TLS fingerprinting
- Request signing on school list endpoints
- Geographic restrictions

---

## 7. Recommended Data Collection Strategy

### For the recommendation engine, use the static CDN as primary data source:

1. **School catalog**: Use `api.zjzw.cn/web/api/?uri=apidata/api/gk/school/lists` to enumerate all ~2954 schools with their IDs, names, provinces, types, 985/211/双一流 status.

2. **School details**: For each school_id, fetch `static-data.gaokao.cn/www/2.0/school/{id}/info.json` for detailed metadata.

3. **Available data discovery**: For each school, fetch the dictionary files to know which province/year/type combinations exist:
   - `school/{id}/dic/provincescore.json`
   - `school/{id}/dic/specialscore.json`
   - `school/{id}/dic/specialplan.json`

4. **Province score lines**: `school/{id}/provincescore/{province_id}.json` -- contains multi-year min scores and ranks per batch.

5. **Major-level scores**: `schoolspecialscore/{id}/{year}/{province_id}.json` -- per-major min/max/average scores.

6. **Enrollment plans**: `schoolspecialplan/{id}/{year}/{province_id}.json` -- number of slots, tuition, major details.

### Crawl order:

```
Phase 1: School list (1 request, get all school_ids)
Phase 2: School info + dictionaries (~3000 * 3 = ~9000 requests)
Phase 3: Province scores (~3000 * 30 provinces = ~90,000 requests)
Phase 4: Major scores per year (~3000 * 5 years * 30 = ~450,000 requests, but sparse)
Phase 5: Enrollment plans (~3000 * 3 years * 30 = ~270,000 requests, but sparse)
```

Use dictionary files to avoid 404s and request only data that exists.

---

## 8. Sources

- [Blog post - 掌上高考爬虫 (招生计划)](https://blog.csdn.net/qq_46549136/article/details/133923731)
- [Blog post - 快速逆向 掌上高考 signsafe](https://blog.csdn.net/weixin_46625757/article/details/140594056)
- [Blog post - 掌上高考爬虫逆向分析](https://blog.csdn.net/wpfjya/article/details/142428757)
- [Juejin - signsafe 与返回加密参数逆向](https://juejin.cn/post/7033294496263569415)
- [隶笔难书 - 某高考平台逆向](https://waite.wang/posts/python/cawler-from-zhangshang-college-page/)
- [博客园 - 高校数据爬取+数据可视化](https://www.cnblogs.com/sujinghe/p/17927166.html)
- [GitHub - downdawn/JSreverse 掌上高考 directory](https://github.com/downdawn/JSreverse/tree/master/%E6%8E%8C%E4%B8%8A%E9%AB%98%E8%80%83)
- [GitHub - lyscf/gaokao-analytics](https://github.com/lyscf/gaokao-analytics)

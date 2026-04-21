#!/usr/bin/env python3
"""
高考志愿填报助手 — zero-dependency HTTP server

Quick start:
    python3 app.py          # → http://localhost:8000

No pip install required — uses Python stdlib only.
"""

import sys
import os
import json
import urllib.parse
from http.server import HTTPServer, SimpleHTTPRequestHandler
from socketserver import ThreadingMixIn

class ThreadedHTTPServer(ThreadingMixIn, HTTPServer):
    """Handle each request in a separate thread."""
    daemon_threads = True

sys.path.insert(0, os.path.dirname(__file__))

from engine.data_loader import DataLoader
from engine.recommend import RecommendationEngine
from engine.profile import StudentProfile, profile_to_query, YEAR
from engine.advisor import FamilyProfile, MajorAdvisor

PORT  = int(os.environ.get('PORT', 8000))
STATIC = os.path.join(os.path.dirname(__file__), 'static')

# ── Startup ───────────────────────────────────────────────────────────────────
import time
print("Loading data...", flush=True)
t0 = time.time()
_dl     = DataLoader()
_engine = RecommendationEngine(_dl)
print(f"Ready in {time.time()-t0:.1f}s", flush=True)


# ── Helpers ───────────────────────────────────────────────────────────────────

def json_response(handler, data, status=200):
    body = json.dumps(data, ensure_ascii=False).encode()
    handler.send_response(status)
    handler.send_header('Content-Type', 'application/json; charset=utf-8')
    handler.send_header('Content-Length', str(len(body)))
    handler.send_header('Access-Control-Allow-Origin', '*')
    handler.end_headers()
    handler.wfile.write(body)

def error_response(handler, msg, status=400):
    json_response(handler, {'error': msg}, status)

def read_json_body(handler):
    length = int(handler.headers.get('Content-Length', 0))
    raw = handler.rfile.read(length)
    return json.loads(raw)


# ── Request handler ───────────────────────────────────────────────────────────

class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=STATIC, **kwargs)

    def log_message(self, fmt, *args):
        # Quiet static file logs; keep API logs
        if '/api/' in (args[0] if args else ''):
            print(f"  {self.address_string()} {fmt % args}", flush=True)

    def do_OPTIONS(self):
        self.send_response(204)
        self.send_header('Access-Control-Allow-Origin', '*')
        self.send_header('Access-Control-Allow-Methods', 'GET, POST, OPTIONS')
        self.send_header('Access-Control-Allow-Headers', 'Content-Type')
        self.end_headers()

    def do_GET(self):
        parsed = urllib.parse.urlparse(self.path)
        if parsed.path == '/api/rank':
            self._handle_rank(parsed.query)
        else:
            # Fall through to serve static files
            super().do_GET()

    def do_POST(self):
        if self.path == '/api/recommend':
            self._handle_recommend()
        else:
            error_response(self, 'Not found', 404)

    # ── /api/rank ─────────────────────────────────────────────────────────────
    def _handle_rank(self, qs: str):
        params = urllib.parse.parse_qs(qs)
        try:
            pid      = int(params['province_id'][0])
            category = params['category'][0]
            score    = int(params['score'][0])
            year     = int(params.get('year', [str(YEAR)])[0])
        except (KeyError, ValueError, IndexError) as e:
            return error_response(self, f'Bad params: {e}')

        rank = _dl.score_to_rank(pid, year, category, score)
        pool = _dl.get_pool_total(pid, year, category)
        if rank is None and pool:
            rank = pool
        if rank is None:
            return error_response(self, 'No data for this province/category/year', 404)
        json_response(self, {'rank': rank, 'pool': pool})

    # ── /api/recommend ────────────────────────────────────────────────────────
    def _handle_recommend(self):
        try:
            req = read_json_body(self)
        except Exception as e:
            return error_response(self, f'Invalid JSON: {e}')

        try:
            # Parse optional family_profile block
            fp_data = req.get('family_profile')
            family  = None
            if fp_data and isinstance(fp_data, dict):
                family = FamilyProfile(
                    economic_tier        = fp_data.get('economic_tier', '工薪'),
                    parental_background  = fp_data.get('parental_background', []),
                    career_priority      = fp_data.get('career_priority', '未确定'),
                    risk_tolerance       = fp_data.get('risk_tolerance', '稳健'),
                    family_support_years = int(fp_data.get('family_support_years', 6)),
                    first_gen_college    = bool(fp_data.get('first_gen_college', False)),
                    postgrad_willing     = fp_data.get('postgrad_willing', '视情况'),
                    overseas_plan        = fp_data.get('overseas_plan', '无计划'),
                )

            profile = StudentProfile(
                province_id          = int(req['province_id']),
                category             = req['category'],
                score                = int(req['score']),
                min_tier             = req.get('min_tier', '本科'),
                preferred_cities     = req.get('preferred_cities', []),
                major_keywords       = req.get('major_keywords', []),
                w_tier               = float(req.get('w_tier', 0.45)),
                w_city               = float(req.get('w_city', 0.30)),
                w_major              = float(req.get('w_major', 0.25)),
                max_slots            = int(req.get('max_slots', 30)),
                prefer_home_province = bool(req.get('prefer_home_province', False)),
                xuanke_codes         = [str(c) for c in req.get('xuanke_codes', [])],
                family               = family,
            )
        except (KeyError, ValueError, TypeError) as e:
            return error_response(self, f'Bad request fields: {e}')

        query    = profile_to_query(profile, _dl)
        recs     = _engine.recommend(query)
        meta     = _engine.recommend_summary(recs, query)
        coverage = _engine.coverage_probability(recs)

        # Advisor output (independent of query; use raw family if available)
        advisor_note = ''
        advisor_top  = []
        if family is not None:
            adv = MajorAdvisor().advise(family, has_major_keywords=bool(profile.major_keywords))
            advisor_note = adv.narrative
            advisor_top  = [
                {'major_name': a.major_name, 'recommendation': a.recommendation,
                 'fit_score': a.fit_score, 'reasons': a.reasons[:2]}
                for a in adv.major_advice[:6]
            ]

        json_response(self, {
            'student_rank':         query.student_rank,
            'total':                meta['total'],
            'chong':                meta['chong'],
            'wen':                  meta['wen'],
            'bao':                  meta['bao'],
            'coverage':             round(coverage, 4),
            'switch_note':          meta['switch_note'],
            'major_mismatch_count': meta['major_mismatch_count'],
            'advisor_note':         advisor_note,
            'advisor_top_majors':   advisor_top,
            'recommendations': [
                {
                    'rank':        r.rank,
                    'school_name': r.school_name,
                    'city':        r.city,
                    'tier':        r.tier,
                    'sp_name':     r.sp_name,
                    'p':           r.p,
                    'tag':         r.tag,
                    'utility':     r.utility,
                    'major_match': r.major_match,
                }
                for r in recs
            ],
        })


# ── Main ──────────────────────────────────────────────────────────────────────
if __name__ == '__main__':
    server = ThreadedHTTPServer(('0.0.0.0', PORT), Handler)
    print(f"Serving at http://localhost:{PORT}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopped.")
